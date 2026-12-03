# -*- coding: utf-8 -*-
"""
S10 情绪监控 v2（个股情绪面，已实现逻辑迁移）

自选股情绪面 = 东财人气榜排名 + 概念热度 TOP3。
纯函数：输入人气榜 DataFrame + 概念热度，输出自选股情绪 + 来源时间。
"""
from __future__ import annotations

import pandas as pd


def em_code(code: str) -> str:
    """6 位代码 → 东财带前缀代码。"""
    code = str(code).zfill(6)
    if code[0] == "6":
        return "SH" + code
    if code[0] in ("0", "3"):
        return "SZ" + code
    return "BJ" + code


def stock_sentiment(code: str, name: str, hot_rank_df: pd.DataFrame,
                    concept_df: pd.DataFrame | None) -> dict:
    """
    单只自选股情绪面。
    hot_rank_df 需含列：rank(当前排名)/em_code/name/pct
    concept_df 需含列：概念名称/热度（已排序或未排序）
    """
    ecode = em_code(code)
    out = {"code": code, "name": name, "em_code": ecode}

    # 人气榜排名
    if hot_rank_df is not None and "em_code" in hot_rank_df.columns:
        hit = hot_rank_df[hot_rank_df["em_code"] == ecode]
        if len(hit):
            out["hot_rank"] = int(hit["rank"].iloc[0])
            out["hot_pct"] = float(hit["pct"].iloc[0]) if "pct" in hit.columns else None
        else:
            out["hot_rank"] = None      # 不在前100榜
            out["hot_pct"] = None
    else:
        out["hot_rank"] = None
        out["hot_pct"] = None

    # 概念热度 TOP3
    if concept_df is not None and len(concept_df):
        ch = concept_df.copy()
        ch["热度"] = pd.to_numeric(ch["热度"], errors="coerce")
        ch = ch.dropna(subset=["热度"]).sort_values("热度", ascending=False)
        top = ch.head(3)
        out["concepts"] = [
            {"concept": str(r["概念名称"]), "heat": float(r["热度"])}
            for _, r in top.iterrows()
        ]
        out["concept_max"] = float(top["热度"].iloc[0]) if len(top) else None
    else:
        out["concepts"] = []
        out["concept_max"] = None

    return out


def sentiment_report(watchlist: list[dict], hot_rank_df: pd.DataFrame,
                     concept_fetcher, source: str, as_of: str) -> dict:
    """
    批量情绪报告。
    watchlist: [{code, name}]
    concept_fetcher: callable(em_code) -> DataFrame（概念热度），可注入 mock
    """
    stocks = []
    for w in watchlist:
        ecode = em_code(w["code"])
        try:
            concept_df = concept_fetcher(ecode)
        except Exception:  # noqa: BLE001
            concept_df = None
        stocks.append(stock_sentiment(w["code"], w["name"], hot_rank_df, concept_df))
    return {"source": source, "as_of": as_of, "watchlist": stocks}
