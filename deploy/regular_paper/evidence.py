"""Private, content-addressed inputs for paper/replay. No pickle or credentials."""
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
from datetime import datetime, timezone

import pandas as pd

BASE = Path(__file__).resolve().parent


def clean(x):
    if isinstance(x, dict):
        return {str(k): clean(v) for k,v in x.items()}
    if isinstance(x, (tuple, list)):
        return [clean(v) for v in x]
    if isinstance(x, float) and not math.isfinite(x):
        return None
    if isinstance(x, (datetime, pd.Timestamp)):
        return x.isoformat()
    if hasattr(x,"item"):
        return clean(x.item())
    return x


def encode(x):
    return json.dumps(clean(x), ensure_ascii=False, sort_keys=True, allow_nan=False,
                      separators=(",",":")).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(params):
    files = {p.name: sha(p.read_bytes()) for p in BASE.glob("*.py")}
    return dict(code=sha(encode(files)), params=sha(encode(params.values)),
                config=sha(params.path.read_bytes()), profile=params.profile, model="auction-v2", beta="2.0", live_execution_allowed=False)


def frame(df):
    # Preserve column and row order and full float precision.
    return [list(df.columns), df.to_numpy(dtype=object).tolist()]


def inputs(market, params, regular, previous, regime, old_beta, calendar):
    if any(str(df.date.max()) > market.date for df in [market.index,*market.bars.values()]
           if len(df) and "date" in df):
        raise ValueError("future bar")
    return dict(identity=fingerprint(params), date=market.date, benchmark=market.benchmark,
                source=market.source, quarantine=sorted(market.quarantine), index=frame(market.index), meta=market.meta,
                bars=[[c,frame(d)] for c,d in market.bars.items()],
                industries=market.industries, industry_date=market.industry_date,
                calendar=calendar, regular=regular, previous=previous, regime=regime, beta=old_beta)


def freeze(root, payload):
    folder = Path(root) / "evidence"
    folder.mkdir(parents=True,exist_ok=True,mode=0o700)
    data = encode(payload)
    digest = sha(data)
    path = folder / (digest + ".json.gz")
    if path.exists():
        if gzip.decompress(path.read_bytes()) != data:
            raise ValueError("snapshot altered")
        return digest
    with tempfile.NamedTemporaryFile(dir=folder,delete=False) as f:
        f.write(gzip.compress(data,compresslevel=3,mtime=0))
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name,path)
    return digest


def load(path):
    path = Path(path)
    data = gzip.decompress(path.read_bytes())
    if path.name != sha(data)+".json.gz":
        raise ValueError("snapshot checksum mismatch")
    return json.loads(data)


def record(root, day, **fields):
    root = Path(root)
    deployed = root/"deploy_manifest.json"
    commit = json.loads(deployed.read_text())["commit"] if deployed.exists() else "local"
    row = dict(day=day,commit=commit,at=datetime.now(timezone.utc).isoformat(),**fields)
    folder = root/"evidence"
    folder.mkdir(parents=True,exist_ok=True,mode=0o700)
    with (folder/"journal.jsonl").open("ab") as stream:
        stream.write(encode(row)+b"\n")
        stream.flush()
        os.fsync(stream.fileno())


def counts(acct, plan, fills, date):
    import portfolio
    closed = portfolio.closed_trades(acct)
    return dict(signals=len(plan.get("candidates",[])), next_orders=len(plan["orders"]),
                buys=sum(e["action"]=="买入" for e in fills),
                sell_fills=sum(x["date"]==date for x in acct["trades"]),
                round_trips=sum(x["date"]==date for x in closed),
                completed_total=len(closed),
                net_win_rate=sum(t["pnl"]>0 for t in closed)/len(closed) if closed else None)


def replay(path, params):
    """Independent process only. No push, data fetch, runtime state or order entry."""
    import data as dm
    import beta
    from run_daily import regular_step
    v = load(path)
    if v["identity"] != fingerprint(params):
        raise ValueError("different code, execution model or parameters")
    def df(pair):
        return pd.DataFrame(pair[1],columns=pair[0])
    m = dm.MarketData(v["date"],v["benchmark"],df(v["index"]),
                      {c:df(d) for c,d in v["bars"]},v["meta"],"frozen",
                      v["industry_date"],v["industries"])
    previous_calendar = dm._CAL
    try:
        dm._CAL = v["calendar"]
        import copy
        quotes = copy.copy(m)
        quotes.bars = {**m.bars, **{c:df(d) for c,d in v["extra"].items()}}
        account = v["regular"]
        reg, res, fills, events, marks, plan, nxt = regular_step(
            m, params, account,v["previous"],v["regime"],quotes)
        result = dict(account=account, plan=plan, regime=reg,
                      counts=counts(account,plan,fills,m.date))
        if v["beta_ready"]:
            result["beta"] = beta.step(v["beta"],m,res,params,nxt,v["board"],quotes)
        return result
    finally:
        dm._CAL = previous_calendar
