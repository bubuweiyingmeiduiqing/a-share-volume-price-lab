# -*- coding: utf-8 -*-
"""520 优化版：信号、评分、涨停/跌停判断。"""
from __future__ import annotations

import numpy as np
import pandas as pd

import config as cfg


def is_clean(df: pd.DataFrame) -> bool:
    if df is None or df.empty:
        return False
    if (not df.date.is_unique or not df.date.is_monotonic_increasing
            or not np.isfinite(df[["open","high","low","close","volume"]].values).all()
            or (df.high < df[["open","low","close"]].max(axis=1)).any()
            or (df.low > df[["open","close"]].min(axis=1)).any()):
        return False
    if (df[["open", "high", "low", "close"]] <= 0).any().any():
        return False
    r = df["close"].pct_change().abs()
    return not (r > 0.35).any()


def board_limit(code: str, name: str = "") -> float:
    c = str(code).zfill(6)
    n = str(name).upper()
    if "ST" in n:
        return 0.05
    if c.startswith(("300", "301", "688")):
        return 0.20
    if c.startswith(("920", "83", "87", "88", "43")):
        return 0.30
    return 0.10


def features(df: pd.DataFrame, T: str, trade_dates: list[str] | None = None) -> dict | None:
    """Return features of the last bar (must be T), or None."""
    if df is None or len(df) < cfg.MIN_HISTORY:
        return None
    if df["date"].iloc[-1] != T:
        return None
    close = df["close"].astype(float)
    high = df["high"].astype(float)
    low = df["low"].astype(float)
    volume = df["volume"].astype(float)
    ret = close.pct_change()

    ma5 = close.rolling(5).mean()
    ma20 = close.rolling(20).mean()
    if len(df) < 21 or pd.isna(ma20.iloc[-1]):
        return None

    dev = float(ma20.iloc[-1] / ma5.iloc[-1] - 1.0)
    ma20_s3 = float(ma20.iloc[-1] / ma20.iloc[-4] - 1.0)
    dd20 = float(close.iloc[-1] / high.rolling(20).max().iloc[-1] - 1.0)
    abs3 = float(ret.abs().rolling(3).max().iloc[-1])
    rng3 = float(high.rolling(3).max().iloc[-1] / low.rolling(3).min().iloc[-1] - 1.0)
    up3 = float(ret.rolling(3).max().iloc[-1])
    vol20 = float(ret.rolling(20).std().iloc[-1])
    volr = float(volume.iloc[-1] / volume.rolling(5).mean().shift(1).iloc[-1])

    gap20 = 0.0
    if trade_dates:
        mp = {d: i for i, d in enumerate(trade_dates)}
        sess = [mp.get(d) for d in df["date"].tail(20).tolist()]
        if any(s is None for s in sess):
            gap20 = 99.0
        else:
            gaps = pd.Series(sess).diff()
            gap20 = float((gaps > 5).astype(int).sum())

    signal = bool(
        ma5.iloc[-1] > ma5.iloc[-2]
        and ma20.iloc[-1] < ma20.iloc[-2]
        and 0.0 <= dev <= 0.03
        and dd20 <= cfg.DD20_MIN
        and abs3 <= cfg.STAB_ABS_MAX
        and rng3 <= cfg.STAB_RANGE_MAX
        and up3 <= cfg.STAB_UP_MAX
        and ma20_s3 >= cfg.MA20_SLOPE_MIN
        and vol20 <= cfg.VOL20_MAX
        and gap20 <= 0
        and len(df) >= cfg.MIN_HISTORY
    )
    vol_score = 10.0 if volr < 0.8 else 5.0 if volr < 1.0 else 0.0 if volr < 1.5 else -5.0
    dev_score = 20.0 * max(0.0, min(1.0, 1.0 - dev / 0.03))
    score = 50.0 + dev_score + vol_score
    return dict(
        date=T, close=float(close.iloc[-1]), score=round(score, 1), signal=signal,
        dev=dev, volr=volr, ma20_s3=ma20_s3, vol20=vol20, dd20=dd20,
        abs3=abs3, range3=rng3, gap20=gap20, ma5=float(ma5.iloc[-1]), ma20=float(ma20.iloc[-1]),
    )


def market_regime(index_df: pd.DataFrame, T: str) -> dict:
    if index_df is None or index_df.empty:
        return dict(close=None, ma200=None, ok=False, date=None)
    idx = index_df[index_df["date"] <= T].copy()
    if idx.empty:
        return dict(close=None, ma200=None, ok=False, date=None)
    idx["ma200"] = idx["close"].rolling(cfg.MARKET_MA).mean()
    last = idx.iloc[-1]
    ok = bool(pd.notna(last["ma200"]) and last["close"] > last["ma200"])
    return dict(date=str(last["date"]), close=float(last["close"]),
                ma200=None if pd.isna(last["ma200"]) else float(last["ma200"]), ok=ok)


def limit_up_open(df: pd.DataFrame, entry_date: str, code: str, name: str = "") -> bool:
    if df is None or df.empty:
        return False
    rows = df[df["date"] == entry_date]
    if rows.empty:
        return False
    i = df.index[df["date"] == entry_date][0]
    if i == 0:
        return False
    prev_close = float(df["close"].iloc[i - 1])
    if prev_close <= 0:
        return False
    r = float(df["open"].iloc[i]) / prev_close - 1.0
    return r >= board_limit(code, name) - 0.005


def limit_down_open(df: pd.DataFrame, day: str, code: str, name: str = "") -> bool:
    if df is None or df.empty:
        return False
    rows = df[df["date"] == day]
    if rows.empty:
        return False
    i = df.index[df["date"] == day][0]
    if i == 0:
        return False
    prev_close = float(df["close"].iloc[i - 1])
    if prev_close <= 0:
        return False
    r = float(df["open"].iloc[i]) / prev_close - 1.0
    return r <= -(board_limit(code, name) - 0.005)


def select(signals: list[dict], market_ok: bool, batch_limit: int = cfg.BATCH_LIMIT,
           max_picks: int = cfg.MAX_PICKS):
    """Return ( top10_raw, n_signals, batch_day, trade_ok ).

    top10_raw 总是按评分给出，供“观察池/研究信号”使用；只有 trade_ok 时
    才按组合空位执行。这样大盘过滤关闭时仍能看到原始形态信号，便于复盘。
    """
    n = len(signals)
    batch_day = n > batch_limit
    trade_ok = bool(market_ok and not batch_day)
    ordered = sorted(signals, key=lambda x: (-x["score"], x["dev"], x["code"]))
    return ordered[:max_picks], n, batch_day, trade_ok
