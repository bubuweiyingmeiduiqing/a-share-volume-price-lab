"""Focused grid on the clean (Sina hfq) panel.

Outputs results/sweep_clean.csv with full-period and sub-period metrics.
"""
from __future__ import annotations

import time
from dataclasses import replace

import numpy as np
import pandas as pd

import core
from run_final import period

PERIODS = {
    "14-15": ("2014-01-01", "2015-12-31"),
    "dev16-19": ("2016-01-01", "2019-12-31"),
    "val20-21": ("2020-01-01", "2021-12-31"),
    "lock22-25": ("2022-01-01", "2025-12-31"),
    "fwd26": ("2026-01-01", "2026-12-31"),
    "2016-26": ("2016-01-01", "2026-12-31"),
}


def period_stats(eq):
    out = {}
    for name, (a, b) in PERIODS.items():
        s = period(eq, a, b)
        st = core.perf_stats(s)
        out[name] = (st.get("cagr"), st.get("sharpe"), st.get("max_dd"))
    return out


def main():
    panel = core.load_panel()
    market = core.load_market()
    dates = pd.DatetimeIndex(sorted(panel["date"].unique()))
    close_wide = panel.pivot(index="date", columns="code", values="close").sort_index().ffill()
    base = core.Params()
    D = dict(exit_on_ma5_turn=False, exit_pre_cross=False)
    S = dict(stab_max_abs_ret=0.02, stab_max_range=0.05)
    rows = []

    def run(label, **ov):
        p = replace(base, **ov)
        t0 = time.time()
        tr, sig = core.generate_trades(panel, p, progress=False)
        tr, sig = core.apply_filters(tr, sig, market, p)
        eq, eqdf, hold = core.simulate_portfolio(tr, close_wide, dates, p)
        st = core.perf_stats(eq)
        ts = core.trade_stats(tr)
        ps = period_stats(eq)
        row = dict(label=label, n=len(tr), port=len(hold), cagr=st["cagr"], sharpe=st["sharpe"],
                   mdd=st["max_dd"], vol=st["vol"], exp=round(eqdf.n_pos.mean(), 1),
                   avg_ret=ts.get("avg_ret"), win=ts.get("win_rate"), avg_hold=ts.get("avg_hold"))
        for k, v in ps.items():
            row[f"{k}_cagr"], row[f"{k}_sharpe"], row[f"{k}_mdd"] = v
        rows.append(row)
        print(f"{label:26s} n={len(tr):6d} CAGR={st['cagr']:6.2f}% Sharpe={st['sharpe']:5.2f} "
              f"MDD={st['max_dd']:7.2f}% | "
              + " ".join(f"{k}:{v[0]:.1f}/{v[1]:.2f}" for k, v in ps.items() if k != "2016-26")
              + f" t={time.time()-t0:.0f}s", flush=True)

    run("base", **{})
    run("death", **D)
    run("death_strict_h40", **D, **S, max_hold=40)
    run("death_strict_h60", **D, **S, max_hold=60)
    run("old_opt", **D, **S, ma20_s3_min=-0.008, max_vol20=0.022,
        require_market_above_ma20=True, market_ma_period=200, max_batch_signals=300, max_hold=40)
    # grid: slope floor x volatility cap
    for slope in (-0.006, -0.008, -0.010, -0.012):
        for vol in (0.020, 0.025, 0.030, 0.035):
            run(f"slope{slope}_vol{vol}", **D, **S, ma20_s3_min=slope, max_vol20=vol,
                require_market_above_ma20=True, market_ma_period=200,
                max_batch_signals=300, max_hold=40)
    pd.DataFrame(rows).to_csv("results/sweep_clean.csv", index=False)


if __name__ == "__main__":
    main()
