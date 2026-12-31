"""Audit legacy fills without claiming that v1 performance belongs to v2."""
from pathlib import Path
from datetime import date
import sys
import pandas as pd
import core
from run_final import portfolio_stats, period, CONFIGS
from register import experiment, file_hash, sources, BASE


def audit(folder, root, name):
    from kai.research.metrics import MetricInput, compute_performance
    paths = [folder/f"{name}_{suffix}" for suffix in
             ("equity.csv","holdings.parquet","trades.parquet")]
    p = core.Params(**CONFIGS[name])
    with experiment(root,"legacy_reconciliation",sources=sources(),
                    data={x.name:file_hash(x) for x in paths},
                    policy=dict(label=name,engine="legacy",viewed_oos=True),
                    fees=dict(buy=p.buy_cost,sell=p.sell_cost),params=CONFIGS[name],
                    windows=(date(2014,1,1),date(2021,12,31),date(2022,1,1),date(2026,12,31))) as out:
        nav = pd.read_csv(paths[0],index_col="date",parse_dates=True).equity
        h = pd.read_parquet(paths[1])
        candidates = pd.read_parquet(paths[2],columns=["net_ret"])
        h = h[~h.reason.str.endswith("end")]
        buy = h.entry_px*h.shares
        sell = h.exit_px*h.shares
        fees = buy*p.buy_cost+sell*p.sell_cost
        pnl = sell-buy-fees
        stats = compute_performance(MetricInput(
            tuple(nav.index.date),tuple(nav),None,(),tuple(pnl),tuple(fees),
            tuple(1. for _ in pnl),p.initial_capital))
        local = portfolio_stats(h,p)
        if (round(100*stats.win_rate,2)!=local["win_rate"] or
                round(100*stats.max_drawdown,2)!=core.perf_stats(nav)["max_dd"]):
            raise ValueError("independent validation mismatch")
        actual = period(nav,"2026-01-01","2026-12-31")
        out.update(legacy=name,candidate_rows=len(candidates),
                   original_candidate_win_pct=round(100*(candidates.net_ret>0).mean(),2),
                   closed=stats.closed_trades,winners=int((pnl>0).sum()),
                   closed_net_win_pct=local["win_rate"],
                   ytd_pct=round(100*(actual.iloc[-1]/actual.iloc[0]-1),2),
                   max_drawdown_pct=round(100*stats.max_drawdown,2))
        return out


if __name__ == "__main__":
    result = pd.DataFrame([audit(Path(sys.argv[1]),BASE/".research",n) for n in CONFIGS])
    print(result.to_string(index=False))
    result.to_csv(BASE/"results"/"legacy_reconciliation.csv",index=False)
