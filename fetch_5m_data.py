"""Fetch 1 year of 5m candles from OKX history-candles API."""
import time
import requests
import pandas as pd
from datetime import datetime, timedelta, timezone

SYMBOL = "ETH-USDT-SWAP"
API_URL = "https://www.okx.com/api/v5/market/history-candles"
CACHE_FILE = "data/eth_5m_1year.csv"
DAYS = 400  # fetch more than 365 to be safe

def fetch_all():
    all_rows = {}
    end_time = datetime.now(timezone.utc).replace(tzinfo=None)
    start_target = end_time - timedelta(days=DAYS)
    start_ms = int(start_target.timestamp() * 1000)
    after_ms = int(end_time.timestamp() * 1000)

    print(f"Fetching ~{DAYS} days of 5m data from OKX...")
    print(f"Target: {start_target.isoformat()} to {end_time.isoformat()}")

    for batch in range(5000):
        params = {
            "instId": SYMBOL,
            "bar": "5m",
            "limit": 100,
            "after": str(after_ms),
        }

        for attempt in range(3):
            try:
                resp = requests.get(API_URL, params=params, timeout=30)
                data = resp.json()
                break
            except Exception as e:
                if attempt == 2:
                    raise
                time.sleep(1)

        if data.get("code") != "0":
            print(f"  Batch {batch+1}: error {data.get('code')} {data.get('msg')}")
            break

        candles = data["data"]
        if not candles:
            print(f"  Batch {batch+1}: no data")
            break

        added = 0
        newest = 0
        oldest = float("inf")
        for c in candles:
            ts = int(c[0])
            newest = max(newest, ts)
            oldest = min(oldest, ts)
            if ts not in all_rows:
                all_rows[ts] = c
                added += 1

        if batch <= 5 or batch % 50 == 0:
            print(f"  Batch {batch+1}: +{added} new, "
                  f"{datetime.fromtimestamp(oldest/1000).isoformat()} -> "
                  f"{datetime.fromtimestamp(newest/1000).isoformat()}, "
                  f"total={len(all_rows)}")

        if oldest <= start_ms:
            print("  Reached target start date.")
            break

        after_ms = oldest
        time.sleep(0.05)

    # Build DataFrame
    rows = sorted(all_rows.values(), key=lambda r: int(r[0]))
    df = pd.DataFrame(
        [[int(r[0]), r[1], r[2], r[3], r[4], r[5]] for r in rows],
        columns=["timestamp", "open", "high", "low", "close", "volume"],
    )
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
    df.set_index("timestamp", inplace=True)
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = df[col].astype(float)

    df.to_csv(CACHE_FILE)
    print(f"  Saved {len(df)} candles to {CACHE_FILE}")
    print(f"  Range: {df.index[0]} to {df.index[-1]}")
    return df

if __name__ == "__main__":
    fetch_all()
