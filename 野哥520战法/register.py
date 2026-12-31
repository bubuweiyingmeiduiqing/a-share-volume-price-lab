"""KAI adapter for the historical research engine, never a paper performance claim."""
import os
import sys
from datetime import date
from dataclasses import asdict
from pathlib import Path
from functools import lru_cache

BASE = Path(__file__).resolve().parent
sys.path.insert(0,str(BASE.parent/"deploy"/"regular_paper"))
from research_registry import experiment, file_hash, digest


@lru_cache(maxsize=16)
def cached(path, size, ns):
    return file_hash(path)


def sources():
    return sorted(BASE.glob("*.py")) + [BASE.parent/"deploy"/"regular_paper"/"research_registry.py"]


def inputs():
    paths = list((BASE/"data").glob("index_*.csv"))
    panel = BASE/"data"/"panel_sina.parquet"
    paths.append(panel if panel.exists() else panel.with_name("panel.parquet"))
    return {p.name:cached(p,p.stat().st_size,p.stat().st_mtime_ns) for p in paths}


def trial(p, stage, extra=None):
    root = Path(os.environ.get("KAI_RUNS",BASE/".research"))
    return experiment(root,"520",sources=sources(),data={**inputs(),**(extra or {})},
                      policy=dict(model="research_fractional_v2",stage=stage,viewed_oos=True,
                                  price="sina_hfq",execution="next_tradable_open"),
                      fees=dict(buy=p.buy_cost,sell=p.sell_cost),params=asdict(p),
                      windows=(date(2014,1,1),date(2021,12,31),date(2022,1,1),date(2026,12,31)))
