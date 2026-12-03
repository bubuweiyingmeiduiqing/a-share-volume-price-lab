# -*- coding: utf-8 -*-
"""
S9 个股数据取数（含来源时间）

个股基础数据统一取数，全部带来源·时间，供个股研究与 AI 七维注入。

字段来源：
  现价/涨跌幅    东财实时 stock_zh_a_spot_em（或人气榜）
  黄线/白线/MA20/60/RS  baostock 前复权日线
  5日线/B1/B2/S1/滴滴   现有指标层
  成本            手动录入（本地存储）
  盈亏            本地计算
  PE分位          乐咕（现有脚本）
  情绪面          人气/概念热度（S10）

铁律：AI 被隔离在数据查询之外，只读本模块产出的数据块。
"""
from __future__ import annotations

import pandas as pd

from . import indicators as ind


def build_stock_snapshot(code: str, name: str, daily_df: pd.DataFrame | None,
                         price: float | None, price_source: str, price_time: str,
                         cost: float | None = None, pe_percentile: float | None = None,
                         pe_source: str = "", pe_time: str = "",
                         sentiment: dict | None = None) -> dict:
    """
    组装个股数据快照，每个字段带来源·时间。
    任一字段缺失 -> value=None + missing=True（上层标「数据缺失」），不编数。
    """
    snap: dict = {"code": code, "name": name}

    # 现价
    snap["price"] = {"value": price, "source": price_source, "as_of": price_time,
                     "missing": price is None}

    # 技术指标（baostock 日线）
    if daily_df is not None and len(daily_df) > 0:
        hb = ind.huangbai_last(daily_df)
        b1 = ind.b1_signal(daily_df)
        b2 = ind.b2_signal(daily_df)
        s1 = ind.s1_signal(daily_df)
        didi = ind.didi_signal(daily_df)
        ma5 = ind.ma5_strategy(daily_df)
        last_date = daily_df["date"].iloc[-1]
        snap["huang"] = {"value": round(hb["huang"], 3), "source": "baostock", "as_of": last_date}
        snap["bai"] = {"value": round(hb["bai"], 3), "source": "baostock", "as_of": last_date}
        snap["signals"] = {
            "B1": b1.get("triggered", False),
            "B2": b2.get("triggered", False),
            "S1": s1.get("triggered", False),
            "滴滴": didi.get("triggered", False),
            "5日线": ma5.get("triggered", False),
            "_source": "baostock", "_as_of": last_date,
        }
    else:
        snap["huang"] = {"value": None, "source": "baostock", "as_of": None, "missing": True}
        snap["bai"] = {"value": None, "source": "baostock", "as_of": None, "missing": True}
        snap["signals"] = {"_source": "baostock", "_as_of": None, "_missing": True}

    # 成本 + 盈亏
    snap["cost"] = {"value": cost, "source": "手动录入", "as_of": None,
                    "missing": cost is None}
    if cost is not None and price is not None and cost > 0:
        pnl = round((price - cost) / cost * 100, 2)
        snap["pnl"] = {"value": pnl, "source": "本地计算", "as_of": price_time,
                       "missing": False}
    else:
        snap["pnl"] = {"value": None, "source": "本地计算", "as_of": None, "missing": True}

    # PE 分位
    snap["pe_percentile"] = {"value": pe_percentile, "source": pe_source,
                             "as_of": pe_time, "missing": pe_percentile is None}

    # 情绪面
    snap["sentiment"] = sentiment or {}

    return snap
