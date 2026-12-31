"""520 战法 core: parameterised signal, exit, scoring and portfolio engine.

Conventions
-----------
* Signal is confirmed at T close; entry is T+1 open (next market session).
* Exit signal at S close; exit at S+1 open.  The time stop also queues for the next tradable open.
* Before the golden cross, a 5-day MA turn-down is the "认错" exit; after the
  cross, any turn-down exits and a death cross is the final exit.
* Hard stop: close <= buy_price * (1 - 7%) -> next open.
* Costs: 15 bps per side (30 bps round trip), matching the article's 0.3%.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(__file__).resolve().parent
DATA = OUT / "data"


@dataclass
class Params:
    # ---- entry pattern ----
    entry_mode: str = "precross"           # "precross" (野哥套利段) | "cross_confirm" (趋势段)
    dev_max: float = 0.03
    require_ma5_up: bool = True
    ma5_up_min: float = 0.0               # minimum MA5 day-over-day rise
    require_ma20_down: bool = True
    first_turn_only: bool = False
    dd20_min: float = -0.05
    stab_max_abs_ret: float = 0.03
    stab_max_range: float = 0.07
    stab_max_up_ret: float = 0.05
    max_gap_count20: int = 0
    min_history: int = 60
    # "大阴线" prerequisite: at least one daily return <= threshold in the window
    require_big_down: bool = False
    big_down_ret: float = -0.04
    big_down_window: int = 20
    # ---- trend-segment entry (cross_confirm) ----
    trend_require_ma20_flat_up: bool = True
    trend_prior_dd: float | None = -0.05
    trend_volr_min: float | None = None
    # ---- optional hard filters ----
    volr_max: float | None = None
    volr_min: float | None = None
    ma20_s3_min: float | None = None       # e.g. -0.02
    min_amount20: float | None = None      # 20-day average turnover (CNY)
    max_vol20: float | None = None         # maximum 20-day return volatility
    exclude_st_current: bool = False       # current name contains ST (robustness only)
    exclude_bse: bool = False
    require_market_above_ma20: bool = False
    market_ma_period: int = 20
    max_batch_signals: int | None = None
    # ---- exits ----
    hard_stop: float = 0.07
    max_hold: int = 40
    exit_pre_cross: bool = True            # doc: 认错 before cross
    exit_on_ma5_turn: bool = True
    exit_on_death_cross: bool = True
    exit_at_cross: bool = False            # pure arbitrage: sell on the golden cross
    profit_target: float | None = None     # e.g. 0.10
    time_stop_at_close: bool = False  # retired, not used for new fills
    # ---- execution ----
    entry_delay: int = 1                   # 1 = next open (doc), 2 = delayed-entry test
    buy_cost: float = 0.0015
    sell_cost: float = 0.0015
    limit_up_threshold: float = 0.005      # margin below the price limit
    # ---- portfolio ----
    n_slots: int = 10
    rank_by: str = "dev"                   # "dev" (closest to cross) | "score"
    initial_capital: float = 1_000_000.0
    # reconstructed explainable score weights (article: dev / volume / MA20 slope /
    # market / batch day).  Defaults reproduce the original 50 + components.
    score_base: float = 50.0
    score_w_dev: float = 20.0
    score_w_slope: float = 15.0
    score_w_vol: float = 1.0
    score_w_mkt: float = 1.0
    score_w_batch: float = 1.0


# ----------------------------------------------------------------------------
# data helpers
# ----------------------------------------------------------------------------
def load_panel(name: str | None = None) -> pd.DataFrame:
    if name is None:
        name = "panel_sina.parquet" if (DATA / "panel_sina.parquet").exists() else "panel.parquet"
    return pd.read_parquet(DATA / name)


def load_market() -> pd.DataFrame:
    m = pd.read_csv(DATA / "index_sh000300.csv", usecols=["date", "close"])
    m["date"] = pd.to_datetime(m["date"])
    m = m.sort_values("date").reset_index(drop=True)
    m["mkt_ma20"] = m["close"].rolling(20).mean()
    m["mkt_above_ma20"] = m["close"] > m["mkt_ma20"]
    for per in (60, 120, 200):
        m[f"mkt_above_ma{per}"] = m["close"] > m["close"].rolling(per).mean()
    m["mkt_ret"] = m["close"].pct_change()
    return m


# ----------------------------------------------------------------------------
# signal extraction + trade simulation
# ----------------------------------------------------------------------------
def _next_sell_row(open_ret: np.ndarray, limit: np.ndarray, j: int, n: int,
                   thr: float) -> int | None:
    """First row after j whose open is not limit-down (can actually sell)."""
    k = j + 1
    while k < n:
        if np.isfinite(open_ret[k]) and open_ret[k] > -(limit[k] - thr):
            return k
        k += 1
    return None


def _simulate_one(o, c, ma5, ma20, sess, oret, lim, i, p: Params, n: int):
    """Simulate a trade for a signal at row i.  Returns a dict or None."""
    e = i + p.entry_delay
    if e >= n:
        return None
    # entry must be the immediately following market session(s), not a limit-up open
    if sess[e] != sess[i] + p.entry_delay:
        return None
    if not np.isfinite(oret[e]):
        return None
    if oret[e] >= lim[e] - p.limit_up_threshold:
        return None
    buy = o[e]
    if not np.isfinite(buy) or buy <= 0:
        return None
    crossed = False
    j = e
    while j < n:
        just_crossed = (ma5[j] > ma20[j]) and not crossed
        if ma5[j] > ma20[j]:
            crossed = True
        held = int(sess[j] - sess[e])  # 0 on the entry day
        if held >= p.max_hold:
            k = _next_sell_row(oret, lim, j, n, p.limit_up_threshold)
            if k is None:
                return dict(exit_idx=n-1, exit_px=c[-1], exit_reason="time_end",
                            exit_signal_row=j, held_sessions=int(sess[-1]-sess[e]))
            return dict(exit_idx=k, exit_px=o[k], exit_reason="time_open",
                        exit_signal_row=j, held_sessions=int(sess[k]-sess[e]))
        # hard stop at close -> next open
        if c[j] <= buy * (1.0 - p.hard_stop):
            k = _next_sell_row(oret, lim, j, n, p.limit_up_threshold)
            if k is None:
                return dict(exit_idx=j, exit_px=c[j], exit_reason="stop7_end",
                            exit_signal_row=j, held_sessions=held)
            return dict(exit_idx=k, exit_px=o[k], exit_reason="stop7",
                        exit_signal_row=j, held_sessions=int(sess[k] - sess[e]))
        # profit target at close -> next open
        if p.profit_target is not None and c[j] >= buy * (1.0 + p.profit_target):
            k = _next_sell_row(oret, lim, j, n, p.limit_up_threshold)
            if k is None:
                return dict(exit_idx=j, exit_px=c[j], exit_reason="target_end",
                            exit_signal_row=j, held_sessions=held)
            return dict(exit_idx=k, exit_px=o[k], exit_reason="target",
                        exit_signal_row=j, held_sessions=int(sess[k] - sess[e]))
        # pure arbitrage: sell on the golden cross
        if p.exit_at_cross and just_crossed:
            k = _next_sell_row(oret, lim, j, n, p.limit_up_threshold)
            if k is None:
                return dict(exit_idx=j, exit_px=c[j], exit_reason="cross_end",
                            exit_signal_row=j, held_sessions=held)
            return dict(exit_idx=k, exit_px=o[k], exit_reason="cross",
                        exit_signal_row=j, held_sessions=int(sess[k] - sess[e]))
        # 5-day MA turn down
        if p.exit_on_ma5_turn and ma5[j] < ma5[j - 1] and (crossed or p.exit_pre_cross):
            k = _next_sell_row(oret, lim, j, n, p.limit_up_threshold)
            if k is None:
                return dict(exit_idx=j, exit_px=c[j], exit_reason="ma5dn_end",
                            exit_signal_row=j, held_sessions=held)
            return dict(exit_idx=k, exit_px=o[k], exit_reason="ma5dn",
                        exit_signal_row=j, held_sessions=int(sess[k] - sess[e]))
        # death cross (only meaningful once the cross has happened)
        if p.exit_on_death_cross and crossed and ma5[j] < ma20[j]:
            k = _next_sell_row(oret, lim, j, n, p.limit_up_threshold)
            if k is None:
                return dict(exit_idx=j, exit_px=c[j], exit_reason="death_end",
                            exit_signal_row=j, held_sessions=held)
            return dict(exit_idx=k, exit_px=o[k], exit_reason="death",
                        exit_signal_row=j, held_sessions=int(sess[k] - sess[e]))
        j += 1
    # data ended while still holding -> value at last close
    held = int(sess[n - 1] - sess[e])
    return dict(exit_idx=n - 1, exit_px=c[n - 1], exit_reason="end",
                exit_signal_row=n - 1, held_sessions=held)


def generate_trades(panel: pd.DataFrame, p: Params, progress: bool = True
                    ) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (trades, all_signals).  all_signals includes trades that could not
    be entered (limit-up / suspension) so signal-count stats stay honest."""
    trades = []
    signals = []
    groups = panel.groupby("code", sort=False)
    for n_done, (code, g) in enumerate(groups, 1):
        if len(g) < max(p.min_history, 25):
            continue
        name = g["name"].iloc[0]
        if p.exclude_bse and code.startswith(("920", "83", "87", "88", "43")):
            continue
        if p.exclude_st_current and "ST" in str(name):
            continue
        g = g.sort_values("session")
        d = g["date"].to_numpy()
        sess = g["session"].to_numpy()
        o = g["open"].to_numpy(float)
        c = g["close"].to_numpy(float)
        ma5 = g["ma5"].to_numpy(float)
        ma20 = g["ma20"].to_numpy(float)
        oret = g["open_ret"].to_numpy(float)
        lim = g["limit"].to_numpy(float)
        dev = g["dev"].to_numpy(float)
        dd20 = g["dd20"].to_numpy(float)
        abs3 = g["absret_max3"].to_numpy(float)
        rng3 = g["range3"].to_numpy(float)
        up3 = g["upret3"].to_numpy(float)
        gap20 = g["gap_count20"].to_numpy(float)
        hist = g["hist"].to_numpy(float)
        volr = g["volr"].to_numpy(float)
        s3 = g["ma20_s3"].to_numpy(float)
        ret = g["ret"].to_numpy(float)
        ma5_up = g["ma5_up"].to_numpy(bool)
        ma5_dn = g["ma5_dn"].to_numpy(bool)
        ma20_dn = g["ma20_dn"].to_numpy(bool)
        amount = g["amount"].to_numpy(float)
        amt20 = pd.Series(amount).rolling(20).mean().to_numpy()
        vol20 = pd.Series(ret).rolling(20).std().to_numpy()

        if p.entry_mode == "cross_confirm":
            # golden cross on row c, confirmation (yang, close above cross-day
            # close) on row c+1; signal row i = c+1, entry at i+1 open.
            cross = (ma5 > ma20) & np.r_[False, (ma5[:-1] <= ma20[:-1])]
            cross_prev = np.r_[False, cross[:-1]]
            prev_c = np.r_[np.nan, c[:-1]]
            mask = cross_prev & (c > o) & (c > prev_c)
            mask &= (gap20 <= p.max_gap_count20) & (hist >= p.min_history)
            mask &= np.isfinite(ma5) & np.isfinite(ma20) & np.isfinite(dev)
            if p.trend_require_ma20_flat_up:
                mask &= (ma20 >= np.r_[np.nan, ma20[:-1]])
            if p.trend_prior_dd is not None:
                mask &= (dd20 <= p.trend_prior_dd)
            if p.trend_volr_min is not None:
                mask &= (volr >= p.trend_volr_min)
        else:
            mask = (dev >= 0) & (dev <= p.dev_max) & (dd20 <= p.dd20_min)
            mask &= (abs3 <= p.stab_max_abs_ret) & (rng3 <= p.stab_max_range) & (up3 <= p.stab_max_up_ret)
            mask &= (gap20 <= p.max_gap_count20) & (hist >= p.min_history)
            mask &= np.isfinite(ma5) & np.isfinite(ma20) & np.isfinite(dev)
            if p.require_ma5_up:
                mask &= ma5_up
                if p.ma5_up_min > 0:
                    mask &= (ma5 / np.r_[np.nan, ma5[:-1]] - 1.0) >= p.ma5_up_min
            if p.require_ma20_down:
                mask &= ma20_dn
            if p.first_turn_only:
                mask &= ~np.r_[False, ma5_up[:-1]]  # previous day not up
            if p.require_big_down:
                min_ret = pd.Series(ret).rolling(p.big_down_window).min().to_numpy()
                mask &= min_ret <= p.big_down_ret
        if p.min_amount20 is not None:
            mask &= amt20 >= p.min_amount20
        if p.max_vol20 is not None:
            mask &= vol20 <= p.max_vol20
        if p.volr_max is not None:
            mask &= volr <= p.volr_max
        if p.volr_min is not None:
            mask &= volr >= p.volr_min
        if p.ma20_s3_min is not None:
            mask &= s3 >= p.ma20_s3_min

        idx = np.flatnonzero(mask)
        name = g["name"].iloc[0]
        for i in idx:
            signals.append((code, name, d[i], sess[i], dev[i], dd20[i], volr[i],
                            s3[i], ret[i]))
            res = _simulate_one(o, c, ma5, ma20, sess, oret, lim, i, p, len(g))
            if res is None:
                continue
            j = res["exit_idx"]
            trades.append(dict(
                code=code, name=name,
                signal_date=d[i], signal_session=sess[i],
                entry_date=d[i + 1], entry_session=sess[i] + 1,
                entry_px=o[i + 1],
                exit_date=d[j], exit_session=sess[j],
                exit_px=res["exit_px"], exit_reason=res["exit_reason"],
                held_sessions=res["held_sessions"],
                dev=dev[i], dd20=dd20[i], volr=volr[i], ma20_s3=s3[i],
                sig_ret=ret[i], limit=lim[i],
                sig_amount=amount[i], amt20=amt20[i], vol20=vol20[i],
            ))
        if progress and n_done % 1000 == 0:
            print(f"  signals/trades: {n_done} stocks, {len(trades)} trades", flush=True)

    sig_df = pd.DataFrame(signals, columns=[
        "code", "name", "signal_date", "signal_session", "dev", "dd20", "volr",
        "ma20_s3", "sig_ret"])
    tr = pd.DataFrame(trades)
    if len(tr):
        tr["buy_cost"] = p.buy_cost
        tr["sell_cost"] = p.sell_cost
        tr["gross_ret"] = tr["exit_px"] / tr["entry_px"] - 1.0
        tr["net_ret"] = (tr["exit_px"] * (1 - p.sell_cost)) / (tr["entry_px"] * (1 + p.buy_cost)) - 1.0
    return tr, sig_df


