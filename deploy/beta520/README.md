# 趋势根据 Beta · 520 优化版每日选股

> 研究/纸面跟踪用途，不构成投资建议。`live_execution_allowed=false`。
> 本脚本是 [`野哥520战法/REPORT.md`](../../野哥520战法/REPORT.md) 里“优化版”的
> 每日跟踪版。历史研究的分数股组合与每日台账分开统计。见 [P0 验收](../../docs/P0.md)。

## 做什么

交易日收盘后：

1. 用 **新浪后复权 hfq** 拉取当前全 A（约 5,576 只）最近约 160 天日线；
2. 跑 520 优化版入场形态、评分、MA20 斜率、20 日波动率、沪深 300 MA200 大盘过滤；
3. 输出 **原始形态 Top10**（研究信号）；
4. 若大盘过滤通过且不是批量信号日（同类信号 ≤300），按 10 个组合空位分配“可执行”；
5. 更新台账：入场、持仓、死叉/7%/40 日离场、5 日收益、沪深 300 基准；
6. PushPlus 推送，标题固定 `趋势根据 Beta`；
7. 每 5 次推送追加一次 **5 日复盘统计**。

大盘过滤关闭或批量信号日时，**不买**，但仍会显示“观察池 Top10”（仅研究），方便复盘
大盘过滤是否在帮忙。

## 数据与时间

- 历史：`cache/panel.csv.gz`（Sina 后复权 hfq，约 150 根/只，约 18MB）。由本地
  `data/sina` 通过 `seed_panel.py` 生成，一次性上传到 `~/beta520/cache/`；仓库不包含。
- 每日：新浪批量快照 `hq.sinajs.cn`（60 只/批，约 4 秒），用
  “缓存最后收盘 / 快照前收盘”的因子把当日 OHLC 接到同一 hfq 尺度；
  **不再逐只拉历史**。指数仍用 `sh000300`。
- 运行：交易日 **16:45**（VPS cron）。加载/更新 panel + 信号约 30–60 秒；
  批量快照/指数未更新到当日会等待重试。
- 如果当天不是交易日，脚本直接退出，不推送。
- 如果 VPS 漏跑一天，panel 会缺一天；当前版本不自动补历史，需要重新 seed。

## 推送内容

- 大盘：沪深300 收盘 / MA200 → 通过/不通过
- 同类信号数、是否批量日、策略空仓/可交易
- **今日选股（可交易）** 或 **观察池（不买）**：每只一行，只展示代码、名称、评分、
  量比、可买（不再用宽表格，避免手机端代码竖排）
- 组合空位 / 本次可执行只数
- 持仓（已入场）与今日离场（死叉/7%/40日）
- 每 5 次推送：5日统计

## 5 日统计口径

**研究Top10信号**

- 每个推送日都会记录原始 Top10（即使当天不买/无空位/涨停），用“影子入场”统计形态质量；
- 影子入场 = 信号次日开盘，含涨停/停牌无法成交的样本。

**组合可执行**

- 只统计真正占组合空位的交易；涨停开盘、停牌、已持有、无空位都不算；
- 离场规则：死叉、收盘跌 7%、40 日时间止损。收盘触发后在下一可卖开盘模拟离场，跌停或停牌顺延。

**指标**

- `截至今日`：入场开盘 → 最新收盘/离场价，扣 0.3% 双边成本；净收益为正占比包含持仓，胜率只计已平仓的可执行交易；
- `满5日`：入场开盘 → 买入后第 5 个交易日收盘；
- `按策略离场`：已平仓交易的胜率、平均收益、盈亏比、平均持有；
- 基准：沪深 300 同期（按各自入场日开盘 → 最新收盘/评估日收盘）；
- 输出：成功率、平均涨幅、中位数、最好/最差、最佳/最差 3 只、累计统计。

**触发与成熟度**

- 5日统计在每第 5 次推送触发；`截至今日` 覆盖最近 5 次推送的全部信号（含当天尚未入场）；
- `满5日` 是固定持有 5 日的子集，需要入场后满 5 个交易日；因此第一次复盘可能为 0 样本，
  之后每 5 次逐步补齐；不要把它当成数据错误。

**复盘纪律**

