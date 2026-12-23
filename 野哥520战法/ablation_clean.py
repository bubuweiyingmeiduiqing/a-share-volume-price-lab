"""Leave-one-out ablation of the final optimized config (clean panel)."""
from __future__ import annotations

from dataclasses import replace

import pandas as pd

import core
from run_final import OPT

FINAL = dict(OPT)


def main():
    panel = core.load_panel()
    market = core.load_market()
    dates = pd.DatetimeIndex(sorted(panel["date"].unique()))
    close_wide = panel.pivot(index="date", columns="code", values="close").sort_index().ffill()
    base = core.Params()
    rows = []

    def run(label, **ov):
        p = replace(base, **{**FINAL, **ov})
        tr, sig = core.generate_trades(panel, p, progress=False)
        tr, sig = core.apply_filters(tr, sig, market, p)
        eq, eqdf, hold = core.simulate_portfolio(tr, close_wide, dates, p)
        st = core.perf_stats(eq)
        ts = core.trade_stats(tr)
        rows.append(dict(label=label, n=len(tr), port=len(hold), cagr=st["cagr"],
                         sharpe=st["sharpe"], mdd=st["max_dd"], vol=st["vol"],
                         avg_ret=ts.get("avg_ret"), win=ts.get("win_rate"),
                         avg_hold=ts.get("avg_hold")))
        print(f"{label:22s} n={len(tr):6d} CAGR={st['cagr']:6.2f}% Sharpe={st['sharpe']:5.2f} "
              f"MDD={st['max_dd']:7.2f}%", flush=True)

    run("optimized")
    run("no_vol_cap", max_vol20=None)
    run("no_market_filter", require_market_above_ma20=False)
    run("no_batch_filter", max_batch_signals=None)
    run("no_slope_floor", ma20_s3_min=None)
    run("no_stab_filter", stab_max_abs_ret=0.10, stab_max_range=0.20)
    run("ma5_turn_exit", exit_on_ma5_turn=True, exit_pre_cross=True)
    run("hold60", max_hold=60)
    run("hold30", max_hold=30)
    run("vol30", max_vol20=0.030)
    run("vol20", max_vol20=0.020)
    run("rank_dev", rank_by="dev")
    run("rank_random", rank_by="random")
    run("score_full_slope", score_w_slope=15.0)
    run("score_no_vol", score_w_vol=0.0)
    pd.DataFrame(rows).to_csv("results/ablation_clean.csv", index=False)


if __name__ == "__main__":
    main()
