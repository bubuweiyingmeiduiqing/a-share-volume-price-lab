# -*- coding: utf-8 -*-
"""
S2 板块 20 日线广度（L2 板块筛选）

广度 = 板块内「收盘站上 MA20」的个股占比。
纯函数：输入各成分股的收盘价序列，输出广度当前值 + 历史序列 + 区间判定。

停牌/无数据处理（AC-S2.1/S2.5）：
  rule=skip  无数据/停牌股剔除（不参与分母）
  rule=below 无数据/停牌股按「不站上」计入分母
"""
from __future__ import annotations

import pandas as pd

from .config import DEFAULTS


def _last_close_above_ma20(close: pd.Series, ma_n: int = 20) -> bool | None:
    """最新收盘是否站上 MA20。数据不足 -> None。"""
    c = pd.to_numeric(close, errors="coerce").dropna()
    if len(c) < ma_n:
        return None
    ma20 = c.rolling(ma_n).mean().iloc[-1]
    if pd.isna(ma20) or ma20 <= 0:
        return None
    return bool(c.iloc[-1] > ma20)


def breadth_current(closes: dict[str, pd.Series], ma_n: int = 20,
                    suspend_rule: str = "skip") -> dict:
    """
    计算板块广度当前值。
    closes: {code: close Series}
    返回 breadth + above_count + total + 明细（每只是否站上）。
    """
    above = 0
    total = 0
    skipped = []
    detail = {}
    for code, close in closes.items():
        r = _last_close_above_ma20(close, ma_n)
        if r is None:
            skipped.append(code)
            if suspend_rule == "below":
                total += 1
                detail[code] = False
            continue
        total += 1
        detail[code] = bool(r)
        if r:
            above += 1
    breadth = round(above / total * 100, 2) if total else None
    return {
        "breadth": breadth,
        "above_count": above,
        "total": total,
        "skipped": skipped,
        "detail": detail,
    }


def breadth_history(closes: dict[str, pd.Series], ma_n: int = 20,
                    suspend_rule: str = "skip") -> pd.Series:
    """
    广度历史序列（每个交易日）。返回以日期为索引的广度百分比 Series。
    各股日期对齐：取所有股票日期的并集。
    """
    frames = {}
    for code, close in closes.items():
        c = pd.to_numeric(close, errors="coerce").dropna()
        ma = c.rolling(ma_n).mean()
        above = c > ma
        frames[code] = above.rename(code)
    if not frames:
        return pd.Series(dtype=float)
    df = pd.DataFrame(frames)
    # 逐日：站上家数 / 有效家数
    valid = df.notna().sum(axis=1)
    above = df.fillna(False).sum(axis=1)
    if suspend_rule == "below":
        total = pd.Series(len(closes), index=df.index)
    else:
        total = valid
    breadth = (above / total * 100).round(2)
    breadth = breadth[total > 0]
    return breadth


def classify_zone(breadth: float | None, params: dict | None = None) -> dict:
    """
    区间判定：bottom（超跌买点，已标定=30%）/ top（见顶线，证伪不设）。
    支持「只标定 bottom、top 未标定」：广度≤bottom 判「回调区」，
    top 未标定时不下「见顶」结论，广度>bottom 一律「中性区」。
    """
    p = params or DEFAULTS
    top = p.get("breadth.top_pct")
    bottom = p.get("breadth.bottom_pct")
    if breadth is None:
        return {"zone": "待标定", "reason": "广度数据缺失"}
    # 超跌买点：广度 ≤ bottom（bottom 已标定）
    if bottom is not None and breadth <= bottom:
        return {"zone": "回调区", "reason": f"广度 {breadth}% ≤ 回调线 {bottom}%（超跌买点）"}
    # 见顶线：证伪不设 → 不下见顶结论
    if top is None:
        return {"zone": "中性区",
                "reason": f"广度 {breadth}% > 回调线 {bottom}%，见顶线未标定（高广度=动量非见顶）"}
    if breadth >= top:
        return {"zone": "见顶区", "reason": f"广度 {breadth}% ≥ {top}%"}
    return {"zone": "中性区", "reason": f"广度 {breadth}% 介于 {bottom}%~{top}%"}
