# BT05-G: provider-assumption pilot (not independently reviewed)

Operator elected to skip remaining independent dividend review and proceed
with an engineering backtest. This narrow opt-in consumes the exact original
candidate file using --actions and --provider-candidate-sha256. It never
writes a fake reviewed ledger. Only cash-only candidates meeting the original
factor check are supported; unresolved blocked events stay blocked and
unknown factor changes on held securities still stop execution. No bonus,
rights, fractional, or delayed share handling added. Default reviewed mode
unchanged; grid/walk-forward do not opt in implicitly. Preflight validates
candidate/calendar/market/security/dividend receipt scope. Run and summary
record the provider-assumption policy, exact hash and fixed withholding.
Run preflight before executing; no certification or production publication.
The previous 27 announcement checks remain separate evidence, not a claim
all 106 events independently reviewed. Jan 2 empty response remains a limitation.
