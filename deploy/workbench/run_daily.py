# -*- coding: utf-8 -*-
"""
workbench 每日编排入口（deploy_vps.sh 硬性要求存在）。

职责：把数据源层取到的数据喂给规则引擎，输出当日快照 JSON。
不做决策，只产出「规则引擎结果 + 来源时间」，供 AI 解读层注入。

用法：
  python3 run_daily.py                # 全量跑（联网）
  python3 run_daily.py --offline      # 离线模式（全缺失降级，不联网）
"""
from __future__ import annotations

# Check manual launches and child retries before loading application modules.
if __name__ == "__main__":
    import os as _os
    import sys as _sys
    _gate = _os.path.expanduser("~/.local/bin/rg-auto")
    if _os.path.isfile(_os.path.expanduser("~/.config/runguard/managed")):
        if _os.spawnv(_os.P_WAIT, _gate, [_gate, "preflight", _os.path.abspath(__file__), *_sys.argv[1:]]):
            raise SystemExit(2)

import argparse
import json
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from datasource import base as dsbase  # noqa: E402
from wb.sentiment_gate import sentiment_temperature, market_gate  # noqa: E402
from wb.sentiment_monitor import sentiment_report  # noqa: E402

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "out")
STATE = os.path.join(BASE, "state")
os.makedirs(OUT, exist_ok=True)
os.makedirs(STATE, exist_ok=True)

WATCHLIST = [
    {"code": "000657", "name": "中钨高新"},
    {"code": "600036", "name": "招商银行"},
]


def _latest_trade_date(max_back: int = 10) -> str:
    """从今天往回找最近交易日（涨停池能返回数据的日期）。"""
    from datasource import em
    today = pd.Timestamp.now()
    for i in range(max_back):
        d = (today - pd.Timedelta(days=i)).strftime("%Y%m%d")
        zt = em.zt_pool(d)
        df = zt.value
        if isinstance(df, pd.DataFrame) and len(df) and "连板数" in df.columns:
            return d
    return today.strftime("%Y%m%d")


def build_sentiment_fields() -> dict:
    """S1 情绪温度计 5 项基础数据（带来源·时间）。"""
    from datasource import em
    fields = {}

    trade_date = _latest_trade_date()

    # 连板高度 + 炸板率 + 涨停家数
    zt = em.zt_pool(trade_date)
    zt_df = zt.value
    if isinstance(zt_df, pd.DataFrame) and len(zt_df) and "连板数" in zt_df.columns:
        fields["limit_height"] = float(zt_df["连板数"].max())
        fields["zt_count"] = int(len(zt_df))
        fields["break_rate"] = (float((zt_df["炸板次数"] > 0).mean())
                                if "炸板次数" in zt_df.columns else None)
    else:
        fields["limit_height"] = None
        fields["zt_count"] = None
        fields["break_rate"] = None

    # 跌停家数
    dt = em.dt_pool(trade_date)
    dt_df = dt.value
    fields["dt_count"] = int(len(dt_df)) if isinstance(dt_df, pd.DataFrame) and len(dt_df) else None

    # 涨跌比（行业板块上涨/下跌家数求和）
    board = em.board_industry()
    if isinstance(board.value, pd.DataFrame) and "上涨家数" in board.value.columns:
        up = board.value["上涨家数"].astype(float).sum()
        dn = board.value["下跌家数"].astype(float).sum()
        fields["adv_dec_ratio"] = round(up / dn, 2) if dn > 0 else None
    else:
        fields["adv_dec_ratio"] = None

    # 两市成交额（上证+深证）
    idx = em.index_spot()
    if isinstance(idx.value, pd.DataFrame):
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

    fields["_trade_date"] = trade_date
    return fields


def build_market_gate(offline: bool) -> dict:
    """方案A市场状态门控：沪深300 站上 MA(trend_n) + 成交额趋势（参考）。"""
    if offline:
        return market_gate(None)
    from datasource import baostock_ds
    import datetime
    today = datetime.date.today()
    start = (today - datetime.timedelta(days=180)).strftime("%Y-%m-%d")
    end = today.strftime("%Y-%m-%d")
    dp = baostock_ds.index_daily("000300", start, end)
    df = dp.value
    if isinstance(df, pd.DataFrame) and len(df):
        return market_gate(df)
    return {"gate": "数据不足",
            "gate_reason": dp.meta.get("error", "指数数据缺失")}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true", help="离线模式（不联网）")
    parser.add_argument("--ai", action="store_true", help="调用 DeepSeek 解读层（需 DEEPSEEK_API_KEY）")
    args = parser.parse_args()

    as_of = dsbase.now_str()
    result = {
        "source": "workbench",
        "as_of": as_of,
        "watchlist": WATCHLIST,
    }

    if args.offline:
        # 离线：温度用空字段（全缺失，应输出待标定，不编数）
        result["sentiment_gate"] = sentiment_temperature({})
        result["market_gate"] = market_gate(None)
    else:
        try:
            fields = build_sentiment_fields()
            result["sentiment_gate"] = sentiment_temperature(fields)
        except Exception as e:  # noqa: BLE001
            result["sentiment_gate"] = {"error": f"{type(e).__name__}: {str(e)[:120]}"}
        # 方案A市场状态门控（沪深300趋势+量能）
        try:
            result["market_gate"] = build_market_gate(False)
        except Exception as e:  # noqa: BLE001
            result["market_gate"] = {"error": f"{type(e).__name__}: {str(e)[:120]}"}

    # S10 情绪监控（自选股）
    if not args.offline:
        try:
            from datasource import em
            hr = em.hot_rank()
            hr_df = hr.value
            if isinstance(hr_df, pd.DataFrame) and len(hr_df) and "rank" not in hr_df.columns:
                hr_df = hr_df.rename(columns={"当前排名": "rank", "代码": "em_code",
                                              "股票简称": "name", "涨跌幅": "pct"})
            report = sentiment_report(WATCHLIST, hr_df,
                                      lambda ecode: em.concept_heat(ecode).value,
                                      source="东方财富", as_of=as_of)
            result["sentiment_monitor"] = report
        except Exception as e:  # noqa: BLE001
            result["sentiment_monitor"] = {"error": f"{type(e).__name__}: {str(e)[:120]}"}

    # AI 解读层（可选，--ai 开启；失败降级，不影响规则引擎快照落盘）
    if args.ai:
        from wb.ai import (DeepSeekClient, ai1_daily_review,
                           ai4_market_state, check_number_consistency)
        from wb.ai import _load_env_key
        key = _load_env_key()
        if not key:
            result["ai"] = {"error": "未配置 DEEPSEEK_API_KEY（环境变量或 .env 文件）"}
        else:
            client = DeepSeekClient()
            ai_out = {}
            for name, fn in (("daily_review", ai1_daily_review),
                             ("market_state", ai4_market_state)):
                try:
                    text = fn(client, result)
                    # AC-AI.2 数字一致性校验，随结果一并落盘供审查
                    ai_out[name] = {
                        "text": text,
                        "consistency": check_number_consistency(text, result),
                    }
                except Exception as e:  # noqa: BLE001
                    ai_out[name] = {"error": f"{type(e).__name__}: {str(e)[:120]}"}
            result["ai"] = ai_out

    out_path = os.path.join(OUT, "workbench_snapshot.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1, default=str)

    print(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    print(f"\nok -> {out_path}")


if __name__ == "__main__":
    main()
