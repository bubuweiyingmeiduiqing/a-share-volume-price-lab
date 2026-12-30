"""Pure daily rules from the seven-instrument accumulation replay.

B1 can recur after a new oversold anchor. B2 is observation-only.
Only a confirmation on the final bar is actionable. Never place orders.
"""
import pandas as pd
import numpy as np
codes = '601988 600036 601318 000333 600938 159915 588000'.split()
names = dict(zip(codes, '中国银行 招商银行 中国平安 美的集团 中国海油 创业板ETF 科创50ETF'.split()))
titles = ['', '月初区间跌破', '月初区间突破', '供应变需求', '供应区', '需求区', '向上突破回踩', '向下跌破回踩', '假突破', '空头旗形', '失败的多头旗形', '收复昨低', '盘前低点', '盘前高点', '横盘后向上突破', '更低的高点', '8/21金叉确认', '回踩8EMA', '回踩21EMA', '更高的低点']
bull = {2, 3, 5, 6, 11, 14, 16, 17, 18, 19}
ids = sorted(set(range(1, 20)) - {12, 13})

def detect(d):
    o, h, l, c = d.values.T
    fast, slow = [d.close.ewm(span=x, adjust=False).mean().values for x in (8, 21)]
    tick = 1e-10
    n = len(c)
    signals = {}

    def add(p, j):
        if 20 <= j < n:
            signals.setdefault(p, set()).add(j)

    def ret(b, level, s, window=10):
        for k in range(b + 1, min(n, b + window + 1)):
            if s * (c[k] - level) < 0:
                return
            if l[k] <= level + tol[b] if s == 1 else h[k] >= level - tol[b]:
                for j in range(k + 1, min(n, k + 5)):
                    if s * (c[j] - level) < 0:
                        return
                    if c[j] > h[k] if s == 1 else c[j] < l[k]:
                        return j
                return
    tr = np.maximum(h - l, np.maximum(abs(h - np.r_[o[0], c[:-1]]), abs(l - np.r_[o[0], c[:-1]])))
    atr = np.maximum(tick, pd.Series(tr).rolling(12, min_periods=1).mean().to_numpy())
    tol = np.maximum(tick * 0.51, atr * 0.25)
    for month, ix in d.groupby(d.index.to_period('M')).indices.items():
        if len(ix) < 4:
            continue
        i = ix[0]
        end = ix[-1] + 1
        for p, s, v in [(1, -1, min(l[i:i + 3])), (2, 1, max(h[i:i + 3]))]:
            for b in range(i + 3, end):
                if s * (c[b] - v) > 0:
                    j = ret(b, v, s)
                    if j and j < end:
                        add(p, j)
                    break
    for b in range(1, n):
        if o[b] < l[b - 1] and c[b] > l[b - 1]:
            j = ret(b, l[b - 1], 1)
            if j:
                add(11, j)
    for b in range(5, n - 2):
        top = max(h[b - 5:b - 2])
        bot = min(l[b - 5:b - 2])
        r = atr[b - 3]
        if top - bot > 2.2 * r:
            continue
        for s in [1, -1]:
            if (c[b - 1] - top if s == 1 else bot - c[b - 1]) < 1.3 * r:
                continue
            for k in range(b, min(n, b + 20)):
                if c[k] < bot if s == 1 else c[k] > top:
                    break
                if l[k] <= top if s == 1 else h[k] >= bot:
                    for j in range(k, min(n, k + 4)):
                        if c[j] < bot if s == 1 else c[j] > top:
                            break
                        if s == 1 and c[j] > o[j] and (c[j - 1] < o[j - 1]) and (c[j] > h[j - 1]):
                            add(5, j)
                            break
                        if s == -1 and c[j] < o[j] and (c[j - 1] > o[j - 1]) and (c[j] < l[j - 1]):
                            add(4, j)
                            break
                    break
            if s == -1:
                for d in range(b, min(n, b + 20)):
                    if c[d] > top:
                        for k in range(d + 1, min(n, d + 11)):
                            if c[k] < bot:
                                break
                            if l[k] <= top:
                                for j in range(k, min(n, k + 4)):
                                    if c[j] < bot:
                                        break
                                    if c[j] > top and c[j] > o[j]:
                                        add(3, j)
                                        break
                                break
                        break
    cross = (fast[1:] > slow[1:]) & (fast[:-1] <= slow[:-1])
    for b in range(8, n - 2):
        for s, hi, lo in [(1, h, l), (-1, -l, -h)]:
            start = max(0, b - 16)
            v = max(hi[start:b])
            if s * c[b] <= v:
                continue
            peaks = [x for x in range(start + 2, b - 2) if hi[x] == v and min(lo[x + 1:b]) <= v - atr[b]]
            if not peaks:
                continue
            x = peaks[-1]
            j = ret(b, s * v, s)
            if j:
                add(6 if s == 1 else 7, j)
                if x >= 2 and b - x >= 3:
                    first = min(lo[start:x])
                    second = min(lo[x + 1:b])
                    if first < second and x - start >= 3 and (min(lo[x + 1:b - 1]) == second) and (lo[b - 1] > second) and (max(hi[start:x]) > first + atr[b]) and (min(lo[b:j + 1]) >= second):
                        add(19 if s == 1 else 15, j)
            if s == -1:
                continue
            for k in range(b + 1, min(n, b + 11)):
                if c[k] < v:
                    z = ret(k, v, -1, 6)
                    if z:
                        add(8, z)
                    break
            if fast[b] > slow[b] and fast[b] > fast[b - 1]:
                for k in range(b + 1, min(b + 11, n)):
                    if c[k] < v:
                        break
                    if l[k] <= fast[k] + tol[b]:
                        if abs(fast[k] - v) <= atr[b] and c[k] >= fast[k]:
                            for z in range(k + 1, min(n, k + 5)):
                                if c[z] < v:
                                    break
                                if c[z] > h[k]:
                                    add(17, z)
                                    break
                        break
                lost = False
                touched = False
                for k in range(b + 1, min(n, b + 17)):
                    if c[k] < v and c[k] < slow[k]:
                        break
                    if c[k] < fast[k]:
                        lost = True
                    if lost and l[k] <= slow[k] + tol[b] and (h[k] >= slow[k] - tol[b]) and (abs(slow[k] - v) <= atr[b]) and (slow[k] >= slow[k - 1]):
                        touched = True
                    if touched and c[k] > fast[k] and (c[k - 1] <= fast[k - 1]) and (c[k] >= v):
                        add(18, k)
                        break
    for x in np.flatnonzero(cross) + 1:
        if x < 5:
            continue
        v = max(h[max(0, x - 16):x])
        if c[x] >= v:
            continue
        for b in range(x + 1, min(n, x + 13)):
            if fast[b] <= slow[b]:
                break
            if c[b] > v:
                j = ret(b, v, 1)
                if j and min(fast[b:j + 1] - slow[b:j + 1]) > 0:
                    add(16, j)
                break
    for b in range(12, n - 2):
        v = max(h[b - 12:b])
        floor = min(l[b - 12:b])
        dif = fast[b - 12:b] - slow[b - 12:b]
        if c[b] > v and v - floor <= 5 * atr[b - 1] and (sum(dif[1:] * dif[:-1] < 0) >= 2) and (abs(slow[b - 1] - slow[b - 6]) < 0.6 * atr[b - 1]):
            j = ret(b, v, 1)
            if j:
                add(14, j)
        impulse = c[b - 6] - c[b - 10]
        r = atr[b - 6]
        upper = max(h[b - 5:b])
        lower = min(l[b - 5:b])
        slope = np.dot(c[b - 5:b], [-2, -1, 0, 1, 2]) / 10
        if abs(impulse) < 2 * r or upper - lower > 3.5 * r or impulse * slope >= 0:
            continue
        if impulse < 0 and fast[b - 6] < slow[b - 6] and (c[b - 6] < min(l[b - 12:b - 9])) and (c[b] < lower) and (max(h[b - 5:b] - fast[b - 5:b]) >= -atr[b]):
            p = 9
        elif impulse > 0 and c[b] < min(lower, slow[b]):
            p = 10
        else:
            continue
        for k in range(b + 1, min(n, b + 8)):
            if h[k] > upper or c[k] > lower:
                break
            if h[k] >= lower - tol[b]:
                for j in range(k + 1, min(n, k + 4)):
                    if h[j] > upper or c[j] > lower:
                        break
                    if c[j] < l[k]:
                        add(p, j)
                        break
                break
    return {p: sorted(signals.get(p, set())) for p in ids}

