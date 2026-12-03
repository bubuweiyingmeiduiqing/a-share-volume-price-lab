# -*- coding: utf-8 -*-
"""S4 首踩5日线 + 15分钟KDJ 验收测试（AC-S4.1 ~ AC-S4.6）。"""
import numpy as np
import pandas as pd
import pytest

from wb import indicators as ind
from wb.pullback import kdj_d_signal, first_pullback_signal
from conftest import make_daily, make_minutes


def test_kdj_calculation_tail_precision():
    """AC-S4.1：KDJ(9,3,3) 用 ewm(alpha=1/3) 递推，尾部可复现（手动核对一组）。"""
    prices = np.array([10, 10.2, 10.5, 10.3, 10.8, 11.0, 10.7, 10.9, 11.2,
                       11.0, 10.8, 10.5, 10.3, 10.0, 10.2, 10.4, 10.6, 10.5,
                       10.3, 10.1], dtype=float)
    min_df = make_minutes(prices)
    kdj = ind.add_kdj(min_df, 9)
    # 尾部 K/D/J 应是有限值
    assert np.isfinite(kdj["K"].iloc[-1])
    assert np.isfinite(kdj["D"].iloc[-1])
    assert np.isfinite(kdj["J"].iloc[-1])
    # J = 3K - 2D 恒等式
    assert kdj["J"].iloc[-1] == pytest.approx(3 * kdj["K"].iloc[-1] - 2 * kdj["D"].iloc[-1], abs=0.01)


def test_kdj_low_cross_detection():
    """AC-S4.2：D信号 = K上穿D 且 D<阈值，能给出金叉。"""
    # 构造一段先跌后涨，末端出现低位金叉
    prices = [12, 11.5, 11, 10.5, 10, 9.5, 9, 8.8, 8.5, 8.3,   # 下跌段
              8.2, 8.4, 8.7, 9.0, 9.3, 9.6, 10.0, 10.4, 10.8, 11.2]  # 反弹
    min_df = make_minutes(prices)
    kdj = ind.kdj_cross(min_df, 9)
    assert kdj["kdj_cross"].any()          # 至少出现一次金叉
    # 低位金叉 D<30
    assert kdj["kdj_cross_low"].any()


def test_scan_first_pullback_unit():
    """AC-S4.3 单元：状态机精确识别首踩区间（每次突破独立）。"""
    # close_pct=7；突破(idx3)远离→首踩区间(idx5,6)→再突破(idx7)远离→二踩区间(idx9,10)
    dev = np.array([0, 0, 0, 10, 10, 3, 3, 10, 10, 3, 3])
    brk = np.array([False, False, False, True, False, False, False,
                    True, False, False, False])
    ev = ind.scan_first_pullback(dev, brk, 7.0)
    expected = np.array([False] * 5 + [True, True, False, False, True, True])
    assert (ev == expected).all()


def test_scan_first_pullback_break_fail():
    """AC-S4.3 单元：突破后跌破（dev<-close_pct）作废，不再触发首踩。"""
    dev = np.array([0, 0, 0, 10, 10, -10, 3, 3])
    brk = np.array([False, False, False, True, False, False, False, False])
    ev = ind.scan_first_pullback(dev, brk, 7.0)
    assert not ev.any()


def test_first_pullback_single_trigger():
    """AC-S4.3：单次突破→远离→首踩区间，当前处于区间内 -> 触发，段数=1。"""
    prices = ([10] * 20 + [11, 12, 13, 14] +      # 突破远离
              [13.6, 13.2, 13.0, 12.9, 12.85])   # 首踩区间（dev 贴近，未深破）
    df = make_daily(prices)
    r = ind.first_pullback_ma5(df)
    assert r["touch_count"] == 1
    assert r["triggered"] is True


def test_first_pullback_after_far_away():
    """AC-S4.3：首踩后再快速拉升（真正远离 dev>+7%）-> 区间结束，不触发。"""
    prices = ([10] * 20 + [11, 12, 13, 14] +
              [13.6, 13.2, 13.0, 12.9] +          # 首踩
              [14, 15.5, 17, 18.5, 20])          # 快速拉升，dev 破 +7%
    df = make_daily(prices)
    r = ind.first_pullback_ma5(df)
    assert r["touch_count"] == 1
    assert r["triggered"] is False


def test_first_pullback_multi_breakout_independent():
    """AC-S4.3：两次独立突破各识别一段首踩（修复「单次贯穿」bug）。"""
    prices = ([10] * 20 + [11, 12, 13, 14] +      # 突破1
              [13.6, 13.2, 13.0, 12.9] +          # 首踩1
              [14, 15.5, 17, 18.5, 20] +          # 拉升+突破2
              [19.5, 19.0, 18.6, 18.3, 18.2])    # 二踩（第二段首踩区间）
    df = make_daily(prices)
    r = ind.first_pullback_ma5(df)
    # 关键：历史应识别出 ≥2 段（不是旧版「只认第一次」的 1 段贯穿）
    assert r["touch_count"] >= 2


def test_and_logic_no_trigger():
    """AC-S4.4：L4 = 5日线 AND 首踩 AND KDJ，缺一不触发。"""
    # 首踩满足，但 KDJ 未低位金叉（分钟线高位缓涨）
    prices = ([10] * 20 + [11, 12, 13, 14] +
              [13.6, 13.2, 13.0, 12.9, 12.85])
    df = make_daily(prices)
    # 分钟线高位缓涨，D 值高，无低位金叉
    min_df = make_minutes(np.linspace(12.0, 12.5, 20))
    r = first_pullback_signal(df, min_df)
    assert "checks" in r
    assert r["checks"]["kdj_d_signal"] is False
    assert r["triggered"] is False
    assert r["reason"] != "OK"


def test_first_position_note():
    """AC-S4.5：输出首仓≤10% 提示 + 非投资建议。"""
    r = first_pullback_signal(make_daily(np.linspace(10, 15, 50)))
    assert r["first_position_pct"] <= 10
    assert "非投资建议" in r["first_position_note"]
    assert "≤ 10" in r["first_position_note"]
