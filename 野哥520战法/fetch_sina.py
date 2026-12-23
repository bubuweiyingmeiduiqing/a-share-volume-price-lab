"""Fetch clean hfq daily history for the 520 universe from Sina.

Why: the pre-existing 投研团队/data/allA/*.csv (Eastmoney hfq) has daily
return noise relative to raw prices (mean |diff| ~0.2-0.6%/day for some
stocks).  Sina hfq is internally consistent (ratio hfq/raw is a step
function that changes only on corporate-action dates).

Output: data/sina/{code}.csv  (date, open, high, low, close, volume, amount)
Delisted names are taken from 投研团队/data/delisted (baostock hfq) and are
not re-fetched; they are merged later.  Resumable.
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import akshare as ak
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(__file__).resolve().parent
ALL_A = ROOT / "投研团队" / "data" / "allA"
DELISTED = ROOT / "投研团队" / "data" / "delisted"
DEST = OUT / "data" / "sina"
START, END = "20140101", "20261222"


def prefix(code: str) -> str:
    if code.startswith("6"):
        return "sh"
    if code.startswith(("920", "83", "87", "88", "43")):
        return "bj"
    return "sz"


def fetch(code: str):
    path = DEST / f"{code}.csv"
    if path.exists() and path.stat().st_size > 200:
        return code, "cached"
    last = ""
    for attempt in range(3):
        try:
            df = ak.stock_zh_a_daily(symbol=prefix(code) + code, start_date=START,
                                     end_date=END, adjust="hfq")
            if df is None or df.empty:
                return code, "empty"
            df = df.rename(columns={"date": "date", "open": "open", "high": "high",
                                    "low": "low", "close": "close", "volume": "volume",
                                    "amount": "amount"})
            df = df[["date", "open", "high", "low", "close", "volume", "amount"]].copy()
            df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
            df = df.dropna(subset=["close"]).drop_duplicates("date").sort_values("date")
            df.to_csv(path, index=False)
            return code, "ok"
        except Exception as exc:  # noqa: BLE001
            last = f"{type(exc).__name__}:{str(exc)[:60]}"
            time.sleep(1.5 + attempt * 1.5)
    return code, f"fail:{last}"


def main() -> None:
    DEST.mkdir(parents=True, exist_ok=True)
    delisted = {p.stem for p in DELISTED.glob("*.csv")}
    codes = sorted(p.stem for p in ALL_A.glob("*.csv") if p.stem not in delisted)
    print("current codes to fetch", len(codes), "delisted", len(delisted), flush=True)
    ok = cached = fails = 0
    fail_list = []
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(fetch, c): c for c in codes}
        for i, fut in enumerate(as_completed(futs), 1):
            code, status = fut.result()
            if status == "ok":
                ok += 1
            elif status == "cached":
                cached += 1
            else:
                fails += 1
                fail_list.append((code, status))
            if i % 200 == 0:
                print(f"{i}/{len(codes)} ok={ok} cached={cached} fails={fails} t={time.time()-t0:.0f}s", flush=True)
    print(f"DONE ok={ok} cached={cached} fails={fails} t={time.time()-t0:.0f}s", flush=True)
    print("FAILS", fail_list[:40], flush=True)


if __name__ == "__main__":
    main()
