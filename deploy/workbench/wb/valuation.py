# -*- coding: utf-8 -*-
"""
S11 估值周期（创业板 ETF 159915）

创业板指 PE(TTM) 分位 <10% 分批买入、>80% 分批卖出。
纯函数：输入 PE 序列 + 分位，输出买卖信号。

规则（已确认口径，分位统一对齐）：
  买入：PE≤30 → 1/3；PE≤26 或跌12% → 2/3；站白线且 PE≤40 → 满仓
  卖出：PE≥55/60/65 分批；PE>35 且回撤>25% 清仓
"""
from __future__ import annotations

import pandas as pd


def pe_percentile(pe_series: pd.Series, window: int | None = None) -> pd.Series:
    """
    计算 PE(TTM) 分位（0-100）。
    window=None 用全历史滚动分位；否则用 window 日滚动。
    """
    pe = pd.to_numeric(pe_series, errors="coerce")
    if window is None:
        return pe.rank(pct=True) * 100.0
    return pe.rolling(window, min_periods=window).rank(pct=True) * 100.0


def valuation_signal(pe_value: float, pe_pctl: float, prev_close: float | None = None,
                     close: float | None = None, bai: float | None = None) -> dict:
    """
    单日估值买卖信号。
    pe_value: 当前 PE(TTM)
    pe_pctl:  当前分位（0-100）
    prev_close/close: 用于「跌12%」判断
    bai: 白线值，用于「站白线」判断
    返回：action + 建议仓位 + 明细。
    """
    drawdown = None
    if prev_close is not None and close is not None and prev_close > 0:
        drawdown = (close - prev_close) / prev_close * 100

    buy_1 = pe_value <= 30
    buy_2 = pe_value <= 26 or (drawdown is not None and drawdown <= -12)
    buy_full = bai is not None and close is not None and close > bai and pe_value <= 40

    sell_1 = pe_value >= 55
    sell_2 = pe_value >= 60
    sell_3 = pe_value >= 65
    clear = pe_value > 35 and drawdown is not None and drawdown <= -25

    if sell_3 or clear:
        action, position = "清仓", 0.0
    elif sell_2:
        action, position = "卖出2/3", 1.0 / 3
    elif sell_1:
        action, position = "卖出1/3", 2.0 / 3
    elif buy_full:
        action, position = "满仓买入", 1.0
    elif buy_2:
        action, position = "买入2/3", 2.0 / 3
    elif buy_1:
        action, position = "买入1/3", 1.0 / 3
    else:
        action, position = "持有", None

    return {
        "action": action,
        "position": position,
        "pe_value": pe_value,
        "pe_percentile": round(pe_pctl, 2),
        "drawdown_pct": round(drawdown, 2) if drawdown is not None else None,
        "checks": {
            "buy_1": buy_1, "buy_2": buy_2, "buy_full": buy_full,
            "sell_1": sell_1, "sell_2": sell_2, "sell_3": sell_3, "clear": clear,
        },
    }
