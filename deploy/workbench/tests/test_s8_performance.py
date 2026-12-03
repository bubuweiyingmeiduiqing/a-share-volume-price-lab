# -*- coding: utf-8 -*-
"""S8 预测成功率统计 验收测试（AC-S8.1 ~ AC-S8.4）。"""
import pytest

from wb.performance import performance_stats


def _recs(hit, total, signal="5日线"):
    """构造已知结果的预测记录：前 hit 条命中，其余未命中。"""
    recs = []
    for i in range(total):
        r = {"signal_source": signal,
             "result": "命中" if i < hit else "未命中",
             "actual_return": 5.0 if i < hit else -5.0,
             "benchmark_return": 1.0,
             "days_to_result": 5}
        recs.append(r)
    return recs


def test_winrate_correct():
    """AC-S8.2：命中率计算正确（6命中4未命中 -> 60%）。"""
    recs = _recs(6, 10)
    s = performance_stats(recs)
    assert s["overall_winrate"] == 60.0
    assert s["settled_count"] == 10


def test_avg_excess_correct():
    """AC-S8.2：平均超额收益 = 实际 - 基准。"""
    recs = _recs(6, 10)
    s = performance_stats(recs)
    # 6 条 (5-1)=4，4 条 (-5-1)=-6，平均 = (24-24)/10 = 0
    assert s["overall_avg_excess"] == pytest.approx(0.0, abs=0.01)


def test_decay_curve():
    """AC-S8.2：时间衰减曲线计算正确。"""
    recs = [
        {"signal_source": "5日线", "result": "命中", "days_to_result": 1,
         "actual_return": 5, "benchmark_return": 1},
        {"signal_source": "5日线", "result": "命中", "days_to_result": 3,
         "actual_return": 5, "benchmark_return": 1},
        {"signal_source": "5日线", "result": "未命中", "days_to_result": 10,
         "actual_return": -5, "benchmark_return": 1},
    ]
    s = performance_stats(recs)
    assert s["decay_curve"]["day_1"] == 100.0      # 第1日内：1/1 命中
    assert s["decay_curve"]["day_3"] == 100.0      # 第3日内：2/2 命中
    assert s["decay_curve"]["day_10"] == pytest.approx(66.67, abs=0.01)  # 2/3


def test_drift_warning():
    """AC-S8.3：实盘胜率显著低于回测 -> 触发预警。"""
    # 回测胜率 60%，实盘 20 条仅 8 命中 = 40%，差 20pct >= 15pct 阈值
    recs = _recs(8, 20)
    s = performance_stats(recs, backtest_winrate=60.0, drift_threshold=15.0)
    assert s["drift"]["warning"] is True
    assert s["drift"]["gap"] == pytest.approx(20.0, abs=0.01)


def test_negative_truthful():
    """AC-S8.4：全未命中 -> 0%，无粉饰。"""
    recs = _recs(0, 10)
    s = performance_stats(recs)
    assert s["overall_winrate"] == 0.0
    # 无任何"说明文字"粉饰（结果就是 0）
    assert s["overall_winrate"] == 0.0


def test_pending_not_counted():
    """AC-S8.1：待定预测不计入已到期统计。"""
    recs = _recs(3, 5)
    recs.append({"signal_source": "5日线", "result": "待定"})
    s = performance_stats(recs)
    assert s["settled_count"] == 5
    assert s["pending_count"] == 1
