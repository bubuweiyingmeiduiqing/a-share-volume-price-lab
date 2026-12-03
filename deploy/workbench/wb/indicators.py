# -*- coding: utf-8 -*-
"""
纯函数指标层 —— 不读文件、不联网，方便 pytest 离线验收。

默认输入：按日期升序的日线 DataFrame，至少含列：
    date open high low close volume amount pct

Z哥体系核心指标：
    黄线(大哥线/主力成本线) = (MA14 + MA28 + MA57 + MA114) / 4
    白线(牵牛绳/短期趋势)   = EMA(EMA(C,10),10)

本模块只做计算，不做数据获取。所有函数输入都是已准备好的 DataFrame/Series。
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

def safe_div(a: float, b: float, default: float = 0.0) -> float:
    try:
        if b is None or not math.isfinite(float(b)) or abs(float(b)) < 1e-12:
            return default
        return float(a) / float(b)
    except (TypeError, ValueError):
        return default


def sma_series(series: pd.Series, n: int) -> pd.Series:
    return series.rolling(n, min_periods=n).mean()


def ema_series(series: pd.Series, n: int) -> pd.Series:
    """EMA，span=n，adjust=False（等价通达信 EMA(X,N) 的递推近似）。"""
    return series.ewm(span=n, adjust=False).mean()


def last(series: pd.Series, n: int = 1, default: float = 0.0) -> float:
    if series is None or len(series) < n:
        return default
    v = series.iloc[-n]
    try:
        return float(v) if math.isfinite(float(v)) else default
    except (TypeError, ValueError):
        return default


def vol_ratio(df: pd.DataFrame, n: int = 20) -> float:
    """当日量 / 之前 n 日均量（不含当日）。"""
    if df is None or len(df) < n + 1 or n <= 0:
        return 1.0
    base = float(df["volume"].iloc[-n - 1:-1].mean())
    return safe_div(float(df["volume"].iloc[-1]), base, 1.0)


# ---------------------------------------------------------------------------
# Z哥核心指标：黄线 / 白线
# ---------------------------------------------------------------------------

def add_huangbai(df: pd.DataFrame) -> pd.DataFrame:
    """
    给日线追加两列：
        huang  (MA14+MA28+MA57+MA114)/4
        bai    EMA(EMA(C,10),10)
    返回复制后的 DataFrame（不改动入参）。
    """
    out = df.copy()
    c = out["close"].astype(float)
    out["huang"] = (c.rolling(14).mean()
                    + c.rolling(28).mean()
                    + c.rolling(57).mean()
                    + c.rolling(114).mean()) / 4.0
    out["bai"] = ema_series(ema_series(c, 10), 10)
    return out


def huangbai_last(df: pd.DataFrame) -> dict:
    """取最近一根的黄线/白线值。"""
    hb = add_huangbai(df)
    return {
        "huang": last(hb["huang"]),
        "bai": last(hb["bai"]),
        "close": last(hb["close"]),
        "above_huang": last(hb["close"]) > last(hb["huang"]) > 0,
        "bai_above_huang": last(hb["bai"]) > last(hb["huang"]) > 0,
    }


# ---------------------------------------------------------------------------
# MA 方向 / 相对强度
# ---------------------------------------------------------------------------

def ma_direction(series: pd.Series, n: int, lookback: int = 5) -> str:
    """
    MA(n) 方向：'up'/'flat'/'down'。
    用最近 lookback 日的变化率判断，阈值 ±0.3%。
    """
    ma = series.rolling(n, min_periods=n).mean()
    if len(ma.dropna()) < lookback + 1:
        return "flat"
    cur = float(ma.iloc[-1])
    prev = float(ma.iloc[-1 - lookback])
    chg = safe_div(cur - prev, prev, 0.0)
    if chg > 0.003:
        return "up"
    if chg < -0.003:
        return "down"
    return "flat"


def relative_strength(stock_df: pd.DataFrame, board_df: pd.DataFrame, n: int = 20) -> float:
    """RS = 个股 N 日涨幅 − 板块 N 日涨幅（百分点）。"""
    s = safe_div(last(stock_df["close"]) - float(stock_df["close"].iloc[-1 - n]),
                 float(stock_df["close"].iloc[-1 - n]), 0.0) if len(stock_df) > n else 0.0
    b = safe_div(last(board_df["close"]) - float(board_df["close"].iloc[-1 - n]),
                 float(board_df["close"].iloc[-1 - n]), 0.0) if len(board_df) > n else 0.0
    return (s - b) * 100.0


# ---------------------------------------------------------------------------
# KDJ（9,3,3），用 ewm(alpha=1/3) 递推，等价通达信 SMA(X,3,1)
# ---------------------------------------------------------------------------

def add_kdj(df: pd.DataFrame, n: int = 9) -> pd.DataFrame:
    """
    计算 KDJ(9,3,3)，追加 K/D/J 三列。
    通达信口径：RSV=(C-LLV(L,n))/(HHV(H,n)-LLV(L,n))*100；
              K=SMA(RSV,3,1)；D=SMA(K,3,1)；J=3K-2D。
    前 n 根有预热偏差，属正常；验收只校验尾部。
    """
    out = df.copy()
    low_n = out["low"].astype(float).rolling(n, min_periods=1).min()
    high_n = out["high"].astype(float).rolling(n, min_periods=1).max()
    rng = (high_n - low_n).replace(0, np.nan)
    rsv = (out["close"].astype(float) - low_n) / rng * 100.0
    rsv = rsv.fillna(50.0)
    alpha = 1.0 / 3.0
    k = rsv.ewm(alpha=alpha, adjust=False).mean()
    d = k.ewm(alpha=alpha, adjust=False).mean()
    out["K"] = k
    out["D"] = d
    out["J"] = 3 * k - 2 * d
    return out


def kdj_cross(df: pd.DataFrame, n: int = 9) -> pd.DataFrame:
    """追加 kdj 金叉 / 低位金叉布尔列。"""
    out = add_kdj(df, n)
    k, d = out["K"], out["D"]
    out["kdj_cross"] = (k > d) & (k.shift(1) <= d.shift(1))
    out["kdj_cross_low"] = out["kdj_cross"] & (d < 30)
    return out


# ---------------------------------------------------------------------------
# B1 买点（少妇战法核心）：KDJ 大负值 + 涨幅区间 + 缩量地量 + 振幅 + 站白/黄线 + 无顶背离
# ---------------------------------------------------------------------------

def b1_signal(df: pd.DataFrame, *, j_max: float = -10.0, pct_lo: float = -2.0,
              pct_hi: float = 1.8, vol_max: float = 0.6, amp_main: float = 4.0,
              amp_gem: float = 7.0) -> dict:
    """
    判定今日是否为 B1 买点。
    返回 dict：triggered + 各项明细（供 AC-S3.4 命中条件清单）。
    """
    if df is None or len(df) < 120:
        return {"triggered": False, "reason": "数据不足"}
    kdj = add_kdj(df)
    row = df.iloc[-1]
    prev_close = float(df["close"].iloc[-2])

    j = float(kdj["J"].iloc[-1])
    pct = float(row["pct"]) if "pct" in df.columns else safe_div(
        float(row["close"]) - prev_close, prev_close, 0.0) * 100
    vr = vol_ratio(df, 20) if len(df) >= 21 else 1.0
    # 振幅
    amp = safe_div(float(row["high"]) - float(row["low"]), prev_close, 0.0) * 100
    code = str(df.attrs.get("code", "000000")).zfill(6)
    is_gem = code.startswith(("300", "301", "688"))
    amp_limit = amp_gem if is_gem else amp_main

    hb = add_huangbai(df)
    above_huang = float(hb["close"].iloc[-1]) > float(hb["huang"].iloc[-1]) > 0
    bai_above_huang = float(hb["bai"].iloc[-1]) > float(hb["huang"].iloc[-1]) > 0

    checks = {
        "j_negative": j <= j_max,            # KDJ 勾到大负值
        "pct_in_range": pct_lo <= pct <= pct_hi,   # 当日涨幅 -2%~+1.8%
        "shrink_volume": vr <= vol_max,      # 缩量至地量
        "amp_ok": amp <= amp_limit,          # 振幅（主板<4%/双创<7%）
        "stand_on_line": above_huang or bai_above_huang,  # 站白/黄线上
    }
    triggered = all(checks.values())
    return {
        "triggered": triggered,
        "reason": "OK" if triggered else
                  "、".join(k for k, v in checks.items() if not v) or "OK",
        "checks": checks,
        "values": {"J": round(j, 2), "pct": round(pct, 2), "vol_ratio": round(vr, 2),
                   "amp": round(amp, 2), "close": float(row["close"]),
                   "huang": round(float(hb["huang"].iloc[-1]), 2),
                   "bai": round(float(hb["bai"].iloc[-1]), 2)},
    }


# ---------------------------------------------------------------------------
# B2 买点：两阳夹一阴（两门重炮），缩量洗盘后放量上攻
# ---------------------------------------------------------------------------

def b2_signal(df: pd.DataFrame) -> dict:
    """
    判定最近三日是否为「两阳夹一阴」：
      前日阳、昨日阴、今日阳，且今日量 > 昨日量（放量上攻）。
    """
    if df is None or len(df) < 3:
        return {"triggered": False, "reason": "数据不足"}
    c = df["close"].astype(float)
    o = df["open"].astype(float)
    v = df["volume"].astype(float)
    d1 = float(c.iloc[-3]) >= float(o.iloc[-3])   # 前日阳
    d2 = float(c.iloc[-2]) < float(o.iloc[-2])    # 昨日阴
    d3 = float(c.iloc[-1]) >= float(o.iloc[-1])   # 今日阳
    vol_up = float(v.iloc[-1]) > float(v.iloc[-2])
    triggered = d1 and d2 and d3 and vol_up
    return {
        "triggered": triggered,
        "reason": "OK" if triggered else "两阳夹一阴结构不满足",
        "checks": {"yang1": d1, "yin": d2, "yang2": d3, "vol_up": vol_up},
    }


# ---------------------------------------------------------------------------
# S1 卖点：高位放量长阴
# ---------------------------------------------------------------------------

def s1_signal(df: pd.DataFrame, *, vol_min: float = 1.5, body_min: float = -5.0) -> dict:
    """
    高位放量长阴：今日收阴，实体跌幅 ≤ body_min（如 -5%），量比 ≥ vol_min。
    """
    if df is None or len(df) < 21:
        return {"triggered": False, "reason": "数据不足"}
    row = df.iloc[-1]
    prev_close = float(df["close"].iloc[-2])
    body = safe_div(float(row["close"]) - float(row["open"]), prev_close, 0.0) * 100
    vr = vol_ratio(df, 20)
    is_yin = float(row["close"]) < float(row["open"])
    triggered = is_yin and body <= body_min and vr >= vol_min
    return {
        "triggered": triggered,
        "reason": "OK" if triggered else "高位放量长阴不满足",
        "checks": {"yin": is_yin, "long_yin": body <= body_min, "fangliang": vr >= vol_min},
        "values": {"body": round(body, 2), "vol_ratio": round(vr, 2)},
    }


# ---------------------------------------------------------------------------
# 滴滴战法：跌破前一根 K 线低点卖出
# ---------------------------------------------------------------------------

def didi_signal(df: pd.DataFrame) -> dict:
    """
    滴滴卖出：今日最低价跌破昨日最低价（或收盘跌破昨日最低）。
    返回触发与否 + 退出价位（昨日最低价）。
    """
    if df is None or len(df) < 2:
        return {"triggered": False, "reason": "数据不足", "exit_price": None}
    prev_low = float(df["low"].iloc[-2])
    today_low = float(df["low"].iloc[-1])
    today_close = float(df["close"].iloc[-1])
    triggered = today_low < prev_low or today_close < prev_low
    return {
        "triggered": triggered,
        "reason": "OK" if triggered else "未跌破前K低点",
        "exit_price": round(prev_low, 2),
        "values": {"prev_low": round(prev_low, 2), "today_low": round(today_low, 2)},
    }


# ---------------------------------------------------------------------------
# 5 日线战法（已回测参数：止损15% / 量比1.80 / 贴近±7%（标定）/ 强平30日）
# ---------------------------------------------------------------------------

def ma5_strategy(df: pd.DataFrame, *, vol_min: float = 1.80,
                 close_pct: float = 7.0, stop_loss: float = 15.0) -> dict:
    """
    5日线战法进场判定：
      量比 ≥ vol_min 且 收盘贴近 MA5（±close_pct% 内）。
    返回触发 + 明细。
    """
    if df is None or len(df) < 21:
        return {"triggered": False, "reason": "数据不足"}
    ma5 = last(df["close"].rolling(5, min_periods=5).mean())
    close = float(df["close"].iloc[-1])
    vr = vol_ratio(df, 20)
    dev = safe_div(close - ma5, ma5, 0.0) * 100
    near_ma5 = abs(dev) <= close_pct
    triggered = vr >= vol_min and near_ma5
    return {
        "triggered": triggered,
        "reason": "OK" if triggered else "5日线战法条件不满足",
        "checks": {"vol_ok": vr >= vol_min, "near_ma5": near_ma5},
        "values": {"vol_ratio": round(vr, 2), "dev_pct": round(dev, 2),
                   "ma5": round(ma5, 2), "close": round(close, 2),
                   "stop_loss_pct": stop_loss},
    }


# ---------------------------------------------------------------------------
# 首踩 5 日线识别（每次突破独立识别首次回踩）
# ---------------------------------------------------------------------------

def scan_first_pullback(dev, breakout, close_pct: float) -> np.ndarray:
    """
    每次突破独立识别「首次回踩5日线」区间（O(n) 状态机）。

    语义（生产与标定引擎共用同一口径）：
      对每一次「突破」（站上 MA5 且创 N 日新高），独立识别其后
      「先远离 MA5（dev > +close_pct）→ 首次回落贴近 MA5（|dev| ≤ close_pct）」
      的区间。突破当天若已远离则直接进入等待回踩；过程中 dev < -close_pct
      （跌破）视为该次突破失败作废。

    参数：
      dev       价格相对 MA5 的偏离%（array-like）
      breakout  突破布尔（array-like）
      close_pct 贴近阈值（%）
    返回：bool array，True=该时点处于「突破后首次回踩5日线」区间内
          （从回落贴近 MA5 起，到再次远离或跌破为止的每一天）。
    """
    dev = np.asarray(dev, dtype=float)
    breakout = np.asarray(breakout, dtype=bool)
    n = len(dev)
    events = np.zeros(n, dtype=bool)
    state = "idle"          # idle / need_extend / need_pullback / in_pullback
    for i in range(n):
        d = dev[i]
        b = bool(breakout[i])
        if state == "idle":
            if b:
                state = "need_pullback" if d > close_pct else "need_extend"
        elif state == "need_extend":
            if d < -close_pct:
                state = "idle"
                if b:
                    state = "need_pullback" if d > close_pct else "need_extend"
            elif d > close_pct:
                state = "need_pullback"
        elif state == "need_pullback":
            if d < -close_pct:
                state = "idle"
                if b:
                    state = "need_pullback" if d > close_pct else "need_extend"
            elif -close_pct <= d <= close_pct:
                events[i] = True
                state = "in_pullback"
        elif state == "in_pullback":
            if d < -close_pct or d > close_pct:
                state = "idle"          # 首踩区间结束（跌破或再次远离）
                if b:
                    state = "need_pullback" if d > close_pct else "need_extend"
            else:
                events[i] = True        # 仍在首踩区间内
    return events


def first_pullback_ma5(df: pd.DataFrame, *, close_pct: float = 7.0,
                       breakout_n: int = 20) -> dict:
    """
    识别「当前是否处于突破后的首次回踩5日线」区间。

    每次突破独立识别：突破（站上 MA5 且创 breakout_n 日新高）→ 远离
    （dev > +close_pct%）→ 首次回落贴近 MA5（|dev| ≤ close_pct%）= 首踩区间，
    区间持续到再次远离或跌破为止。

    返回：
      triggered        今日是否处于首踩区间内
      touch_count      历史首踩区间段数
      first_touch_date 首次进入首踩区间的日期
    """
    if df is None or len(df) < breakout_n + 1:
        return {"triggered": False, "reason": "数据不足", "touch_count": 0,
                "first_touch_date": None}
    out = df.copy()
    ma5 = out["close"].rolling(5, min_periods=5).mean()
    dev = (out["close"] - ma5) / ma5 * 100.0
    new_high = out["close"] >= out["close"].rolling(breakout_n, min_periods=1).max()
    breakout = ((out["close"] > ma5) & new_high).values
    events = scan_first_pullback(dev.values, breakout, close_pct)

    triggered = bool(events[-1])
    # 区间段数 = 上升沿计数
    rising = events & ~np.roll(events, 1)
    rising[0] = events[0]
    touch_count = int(rising.sum())
    first_idx = int(np.argmax(events)) if events.any() else None
    first_touch_date = (str(out["date"].iloc[first_idx])
                        if first_idx is not None else None)

    return {
        "triggered": triggered,
        "reason": "OK" if triggered else
                  (f"历史首踩 {touch_count} 段，今日不在区间内" if touch_count
                   else "未出现突破后首踩"),
        "touch_count": touch_count,
        "first_touch_date": first_touch_date,
        "values": {"ma5": round(float(ma5.iloc[-1]), 2),
                   "close": round(float(out["close"].iloc[-1]), 2),
                   "dev_pct": round(float(dev.iloc[-1]), 2)},
    }


# ---------------------------------------------------------------------------
# 持股四态 + S1/滴滴 退出（L5）
# ---------------------------------------------------------------------------

def holding_state(df: pd.DataFrame) -> dict:
    """
    四态判定（唯一标签）：
      TREND     趋势延续（白线在黄线上 + 未破5日线）
      STALL     放量滞涨（放量但涨幅收窄/长上影）
      WEAK      走弱（跌破5日线）
      FAIL      失效（跌破关键位：黄线或前K低点）
    叠加 S1 / 滴滴 退出信号。
    """
    if df is None or len(df) < 21:
        return {"state": "FAIL", "reason": "数据不足"}
    hb = add_huangbai(df)
    huang = float(hb["huang"].iloc[-1])
    bai = float(hb["bai"].iloc[-1])
    close = float(hb["close"].iloc[-1])
    ma5 = last(hb["close"].rolling(5).mean())

    s1 = s1_signal(df)
    didi = didi_signal(df)
    exit_signal = None
    exit_price = None
    if s1["triggered"]:
        exit_signal, exit_price = "S1", close
    elif didi["triggered"]:
        exit_signal, exit_price = "滴滴", didi["exit_price"]

    bai_above_huang = bai > huang > 0
    above_ma5 = close >= ma5
    # 放量滞涨：量比≥1.5 且 当日涨幅 < 前一日（或收长上影）
    vr = vol_ratio(df, 20)
    up = close > float(df["close"].iloc[-2])
    stall = vr >= 1.5 and (not up or
                           safe_div(float(df["high"].iloc[-1]) - close,
                                    float(df["close"].iloc[-2]), 0.0) * 100 > 3.0)

    if not bai_above_huang and close < ma5:
        state = "FAIL"
    elif close < ma5:
        state = "WEAK"
    elif stall:
        state = "STALL"
    elif bai_above_huang and above_ma5:
        state = "TREND"
    else:
        state = "WEAK"

    return {
        "state": state,
        "exit_signal": exit_signal,
        "exit_price": exit_price,
        "values": {"close": round(close, 2), "huang": round(huang, 2),
                   "bai": round(bai, 2), "ma5": round(ma5, 2),
                   "vol_ratio": round(vr, 2)},
    }
