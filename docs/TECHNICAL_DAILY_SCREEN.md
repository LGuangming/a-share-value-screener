# 技术策略每日研究选股 MVP

本功能沿用 research/technical-strategies-v1 的 technical_strategies.py 规则。
独立研究预筛，未通过 BT05 全历史回测、历史股票池或执行资格认证。
不修改现有 PostgreSQL schema，不写入 Net-Net、不改变 FIN24 指针。

## 验收和启用

在使用已审核的新 worker 镜像、生产相同归档挂载和数据库连接的环境中，先执行：
    python -m value_screener.technical_daily_screen
确认日期、两套策略候选数和覆盖率后再执行：
    python -m value_screener.technical_daily_screen --publish

也可使用现有本地 worker 的 local_pipeline technical-screen 任务发布。
使用现有 market pipeline 的运营方，可在 worker 环境中设置
ASHARE_TECHNICAL_SCREEN=1 来启用每日市场归档后的增量研究筛选；
未设置时不影响生产日常流程。研究失败保留上一版快照，前端会拒绝将旧结果显示成新日期。

源为当前成功 market_refresh 日期的主板非ST股票、120个完整交易日增量行情及复权月度 reader，
按每个股票的行情缺口重置指标。上市日不晚于120日窗口起点。
成交额由千元转换为元，流动性门槛5000万元。
当前持有的证券身份是当日研究筛选条件，不作为历史时点证据。
RSI从120日窗口初始化，可能与全历史初始化结果存在小幅区别。
个股停牌/无成交、复权因子或行情缺失时不产生该日信号；不承诺次日可交易。
默认参数与现有 BT05 研究规则一致，候选按研究评分降序。
当前只支持2026年以来增量月度归档已覆盖120个交易日的日期；
缺失完整月份或市场日期时整体拒绝发布。支持跨2026年以后的年度。
首版仅接选股中心、交易观察；策略汇总、历史回测绩效、可调参数、实盘交易不启用。
