"""Validate the implementation against the article's reported trades.

Uses the clean panel (Sina hfq) and the article's base rules (MA5-turn exit,
40-day time stop, 7% hard stop).  Writes results/case_validation.csv and
prints a compact table.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import core

CASES = [
    # code, name, signal, entry, exit, days, net return in the article, note
    ("688500", "慧辰股份", "2025-06-05", "2025-06-06", "2025-08-01", 40, +1.52, "40-day time stop (exit at close)"),
    ("688011", "新光光电", "2025-07-16", "2025-07-17", "2025-08-12", 18, +1.02, "MA5 turn after cross"),
    ("601208", "东材科技", "2025-06-20", "2025-06-23", "2025-08-05", 31, +0.82, "MA5 turn after cross"),
    ("002074", "国轩高科", "2025-08-08", "2025-08-11", "2025-09-17", 27, +0.56, "MA5 turn after cross"),
    ("000988", "华工科技", "2026-02-12", "2026-02-13", "2026-03-17", 16, +0.55, "MA5 turn after cross"),
    ("605499", "东鹏饮料", "2026-12-03", "2026-12-04", "2026-12-18", 10, +0.0735, "MA5 turn after cross"),
    ("601888", "中国中免", "2026-12-03", "2026-12-04", "2026-12-18", 10, +0.0365, "MA5 turn after cross"),
    ("688658", "悦康药业", "2026-12-14", "2026-12-15", "2026-12-18", 3, +0.0371, "no cross; MA5 turned back down"),
    ("002015", "协鑫能科", "2026-12-11", "2026-12-14", "2026-12-16", 2, -0.166, "7% hard stop"),
    ("002362", "汉王科技", "2026-12-11", "2026-12-14", "2026-12-16", 2, -0.106, "7% hard stop"),
]


def main() -> None:
    panel = core.load_panel()
    p = core.Params()  # base / article rules
    tr, sig = core.generate_trades(panel, p, progress=False)
    out = []
    for code, name, sig_d, ent_d, ex_d, days, doc_ret, note in CASES:
        t = tr[(tr["code"] == code) & (tr["signal_date"] == sig_d)]
        if len(t) == 0:
            # nearest signal within 5 sessions, if any
            all_t = tr[tr["code"] == code].copy()
            if len(all_t):
                all_t["gap"] = (pd.to_datetime(all_t["signal_date"]) - pd.to_datetime(sig_d)).abs().dt.days
                t = all_t.nsmallest(1, "gap")
                t = t[t["gap"] <= 10]
        if len(t):
            r = t.iloc[0]
            out.append(dict(
                code=code, name=name, doc_signal=sig_d, doc_entry=ent_d, doc_exit=ex_d,
                doc_days=days, doc_net_ret=round(doc_ret * 100, 2),
                our_signal=r["signal_date"], our_entry=r["entry_date"], our_exit=r["exit_date"],
                our_days=int(r["held_sessions"]), our_gross=round(r["gross_ret"] * 100, 2),
                our_net=round(r["net_ret"] * 100, 2), our_reason=r["exit_reason"],
                entry_px=round(float(r["entry_px"]), 2), exit_px=round(float(r["exit_px"]), 2),
                note=note,
            ))
        else:
            out.append(dict(code=code, name=name, doc_signal=sig_d, doc_entry=ent_d, doc_exit=ex_d,
                            doc_days=days, doc_net_ret=round(doc_ret * 100, 2),
                            our_signal="NOT FOUND", note=note))
    v = pd.DataFrame(out)

    # 陆家嘴: golden cross 2026-07-14, death cross 2026-08-28
    df = panel[panel["code"] == "600663"].sort_values("session").copy()
    df["cross"] = (df["ma5"] > df["ma20"]) & (df["ma5"].shift(1) <= df["ma20"].shift(1))
    df["death"] = (df["ma5"] < df["ma20"]) & (df["ma5"].shift(1) >= df["ma20"].shift(1))
    gc = df[df["cross"] & (df["date"] >= "2026-06-01") & (df["date"] <= "2026-08-15")].tail(1)
    dc = df[df["death"] & (df["date"] >= "2026-08-15") & (df["date"] <= "2026-09-30")].tail(1)
    if len(gc) and len(dc):
        gc_date = str(gc["date"].iloc[0].date())
        dc_date = str(dc["date"].iloc[0].date())
        ret = dc["close"].iloc[0] / gc["close"].iloc[0] - 1
        ljz = dict(code="600663", name="陆家嘴", doc_signal="golden cross 2026-07-14",
                   doc_entry="-", doc_exit="death cross 2026-08-28", doc_days="-",
                   doc_net_ret=37.5, our_signal=f"golden cross {gc_date}",
                   our_entry="-", our_exit=f"death cross {dc_date}",
                   our_days="-", our_net=round(ret * 100, 2),
                   our_reason="cross-to-cross close", note="article headline example")
        v = pd.concat([v, pd.DataFrame([ljz])], ignore_index=True)

    v.to_csv("results/case_validation.csv", index=False)
    print(v.to_string(index=False))


if __name__ == "__main__":
    main()
