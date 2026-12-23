# -*- coding: utf-8 -*-
"""520 优化版选股 · 配置。token 不进仓库。"""
from __future__ import annotations

import os
from pathlib import Path

BASE = Path(__file__).resolve().parent
STATE_DIR = BASE / "state"
LOG_DIR = BASE / "logs"
REPORT_DIR = BASE / "reports"
UNIVERSE_FILE = BASE / "universe.csv"
CACHE_DIR = BASE / "cache"
PANEL_FILE = CACHE_DIR / "panel.csv.gz"
PANEL_KEEP_ROWS = 150

# ---- 推送 ----
PUSH_TITLE = "趋势根据 Beta"
PUSH_ENABLED = os.environ.get("BETA520_PUSH", "1") != "0"
PUSH_TIMEOUT = 15

# ---- 策略（对应 野哥520战法/REPORT.md 的优化版）----
MAX_PICKS = 10
N_SLOTS = 10
BATCH_LIMIT = 300
MARKET_MA = 200
MA20_SLOPE_MIN = -0.007
VOL20_MAX = 0.025
STAB_ABS_MAX = 0.03
STAB_RANGE_MAX = 0.07
STAB_UP_MAX = 0.05
DD20_MIN = -0.05
MIN_HISTORY = 60
HARD_STOP = 0.07
MAX_HOLD = 40
EVAL_DAYS = 5
COST_SIDE = 0.0015  # 0.15%/边，双边 0.3%

# 可选过滤：主回测未启用；需要时改这里
MIN_AMOUNT20 = None       # 例如 20_000_000
EXCLUDE_ST = False
EXCLUDE_BSE = False

# ---- 数据 ----
FETCH_DAYS = 160          # 个股取最近约 160 个自然日（约 110 根 K 线）
INDEX_DAYS = 500          # 沪深 300 取最近约 500 个自然日，够算 MA200
THREADS = 8
BATCH_THREADS = 8
