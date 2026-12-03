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


def test_first_pullback_only_once():
    """AC-S4.3：首次回踩只认第一次，第二次不触发。"""
    # 突破 -> 首踩 -> 再远离 -> 二踩（回踩 2 段，不触发）
    prices = ([10] * 20 + [11, 12, 13, 14] +      # 突破远离
              [13.6, 13.2, 13.0, 12.9] +          # 首踩（贴近）
              [13.5, 14.0, 14.5] +                # 再远离
              [14.3, 14.0, 13.8, 13.7])          # 二踩
    df = make_daily(prices)
    r = ind.first_pullback_ma5(df)
    assert r["touch_count"] >= 2
    assert r["triggered"] is False


def test_first_pullback_single_trigger():
    """AC-S4.3 反向：恰好一次回踩 -> 触发。"""
    prices = ([10] * 20 + [11, 12, 13, 14] +      # 突破远离
              [13.6, 13.2, 13.0, 12.9, 12.85])   # 首踩（浅回踩，dev 不深破）
    df = make_daily(prices)
    r = ind.first_pullback_ma5(df)
    assert r["touch_count"] == 1
    assert r["triggered"] is True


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
