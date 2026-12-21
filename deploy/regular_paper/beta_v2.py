"""Beta 2.1: close-only filters. No I/O, no broker or fallback quotes."""
import math

import indicators as ind
import strategy as stg

VERSION = "2.1"
ATR_DAYS = 14
ATR_MAX = .08
STOP_ATR = 1.5
CHASE_ATR = .25


def number(value):
    try:
        x = float(value)
        return x if math.isfinite(x) else None
    except (ValueError, TypeError):
        return None


def context(date, regime, board):
    """One immutable-as-of-close decision context for both lanes."""
    metrics = regime.metrics or {}
    breadth = number(metrics.get("above_ma20"))
    up = number(metrics.get("up_ratio"))
    n = number(metrics.get("n"))
    info = dict(version=VERSION, state=regime.state, above_ma20=breadth, up_ratio=up,
                strong=0, blocked="", decisions={})
    flows = {}
    if (regime.date != date or not regime.allow_new or regime.market_climax
            or regime.state not in ("REPAIR", "TREND")):
        info["blocked"] = "市场状态禁开仓"
    elif (n is None or n <= 0 or breadth is None or up is None
          or not 0 <= breadth <= 1 or not 0 <= up <= 1):
        info["blocked"] = "市场广度无效"
    elif breadth < (.40 if regime.state == "REPAIR" else .50) or up < .40:
        info["blocked"] = "市场广度不足"
    elif (not isinstance(board, dict) or board.get("date") != date
          or board.get("historical") is not False or board.get("sector_error")
          or board.get("leader_error") or not board.get("sectors_all")
          or not board.get("leaders_all")):
        info["blocked"] = "缺同日资金快照"
    else:
        for row in board["sectors_all"]:
            if not isinstance(row, dict):
                continue
            values = [number(row.get(k)) for k in ("f1", "f5", "chg", "chg5")]
            if None not in values:
                one, five, change, change5 = values
                if one > 0 and five > 0 and change >= 1 and change5 >= 3:
                    info["strong"] += 1
        if not info["strong"]:
            info["blocked"] = "无强势双流入概念"
        for row in board["leaders_all"]:
            if not isinstance(row, dict):
                continue
            code = str(row.get("code", ""))
            one, five = number(row.get("f1")), number(row.get("f5"))
            key = stg.industry_key(row.get("industry"))
            if key and one is not None and five is not None:
                flows[code] = (key, one, five)
    return info, flows


def entry(c, df, info, flows):
    """After lane confirmation, before industry quota and lot sizing."""
    code = c["code"]
    audit = info["decisions"][code] = dict(lane=c["lane"], reason="")
    if info["blocked"]:
        return info["blocked"]
    if c["lane"] == "B2" and info["state"] != "TREND":
        return "B2 仅趋势市"
    key = stg.industry_key(c.get("industry"))
    if code not in flows or flows[code][0] != key:
        return "个股资金或行业缺失"
    _, one, five = flows[code]
    peers = [r for k, r in flows.items() if k != code and r[0] == key]
    p1, p5 = (sum(r[i] for r in peers) for i in (1, 2))
    audit.update(industry=key, f1=one, f5=five, peers=len(peers), peer1=p1, peer5=p5)
    if len(peers) < 2:
        return "同业样本不足"
    if p1 <= 0 or p5 <= 0:
        return "同业未双流入"
    if one <= 0 or (c["lane"] == "B2" and five <= 0):
        return "个股资金未确认"

    reason = price_check(c, df, audit)
    if not reason:
        c["signal"] += f"｜同业{len(peers)}只合计双流入"
    return reason


def price_check(c, df, audit):
    """Apply ATR and lane price checks after the live flow gate."""
    recent = df.tail(ATR_DAYS + 1)
    if len(recent) < ATR_DAYS + 1 or not recent.date.is_monotonic_increasing or not recent.date.is_unique:
        return "ATR 日期无效"
    for high, low, close in recent[["high", "low", "close"]].itertuples(index=False, name=None):
        if any(number(v) is None for v in (high, low, close)) or not 0 < low <= close <= high:
            return "ATR 行情无效"
    price = c["close"]
    atr = ind.atr(recent, ATR_DAYS)
    audit.update(atr=atr, atr_pct=atr / price)
    if not 0 < atr <= price * ATR_MAX:
        return "ATR 波动超限或为零"
    if price - c["stop"] + 1e-9 < atr:
        return "原止损空间不足1ATR"
    if c["lane"] == "B1" and price <= df.high.iloc[-2]:
        return "B1 未收复昨日高点"
    if c["lane"] == "B2" and price - df.close.tail(5).mean() > atr:
        return "B2 偏离MA5超1ATR"

    # Tighten only. Size on the actual auction ceiling, including costs.
    stop = max(c["stop"], math.floor((price - STOP_ATR * atr) * 100) / 100)
    c.update(stop=stop, stop_pct=(price-stop)/price, atr14=atr, beta_version=VERSION,
             max_chase=min(c["max_chase"], CHASE_ATR * atr / price))
    audit.update(stop=stop, max_chase=c["max_chase"])
    c["reasons"] = [r for r in c.get("reasons", []) if "止损" not in r]
    c["reasons"].append(f"ATR14 {atr:.3f}，止损 {stop:.2f}")
    c["signal"] += f"｜ATR14 {atr:.3f}"
    return ""


def star(df, j):
    """B1-A is an independent watch signal, never a standalone buy."""
    if len(df) < 70 or number(j) is None or j > 10:
        return False
    row = df.iloc[-1]
    spread = row.high - row.low
    return bool(spread > 0 and abs(row.close-row.open) <= .20*spread + 1e-9
                and row.close <= .90*df.high.tail(10).max()
                and df.close.tail(60).mean() > df.close.iloc[-70:-10].mean()
                and 0 < row.volume <= .80*df.volume.tail(5).mean()
                and row.volume <= .70*df.volume.tail(10).mean())