# ----------------------------------------------------------------------------
# scoring / batch filter (needs market + cross-sectional signal counts)
# ----------------------------------------------------------------------------
def add_context(tr: pd.DataFrame, sig_df: pd.DataFrame, market: pd.DataFrame,
                p: Params) -> pd.DataFrame:
    tr = tr.copy()
    # daily raw signal count across the market
    counts = sig_df.groupby("signal_date").size().rename("batch_count")
    tr = tr.merge(counts, left_on="signal_date", right_index=True, how="left")
    # market regime
    mcols = ["date", "mkt_above_ma20", "mkt_ret"] + [f"mkt_above_ma{per}" for per in (60, 120, 200)]
    m = market[mcols].rename(columns={"date": "signal_date"})
    tr = tr.merge(m, on="signal_date", how="left")

    # explainable score, roughly in the spirit of the article's AI score
    dev_s = 1.0 - (tr["dev"] / p.dev_max).clip(0, 1)
    slope_s = ((tr["ma20_s3"] + 0.03) / 0.03).clip(0, 1)
    vol_s = np.select([tr["volr"] < 0.8, tr["volr"] < 1.0, tr["volr"] < 1.5],
                      [10.0, 5.0, 0.0], default=-5.0)
    mkt_s = np.where(tr["mkt_above_ma20"].fillna(False), 10.0, -5.0)
    batch_s = np.where(tr["batch_count"] >= 300, -5.0, 0.0)
    tr["score"] = (p.score_base + p.score_w_dev * dev_s + p.score_w_slope * slope_s
                   + p.score_w_vol * vol_s + p.score_w_mkt * mkt_s
                   + p.score_w_batch * batch_s).round(1)
    return tr


