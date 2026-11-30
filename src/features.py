from pathlib import Path

from src.db import get_connection
from src.transform import split_statements

SQL_FILES = ["sql/005_features.sql", "sql/006_current_features.sql"]
APP_DATA = Path("app_data")


def main():
    con = get_connection()
    try:
        con.begin()
        for path in SQL_FILES:
            print(f"Running {path}...")
            for stmt in split_statements(Path(path).read_text(encoding="utf-8")):
                con.execute(stmt)
        con.commit()

        print(con.sql("""
            SELECT split, COUNT(*) AS examples, ROUND(AVG(label), 3) AS fail_rate
            FROM features.training_examples
            GROUP BY split
            ORDER BY MIN(inspection_date)
        """))

        # Export small files for the app
        APP_DATA.mkdir(exist_ok=True)
        con.execute(f"COPY features.current_features TO '{APP_DATA}/current_features.parquet' (FORMAT parquet)")
        con.execute(f"""
            COPY (
                SELECT license_id, inspection_date, inspection_type, result, n_violations
                FROM features.inspection_history
            ) TO '{APP_DATA}/inspection_history.parquet' (FORMAT parquet)
        """)
        n = con.execute("SELECT COUNT(*) FROM features.current_features").fetchall()[0][0]
        print(f"Exported {n:,} restaurants to {APP_DATA}/")
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


if __name__ == "__main__":
    main()