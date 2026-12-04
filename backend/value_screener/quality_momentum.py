"""Pure, deterministic daily quality/momentum research rules.

No future prices, missing-value imputation, trading orders or backtest claims.
All statements must be consolidated, disclosed before the signal day and from
one comparable reporting period. The database reader enforces disclosure dates.
"""
from __future__ import annotations

from collections import deque
from datetime import date
from math import ceil, isfinite

QUALITY = "quality_momentum_v0"
VERSION = "0.2.0"
MOMENTUM_SESSIONS = 60
MIN_AMOUNT = 50_000_000
TOP_FRACTION = 0.20
FINANCIAL_INDUSTRIES = {"银行", "证券", "保险", "多元金融"}


def number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        x = float(value)
        return x if isfinite(x) else None
    except (TypeError, ValueError, OverflowError):
        return None


def comparable_period(day):
    """Conservative default calendar, not a claim of disclosure completeness."""
    if day.month <= 4:
        return date(day.year - 1, 9, 30)
    if day.month <= 8:
        return date(day.year, 3, 31)
    if day.month <= 10:
        return date(day.year, 6, 30)
    return date(day.year, 9, 30)


def market_factors(rows, metadata, dates):
    """Sorted (code, day, close, volume, amount in kCNY, adjustment factor)."""
    index = {day: i for i, day in enumerate(dates)}
    end = dates[-1]
    current = None
    last = -1
    tail = deque(maxlen=MOMENTUM_SESSIONS + 1)
    result = {}
    for code, day, close, volume, amount, factor in rows:
        if code not in metadata or day not in index:
            continue
        if current != code:
            if current is not None and code <= current:
                raise ValueError("Unordered quality input codes")
            current, last = code, -1
            tail.clear()
        i = index[day]
        if i <= last:
            raise ValueError("Duplicate or unordered quality observation")
        if i != last + 1:
            tail.clear()
        last = i
        c, v, a, f = map(number, (close, volume, amount, factor))
        if any(x is None for x in (c, v, a, f)) or min(c, v, f) <= 0 or a < 0:
            tail.clear()
            continue
        adjusted = c * f
        if not isfinite(adjusted) or adjusted <= 0:
            tail.clear()
            continue
        tail.append((adjusted, a * 1000))
        if day == end and len(tail) == MOMENTUM_SESSIONS + 1:
            avg = sum(x[1] for x in list(tail)[-20:]) / 20
            ret = adjusted / tail[0][0] - 1
            if isfinite(avg) and isfinite(ret):
                result[code] = {"price": c, "momentum60": ret, "amount20_yuan": avg}
    return result


def percentile(values):
    """Higher is better; ties use average ranks, independent of input order."""
    ordered = sorted(values.items(), key=lambda x: (x[1], x[0]))
    n = len(ordered)
    out = {}
    i = 0
    while i < n:
        j = i + 1
        while j < n and ordered[j][1] == ordered[i][1]:
            j += 1
        rank = (i + j - 1) / (2 * (n - 1)) if n > 1 else 0.5
        for k in range(i, j):
            out[ordered[k][0]] = rank
        i = j
    return out


def calculate(day, metadata, market, financial):
    period = comparable_period(day)
    eligible = {code: m for code, m in metadata.items()
                if m.get("industry") not in FINANCIAL_INDUSTRIES}
    ready = {}
    for code, identity in eligible.items():
        m, f = market.get(code), financial.get(code)
        if not m or not f:
            continue
        if f.get("report_date") != period or f.get("income_end_date") != period or f.get("cashflow_end_date") != period:
            continue
        if not isinstance(f.get("ann_date"), date) or not period <= f["ann_date"] < day:
            continue
        b, inc, cf, q = (f.get(k) or {} for k in ("balance", "income", "cashflow", "quote"))
        assets, profit, cash, pb = map(number, (b.get("total_assets"), inc.get("n_income"), cf.get("n_cashflow_act"), q.get("pb")))
        if any(x is None for x in (assets, profit, cash, pb)) or assets <= 0 or pb <= 0:
            continue
        if m["amount20_yuan"] < MIN_AMOUNT:
            continue
        roa, cfa, book_yield = profit/assets, cash/assets, 1/pb
        if not all(isfinite(x) for x in (roa, cfa, book_yield)):
            continue
        ready[code] = dict(ts_code=code, name=identity["name"], industry=identity.get("industry"),
                           **m, roa_ytd=roa, cashflow_assets_ytd=cfa, pb=pb,
                           book_yield=book_yield, report_date=period.isoformat())
    if not ready:
        raise RuntimeError("No comparable complete quality-factor inputs; refuse empty publication")
    keys = ("roa_ytd", "cashflow_assets_ytd", "book_yield", "momentum60")
    ranks = {key: percentile({c: r[key] for c, r in ready.items()}) for key in keys}
    for code, row in ready.items():
        row["score"] = sum(ranks[k][code] for k in keys) / len(keys)
    ranked = sorted(ready.values(), key=lambda r: (-r["score"], r["ts_code"]))
    limit = ceil(len(ranked) * TOP_FRACTION)
    candidates = [r for r in ranked[:limit] if r["roa_ytd"] > 0 and r["cashflow_assets_ytd"] > 0 and r["momentum60"] > 0]
    return candidates, {"eligible": len(eligible), "market_ready": sum(c in market for c in eligible),
                        "ready": len(ready), "rank_cutoff_count": limit}
