# -*- coding: utf-8 -*-
"""S2 板块 20 日线广度 验收测试（AC-S2.1 ~ AC-S2.5）。"""
import numpy as np
import pandas as pd

from wb.breadth import breadth_current, breadth_history, classify_zone
from conftest import make_daily


def _closes(n, start, step):
    return make_daily(np.array([start + i * step for i in range(n)]))["close"]


def test_breadth_correctness():
    """AC-S2.2：广度百分比计算正确（手工抽样核对，误差 0）。"""
    # 5 只：3 只站上 MA20，2 只跌破
    closes = {
        "a": _closes(30, 10, 0.1),   # 涨，站上
        "b": _closes(30, 10, 0.1),   # 涨，站上
        "c": _closes(30, 10, 0.1),   # 涨，站上
        "d": _closes(30, 15, -0.1),  # 跌，跌破
        "e": _closes(30, 15, -0.1),  # 跌，跌破
    }
    r = breadth_current(closes)
    assert r["above_count"] == 3
    assert r["total"] == 5
    assert r["breadth"] == 60.0          # 3/5 = 60%，误差 0


def test_suspend_skip():
    """AC-S2.1/S2.5：停牌/无数据股按 skip 剔除，记录且不中断。"""
    closes = {
        "a": _closes(30, 10, 0.1),   # 站上
        "b": _closes(30, 15, -0.1),  # 跌破
        "c": pd.Series([10, 11]),    # 数据不足（<20），视为停牌/无数据
    }
    r = breadth_current(closes, suspend_rule="skip")
    assert r["skipped"] == ["c"]
    assert r["total"] == 2
    assert r["breadth"] == 50.0


def test_suspend_below():
    """AC-S2.1：below 规则 -> 无数据股计入分母（按不站上）。"""
    import pytest
    closes = {
        "a": _closes(30, 10, 0.1),   # 站上
        "b": _closes(30, 15, -0.1),  # 跌破
        "c": pd.Series([10, 11]),    # 无数据 -> 按不站上
    }
    r = breadth_current(closes, suspend_rule="below")
    assert r["total"] == 3
    assert r["breadth"] == pytest.approx(33.33, abs=0.01)


def test_breadth_history():
    """AC-S2.3：广度历史序列可回溯，长度正确。"""
    closes = {
        "a": _closes(120, 10, 0.1),
        "b": _closes(120, 15, -0.1),
    }
    hist = breadth_history(closes)
    assert isinstance(hist, pd.Series)
    assert len(hist) >= 20   # 至少 MA20 预热后有效


def test_classify_bottom_only():
    """AC-S2.4：bottom 已标定(30)、top 证伪不设。广度≤30 判回调，>30 判中性（不下见顶结论）。"""
    assert classify_zone(20)["zone"] == "回调区"   # ≤30 超跌买点
    assert classify_zone(40)["zone"] == "中性区"   # >回调线，见顶线未标定
    assert classify_zone(None)["zone"] == "待标定"  # 数据缺失


def test_classify_calibrated():
    """AC-S2.4：标定后区间判定正确。"""
    params = {"breadth.top_pct": 70.0, "breadth.bottom_pct": 30.0}
    assert classify_zone(80, params)["zone"] == "见顶区"
    assert classify_zone(20, params)["zone"] == "回调区"
    assert classify_zone(50, params)["zone"] == "中性区"
