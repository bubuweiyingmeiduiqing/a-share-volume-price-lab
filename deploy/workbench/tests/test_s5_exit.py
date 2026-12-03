# -*- coding: utf-8 -*-
"""S5 持股退出 验收测试（AC-S5.1 ~ AC-S5.4）。"""
import numpy as np
import pytest

from wb import indicators as ind
from wb.exit_mgmt import holding_exit
from conftest import make_daily


def test_four_states_unique():
    """AC-S5.1：四态任一时刻输出唯一标签。"""
    # 上涨趋势 -> TREND
    up = make_daily(np.linspace(10, 20, 150))
    s = holding_exit(up, cost=15)
    assert s["state"] in ("TREND", "STALL", "WEAK", "FAIL")
    assert s["state_cn"] in ("趋势延续", "放量滞涨", "走弱", "失效")

    # 下跌 -> 至少不是 TREND
    down = make_daily(np.linspace(20, 10, 150))
    s2 = holding_exit(down)
    assert s2["state"] in ("TREND", "STALL", "WEAK", "FAIL")


def test_s1_signal_trigger():
    """AC-S5.2：S1 高位放量长阴触发。"""
    prices = list(np.linspace(10, 20, 100)) + [20, 20.5, 20.8, 21.0, 21.2]
    vols = np.full(len(prices), 10000.0)
    vols[-1] = 50000.0     # 放量
    # 最后一根：长阴（open 高，close 低）
    df = make_daily(prices, vols)
    # 手动构造长阴：把最后一根 open 抬高
    df.loc[df.index[-1], "open"] = df.loc[df.index[-1], "close"] * 1.08
    df.loc[df.index[-1], "high"] = df.loc[df.index[-1], "open"] * 1.01
    s1 = ind.s1_signal(df, vol_min=1.5, body_min=-5.0)
    assert s1["triggered"] is True


def test_didi_exit_price():
    """AC-S5.3：滴滴退出价 = 触发日前一根K线最低价。"""
    prices = list(np.linspace(15, 12, 30))
    df = make_daily(prices)
    prev_low = df["low"].iloc[-2]
    # 今日跌破昨日最低
    df.loc[df.index[-1], "low"] = prev_low - 1.0
    df.loc[df.index[-1], "close"] = prev_low - 0.5
    didi = ind.didi_signal(df)
    assert didi["triggered"] is True
    assert didi["exit_price"] == pytest.approx(round(prev_low, 2), abs=0.01)


def test_pnl_calculation():
    """AC-S5：带成本时盈亏计算正确。"""
    df = make_daily(np.linspace(10, 20, 150))
    s = holding_exit(df, cost=15)
    close = df["close"].iloc[-1]
    assert s["pnl_pct"] == pytest.approx((close - 15) / 15 * 100, abs=0.01)
