# -*- coding: utf-8 -*-
"""
workbench 每日编排入口（deploy_vps.sh 硬性要求存在）。

职责：把数据源层取到的数据喂给规则引擎，输出当日快照 JSON。
不做决策，只产出「规则引擎结果 + 来源时间」，供 AI 解读层注入。

用法：
  python3 run_daily.py                # 全量跑
  python3 run_daily.py --offline      # 离线模式（用 tests/fixtures 数据，不联网）
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from datasource import base as dsbase  # noqa: E402
from wb import config as cfg  # noqa: E402
from wb.sentiment_gate import sentiment_temperature  # noqa: E402
from wb.sentiment_monitor import sentiment_report, em_code  # noqa: E402

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "out")
STATE = os.path.join(BASE, "state")
os.makedirs(OUT, exist_ok=True)
os.makedirs(STATE, exist_ok=True)

WATCHLIST = [
    {"code": "000657", "name": "中钨高新"},
    {"code": "600036", "name": "招商银行"},
]


def build_sentiment_fields() -> dict:
    """S1 情绪温度计 5 项基础数据（带来源·时间）。"""
    from datasource import em
    fields = {}
    as_of = dsbase.now_str()

    # 连板高度 + 炸板率 + 涨停家数
    zt = em.zt_pool("")
    zt_df = zt.value if isinstance(zt.value, __import__("pandas").DataFrame) else None
    if zt_df is not None and len(zt_df) and "连板数" in zt_df.columns:
        fields["limit_height"] = float(zt_df["连板数"].max())
        fields["zt_count"] = int(len(zt_df))
        fields["break_rate"] = float((zt_df["炸板次数"] > 0).mean()) if "炸板次数" in zt_df.columns else None
    else:
        fields["limit_height"] = None
        fields["zt_count"] = None
        fields["break_rate"] = None

    # 跌停家数
    dt = em.dt_pool("")
    dt_df = dt.value if isinstance(dt.value, __import__("pandas").DataFrame) else None
    fields["dt_count"] = int(len(dt_df)) if dt_df is not None and len(dt_df) else None

    # 涨跌比（行业板块上涨/下跌家数求和）
    board = em.board_industry()
    if isinstance(board.value, __import__("pandas").DataFrame) and "上涨家数" in board.value.columns:
        up = board.value["上涨家数"].astype(float).sum()
        dn = board.value["下跌家数"].astype(float).sum()
        fields["adv_dec_ratio"] = round(up / dn, 2) if dn > 0 else None
    else:
        fields["adv_dec_ratio"] = None

    # 两市成交额（上证+深证）
    idx = em.index_spot()
    if isinstance(idx.value, __import__("pandas").DataFrame):
        sh = idx.value[idx.value["代码"] == "sh000001"]
        sz = idx.value[idx.value["代码"] == "sz399001"]
        amt = 0.0
        if len(sh):
            amt += float(sh["成交额"].iloc[0])
        if len(sz):
            amt += float(sz["成交额"].iloc[0])
        fields["amount"] = amt if amt > 0 else None
    else:
        fields["amount"] = None

    return fields


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true", help="离线模式（不联网）")
    args = parser.parse_args()

    as_of = dsbase.now_str()
    result = {
        "source": "workbench",
        "as_of": as_of,
        "watchlist": WATCHLIST,
    }

    if args.offline:
        # 离线：温度用空字段（全缺失，应输出待标定，不编数）
        temp = sentiment_temperature({})
        result["sentiment_gate"] = temp
    else:
        try:
            fields = build_sentiment_fields()
            result["sentiment_gate"] = sentiment_temperature(fields)
        except Exception as e:  # noqa: BLE001
            result["sentiment_gate"] = {"error": f"{type(e).__name__}: {str(e)[:120]}"}

    # S10 情绪监控（自选股）
    if not args.offline:
        try:
            from datasource import em
            hr = em.hot_rank()
            hr_df = hr.value
            if hr_df is not None and len(hr_df) and "rank" not in hr_df.columns:
                hr_df = hr_df.rename(columns={"当前排名": "rank", "代码": "em_code",
                                              "股票简称": "name", "涨跌幅": "pct"})
            report = sentiment_report(WATCHLIST, hr_df,
                                      lambda ecode: em.concept_heat(ecode).value,
                                      source="东方财富", as_of=as_of)
            result["sentiment_monitor"] = report
        except Exception as e:  # noqa: BLE001
            result["sentiment_monitor"] = {"error": f"{type(e).__name__}: {str(e)[:120]}"}

    out_path = os.path.join(OUT, "workbench_snapshot.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1, default=str)

    print(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    print(f"\nok -> {out_path}")


if __name__ == "__main__":
    main()
