# -*- coding: utf-8 -*-
"""
S7 个股方向预测记录

把首踩模型及 3 个策略信号统一封装成「方向预测」记录，进入绩效统计。
记录落库 JSON，含完整上下文（信号值/来源/时间），不可事后改口径。

信号 → 方向映射（基准均沪深300）：
  5日线战法(首踩) → 多 · 5日
  B1/B2           → 多 · 按战法
  S1/滴滴         → 空 · 按战法
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any


@dataclass
class Prediction:
    """一条方向预测记录（7 核心字段 + 完整上下文）。"""
    signal_source: str          # 信号来源（5日线/B1/B2/S1/滴滴/首踩/轮动）
    direction: str              # 多 / 空
    predict_date: str           # 预测日期 YYYY-MM-DD
    base_price: float           # 基准价（触发日收盘）
    target_price: float         # 目标价
    stop_price: float           # 止损价
    result: str = "待定"        # 待定 / 命中 / 未命中（回填）
    # ---- 完整上下文（不可事后改口径）----
    code: str = ""
    name: str = ""
    horizon_days: int = 5       # 预测周期 T
    benchmark: str = "沪深300"
    signal_values: dict = field(default_factory=dict)  # 触发当日原始信号值
    source: str = ""            # 数据来源
    as_of: str = ""             # 时间
    created_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))


SIGNAL_DIRECTION = {
    "5日线": ("多", 5),
    "首踩": ("多", 5),
    "B1": ("多", 5),
    "B2": ("多", 5),
    "S1": ("空", 5),
    "滴滴": ("空", 5),
    "轮动": ("多", 20),
}


def build_prediction(signal_source: str, *, code: str = "", name: str = "",
                     base_price: float, target_price: float | None = None,
                     stop_price: float | None = None, predict_date: str | None = None,
                     signal_values: dict | None = None, source: str = "",
                     as_of: str = "", horizon_days: int | None = None) -> Prediction:
    """从信号构造一条预测记录（AC-S7.1/S7.2）。"""
    direction, default_horizon = SIGNAL_DIRECTION.get(signal_source, ("多", 5))
    h = horizon_days if horizon_days is not None else default_horizon
    return Prediction(
        signal_source=signal_source,
        direction=direction,
        predict_date=predict_date or datetime.now().strftime("%Y-%m-%d"),
        base_price=round(float(base_price), 3),
        target_price=round(float(target_price), 3) if target_price is not None else None,
        stop_price=round(float(stop_price), 3) if stop_price is not None else None,
        code=str(code).zfill(6) if code else "",
        name=name,
        horizon_days=h,
        signal_values=signal_values or {},
        source=source,
        as_of=as_of,
    )


# ---------------------------------------------------------------------------
# 落库（JSON，追加式，不可覆盖旧记录）
# ---------------------------------------------------------------------------

class PredictionStore:
    """预测记录存储。append 追加，禁止覆盖（AC-S7.3 不可事后改口径）。"""

    def __init__(self, path: str):
        self.path = path

    def _load(self) -> list[dict]:
        if not os.path.exists(self.path):
            return []
        with open(self.path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []

    def _save(self, records: list[dict]) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(records, f, ensure_ascii=False, indent=1, default=str)

    def append(self, pred: Prediction) -> None:
        records = self._load()
        records.append(asdict(pred))
        self._save(records)

    def load(self) -> list[dict]:
        return self._load()

    def update_result(self, index: int, result: str, extra: dict | None = None) -> None:
        """回填预测结果（仅允许改 result 字段，其余不可动）。"""
        records = self._load()
        if index < 0 or index >= len(records):
            raise IndexError("预测记录索引越界")
        records[index]["result"] = result
        if extra:
            records[index].update(extra)
        self._save(records)
