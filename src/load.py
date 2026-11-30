from datetime import timedelta
from pathlib import Path

import pandas as pd

from src.db import get_connection
from src.extract import fetch_inspections

SCHEMA_SQL = Path("sql/001_create_raw_tables.sql")
DEFAULT_START = "2018-07-01"
LOOKBACK_DAYS = 30

COLUMNS = [
    "inspection_id", "dba_name", "aka_name", "license_", "facility_type", "risk",
    "address", "city", "state", "zip", "inspection_date", "inspection_type",
    "results", "violations", "latitude", "longitude",
]
NON_KEY = [c for c in COLUMNS if c != "inspection_id"]


def ensure_schema(con):
    """Create the tables if they don't exist yet."""
    for stmt in SCHEMA_SQL.read_text().split(";"):
        if stmt.strip():
            con.execute(stmt)


def get_start_date(con) -> str:
    """Full load on the first run; afterwards, only recent records (with a lookback)."""
    latest = con.execute("SELECT MAX(inspection_date) FROM raw.inspections").fetchone()[0]
    if latest is None:
        return DEFAULT_START
    return (pd.Timestamp(latest) - timedelta(days=LOOKBACK_DAYS)).strftime("%Y-%m-%d")


def upsert(con, df: pd.DataFrame) -> tuple[int, int]:
    """Insert new inspections and update changed ones. Returns (inserted, updated)."""
    df = df.reindex(columns=COLUMNS).astype("string")
    con.register("batch_df", df)

    cols = ", ".join(COLUMNS)
    changed = " OR ".join(f"b.{c} IS DISTINCT FROM t.{c}" for c in NON_KEY)
    set_clause = ", ".join(f"{c} = EXCLUDED.{c}" for c in NON_KEY)

    # 1. De-duplicate the batch
    con.execute("""
        CREATE OR REPLACE TEMP TABLE batch AS
        SELECT DISTINCT ON (inspection_id) *
        FROM batch_df
        WHERE inspection_id IS NOT NULL
        ORDER BY inspection_id
    """)

    # 2. Keep only rows that are new or have changed
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE to_upsert AS
        SELECT b.*, (t.inspection_id IS NULL) AS is_new
        FROM batch b
        LEFT JOIN raw.inspections t ON b.inspection_id = t.inspection_id
        WHERE t.inspection_id IS NULL OR ({changed})
    """)
    inserted, updated = con.execute("""
        SELECT COUNT(*) FILTER (WHERE is_new), COUNT(*) FILTER (WHERE NOT is_new)
        FROM to_upsert
    """).fetchone()

    # 3. Merge into the main table
    con.execute(f"""
        INSERT INTO raw.inspections ({cols})
        SELECT {cols} FROM to_upsert
        ON CONFLICT (inspection_id) DO UPDATE
        SET {set_clause}, _loaded_at = now()
    """)

    con.unregister("batch_df")
    return inserted, updated


def log_run(con, started_at, start_date, fetched, inserted, updated, status, error=None):
    con.execute("""
        INSERT INTO raw.ingestion_runs
            (started_at, start_date, rows_fetched, rows_inserted, rows_updated, status, error_message)
        VALUES (?, CAST(? AS DATE), ?, ?, ?, ?, ?)
    """, [started_at, start_date, fetched, inserted, updated, status, error])


def main():
    con = get_connection()
    ensure_schema(con)

    started_at = pd.Timestamp.now(tz="UTC").to_pydatetime()
    start_date = get_start_date(con)
    print(f"Fetching inspections since {start_date}...")

    fetched = inserted = updated = 0
    try:
        df = fetch_inspections(start_date=start_date)
        fetched = len(df)
        if fetched:
            con.begin()
            inserted, updated = upsert(con, df)
            con.commit()
        log_run(con, started_at, start_date, fetched, inserted, updated, "success")
    except Exception as e:
        try:
            con.rollback()
        except Exception:
            pass
        log_run(con, started_at, start_date, fetched, inserted, updated, "failed", str(e)[:1000])
        raise
    finally:
        con.close()

    print(f"Fetched {fetched:,} | inserted {inserted:,} | updated {updated:,} | "
          f"unchanged {fetched - inserted - updated:,}")


if __name__ == "__main__":
    main()