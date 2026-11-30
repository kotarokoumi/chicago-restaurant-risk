import os
import time
from pathlib import Path

import pandas as pd
import requests
from dotenv import load_dotenv

load_dotenv()

BASE_URL = "https://data.cityofchicago.org/resource/4ijn-s7e5.json"
PAGE_SIZE = 50_000
RAW_DIR = Path("data/raw")


def fetch_inspections(start_date: str = "2018-07-01") -> pd.DataFrame:
    token = os.getenv("SOCRATA_APP_TOKEN")
    headers = {"X-App-Token": token} if token else {}
    rows, offset = [], 0

    while True:
        params = {
            "$where": f"inspection_date >= '{start_date}T00:00:00'",
            "$order": ":id",          # stable ordering for paging
            "$limit": PAGE_SIZE,
            "$offset": offset,
        }
        resp = requests.get(BASE_URL, params=params, headers=headers, timeout=120)
        resp.raise_for_status()
        batch = resp.json()
        if not batch:
            break
        rows.extend(batch)
        offset += PAGE_SIZE
        print(f"Fetched {len(rows):,} rows")
        time.sleep(1)

    df = pd.DataFrame(rows)
    return df.drop(columns=["location"], errors="ignore")


if __name__ == "__main__":
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    df = fetch_inspections()
    out = RAW_DIR / f"inspections_{pd.Timestamp.today():%Y%m%d}.parquet"
    df.to_parquet(out, index=False)
    print(f"Saved {len(df):,} rows to {out}")