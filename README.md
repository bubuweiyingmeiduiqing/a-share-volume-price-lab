# A 股量价模拟实验

[第一阶段 P0 修复与验收](docs/P0.md) · 暂停新增策略，仅做模拟、复核和数据质量验证。

- [常规量价模拟盘](deploy/regular_paper/README.md) 保持原有的盘前、收盘与周期复盘。
- [Beta 并行实验](deploy/regular_paper/BETA.md) 在同一行情和市场状态下验证 B1、B2，独立记账、复盘。
- [研究工作台](deploy/workbench/README.md)
- [参数表](config/regular_v1.yaml) · [参数变更](config/regular_CHANGELOG.md) · [部署与回滚](DEPLOYMENT.md)

仅用于模拟。仓库不会连接券商或提交真实订单。部署以 GitHub main 的提交为准。
