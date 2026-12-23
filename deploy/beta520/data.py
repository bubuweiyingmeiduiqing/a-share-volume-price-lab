# -*- coding: utf-8 -*-
"""Sina hfq 日线抓取 + 本地缓存回放（供离线测试）。"""
from __future__ import annotations

import datetime as dt
import socket
import time
import urllib.request
import warnings
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

from config import UNIVERSE_FILE

warnings.filterwarnings("ignore")
socket.setdefaulttimeout(20)

_CAL: list[str] | None = None


def norm_date(d) -> str:
    if isinstance(d, (dt.date, dt.datetime)):
        return d.strftime("%Y%m%d")
    return str(d).replace("-", "").replace("/", "")[:8]


def dash(d: str) -> str:
    d = norm_date(d)
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}"


def prefix(code: str) -> str:
    c = str(code).zfill(6)
    if c.startswith("6"):
        return "sh"
    if c.startswith(("920", "83", "87", "88", "43")):
        return "bj"
    return "sz"


def trade_calendar() -> list[str]:
    global _CAL
    if _CAL is None:
        import akshare as ak
        df = ak.tool_trade_date_hist_sina()
        _CAL = sorted(norm_date(x) for x in df["trade_date"].tolist())
    return _CAL


def latest_trade_date(ref: str | None = None) -> str:
    ref = norm_date(ref or dt.date.today())
    ds = [d for d in trade_calendar() if d <= ref]
    if not ds:
        raise RuntimeError(f"{ref} 之前没有交易日")
    return ds[-1]


def next_trade_date(d: str, n: int = 1) -> str | None:
    d = norm_date(d)
    ds = [x for x in trade_calendar() if x > d]
    return ds[n - 1] if len(ds) >= n else None


def trade_calendar_dash() -> list[str]:
    return [dash(x) for x in trade_calendar()]


def latest_trade_date_dash(ref: str | None = None) -> str:
    return dash(latest_trade_date(ref))


def next_trade_date_dash(d: str, n: int = 1) -> str | None:
    x = next_trade_date(d, n)
    return dash(x) if x else None


def _norm(df: pd.DataFrame) -> pd.DataFrame:
    cols = ["date", "open", "high", "low", "close", "volume", "amount"]
    for c in cols:
        if c not in df.columns:
            df[c] = 0.0 if c in ("volume", "amount") else pd.NA
    df = df[cols].copy()
    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    for c in cols[1:]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=["close"]).drop_duplicates("date").sort_values("date")
    return df.reset_index(drop=True)


def _read_csv(path: Path, start: str, end: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    df = _norm(df)
    return df[(df["date"] >= start) & (df["date"] <= end)].reset_index(drop=True)


def fetch_stock(code: str, start: str, end: str, cache_dir: Path | None = None) -> pd.DataFrame:
    if cache_dir is not None:
        path = Path(cache_dir) / "sina" / f"{code}.csv"
        if not path.exists():
            return pd.DataFrame()
        return _read_csv(path, start, end)

    import akshare as ak
    last = None
    for i in range(3):
        try:
            df = ak.stock_zh_a_daily(
                symbol=prefix(code) + str(code).zfill(6),
                start_date=norm_date(start),
                end_date=norm_date(end),
                adjust="hfq",
            )
            if df is None or df.empty:
                return pd.DataFrame()
            return _norm(df)
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.2 * (i + 1))
    print(f"[warn] fetch {code} failed: {last}")
    return pd.DataFrame()


def fetch_index(start: str, end: str, cache_dir: Path | None = None) -> pd.DataFrame:
    if cache_dir is not None:
        path = Path(cache_dir) / "index_sh000300.csv"
        if not path.exists():
            return pd.DataFrame()
        return _read_csv(path, start, end)

    import akshare as ak
    best = pd.DataFrame()
    last = None
    # 腾讯指数在 16:20 后通常已有当日；新浪 stock_zh_index_daily 会晚更新。
    for fn in (lambda: ak.stock_zh_index_daily_tx(symbol="sh000300"),
               lambda: ak.stock_zh_index_daily(symbol="sh000300")):
        for i in range(2):
            try:
                df = fn()
                if df is None or df.empty:
                    break
                df = _norm(df)
                df = df[(df["date"] >= start) & (df["date"] <= end)].reset_index(drop=True)
                if not df.empty and (best.empty or str(df["date"].max()) > str(best["date"].max())):
                    best = df
                break
            except Exception as e:  # noqa: BLE001
                last = e
                time.sleep(1.2 * (i + 1))
    if not best.empty:
        return best
    print(f"[warn] fetch index failed: {last}")
    return pd.DataFrame()


def load_universe() -> list[dict]:
    df = pd.read_csv(UNIVERSE_FILE, dtype={"code": str})
    df["code"] = df["code"].str.zfill(6)
    return df[["code", "name"]].fillna("").to_dict("records")


