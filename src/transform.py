from pathlib import Path

from src.db import get_connection

SQL_FILES = [
    "sql/002_clean_inspections.sql",
    "sql/003_violation_categories.sql",
    "sql/004_clean_violations.sql",
]


def split_statements(sql_text: str):
    """Split a SQL file into statements, skipping comment-only chunks."""
    for chunk in sql_text.split(";"):
        code = [ln for ln in chunk.splitlines() if ln.strip() and not ln.strip().startswith("--")]
        if code:
            yield chunk


def main():
    con = get_connection()
    try:
        con.begin()
        for path in SQL_FILES:
            print(f"Running {path}...")
            for stmt in split_statements(Path(path).read_text(encoding="utf-8")):
                con.execute(stmt)
        con.commit()

        for table in ["clean.inspections", "clean.violations"]:
            n = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            print(f"{table}: {n:,} rows")
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


if __name__ == "__main__":
    main()