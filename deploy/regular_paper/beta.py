"""Independent end-of-day paper book. No network, broker orders or extra pushes."""
from __future__ import annotations

import copy
import fcntl
import hashlib
import json
import math
import os
import tempfile
from pathlib import Path

import pandas as pd

import data as dm
import indicators as ind
import portfolio as pf
import strategy as stg

RISK, HEAT, WEIGHT = .005, .02, .20
HALVE, HALT, DAILY = .05, .08, .015


def confirm(c, df, ranks):
    """Filter original, regime-approved setups before industry/slot truncation."""
    price, vol = df.close, df.volume
    if len(df) < 65 or vol.iloc[-1] <= 0:
        return False
    if c["setup"] in ("PIT_REVERSAL", "DEEP_PIT"):
        def oscillator(n):
            lo = df.low.rolling(n).min()
            return 100 * (price - lo) / (df.high.rolling(n).max() - lo).replace(0, float("nan"))
        k = oscillator(9).ewm(alpha=1/3, adjust=False).mean()
        j = 3*k - 2*k.ewm(alpha=1/3, adjust=False).mean()
        wr = 100 - oscillator(14)
        if not (j.iloc[-6:-1].min() <= 20 and wr.iloc[-6:-1].max() >= 80
                and j.iloc[-1] > j.iloc[-2] and price.iloc[-1] > price.iloc[-2]):
            return False
        c.update(lane="B1", signal=f"超卖回升 J {j.iloc[-1]:.1f} WR {wr.iloc[-1]:.1f}")
        return True

    rps = ranks.get(c["code"], 0)
    ma5, ma20, ma60 = (price.rolling(n).mean() for n in (5, 20, 60))
    if not (rps >= 80 and ma20.iloc[-1] > ma20.iloc[-6]
            and ma60.iloc[-1] > ma60.iloc[-6] and price.iloc[-1] >= ma5.iloc[-1]):
        return False
    breakout = ((price > df.high.shift().rolling(20).max())
                & (vol >= 1.5 * vol.shift().rolling(20).mean()))
    touch = df.low <= ma5 * 1.005
    for i in range(len(df)-2, len(df)-12, -1):
        if breakout.iloc[i]:
            if (touch.iloc[-1] and not touch.iloc[i+1:-1].any()
                    and vol.iloc[-1] < vol.iloc[i] and vol.iloc[-1] < vol.iloc[-6:-1].mean()):
                c.update(lane="B2", signal=f"首次缩量回踩 MA5，池内 RPS20 {rps:.0f}")
                return True
            break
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


def orders(a, market, regime, params, nxt, mult):
    returns = {s: ind.ret(d, 20) for s, d in market.bars.items()
               if len(d) >= 21 and market.bar(s) is not None}
    ranks = (pd.Series(returns, dtype=float).rank(pct=True) * 100).to_dict()
    plan = stg.build_plan(market, regime, params, a["positions"],
                          qualify=lambda c, df: confirm(c, df, ranks))
    book = {"for_date": nxt, "buys": [], "mult": mult, "digest": params.digest}
    if not mult or not nxt or not plan["allow_new"]:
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
        a["trades"][-1]["lane"] = p["lane"]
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
    for c in plan["buys"]:
        out.append(f"- {c['lane']} {c['code']} {c['name']} {c['signal']}｜竞价限买 "
                   f"{c['limit']:.2f} × {c['shares']}股，止损参考 {c['stop']:.2f}")
    if not plan["buys"]:
        out.append("- B1 / B2 无新买单" if plan["mult"] else "- 风控暂停开仓")
    for p in b["account"]["positions"]:
        x = p.get("exit")
        action = f"次日卖 {x['shares']}股 {x['reason']}" if x else f"持有 {p['shares']}股，止损参考 {p['stop']:.2f}"
        out.append(f"- {p['lane']} {p['code']} {action}")
    return out


def preview(state, date):
    b = read(Path(state) / "beta")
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
    for lane in ("B1", "B2"):
        closed = [t for t in pf.closed_trades(a) if t["lane"] == lane]
        gross = sum(max(0, t["pnl"]) for t in closed)
        loss = sum(max(0, -t["pnl"]) for t in closed)
        pf_text = f"{gross/loss:.2f}" if loss else ("∞" if gross else "—")
        wins = sum(t["pnl"] > 0 for t in closed)
        win = f"{wins/len(closed):.0%}" if closed else "—"
        realized = sum(t["pnl"] for t in a["trades"] if t["lane"] == lane)
        floating = sum((p["last_close"] - p["entry_price"] - p["entry_fee_per_share"]) * p["shares"]
                       for p in a["positions"] if p["lane"] == lane)
        out.append(f"- {lane} 完整平仓 {len(closed)} 笔，胜率 {win}，PF {pf_text}，"
                   f"已实现 {realized:+.2f}，浮盈亏 {floating:+.2f}")
    return "\n".join(out + ["- " + note for note in b["notes"]])


def step(old, market, regime, params, nxt):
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
    plan = orders(a, market, regime, params, nxt, 0. if missing else mult)
    return dict(account=a, plan=plan, notes=notes, date=date)


def close(state, reports, market, regime, params, nxt):
    root = Path(state) / "beta"
    dest = Path(reports) / "beta"
    for folder in (root, dest):
        folder.mkdir(parents=True, exist_ok=True)
    with (root / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        b = read(root)
        if b and b["date"] > market.date:
            raise ValueError("禁止倒序结算")
        if not b or b["date"] != market.date:
            b = step(b, market, regime, params, nxt)
            payload = encode(dict(book=b, sha256=hashlib.sha256(encode(b)).hexdigest()))
            atomic(root / (market.date + ".snapshot"), payload)
            atomic(root / "book.json", payload)
        summary = review(b)
        history = b["account"]["equity_history"]
        if len(history) % 5 == 0:
            base = history[-6]["equity"] if len(history) > 5 else b["account"]["initial"]
            period = [f"**Beta 五日复盘** {history[-5]['date']} 至 {market.date}",
                      f"- 账户收益 {history[-1]['equity']/base-1:+.2%}"]
            for lane in ("B1","B2"):
                trades = [t for t in b["account"]["trades"]
                          if t["lane"] == lane and t["date"] >= history[-5]["date"]]
                period.append(f"- {lane} 本期已实现 {sum(t['pnl'] for t in trades):+.2f} 元")
            cycle = "\n".join(period)
            atomic(dest / (market.date + "-cycle.md"), cycle.encode())
            summary += "\n\n" + cycle
        atomic(dest / (market.date + ".md"), summary.encode())
        return "\n\n" + "\n".join(lines(b)) + "\n\n" + summary
