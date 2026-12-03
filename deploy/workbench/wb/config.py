# -*- coding: utf-8 -*-
"""
workbench 参数集中管理 + 「待标定」保护。

设计文档铁律：阈值（H/L/X/Y、板块广度 70~80%/30~50%、首踩定义等）
在回测标定完成前，值为 None，表示「待标定」；此时相关功能只输出
观测值（温度/广度数值），不输出决策结论（门控状态/候选板块）。

已回测标定的参数（如 5日线战法、B1 等）给默认值。
所有参数可被 config/workbench.yaml 覆盖。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

BASE = Path(__file__).resolve().parent  # deploy/workbench

# ---------------------------------------------------------------------------
# 默认参数
# ---------------------------------------------------------------------------

DEFAULTS: dict[str, Any] = {
    # ---- S1 情绪温度计门控 ----
    # H/L/X/Y 未标定 -> None。合成权重已定（可复算），仅门控阈值待标定。
    "sentiment.weight_limit_height": 0.25,   # 连板高度
    "sentiment.weight_adv_dec": 0.25,        # 涨跌比
    "sentiment.weight_limit_counts": 0.20,   # 涨停/跌停家数
    "sentiment.weight_break_rate": 0.15,     # 炸板率（越低越好）
    "sentiment.weight_amount": 0.15,         # 两市成交额
    "sentiment.gate_H": None,                # 温度≥H 判定手松（待标定）
    "sentiment.gate_L": None,                # 温度≤L 判定手紧（待标定）
    "sentiment.gate_X": None,                # 连板高度≥X 附加手松（待标定）
    "sentiment.gate_Y": None,                # 连板高度≤Y 附加手紧（待标定）

    # ---- S2 板块 20 日线广度 ----
    "breadth.top_pct": None,                 # 见顶区间上沿 70~80%（待标定）
    "breadth.bottom_pct": None,              # 回调区间 30~50%（待标定）
    "breadth.history_days": 120,             # 历史回溯天数
    "breadth.suspend_rule": "skip",          # 停牌股处理：skip(剔除)/below(按不站上)

    # ---- S3 龙头筛选 ----
    "leader.vol_breakout_mult": 1.5,         # 放量突破量比阈值
    "leader.vol_shrink_mult": 0.7,           # 缩量回踩量比阈值
    "leader.rs_n": 20,                       # 相对强度 N 日

    # ---- S4 首踩 5 日线 + KDJ ----
    "pullback.close_pct": 5.5,               # 贴近 MA5 ±5.5%（已回测）
    "pullback.vol_min": 1.80,                # 量比 1.80（已回测）
    "pullback.stop_loss": 15.0,              # 止损 15%（已回测）
    "pullback.force_exit_days": 30,          # 强平 30 日（已回测）
    "pullback.kdj_d_thresh": 30.0,           # D 信号：D < 30 低位金叉
    "pullback.first_position": 0.10,         # 首仓 ≤10%

    # ---- S5 持股退出 ----
    "exit.s1_vol_min": 1.5,
    "exit.s1_body_min": -5.0,

    # ---- S6 轮动预测 ----
    "rotation.rs_rise_days": 3,              # RS 连续 N 日抬升
    "rotation.top_k": 5,                     # 涨幅/资金流前 5
    "rotation.confirm_limit_cnt": 3,         # 涨停集中度 ≥ X

    # ---- S8 绩效统计 ----
    "perf.drift_threshold": 0.15,            # 实盘 vs 回测胜率差 ≥15pct 触发预警
    "perf.decay_days": [1, 3, 5, 10, 20],    # 时间衰减曲线采样点

    # ---- AI ----
    "ai.model": "deepseek-chat",
    "ai.timeout": 60,
    "ai.temperature": 0.0,                   # 低温，保证数字可复现（AC-AI 重复性）
}


def load_config(path: str | None = None) -> dict:
    """加载参数：默认值 + YAML 覆盖（可选）。"""
    cfg = dict(DEFAULTS)
    p = Path(path) if path else None
    if p is None:
        p = BASE / "config" / "workbench.yaml"
    if p.exists():
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        for k, v in (data.get("parameters", {}) or {}).items():
            if k in cfg:
                cfg[k] = v
    return cfg


def is_calibrated(cfg: dict, key: str) -> bool:
    """阈值是否已标定（非 None 即标定）。"""
    return cfg.get(key) is not None
