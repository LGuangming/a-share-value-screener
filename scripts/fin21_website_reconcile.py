"""FIN21-H: read-only comparison of an explicitly pinned website export.
No database credentials, connection, production writes or publication.
"""
import argparse
from collections import Counter
from contextlib import closing
import csv
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re

try:
    from . import fin20_archive as a
    from .fin21_acceptance import load
    from .fin19_standardize import digest
    from .fin21_latest import CODE_PATTERN
except ImportError:
    import fin20_archive as a
    from fin21_acceptance import load
    from fin19_standardize import digest
    from fin21_latest import CODE_PATTERN

# Same provider definitions only. Independent PB/PE are intentionally excluded.
FIELDS = {
    "revenue_ytd": ("financial_metrics", "revenue_ytd", "financial", "0.01"),
    "parent_profit_ytd": ("financial_metrics", "parent_profit_ytd", "financial", "0.01"),
    "net_profit_ytd": ("financial_metrics", "net_profit_ytd", "financial", "0.01"),
    "operating_cashflow_ytd": ("financial_metrics", "operating_cashflow_ytd", "financial", "0.01"),
    "close_cny": ("valuation_metrics", "close_cny", "market", "0.00000001"),
    "market_cap_cny": ("valuation_metrics", "market_cap_cny", "market", "0.01"),
    "provider_pb": ("valuation_metrics", "provider_pb", "market", "0.00000001"),
    "provider_pe_ttm": ("valuation_metrics", "provider_pe_ttm", "market", "0.00000001"),
}
HEADER = ("code", "field", "observation_date", "value", "top_count")
OUTPUT_HEADER = ("code", "field", "fin21_date", "website_date", "fin21_value",
                 "website_value", "status", "absolute_difference", "absolute_tolerance",
                 "website_top_count")

def number(v):
    if v is None or str(v).strip() == "":
        return None
    try:
        n = Decimal(str(v))
    except InvalidOperation:
        raise ValueError("invalid numeric value")
    if not n.is_finite():
        raise ValueError("nonfinite numeric value")
    return n

def iso(v):
    from datetime import date
    if v is None or str(v) == "":
        return None
    s = str(v)
    if re.fullmatch("[0-9]{8}", s):
        s = s[:4]+"-"+s[4:6]+"-"+s[6:]
    if not re.fullmatch("[0-9]{4}-[0-9]{2}-[0-9]{2}", s):
        raise ValueError("invalid observation date")
    return date.fromisoformat(s).isoformat()

def classify(fin, web, field):
    if fin is None:
        return "website_only_code", None
    if web is None:
        return "fin21_only_code", None
    fd, fv = fin
    wd, wv, count = web
    if count > 1:
        return "website_ambiguous_latest", None
    if count == 0:
        return "website_observation_missing", None
    if fd != wd:
        return "report_period_difference" if FIELDS[field][2] == "financial" else "market_date_difference", None
    if fd is None:
        return "no_comparable_date", None
    if fv is None and wv is None:
        return "both_missing", None
    if fv is None:
        return "fin21_value_missing", None
    if wv is None:
        return "website_value_missing", None
    diff = abs(fv-wv)
    return ("match" if diff <= Decimal(FIELDS[field][3]) else "value_difference"), diff

def read_website(path):
    rows = {}
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        if tuple(reader.fieldnames or ()) != HEADER:
            raise ValueError("website export header mismatch")
        for r in reader:
            if None in r or any(v is None for v in r.values()):
                raise ValueError("malformed website export row")
            code, field = r["code"], r["field"]
            if not re.fullmatch(CODE_PATTERN, code) or field not in FIELDS:
                raise ValueError("unexpected website code or field")
            key = (code, field)
            if key in rows:
                raise ValueError("duplicate website key")
            count = int(r["top_count"])
            if count < 0:
                raise ValueError("negative website count")
            d, v = iso(r["observation_date"]), number(r["value"])
            if (count == 0 and (d is not None or v is not None)) or (count > 0 and d is None):
                raise ValueError("inconsistent website date/count")
            if count > 1 and v is not None:
                raise ValueError("ambiguous website value not suppressed")
            rows[key] = (d, v, count)
    if not rows:
        raise ValueError("empty website export")
    if len(rows) != len({key[0] for key in rows}) * len(FIELDS):
        raise ValueError("incomplete website field grid")
    return rows

def reconcile(root, approve, website, website_sha, output):
    root, website, output = (p.resolve() for p in (root, website, output))
    a.separate(output, root)
    if output == website or output in website.parents:
        raise ValueError("output overlaps website evidence")
    doc = load(root, approve)
    if digest(website) != website_sha:
        raise ValueError("website export approval mismatch")
    web = read_website(website)
    fin = {}
    with closing(a.connection()) as con:
        for field, (table, col, scope, _) in FIELDS.items():
            date_col = "period" if scope == "financial" else "market_date"
            path = str(root / (table+".parquet"))
            data = con.execute(f"SELECT code,{date_col},{col} FROM read_parquet(?)", [path]).fetchall()
            if len(data) != doc["codes"]:
                raise ValueError("FIN21 code count mismatch")
            for code, d, v in data:
                key = (code, field)
                if key in fin or not re.fullmatch(CODE_PATTERN, code):
                    raise ValueError("invalid FIN21 key")
                fin[key] = (iso(d), number(v))
    if len(fin) != doc["codes"]*len(FIELDS):
        raise ValueError("FIN21 field grid mismatch")
    stats = Counter()
    field_stats = Counter()
    result = []
    for code, field in sorted(fin.keys() | web.keys()):
        f, w = fin.get((code, field)), web.get((code, field))
        status, diff = classify(f, w, field)
        stats[status] += 1
        field_stats[(field, status)] += 1
        result.append((code, field, f[0] if f else None, w[0] if w else None,
                       f[1] if f else None, w[1] if w else None, status, diff,
                       FIELDS[field][3], w[2] if w else None))
    # Recheck both pinned inputs before creating the review artifacts.
    load(root, approve)
    if digest(website) != website_sha:
        raise ValueError("website export changed")
    output.mkdir(parents=True, exist_ok=False)
    path = output/"reconciliation.csv"
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(OUTPUT_HEADER)
        writer.writerows(result)
    report = {"state": "fin21_website_reconciliation_review", "fin21_manifest_sha256": approve,
              "website_export_sha256": website_sha, "fin21_asof": doc["asof"],
              "fin21_market_date": doc["market_date"], "fin21_codes": doc["codes"],
              "website_codes": len({key[0] for key in web}),
              "rows": len(result), "status_counts": dict(sorted(stats.items())),
              "by_field": [{"field": f, "status": s, "count": n} for (f,s),n in sorted(field_stats.items())],
              "reconciliation_sha256": digest(path), "production_published": False,
              "pit_certified": False, "website_live_parity_certified": False,
              "limitations": ["compares supplied export, not live database",
                  "different report periods or market dates are not numerical mismatches",
                  "same-date differences require source version and formula review",
                  "website tie selection is not deterministic; tied values suppressed",
                  "absolute tolerances are explicit review thresholds, not materiality conclusions"]}
    (output/"report.json").write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
    print("FIN21_H_REVIEW", output, flush=True)
    return report

def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("root", "website", "output"):
        p.add_argument("--"+key, type=Path, required=True)
    p.add_argument("--approve", required=True)
    p.add_argument("--website-sha", required=True)
    x = p.parse_args()
    reconcile(x.root, x.approve, x.website, x.website_sha, x.output)

if __name__ == "__main__":
    main()
