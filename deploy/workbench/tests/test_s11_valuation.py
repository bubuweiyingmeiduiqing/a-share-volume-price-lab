# -*- coding: utf-8 -*-
"""S11 估值周期 验收测试（AC-S11.1 ~ AC-S11.3）。"""
import numpy as np
import pandas as pd
import pytest

from wb.valuation import pe_percentile, valuation_signal


def test_pe_percentile_bounds():
    """AC-S11.1：PE 分位计算正确（0-100，单调）。"""
    pe = pd.Series([10, 20, 30, 40, 50, 60, 70, 80, 90, 100.0])
    pctl = pe_percentile(pe)
    assert pctl.iloc[-1] == pytest.approx(100.0, abs=0.01)
    assert pctl.iloc[0] == pytest.approx(10.0, abs=0.01)


def test_buy_signals():
    """AC-S11.2：买入规则正确触发。"""
    # PE=28 -> 买入1/3
    assert valuation_signal(28, 10)["action"] == "买入1/3"
    # PE=25 -> 买入2/3（≤26）
    assert valuation_signal(25, 8)["action"] == "买入2/3"
    # PE=32 跌12% -> 买入2/3
    assert valuation_signal(32, 15, prev_close=100, close=88)["action"] == "买入2/3"
    # 站白线且 PE≤40 -> 满仓
    assert valuation_signal(38, 20, close=39, bai=38.5)["action"] == "满仓买入"


def test_sell_signals():
    """AC-S11.2：卖出规则正确触发。"""
    assert valuation_signal(56, 85)["action"] == "卖出1/3"
    assert valuation_signal(61, 88)["action"] == "卖出2/3"
    assert valuation_signal(66, 92)["action"] == "清仓"
    # PE>35 且回撤>25% -> 清仓
    assert valuation_signal(40, 60, prev_close=100, close=70)["action"] == "清仓"


def test_hold():
    """AC-S11.2：中间区间持有。"""
    assert valuation_signal(45, 50)["action"] == "持有"


def test_checks_traceable():
    """AC-S11.3：明细可追溯。"""
    r = valuation_signal(28, 10)
    assert r["checks"]["buy_1"] is True
    assert r["pe_value"] == 28
    assert r["pe_percentile"] == 10.0