def signals(d, rank):
    p, v, h, l = (d.close, d.volume, d.high, d.low)

    def osc(n):
        lo = l.rolling(n).min()
        return 100 * (p - lo) / (h.rolling(n).max() - lo).replace(0, np.nan)
    k = osc(9).ewm(alpha=1 / 3, adjust=False).mean()
    j = 3 * k - 2 * k.ewm(alpha=1 / 3, adjust=False).mean()
    wr = 100 - osc(14)
    anchor = (j <= 20) & (wr >= 80)
    up = (p > h.shift()) & (j > j.shift())
    m5, m20, m60 = [p.rolling(n).mean() for n in (5, 20, 60)]
    atr = pd.concat([h - l, (h - p.shift()).abs(), (l - p.shift()).abs()], axis=1).max(axis=1).rolling(14).mean()
    br = (p > h.shift().rolling(20).max()) & (v >= 1.5 * v.shift().rolling(20).mean())
    touch = l <= m5 * 1.005
    trend = (rank >= 80) & (m20 > m20.shift(5)) & (m60 > m60.shift(5))
    pull = touch & (l >= m5 * 0.99) & (p >= m5) & (v < v.shift().rolling(5).mean()) & (p - m5 <= atr)
    ok = (atr > 0) & (atr <= p * 0.08)
    B1 = []
    B2 = []
    last = -100
    burst = -100
    for i in range(len(p)):
        if i >= 64 and ok.iat[i]:
            if i - last <= 5 and up.iat[i]:
                B1.append(i)
            if trend.iat[i] and pull.iat[i] and (i - burst <= 10) and (v.iat[i] < v.iat[burst]):
                B2.append(i)
        if up.iat[i]:
            last = -100
        if anchor.iat[i]:
            last = i
        if touch.iat[i]:
            burst = -100
        if br.iat[i]:
            burst = i
    return {'B1': B1, 'B2': B2}


def evaluate(frames):
    """Incomplete cross-section disables B2 only. Never re-rank a subset."""
    ranks = pd.Series({c: d.close.iat[-1] / d.close.iat[-21] - 1
                       for c, d in frames.items()}).rank(pct=True) * 100
    result = {}
    for code, d in frames.items():
        i = len(d) - 1
        rank = ranks[code] if set(frames) == set(codes) else np.nan
        lanes = signals(d, pd.Series(rank, index=d.index))
        patterns = detect(d[['open', 'high', 'low', 'close']])
        down = [p for p in ids if p not in bull and i in patterns[p]]
        result[code] = dict(b1=i in lanes['B1'], b2=i in lanes['B2'],
                            down=down, rank=rank, close=d.close.iat[-1],
                            ma5=d.close.tail(5).mean())
    return result
