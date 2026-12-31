"""Replay a private daily snapshot and independently compare both paper books."""
from datetime import date
from pathlib import Path
import argparse
import json
import evidence as ev
from config import load_params
from research_registry import experiment


def verify(folder, snapshot, params, runs, windows):
    path = folder/(snapshot+".json.gz")
    if len(snapshot)!=64 or any(x not in "0123456789abcdef" for x in snapshot):
        raise ValueError("invalid identifier")
    entries = [json.loads(line) for line in (folder/"journal.jsonl").read_text().splitlines()]
    rows = {r["stage"]:r for r in entries if r["snapshot"]==snapshot}
    with experiment(runs,"paper_daily",sources=sorted(ev.BASE.glob("*.py")),
                    data={"snapshot":snapshot,"commit":rows["prepared"]["commit"]},
                    policy=ev.fingerprint(params),fees={k:v for k,v in params.values.items()
                      if k.startswith("portfolio.")},params=params.values,windows=windows) as out:
        replay = ev.replay(path,params)
        beta = replay.pop("beta")
        if ev.sha(ev.encode(beta))!=rows["beta_settled"]["beta_hash"]:
            raise ValueError("Beta mismatch")
        if ev.sha(ev.encode(replay))!=rows["regular_settled"]["regular_hash"]:
            raise ValueError("regular mismatch")
        out.update(regular=True,beta=True,date=beta["date"],counts=replay["counts"])
        return out


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder",type=Path)
    parser.add_argument("snapshot")
    parser.add_argument("runs",type=Path)
    parser.add_argument("--windows",type=date.fromisoformat,nargs=4,required=True)
    parser.add_argument("--profile")
    args=parser.parse_args()
    print(verify(args.folder,args.snapshot,load_params(profile=args.profile),args.runs,args.windows))
