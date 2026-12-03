# -*- coding: utf-8 -*-
"""
S6 轮动方向预测（行业级）

判断资金下一步最可能流向的行业，输出「蓄势/启动/确认」三阶段候选。
纯函数：输入各行业的 RS 排名历史 + 资金流 + 涨停集中度，输出候选。

三阶段规则（参数可配置）：
  蓄势 = RS 排名连续 N 日自后 50% 抬升 + 资金净流入由负转正
  启动 = 单日涨幅排名前 K 且 资金净流入排名前 K 共振
  确认 = 涨停板集中度该板块 ≥ X 只
"""
from __future__ import annotations

from typing import Any

from .config import DEFAULTS


def _rs_rising(rank_history: list[int], n: int) -> bool:
    """RS 排名连续 N 日抬升（排名数值变小 = 抬升），且起点在后 50% 之外不可考，仅看趋势。"""
    if not rank_history or len(rank_history) < n + 1:
        return False
    recent = rank_history[-(n + 1):]
    # 排名数值递减 = 相对强度抬升
    return all(recent[i] > recent[i + 1] for i in range(len(recent) - 1))


def rotation_analysis(sectors: list[dict], params: dict | None = None) -> dict:
    """
    sectors: 每个行业 dict，字段：
        name            行业名
        rs_rank_history 近 N 日 RS 排名列表（数值小=强）
        fund_flow_today 今日资金净流入（元）
        fund_flow_prev  昨日资金净流入（元）
        pct_chg_rank    今日涨幅排名（数值小=涨幅大）
        fund_flow_rank  今日资金流排名（数值小=流入多）
        zt_count        该板块涨停家数
    返回：候选列表，每个含 stage + 依据（来源时间由调用方注入）。
    """
    p = params or DEFAULTS
    n = p.get("rotation.rs_rise_days", 3)
    top_k = p.get("rotation.top_k", 5)
    confirm_cnt = p.get("rotation.confirm_limit_cnt", 3)

    results = []
    for s in sectors:
        name = s["name"]
        rs_hist = s.get("rs_rank_history", [])
        flow_today = s.get("fund_flow_today")
        flow_prev = s.get("fund_flow_prev")
        pct_rank = s.get("pct_chg_rank")
        flow_rank = s.get("fund_flow_rank")
        zt = s.get("zt_count", 0)

        # 蓄势：RS 连续抬升 + 资金由负转正
        rising = _rs_rising(rs_hist, n)
        flow_turn = (flow_prev is not None and flow_prev < 0 and
                     flow_today is not None and flow_today > 0)
        xushi = rising and flow_turn

        # 启动：涨幅前 K 且 资金流前 K
        qidong = (pct_rank is not None and pct_rank <= top_k and
                  flow_rank is not None and flow_rank <= top_k)

        # 确认：涨停集中度 ≥ X
        queren = zt is not None and zt >= confirm_cnt

        # 阶段优先级：确认 > 启动 > 蓄势
        if queren:
            stage = "确认"
        elif qidong:
            stage = "启动"
        elif xushi:
            stage = "蓄势"
        else:
            stage = None

        if stage:
            results.append({
                "name": name,
                "stage": stage,
                "evidence": {
                    "rs_rising": rising,
                    "flow_turn": flow_turn,
                    "pct_chg_rank": pct_rank,
                    "fund_flow_rank": flow_rank,
                    "zt_count": zt,
                },
            })

    # 按阶段排序：确认 > 启动 > 蓄势
    order = {"确认": 0, "启动": 1, "蓄势": 2}
    results.sort(key=lambda x: order[x["stage"]])
    return {"candidates": results, "rules": {"rs_rise_days": n, "top_k": top_k,
                                             "confirm_cnt": confirm_cnt}}
