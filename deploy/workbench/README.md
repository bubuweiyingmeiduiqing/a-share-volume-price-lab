# workbench —— 量化研究工作台（首踩模型五层漏斗）

> 主力策略 = 首踩模型五层漏斗；规则引擎决策，DeepSeek 只做解读。
> 设计规范：`docs/工作台详细设计_v2.0.md`（功能点级 AC + 验收测试）

## 定位

- **规则引擎**（已回测验证的）做决策：情绪门控 / 板块广度 / 龙头筛选 / 首踩择时 / 持股退出 / 轮动预测 / 预测绩效。
- **DeepSeek 解读层**（AI1~AI6）只做解读/综合/叙事，不做决策、不查数据。
- **三条铁律**：AI 只读不查 · 数据全溯源（来源·时间）· 规则优于预测。

## 模块

| 功能码 | 功能 | 模块 |
|---|---|---|
| S1 | 情绪温度计门控（L1） | `wb/sentiment_gate.py` |
| S2 | 板块 20 日线广度（L2） | `wb/breadth.py` |
| S3 | 核心龙头筛选（L3，B1/B2） | `wb/leader.py` |
| S4 | 首踩5日线 + 15分钟KDJ（L4） | `wb/pullback.py` |
| S5 | 持股与退出（L5，S1/滴滴） | `wb/exit_mgmt.py` |
| S6 | 轮动方向预测 | `wb/rotation.py` |
| S7 | 个股方向预测记录 | `wb/prediction.py` |
| S8 | 预测成功率统计 | `wb/performance.py` |
| S9 | 个股取数（来源时间） | `wb/stock_data.py` |
| S10 | 情绪监控（人气榜+概念热度） | `wb/sentiment_monitor.py` |
| S11 | 估值周期（创业板ETF） | `wb/valuation.py` |
| AI1~6 | DeepSeek 解读层 | `wb/ai.py` |
| — | 纯函数指标层 | `wb/indicators.py` |
| — | 数据源层（重试+溯源） | `datasource/` |

## 运行

```bash
# 每日编排（联网）
python3 run_daily.py

# 离线模式（不联网，全缺失降级）
python3 run_daily.py --offline

# 自检（部署门槛）
python3 selftest.py

# 全量 pytest 验收
python3 -m pytest
```

## AI 接入（DeepSeek）

```bash
export DEEPSEEK_API_KEY="sk-..."
```

6 个调用点（AI1 复盘 / AI2 七维 / AI3 持仓计划 / AI4 市场解读 / AI5 信号冲突 / AI6 轮动叙事）。
API key 只从环境变量读取，不硬编码。temperature=0 保证关键数字可复现。

## 数据源（实测状态 2026-12-03）

| 数据 | 接口 | 状态 |
|---|---|---|
| 15分钟K线 | `stock_zh_a_hist_min_em` | ✅ |
| 涨停池（连板数/炸板次数） | `stock_zt_pool_em(date)` | ✅ |
| 行业资金流 | `stock_sector_fund_flow_rank` | ✅ |
| 行业板块（涨跌家数） | `stock_board_industry_name_em` | ✅ |
| 行业成分股 | `stock_board_industry_cons_em` | ✅ |
| 大盘指数（成交额） | `stock_zh_index_spot_sina` | ✅ |
| 人气榜 / 概念热度 | `stock_hot_rank_em` / `stock_hot_keyword_em` | ✅ |
| 日线（前复权） | baostock | ✅ |
| 乐咕活跃度 | `stock_market_activity_legu` | ❌ 已挂（用行业涨跌家数替代） |

## 待标定（回测完成后才能上线决策）

- S1 情绪门控阈值 H/L/X/Y
- S2 板块广度区间 70~80% / 30~50%
- 首踩模型各阈值（吴川经验值，需逐个回测）

标定完成前，相关功能只输出观测值，门控/候选结论输出「待标定」。