def fetch_universe(
    universe: list[dict],
    start: str,
    end: str,
    threads: int = 8,
    cache_dir: Path | None = None,
    progress_every: int = 500,
) -> dict[str, pd.DataFrame]:
    t0 = time.time()
    out: dict[str, pd.DataFrame] = {}
    fails = 0
    with ThreadPoolExecutor(max_workers=threads) as ex:
        futs = {ex.submit(fetch_stock, r["code"], start, end, cache_dir): r["code"] for r in universe}
        for i, fut in enumerate(as_completed(futs), 1):
            code = futs[fut]
            try:
                df = fut.result()
            except Exception as e:  # noqa: BLE001
                print(f"[warn] {code} {e}")
                df = pd.DataFrame()
            if df.empty:
                fails += 1
            else:
                out[code] = df
            if i % progress_every == 0:
                print(f"[data] {i}/{len(universe)} ok={len(out)} fail={fails} t={time.time()-t0:.0f}s", flush=True)
    print(f"[data] done ok={len(out)} fail={fails} t={time.time()-t0:.0f}s", flush=True)
    return out


# ---------------- 批量快照 + 历史缓存（VPS 日常模式） ----------------
PANEL_COLS = ["date", "open", "high", "low", "close", "volume", "amount"]


def batch_quotes(codes: list[str], threads: int = 8, batch_size: int = 60) -> dict[str, dict]:
    """新浪批量行情（hq.sinajs.cn，60 只/批）。返回 code -> 当前 OHLCV/前收盘。"""
    codes = [str(c).zfill(6) for c in codes]
    chunks = [codes[i:i + batch_size] for i in range(0, len(codes), batch_size)]

    def fetch(chunk: list[str]) -> list[dict]:
        syms = ",".join(prefix(c) + c for c in chunk)
        req = urllib.request.Request(
            "https://hq.sinajs.cn/list=" + syms,
            headers={"Referer": "https://finance.sina.com.cn", "User-Agent": "Mozilla/5.0"},
        )
        text = ""
        for attempt in range(2):
            try:
                text = urllib.request.urlopen(req, timeout=15).read().decode("gbk", "ignore")
                break
            except Exception:
                time.sleep(1 + attempt)
        if not text:
            return []
        out = []
        for line in text.splitlines():
            if '="' not in line:
                continue
            key, payload = line.split('="', 1)
            payload = payload.rsplit('"', 1)[0]
            f = payload.split(",")
            if len(f) < 32:
                continue
            sym = key.split("_")[-1]
            code = sym[-6:]
            try:
                price, prev, op, high, low = (float(f[3]), float(f[2]), float(f[1]),
                                              float(f[4]), float(f[5]))
                vol, amt = float(f[8]), float(f[9])
            except (ValueError, IndexError):
                continue
            if price <= 0 or prev <= 0:
                continue
            d = norm_date(f[30]) if len(f) > 30 and f[30] else ""
            out.append({
                "code": code, "name": f[0], "date": dash(d) if d else "",
                "open": op, "high": high, "low": low, "close": price,
                "prev_close": prev, "volume": vol, "amount": amt,
            })
        return out

    out: dict[str, dict] = {}
    if not chunks:
        return out
    with ThreadPoolExecutor(max_workers=threads) as ex:
        futs = [ex.submit(fetch, ch) for ch in chunks]
        for fut in as_completed(futs):
            try:
                for row in fut.result():
                    out[row["code"]] = row
            except Exception:
                continue
    return out


def load_panel(path: Path) -> dict[str, pd.DataFrame]:
    df = pd.read_csv(path, dtype={"code": str, "date": str})
    df["code"] = df["code"].str.zfill(6)
    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    for c in PANEL_COLS[1:]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df[["code"] + PANEL_COLS].dropna(subset=["close"]).sort_values(["code", "date"])
    return {code: g.drop(columns=["code"]).reset_index(drop=True)
            for code, g in df.groupby("code", sort=False)}


def save_panel(data_by_code: dict[str, pd.DataFrame], path: Path, keep_rows: int = 150) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = []
    for code, df in data_by_code.items():
        if df is None or df.empty:
            continue
        d = df[PANEL_COLS].tail(keep_rows).copy()
        d.insert(0, "code", str(code).zfill(6))
        frames.append(d)
    if frames:
        pd.concat(frames, ignore_index=True).to_csv(path, index=False, compression="gzip")


def update_panel(panel: dict[str, pd.DataFrame], quotes: dict[str, dict], T: str):
    """把当日快照接到 hfq 历史缓存。返回 (panel, 更新数)。

    hfq 缓存的价格不是原始价（如 600000 的 hfq 收盘 185 vs 原始 10.64）。
    用缓存最后收盘 / 快照前收盘得到因子，把当日 OHLC 缩放到缓存同一复权尺度；
    新股/停牌无快照的票不追加。策略特征是尺度不变的（收益、比值），
    入场/离场收益也用同一尺度，因此不要求绝对价格与新浪 hfq 完全一致。
    """
    n = 0
    for code, q in quotes.items():
        if str(q.get("date", "")) != T:
            continue
        df = panel.get(code)
        if df is None or df.empty:
            continue
        if str(df["date"].iloc[-1]) >= T:
            continue
        prev = float(q.get("prev_close", 0) or 0)
        prev_cache = float(df["close"].iloc[-1])
        if prev <= 0 or prev_cache <= 0:
            continue
        factor = prev_cache / prev
        new = pd.DataFrame([{
            "date": T,
            "open": float(q["open"]) * factor,
            "high": float(q["high"]) * factor,
            "low": float(q["low"]) * factor,
            "close": float(q["close"]) * factor,
            "volume": float(q["volume"]),
            "amount": float(q["amount"]),
        }])
        panel[code] = pd.concat([df, new], ignore_index=True)
        n += 1
    return panel, n
