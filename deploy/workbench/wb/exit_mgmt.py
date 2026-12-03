# -*- coding: utf-8 -*-
"""
S5 持股与退出（L5，嵌入 Z哥 S1/滴滴）

四态（趋势延续/放量滞涨/走弱/失效）+ S1/滴滴退出信号 + 明确退出价位。
纯函数：输入日线 + 持仓成本，输出状态标签 + 退出信号 + 退出价。
"""
from __future__ import annotations

import pandas as pd

from . import indicators as ind
from .config import DEFAULTS

STATE_CN = {
    "TREND": "趋势延续",
    "STALL": "放量滞涨",
    "WEAK": "走弱",
    "FAIL": "失效",
}


def holding_exit(daily_df: pd.DataFrame, cost: float | None = None,
                 params: dict | None = None) -> dict:
    """
    持股退出判定。cost：持仓成本（None 则不计算盈亏）。
    返回：state + state_cn + exit_signal + exit_price + pnl。
    """
    p = params or DEFAULTS
    s1_vol = p.get("exit.s1_vol_min", 1.5)
    s1_body = p.get("exit.s1_body_min", -5.0)

    # 用参数覆盖 indicators 的默认阈值
    base = ind.holding_state(daily_df)

    # 重新用配置阈值算 S1（确保参数可配置）
    s1 = ind.s1_signal(daily_df, vol_min=s1_vol, body_min=s1_body)
    didi = ind.didi_signal(daily_df)

    exit_signal = None
    exit_price = None
    if s1["triggered"]:
        exit_signal, exit_price = "S1", round(float(daily_df["close"].iloc[-1]), 2)
    elif didi["triggered"]:
        exit_signal, exit_price = "滴滴", didi["exit_price"]

    pnl = None
    if cost is not None and cost > 0:
        close = float(daily_df["close"].iloc[-1])
        pnl = round((close - cost) / cost * 100, 2)

    return {
        "state": base["state"],
        "state_cn": STATE_CN.get(base["state"], base["state"]),
        "exit_signal": exit_signal,
        "exit_price": exit_price,
        "pnl_pct": pnl,
        "cost": cost,
        "values": base["values"],
        "s1": {"triggered": s1["triggered"], "checks": s1["checks"]},
        "didi": {"triggered": didi["triggered"], "exit_price": didi["exit_price"]},
    }