def apply_batch_filter(tr: pd.DataFrame, sig_df: pd.DataFrame, p: Params) -> tuple[pd.DataFrame, pd.DataFrame]:
    if p.max_batch_signals is None:
        return tr, sig_df
    counts = sig_df.groupby("signal_date").size()
    bad_days = set(counts[counts > p.max_batch_signals].index)
    return tr[~tr["signal_date"].isin(bad_days)].copy(), sig_df[~sig_df["signal_date"].isin(bad_days)].copy()


def apply_filters(tr: pd.DataFrame, sig_df: pd.DataFrame, market: pd.DataFrame,
                  p: Params) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Add context and apply the optional market / batch hard filters."""
    tr = add_context(tr, sig_df, market, p)
    if p.require_market_above_ma20:
        col = f"mkt_above_ma{p.market_ma_period}"
        tr = tr[tr[col].fillna(False)].copy()
    if p.max_batch_signals is not None:
        tr = tr[tr["batch_count"] <= p.max_batch_signals].copy()
        good_days = set(tr["signal_date"].unique())
        sig_df = sig_df[sig_df["signal_date"].isin(good_days)].copy()
    return tr, sig_df


# ----------------------------------------------------------------------------
# portfolio simulation
# ----------------------------------------------------------------------------
def simulate_portfolio(tr, close_wide, dates, p, rank_col=None):
    from register import trial, digest
    from dataclasses import replace
    if rank_col is not None:
        p = replace(p, rank_by=rank_col)
    import hashlib
    trade_hash = hashlib.sha256(pd.util.hash_pandas_object(tr,index=False).values.tobytes()).hexdigest()
    with trial(p,"portfolio",dict(candidates=trade_hash)) as result:
        eq, daily, closed = _simulate_portfolio(tr,close_wide,dates,p)
        nav = {k:None if isinstance(v,float) and not np.isfinite(v) else v
               for k,v in perf_stats(eq).items()}
        result.update(nav=nav,closed=len(closed),eligible=len(tr),
                      equity_hash=digest(eq.tolist()),
                      fills_hash=digest(pd.util.hash_pandas_object(closed,index=False).tolist()))
        return eq, daily, closed


def _simulate_portfolio(tr: pd.DataFrame, close_wide: pd.DataFrame, dates: pd.DatetimeIndex,
                       p: Params, rank_col: str | None = None) -> tuple[pd.Series, pd.DataFrame, pd.DataFrame]:
    """Equal-weight, max N concurrent positions, fractional shares.

    close_wide: DataFrame indexed by date, columns = code, forward-filled.
    """
    trades = tr.copy()
    trades = trades[(trades["entry_date"] >= dates[0]) & (trades["entry_date"] <= dates[-1])].copy()
    if rank_col is None:
        rank_col = p.rank_by
    rank_map = {
        "dev": ("dev", True), "score": ("score", False), "volr": ("volr", False),
        "dd20": ("dd20", True), "ma20_s3": ("ma20_s3", True), "vol20": ("vol20", True),
        "amt20": ("amt20", False), "random": ("rand", True),
    }
    if rank_col in rank_map:
        col, asc = rank_map[rank_col]
        if col == "rand":
            trades = trades.assign(rand=np.random.default_rng(42).random(len(trades)))
        if col in trades.columns:
            trades = trades.sort_values(["entry_date", col, "code"], ascending=[True, asc, True])
        else:
            trades = trades.sort_values(["entry_date", "dev", "code"], ascending=[True, True, True])
    else:
        trades = trades.sort_values(["entry_date", "dev", "code"], ascending=[True, True, True])
    by_entry = {d: g for d, g in trades.groupby("entry_date", sort=False)}
    by_exit = {d: g for d, g in trades.groupby("exit_date", sort=False)}

    cash = p.initial_capital
    positions: list[dict] = []
    equity_rows = []
    holdings_log = []
    prev_close_equity = p.initial_capital
    CLOSE_EXITS = {"time_close"}
    HELD_TO_END = {reason for reason in trades.exit_reason.unique() if reason.endswith("end")}

    for d in dates:
        # --- exits at the open (cash becomes available for today's open entries)
        if d in by_exit:
            for _, row in by_exit[d].iterrows():
                if row["exit_reason"] in CLOSE_EXITS or row["exit_reason"] in HELD_TO_END:
                    continue
                pos = next((x for x in positions if x["code"] == row["code"]
                            and x["entry_date"] == row["entry_date"]), None)
                if pos is None:
                    continue
                px = row["exit_px"]
                cash += pos["shares"] * px * (1 - p.sell_cost)
                positions.remove(pos)
                holdings_log.append(dict(entry_date=pos["entry_date"], exit_date=d, code=pos["code"],
                                         entry_px=pos["entry_px"], exit_px=px,
                                         shares=pos["shares"], ret=px / pos["entry_px"] - 1,
                                         reason=row["exit_reason"]))
        # --- entries at open
        if d in by_entry and len(positions) < p.n_slots:
            cands = by_entry[d]
            held_codes = {x["code"] for x in positions}
            cands = cands[~cands["code"].isin(held_codes)]
            slots = p.n_slots - len(positions)
            if len(cands):
                target = min(prev_close_equity / p.n_slots, cash / max(slots, 1))
                for _, row in cands.head(slots).iterrows():
                    if slots <= 0 or cash <= 0:
                        break
                    px = row["entry_px"]
                    if not np.isfinite(px) or px <= 0:
                        continue
                    alloc = min(target, cash)
                    shares = alloc / (px * (1 + p.buy_cost))
                    if shares <= 0:
                        continue
                    cost = shares * px * (1 + p.buy_cost)
                    if cost > cash:
                        shares = cash / (px * (1 + p.buy_cost))
                        cost = cash
                    cash -= cost
                    positions.append(dict(code=row["code"], entry_date=d, entry_px=px,
                                          shares=shares, exit_date=row["exit_date"]))
                    slots -= 1
        # --- exits at the close (40-day time stop); proceeds available next day
        if d in by_exit:
            for _, row in by_exit[d].iterrows():
                if row["exit_reason"] not in CLOSE_EXITS:
                    continue
                pos = next((x for x in positions if x["code"] == row["code"]
                            and x["entry_date"] == row["entry_date"]), None)
                if pos is None:
                    continue
                px = row["exit_px"]
                cash += pos["shares"] * px * (1 - p.sell_cost)
                positions.remove(pos)
                holdings_log.append(dict(entry_date=pos["entry_date"], exit_date=d, code=pos["code"],
                                         entry_px=pos["entry_px"], exit_px=px,
                                         shares=pos["shares"], ret=px / pos["entry_px"] - 1,
                                         reason=row["exit_reason"]))
        # --- mark to market at close
        mv = 0.0
        for pos in positions:
            px = close_wide.at[d, pos["code"]] if pos["code"] in close_wide.columns else np.nan
            if not np.isfinite(px):
                px = pos["entry_px"]
            mv += pos["shares"] * px
        equity = cash + mv
        equity_rows.append((d, equity, cash, mv, len(positions)))
        prev_close_equity = equity

    eq = pd.DataFrame(equity_rows, columns=["date", "equity", "cash", "market_value", "n_pos"]).set_index("date")
    return eq["equity"], eq, pd.DataFrame(holdings_log)


def perf_stats(eq: pd.Series, benchmark: pd.Series | None = None, rf: float = 0.0,
               label: str = "") -> dict:
    eq = eq.dropna()
    ret = eq.pct_change().dropna()
    if len(eq) < 2:
        return {}
    years = (eq.index[-1] - eq.index[0]).days / 365.25
    cagr = (eq.iloc[-1] / eq.iloc[0]) ** (1 / years) - 1
    vol = ret.std() * np.sqrt(252)
    sharpe = (ret.mean() * 252 - rf) / vol if vol > 0 else np.nan
    mdd = (eq / eq.cummax() - 1).min()
    downside = ret[ret < 0].std() * np.sqrt(252)
    sortino = (ret.mean() * 252 - rf) / downside if downside > 0 else np.nan
    out = dict(label=label, start=str(eq.index[0].date()), end=str(eq.index[-1].date()),
               years=round(years, 2), cagr=round(cagr * 100, 2), vol=round(vol * 100, 2),
               sharpe=round(sharpe, 2), sortino=round(sortino, 2),
               max_dd=round(mdd * 100, 2), calmar=round(cagr / abs(mdd), 2) if mdd < 0 else np.nan,
               total_ret=round((eq.iloc[-1] / eq.iloc[0] - 1) * 100, 2))
    if benchmark is not None:
        b = benchmark.reindex(eq.index).ffill().dropna()
        if len(b) > 1:
            br = b.pct_change().dropna()
            common = ret.index.intersection(br.index)
            if len(common) > 20:
                out["bench_cagr"] = round(((b.iloc[-1] / b.iloc[0]) ** (1 / years) - 1) * 100, 2)
                out["bench_max_dd"] = round(((b / b.cummax() - 1).min()) * 100, 2)
                out["beta"] = round(np.cov(ret.loc[common], br.loc[common])[0, 1] / br.loc[common].var(), 2)
                out["alpha_cagr"] = round(out["cagr"] - out.get("bench_cagr", 0), 2)
    return out


def trade_stats(tr: pd.DataFrame, label: str = "") -> dict:
    if len(tr) == 0:
        return {}
    if "exit_reason" in tr:
        tr = tr[~tr.exit_reason.str.endswith("end")]
    if tr.empty:
        return {"n_trades": 0}
    r = tr["net_ret"]
    wins = r > 0
    gross_wins = r[wins].sum()
    gross_loss = -r[~wins].sum()
    return dict(
        label=label, n_trades=int(len(tr)),
        win_rate=round(wins.mean() * 100, 2),
        avg_ret=round(r.mean() * 100, 2),
        median_ret=round(r.median() * 100, 2),
        avg_win=round(r[wins].mean() * 100, 2) if wins.any() else np.nan,
        avg_loss=round(r[~wins].mean() * 100, 2) if (~wins).any() else np.nan,
        profit_factor=round(gross_wins / gross_loss, 2) if gross_loss > 0 else np.nan,
        payoff=round(r[wins].mean() / abs(r[~wins].mean()), 2) if wins.any() and (~wins).any() else np.nan,
        avg_hold=round(tr["held_sessions"].mean(), 1),
        median_hold=round(tr["held_sessions"].median(), 1),
        pct_time=round((tr["exit_reason"].astype(str).str.contains("time")).mean() * 100, 2),
        pct_stop=round((tr["exit_reason"].astype(str).str.contains("stop")).mean() * 100, 2),
    )
