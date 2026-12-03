# -*- coding: utf-8 -*-
"""
东财数据源封装 —— 每个函数返回 DataPoint（带 source/as_of）。
所有接口内置重试。取不到返回 value=None（上层标「数据缺失」）。

实测结论（2026-12-03）：
  ✅ stock_zt_pool_em(date)        涨停池（连板数/炸板次数/所属行业）
  ✅ stock_zt_pool_dtgc_em(date)   跌停池
  ✅ stock_sector_fund_flow_rank   行业资金流（今日主力净流入-净额）
  ✅ stock_board_industry_name_em  行业板块列表（上涨家数/下跌家数/领涨股）
  ✅ stock_board_industry_cons_em  行业成分股
  ✅ stock_zh_a_hist_min_em        分钟线（15分钟K线）
  ✅ stock_zh_index_spot_sina      大盘指数（成交额）
  ✅ stock_hot_rank_em             人气榜前100
  ✅ stock_hot_keyword_em          个股概念热度
  ❌ stock_market_activity_legu    乐咕活跃度（已挂，用行业板块涨跌家数替代）
"""
from __future__ import annotations

import pandas as pd
import akshare as ak

from .base import DataPoint, missing, now_str, retry

SOURCE_EM = "东方财富"


def _dp(fn, *args, retries: int = 5, **kwargs):
    """通用：取数 -> DataPoint。失败返回 missing（不抛异常，保证上层降级）。"""
    as_of = now_str()
    try:
        value = retry(fn, *args, retries=retries, **kwargs)
        return DataPoint(value, SOURCE_EM, as_of)
    except Exception as e:  # noqa: BLE001
        dp = missing(SOURCE_EM, as_of)
        dp.meta["error"] = f"{type(e).__name__}: {str(e)[:80]}"
        return dp


# ---------------------------------------------------------------------------
# 涨停池 / 跌停池
# ---------------------------------------------------------------------------

def zt_pool(date: str) -> DataPoint:
    """涨停池（含 连板数/炸板次数/所属行业）。"""
    return _dp(ak.stock_zt_pool_em, date=date)


def dt_pool(date: str) -> DataPoint:
    """跌停池。"""
    return _dp(ak.stock_zt_pool_dtgc_em, date=date)


# ---------------------------------------------------------------------------
# 行业板块 / 资金流
# ---------------------------------------------------------------------------

def board_industry() -> DataPoint:
    """行业板块列表（上涨家数/下跌家数/领涨股/涨跌幅）。"""
    return _dp(ak.stock_board_industry_name_em)


def board_cons(board_name: str) -> DataPoint:
    """行业成分股。"""
    return _dp(ak.stock_board_industry_cons_em, symbol=board_name)


def sector_fund_flow() -> DataPoint:
    """行业资金流排名。"""
    return _dp(ak.stock_sector_fund_flow_rank)


# ---------------------------------------------------------------------------
# 行情
# ---------------------------------------------------------------------------

def index_spot() -> DataPoint:
    """大盘指数实时（上证/深证，含成交额）。"""
    return _dp(ak.stock_zh_index_spot_sina)


def min_bar(code: str, period: str = "15", start: str = "", end: str = "") -> DataPoint:
    """分钟线（period: 1/5/15/30/60）。"""
    return _dp(ak.stock_zh_a_hist_min_em, symbol=code, period=period,
               start_date=start, end_date=end, adjust="")


def hot_rank() -> DataPoint:
    """东财人气榜前100。"""
    return _dp(ak.stock_hot_rank_em)


def concept_heat(em_code: str) -> DataPoint:
    """个股概念热度。"""
    return _dp(ak.stock_hot_keyword_em, symbol=em_code)
