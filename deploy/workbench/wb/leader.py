# -*- coding: utf-8 -*-
"""
S3 核心龙头筛选（L3，嵌入 Z哥 B1/B2）

在 L2 候选板块内筛选核心龙头：
  MA20/60 向上 + 相对强度领先 + 人气改善 + 放量突破缩量回踩
  叠加 B1（KDJ大负值+缩量+振幅+站线）B2（两阳夹一阴）信号。

纯函数：输入个股日线 + 板块日线 + 人气数据，输出龙头候选 + 命中条件清单。
"""
from __future__ import annotations

import pandas as pd

from . import indicators as ind
from .config import DEFAULTS


def _ma_dir(df: pd.DataFrame, n: int) -> str:
    return ind.ma_direction(df["close"], n)


def _breakout_pullback(df: pd.DataFrame, vol_mult: float, shrink_mult: float) -> dict:
    """
    识别「放量突破 + 缩量回踩」量价结构：
      放量突破日 = 成交量 ≥ 前N日均量 × vol_mult 且 创N日新高；
      缩量回踩日 = 其后某日 成交量 ≤ 突破日 × shrink_mult。
    """
    if df is None or len(df) < 25:
        return {"found": False, "reason": "数据不足"}
    vol = df["volume"].astype(float)
    close = df["close"].astype(float)
    base = vol.rolling(20).mean().shift(1)
    new_high = close >= close.rolling(20).max()
    breakout = (vol >= base * vol_mult) & new_high

    # 找最近一次突破，之后是否有缩量回踩
    for i in range(len(df) - 1, -1, -1):
        if bool(breakout.iloc[i]):
            bk_vol = float(vol.iloc[i])
            for j in range(i + 1, len(df)):
                if float(vol.iloc[j]) <= bk_vol * shrink_mult:
                    return {"found": True, "breakout_date": str(df["date"].iloc[i]),
                            "pullback_date": str(df["date"].iloc[j]),
                            "breakout_vol": float(bk_vol),
                            "pullback_vol": float(vol.iloc[j])}
            return {"found": False, "reason": "突破后未缩量回踩"}
    return {"found": False, "reason": "近20日无放量突破"}


def leader_analysis(stock_df: pd.DataFrame, board_df: pd.DataFrame,
                    hot_rank_now: int | None = None, hot_rank_prev: int | None = None,
                    params: dict | None = None) -> dict:
    """
    龙头分析：返回 candidate 是否满足 + 命中条件清单（透明可解释）。
    hot_rank_now/prev：人气榜当前/昨日排名（None=不在榜，用 999 表示）。
    """
    p = params or DEFAULTS
    vol_mult = p.get("leader.vol_breakout_mult", 1.5)
    shrink_mult = p.get("leader.vol_shrink_mult", 0.7)
    rs_n = p.get("leader.rs_n", 20)

    if stock_df is None or len(stock_df) < 25:
        return {"candidate": False, "reason": "个股数据不足", "checks": {}}

    ma20_dir = _ma_dir(stock_df, 20)
    ma60_dir = _ma_dir(stock_df, 60)
    rs = ind.relative_strength(stock_df, board_df, rs_n) if board_df is not None and len(board_df) > rs_n else None

    # 人气改善：排名上升（数值变小）或从榜外进榜
    hot_now = 999 if hot_rank_now is None else hot_rank_now
    hot_prev = 999 if hot_rank_prev is None else hot_rank_prev
    hot_improve = hot_now < hot_prev

    bp = _breakout_pullback(stock_df, vol_mult, shrink_mult)
    b1 = ind.b1_signal(stock_df)
    b2 = ind.b2_signal(stock_df)

    checks = {
        "ma20_up": ma20_dir == "up",
        "ma60_up": ma60_dir == "up",
        "rs_positive": rs is not None and rs > 0,
        "hot_improve": hot_improve,
        "breakout_pullback": bp.get("found", False),
        "b1_signal": b1.get("triggered", False),
        "b2_signal": b2.get("triggered", False),
    }

    # 龙头硬条件：MA20/60 向上 + RS 为正 + 放量突破缩量回踩
    core = checks["ma20_up"] and checks["ma60_up"] and \
           checks["rs_positive"] and checks["breakout_pullback"]
    # 加分：人气改善 或 B1/B2 信号
    candidate = core and (checks["hot_improve"] or checks["b1_signal"] or checks["b2_signal"])

    return {
        "candidate": candidate,
        "reason": "命中龙头硬条件" if candidate else
                  "、".join(k for k, v in checks.items() if not v) or "OK",
        "checks": checks,
        "values": {
            "ma20_dir": ma20_dir, "ma60_dir": ma60_dir,
            "rs": round(rs, 2) if rs is not None else None,
            "hot_rank": hot_rank_now, "hot_rank_prev": hot_rank_prev,
            "breakout": bp, "b1": b1, "b2": b2,
        },
    }
