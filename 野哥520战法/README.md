# 野哥 520 战法：构建、回测与优化

> **旧版研究存档**。下文的时间止损、年度收益与信号统计保留原值。新版按下一可卖开盘执行。历史数字不能用作新版业绩。旧账复核见 [四组对账](results/legacy_reconciliation.csv)，复现实验需 [KAI 和原始数据](../docs/P0.md)。

> 研究用途，不构成投资建议。`live_execution_allowed=false`。

- 策略来源：`../2026-12-23-09-15-07/野哥520战法_完整策略提取.md`
- 主报告：[`REPORT.md`](REPORT.md)
- 数据审计：[`DATA_AUDIT.md`](DATA_AUDIT.md)
- 通达信公式：[`tdx/README_TDX.md`](tdx/README_TDX.md)

## 结论（一句话）

按原文规则（MA5 拐头离场、40 日时间止损、7% 硬止损）在 2014–2026 全 A
上回测，扣 0.3% 双边成本后**不赚钱**（年化 −14.47%、Sharpe −0.74、最大回撤 −92.70%）。

优化版：保留原文 3%/7% 止跌阈值、改用原文“最终离场（死叉）”，加入
MA20 3 日斜率 ≥ −0.7%、20 日波动率 ≤ 2.5%、CSI300 > MA200、批量信号 ≤ 300，
并按“偏离度 + 量能”评分排序。全样本 **年化 22.75%、Sharpe 1.32、最大回撤 −21.11%**；
2016–2026 **17.63% / 1.07 / −21.11%**。但 **76.7% 的盈亏来自最好的 10 笔交易**、
2025 年贡献 59.2%、2016–2023 仅 8.83% / 0.71，**仍不能据此实盘**。

## 依赖

Python 3.10+；`pip install -r requirements.txt`（pandas / numpy / scipy / matplotlib / pyarrow / akshare）。

## 复现

```bash
cd 野哥520战法

# 1) 数据：Sina hfq（当前上市）+ baostock hfq（退市）
python3 fetch_sina.py              # 可断点续跑
python3 build_panel_sina.py        # -> data/panel_sina.parquet

# 2) 原文案例复现
python3 validate_cases.py          # -> results/case_validation.csv
python3 verify_lookahead.py        # -> results/lookahead_check.json

# 3) 回测（原文规则 + 优化版 + 基准）
python3 run_final.py               # -> results/*.csv / *.parquet

# 4) 优化网格 / 消融 / 稳健性
python3 sweep_final.py             # -> results/sweep_devvol.csv
python3 sweep_clean.py             # -> results/sweep_clean.csv（历史）
python3 ablation_clean.py          # -> results/ablation_clean.csv
python3 robustness.py              # -> results/尾部/大盘/择时/偏差/统计
python3 data_audit.py              # -> results/data_audit.csv

# 5) 图表
python3 make_charts.py             # -> figures/*.png
```

## 目录

| 路径 | 内容 |
|---|---|
| `fetch_sina.py` | 抓取 Sina hfq 日线（当前上市股票） |
| `build_panel_sina.py` | 清洗、特征、面板构建 |
| `core.py` | 信号/离场/组合/指标引擎 |
| `validate_cases.py` | 原文案例逐笔复现 |
| `verify_lookahead.py` | 截断复算/前视检查 |
| `sweep_final.py` | 最终斜率×波动率网格 |
| `sweep_clean.py` | 旧严格面板网格（历史） |
| `ablation_clean.py` | 优化版逐项消融 |
| `robustness.py` | 尾部/大盘/择时/偏差/统计稳健性 |
| `run_final.py` | 最终回测与基准 |
| `make_charts.py` | 图表 |
| `data/sina/` | Sina hfq 原始日线（缓存） |
| `data/panel_sina.parquet` | 干净面板（5,xxx 只，2014–2026） |
| `results/` | 交易、净值、统计、审计、消融 |
| `figures/` | 报告图表 |

## 口径

- 信号日 T 收盘确认，T+1 开盘买入；离场信号日 S 收盘确认，S+1 开盘卖出；
  40 日时间止损按原文案例在**第 40 日收盘**卖出。
- 成本 0.15%/边（合计 0.3%，与原文示例一致）；另做 0.1%/0.6%/1.0% 压力测试。
- 组合：最多 10 只等权，按重建评分（偏离度 + 量能；斜率项权重 0）降序排序，不足 10 只时补现金。
- 股票池：全 A（含退市），剔除 2014–2026 内出现非正价格或单日 |收益|>35%
  的 hfq 异常标的；2014-01 至 2026-12。
- 数据源：Sina hfq（当前上市）+ baostock hfq（退市）；**不使用**工作区原有
  `投研团队/data/allA` 的 Eastmoney hfq（其存在日度复权噪声，见 `DATA_AUDIT.md`）。
- 面板：5,619 只、2014-01-02 – 2026-12-22、12,246,626 行；完整逻辑见 `REPORT.md`。
