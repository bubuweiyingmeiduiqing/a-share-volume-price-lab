"""Audit Eastmoney allA hfq vs Sina hfq for a sample of stocks.

The 520 backtest initially used 投研团队/data/allA (Eastmoney hfq).  We found
that its hfq/raw ratio is not a step function: daily returns differ from raw
by ~0.2-0.6%/day for some names.  This script quantifies the discrepancy on a
random sample and writes results/data_audit.csv.
"""
from __future__ import annotations

import random
from pathlib import Path

import numpy as np
import pandas as pd

OUT = Path(__file__).resolve().parent
ROOT = OUT.parent
ALL_A = ROOT / "投研团队" / "data" / "allA"
SINA = OUT / "data" / "sina"


def main():
    files = sorted(SINA.glob("*.csv"))
    random.seed(20261223)
    sample = random.sample(files, min(80, len(files)))
    rows = []
    for p in sample:
        code = p.stem
        a = ALL_A / f"{code}.csv"
        if not a.exists():
            continue
        try:
            s = pd.read_csv(p, usecols=["date", "close"]).rename(columns={"close": "close_sina"})
            e = pd.read_csv(a, usecols=["date", "close"]).rename(columns={"close": "close_allA"})
            m = s.merge(e, on="date").dropna()
            if len(m) < 100:
                continue
            r_s = m["close_sina"].pct_change()
            r_e = m["close_allA"].pct_change()
            d = (r_e - r_s).dropna()
            ratio = m["close_allA"] / m["close_sina"]
            rows.append(dict(code=code, rows=len(m), mean_abs_ret_diff=round(d.abs().mean(), 6),
                             max_abs_ret_diff=round(d.abs().max(), 4),
                             ratio_unique=int(ratio.round(4).nunique()),
                             ratio_range=round(float(ratio.max() / ratio.min()), 3)))
        except Exception:
            continue
    out = pd.DataFrame(rows)
    out.to_csv(OUT / "results" / "data_audit.csv", index=False)
    print(out.describe().round(4).to_string())
    print("\nworst 10 by mean abs daily return difference:")
    print(out.nlargest(10, "mean_abs_ret_diff").to_string(index=False))


if __name__ == "__main__":
    main()
