"""Close-time reservation and next-open simulation, shared by live paper and replay."""
import copy
import math

import indicators as ind
import portfolio as pf
import strategy as stg

VERSION = "auction-v2"


def prepare(acct, plan, params):
    book = copy.deepcopy(acct)
    orders, rejected = [], []
    plan.update(orders=orders, execution=VERSION, order_skips=rejected)
    date = plan.get("for_date")
    if not date or not plan.get("allow_new"):
        return
    allowed, mult, reason = pf.circuit(book, date, params)
    if not allowed:
        plan["order_block"] = reason
        return
    slots = int(params.get("portfolio.slots"))
    cold = int(params.get("portfolio.cold_max_positions"))
    for c, why in stg.industry_decisions(plan["candidates"], book["positions"], plan, params):
        if not why and any(p["code"] == c["code"] for p in book["positions"]):
            why = "已有持仓"
        if not why and len(book["positions"]) >= slots:
            why = "槽位已满"
        if not why and plan["state"] == "COLD" and len(book["positions"]) >= cold:
            why = f"冰点深坑例外最多 {cold} 只"
        if not why:
            limit = math.floor(c["close"] * (1 + min(c["gap_max"], c.get("max_chase",
                               params.get("entry.max_chase")))) * 100) / 100
            # Reserve at a conservative price including slippage, without using sale proceeds.
            r = pf.buy(book, c, limit, date, plan["cap"], mult, params, plan["state"])
            if r["ok"]:
                orders.append(dict(c, shares=r["pos"]["shares"], limit=limit))
                continue
            why = r["why"]
        rejected.append(dict(code=c["code"], name=c["name"], action="跳过", reason=why))


def execute(acct, plan, date, market, params):
    if not plan or plan.get("for_date") != date:
        return []
    if (plan.get("execution") != VERSION or plan.get("params_digest") != params.digest
            or plan.get("date", date) >= date or not plan.get("allow_new")):
        return [dict(action="整体跳过", reason="旧计划、禁开或参数变化，不补造委托")]
    events = list(plan["order_skips"])
    for c in plan["orders"]:
        code = c["code"]
        bar = market.bar(code)
        prev = market.prev_close(code)
        price = float(bar["open"]) if bar is not None else 0
        upper = ind.limit_up_price(prev, ind.limit_ratio(code, c["name"])) if prev > 0 else 0
        if (not 0 < price < min(upper, c["limit"]) or not math.isfinite(prev)
                or abs(prev - c["close"]) > .005
                or any(p["code"] == code for p in acct["positions"])):
            events.append(dict(action="未成交", code=code, name=c["name"],
                               reason="缺行情、价格越界、昨收变化或重复持仓"))
            continue
        px = min(price * (1 + params.get("portfolio.slippage")), c["limit"])
        n = c["shares"]
        fee = pf.buy_fee(n * px, params)
        if n <= 0 or n % 100 or n * px + fee > acct["cash"]:
            raise ValueError("invalid reservation")
        pf.open_lot(acct, c, px, n, fee, date, params, plan["state"], c["target_weight"])
        events.append(dict(action="买入", code=code, name=c["name"], setup=c["setup"],
                           shares=n, price=px, gap=price / prev - 1, amount=n * px + fee))
    return sorted(events, key=lambda e: next(i for i,c in enumerate(plan["candidates"])
                                            if c["code"] == e["code"]))
