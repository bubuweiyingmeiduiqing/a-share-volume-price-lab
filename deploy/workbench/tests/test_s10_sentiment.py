# -*- coding: utf-8 -*-
"""S10 情绪监控 验收测试（AC-S10.1 ~ AC-S10.3）。"""
import pandas as pd

from wb.sentiment_monitor import stock_sentiment, sentiment_report, em_code


def _hot_rank_df():
    return pd.DataFrame({
        "rank": [1, 2, 3],
        "em_code": ["SZ000657", "SH600036", "SZ000001"],
        "name": ["中钨高新", "招商银行", "平安银行"],
        "pct": [10.0, 5.0, 3.0],
    })


def _concept_df():
    return pd.DataFrame({
        "概念名称": ["PCB", "小金属概念", "国企改革", "机器人"],
        "概念代码": ["BK1", "BK2", "BK3", "BK4"],
        "热度": [233, 221, 13, 180],
    })


def test_in_rank():
    """AC-S10.1：自选股在榜 -> 返回排名。"""
    s = stock_sentiment("000657", "中钨高新", _hot_rank_df(), _concept_df())
    assert s["hot_rank"] == 1
    assert s["hot_pct"] == 10.0


def test_not_in_rank():
    """AC-S10.2：不在榜 -> 榜外，概念热度 TOP3。"""
    s = stock_sentiment("300502", "某股票", _hot_rank_df(), _concept_df())
    assert s["hot_rank"] is None
    assert len(s["concepts"]) == 3
    # TOP3 按热度降序
    heats = [c["heat"] for c in s["concepts"]]
    assert heats == sorted(heats, reverse=True)
    assert s["concepts"][0]["concept"] == "PCB"


def test_concept_top3_sorted():
    """AC-S10.2：概念热度输出 TOP3（降序）。"""
    s = stock_sentiment("000657", "中钨高新", _hot_rank_df(), _concept_df())
    assert s["concept_max"] == 233
    assert [c["concept"] for c in s["concepts"]] == ["PCB", "小金属概念", "机器人"]


def test_concept_missing():
    """AC-S10.2：概念热度无数据 -> 空列表，不 crash。"""
    s = stock_sentiment("000657", "中钨高新", _hot_rank_df(), None)
    assert s["concepts"] == []
    assert s["concept_max"] is None


def test_report_with_mock_fetcher():
    """AC-S10.3：批量报告，带来源时间。"""
    watchlist = [{"code": "000657", "name": "中钨高新"}]
    r = sentiment_report(watchlist, _hot_rank_df(),
                         lambda ecode: _concept_df(),
                         source="东方财富", as_of="2026-12-03 15:00:00")
    assert r["source"] == "东方财富"
    assert r["as_of"] == "2026-12-03 15:00:00"
    assert len(r["watchlist"]) == 1


def test_em_code():
    assert em_code("000657") == "SZ000657"
    assert em_code("600036") == "SH600036"
    assert em_code("300502") == "SZ300502"
    assert em_code("688001") == "SH688001"
    assert em_code("830000") == "BJ830000"
