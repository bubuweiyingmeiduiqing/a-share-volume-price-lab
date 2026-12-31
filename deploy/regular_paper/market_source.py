"""HiThink daily adapter. Never persist auth, silently splice price scales or redirect."""
import os
from datetime import timedelta
import numpy as np
import pandas as pd
import requests


class Conflict(ValueError):
    pass


def batch(codes, day, adjust="none", fund=False, days=420):
    if not 1 <= len(codes) <= 10:
        raise ValueError("batch size")
    domain = "fund/market" if fund else "a-share/prices"
    names = {c + (".SH" if c.startswith(("5","6")) else ".SZ"): c for c in codes}
    end = int(pd.Timestamp(day, tz="Asia/Shanghai").timestamp()*1000)
    params = dict(thscodes=",".join(names), interval="1d", start=end-days*86400000, end=end)
    if not fund:
        params["adjust"] = adjust
    res = requests.get(f"https://fuyao.aicubes.cn/api/{domain}/historical-batch",
                       params=params, headers={"X-api-key": os.environ["HITHINK_FINANCE_API_KEY"]},
                       allow_redirects=False, timeout=(3, 8))
    if res.status_code != 200:
        raise ValueError("HiThink HTTP")
    obj = res.json()
    if obj["code"] != 0 or obj["data"]["interval"] != "1d":
        raise ValueError("HiThink response")
    if not fund and obj["data"]["adjust"] != adjust:
        raise Conflict("adjustment mismatch")
    out = {}
    for group in obj["data"]["item"]:
        code = names[group["thscode"]]
        if not group["item"]:
            continue
        df = pd.DataFrame(group["item"]).rename(columns=lambda k: k.removesuffix("_price"))
        df.index = pd.to_datetime(df.date_ms, unit="ms", utc=True).dt.tz_convert(
            "Asia/Shanghai").dt.tz_localize(None).dt.normalize()
        df = df[["open","high","low","close","volume","turnover"]].astype(float)
        validate(df, day)
        if code in out:
            raise Conflict("duplicate group")
        out[code] = df
    return out


def validate(df, day):
    if (df.empty or not df.index.is_unique or not df.index.is_monotonic_increasing
            or df.index[-1] != pd.Timestamp(day) or not np.isfinite(df.values).all()
            or (df <= 0).any().any() or (df.high < df[["open","close","low"]].max(axis=1)).any()
            or (df.low > df[["open","close"]].min(axis=1)).any()):
        raise ValueError("invalid dates/OHLCV")


def primary(candidates, date, length):
    out = {}
    if not os.environ.get("HITHINK_FINANCE_API_KEY"):
        return out
    symbols = [r["code"] for r in candidates if r["code"].startswith(("0","3","6"))]
    for start in range(0,len(symbols),10):
        try:
            rows = batch(symbols[start:start+10], pd.Timestamp(date).date(),
                         days=max(420, length*2))
        except Conflict:
            raise
        except Exception as exc:
            print("[market] HiThink unavailable, using backup:",type(exc).__name__)
            break
        for code, df in rows.items():
            if len(df) < length:
                continue
            df = df.rename(columns={"turnover":"amount"})
            df["volume"] /= 100  # shares to lots
            df["turnover"] = 0.
            df["pct"] = df.close.pct_change().fillna(0)*100
            df["date"] = df.index.strftime("%Y%m%d")
            out[code] = df.tail(length).reset_index(drop=True)
    return out


def adjusted(code, day, backup, fund):
    """Compare common-date returns, never concatenate hfq and forward price levels."""
    if not os.environ.get("HITHINK_FINANCE_API_KEY"):
        return None
    try:
        df = batch([code],day,"backward",fund)[code].tail(210)
    except Conflict:
        raise
    except Exception:
        return None
    common = df.index.intersection(backup.index)
    if len(common) < 120 or len(common) < .98 * min(len(df),len(backup)):
        raise Conflict("coverage mismatch")
    def returns(frame):
        return frame.loc[common,"close"].pct_change()
    if (returns(df)-returns(backup)).abs().max() > .005:
        raise Conflict("inconsistent adjusted returns")
    return df[["open","close","high","low","volume"]]
