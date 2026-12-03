# -*- coding: utf-8 -*-
"""
数据源层 —— 负责「取数 + 重试 + 来源·时间标注」。

设计铁律：
  1. AI 不查数据。DeepSeek 只读本层已查好、带来源时间的快照。
  2. 每个数字带 source + as_of。
  3. 东财 push2 偶发 ProxyError，所有东财接口内置重试（已实测可行）。
  4. 任一字段取不到 -> 返回 None（上层标「数据缺失」），禁止编数。

本模块的函数只做取数，不做业务计算。计算在 wb/ 纯函数层。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import pandas as pd


# ---------------------------------------------------------------------------
# 溯源结构
# ---------------------------------------------------------------------------

@dataclass
class DataPoint:
    """一个带来源·时间的数据点。value=None 表示「数据缺失」。"""
    value: Any
    source: str
    as_of: str
    meta: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"value": self.value, "source": self.source, "as_of": self.as_of,
                **self.meta}


def now_str() -> str:
    return pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S")


def missing(source: str, as_of: str | None = None) -> DataPoint:
    return DataPoint(None, source, as_of or now_str(), {"missing": True})


# ---------------------------------------------------------------------------
# 重试
# ---------------------------------------------------------------------------

def retry(fn, *args, retries: int = 5, wait: float = 2.0, **kwargs):
    """东财接口偶发 ProxyError/RemoteDisconnected，退避重试。"""
    last = None
    for i in range(retries):
        try:
            return fn(*args, **kwargs)
        except Exception as e:  # noqa: BLE001
            last = e
            if i < retries - 1:
                time.sleep(wait * (i + 1))
    raise last
