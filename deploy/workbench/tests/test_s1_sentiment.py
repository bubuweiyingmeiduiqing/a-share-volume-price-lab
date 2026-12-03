# -*- coding: utf-8 -*-
"""S1 情绪温度计门控 验收测试（AC-S1.1 ~ AC-S1.5）。"""
import pytest

from wb.sentiment_gate import sentiment_temperature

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
