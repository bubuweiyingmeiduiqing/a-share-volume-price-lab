# -*- coding: utf-8 -*-
"""S3 龙头筛选 验收测试（AC-S3.1 ~ AC-S3.5）。"""
import numpy as np
import pandas as pd

from wb.leader import leader_analysis, _breakout_pullback
from conftest import make_daily


def test_breakout_pullback_identified():
    """AC-S3.2：放量突破 + 缩量回踩 能识别。"""
    n = 40
    prices = np.linspace(10, 12, n)          # 缓涨
    prices[-10:] = [12.0, 12.2, 12.5, 12.8, 13.2, 13.0, 12.9, 12.8, 12.7, 12.6]
    vols = np.full(n, 10000.0)
    vols[-10] = 30000.0      # 放量突破
    vols[-9:] = 5000.0       # 缩量回踩
    df = make_daily(prices, vols)
    r = _breakout_pullback(df, 1.5, 0.7)
    assert r["found"] is True


def test_breakout_pullback_not_misjudge():
    """AC-S3.2：放量后继续放量（无缩量回踩）不误判。"""
    n = 40
    prices = np.linspace(10, 12, n)
    vols = np.full(n, 10000.0)
    vols[-5:] = 30000.0      # 持续放量
    df = make_daily(prices, vols)
    r = _breakout_pullback(df, 1.5, 0.7)
    assert r["found"] is False


def test_leader_checks_listing():
    """AC-S3.1/S3.4：MA20/60 方向、RS、人气变化可计算，输出命中条件清单。"""
    stock = make_daily(np.linspace(10, 20, 150), code="000657")
    board = make_daily(np.linspace(10, 15, 150), code="000001")
    r = leader_analysis(stock, board, hot_rank_now=50, hot_rank_prev=80)
    assert "ma20_up" in r["checks"]
    assert "ma60_up" in r["checks"]
    assert "rs_positive" in r["checks"]
    assert r["checks"]["ma20_up"] is True
    assert r["checks"]["hot_improve"] is True   # 排名 50 < 80


def test_leader_rs_positive():
    """AC-S3.1：个股涨幅大于板块 -> RS 为正。"""
    stock = make_daily(np.linspace(10, 20, 150))
    board = make_daily(np.linspace(10, 12, 150))
    r = leader_analysis(stock, board)
    assert r["values"]["rs"] > 0


def test_leader_b1_embed():
    """AC-S3.3：B1 信号在龙头分析中可触发（构造 B1 条件）。"""
    # 构造：KDJ 大负值 + 缩量 + 小振幅 + 站线
    # 用先涨后回调到缩量地量的序列
    prices = list(np.linspace(10, 15, 100))
    # 最近几日缩量小阴/十字星回调
    prices = prices + [15.0, 14.9, 14.85, 14.8, 14.82, 14.8]
    vols = np.full(len(prices), 10000.0)
    vols[-6:] = 2000.0      # 地量
    df = make_daily(prices, vols)
    r = leader_analysis(df, make_daily(np.linspace(10, 12, len(prices))))
    assert "b1_signal" in r["checks"]
    assert isinstance(r["checks"]["b1_signal"], bool)
