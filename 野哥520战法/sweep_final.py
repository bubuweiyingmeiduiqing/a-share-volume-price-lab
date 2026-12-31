"""Final parameter grids: 3%/7% stabilization, death-cross exit, dev+vol score.

Outputs:
  results/sweep_devvol.csv      (slope x vol grid used by the heatmap)
  results/sweep_slope_fine.csv  (finer slope grid around the chosen -0.7%)
"""
from __future__ import annotations

import time
from dataclasses import replace

import pandas as pd

import core
from run_final import period

PERIODS = {
    "1415": ("2014-01-01", "2015-12-31"),
    "dev": ("2016-01-01", "2019-12-31"),
    "val": ("2020-01-01", "2021-12-31"),
    "lock": ("2022-01-01", "2025-12-31"),
    "fwd": ("2026-01-01", "2026-12-31"),
}


def main():
    panel = core.load_panel()
    market = core.load_market()
    dates = pd.DatetimeIndex(sorted(panel["date"].unique()))
    close_wide = panel.pivot(index="date", columns="code", values="close").sort_index().ffill()
    base = core.Params()
    fixed = dict(
        exit_on_ma5_turn=False, exit_pre_cross=False,
        stab_max_abs_ret=0.03, stab_max_range=0.07,
        require_market_above_ma20=True, market_ma_period=200,
        max_batch_signals=300, max_hold=40, n_slots=10,
        rank_by="score", score_w_slope=0.0,
    )

    def run(label, slope, vol):
        p = replace(base, **fixed, ma20_s3_min=slope, max_vol20=vol)
        tr, sig = core.generate_trades(panel, p, progress=False)
        tr, sig = core.apply_filters(tr, sig, market, p)
        eq, eqdf, hold = core.simulate_portfolio(tr, close_wide, dates, p)
        st = core.perf_stats(eq)
        row = dict(label=label, slope=slope, vol=vol, cagr=st["cagr"], sharpe=st["sharpe"],
                   mdd=st["max_dd"], n=len(tr), port=len(hold))
        for k, (a, b) in PERIODS.items():
            s = period(eq, a, b)
            pst = core.perf_stats(s)
            row[f"p_{k}_cagr"] = pst.get("cagr")
            row[f"p_{k}_sharpe"] = pst.get("sharpe")
        print(f"{label:18s} CAGR={st['cagr']:6.2f}% Sharpe={st['sharpe']:5.2f} "
              f"MDD={st['max_dd']:7.2f}%", flush=True)
        return row

    rows = []
    for slope in (-0.006, -0.008, -0.010, -0.012):
        for vol in (0.020, 0.025, 0.030, 0.035):
            rows.append(run(f"s{slope}_v{vol}", slope, vol))
    pd.DataFrame(rows).to_csv("results/sweep_devvol.csv", index=False)

    rows = []
    for slope in (-0.003, -0.004, -0.005, -0.006, -0.007, -0.008):
        for vol in (0.025, 0.030):
            rows.append(run(f"s{slope}_v{vol}", slope, vol))
    pd.DataFrame(rows).to_csv("results/sweep_slope_fine.csv", index=False)


if __name__ == "__main__":
    main()
