# -*- coding: utf-8 -*-
"""pytest 共享 fixture 构造器。"""
import sys
import os

import numpy as np
import pandas as pd
import pytest

# 让测试能 import wb / datasource
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


# ---------------------------------------------------------------------------
# 日线构造
# ---------------------------------------------------------------------------

def make_daily(prices, volumes=None, dates=None, code="000657"):
    """由收盘价序列构造日线 DataFrame（date/open/high/low/close/volume/pct）。"""
    n = len(prices)
    prices = np.asarray(prices, dtype=float)
    if dates is None:
        dates = pd.date_range("2026-01-01", periods=n, freq="D").strftime("%Y-%m-%d")
    if volumes is None:
        volumes = np.full(n, 10000.0)
    open_ = np.empty(n)
    open_[0] = prices[0]
    open_[1:] = prices[:-1]
    high = np.maximum(open_, prices) * 1.01
    low = np.minimum(open_, prices) * 0.99
    pct = np.zeros(n)
    pct[1:] = (prices[1:] / prices[:-1] - 1) * 100
    df = pd.DataFrame({
        "date": dates, "open": open_, "high": high, "low": low,
        "close": prices, "volume": volumes,
        "amount": volumes * prices, "pct": pct,
    })
    df.attrs["code"] = code
    return df


def uptrend(n=150, start=10.0, step=0.05):
    """温和上涨序列。"""
    return np.array([start + i * step for i in range(n)])


def downtrend(n=150, start=15.0, step=0.05):
    return np.array([start - i * step for i in range(n)])


# ---------------------------------------------------------------------------
# 分钟线构造（用于 KDJ）
# ---------------------------------------------------------------------------

def make_minutes(prices, times=None):
    n = len(prices)
    prices = np.asarray(prices, dtype=float)
    if times is None:
        times = [f"09:{30 + i // 2:02d}:00" if i < 16 else f"10:{i - 16:02d}:00"
                 for i in range(n)]
    open_ = np.empty(n)
    open_[0] = prices[0]
    open_[1:] = prices[:-1]
    high = np.maximum(open_, prices) * 1.005
    low = np.minimum(open_, prices) * 0.995
    return pd.DataFrame({
        "时间": times, "开盘": open_, "最高": high, "最低": low, "收盘": prices,
        "open": open_, "high": high, "low": low, "close": prices,
    })


@pytest.fixture
def up_df():
    return make_daily(uptrend())


@pytest.fixture
def down_df():
    return make_daily(downtrend())
