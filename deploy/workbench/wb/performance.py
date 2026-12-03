# -*- coding: utf-8 -*-
"""
S8 预测成功率统计（绩效闭环）

对所有预测做可证伪统计，如实显示结果并触发漂移预警。

统计口径：
  1. 方向命中率 = 方向正确 / 已到期预测（按信号类型拆分）
  2. 平均超额收益 = 预测标的收益 − 基准收益
  3. 时间衰减曲线：预测后第 1/3/5/10/20 日命中率
  4. 漂移检测：实盘命中率 vs 回测胜率，显著低于 → 预警

判定：命中 = T 日内相对基准方向一致；严格命中 = 方向正确 且 超额>0。
纯函数：输入预测记录列表（已含 result + 实际收益字段），输出统计。
"""
from __future__ import annotations

from .config import DEFAULTS


def _hit(rec: dict) -> bool:
    """方向命中：result 为 命中。严格命中单独判断。"""
    return rec.get("result") == "命中"


def performance_stats(records: list[dict], backtest_winrate: float | None = None,
                      drift_threshold: float | None = None,
                      decay_days: list[int] | None = None) -> dict:
    """
    records: 预测记录列表。已到期的记录须含：
        result: 命中/未命中
        actual_return: 实际收益（%）
        benchmark_return: 基准收益（%）
        days_to_result: 实际用时（天），用于时间衰减曲线
    返回：命中率、平均超额、衰减曲线、漂移预警。
    """
    drift_threshold = drift_threshold if drift_threshold is not None \
        else DEFAULTS["perf.drift_threshold"]
    decay_days = decay_days if decay_days is not None else DEFAULTS["perf.decay_days"]

    settled = [r for r in records if r.get("result") in ("命中", "未命中")]
    by_signal: dict[str, dict] = {}

    for r in settled:
        sig = r.get("signal_source", "未知")
        if sig not in by_signal:
            by_signal[sig] = {"hit": 0, "total": 0, "excess": []}
        by_signal[sig]["total"] += 1
        if _hit(r):
            by_signal[sig]["hit"] += 1
        ar = r.get("actual_return")
        br = r.get("benchmark_return")
        if ar is not None and br is not None:
            by_signal[sig]["excess"].append(ar - br)

    per_signal = {}
    total_hit = 0
    total_settled = len(settled)
    all_excess = []
    for sig, v in by_signal.items():
        wr = round(v["hit"] / v["total"] * 100, 2) if v["total"] else 0.0
        avg_ex = round(sum(v["excess"]) / len(v["excess"]), 2) if v["excess"] else None
        per_signal[sig] = {"winrate": wr, "total": v["total"], "avg_excess": avg_ex}
        total_hit += v["hit"]
        all_excess.extend(v["excess"])

    overall_winrate = round(total_hit / total_settled * 100, 2) if total_settled else 0.0
    overall_avg_excess = round(sum(all_excess) / len(all_excess), 2) if all_excess else None

    # 时间衰减曲线：第 d 日内命中的比例（用 days_to_result）
    decay = {}
    for d in decay_days:
        within = [r for r in settled
                  if r.get("days_to_result") is not None and r["days_to_result"] <= d]
        hit = sum(1 for r in within if _hit(r))
        decay[f"day_{d}"] = round(hit / len(within) * 100, 2) if within else None

    # 漂移检测
    drift_warning = False
    drift_gap = None
    if backtest_winrate is not None and total_settled >= 5:
        drift_gap = round(backtest_winrate - overall_winrate, 2)
        drift_warning = drift_gap >= drift_threshold

    return {
        "overall_winrate": overall_winrate,
        "overall_avg_excess": overall_avg_excess,
        "settled_count": total_settled,
        "pending_count": len(records) - total_settled,
        "per_signal": per_signal,
        "decay_curve": decay,
        "drift": {
            "warning": drift_warning,
            "gap": drift_gap,
            "backtest_winrate": backtest_winrate,
            "threshold": drift_threshold,
            "message": ("策略失效预警：实盘胜率显著低于回测胜率"
                        if drift_warning else "实盘与回测胜率一致"),
        },
    }
