#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""查看 beta520 运行状态。"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

import config as cfg


def main() -> None:
    print("BASE", cfg.BASE)
    mp = cfg.STATE_DIR / "deploy_manifest.json"
    if mp.exists():
        m = json.loads(mp.read_text(encoding="utf-8"))
        print("deploy", m.get("commit"), m.get("deployed_at"), m.get("app"))
    else:
        print("deploy manifest: 无")
    sp = cfg.STATE_DIR / "state.json"
    print("state", sp.read_text(encoding="utf-8").strip() if sp.exists() else "无")
    secp = cfg.STATE_DIR / "security_report.json"
    if secp.exists():
        try:
            sec = json.loads(secp.read_text(encoding="utf-8"))
            print("security", sec.get("summary"), sec.get("checked_at"))
        except Exception:
            print("security report 解析失败")
    else:
        print("security: 尚无报告")
    lp = cfg.STATE_DIR / "ledger.csv"
    if lp.exists():
        df = pd.read_csv(lp)
        print("ledger rows", len(df), "open", int(df["status"].isin(["holding", "exit_pending"]).sum()),
              "closed", int((df["status"] == "closed").sum()))
        lp2 = cfg.STATE_DIR / "push_history.csv"
        if lp2.exists():
            ph = pd.read_csv(lp2)
            print("pushes", len(ph), "last", ph["push_date"].iloc[-1] if len(ph) else "")
    else:
        print("ledger: 无")


if __name__ == "__main__":
    main()
