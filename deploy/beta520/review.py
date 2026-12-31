# -*- coding: utf-8 -*-
"""5 日复盘统计。"""
from __future__ import annotations

import pandas as pd

import config as cfg


def _num(s) -> pd.Series:
    return pd.to_numeric(s, errors="coerce")


def _stats(df: pd.DataFrame, col: str) -> dict | None:
    if df is None or df.empty:
        return None
    x = _num(df[col]).dropna()
    if x.empty:
        return None
    return dict(n=int(len(x)), win=float((x > 0).mean()), avg=float(x.mean()),
                med=float(x.median()), mx=float(x.max()), mn=float(x.min()))


def _fmt_stats(title: str, s: dict | None) -> str:
    if not s:
        return f"- {title}：无样本"
    return (f"- {title}：净收益为正占比 **{s['win']*100:.1f}%**（n={s['n']}），"
            f"平均 **{s['avg']*100:+.2f}%**，中位数 {s['med']*100:+.2f}%，"
            f"最好 {s['mx']*100:+.2f}% / 最差 {s['mn']*100:+.2f}%")


def _closed_stats(df: pd.DataFrame) -> dict | None:
    if df is None or df.empty:
        return None
    x = _num(df["ret_net"]).dropna()
    if x.empty:
        return None
    wins = x[x > 0]
    losses = x[x <= 0]
    pf = float(wins.sum() / abs(losses.sum())) if len(losses) and losses.sum() != 0 else None
    return dict(n=int(len(x)), win=float((x > 0).mean()), avg=float(x.mean()),
                med=float(x.median()), pf=pf,
                hold=float(_num(df["held_sessions"]).dropna().mean()) if _num(df["held_sessions"]).notna().any() else None)


def build_review(ledger: pd.DataFrame, push_history: pd.DataFrame, block_n: int = 5) -> str:
    if push_history is None or len(push_history) < block_n:
        return f"## 5日统计\n- 推送记录不足 {block_n} 次，暂不统计。"
    ph = push_history.copy()
    ph["push_date"] = ph["push_date"].astype(str)
    ph = ph.sort_values("push_date").tail(block_n)
    block = set(ph["push_date"].tolist())
    picks = ledger[ledger["push_date"].astype(str).isin(block)].copy() if not ledger.empty else ledger

    lines = [f"## 5日统计（最近 {block_n} 次推送：{min(block)} ~ {max(block)}）"]
    signals = picks[picks["entry_px"].notna()].copy() if not picks.empty else picks
    execs = signals[(signals["executable"] == 1) &
                    (signals["status"].isin(["holding", "exit_pending", "closed"]))].copy() if not signals.empty else signals
    pending = picks[picks["entry_px"].isna()] if not picks.empty else picks
    lines.append(f"- 研究Top10信号：{len(picks)} 只；有开盘参考价 {len(signals)}，无参考价 {len(pending)}")
    orders = int((picks["executable"] == 1).sum()) if len(picks) else 0
    lines.append(f"- 该批模拟委托 {orders} 笔，已成交 {len(execs)} 笔，未成交或待执行 {orders-len(execs)} 笔")
    lines.append(_fmt_stats("研究信号·截至今日（扣0.3%双边）", _stats(signals, "ret_to_date_net")))
    lines.append(_fmt_stats("研究信号·满5日（扣0.3%双边）", _stats(signals, "ret5_net")))
    if not execs.empty:
        lines.append(_fmt_stats("组合可执行·截至今日（扣0.3%双边）", _stats(execs, "ret_to_date_net")))
    else:
        lines.append("- 组合可执行：本周无成交（大盘过滤/批量日/空位已满）")
    # 基准
    if not signals.empty:
        b = _num(signals["bench_to_date"])
        r = _num(signals["ret_to_date_net"])
        if b.notna().any() and r.notna().any():
            lines.append(f"- 同期沪深300（按各自入场日）：平均 {b.mean()*100:+.2f}%；"
                         f"超额（研究信号）{ (r.mean()-b.mean())*100:+.2f}%")
    # 策略离场
    closed = execs[execs["status"] == "closed"].copy() if not execs.empty else execs
    cs = _closed_stats(closed)
    if cs:
        pf = "—" if cs["pf"] is None else f"{cs['pf']:.2f}"
        hold = "—" if cs["hold"] is None else f"{cs['hold']:.1f}"
        lines.append(f"- 按策略离场（组合实际）：已平仓 {cs['n']} 笔，胜率 **{cs['win']*100:.1f}%**，"
                     f"平均 **{cs['avg']*100:+.2f}%**，中位数 {cs['med']*100:+.2f}%，"
                     f"盈利因子 {pf}，平均持有 {hold} 日")
        if "exit_reason" in closed.columns:
            vc = closed["exit_reason"].fillna("unknown").value_counts()
            lines.append("- 离场原因：" + "，".join(f"{k} {v}" for k, v in vc.items()))
    else:
        lines.append("- 按策略离场（组合实际）：该批暂无已平仓交易")
    # 环境
    def _b(x):
        return x.astype(str).str.lower().isin(["true", "1", "1.0"])
    lines.append(f"- 环境：大盘 MA200 下方 {int(_b(ph['in_bear']).sum())} 天；"
                 f"批量日 {int(_b(ph['batch_day']).sum())} 天；"
                 f"日均信号 {ph['n_signals'].mean():.1f}；日均 Top10 {ph['n_top'].mean():.1f}；"
                 f"日均可执行 {ph['n_executable'].mean():.1f}")
    # 最佳/最差
    if not signals.empty:
        s = signals.copy()
        s["r"] = _num(s["ret_to_date_net"])
        s = s.sort_values("r", ascending=False)
        top = "；".join(f"{r['code']} {r['name']} {r['r']*100:+.1f}%" for _, r in s.head(3).iterrows())
        bot = "；".join(f"{r['code']} {r['name']} {r['r']*100:+.1f}%" for _, r in s.tail(3).iterrows())
        lines.append(f"- 最佳：{top}")
        lines.append(f"- 最差：{bot}")
    # 累计
    if not ledger.empty:
        all_sig = ledger[ledger["entry_px"].notna()].copy()
        all_exec = all_sig[(all_sig["executable"] == 1) &
                           (all_sig["status"].isin(["holding", "exit_pending", "closed"]))].copy()
        all_closed = all_exec[all_exec["status"] == "closed"]
        s1 = _stats(all_sig, "ret_to_date_net")
        c1 = _closed_stats(all_closed)
        if s1:
            lines.append(f"- 累计：研究信号 {s1['n']} 只，净收益为正占比 {s1['win']*100:.1f}%，平均 {s1['avg']*100:+.2f}%；"
                         f"已平仓 {c1['n'] if c1 else 0} 笔"
                         + (f"，胜率 {c1['win']*100:.1f}%，平均 {c1['avg']*100:+.2f}%" if c1 else ""))
    lines.append("- 口径：买入=信号次日开盘；5日=买入后第5个交易日收盘；"
                 "收益默认扣 0.3% 双边成本；研究信号含涨停/无空位的“影子入场”，组合可执行只算真正占空位的交易。")
    lines.append("- 触发：每第 5 次推送复盘；满5日子集需入场后满5个交易日，第一次复盘可能为 0 样本。")
    lines.append("- 复盘纪律：样本 <30 笔时只看执行，不用 5 日结果调参数；重点看大盘过滤、批量日、"
                 "评分分布、可执行与研究的差距。")
    return "\n".join(lines)
