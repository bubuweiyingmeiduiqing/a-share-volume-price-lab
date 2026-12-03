# -*- coding: utf-8 -*-
"""
workbench 部署自检（deploy_vps.sh 硬门槛）。

VPS 上无 pytest，故本自检用纯 Python assert 做核心逻辑冒烟验证，
覆盖 12 个功能点的关键 AC 点。任何一条失败即退出非 0，阻止部署。

用法：python3 selftest.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np
import pandas as pd

from wb import indicators as ind
from wb.sentiment_gate import sentiment_temperature
from wb.breadth import breadth_current
from wb.performance import performance_stats
from wb.prediction import build_prediction
from wb.valuation import valuation_signal
from wb.ai import check_number_consistency

PASS = 0
FAIL = 0


def check(name, cond):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  ✗ FAIL: {name}")


def make_daily(prices, volumes=None):
    prices = np.asarray(prices, dtype=float)
    n = len(prices)
    if volumes is None:
        volumes = np.full(n, 10000.0)
    open_ = np.empty(n)
    open_[0] = prices[0]
    open_[1:] = prices[:-1]
    high = np.maximum(open_, prices) * 1.01
    low = np.minimum(open_, prices) * 0.99
    pct = np.zeros(n)
    pct[1:] = (prices[1:] / prices[:-1] - 1) * 100
    df = pd.DataFrame({"date": pd.date_range("2026-01-01", periods=n, freq="D").strftime("%Y-%m-%d"),
                       "open": open_, "high": high, "low": low, "close": prices,
                       "volume": volumes, "amount": volumes * prices, "pct": pct})
    df.attrs["code"] = "000657"
    return df


def main():
    print("workbench 自检开始 ...")

    # ---- 指标层 ----
    df = make_daily(np.linspace(10, 20, 150))
    hb = ind.huangbai_last(df)
    check("黄白线计算", hb["close"] > 0 and hb["huang"] > 0)

    kdj = ind.add_kdj(df, 9)
    check("KDJ 恒等式 J=3K-2D",
          abs(kdj["J"].iloc[-1] - (3 * kdj["K"].iloc[-1] - 2 * kdj["D"].iloc[-1])) < 0.01)

    check("B1/B2/S1/滴滴/5日线 可运行",
          isinstance(ind.b1_signal(df)["triggered"], bool) and
          isinstance(ind.b2_signal(df)["triggered"], bool) and
          isinstance(ind.s1_signal(df)["triggered"], bool) and
          isinstance(ind.didi_signal(df)["triggered"], bool) and
          isinstance(ind.ma5_strategy(df)["triggered"], bool))

    # ---- S1 情绪温度 ----
    r = sentiment_temperature({"limit_height": 6, "adv_dec_ratio": 3.0, "zt_count": 80,
                               "dt_count": 5, "break_rate": 0.2, "amount": 1.2e12})
    check("S1 温度计算正确", abs(r["temperature"] - 72.75) < 0.5)
    check("S1 未标定不下门控结论", r["gate"] == "待标定")

    # ---- S2 广度 ----
    closes = {
        "a": make_daily(np.linspace(10, 15, 30))["close"],
        "b": make_daily(np.linspace(15, 10, 30))["close"],
    }
    b = breadth_current(closes)
    check("S2 广度计算正确", b["breadth"] == 50.0)

    # ---- S7 预测记录 ----
    p = build_prediction("B1", code="000657", base_price=38.5, target_price=42.0,
                         stop_price=36.0)
    check("S7 预测记录 7 字段", p.direction == "多" and p.result == "待定"
          and p.base_price == 38.5 and p.stop_price == 36.0)

    # ---- S8 绩效 ----
    recs = [{"signal_source": "5日线", "result": "命中" if i < 6 else "未命中",
             "actual_return": 5.0, "benchmark_return": 1.0, "days_to_result": 5}
            for i in range(10)]
    s = performance_stats(recs)
    check("S8 命中率 60%", s["overall_winrate"] == 60.0)

    # ---- S11 估值 ----
    check("S11 买入信号", valuation_signal(28, 10)["action"] == "买入1/3")
    check("S11 卖出信号", valuation_signal(61, 88)["action"] == "卖出2/3")

    # ---- AI 数字一致性（AC-AI.2）----
    ok = check_number_consistency("现价 20.5 元，成本 15 元",
                                  {"price": 20.5, "cost": 15.0})
    check("AI 数字一致性通过", ok["passed"] is True)
    bad = check_number_consistency("现价 20.5 元，目标 30 元",
                                   {"price": 20.5})
    check("AI 越界数字检出", bad["passed"] is False and "30.00" in bad["violations"])

    print(f"\n自检完成：{PASS} 通过，{FAIL} 失败")
    if FAIL:
        sys.exit(1)
    print("全部通过 ✓")
    sys.exit(0)


if __name__ == "__main__":
    main()
