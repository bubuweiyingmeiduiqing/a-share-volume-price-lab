"""Truncation check: recompute the final signal using only data up to T.

Random sample of final trades; for each, load the stock's daily file, truncate
at the signal date, recompute every entry condition from scratch, and check
that the next-session entry open equals the recorded entry price.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

import core
from run_final import OPT

OUT = Path(__file__).resolve().parent
ROOT = OUT.parent


def load_stock(code: str) -> pd.DataFrame:
    p = OUT / "data" / "sina" / f"{code}.csv"
    if not p.exists():
        p = ROOT / "投研团队" / "data" / "delisted" / f"{code}.csv"
    return pd.read_csv(p, usecols=["date", "open", "high", "low", "close", "volume", "amount"])


def main():
    panel = core.load_panel()
    market = core.load_market()
    p = core.Params(**OPT)
    tr, sig = core.generate_trades(panel, p, progress=False)
    tr, sig = core.apply_filters(tr, sig, market, p)
    sample = tr.sample(min(120, len(tr)), random_state=20261223)

    dates = sorted(pd.read_csv(OUT / "data" / "index_sh000300.csv", usecols=["date"])["date"])
    sess_map = {d: i for i, d in enumerate(dates)}

    mismatches = []
    checked = 0
    for _, row in sample.iterrows():
        code = row["code"]
        sig_date = pd.to_datetime(row["signal_date"]).strftime("%Y-%m-%d")
        df_full = load_stock(code)
        df_full["date"] = pd.to_datetime(df_full["date"]).dt.strftime("%Y-%m-%d")
        df_full = df_full.sort_values("date").reset_index(drop=True)
        df = df_full[df_full["date"] <= sig_date].reset_index(drop=True)
        if len(df) < 60:
            mismatches.append((code, sig_date, "short_history"))
            continue
        df["ret"] = df["close"].pct_change()
        df["session"] = df["date"].map(sess_map)
        df["ma5"] = df["close"].rolling(5).mean()
        df["ma20"] = df["close"].rolling(20).mean()
        df["dev"] = df["ma20"] / df["ma5"] - 1
        df["ma20_s3"] = df["ma20"] / df["ma20"].shift(3) - 1
        df["dd20"] = df["close"] / df["high"].rolling(20).max() - 1
        df["abs3"] = df["ret"].abs().rolling(3).max()
        df["range3"] = df["high"].rolling(3).max() / df["low"].rolling(3).min() - 1
        df["up3"] = df["ret"].rolling(3).max()
        df["vol20"] = df["ret"].rolling(20).std()
        df["gap"] = df["session"].diff()
        df["gap20"] = (df["gap"] > 5).astype(int).rolling(20).sum()
        r = df.iloc[-1]
        ok = (
            r["ma5"] > df["ma5"].iloc[-2]
            and r["ma20"] < df["ma20"].iloc[-2]
            and 0 <= r["dev"] <= p.dev_max
            and r["dd20"] <= p.dd20_min
            and r["abs3"] <= p.stab_max_abs_ret
            and r["range3"] <= p.stab_max_range
            and r["up3"] <= p.stab_max_up_ret
            and r["gap20"] <= p.max_gap_count20
            and len(df) >= p.min_history
            and r["ma20_s3"] >= p.ma20_s3_min
            and r["vol20"] <= p.max_vol20
        )
        checked += 1
        if not ok:
            mismatches.append((code, sig_date, "signal_condition"))
            continue
        # entry: next market session and open == recorded entry price
        nxt = dates[sess_map[sig_date] + 1]
        ent = df_full[df_full["date"] == nxt]
        if len(ent) == 0:
            mismatches.append((code, sig_date, "no_next_row"))
            continue
        if abs(float(ent["open"].iloc[0]) - float(row["entry_px"])) > 1e-6:
            mismatches.append((code, sig_date, "entry_px"))
        if int(row.get("batch_count", 0)) > 300:
            mismatches.append((code, sig_date, "batch_filter"))
        if not bool(row.get("mkt_above_ma200", False)):
            mismatches.append((code, sig_date, "market_filter"))

    out = dict(sample=len(sample), checked=checked, mismatches=mismatches[:20],
               n_mismatches=len(mismatches),
               note="all entry conditions recomputed from truncated Sina/baostock data; "
                    "entry must be next market session at the recorded open")
    (OUT / "results" / "lookahead_check.json").write_text(json.dumps(out, ensure_ascii=False, indent=2))
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
