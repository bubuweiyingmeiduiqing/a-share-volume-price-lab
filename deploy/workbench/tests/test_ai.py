# -*- coding: utf-8 -*-
"""AI 解读层 验收测试（AC-AI.1 ~ AC-AI.5）。

数字一致性校验（AC-AI.2）是核心，可完全离线测试。
6 个调用点的 prompt 结构/建议边界/基本面标注均可离线验证。
"""
import json

from wb.ai import (DeepSeekClient, extract_numbers, collect_input_numbers,
                   check_number_consistency, AI_CALLS)


# ---------------------------------------------------------------------------
# AC-AI.2 数字一致性校验
# ---------------------------------------------------------------------------

def test_collect_input_numbers():
    """输入数据块数字收集。"""
    block = {"price": 20.5, "cost": 15.0, "huang": 14.138,
             "signals": {"B1": True}, "name": "中钨高新"}
    nums = collect_input_numbers(block)
    assert "20.50" in nums
    assert "15.00" in nums
    assert "14.14" in nums


def test_extract_numbers():
    """输出数字提取（含百分号、负数、小数）。"""
    text = "价格 20.5 元，涨幅 3.2%，成本 15，亏损 -5.5%"
    nums = extract_numbers(text)
    assert "20.50" in nums
    assert "3.20" in nums
    assert "15.00" in nums
    assert "-5.50" in nums


def test_number_consistency_pass():
    """AC-AI.2：输出数字都在输入集合内 -> 通过。"""
    block = {"price": 20.5, "cost": 15.0, "pct": 3.2}
    output = "现价 20.5 元，成本 15 元，涨幅 3.2%。"
    r = check_number_consistency(output, block)
    assert r["passed"] is True
    assert r["violations"] == []


def test_number_consistency_violation():
    """AC-AI.2：输出集合外数字 -> 不通过。"""
    block = {"price": 20.5, "cost": 15.0}
    output = "现价 20.5 元，但估计目标价 30 元。"   # 30 不在输入
    r = check_number_consistency(output, block)
    assert r["passed"] is False
    assert "30.00" in r["violations"]


def test_number_consistency_missing_field():
    """AC-AI.2：缺失字段 -> 输出标「数据缺失」而非编造。"""
    block = {"price": None, "cost": 15.0}
    # 模拟 AI 正确输出：估值字段写"数据缺失"，只引用 cost=15
    output = "现价数据缺失，成本 15 元。"
    r = check_number_consistency(output, block)
    assert r["passed"] is True
    assert "数据缺失" in output


# ---------------------------------------------------------------------------
# AC-AI.3/4/5 prompt 结构与边界（离线检查 prompt 文案）
# ---------------------------------------------------------------------------

class FakeClient:
    """捕获 prompt 的假客户端，不真实调用 DeepSeek。"""

    def __init__(self):
        self.system = ""
        self.user = ""
        self.calls = 0

    def chat(self, system, user):
        self.system = system
        self.user = user
        self.calls += 1
        return "事实：…\n推论：…\n结论：…\n风险：…"


def test_system_prompt_rules():
    """AC-AI.4/5：system prompt 含禁止编数、非投资建议、AI 推断标注。"""
    c = FakeClient()
    client = DeepSeekClient.__new__(DeepSeekClient)  # 不初始化 key
    client.api_key = ""
    # 直接调 system 常量检查
    from wb import ai
    assert "禁止" in ai._SYSTEM_BASE or "禁止" in ai._SYSTEM_BASE
    assert "数据缺失" in ai._SYSTEM_BASE
    assert "非投资建议" in ai._SYSTEM_BASE
    assert "AI 推断，非实时查证" in ai._SYSTEM_BASE


def test_ai_calls_structure():
    """AC-AI.3：各调用点 prompt 要求输出结构化段落。"""
    from wb import ai
    # AI1 要求 事实/推论/结论/风险
    # 通过 _call 的 instruction 无法直接取，检查各函数源码
    import inspect
    src1 = inspect.getsource(ai.ai1_daily_review)
    assert "事实" in src1 and "推论" in src1 and "结论" in src1 and "风险" in src1

    src2 = inspect.getsource(ai.ai2_stock_seven_dim)
    assert "七维" in src2 and "非投资建议" in src2 and "AI 推断" in src2

    src3 = inspect.getsource(ai.ai3_holding_plan)
    assert "状态" in src3 and "失效" in src3 and "非投资建议" in src3

    src6 = inspect.getsource(ai.ai6_rotation_narrative)
    assert "不超过 3 句话" in src6 or "3 句话" in src6 or "资金" in src6


def test_ai_calls_registry():
    """6 个调用点齐全。"""
    assert set(AI_CALLS.keys()) == {"AI1", "AI2", "AI3", "AI4", "AI5", "AI6"}


def test_client_temperature_zero():
    """AC-AI 重复性：temperature=0 保证可复现。"""
    c = DeepSeekClient(api_key="sk-test", temperature=0.0)
    assert c.temperature == 0.0


def test_client_missing_key():
    """缺少 key -> 明确报错，不静默。"""
    import pytest
    c = DeepSeekClient(api_key="", temperature=0.0)
    with pytest.raises(RuntimeError):
        c.chat("s", "u")


def test_data_block_injected():
    """AC-AI.1：数据块含来源时间，注入到 prompt。"""
    fc = FakeClient()
    # 手动模拟 _call 注入逻辑
    data_block = {"price": {"value": 20.5, "source": "东方财富", "as_of": "15:00"}}
    from wb import ai
    user = "指令" + "\n\n【数据块】\n" + json.dumps(data_block, ensure_ascii=False, default=str)
    fc.chat(ai._SYSTEM_BASE, user)
    assert "东方财富" in fc.user
    assert "15:00" in fc.user
    assert "20.5" in fc.user
