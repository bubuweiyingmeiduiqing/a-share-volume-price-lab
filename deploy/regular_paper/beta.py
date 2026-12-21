"""Independent end-of-day paper book. No network, broker orders or extra pushes."""
from __future__ import annotations

from collections import Counter
import copy
import fcntl
import hashlib
import json
import math
import os
import tempfile
from pathlib import Path

import pandas as pd

import beta_v2 as v2
import data as dm
import indicators as ind
import portfolio as pf
import strategy as stg

# Partition across releases even when the VPS cron deploys before manual cleanup.
BOOK_DIR = "beta2"
RISK, HEAT, WEIGHT = .005, .02, .20
HALVE, HALT, DAILY = .05, .08, .015
B2_MAX_UNDERCUT = .01


def confirm(c, df, ranks):
    """Legacy setup adapter using the same signals as the independent lanes."""
    if len(df) < 65 or not df.volume.iloc[-1] > 0:
        return False
    lane = c.get("lane") or ("B1" if c["setup"] in ("B1", "PIT_REVERSAL", "DEEP_PIT") else "B2")
    for name, metrics, gaps in watch_signals(df, ranks.get(c["code"], 0)):
        if name == lane and not gaps:
            c.update(lane=lane, signal=metrics)
            return True
    return False


def risk(pos, shares, params):
    exit_value = shares * pos["stop"] * (1 - params.get("portfolio.slippage"))
    amount = shares * pos["entry_price"]
    return max(0., amount + pf.buy_fee(amount, params) - exit_value + pf.sell_fee(exit_value, params))


def throttle(a, params):
    """Advance once per settled session. A failed recovery trial starts a new pause."""
    dd = pf.drawdown(a)
    day = a["equity_history"][-1]["ret"]
    if dd < HALT:
        a.pop("cooldown", None)
        mult = .5 if dd >= HALVE else 1.
    else:
        if "cooldown" not in a or (not a["cooldown"] and day < 0):
            a["cooldown"] = int(params.get("portfolio.stop_days"))
        mult = 0. if a["cooldown"] else .25
        a["cooldown"] = max(0, a["cooldown"] - 1)
    return 0. if day <= -DAILY else mult


def watch_signals(df, rps):
    """Emit watch signals and any remaining conditions for each lane."""
    if len(df) < 65:
        return
    price, vol = df.close, df.volume
    def osc(n):
        lo = df.low.rolling(n).min()
        return 100 * (price - lo) / (df.high.rolling(n).max() - lo).replace(0, float("nan"))
    k = osc(9).ewm(alpha=1/3, adjust=False).mean()
    j = 3*k - 2*k.ewm(alpha=1/3, adjust=False).mean()
    wr = 100 - osc(14)
    if v2.star(df, j.iloc[-1]):
        yield "B1A", f"缩量十字星 J {j.iloc[-1]:.1f}", []
    if j.iloc[-6:-1].min() <= 20 and wr.iloc[-6:-1].max() >= 80:
        gaps = []
        if not j.iloc[-1] > j.iloc[-2]:
            gaps.append("J未回升")
        if not price.iloc[-1] > price.iloc[-2]:
            gaps.append("收盘未涨")
        # A new joint oversold reading starts a fresh confirmation window.
        anchors = [i for i in range(-2, -7, -1) if j.iloc[i] <= 20 and wr.iloc[i] >= 80]
        if not anchors:
            gaps.append("前5日J与WR未同步超卖")
        elif any(price.iloc[i] > df.high.iloc[i-1] and j.iloc[i] > j.iloc[i-1]
                 for i in range(anchors[0]+1, -1)):
            gaps.append("本轮已出现首次反转")
        yield "B1", f"J {j.iloc[-2]:.1f}→{j.iloc[-1]:.1f}，前5日WR最高{wr.iloc[-6:-1].max():.0f}", gaps
    rps = v2.number(rps)
    if rps is None or rps < 80:
        return
    ma5, ma20, ma60 = (price.rolling(n).mean() for n in (5, 20, 60))
    if not (ma20.iloc[-1] > ma20.iloc[-6] and ma60.iloc[-1] > ma60.iloc[-6]):
        return
    breakout = ((price > df.high.shift().rolling(20).max())
                & (vol >= 1.5 * vol.shift().rolling(20).mean()))
    touch = df.low <= ma5 * 1.005
    for i in range(len(df)-2, len(df)-12, -1):
        if not breakout.iloc[i]:
            continue
        if touch.iloc[i+1:-1].any():
            return
        gaps = []
        if not touch.iloc[-1]:
            gaps.append("待首次回踩")
        elif df.low.iloc[-1] < ma5.iloc[-1] * (1 - B2_MAX_UNDERCUT):
            gaps.append("盘中跌破MA5超过1%")
        if price.iloc[-1] < ma5.iloc[-1]:
            gaps.append("收盘低于MA5")
        if not (vol.iloc[-1] < vol.iloc[i] and vol.iloc[-1] < vol.iloc[-6:-1].mean()):
            gaps.append("缩量不足")
        yield "B2", f"池内RPS {rps:.0f}，突破后第{len(df)-1-i}日，MA5 {ma5.iloc[-1]:.2f}", gaps
        return


