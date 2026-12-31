# -*- coding: utf-8 -*-
"""离线自检：不联网，只用 selftest_fixture.csv。"""
from __future__ import annotations

import pandas as pd

import ledger
import review
import security
import strategy


def main() -> None:
    import unittest
    from test_p0_520 import Paper520Tests
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Paper520Tests)
    if not unittest.TextTestRunner().run(suite).wasSuccessful():
        raise SystemExit(1)
    df = pd.read_csv("selftest_fixture.csv")
    f = strategy.features(df, "2026-08-18")
    assert f is not None, "fixture features is None"
    assert f["signal"] is True, f["signal"]
    assert abs(f["dev"] - 0.015834) < 1e-5, f["dev"]
    assert abs(f["score"] - 69.4) < 0.11, f["score"]
    assert abs(f["vol20"] - 0.009138) < 1e-5, f["vol20"]

    assert strategy.board_limit("600000") == 0.10
    assert strategy.board_limit("300001") == 0.20
    assert strategy.board_limit("688001") == 0.20
    assert strategy.board_limit("920001") == 0.30
    assert strategy.board_limit("600000", "ST测试") == 0.05

    sigs = [
        dict(code="600000", name="A", score=60, dev=0.02),
        dict(code="300001", name="B", score=75, dev=0.01),
        dict(code="000001", name="C", score=70, dev=0.015),
    ]
    top, n, batch, ok = strategy.select(sigs, market_ok=True)
    assert n == 3 and batch is False and ok is True
    assert [x["code"] for x in top] == ["300001", "000001", "600000"]
    top2, _, _, ok2 = strategy.select(sigs, market_ok=False)
    assert len(top2) == 3 and ok2 is False
    _, _, batch3, ok3 = strategy.select(sigs, market_ok=True, batch_limit=2)
    assert batch3 is True and ok3 is False

    rows = ledger.pick_rows(top, "2026-08-18", "2026-08-19", {"300001"})
    led = ledger.append_picks(pd.DataFrame(columns=ledger.LEDGER_COLS), rows)
    assert len(led) == 3 and int(led["executable"].sum()) == 1
    # 给一笔已平仓 + 一笔观察补上收益，用于测试 5 日统计
    led.loc[0, "entry_px"] = 10.0
    led.loc[0, "status"] = "closed"
    led.loc[0, "ret_to_date_net"] = 0.03
    led.loc[0, "ret5_net"] = 0.02
    led.loc[0, "ret_net"] = 0.03
    led.loc[0, "held_sessions"] = 12
    led.loc[1, "entry_px"] = 20.0
    led.loc[1, "status"] = "shadow"
    led.loc[1, "ret_to_date_net"] = -0.02
    led.loc[1, "ret5_net"] = -0.01

    ph = pd.DataFrame([
        dict(push_date="2026-08-18", market_ok=True, in_bear=False, batch_day=False,
             n_signals=3, n_top=3, n_executable=1),
        dict(push_date="2026-08-19", market_ok=True, in_bear=False, batch_day=False,
             n_signals=3, n_top=3, n_executable=1),
        dict(push_date="2026-08-20", market_ok=False, in_bear=True, batch_day=False,
             n_signals=2, n_top=2, n_executable=0),
        dict(push_date="2026-08-21", market_ok=True, in_bear=False, batch_day=True,
             n_signals=400, n_top=3, n_executable=0),
        dict(push_date="2026-08-22", market_ok=True, in_bear=False, batch_day=False,
             n_signals=3, n_top=3, n_executable=1),
    ])
    text = review.build_review(led, ph, block_n=5)
    assert "5日统计" in text
    assert "净收益为正占比" in text
    assert "模拟委托 1 笔，已成交 1 笔" in text
    assert "已平仓 1 笔，胜率 **100.0%**" in text

    baseline, err = security.load_baseline()
    assert baseline is not None, err
    assert security.check_config_values(baseline["params"]) == []
    bad = dict(baseline["params"])
    bad["HARD_STOP"] = 0.08
    assert security.check_config_values(bad), "配置基线偏差未被检测"
    print("[selftest] OK")


if __name__ == "__main__":
    main()
