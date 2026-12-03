# -*- coding: utf-8 -*-
"""
S1 情绪温度计门控（L1 大盘环境）

合成 0-100 情绪温度，输出手紧/中性/手松门控。
纯函数：输入 5 项基础数据（dict），输出温度 + 门控 + 依据。

门控铁律（AC-S1.4）：
  阈值 H/L/X/Y 未回测标定前（值为 None），只输出温度值，
  gate = "待标定"，绝不输出手紧/手松结论。
"""
from __future__ import annotations

from typing import Any

from .config import DEFAULTS


def _clamp(x: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, x))


def _score_limit_height(height: float | None) -> float:
    """连板高度 -> 0-100（8 板 = 100）。"""
    if height is None:
        return None
    return _clamp(height / 8.0 * 100.0)


def _score_adv_dec(ratio: float | None) -> float:
    """涨跌比 -> 0-100（0.5=0 分，2.0=100 分，线性）。"""
    if ratio is None:
        return None
    return _clamp((ratio - 0.5) / 1.5 * 100.0)


def _score_limit_counts(zt: int | None, dt: int | None) -> float:
    """涨停/跌停家数 -> 0-100（涨停 100 家=100 分；跌停 50 家扣 100 分）。"""
    if zt is None and dt is None:
        return None
    zt = zt or 0
    dt = dt or 0
    return _clamp(_clamp(zt / 100.0 * 100.0) - _clamp(dt / 50.0 * 100.0))


def _score_break_rate(rate: float | None) -> float:
    """炸板率 -> 0-100（越低越好：0% = 100，100% = 0）。"""
    if rate is None:
        return None
    return _clamp((1.0 - rate) * 100.0)


def _score_amount(amount: float | None) -> float:
    """两市成交额 -> 0-100（1万亿=0 分，2万亿=100 分，线性）。"""
    if amount is None:
        return None
    return _clamp((amount / 2.0e12 - 0.5) / 0.5 * 100.0)


def sentiment_temperature(fields: dict[str, Any],
                          weights: dict[str, float] | None = None,
                          params: dict[str, Any] | None = None) -> dict:
    """
    输入 fields（含 5 项，可为 None 表示缺失）：
        limit_height  连板高度
        adv_dec_ratio 涨跌比（上涨家数/下跌家数）
        zt_count      涨停家数
        dt_count      跌停家数
        break_rate    炸板率
        amount        两市成交额
    返回：temperature + gate + scores + 各项明细（含来源时间，来源由调用方注入）。
    """
    w = weights or {
        "limit_height": DEFAULTS["sentiment.weight_limit_height"],
        "adv_dec": DEFAULTS["sentiment.weight_adv_dec"],
        "limit_counts": DEFAULTS["sentiment.weight_limit_counts"],
        "break_rate": DEFAULTS["sentiment.weight_break_rate"],
        "amount": DEFAULTS["sentiment.weight_amount"],
    }
    p = params or DEFAULTS

    scores = {
        "limit_height": _score_limit_height(fields.get("limit_height")),
        "adv_dec": _score_adv_dec(fields.get("adv_dec_ratio")),
        "limit_counts": _score_limit_counts(fields.get("zt_count"),
                                            fields.get("dt_count")),
        "break_rate": _score_break_rate(fields.get("break_rate")),
        "amount": _score_amount(fields.get("amount")),
    }

    # 加权求和：缺失项跳过，权重按剩余项归一化（缺失不编数，但其余照常算）
    temp = 0.0
    wsum = 0.0
    for k, s in scores.items():
        if s is not None:
            temp += s * w[k]
            wsum += w[k]
    temperature = round(temp / wsum, 2) if wsum > 0 else None

    # 门控（未标定保护）
    H = p.get("sentiment.gate_H")
    L = p.get("sentiment.gate_L")
    X = p.get("sentiment.gate_X")
    Y = p.get("sentiment.gate_Y")
    height = fields.get("limit_height")

    if None in (H, L, X, Y) or temperature is None:
        gate = "待标定"
        gate_reason = "阈值 H/L/X/Y 未回测标定，仅输出温度，不下门控结论"
    elif temperature >= H and height is not None and height >= X:
        gate = "手松"
        gate_reason = f"温度 {temperature} ≥ {H} 且 连板高度 {height} ≥ {X}"
    elif temperature <= L or (height is not None and height <= Y):
        gate = "手紧"
        gate_reason = f"温度 {temperature} ≤ {L} 或 连板高度 {height} ≤ {Y}"
    else:
        gate = "中性"
        gate_reason = f"温度 {temperature} 介于 {L}~{H}，连板 {height} 介于 {Y}~{X}"

    return {
        "temperature": temperature,
        "gate": gate,
        "gate_reason": gate_reason,
        "scores": {k: (round(v, 2) if v is not None else None)
                   for k, v in scores.items()},
        "weights": w,
        "fields": fields,
    }