def research(market, params, trace, book, regime):
    plan, ranks, checked = trace
    rejected = {x["code"]: x["why"] for x in plan.get("industry_skipped", [])}
    buys = {x["code"] for x in book["buys"]}
    result = dict(pool=len(market.bars), valid=0, errors=0, state=plan["state"],
                  open=bool(plan["allow_new"] and not book["filters"]["blocked"]), B1=[], B2=[], B1A=[])
    for code, df in market.bars.items():
        try:
            name = market.meta.get(code, {}).get("name", "")
            if not eligible(code, df, market.meta.get(code, {}), market.date, params):
                continue
            signals = list(watch_signals(df, ranks.get(code, 0)))
            result["valid"] += 1
        except Exception:
            result["errors"] += 1
            continue
        for lane, metrics, gaps in signals:
            if lane == "B1A":
                result[lane].append(dict(code=code, name=name, metrics=metrics))
                continue
            tested = (lane, code) in checked
            passed = checked.get((lane, code), False)
            ordered = passed and code in buys
            if ordered:
                status = "已列模拟计划"
            elif passed:
                status = rejected.get(code) or ("暂停开仓" if not book["mult"] else
                          "下个交易日待核" if not book["for_date"] else "持仓或额度限制")
            elif not plan["allow_new"]:
                status = "市场状态禁开仓"
            elif not tested:
                status = "" if gaps else (plan["reasons"].get((lane, code)) or
                          ("同股已入另一策略" if code in buys else "未进入确认"))
            else:
                status = plan["reasons"].get((lane, code)) or "未确认"
            result[lane].append(dict(code=code, name=name, metrics=metrics, gaps=gaps,
                                     tested=tested, passed=passed, ordered=ordered, status=status))
    for lane in ("B1", "B2"):
        result[lane].sort(key=lambda x: (not x["ordered"], not x["passed"], not x["tested"],
                                         len(x["gaps"]), x["code"]))
    return result


def counts(rows):
    return [len(rows)] + [sum(x[k] for x in rows) for k in ("tested", "passed", "ordered")]


