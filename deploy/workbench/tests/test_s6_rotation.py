# -*- coding: utf-8 -*-
"""S6 轮动预测 验收测试（AC-S6.1 ~ AC-S6.4）。"""
from wb.rotation import rotation_analysis


def test_three_stages():
    """AC-S6.2：三阶段判定规则正确。"""
    sectors = [
        # 蓄势：RS 连续抬升 + 资金由负转正
        {"name": "半导体", "rs_rank_history": [40, 30, 20, 10],
         "fund_flow_prev": -1e8, "fund_flow_today": 2e8,
         "pct_chg_rank": 20, "fund_flow_rank": 20, "zt_count": 0},
        # 启动：涨幅前5 且 资金流前5
        {"name": "白酒", "rs_rank_history": [10, 9, 8],
         "fund_flow_prev": 1e8, "fund_flow_today": 3e8,
         "pct_chg_rank": 2, "fund_flow_rank": 3, "zt_count": 1},
        # 确认：涨停集中度 ≥ 3
        {"name": "机器人", "rs_rank_history": [5, 4],
         "fund_flow_prev": 5e8, "fund_flow_today": 6e8,
         "pct_chg_rank": 1, "fund_flow_rank": 1, "zt_count": 5},
    ]
    r = rotation_analysis(sectors)
    stages = {c["name"]: c["stage"] for c in r["candidates"]}
    assert stages["半导体"] == "蓄势"
    assert stages["白酒"] == "启动"
    assert stages["机器人"] == "确认"


def test_stage_priority():
    """AC-S6.2：确认 > 启动 > 蓄势 优先级。"""
    s = {"name": "X", "rs_rank_history": [10, 5, 2],
         "fund_flow_prev": -1e8, "fund_flow_today": 2e8,
         "pct_chg_rank": 1, "fund_flow_rank": 1, "zt_count": 4}
    r = rotation_analysis([s])
    assert r["candidates"][0]["stage"] == "确认"   # 同时满足启动+确认，取确认


def test_evidence_traceable():
    """AC-S6.3：候选含阶段 + 依据，可追溯到数值。"""
    sectors = [{"name": "半导体", "rs_rank_history": [40, 30, 20, 10],
                "fund_flow_prev": -1e8, "fund_flow_today": 2e8,
                "pct_chg_rank": 20, "fund_flow_rank": 20, "zt_count": 0}]
    r = rotation_analysis(sectors)
    c = r["candidates"][0]
    assert c["evidence"]["rs_rising"] is True
    assert c["evidence"]["flow_turn"] is True
    assert c["evidence"]["zt_count"] == 0


def test_params_configurable():
    """AC-S6.2：规则参数（N、前K、X）可配置。"""
    sectors = [{"name": "X", "rs_rank_history": [40, 30, 20, 10],
                "fund_flow_prev": -1e8, "fund_flow_today": 2e8,
                "pct_chg_rank": 8, "fund_flow_rank": 8, "zt_count": 2}]
    # top_k=10, confirm=2 -> 启动+确认都满足 -> 确认（优先级最高）
    r = rotation_analysis(sectors, {"rotation.top_k": 10, "rotation.confirm_limit_cnt": 2,
                                    "rotation.rs_rise_days": 3})
    assert r["candidates"][0]["stage"] == "确认"
    # top_k=3, confirm=5 -> 启动不满足(rank 8>3)、确认不满足(2<5) -> 退到蓄势
    r2 = rotation_analysis(sectors, {"rotation.top_k": 3, "rotation.confirm_limit_cnt": 5,
                                     "rotation.rs_rise_days": 3})
    assert r2["candidates"][0]["stage"] == "蓄势"