- 样本 <30 笔时只看执行，不用 5 日结果调参数；
- 重点看：大盘过滤是否有效、批量日、评分分布、研究信号 vs 可执行差距、
  入场日跳空、涨停/停牌漏单；
- 5 日统计是监控工具，不是参数优化器；真正前向样本从 2026-12-23 起积累。

## 文件

| 文件 | 说明 |
|---|---|
| `run_daily.py` | 每日主流程（抓取/信号/台账/推送/复盘） |
| `strategy.py` | 520 优化版信号、评分、涨停跌停 |
| `data.py` | Sina hfq/指数/交易日历 + 本地缓存回放 |
| `ledger.py` | 台账：入场、离场、5日、收益、空位 |
| `review.py` | 5 日复盘 Markdown |
| `push.py` | PushPlus（复用 `~/price_action_paper/config.py` 的 token） |
| `seed_panel.py` | 从逐只新浪 hfq CSV 生成 `cache/panel.csv.gz` |
| `config.py` | 参数、标题、目录 |
| `status.py` | 查看部署/推送/持仓状态 |
| `security.py` | 运行前安全基线自检（代码/配置/权限/环境） |
| `security_baseline.json` | 配置/权限/环境基线值（以及策略参数基线） |
| `selftest.py` | 离线自检（真实 600548 2026-08-18 信号 fixture） |
| `universe.csv` | 当前全 A 代码/名称（约 5,576 只） |
| `state/` | 运行时：ledger.csv、push_history.csv、state.json |
| `logs/` | cron 日志 |
| `reports/` | 每日报告/5日复盘 Markdown |

## 部署（VPS）

本 app 走现有 `deploy_vps.sh --app beta520`，运行目录 `~/beta520`，代码只从 GitHub
部署。同步脚本已支持自动同步 `beta520`。

```bash
# 本地：提交并推送到 GitHub 后
ssh vps
cd ~/a-share-volume-price-lab
git pull --ff-only
./deploy/deploy_vps.sh --app beta520 --commit origin/main

# 查看状态
cd ~/beta520
python3 status.py

# 一次性上传/更新历史缓存（本 app 的 cache/ 不会被 deploy 覆盖）
rsync -avz deploy/beta520/cache/panel.csv.gz vps:~/beta520/cache/
```

cron（交易日 16:45）：

```cron
45 16 * * 1-5 cd /home/ubuntu/beta520 && mkdir -p logs state && /usr/bin/flock -n -E 75 /home/ubuntu/.local/state/kai/locks/beta520.lock /usr/bin/timeout -k 15s 25m /usr/bin/python3 run_daily.py >> ~/beta520/logs/cron.log 2>&1
```

手动测试：

```bash
cd ~/beta520
python3 run_daily.py --test --date 2026-12-22   # 回放，不写台账，会真实推送
python3 run_daily.py --test --date 2026-12-22 --panel-cache cache/panel.csv.gz --no-push --print-content  # 不动网络历史
python3 run_daily.py --dry-run --no-push        # 只计算/写报告，不推送
python3 run_daily.py --force                    # 当天已推过时强制重跑
python3 run_daily.py --cache-dir /path/to/data --dry-run --no-push --print-content  # 本地缓存回放
```

## 数据缓存说明

- `panel.csv.gz` 是从 `野哥520战法/data/sina`（新浪 hfq）生成的 150 根/只历史；
  它不在 GitHub 里，部署不会覆盖 `cache/`。
- 每日批量快照只用原始 OHLC + 前收盘，不拉逐只历史；策略的偏离、斜率、波动率、
  20 日回撤、量比都是尺度不变的，因此合成 hfq 与真实 hfq 的**收益序列**一致。
- 绝对价格会保持缓存里的 hfq 尺度（例如 600000 显示约 185，而不是行情软件的 10.64），
  持仓/离场价格按涨跌幅折算；推送底部会标注“hfq”。
- 若需要重新生成：`python3 seed_panel.py --sina-dir <...>/data/sina --end 2026-12-22 --rows 150`。

## 与 Python 研究版的对应