def research_lines(b, full=False):
    r = b.get("research")
    if not r:
        return ["- 本日无筛选记录"] if "research" in b else []
    out = [f"**Beta 筛选回看 · {b['date']} 收盘**",
           f"- 有效行情 {r['valid']}/{r['pool']} 只｜{r['state']}｜"
           + ("市场允许开仓" if r["open"] else "仅观察，市场禁开仓")]
    if "B1A" in r:
        stars = r["B1A"]
        out.append(f"- B1-A 缩量十字星 {len(stars)} 只（仅观察）")
        for x in (stars if full else stars[:2]):
            out.append(f"  - {x['code']} {x['name']}｜{x['metrics']}")
    if r["errors"]:
        out.append(f"- 观察数据异常 {r['errors']} 只，统计不完整")
    info = b.get("plan", {}).get("filters")
    if info and info.get("errors"):
        out.append(f"- 策略计算异常 {len(info['errors'])} 只，已跳过")
    if info and full:
        out.append(f"- Beta {info['version']}｜MA20 上方占比 {info['above_ma20']}｜"
                   f"上涨占比 {info['up_ratio']}｜强概念 {info['strong']}｜{info['blocked'] or '市场通过'}")
        for code, item in info["decisions"].items():
            out.append(f"  - 策略形态 {item['lane']} {code}｜"
                       f"{item['reason'] or '通过确认'}｜ATR14 {item.get('atr', '—')}｜"
                       f"同业 {item.get('peers', '—')} 只｜同业净额(亿) "
                       f"{item.get('peer1', '—')}/{item.get('peer5', '—')}")
    out.append("- 观察 → 策略形态成立 → 策略确认 → 模拟买单（非成交）")
    for lane in ("B1", "B2"):
        rows = r[lane]
        out.append(f"- {lane} " + " → ".join(map(str, counts(rows))))
        # Planned orders already have their own section in the push.
        shown = rows if full else [x for x in rows if not x["ordered"]][:2]
        for x in shown:
            why = "、".join(x["gaps"] + ([x["status"]] if x["status"] else []))
            out.append(f"  - {x['name']} {x['code']}｜{x['metrics']}｜{why}")
    return out


