# -*- coding: utf-8 -*-
"""S1 情绪温度计门控 + 方案A市场状态门控 验收测试（AC-S1.1 ~ AC-S1.5 + AC-GATE）。"""
import numpy as np
import pandas as pd
import pytest

from wb.sentiment_gate import sentiment_temperature, market_gate

# 已标定阈值（用于门控规则测试）
CALIBRATED = {
    "sentiment.gate_H": 70.0,
    "sentiment.gate_L": 30.0,
    "sentiment.gate_X": 5.0,
    "sentiment.gate_Y": 2.0,
}


def test_temperature_correctness(ac_s1_2):
    """AC-S1.2：温度 0-100，公式可复算，误差 <0.5。"""
    fields = {"limit_height": 6, "adv_dec_ratio": 3.0, "zt_count": 80,
              "dt_count": 5, "break_rate": 0.2, "amount": 1.2e12}
    r = sentiment_temperature(fields)
    # 手工计算：75*.25 + 100*.25 + 70*.20 + 80*.15 + 20*.15 = 72.75
    assert r["temperature"] == pytest.approx(72.75, abs=0.5)
    assert 0 <= r["temperature"] <= 100


def test_gate_not_calibrated(ac_s1_4):
    """AC-S1.4：阈值未标定 -> 只输出温度，门控=待标定。"""
    r = sentiment_temperature({"limit_height": 6, "adv_dec_ratio": 3.0,
                               "zt_count": 80, "dt_count": 5,
                               "break_rate": 0.2, "amount": 1.2e12})
    assert r["gate"] == "待标定"
    assert "未" in r["gate_reason"]


def test_gate_three_states(ac_s1_3):
    """AC-S1.3：门控三态各命中一次（标定阈值）。"""
    # 手松：温度≥70 且 连板≥5
    hot = {"limit_height": 6, "adv_dec_ratio": 3.0, "zt_count": 80,
           "dt_count": 5, "break_rate": 0.2, "amount": 1.2e12}
    assert sentiment_temperature(hot, params=CALIBRATED)["gate"] == "手松"

    # 手紧：温度≤30
    cold = {"limit_height": 1, "adv_dec_ratio": 0.3, "zt_count": 5,
            "dt_count": 60, "break_rate": 0.8, "amount": 0.5e12}
    assert sentiment_temperature(cold, params=CALIBRATED)["gate"] == "手紧"

    # 中性
    mid = {"limit_height": 4, "adv_dec_ratio": 1.0, "zt_count": 30,
           "dt_count": 10, "break_rate": 0.5, "amount": 1.5e12}
    assert sentiment_temperature(mid, params=CALIBRATED)["gate"] == "中性"


def test_missing_field_no_fabrication(ac_s1_1):
    """AC-S1.1：字段缺失标数据缺失，其余照常算，不编数。"""
    fields = {"limit_height": None, "adv_dec_ratio": 3.0, "zt_count": 80,
              "dt_count": 5, "break_rate": 0.2, "amount": 1.2e12}
    r = sentiment_temperature(fields)
    assert r["scores"]["limit_height"] is None       # 缺失标 None
    assert r["temperature"] is not None              # 其余照常算
    # 缺失项未编数：温度应该由剩余项计算，且不等于完整时的 72.75
    assert r["temperature"] != pytest.approx(72.75, abs=0.01)


def test_all_missing(ac_s1_1):
    """AC-S1.1 极端：全缺失 -> 温度 None，门控待标定，不 crash。"""
    r = sentiment_temperature({})
    assert r["temperature"] is None
    assert r["gate"] == "待标定"


# ---------------------------------------------------------------------------
# 方案A 市场状态门控（沪深300 趋势 + 量能参考）
# ---------------------------------------------------------------------------

def _index_df(close_seq, amount_seq=None):
    n = len(close_seq)
    close = np.asarray(close_seq, dtype=float)
    amount = (np.asarray(amount_seq, dtype=float)
              if amount_seq is not None else np.full(n, 1.0e11))
    return pd.DataFrame({
        "date": pd.date_range("2026-01-01", periods=n).strftime("%Y-%m-%d"),
        "close": close, "amount": amount,
    })


def test_market_gate_up():
    """方案A：沪深300 持续上涨站上 MA20 -> 手松。"""
    r = market_gate(_index_df(np.linspace(3000, 4000, 60)))
    assert r["gate"] == "手松"
    assert r["trend_up"] is True
    assert r["values"]["ma_trend"] is not None


def test_market_gate_down():
    """方案A：沪深300 持续下跌跌破 MA20 -> 手紧。"""
    r = market_gate(_index_df(np.linspace(4000, 3000, 60)))
    assert r["gate"] == "手紧"
    assert r["trend_up"] is False


def test_market_gate_insufficient():
    """方案A：数据不足（None / <20 根）-> 数据不足，不 crash。"""
    assert market_gate(None)["gate"] == "数据不足"
    assert market_gate(_index_df(np.linspace(3000, 3100, 15)))["gate"] == "数据不足"


def test_market_gate_vol_reference_only():
    """方案A：量能仅作参考，不改变门控判定（站上MA20但量能萎缩仍手松）。"""
    # 站上 MA20，但成交额持续萎缩（amount 递减）
    r = market_gate(_index_df(np.linspace(3000, 4000, 60),
                              np.linspace(2.0e11, 1.0e11, 60)))
    assert r["gate"] == "手松"          # 门控只看趋势
    assert r["vol_expand"] is False     # 量能萎缩（参考值）


# ---------------------------------------------------------------------------
# 可复用的验收标记（pytest.mark 语义，便于测试报告追踪 AC 编号）
# ---------------------------------------------------------------------------

@pytest.fixture
def ac_s1_1():
    return "AC-S1.1"


@pytest.fixture
def ac_s1_2():
    return "AC-S1.2"


@pytest.fixture
def ac_s1_3():
    return "AC-S1.3"


@pytest.fixture
def ac_s1_4():
    return "AC-S1.4"
