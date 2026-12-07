# 网站回测研究版 v1
仅展示预计算研究结果，与正式认证及每日选股独立。主分支保留的 BT05 规范与近期 VPS 运行版本可能不同；先对真实输出验收，禁止把聊天摘要数字硬编码为网站绩效。

## 发布与核对
1. 确认 VPS 实际 BT05 完成运行目录（run.json、summary.json、所有 month-YYYY-MM.json）。本适配器仅支持 BT05_ENGINEERING_ONLY_NOT_CERTIFIED 及 hash-linked checkpoint 格式；其它运行格式不得强行转换。
2. 从生产 Compose 确认 web 容器 /data/archive 的真实宿主机挂载源（docker inspect）。运行目录及归档路径须显式指定，不扫描或自动挑选最佳收益。
3. 使用本分支 Python 标准库脚本，先 dry-run：
   python3 ops/vps-control/export-backtest-research.py --select ma_trend_research_v0=RUN_ID_1=/actual/trend/run --select oversold_reversion_v0=RUN_ID_2=/actual/reversal/run --archive /actual/archive
   每个策略必须使用独立的 --select 参数，指定确切运行 ID 和路径。必须同时提供 MA20/50 与超跌反转，包括亏损结果。
4. 核对来源 run ID、日期、实际配置、绩效与研究报告一致，再附加 --publish，原子写入 archive/backtest-publication/v1/results.json。目录需允许 web 容器 uid 10001 读取；仅发布派生结果，不发布原始数据、密钥或日志。
5. 部署已通过 CI 的 web 镜像，通过站点密码登录分别访问 /backtest?strategy=ma_trend_research_v0 和 /backtest?strategy=oversold_reversion_v0，核对收益、回撤、月度记录、期末持仓、策略切换及无数据页面。
6. 回滚：移走 results.json（保留审计副本），页面安全退回待发布。无 DB migration、无新服务、无回测执行任务、无生产发布自动触发。

## 限制
- 初始适配仅支持已核实源码的 BT05 技术策略结构，不保证实际 VPS 的其它研究产物兼容。
- 不构造基准；无独立基准数据时明确缺失。交易表显示最近 200 笔普通平仓，不代表退市结算明细；期末持仓不等同于历史权重分析。
- 不支持参数运行、不使用当前策略默认参数冒充实际运行参数。左侧仍可导出独立配置草稿。
- 正式认证保持 false；历史证券资格、公司行为及成本、数据质量和样本外验证仍需独立验收。
- JSON publication is intentionally local to the existing archive mount. No raw market data or engine checkpoint is served.

- 不用当前策略注册表版本冒充历史版本：运行 ID 与实际代码文件 SHA-256 作为追溯标识。

## Explicit initial run selection (research, not recommended parameters)
- MA20/50: I4 reference run d8af2c38be6ba48038cebcd816ba563afb286cc0780338c7f7a3a9bd3fb3d36d, hold 10 / max positions 5 / stop 5%, control issue #143. Severe losses must remain visible.
- Oversold: control issue #161, run a2445b83ea651d15f655e9ca9d7f655bc9281d7bf35849107e2a5941768b474a, min daily signal density 10 / exposure cap 40%; parameter experiment, not independent out-of-sample validation. Not a like-for-like parameter comparison.
- The source paths and IDs are fixed in ops/research/audit-backtest-publication.py. Its generic-worker receipt validates both without modifying production.
- Publishing requires explicit --select STRATEGY=RUN_ID=ABSOLUTE_RUN_DIRECTORY for each strategy. No automatic selection by highest return.
