# -*- coding: utf-8 -*-
"""S9 个股取数 验收测试（AC-S9.1 ~ AC-S9.3）。"""
import numpy as np

from wb.stock_data import build_stock_snapshot
from conftest import make_daily


def test_source_time_traceable():
    """AC-S9.1：每个字段带来源·时间。"""
    df = make_daily(np.linspace(10, 20, 150))
    snap = build_stock_snapshot("000657", "中钨高新", df,
                                price=20.5, price_source="东方财富",
                                price_time="2026-12-03 15:00:00",
                                cost=15.0, pe_percentile=35.0,
                                pe_source="乐咕乐股", pe_time="2026-12-03")
    assert snap["price"]["source"] == "东方财富"
    assert snap["price"]["as_of"] == "2026-12-03 15:00:00"
    assert snap["huang"]["source"] == "baostock"
    assert snap["cost"]["source"] == "手动录入"
    assert snap["pe_percentile"]["source"] == "乐咕乐股"


def test_missing_field_marked():
    """AC-S9.2：字段缺失标「数据缺失」，不编数。"""
    snap = build_stock_snapshot("000657", "中钨高新", None,
                                price=None, price_source="东方财富",
                                price_time="2026-12-03 15:00:00")
    assert snap["price"]["missing"] is True
    assert snap["price"]["value"] is None
    assert snap["huang"]["missing"] is True
    assert snap["pnl"]["missing"] is True


def test_pnl_calculation():
    """AC-S9.2：盈亏本地计算。"""
    df = make_daily(np.linspace(10, 20, 150))
    snap = build_stock_snapshot("000657", "中钨高新", df,
                                price=18.0, price_source="东方财富",
                                price_time="2026-12-03 15:00:00", cost=15.0)
    assert snap["pnl"]["value"] == round((18 - 15) / 15 * 100, 2)


def test_ai_isolation():
    """AC-S9.3：AI 被隔离在数据查询之外 —— 本模块不 import DeepSeek/网络。"""
    import sys
    import wb.stock_data as sd
    src = open(sd.__file__).read()
    # 数据快照模块不包含任何 DeepSeek/requests 调用
    assert "DeepSeek" not in src
    assert "import requests" not in src
