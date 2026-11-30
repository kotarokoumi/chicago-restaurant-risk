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

RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_RETRIES = 5


def get_page(params: dict, headers: dict) -> list:
    """Fetch one page, retrying on temporary server errors with increasing waits."""
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = requests.get(BASE_URL, params=params, headers=headers, timeout=120)
        except (requests.ConnectionError, requests.Timeout) as e:
            error = type(e).__name__
        else:
            if resp.status_code not in RETRY_STATUSES:
                resp.raise_for_status()      # real errors (e.g., 403 bad token) still fail immediately
                return resp.json()
            error = f"HTTP {resp.status_code}"

        if attempt == MAX_RETRIES:
            raise RuntimeError(f"API request failed after {MAX_RETRIES} attempts ({error})")
        wait = 10 * 2 ** (attempt - 1)       # 10s, 20s, 40s, 80s
        print(f"  {error}; retrying in {wait}s (attempt {attempt}/{MAX_RETRIES})")
        time.sleep(wait)


def fetch_inspections(start_date: str = "2018-07-01") -> pd.DataFrame:
    token = os.getenv("SOCRATA_APP_TOKEN")
    headers = {"X-App-Token": token} if token else {}
    rows, offset = [], 0

    while True:
        params = {
            "$where": f"inspection_date >= '{start_date}T00:00:00'",
            "$order": ":id",
            "$limit": PAGE_SIZE,
            "$offset": offset,
        }
        batch = get_page(params, headers)
        rows.extend(batch)
        print(f"Fetched {len(rows):,} rows")

        if len(batch) < PAGE_SIZE:          
            break
        offset += PAGE_SIZE
        time.sleep(1)

    df = pd.DataFrame(rows)
    return df.drop(columns=["location"], errors="ignore")

if __name__ == "__main__":
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    df = fetch_inspections()
    out = RAW_DIR / f"inspections_{pd.Timestamp.today():%Y%m%d}.parquet"
    df.to_parquet(out, index=False)
    print(f"Saved {len(df):,} rows to {out}")
