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
    # ---- S1 情绪温度计（市场宽度观测值，非门控决策）----
    # 情绪温度 H/L/X/Y 无法标定（涨停池历史仅30日）-> 保持 None，
    # 情绪温度计仅作「市场宽度情绪」观测值输出，不下手紧/手松结论。
    "sentiment.weight_limit_height": 0.25,   # 连板高度
    "sentiment.weight_adv_dec": 0.25,        # 涨跌比
    "sentiment.weight_limit_counts": 0.20,   # 涨停/跌停家数
    "sentiment.weight_break_rate": 0.15,     # 炸板率（越低越好）
    "sentiment.weight_amount": 0.15,         # 两市成交额
    "sentiment.gate_H": None,                # 温度≥H 判定手松（待标定）
    "sentiment.gate_L": None,                # 温度≤L 判定手紧（待标定）
    "sentiment.gate_X": None,                # 连板高度≥X 附加手松（待标定）
    "sentiment.gate_Y": None,                # 连板高度≤Y 附加手紧（待标定）

    # ---- 市场状态门控（方案 A：沪深300 趋势 + 量能，替代手紧手松）----
    # 标定(2026-12-03, 沪深300 2015-2026)：趋势 MA20 有微弱区分度
    #   (站上 h20 收益 0.50% vs 跌破 0.02%，胜率 53.7% vs 47.6%)
    #   量能维度无增量贡献 → 门控主用趋势 MA20，量能仅作参考输出。
    # 诚实声明：此为弱门控（分年一致性差），非强择时 alpha，仅作粗门控。
    "gate.trend_n": 20,                      # 趋势 MA 周期（标定）
    "gate.vol_n": 20,                        # 量能 MA 周期（参考，标定无增量）

    # ---- S2 板块 20 日线广度 ----
    # 标定(2026-12-03, 全市场代理=沪深300池172只 2020-2026)：吴川线性假设不成立，
    #   真实结构 U 型：广度<30% 超跌买点(h20 +1.46%，基准13倍)；广度>80% 动量延续非见顶(样本87天分年不稳)
    #   → bottom_pct=30（超跌买点，已标定）；top_pct 不设（高广度=动量非见顶，见顶假设证伪）
    "breadth.top_pct": None,                 # 见顶线：证伪，不设（高广度是动量延续，非见顶）
    "breadth.bottom_pct": 30.0,              # 超跌买点（标定：广度≤30% 未来 h20 显著正收益）
    "breadth.history_days": 120,             # 历史回溯天数
    "breadth.suspend_rule": "skip",          # 停牌股处理：skip(剔除)/below(按不站上)

    # ---- S3 龙头筛选 ----
    # vol_breakout_mult 标定(2026-12-03)：放量突破 vs 无放量突破超额差异不显著
    #   (量比<1.5 对照 h10 超额 0.99%，量比≥1.5 为 1.05%，≥2.5 反而 0.95%)
    #   → 「放量」并非突破后的增强因子，保留 1.5 作温和过滤即可
    "leader.vol_breakout_mult": 1.5,
    "leader.vol_shrink_mult": 0.7,           # 缩量回踩量比阈值
    "leader.rs_n": 20,                       # 相对强度 N 日

    # ---- S4 首踩 5 日线 + KDJ ----
    # close_pct 已标定(2026-12-03 沪深300 2020-2026 回测)：最优 7%，5~8% 区间平滑
    #   (h10 超额 1.72%，样本 3147，分 7 年均为正超额)
    "pullback.close_pct": 7.0,
    "pullback.vol_min": 1.80,                # 量比 1.80（已回测）
    "pullback.stop_loss": 15.0,              # 止损 15%（已回测）
    "pullback.force_exit_days": 30,          # 强平 30 日（已回测）
    # kdj_d_thresh 已标定：D 阈值 20~50 超额均在 0.68~0.77%，不敏感，30 合理默认
    "pullback.kdj_d_thresh": 30.0,
    "pullback.first_position": 0.10,         # 首仓 ≤10%

    # ---- S5 持股退出 ----
    # 标定(2026-12-03)负向发现：S1/滴滴 在沪深300蓝筹上退出有效性不成立
    #   (S1 放量长阴后 h10 超额为正=反弹；滴滴后「继续跌占比」仅 51.5%≈抛硬币)
    #   两者主战场是题材/游资个股，蓝筹机构定价无洗盘结构 → 仅适用题材股，蓝筹慎用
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
