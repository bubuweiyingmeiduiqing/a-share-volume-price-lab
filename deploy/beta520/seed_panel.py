#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把逐只新浪 hfq CSV 合并成日常运行的 panel.csv.gz。

一次性在本地/有历史数据的机器上跑：
  python3 seed_panel.py --sina-dir ../../野哥520战法/data/sina --end 2026-12-22 --rows 150
然后把 panel.csv.gz 放到 VPS 的 ~/beta520/cache/。
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from config import UNIVERSE_FILE

COLS = ["date", "open", "high", "low", "close", "volume", "amount"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sina-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--end", default="")
    ap.add_argument("--rows", type=int, default=150)
    ap.add_argument("--universe", default=str(UNIVERSE_FILE))
    args = ap.parse_args()

    sina = Path(args.sina_dir)
    uni = pd.read_csv(args.universe, dtype={"code": str})
    uni["code"] = uni["code"].str.zfill(6)
    frames = []
    for code in uni["code"]:
        p = sina / f"{code}.csv"
        if not p.exists():
            continue
        df = pd.read_csv(p)
        if "date" not in df.columns:
            continue
        for c in COLS:
            if c not in df.columns:
                df[c] = 0.0
        df = df[COLS].copy()
        df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        if args.end:
            df = df[df["date"] <= args.end]
        df = df.tail(args.rows)
        if df.empty:
            continue
        df.insert(0, "code", code)
        frames.append(df)
    if not frames:
        raise SystemExit("没有可写入的数据")
    out = pd.concat(frames, ignore_index=True)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(args.out, index=False, compression="gzip")
    print(f"panel rows={len(out)} codes={out['code'].nunique()} end={out['date'].max()} -> {args.out}")


if __name__ == "__main__":
    main()
