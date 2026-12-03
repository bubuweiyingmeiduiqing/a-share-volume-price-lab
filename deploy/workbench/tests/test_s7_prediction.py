# -*- coding: utf-8 -*-
"""S7 个股方向预测记录 验收测试（AC-S7.1 ~ AC-S7.3）。"""
import json
import os
import shutil
import tempfile

from wb.prediction import build_prediction, PredictionStore


def _tmpdir():
    d = tempfile.mkdtemp(prefix="wb_test_")
    return d


def test_build_prediction_fields():
    """AC-S7.2：7 字段完整。"""
    p = build_prediction("B1", code="000657", name="中钨高新",
                         base_price=38.5, target_price=42.0, stop_price=36.0,
                         signal_values={"J": -12.5, "vol_ratio": 0.4},
                         source="baostock", as_of="2026-12-03 15:00:00")
    assert p.signal_source == "B1"
    assert p.direction == "多"
    assert p.base_price == 38.5
    assert p.target_price == 42.0
    assert p.stop_price == 36.0
    assert p.result == "待定"
    assert p.code == "000657"


def test_signal_direction_mapping():
    """AC-S7.1：信号→方向映射正确。"""
    assert build_prediction("5日线", base_price=10).direction == "多"
    assert build_prediction("B1", base_price=10).direction == "多"
    assert build_prediction("B2", base_price=10).direction == "多"
    assert build_prediction("S1", base_price=10).direction == "空"
    assert build_prediction("滴滴", base_price=10).direction == "空"


def test_store_append_and_audit():
    """AC-S7.3：落库 JSON，含完整上下文，不可覆盖。"""
    tmpdir = _tmpdir()
    try:
        path = os.path.join(tmpdir, "predictions.json")
        store = PredictionStore(path)
        p = build_prediction("B1", code="000657", name="中钨高新", base_price=38.5,
                             signal_values={"J": -12.5}, source="baostock",
                             as_of="2026-12-03 15:00:00")
        store.append(p)
        store.append(build_prediction("S1", code="000001", base_price=20.0))

        recs = store.load()
        assert len(recs) == 2
        # 上下文完整
        assert recs[0]["signal_values"] == {"J": -12.5}
        assert recs[0]["source"] == "baostock"
        assert recs[0]["as_of"] == "2026-12-03 15:00:00"
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_store_update_result_only():
    """AC-S7.3：只允许回填 result，不可改口径（其它字段不变）。"""
    tmpdir = _tmpdir()
    try:
        path = os.path.join(tmpdir, "p.json")
        store = PredictionStore(path)
        store.append(build_prediction("B1", code="000657", base_price=38.5,
                                      signal_values={"J": -12.5}))
        store.update_result(0, "命中", {"actual_return": 5.0, "benchmark_return": 1.0})
        rec = store.load()[0]
        assert rec["result"] == "命中"
        # 口径字段不变
        assert rec["signal_values"] == {"J": -12.5}
        assert rec["base_price"] == 38.5
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