- 信号：MA20 下行、MA5 上行、`0≤MA20/MA5−1≤3%`、收盘较 20 日高回撤 ≤−5%、
  近 3 日 `|收益|≤3%` / 高低振幅 ≤7%、MA20 3 日斜率 ≥−0.7%、20 日波动率 ≤2.5%、
  近 20 行无 >5 日停牌缺口、≥60 根 K 线。
- 过滤：沪深300 > MA200；全市场同类信号 ≤300。
- 评分：`50 + 20×(1−dev/0.03) + 量能分`（量比 <0.8:+10, <1.0:+5, <1.5:0, 否则 −5）；
  大盘/批量项在同日对所有股票相同，只作过滤，不影响同日排序。
- 组合：10 个等权槽位，按评分排序填满；已持有代码跳过。
- 离场：死叉/7%/40 日；与回测一致。
- 与回测的差异：**没有**全历史面板（只看最近 160 天，但信号只用最后 60 根）、
  没有手续费/冲击/整手、没有历史 ST 标记；实盘前需纸面跟踪。

## 参数与可选过滤

主结果 **不启用** ST/BSE/流动性过滤。需要时可改 `config.py`：

```python
MIN_AMOUNT20 = 20_000_000   # 20日平均成交额过滤
EXCLUDE_ST = True           # 排除当前 ST
EXCLUDE_BSE = True          # 排除北交所
```

（默认全部关闭；开启后会先过滤股票池，再计算信号、批量信号数和观察池。）

## 安全基线（每次运行前检查）

`run_daily.py` 在抓数据/跑策略之前执行 `security.run_checks()`，LIVE 模式若不通过会**暂停选股**，
并单独推送 `趋势根据 Beta` 异常消息；通过的正常推送顶部只有一行：

```text
- 安全基线：通过（代码✓ 配置✓ 权限✓ 环境✓；4/4）
```

四层基线：

1. **代码**：`state/deploy_manifest.json` 记录部署时 GitHub commit 及所有 `.py`、
   `security_baseline.json`、`universe.csv` 的 sha256；同时用 VPS 的
   `~/a-share-volume-price-lab` Git clone 校验这些文件等于该 commit 的 blob，
   且 commit 在 `origin/main` 上。部署清单缺失、文件被改、多出未登记 `.py` 都会失败。
2. **配置**：`security_baseline.json` 的 `params` 逐项对比运行中的 `config`：
   策略参数、风控阈值（7%/40日/MA200/批量阈值等）、成本、数据窗口、推送标题。
   改参数时必须同时更新 `config.py` 和这个 JSON；`selftest.py` 会在部署前校验，
   不一致会直接阻止部署。
3. **权限**：运行账号/组必须是 `ubuntu`/`ubuntu`，app 目录与文件 owner/group 正确，
   不允许 world-writable、不允许符号链接；允许 ubuntu 组写（当前部署模式 664/775）。
   app 目录必须是 `/home/ubuntu/beta520`，运行时目录 `state/cache/logs/reports` 必须存在。
4. **环境**：Python 3.12.3（CPython，`/usr/bin/python3`）、akshare 1.18.64、
   pandas 3.0.3、numpy 2.4.6。

查看/人工体检：

```bash
cd ~/beta520
python3 security.py      # 打印 4 层结果，失败退出 1
python3 status.py        # 含最近一次 security_report 摘要
```

基线不是自动跟随环境的：以后**换 VPS/账号/升级依赖/改策略参数**时，必须同步改
`security_baseline.json`（以及 `config.py`/`requirements.txt`），提交、推送、重新部署。
如果只在 VPS 上手改代码/参数/权限，运行前检查会失败、当天暂停并推送异常，
详情写入 `state/security_report.json`。

> 这是进程内自检，能捕获未走 GitHub 部署的漂移、误改和权限/环境漂移；
> 拥有 app 写权限的人理论上可以同时改检查代码，不能替代 SSH/OS 账号隔离与审计日志。

## 与 GitHub / 部署的关系

- 运行代码只来自 GitHub `origin/main`，不允许在 VPS 手改 `.py`。
- 运行时 `state/ logs/ reports/` 不在仓库内，部署不会覆盖。
- token 不在仓库；`push.py` 复用 `~/price_action_paper/config.py` 的 `PUSH_TOKENS`。
