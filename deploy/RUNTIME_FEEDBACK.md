# 量价模拟盘私库回传

独立 Python 3.10+ 进程，使用标准库和系统 crontab。VPS 主动访问 api.github.com，不需要新增入站端口。回传不执行交易，不改账本和推送。部署策略与安装回传是两个独立操作。

## 安装

1. 在 GitHub 创建专用 Private 仓库，开启 Add README，保留默认分支。不要把这个仓库改成公开，历史提交含模拟交易信息。
2. 创建有期限的 fine-grained PAT，仅授权该私库，Contents 和 Commit statuses 均选 Read and write。不要把令牌写进命令、仓库或聊天。
3. 用运行模拟盘的用户在 UTC+8 的 VPS 交互终端执行以下命令。将 OWNER/PRIVATE_REPO 替换为实际私库。preview 仅在终端展示将上传的数据。

```bash
cd ~/a-share-volume-price-lab && git switch main && git pull --ff-only origin main
python3 -I deploy/runtime_feedback.py preview
python3 -I deploy/runtime_feedback.py install --repo OWNER/PRIVATE_REPO
```

安装时隐藏输入令牌，首次会立即上传并回读分支，写入 Commit Status 成功后才配置定时任务。若只有状态权限报错，快照可能已写入。修正权限后重新安装。令牌和仓库 ID 保存在 ~/.config/kai/feedback.json，权限 0600。安装复制脚本和 deploy_check.py，更新回传程序或轮换令牌时重新安装。不要把配置文件发给别人。

## 验收和排障

```bash
cd ~/.local/state/kai/feedback
cat receipt.json
crontab -l | grep kai-private-feedback
python3 -I runtime_feedback.py run
tail -n 20 sync.log
```

receipt.json 是最后一次成功回传的时间、私库提交和异常项。四条 cron 每日北京时间 09:05、09:35、16:05、16:50、17:35、20:30 启动。sync.log 在首次定时运行后产生。网络中断后下次会重新读取累计账本，不补造错过的时点。先看 captured_at 是否更新，再看 as_of、jobs 和 issues。settlement_age_days 按自然日计算，休市期间也会增加。

独立分支 vps-runtime 的 latest.json 为最新快照，daily/YYYY-MM-DD.json 保留北京时间当天最后一份，日内历史可查提交。仅快进更新，每次核实私有可见性和 ID。单份上限 4 MB。私库提交的 kai/paper-deploy 仅校验部署清单与本机最近拉取的 origin/main。deploy.out_of_sync 可能是代码已拉取但尚未同步到运行目录。状态成功不代表收盘成功。jobs 读取最近 21 条盘前、收盘、巡检记录。账本损坏或缺失时对应区块省略并记录 issues，其他区块继续上传。

- regular 和 beta2 含净值、最大回撤、曲线（日期、归一化净值、当日收益率）、模拟持仓及卖出明细。部分卖出也记一行，不能逐行计算完整交易胜率。收益和回撤为小数。
- Beta 另含市场状态、拦截原因分类、强势概念数、B1/B2 筛选统计、B1A 观察代码、计划买入价、ATR 和止损。保留股票代码、日期和价格，私库访问者可以推断交易行为。
- 不传原始账本、股数、现金、总资产、推送配置或原始日志。logs 为各日志末尾最多 64 KiB 的关键字计数及文件修改时间，非当日故障次数。

## 停用

```bash
python3 -I ~/.local/state/kai/feedback/runtime_feedback.py disable
```

仅清除带专用标记的回传任务。历史数据和本地凭据保留，永久停用时另行在 GitHub 撤销令牌。crontab.before 保存最近一次调整前的计划，可能含敏感信息，仅限本机查看。

## 离线测试

```bash
cd deploy && python3 -m unittest -v test_runtime_feedback
```
