"""Reproducible robustness tables for the final optimized 520 strategy."""
from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd
from scipy import stats

import core
from run_final import OPT

PERIODS = {
    "2016-23": ("2016-01-01", "2023-12-31"),
    "2016-26": ("2016-01-01", "2026-12-31"),
    "2024-26": ("2024-01-01", "2026-12-31"),
}


def pstats(eq, periods=None):
    periods = periods or {
        "2014-15": ("2014-01-01", "2015-12-31"),
        "dev16-19": ("2016-01-01", "2019-12-31"),
        "val20-21": ("2020-01-01", "2021-12-31"),
        "locked22-25": ("2022-01-01", "2025-12-31"),
        "fwd26": ("2026-01-01", "2026-12-31"),
        "2016-26": ("2016-01-01", "2026-12-31"),
        "full": ("2014-01-01", "2026-12-31"),
    }
    out = {}
    for name, (a, b) in periods.items():
        s = eq[(eq.index >= a) & (eq.index <= b)]
        out[name] = core.perf_stats(s) if len(s) > 5 else {}
    return out


def main():
    panel = core.load_panel()
    market = core.load_market()
    dates = pd.DatetimeIndex(sorted(panel["date"].unique()))
    close_wide = panel.pivot(index="date", columns="code", values="close").sort_index().ffill()
    p = replace(core.Params(), **OPT)
    tr_raw, sig_raw = core.generate_trades(panel, p, progress=False)
    tr, sig = core.apply_filters(tr_raw, sig_raw, market, p)
    eq, eqdf, hold = core.simulate_portfolio(tr, close_wide, dates, p)
    hold["pnl_approx"] = hold["shares"] * (hold["exit_px"] - hold["entry_px"])

    # ---- tail sensitivity ----
    tail = []
    tot = hold["pnl_approx"].sum()
    tail.append(("top10_holdings_pnl_share_pct", round(hold.nlargest(10, "pnl_approx")["pnl_approx"].sum() / tot * 100, 1)))
    tail.append(("top1pct_holdings_pnl_share_pct", round(hold.nlargest(max(1, int(len(hold) * 0.01)), "pnl_approx")["pnl_approx"].sum() / tot * 100, 1)))
    tail.append(("trade_mean_pct", round(tr["net_ret"].mean() * 100, 3)))
    tail.append(("trade_mean_excl_top1pct_pct", round(tr["net_ret"][tr["net_ret"] < tr["net_ret"].quantile(0.99)].mean() * 100, 3)))
    tail.append(("trade_mean_excl_top5pct_pct", round(tr["net_ret"][tr["net_ret"] < tr["net_ret"].quantile(0.95)].mean() * 100, 3)))
    key = set(zip(hold.nlargest(10, "pnl_approx")["code"], hold.nlargest(10, "pnl_approx")["entry_date"]))
    tr_ex10 = tr[~tr.set_index(["code", "entry_date"]).index.isin(key)]
    e10, _, _ = core.simulate_portfolio(tr_ex10, close_wide, dates, p)
    s10 = core.perf_stats(e10)
    tail.append(("exclude_top10_holdings_cagr", s10["cagr"]))
    tail.append(("exclude_top10_holdings_sharpe", s10["sharpe"]))
    tail.append(("exclude_top10_holdings_mdd", s10["max_dd"]))
    tr_ex1 = tr[tr["net_ret"] < tr["net_ret"].quantile(0.99)]
    e1, _, _ = core.simulate_portfolio(tr_ex1, close_wide, dates, p)
    s1 = core.perf_stats(e1)
    tail.append(("exclude_top1pct_signals_cagr", s1["cagr"]))
    tail.append(("exclude_top1pct_signals_sharpe", s1["sharpe"]))
    tail.append(("exclude_top1pct_signals_mdd", s1["max_dd"]))
    tr_cap = tr.copy()
    tr_cap["exit_px"] = np.minimum(tr_cap["exit_px"], tr_cap["entry_px"] * 1.5)
    ec, _, _ = core.simulate_portfolio(tr_cap, close_wide, dates, p)
    sc = core.perf_stats(ec)
    tail.append(("cap_50pct_cagr", sc["cagr"]))
    tail.append(("cap_50pct_sharpe", sc["sharpe"]))
    tail.append(("cap_50pct_mdd", sc["max_dd"]))
    pd.DataFrame(tail, columns=["metric", "value"]).to_csv("results/tail_sensitivity.csv", index=False)

    # ---- market regime robustness ----
    def load_idx(fname):
        idx = pd.read_csv("data/" + fname)
        idx["date"] = pd.to_datetime(idx["date"])
        idx = idx.sort_values("date").reset_index(drop=True)
        idx["mkt_ma20"] = idx["close"].rolling(20).mean()
        idx["mkt_above_ma20"] = idx["close"] > idx["mkt_ma20"]
        for per in (20, 60, 120, 200):
            idx[f"mkt_above_ma{per}"] = idx["close"] > idx["close"].rolling(per).mean()
        idx["mkt_ret"] = idx["close"].pct_change()
        return idx

    regime_rows = []
    for fname, label in [("index_sh000300.csv", "CSI300"), ("index_sh000001.csv", "SSE"),
                         ("index_sz399001.csv", "SZCI"), ("index_sh000852.csv", "CSI1000")]:
        m2 = load_idx(fname)
        t2, s2 = core.apply_filters(tr_raw, sig_raw, m2, p)
        e2, _, _ = core.simulate_portfolio(t2, close_wide, dates, p)
        st = core.perf_stats(e2)
        regime_rows.append(dict(index=label, ma=200, cagr=st["cagr"], sharpe=st["sharpe"], max_dd=st["max_dd"]))
    for per in (20, 60, 120, 200):
        p2 = replace(p, market_ma_period=per)
        t2, s2 = core.apply_filters(tr_raw, sig_raw, market, p2)
        e2, _, _ = core.simulate_portfolio(t2, close_wide, dates, p2)
        st = core.perf_stats(e2)
        regime_rows.append(dict(index="CSI300", ma=per, cagr=st["cagr"], sharpe=st["sharpe"], max_dd=st["max_dd"]))
    pd.DataFrame(regime_rows).to_csv("results/market_regime_robustness.csv", index=False)

    # ---- timing benchmarks + beta/alpha ----
    m = market.set_index("date").reindex(dates).ffill()
    regime = (m["close"] > m["close"].rolling(200).mean()).shift(1).fillna(False)
    csi_ret = m["close"].pct_change()
    ew_ret = panel.groupby("date")["ret"].mean().reindex(dates).fillna(0)

    def timing(ret):
        rr = ret * regime.astype(float)
        switch = regime.ne(regime.shift(1)).fillna(False)
        rr = rr - switch * 0.0015
        return (1 + rr.fillna(0)).cumprod()

    tim = {
        "CSI300_buy_hold": (1 + csi_ret.fillna(0)).cumprod(),
        "CSI300_MA200_timing": timing(csi_ret),
        "EW_allA_MA200_timing": timing(ew_ret),
    }
    rows = []
    for name, s in tim.items():
        for pname, (a, b) in PERIODS.items():
            ss = s[(s.index >= a) & (s.index <= b)]
            rows.append(dict(benchmark=name, period=pname, **core.perf_stats(ss)))
    pd.DataFrame(rows).to_csv("results/timing_benchmarks.csv", index=False)

    r = eq.pct_change()
    ba = []
    for name, s in tim.items():
        br = s.pct_change()
        df = pd.DataFrame({"r": r, "b": br}).dropna()
        for pname, (a, b) in PERIODS.items():
            d = df[(df.index >= a) & (df.index <= b)]
            beta = np.cov(d["r"], d["b"])[0, 1] / d["b"].var()
            alpha = (d["r"].mean() - beta * d["b"].mean()) * 252
            ba.append(dict(benchmark=name, period=pname, beta=round(beta, 2),
                           alpha_ann=round(alpha * 100, 1), corr=round(d["r"].corr(d["b"]), 2)))
    pd.DataFrame(ba).to_csv("results/beta_alpha.csv", index=False)

    # ---- bias / capacity / weight robustness ----
    rob = []

    def run(label, **ov):
        p2 = replace(core.Params(), **{**OPT, **ov})
        t2, s2 = core.generate_trades(panel, p2, progress=False)
        t2, s2 = core.apply_filters(t2, s2, market, p2)
        e2, _, h2 = core.simulate_portfolio(t2, close_wide, dates, p2)
        st = core.perf_stats(e2)
        rob.append(dict(label=label, cagr=st["cagr"], sharpe=st["sharpe"], max_dd=st["max_dd"], n=len(t2)))

    run("base_optimized")
    run("exST", exclude_st_current=True)
    run("exBSE", exclude_bse=True)
    run("amt10m", min_amount20=10e6)
    run("amt20m", min_amount20=20e6)
    run("amt50m", min_amount20=50e6)
    run("n5", n_slots=5)
    run("n15", n_slots=15)
    run("n20", n_slots=20)
    run("wdev10", score_w_dev=10)
    run("wdev40", score_w_dev=40)
    run("wvol05", score_w_vol=0.5)
    run("wvol2", score_w_vol=2.0)
    pd.DataFrame(rob).to_csv("results/robustness.csv", index=False)

    # ---- statistics ----
    stats_rows = []
    for pname, (a, b) in {"full": ("2014-01-01", "2026-12-31"), "2016-26": ("2016-01-01", "2026-12-31"),
                          "2016-23": ("2016-01-01", "2023-12-31"), "2024-26": ("2024-01-01", "2026-12-31")}.items():
        s = r[(r.index >= a) & (r.index <= b)].dropna()
        t = s.mean() / s.std() * np.sqrt(len(s))
        pv = 2 * stats.t.sf(abs(t), df=len(s) - 1)
        st = core.perf_stats(eq[(eq.index >= a) & (eq.index <= b)])
        stats_rows.append(dict(period=pname, n_days=len(s), cagr=st["cagr"], sharpe=st["sharpe"],
                               max_dd=st["max_dd"], t_stat=round(t, 2), p_value=pv))
    pd.DataFrame(stats_rows).to_csv("results/statistics.csv", index=False)

    # ---- P&L by entry year + top holdings ----
    hold["year"] = pd.to_datetime(hold["entry_date"]).dt.year
    hold.groupby("year")["pnl_approx"].sum().rename("pnl").to_csv("results/pnl_by_year.csv")
    hold.nlargest(10, "pnl_approx")[["entry_date", "exit_date", "code", "entry_px", "exit_px", "shares", "pnl_approx"]].to_csv(
        "results/top_holdings.csv", index=False)


if __name__ == "__main__":
    main()
