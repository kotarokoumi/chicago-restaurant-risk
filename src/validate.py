import sys

import pandas as pd
from pandera.errors import SchemaErrors

import pandera.pandas as pa

from src.db import get_connection

VALID_RESULTS = ["Pass", "Pass w/ Conditions", "Fail", "Out of Business",
                 "No Entry", "Not Ready", "Business Not Located"]
VALID_TYPES = ["Canvass", "Re-Inspection", "Complaint", "Food Poisoning",
               "License", "Non-Inspection", "Other"]

# HARD checks: if any fail, the data is structurally broken -> stop the pipeline
SCHEMA = pa.DataFrameSchema(
    {
        "inspection_id": pa.Column("int64", unique=True),
        "license_id": pa.Column("Int64", nullable=True),
        "inspection_date": pa.Column(
            "datetime64[ns]",
            pa.Check.in_range(pd.Timestamp("2018-07-01"), pd.Timestamp.today()),
        ),
        "result": pa.Column(str, pa.Check.isin(VALID_RESULTS)),
        "inspection_type": pa.Column(str, pa.Check.isin(VALID_TYPES)),
        "risk_level": pa.Column("Int64", pa.Check.isin([1, 2, 3]), nullable=True),
    },
    coerce=True,
)

# SOFT checks: known data-quality issues -> count and log them, but don't stop
QUALITY_CHECKS = {
    "fail_without_violations":
        "SELECT COUNT(*) FROM clean.inspections WHERE is_fail AND NOT has_violations",
    "pass_w_conditions_without_violations":
        "SELECT COUNT(*) FROM clean.inspections WHERE result = 'Pass w/ Conditions' AND NOT has_violations",
    "duplicate_records":
        "SELECT COUNT(*) FROM clean.inspections WHERE is_duplicate",
    "invalid_license":
        "SELECT COUNT(*) FROM clean.inspections WHERE NOT has_valid_license",
    "coordinates_outside_chicago":
        """SELECT COUNT(*) FROM clean.inspections
           WHERE latitude NOT BETWEEN 41.6 AND 42.1 OR longitude NOT BETWEEN -88.0 AND -87.5""",
    "unparsed_violation_numbers":
        "SELECT COUNT(*) FROM clean.violations WHERE violation_number IS NULL",
    "uncategorized_violations":
        "SELECT COUNT(*) FROM clean.violations WHERE violation_number IS NOT NULL AND category IS NULL",
}


def main():
    con = get_connection()
    try:
        df = con.execute("""
            SELECT inspection_id, license_id, inspection_date, result, inspection_type, risk_level
            FROM clean.inspections
        """).df()

        try:
            SCHEMA.validate(df, lazy=True)
            print(f"Schema checks passed ({len(df):,} rows)")
        except SchemaErrors as err:
            print("Schema checks FAILED:")
            print(err.failure_cases.groupby(["column", "check"]).size())
            sys.exit(1)

        con.execute("""
            CREATE TABLE IF NOT EXISTS clean.data_quality_log (
                run_at TIMESTAMPTZ, check_name VARCHAR, n_rows BIGINT
            )
        """)
        run_at = pd.Timestamp.now(tz="UTC").to_pydatetime()

        print("\nData-quality report:")
        for name, sql in QUALITY_CHECKS.items():
            n = con.execute(sql).fetchone()[0]
            con.execute("INSERT INTO clean.data_quality_log VALUES (?, ?, ?)", [run_at, name, n])
            print(f"  {name:<40} {n:>8,}")
    finally:
        con.close()


if __name__ == "__main__":
    main()