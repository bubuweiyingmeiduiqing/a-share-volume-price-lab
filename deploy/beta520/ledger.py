# -*- coding: utf-8 -*-
"""台账：入场、持仓、离场、5 日评估、组合空位。"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

import config as cfg
import strategy

LEDGER_COLS = [
    "pick_id", "push_date", "signal_date", "code", "name", "score", "rank",
    "executable", "close_signal", "entry_date", "entry_px", "status",
    "exit_signal_date", "exit_date", "exit_px", "exit_reason", "held_sessions",
    "last_date", "last_px", "ret_to_date_gross", "ret_to_date_net",
    "ret_gross", "ret_net", "eval5_date", "eval5_px", "ret5_gross", "ret5_net",
    "bench_to_date", "bench5", "dev", "volr", "ma20_s3", "vol20", "dd20",
]
PUSH_COLS = [
    "push_date", "market_ok", "market_close", "market_ma200", "in_bear",
    "n_signals", "batch_day", "trade_ok", "n_top", "n_executable",
    "free_slots", "push_count", "report_path",
]


def ensure_dirs() -> None:
    for d in (cfg.STATE_DIR, cfg.LOG_DIR, cfg.REPORT_DIR):
        d.mkdir(parents=True, exist_ok=True)


def read_ledger() -> pd.DataFrame:
    p = cfg.STATE_DIR / "ledger.csv"
    if not p.exists():
        return pd.DataFrame(columns=LEDGER_COLS)
    df = pd.read_csv(p, dtype={"code": str, "pick_id": str, "push_date": str,
                               "signal_date": str, "entry_date": str, "exit_date": str,
                               "eval5_date": str, "last_date": str})
    for c in LEDGER_COLS:
        if c not in df.columns:
            df[c] = np.nan
    df["code"] = df["code"].astype(str).str.zfill(6)
    return df[LEDGER_COLS]


def write_ledger(df: pd.DataFrame) -> None:
    ensure_dirs()
    df.to_csv(cfg.STATE_DIR / "ledger.csv", index=False)


def read_push_history() -> pd.DataFrame:
    p = cfg.STATE_DIR / "push_history.csv"
    if not p.exists():
        return pd.DataFrame(columns=PUSH_COLS)
    df = pd.read_csv(p)
    for c in PUSH_COLS:
        if c not in df.columns:
            df[c] = np.nan
    return df[PUSH_COLS]


def write_push_history(df: pd.DataFrame) -> None:
    ensure_dirs()
    df.to_csv(cfg.STATE_DIR / "push_history.csv", index=False)


def read_state() -> dict:
    p = cfg.STATE_DIR / "state.json"
    if not p.exists():
        return {"push_count": 0, "last_push_date": "", "last_signal_date": ""}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {"push_count": 0, "last_push_date": "", "last_signal_date": ""}


def write_state(state: dict) -> None:
    ensure_dirs()
    (cfg.STATE_DIR / "state.json").write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def _next_sell(df: pd.DataFrame, j: int, T: str, code: str, name: str) -> int | None:
    for k in range(j + 1, len(df)):
        if df["date"].iloc[k] > T:
            break
        if np.isfinite(df["open"].iloc[k]) and df["open"].iloc[k] > 0 and not strategy.limit_down_open(df, str(df["date"].iloc[k]), code, name):
            return k
    return None


def _exit_next_open(df, j, T, code, name, entry_date, smap, reason: str) -> dict:
    k = _next_sell(df, j, T, code, name)
    sig = str(df["date"].iloc[j])
    if k is None:
        return dict(status="exit_pending", exit_signal_date=sig, exit_date=None,
                    exit_px=np.nan, exit_reason=reason,
                    held_sessions=smap.get(sig, 0) - smap.get(entry_date, 0))
    return dict(status="closed", exit_signal_date=sig, exit_date=str(df["date"].iloc[k]),
                exit_px=float(df["open"].iloc[k]), exit_reason=reason,
                held_sessions=smap.get(str(df["date"].iloc[k]), 0) - smap.get(entry_date, 0))


def simulate_exit(df: pd.DataFrame, entry_idx: int, T: str, code: str, name: str,
                  trade_dates: list[str]) -> dict | None:
    if entry_idx < 0 or entry_idx >= len(df):
        return None
    smap = {d: i for i, d in enumerate(trade_dates)}
    entry_date = str(df["date"].iloc[entry_idx])
    entry_px = float(df["open"].iloc[entry_idx])
    close = df["close"].astype(float)
    ma5 = close.rolling(5).mean()
    ma20 = close.rolling(20).mean()
    crossed = False
    for j in range(entry_idx, len(df)):
        day = str(df["date"].iloc[j])
        if day > T:
            break
        held = smap.get(day, 0) - smap.get(entry_date, 0)
        if held >= cfg.MAX_HOLD:
            return _exit_next_open(df, j, T, code, name, entry_date, smap, "time_open")
        if close.iloc[j] <= entry_px * (1.0 - cfg.HARD_STOP):
            return _exit_next_open(df, j, T, code, name, entry_date, smap, "stop7")
        if ma5.iloc[j] > ma20.iloc[j]:
            crossed = True
        if crossed and ma5.iloc[j] < ma20.iloc[j]:
            return _exit_next_open(df, j, T, code, name, entry_date, smap, "death")
    last_day = str(df[df["date"] <= T]["date"].iloc[-1])
    return dict(status="holding", exit_signal_date=None, exit_date=None, exit_px=np.nan,
                exit_reason=None, held_sessions=smap.get(last_day, 0) - smap.get(entry_date, 0))


def _index_ret(index_df: pd.DataFrame, start_date: str, end_date: str) -> float:
    if index_df is None or index_df.empty:
        return np.nan
    s = index_df[index_df["date"] == start_date]
    e = index_df[index_df["date"] == end_date]
    if s.empty or e.empty:
        return np.nan
    o = float(s["open"].iloc[0])
    c = float(e["close"].iloc[0])
    return c / o - 1.0 if o > 0 else np.nan


def _returns(row, df, T, trade_dates, index_df) -> None:
    entry_px = float(row["entry_px"])
    entry_date = str(row["entry_date"])
    d = df[df["date"] <= T]
    if d.empty:
        return
    last = d.iloc[-1]
    last_date, last_px = str(last["date"]), float(last["close"])
    status = str(row["status"])
    if status == "closed" and pd.notna(row.get("exit_px")) and str(row.get("exit_px")) != "":
        last_date = str(row["exit_date"])
        last_px = float(row["exit_px"])
    row["last_date"] = last_date
    row["last_px"] = last_px
    row["ret_to_date_gross"] = last_px / entry_px - 1.0
    row["ret_to_date_net"] = (last_px * (1 - cfg.COST_SIDE)) / (entry_px * (1 + cfg.COST_SIDE)) - 1.0
    if status == "closed":
        row["ret_gross"] = last_px / entry_px - 1.0
        row["ret_net"] = (last_px * (1 - cfg.COST_SIDE)) / (entry_px * (1 + cfg.COST_SIDE)) - 1.0
    smap = {x: i for i, x in enumerate(trade_dates)}
    if entry_date not in smap:
        return
    target = smap[entry_date] + cfg.EVAL_DAYS
    future = d[pd.Series([smap.get(x, -1) for x in d["date"]]) >= target]
    if not future.empty:
        ev = future.iloc[0]
        row["eval5_date"] = str(ev["date"])
        row["eval5_px"] = float(ev["close"])
        row["ret5_gross"] = float(ev["close"]) / entry_px - 1.0
        row["ret5_net"] = (float(ev["close"]) * (1 - cfg.COST_SIDE)) / (entry_px * (1 + cfg.COST_SIDE)) - 1.0
    row["bench_to_date"] = _index_ret(index_df, entry_date, last_date)
    if pd.notna(row.get("eval5_date")):
        row["bench5"] = _index_ret(index_df, entry_date, str(row["eval5_date"]))
    row["held_sessions"] = smap.get(last_date, 0) - smap.get(entry_date, 0)


def update(ledger: pd.DataFrame, data_by_code: dict[str, pd.DataFrame], T: str,
           trade_dates: list[str], index_df: pd.DataFrame) -> pd.DataFrame:
    if ledger.empty:
        return ledger
    for col in ("exit_signal_date","exit_date","exit_reason","last_date","eval5_date"):
        if col in ledger:
            ledger[col] = ledger[col].astype(object)
    for i in ledger.index:
        code = str(ledger.at[i, "code"]).zfill(6)
        name = str(ledger.at[i, "name"] or "")
        status = str(ledger.at[i, "status"])
        if status == "closed":
            # Never retroactively rewrite a settled fill across engine upgrades.
            continue
        entry_date = ledger.at[i, "entry_date"]
        if pd.notna(entry_date) and str(entry_date) > T:
            continue
        entry_date = "" if pd.isna(entry_date) else str(entry_date)
        df = data_by_code.get(code)
        if df is None or df.empty:
            if status in ("pending_entry", "shadow_pending"):
                ledger.at[i, "status"] = "skipped_suspended" if status == "pending_entry" else "shadow_skipped"
            continue
        df = df[df["date"] <= T].reset_index(drop=True)
        if df.empty:
            continue
        # 入场：信号次日开盘；已入场则按当前 hfq 重算入场价（处理后续除权造成的复权因子变化）
        ent = df[df["date"] == entry_date] if entry_date else pd.DataFrame()
        if not ent.empty:
            ledger.at[i, "entry_px"] = float(ent["open"].iloc[0])
            if status in ("pending_entry", "shadow_pending"):
                if status == "shadow_pending":
                    ledger.at[i, "status"] = "shadow"
                else:
                    if strategy.limit_up_open(df, entry_date, code, name):
                        ledger.at[i, "status"] = "skipped_limit_up"
                    else:
                        ledger.at[i, "status"] = "holding"
                status = str(ledger.at[i, "status"])
            elif status in ("holding", "exit_pending", "closed"):
                pass
        else:
            if status == "pending_entry":
                ledger.at[i, "status"] = "skipped_suspended"
                status = "skipped_suspended"
            elif status == "shadow_pending":
                ledger.at[i, "status"] = "shadow_skipped"
                status = "shadow_skipped"
            # 其他状态：数据窗口未覆盖入场日，保持原记录
        # 可执行持仓：从入场日重算离场
        if status in ("holding", "exit_pending", "closed") and not ent.empty:
            idx = int(df.index[df["date"] == entry_date][0])
            sim = simulate_exit(df, idx, T, code, name, trade_dates)
            if sim is not None:
                for k, v in sim.items():
                    ledger.at[i, k] = v
                status = str(ledger.at[i, "status"])
        # 收益/5日/基准
        if pd.notna(ledger.at[i, "entry_px"]) and str(ledger.at[i, "entry_px"]) != "":
            entry_px = float(ledger.at[i, "entry_px"])
            d = df[df["date"] <= T]
            last = d.iloc[-1]
            last_date = str(last["date"])
            last_px = float(last["close"])
            if status == "closed" and pd.notna(ledger.at[i, "exit_px"]):
                last_date = str(ledger.at[i, "exit_date"])
                last_px = float(ledger.at[i, "exit_px"])
            ledger.at[i, "last_date"] = last_date
            ledger.at[i, "last_px"] = last_px
            ledger.at[i, "ret_to_date_gross"] = last_px / entry_px - 1.0
            ledger.at[i, "ret_to_date_net"] = (last_px * (1 - cfg.COST_SIDE)) / (entry_px * (1 + cfg.COST_SIDE)) - 1.0
            if status == "closed":
                ledger.at[i, "ret_gross"] = last_px / entry_px - 1.0
                ledger.at[i, "ret_net"] = (last_px * (1 - cfg.COST_SIDE)) / (entry_px * (1 + cfg.COST_SIDE)) - 1.0
            smap = {x: j for j, x in enumerate(trade_dates)}
            if entry_date in smap:
                target = smap[entry_date] + cfg.EVAL_DAYS
                future = d[pd.Series([smap.get(x, -1) for x in d["date"]]) >= target]
                if not future.empty:
                    ev = future.iloc[0]
                    ledger.at[i, "eval5_date"] = str(ev["date"])
                    ledger.at[i, "eval5_px"] = float(ev["close"])
                    ledger.at[i, "ret5_gross"] = float(ev["close"]) / entry_px - 1.0
                    ledger.at[i, "ret5_net"] = (float(ev["close"]) * (1 - cfg.COST_SIDE)) / (entry_px * (1 + cfg.COST_SIDE)) - 1.0
                ledger.at[i, "bench_to_date"] = _index_ret(index_df, entry_date, last_date)
                if pd.notna(ledger.at[i, "eval5_date"]):
                    ledger.at[i, "bench5"] = _index_ret(index_df, entry_date, str(ledger.at[i, "eval5_date"]))
                ledger.at[i, "held_sessions"] = smap.get(last_date, 0) - smap.get(entry_date, 0)
    return ledger


def pick_rows(top: list[dict], T: str, next_T: str, executable_codes: set[str]) -> list[dict]:
    rows = []
    for i, s in enumerate(top, 1):
        code = str(s["code"]).zfill(6)
        ex = 1 if code in executable_codes else 0
        rows.append({
            "pick_id": f"{T}_{code}_{i}", "push_date": T, "signal_date": T,
            "code": code, "name": s.get("name", ""), "score": s.get("score"),
            "rank": i, "executable": ex, "close_signal": s.get("close"),
            "entry_date": next_T, "entry_px": np.nan,
            "status": "pending_entry" if ex else "shadow_pending",
            "exit_signal_date": None, "exit_date": None, "exit_px": np.nan,
            "exit_reason": None, "held_sessions": np.nan,
            "last_date": None, "last_px": np.nan,
            "ret_to_date_gross": np.nan, "ret_to_date_net": np.nan,
            "ret_gross": np.nan, "ret_net": np.nan,
            "eval5_date": None, "eval5_px": np.nan, "ret5_gross": np.nan, "ret5_net": np.nan,
            "bench_to_date": np.nan, "bench5": np.nan,
            "dev": s.get("dev"), "volr": s.get("volr"), "ma20_s3": s.get("ma20_s3"),
            "vol20": s.get("vol20"), "dd20": s.get("dd20"),
        })
    return rows


def append_picks(ledger: pd.DataFrame, rows: list[dict]) -> pd.DataFrame:
    if not rows:
        return ledger
    add = pd.DataFrame(rows, columns=LEDGER_COLS)
    if ledger.empty:
        return add
    ids = set(ledger["pick_id"].astype(str))
    add = add[~add["pick_id"].astype(str).isin(ids)]
    if add.empty:
        return ledger
    return pd.concat([ledger, add], ignore_index=True)


def open_slots(ledger: pd.DataFrame, next_T: str) -> tuple[int, set[str]]:
    if ledger.empty:
        return cfg.N_SLOTS, set()
    open_status = {"holding", "exit_pending", "pending_entry"}
    opened = ledger[ledger["status"].isin(open_status)].copy()
    # 次日开盘会离场的 exit_pending 释放空位
    def still_open(r):
        if r["status"] != "exit_pending":
            return True
        ex = r.get("exit_date")
        return pd.isna(ex) or str(ex) == "" or str(ex) != next_T
    if len(opened):
        opened = opened[opened.apply(still_open, axis=1)]
    n = len(opened)
    return max(0, cfg.N_SLOTS - n), set(opened["code"].astype(str).str.zfill(6))
