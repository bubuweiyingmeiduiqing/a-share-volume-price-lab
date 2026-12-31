"""Final runs for the 520 report.

Produces trades/equity/holdings for the article-rule base, the optimized
variant, and benchmarks; writes summary tables to results/.
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd

import core

# ---- final optimized config (filled after the clean-data sweep) ----
OPT = dict(
    exit_on_ma5_turn=False,
    exit_pre_cross=False,
    stab_max_abs_ret=0.03,
    stab_max_range=0.07,
    ma20_s3_min=-0.007,
    max_vol20=0.025,
    require_market_above_ma20=True,
    market_ma_period=200,
    max_batch_signals=300,
    max_hold=40,
    n_slots=10,
    rank_by="score",
    score_w_slope=0.0,
)

CONFIGS = {
    "base": {},
    "death": dict(exit_on_ma5_turn=False, exit_pre_cross=False),
    "strict": dict(exit_on_ma5_turn=False, exit_pre_cross=False,
                   stab_max_abs_ret=0.02, stab_max_range=0.05),
    "optim": OPT,
}

PERIODS = {
    "2014-15": ("2014-01-01", "2015-12-31"),
    "dev16-19": ("2016-01-01", "2019-12-31"),
    "val20-21": ("2020-01-01", "2021-12-31"),
    "locked22-25": ("2022-01-01", "2025-12-31"),
    "fwd26": ("2026-01-01", "2026-12-31"),
    "2016-26": ("2016-01-01", "2026-12-31"),
    "full": ("2014-01-01", "2026-12-31"),
}


def period(eq, a, b):
    # The first return of a window belongs to the window.
    window = eq[(eq.index >= a) & (eq.index <= b)]
    return pd.concat([eq[eq.index < a].tail(1), window]) if len(window) else window


def portfolio_stats(hold, p):
    if hold.empty:
        return {"n_trades": 0, "win_rate": None}
    fills = hold.rename(columns={"reason":"exit_reason"}).copy()
    fills["net_ret"] = fills.exit_px*(1-p.sell_cost)/(fills.entry_px*(1+p.buy_cost))-1
    fills["held_sessions"] = (pd.to_datetime(fills.exit_date) -
                              pd.to_datetime(fills.entry_date)).dt.days
    stats = core.trade_stats(fills)
    if not stats.get("n_trades"):
        return {"n_trades": 0, "win_rate": None}
    stats["avg_calendar_days"] = stats.pop("avg_hold")
    stats["median_calendar_days"] = stats.pop("median_hold")
    return stats


def period_stats(eq):
    out = {}
    for name, (a, b) in PERIODS.items():
        s = period(eq, a, b)
        if len(s) < 5:
            continue
        st = core.perf_stats(s)
        out[name] = st
    return out


def main():
    panel = core.load_panel()
    market = core.load_market()
    dates = pd.DatetimeIndex(sorted(panel["date"].unique()))
    close_wide = panel.pivot(index="date", columns="code", values="close").sort_index().ffill()
    print("panel", panel.shape, "dates", dates[0].date(), dates[-1].date(), flush=True)

    base = core.Params()
    summary, period_rows, yearly_rows = [], [], []
    for name, ov in CONFIGS.items():
        p = replace(base, **ov)
        tr, sig = core.generate_trades(panel, p, progress=False)
        raw_signals = len(sig)
        tr, sig = core.apply_filters(tr, sig, market, p)
        eq, eqdf, hold = core.simulate_portfolio(tr, close_wide, dates, p)
        tr.to_parquet(f"results/{name}_trades.parquet", index=False)
        eqdf.to_csv(f"results/{name}_equity.csv")
        hold.to_parquet(f"results/{name}_holdings.parquet", index=False)
        st = core.perf_stats(eq, label=name)
        st.update({"candidate_"+k:v for k,v in core.trade_stats(tr).items() if k!="label"})
        st.update({"portfolio_"+k:v for k,v in portfolio_stats(hold,p).items() if k!="label"})
        st.update(raw_signals=raw_signals, eligible_entries=len(tr),
                  filled_buys=len(hold)+int(eqdf.n_pos.iloc[-1]),
                  open_positions=int(eqdf.n_pos.iloc[-1]), closed_positions=len(hold),
                  avg_positions=round(eqdf.n_pos.mean(),2),
                  exposure=round(float((eqdf.market_value/eq).mean()),6),
                  engine="research_fractional_v2")
        summary.append(st)
        for pname, pst in period_stats(eq).items():
            period_rows.append(dict(config=name, period=pname, **pst))
        yr = eq.groupby(eq.index.year).last()
        yr = yr / yr.shift(1, fill_value=p.initial_capital) - 1
        yr.index = pd.to_datetime(yr.index.astype(str))
        yr = yr[yr.index.year >= 2014]
        for d, v in yr.items():
            yearly_rows.append(dict(config=name, year=d.year, ret=round(float(v) * 100, 2)))
        print(name, st, flush=True)
        if name == "optim":
            # cost sensitivity (trades are cost-independent)
            cost_rows = []
            for side in (0.0005, 0.0015, 0.003, 0.005):
                p2 = replace(p, buy_cost=side, sell_cost=side)
                e2, _, h2 = core.simulate_portfolio(tr, close_wide, dates, p2)
                s2 = core.perf_stats(e2)
                cost_rows.append(dict(config=name, roundtrip=side * 2 * 100, cagr=s2["cagr"],
                                      sharpe=s2["sharpe"], max_dd=s2["max_dd"], n=len(h2)))
            pd.DataFrame(cost_rows).to_csv("results/cost_sensitivity.csv", index=False)

    pd.DataFrame(summary).to_csv("results/summary.csv", index=False)
    pd.DataFrame(period_rows).to_csv("results/period_stats.csv", index=False)
    pd.DataFrame(yearly_rows).to_csv("results/yearly_returns.csv", index=False)

    # benchmarks (clean data)
    csi = market.set_index("date")["close"].reindex(dates).ffill()
    ew_ret = panel.groupby("date")["ret"].mean().reindex(dates).fillna(0.0)
    ew = (1 + ew_ret).cumprod()
    pd.DataFrame({"date": dates, "csi300": csi.values, "ew_allA": ew.values}).to_csv(
        "results/benchmarks.csv", index=False)
    bench = []
    for label, s in (("CSI300", csi), ("EW_allA", ew)):
        for pname, (a, b) in PERIODS.items():
            ss = period(s, a, b)
            if len(ss) > 5:
                bench.append(dict(benchmark=label, period=pname, **core.perf_stats(ss)))
    pd.DataFrame(bench).to_csv("results/benchmark_stats.csv", index=False)


if __name__ == "__main__":
    main()
