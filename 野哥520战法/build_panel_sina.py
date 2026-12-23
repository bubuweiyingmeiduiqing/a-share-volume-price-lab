"""Build the 520 panel from clean Sina hfq data (+ baostock hfq for delisted).

Source precedence:
  * current names  -> data/sina/{code}.csv   (Sina hfq, clean step-factor)
  * delisted names -> 投研团队/data/delisted/{code}.csv (baostock hfq)

Cleaning: drop non-positive OHLC or |daily ret| > 35%.  Delisted names are
kept, which reduces (but does not eliminate) survivorship bias.

Output: data/panel_sina.parquet, data/excluded_sina.csv, data/panel_sina_meta.json
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

OUT = Path(__file__).resolve().parent
DATA = OUT / "data"
ROOT = OUT.parent
DELISTED = ROOT / "投研团队" / "data" / "delisted"
ALL_A = ROOT / "投研团队" / "data" / "allA"
EXTREME_RET = 0.35


def board_limit(code: str) -> float:
    if code.startswith(("300", "301", "688")):
        return 0.20
    if code.startswith(("920", "83", "87", "88", "43")):
        return 0.30
    return 0.10


def main() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    cal = pd.read_csv(DATA / "index_sh000300.csv", usecols=["date"])
    cal["date"] = pd.to_datetime(cal["date"])
    cal = cal[cal["date"] >= "2014-01-01"].reset_index(drop=True)
    cal["session"] = np.arange(len(cal))
    cal_map = dict(zip(cal["date"].dt.strftime("%Y-%m-%d"), cal["session"]))

    codes = pd.read_csv(ROOT / "投研团队" / "data" / "allA_codes.csv", dtype={"code": str})
    codes["code"] = codes["code"].str.zfill(6)
    name_map = dict(zip(codes["code"], codes["name"]))

    delisted = {p.stem for p in DELISTED.glob("*.csv")}
    all_codes = sorted({p.stem for p in ALL_A.glob("*.csv")} | delisted)
    rows, excluded, missing = [], [], []
    for n, code in enumerate(all_codes, 1):
        sina_path = DATA / "sina" / f"{code}.csv"
        src = sina_path if code not in delisted else DELISTED / f"{code}.csv"
        if not src.exists():
            missing.append(code)
            continue
        df = pd.read_csv(src, usecols=["date", "open", "high", "low", "close", "volume", "amount"])
        if df.empty:
            excluded.append((code, "empty"))
            continue
        df["date"] = pd.to_datetime(df["date"])
        df = df.sort_values("date").drop_duplicates("date").reset_index(drop=True)
        ohlc = df[["open", "high", "low", "close"]]
        if (ohlc <= 0).any().any():
            excluded.append((code, "non_positive_price"))
            continue
        ret = df["close"].pct_change()
        if (ret.abs() > EXTREME_RET).any():
            excluded.append((code, "extreme_daily_return"))
            continue
        df["ret"] = ret
        df["session"] = df["date"].dt.strftime("%Y-%m-%d").map(cal_map)
        df = df.dropna(subset=["session"]).copy()
        if df.empty:
            excluded.append((code, "no_calendar_match"))
            continue
        df["session"] = df["session"].astype(int)

        df["ma5"] = df["close"].rolling(5).mean()
        df["ma20"] = df["close"].rolling(20).mean()
        df["ma5_up"] = df["ma5"] > df["ma5"].shift(1)
        df["ma5_dn"] = df["ma5"] < df["ma5"].shift(1)
        df["ma20_dn"] = df["ma20"] < df["ma20"].shift(1)
        df["ma20_up"] = df["ma20"] > df["ma20"].shift(1)
        df["ma20_s3"] = df["ma20"] / df["ma20"].shift(3) - 1.0
        df["dev"] = df["ma20"] / df["ma5"] - 1.0
        df["vol_mean5_prev"] = df["volume"].rolling(5).mean().shift(1)
        df["volr"] = df["volume"] / df["vol_mean5_prev"].replace(0, np.nan)
        df["dd20"] = df["close"] / df["high"].rolling(20).max() - 1.0
        df["absret_max3"] = df["ret"].abs().rolling(3).max()
        df["range3"] = df["high"].rolling(3).max() / df["low"].rolling(3).min() - 1.0
        df["upret3"] = df["ret"].rolling(3).max()
        df["downret3"] = df["ret"].rolling(3).min()
        df["gap_sessions"] = df["session"].diff()
        df["gap_gt5"] = (df["gap_sessions"] > 5).astype(int)
        df["gap_count20"] = df["gap_gt5"].rolling(20).sum()
        df["hist"] = np.arange(1, len(df) + 1)
        df["open_ret"] = df["open"] / df["close"].shift(1) - 1.0
        df["limit"] = board_limit(code)
        df["code"] = code
        df["name"] = name_map.get(code, "")
        df["source"] = "delisted" if code in delisted else "sina"

        keep = [
            "code", "name", "date", "session", "hist", "open", "high", "low", "close",
            "volume", "amount", "ret", "open_ret", "limit", "ma5", "ma20", "ma5_up",
            "ma5_dn", "ma20_dn", "ma20_up", "ma20_s3", "dev", "volr", "dd20",
            "absret_max3", "range3", "upret3", "downret3", "gap_count20", "source",
        ]
        rows.append(df[keep])
        if n % 500 == 0:
            print(f"  {n}/{len(all_codes)}", flush=True)

    panel = pd.concat(rows, ignore_index=True)
    for c in ["open", "high", "low", "close", "volume", "amount", "ret", "open_ret",
              "ma5", "ma20", "ma20_s3", "dev", "volr", "dd20", "absret_max3",
              "range3", "upret3", "downret3"]:
        panel[c] = panel[c].astype("float64")
    panel["session"] = panel["session"].astype("int32")
    panel["hist"] = panel["hist"].astype("int32")
    panel["gap_count20"] = panel["gap_count20"].astype("float32")
    panel["limit"] = panel["limit"].astype("float32")

    panel.to_parquet(DATA / "panel_sina.parquet", index=False, compression="zstd")
    pd.DataFrame(excluded, columns=["code", "reason"]).to_csv(DATA / "excluded_sina.csv", index=False)
    meta = {
        "source": "Sina hfq for current names + baostock hfq for delisted names",
        "universe_codes": len(all_codes),
        "kept_stocks": int(panel["code"].nunique()),
        "excluded": len(excluded),
        "missing": len(missing),
        "missing_sample": missing[:20],
        "rows": int(len(panel)),
        "start": str(panel["date"].min().date()),
        "end": str(panel["date"].max().date()),
        "current_rows_end": str(panel[panel["source"] == "sina"]["date"].max().date()),
        "delisted_rows_end": str(panel[panel["source"] == "delisted"]["date"].max().date()),
        "min_history_filter": 60,
        "extreme_ret_filter": EXTREME_RET,
        "note": "clean hfq step-factor data; delisted names included; no historical ST flag",
    }
    (DATA / "panel_sina_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2))
    print(json.dumps(meta, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
