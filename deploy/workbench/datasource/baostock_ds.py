# -*- coding: utf-8 -*-
"""
baostock 数据源封装 —— 日线（前复权）供 MA20/黄白线/KDJ 等计算。
返回 DataPoint（source=baostock，as_of=最新交易日）。
"""
from __future__ import annotations

import pandas as pd

from .base import DataPoint, missing, now_str

SOURCE_BS = "baostock"


def _bs_code(code: str) -> str:
    code = str(code).zfill(6)
    if code.startswith("6"):
        return "sh." + code
    if code.startswith(("0", "3")):
        return "sz." + code
    return "bj." + code


def daily_qfq(code: str, start: str, end: str) -> DataPoint:
    """前复权日线。字段：date/open/high/low/close/volume/amount/pct/turnover。"""
    as_of = now_str()
    try:
        import baostock as bs
        lg = bs.login()
        if lg.error_code != "0":
            dp = missing(SOURCE_BS, as_of)
            dp.meta["error"] = lg.error_msg
            return dp
        rs = bs.query_history_k_data_plus(
            _bs_code(code),
            "date,open,high,low,close,volume,amount,pctChg,turn",
            start_date=start, end_date=end, frequency="d", adjustflag="2")
        rows = []
        while rs.error_code == "0" and rs.next():
            rows.append(rs.get_row_data())
        bs.logout()
        df = pd.DataFrame(rows, columns=["date", "open", "high", "low", "close",
                                         "volume", "amount", "pct", "turnover"])
        for c in ("open", "high", "low", "close", "volume", "amount", "pct", "turnover"):
            df[c] = pd.to_numeric(df[c], errors="coerce")
        dp = DataPoint(df, SOURCE_BS, as_of)
        dp.meta["last_date"] = df["date"].iloc[-1] if len(df) else None
        return dp
    except Exception as e:  # noqa: BLE001
        dp = missing(SOURCE_BS, as_of)
        dp.meta["error"] = f"{type(e).__name__}: {str(e)[:80]}"
        return dp