def cycle_research(root, history):
    days = []
    for h in history[-5:]:
        try:
            env = json.loads((root / (h["date"] + ".snapshot")).read_bytes())
            b = env["book"]
            if (b["date"] == h["date"] and b.get("research")
                    and hashlib.sha256(encode(b)).hexdigest() == env["sha256"]):
                days.append(b["research"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
    out = [f"- 筛选记录覆盖 {len(days)}/5 日，按股票去重"]
    if days:
        for lane in ("B1", "B2"):
            rows = [x for d in days for x in d[lane]]
            seen = {x["code"] for x in rows}
            passed = {x["code"] for x in rows if x["passed"]}
            ordered = {x["code"] for x in rows if x["ordered"]}
            out.append(f"- {lane} 观察 {len(seen)} 只，确认 {len(passed)} 只，列入模拟计划 {len(ordered)} 只")
    return out


def eligible(code, df, meta, date, params):
    """Liquidity, integrity and tradability checks shared by both Beta lanes."""
    if df is None or len(df) < max(65, int(params.get("holding.ma_long")) + 5,
                                   int(params.get("universe.min_history_days"))):
        return False
    if str(df.date.iloc[-1]) != date or not df.date.is_monotonic_increasing or not df.date.is_unique:
        return False
    name = str(meta.get("name") or "")
    if (params.get("universe.exclude_st") and "ST" in name.upper()) or "退" in name:
        return False
    if params.get("universe.exclude_bse") and ind.is_bse(code):
        return False
    mv = v2.number(meta.get("float_mv", 0))
    if mv is None or (mv and mv < params.get("universe.min_float_mv")):
        return False
    row = df.iloc[-1]
    if not (row.close >= params.get("universe.min_price") and row.volume > 0
            and stg._avg_amount(df, 20) >= params.get("universe.min_amount_20d")):
        return False
    if not all(v2.number(v) is not None and float(v) > 0 for v in df.volume.tail(31)):
        return False
    return not (params.get("universe.exclude_limit_up_today")
                and ind.is_limit_up(code, name, row, float(df.close.iloc[-2])))


def candidate(code, df, meta, lane, metrics, params, regime):
    """Keep the left-side pullback checks out of the breakout lane."""
    rank_score = round(100 * ind.close_position(df.iloc[-1]), 3)
    if lane == "B1":
        c, why = stg.analyze_stock(code, df, meta, str(df.date.iloc[-1]), params, regime)
        if not c or c["setup"] not in ("PIT_REVERSAL", "DEEP_PIT"):
            return None, why or "未形成缩量回撤反转"
        c.update(lane=lane, signal=f"超卖首次回升 {metrics}", rank_score=rank_score)
        return c, ""
    if lane != "B2":
        return None, "仅观察"
    price = float(df.close.iloc[-1])
    distance = float(params.get("entry.stop_loss"))
    risk_pct = float(params.get("portfolio.risk_per_trade"))
    label = "突破首次缩量回踩"
    return dict(code=code, name=meta.get("name", code), industry=meta.get("industry", ""),
                setup=lane, setup_cn=label, lane=lane, signal=f"{label} {metrics}",
                reasons=[label, metrics], close=price, stop=price * (1 - distance),
                stop_pct=distance, risk_per_trade=risk_pct,
                target_weight=min(params.get("portfolio.max_weight"), risk_pct / distance),
                gap_max=params.get("entry.gap_max"), max_chase=params.get("entry.max_chase"),
                rank_score=rank_score, score=rank_score), ""


def lane_plan(market, regime, params, held, ranks, info, flows):
    """Apply setup-specific rules before the shared portfolio limits."""
    plan = dict(state=regime.state, cap=regime.cap, allow_new=regime.allow_new,
                held_industries={pos["code"]: market.industries.get(pos["code"], "未分类")
                                 if market.industry_date else pos.get("industry", "未分类")
                                 for pos in held},
                candidates=[], industry_skipped=[], reasons={})
    checked = {}
    if not regime.allow_new:
        return plan, checked
    candidates = []
    for code, df in market.bars.items():
        meta = market.meta.get(code, {})
        try:
            if not eligible(code, df, meta, market.date, params):
                continue
            signals = list(watch_signals(df, ranks.get(code, 0)))
            # A dual setup may only reserve one slot. Try B2 first in a trend.
            for lane, metrics, gaps in reversed(signals):
                if lane == "B1A" or gaps:
                    continue
                key = (lane, code)
                c, why = candidate(code, df, meta, lane, metrics, params, regime)
                if not c:
                    plan["reasons"][key] = why
                    continue
                reason = v2.entry(c, df, info, flows)
                info["decisions"][code]["reason"] = reason
                plan["reasons"][key] = reason
                checked[key] = not reason
                if not reason:
                    candidates.append(c)
                    break
        except (KeyError, ValueError, TypeError, IndexError, AttributeError, ArithmeticError) as exc:
            info.setdefault("errors", {})[code] = type(exc).__name__
    candidates.sort(key=lambda c: (-c["rank_score"], c["code"]))
    plan["candidates"], plan["industry_skipped"] = stg.screen_industries(
        candidates, held, plan, params)
    return plan, checked


def orders(a, market, regime, params, nxt, mult, trace=None, board=None):
    returns = {s: ind.ret(d, 20) for s, d in market.bars.items()
               if len(d) >= 21 and market.bar(s) is not None}
    ranks = (pd.Series(returns, dtype=float).rank(pct=True) * 100).to_dict()
    info, flows = v2.context(market.date, regime, board)
    if regime.state == "REPAIR":
        mult *= .5
    plan, checked = lane_plan(market, regime, params, a["positions"], ranks, info, flows)
    if trace is not None:
        trace.extend([plan, ranks, checked])
    return size_plan(a, regime, params, nxt, mult, plan, info)


def size_plan(a, regime, params, nxt, mult, plan, info):
    """Reserve whole lots within the account, stop-loss and industry budgets."""
    book = {"for_date": nxt, "buys": [], "mult": mult, "digest": params.digest, "filters": info}
    if info["blocked"] or not mult or not nxt or not plan["allow_new"]:
        return book
    eq = pf.equity(a)
    held = a["positions"]
    room = min(a["cash"], eq * plan["cap"] * mult - sum(pf.position_value(p) for p in held))
    heat = HEAT * eq * mult - sum(risk(p, p["shares"], params) for p in held)
    slots = int(params.get("portfolio.slots"))
    if plan["state"] == "COLD":
        slots = min(slots, int(params.get("portfolio.cold_max_positions")))
    for c in plan["candidates"]:
        if len(held) + len(book["buys"]) >= slots:
            break
        if any(p["code"] == c["code"] for p in held):
            continue
        limit = math.floor(c["close"] * (1 + min(c["gap_max"], c["max_chase"])) * 100) / 100
        budget = min(room, eq * min(WEIGHT, c["target_weight"]) * mult)
        loss = min(heat, eq * min(RISK, c["risk_per_trade"]) * mult)
        if budget <= 0 or loss <= 0 or limit <= c["stop"]:
            continue
        n = int(min(budget / limit, loss / (limit - c["stop"])) // 100) * 100
        while n >= 100:
            cost = n * limit + pf.buy_fee(n * limit, params)
            worst = risk(dict(entry_price=limit, stop=c["stop"]), n, params)
            if cost <= budget and worst <= loss:
                book["buys"].append(dict(c, shares=n, limit=limit, risk_budget=loss,
                                         entry_regime=regime.state))
                heat -= worst
                room -= cost
                break
            n -= 100
    return book


def defer(a, pos, price, date, reason, params, shares=None):
    # Never replace a queued liquidation with a smaller exit.
    n = shares or pos["shares"]
    if n >= pos.get("exit", {}).get("shares", 0):
        pos["exit"] = dict(shares=n, reason=reason, date=date)
    return {"action": "次日卖出", "code": pos["code"]}


def execute(a, plan, market, params):
    date = market.date
    notes = []
    slip = params.get("portfolio.slippage")
    for p in list(a["positions"]):
        x = p.get("exit")
        if not x or x["date"] >= date or p["entry_date"] >= date:
            continue
        code = p["code"]
        bar = market.bar(code)
        floor = ind.limit_down_price(market.prev_close(code), ind.limit_ratio(code, p["name"]))
        if bar is None or floor <= 0 or not math.isfinite(bar.open) or bar.open <= floor:
            notes.append(f"{code} 无有效开盘或跌停，卖出顺延")
            continue
        px = max(float(bar.open), floor / (1 - slip))
        result = pf.sell(a, p, px, date, x["reason"], params, shares=x["shares"])
        a["trades"][-1].update(lane=p["lane"], beta_version=p.get("beta_version", "1"))
        p.pop("exit")
        notes.append(f"{p['lane']} 卖 {code} {result['shares']}股 {result['price']:.3f} {x['reason']}")
    if plan.get("for_date") != date or plan.get("digest") != params.digest:
        if plan.get("buys"):
            notes.append("日期或参数变化，买单失效")
        return notes
    for c in plan["buys"]:
        code, n = c["code"], c["shares"]
        bar = market.bar(code)
        prev = market.prev_close(code)
        ceiling = ind.limit_up_price(prev, ind.limit_ratio(code, c["name"]))
        if (bar is None or not 0 < float(bar.open) < min(c["limit"], ceiling)
                or abs(prev - c["close"]) > .005):
            notes.append(f"{c['lane']} {code} 未成交")
            continue
        px = min(float(bar.open) * (1 + slip), c["limit"])
        fee = pf.buy_fee(px*n, params)
        cost = px*n + fee
        p = {k: c[k] for k in ("code", "name", "lane", "setup", "industry", "stop",
                               "entry_regime", "shares")}
        p.update(beta_version=c.get("beta_version", "1"), atr14=c.get("atr14"))
        p.update(entry_price=px, entry_date=date, entry_fee_per_share=fee/n, fee=fee,
                 cost_amount=cost, last_close=px, peak_price=px, partial_done=False,
                 below_ma_days=0, risk_amount=risk(dict(c, entry_price=px), n, params))
        if cost > a["cash"] or p["risk_amount"] > c["risk_budget"] + .01:
            raise ValueError("订单超出预留资金或风险")
        a["cash"] -= cost
        a["positions"].append(p)
        notes.append(f"{p['lane']} 买 {code} {n}股 {px:.3f}")
    return notes


def check(a):
    basis = sum((p["entry_price"] + p["entry_fee_per_share"]) * p["shares"]
                for p in a["positions"])
    expected = a["initial"] + sum(t["pnl"] for t in a["trades"]) - basis
    if (not math.isfinite(a["cash"]) or a["cash"] < 0 or
            abs(expected - a["cash"]) > .01 * (1 + len(a["trades"]))):
        raise ValueError("Beta 资金对账失败")


def encode(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()


def read(root):
    path = root / "book.json"
    if not path.exists():
        if any(root.glob("*.snapshot")):
            raise ValueError("Beta 主账本缺失")
        return None
    envelope = json.loads(path.read_bytes())
    b = envelope["book"]
    if hashlib.sha256(encode(b)).hexdigest() != envelope["sha256"]:
        raise ValueError("Beta 账本校验失败")
    check(b["account"])
    return b


def atomic(path, payload):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(payload)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def lines(b):
    plan = b["plan"]
    out = [f"**Beta 独立模拟 · {plan['for_date'] or '下一交易日待核'}**"]
    filters = plan.get("filters")
    if filters:
        out.append(f"- Beta {filters['version']}｜{filters['state']}｜"
                   f"{filters['blocked'] or '强势概念 ' + str(filters['strong']) + ' 个'}｜"
                   f"风险倍率 {plan['mult']:g}")
        reasons = Counter(d["reason"] for d in filters["decisions"].values() if d["reason"])
        if reasons:
            out.append("- 新增拦截 " + "，".join(f"{k} {v}" for k, v in reasons.items()))
    for c in plan["buys"]:
        out.append(f"- {c['lane']} {c['code']} {c['name']} {c['signal']}｜竞价限买 "
                   f"{c['limit']:.2f} × {c['shares']}股，止损参考 {c['stop']:.2f}")
    if not plan["buys"]:
        out.append("- B1 / B2 无新买单" if plan["mult"] else "- 风控暂停开仓")
    for p in b["account"]["positions"]:
        x = p.get("exit")
        action = f"次日卖 {x['shares']}股 {x['reason']}" if x else f"持有 {p['shares']}股，止损参考 {p['stop']:.2f}"
        out.append(f"- {p['lane']} {p['code']} {action}")
    return out + research_lines(b)


def preview(state, date):
    b = read(Path(state) / BOOK_DIR)
    if not b or b["plan"]["for_date"] != date:
        return "\n\n**Beta** 暂无当日有效计划。"
    return "\n\n" + "\n".join(lines(b))


def review(b):
    a = b["account"]
    s = pf.stats(a)
    h = a["equity_history"]
    month = b["date"][:6]
    base = next((x["equity"] for x in reversed(h) if x["date"][:6] != month), a["initial"])
    out = [f"**Beta 独立复盘 · {b['date']}**",
           f"- 净值 {h[-1]['equity']/a['initial']:.4f}｜今日 {h[-1]['ret']:+.2%}｜"
           f"月盈亏 {h[-1]['equity']-base:+,.2f} 元｜最大回撤 {s['max_dd']:.2%}"]
    version = b["plan"].get("filters", {}).get("version", "1")
    for lane in ("B1", "B2"):
        def current(t):
            return t["lane"] == lane and t.get("beta_version", "1") == version
        closed = [t for t in pf.closed_trades(a) if current(t)]
        gross = sum(max(0, t["pnl"]) for t in closed)
        loss = sum(max(0, -t["pnl"]) for t in closed)
        pf_text = f"{gross/loss:.2f}" if loss else ("∞" if gross else "—")
        wins = sum(t["pnl"] > 0 for t in closed)
        win = f"{wins/len(closed):.0%}" if closed else "—"
        realized = sum(t["pnl"] for t in a["trades"] if current(t))
        floating = sum((p["last_close"] - p["entry_price"] - p["entry_fee_per_share"]) * p["shares"]
                       for p in a["positions"] if current(p))
        out.append(f"- {lane} v{version} 完整平仓 {len(closed)} 笔，胜率 {win}，PF {pf_text}，"
                   f"已实现 {realized:+.2f}，浮盈亏 {floating:+.2f}")
    return "\n".join(out + ["- " + note for note in b["notes"]])


def step(old, market, regime, params, nxt, board=None):
    date = market.date
    a = old["account"] if old else pf.new_account(params)
    previous = old["plan"] if old else {}
    if old and previous["for_date"] and previous["for_date"] != date:
        raise ValueError("Beta 缺交易日，请按时间顺序补算")
    # Never let the current liquidity ranking erase an existing position.
    quotes = copy.copy(market)
    quotes.bars = market.bars.copy()
    for p in a["positions"] + previous.get("buys", []):
        code = p["code"]
        if quotes.bar(code) is None and market.source == "akshare":
            try:
                quotes.bars[code] = dm.daily(code, date)
            except Exception:
                pass
    notes = execute(a, previous, quotes, params)
    missing = []
    for p in a["positions"]:
        bar = quotes.bar(p["code"])
        if bar is None or len(quotes.bars[p["code"]]) < 65:
            missing.append(p["code"])
            continue
        if p["entry_date"] == date and bar.low <= p["stop"]:
            defer(a, p, None, date, "买入日触及止损，T+1", params)
    pf.settle(a, date, quotes, regime, params, on_exit=defer)
    pf.mark(a, date, quotes, params, legacy_halt=False)
    check(a)
    mult = throttle(a, params)
    if missing:
        notes.append("持仓缺行情，沿用上次估值并暂停买入 " + ",".join(missing))
    trace = []
    plan = orders(a, market, regime, params, nxt, 0. if missing else mult, trace, board)
    try:
        observations = research(market, params, trace, plan, regime)
    except Exception as exc:
        print(f"[beta research] {exc!r}")
        observations = None
    return dict(account=a, plan=plan, notes=notes, date=date, research=observations)


def close(state, reports, market, regime, params, nxt, board=None):
    root = Path(state) / BOOK_DIR
    dest = Path(reports) / BOOK_DIR
    for folder in (root, dest):
        folder.mkdir(parents=True, exist_ok=True)
    with (root / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        b = read(root)
        if b and b["date"] > market.date:
            raise ValueError("禁止倒序结算")
        if not b or b["date"] != market.date:
            b = step(b, market, regime, params, nxt, board)
            payload = encode(dict(book=b, sha256=hashlib.sha256(encode(b)).hexdigest()))
            atomic(root / (market.date + ".snapshot"), payload)
            atomic(root / "book.json", payload)
        summary = review(b)
        history = b["account"]["equity_history"]
        if len(history) % 5 == 0:
            base = history[-6]["equity"] if len(history) > 5 else b["account"]["initial"]
            period = [f"**Beta 五日复盘** {history[-5]['date']} 至 {market.date}",
                      f"- 账户收益 {history[-1]['equity']/base-1:+.2%}"]
            version = b["plan"].get("filters", {}).get("version", "1")
            for lane in ("B1","B2"):
                trades = [t for t in b["account"]["trades"]
                          if t["lane"] == lane and t.get("beta_version", "1") == version
                          and t["date"] >= history[-5]["date"]]
                period.append(f"- {lane} v{version} 本期已实现 {sum(t['pnl'] for t in trades):+.2f} 元")
            period.extend(cycle_research(root, history))
            cycle = "\n".join(period)
            atomic(dest / (market.date + "-cycle.md"), cycle.encode())
            summary += "\n\n" + cycle
        detail = "\n".join(research_lines(b, full=True))
        atomic(dest / (market.date + ".md"), (summary + "\n\n" + detail).encode())
        return "\n\n" + "\n".join(lines(b)) + "\n\n" + summary
