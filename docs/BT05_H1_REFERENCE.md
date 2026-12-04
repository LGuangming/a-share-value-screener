# BT05-H1 full-period reference preparation

The historical baseline freezes the January 2025 strategy and execution
configuration. Start warmup on 2020-01-01; execution begins 2020-07-01
unless earlier verified warmup is added. This avoids an initial cold start
and does not claim first-half 2020 strategy returns.

Reuse the 30 existing annual reference slices, verified via the original
reference build. Independently compare every scheduled session against
annual SSE announcements (including 2020 Spring Festival extension).
Check exact pilot overlap for all three price indexes; only pilot samples
were independently compared, and full-period index levels are provider
assumptions. The preparation script emits an evidence document, not an
approval or a config mutation. A root operator must explicitly authorize
the wider collection schedule; retain 50 requests per task, 100 reserved
per China day, original receipts, one isolated collection lane. Do not
perform network requests during offline reference preparation or CI.

The full dividend archive remains incomplete until verified by audit.
Cash-only provider candidates remain research assumptions; unsupported
corporate actions must stop affected holdings, not be silently excluded
after seeing returns. No production publication or automatic parameter
selection. Use independent annual benchmark evidence when available.
