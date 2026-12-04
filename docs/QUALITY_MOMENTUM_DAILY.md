# Quality momentum daily research screen v0.2.0

The existing technical daily publish entrypoint computes the two technical screens first, then independently attempts quality momentum. It reuses verified 120-session price/factor archives; quality requires 61 consecutive valid sessions. A quality failure does not replace the previous quality pointer or invalidate the technical result. The web reader rejects any pointer whose trading date differs from the latest successful market refresh.

## Initial research parameters

- Universe: current non-ST SH/SZ mainboard, listing age at least 120 sessions; excludes bank, securities, insurance and diversified finance industries.
- Same comparable financial reporting period for balance sheet, income and cash flow; all disclosures must precede the trading date. Calendar convention: January-April use prior Q3, May-August current Q1, September-October H1, November-December Q3.
- Four equal-weight cross-sectional percentile ranks: cumulative net profit/assets, cumulative operating cash flow/assets, 1/PB and 60-session adjusted return. Ties receive average percentile; final rank ties use stock code.
- Positive PB and assets; missing data is excluded, not zero-filled. 20-session average turnover amount >= CNY 50 million. Select the top 20% (rounded up) by composite rank, then require positive profit, operating cash flow and momentum.
- Financial inputs use the existing PostgreSQL financial_reports reader, with a separate snapshot source label. Verify actual coverage and reconciliation to FIN24 before formal certification; this is not a substitute for the historical PIT dataset.
- No orders, execution certification or performance claims. The 20-session rebalance period is a future backtest parameter, not a daily screen holding rule.

## Acceptance

Run a read-only preview in the existing worker environment:

```sh
python -m value_screener.quality_daily_screen
```

Review date, eligible / market-ready / financial-ready coverage and candidate count. With the existing authorized publication mechanism, the technical daily entrypoint will publish the independent quality snapshot. A zero-candidate result is valid only when inputs are successfully computed; missing input coverage is not a zero result. The strategy center and summary display only verified current-date publications. Review the quality result page and CSV before considering the feature accepted.
