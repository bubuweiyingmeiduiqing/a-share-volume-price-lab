"""Offline 520 daily-ledger replay. Uses the deployed scanner and ledger, never push."""
from pathlib import Path
import argparse
import json
import sys
from datetime import date

import pandas as pd
import config as cfg
import data
import ledger
import run_daily


def walk(panel, index, calendar, universes, days):
    book = pd.DataFrame(columns=ledger.LEDGER_COLS)
    if not days or calendar != sorted(set(calendar)):
        raise ValueError("invalid calendar")
    start = calendar.index(days[0])
    if days != calendar[start:start+len(days)] or len(calendar)<=start+len(days):
        raise ValueError("missing session or next trading day")
    for i, t in enumerate(days,start):
        pool = universes[t]
        if not pool or any(r["code"] not in panel for r in pool):
            raise ValueError("missing point-in-time universe")
        current = {k:df[df.date<=t].tail(cfg.PANEL_KEEP_ROWS).reset_index(drop=True)
                   for k,df in panel.items()}
        if any(not strategy_clean(current[r["code"]]) for r in pool):
            raise ValueError("invalid panel dates or OHLC")
        book, top, n, _, _, _, _, orders = run_daily.step(
            book,current,t,calendar,index,pool,calendar[i+1])
        closed = book[(book.status=="closed") & (book.executable==1)]
        yield dict(day=t,signals=n,top=len(top),orders=sorted(orders),
                   fills=int(((book.entry_date==t)&(book.executable==1)&
                              book.status.isin(["holding","exit_pending","closed"])).sum()),
                   closed=int((closed.exit_date==t).sum()),completed_total=len(closed),
                   net_win_rate=float((closed.ret_net>0).mean()) if len(closed) else None)


def strategy_clean(df):
    import strategy
    return strategy.is_clean(df)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("inputs",type=Path)
    parser.add_argument("runs",type=Path)
    args=parser.parse_args()
    base=Path(__file__).resolve().parent
    sys.path.insert(0,str(base.parent/"regular_paper"))
    from research_registry import experiment,file_hash
    names=["panel.csv.gz","index.csv","sessions.json","universes.json","spec.json"]
    spec=json.loads((args.inputs/"spec.json").read_text())
    params={k:getattr(cfg,k) for k in json.loads((base/"security_baseline.json").read_text())["params"]}
    with experiment(args.runs,"paper520",sources=sorted(base.glob("*.py")),
                    data={n:file_hash(args.inputs/n) for n in names},
                    policy={"model":"paper520-next-open-v2","viewed_oos":True,"prices":"sina_hfq"},
                    fees={"side":cfg.COST_SIDE},params=params,
                    windows=tuple(map(date.fromisoformat,spec["windows"]))) as result:
        panel=data.load_panel(args.inputs/"panel.csv.gz")
        idx=pd.read_csv(args.inputs/"index.csv",dtype={"date":str})
        calendar=json.loads((args.inputs/"sessions.json").read_text())
        pools=json.loads((args.inputs/"universes.json").read_text())
        days=[t for t in calendar if spec["start"]<=t<=spec["end"]]
        result["daily"]=list(walk(panel,idx,calendar,pools,days))
        print(json.dumps(result["daily"][-1]))


if __name__=="__main__":
    main()
