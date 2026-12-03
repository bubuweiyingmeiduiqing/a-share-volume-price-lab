# -*- coding: utf-8 -*-
"""
S4 首踩5日线 + 15分钟KDJ（L4 精准择时，嵌入 5日线战法）

L4 信号 = 5日线战法触发 AND 首次回踩5日线 AND 15分钟KDJ低位金叉(D信号)
三者 AND，缺一不触发。输出首仓 ≤10% 建议。

纯函数：输入日线 + 15分钟K线，输出信号 + 明细。
"""
from __future__ import annotations

import pandas as pd

from . import indicators as ind
from .config import DEFAULTS


def kdj_d_signal(min_df: pd.DataFrame, d_thresh: float = 30.0, n: int = 9) -> dict:
    """15分钟 KDJ(9,3,3) 低位金叉（D信号）。"""
    if min_df is None or len(min_df) < n:
        return {"triggered": False, "reason": "分钟数据不足"}
    kdj = ind.kdj_cross(min_df, n)
    cross = bool(kdj["kdj_cross_low"].iloc[-1])
    d = float(kdj["D"].iloc[-1])
    k = float(kdj["K"].iloc[-1])
    return {
        "triggered": cross,
        "reason": "OK" if cross else f"D={d:.1f} 未低位金叉",
        "values": {"K": round(k, 2), "D": round(d, 2),
                   "J": round(float(kdj["J"].iloc[-1]), 2),
                   "cross_time": str(min_df["时间"].iloc[-1]) if "时间" in min_df.columns else None},
    }


def first_pullback_signal(daily_df: pd.DataFrame, min_df: pd.DataFrame | None = None,
                          params: dict | None = None) -> dict:
    """
    L4 首踩信号组合判定。
    daily_df：日线（含 date/open/high/low/close/volume/pct）
    min_df：15分钟K线（含 时间/open/high/low/close），可选
    """
    p = params or DEFAULTS
    close_pct = p.get("pullback.close_pct", 5.5)
    vol_min = p.get("pullback.vol_min", 1.80)
    stop_loss = p.get("pullback.stop_loss", 15.0)
    force_exit = p.get("pullback.force_exit_days", 30)
    d_thresh = p.get("pullback.kdj_d_thresh", 30.0)
    first_pos = p.get("pullback.first_position", 0.10)

    if daily_df is None or len(daily_df) < 25:
        return {"triggered": False, "reason": "日线数据不足"}

    ma5 = ind.ma5_strategy(daily_df, vol_min=vol_min, close_pct=close_pct,
                           stop_loss=stop_loss)
    fp = ind.first_pullback_ma5(daily_df, close_pct=close_pct)
    kdj = kdj_d_signal(min_df, d_thresh) if min_df is not None else {"triggered": False, "reason": "无分钟数据"}

    checks = {
        "ma5_strategy": ma5.get("triggered", False),
        "first_pullback": fp.get("triggered", False),
        "kdj_d_signal": kdj.get("triggered", False),
    }
    triggered = all(checks.values())

    return {
        "triggered": triggered,
        "reason": "OK" if triggered else
                  "、".join(k for k, v in checks.items() if not v) or "OK",
        "checks": checks,
        "first_position_pct": round(first_pos * 100, 1),
        "first_position_note": f"首仓 ≤ {round(first_pos*100)}%（非投资建议）",
        "stop_loss_pct": stop_loss,
        "force_exit_days": force_exit,
        "values": {"ma5": ma5.get("values"), "first_pullback": fp.get("values"),
                   "kdj": kdj.get("values")},
    }
