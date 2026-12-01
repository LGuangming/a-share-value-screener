"""FIN21-H2/H3: pinned, offline code/statement/PE exception worklists."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import csv
import json
import re
from pathlib import Path
import tempfile
try:
    from . import fin20_archive as a
    from . import fin21_latest as latest
    from .fin21_acceptance import load
    from .fin19_standardize import digest
    from .fin21_website_reconcile import FIELDS, OUTPUT_HEADER, iso, number
except ImportError:
    import fin20_archive as a
    import fin21_latest as latest
    from fin21_acceptance import load
    from fin19_standardize import digest
    from fin21_website_reconcile import FIELDS, OUTPUT_HEADER, iso, number

def read_review(root, approve, fin_sha, doc):
    p = root/"report.json"
    if digest(p) != approve:
        raise ValueError("H report approval mismatch")
    h = json.loads(p.read_text())
    if (h["state"] != "fin21_website_reconciliation_review"
        or h["fin21_manifest_sha256"] != fin_sha
        or h["fin21_codes"] != doc["codes"]
        or h["fin21_asof"] != doc["asof"] or h["fin21_market_date"] != doc["market_date"]):
        raise ValueError("H report identity mismatch")
    path = root/"reconciliation.csv"
    if digest(path) != h["reconciliation_sha256"]:
        raise ValueError("H reconciliation hash mismatch")
    rows = defaultdict(dict)
    with path.open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        if tuple(reader.fieldnames or ()) != OUTPUT_HEADER:
            raise ValueError("invalid H columns")
        for r in reader:
            if None in r or any(v is None for v in r.values()):
                raise ValueError("invalid H row")
            code, field = r["code"], r["field"]
            if field not in FIELDS or field in rows[code]:
                raise ValueError("invalid H key")
            rows[code][field] = r
    if not rows or any(set(v) != set(FIELDS) for v in rows.values()):
        raise ValueError("incomplete H grid")
    counts = Counter(r["status"] for fields in rows.values() for r in fields.values())
    by = Counter((f,r["status"]) for fields in rows.values() for f,r in fields.items())
    if (sum(counts.values()) != h["rows"] or dict(counts) != h["status_counts"]
        or by != Counter({(r["field"],r["status"]):r["count"] for r in h["by_field"]})):
        raise ValueError("H totals mismatch")
    return rows

def stock_evidence(con, snap, fin):
    sha = fin["snapshot_manifest_sha256"]
    if digest(snap/"manifest.json") != sha:
        raise ValueError("FIN20 snapshot identity mismatch")
    doc = a.manifest(snap)
    table = doc["layers"]["ledger"]["tables"]["versions"]
    files = [f for p in table["partitions"] for f in p["files"]]
    if not files:
        raise ValueError("missing version files")
    for f in files:
        a.check(a.safe(snap,f["path"]),f)
    latest.view(con,snap,doc,"ledger","versions")
    result = defaultdict(list)
    for code, vid, payload in con.execute(
        "SELECT code,id,payload FROM versions WHERE api='stock_basic'").fetchall():
        result[code].append((vid,json.loads(payload)))
    for f in files:
        a.check(a.safe(snap,f["path"]),f)
    if digest(snap/"manifest.json") != sha:
        raise ValueError("FIN20 snapshot changed")
    return result

def listing(records, asof):
    # Stock-basic observations are evidence, not a historical tradable universe.
    signatures = set()
    for _, p in records:
        try:
            signatures.add((str(p.get("list_status") or ""),iso(p.get("list_date")),iso(p.get("delist_date"))))
        except ValueError:
            return "invalid_stock_basic_dates", None, None, None
    if not signatures:
        return "no_stock_basic_evidence", None, None, None
    if len(signatures) != 1:
        return "conflicting_stock_basic_evidence", None, None, None
    status, listed, delisted = next(iter(signatures))
    if (not listed or (delisted and delisted < listed)
        or (status == "L" and delisted and delisted <= asof)):
        hint = "incomplete_or_conflicting_dates"
    elif listed > asof:
        hint = "list_date_after_cutoff"
    elif delisted and delisted <= asof:
        hint = "delist_date_on_or_before_cutoff"
    elif status == "L":
        hint = "reported_listed_not_tradability_certified"
    elif status == "D":
        hint = "reported_delisted_date_unconfirmed"
    elif status == "P":
        hint = "reported_paused_not_daily_suspension_evidence"
    else:
        hint = "unknown_list_status"
    return hint,status,listed,delisted

def pe_hint(row, profit, profit_status, has_basic):
    status = row["status"]
    if status == "website_value_missing":
        return "website_export_missing_provider_pe"
    if status != "both_missing":
        return status
    if not has_basic:
        return "no_fin21_daily_basic"
    if profit_status != "ok" or profit is None:
        return "provider_pe_missing_ttm_profit_unavailable"
    if profit <= 0:
        return "provider_pe_missing_nonpositive_fin21_ttm_profit"
    return "provider_pe_missing_positive_fin21_ttm_profit"

def write_csv(path, rows):
    if not rows:
        raise ValueError("empty worklist grid")
    with path.open("w",newline="",encoding="utf-8") as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

PROBE_HEADER=("code","observation_date","top_count","raw_state","column_state")
RAW_STATES={"raw_sql_null","raw_not_object","key_absent","json_null","numeric_text","invalid_numeric","no_observation","ambiguous"}
COLUMN_STATES={"column_absent","column_null","numeric_text","invalid_numeric","no_observation","ambiguous"}

def read_probe(path, sha):
    if digest(path)!=sha:
        raise ValueError("PE probe approval mismatch")
    rows={}
    with path.open(newline="",encoding="utf-8") as stream:
        reader=csv.DictReader(stream)
        if tuple(reader.fieldnames or ())!=PROBE_HEADER:
            raise ValueError("invalid PE probe header")
        for r in reader:
            if None in r or any(v is None for v in r.values()):
                raise ValueError("invalid PE probe row")
            code=r["code"]
            if code in rows or not re.fullmatch(latest.CODE_PATTERN,code):
                raise ValueError("invalid PE probe code")
            d,n=iso(r["observation_date"]),int(r["top_count"])
            raw,col=r["raw_state"],r["column_state"]
            if n<0 or raw not in RAW_STATES or col not in COLUMN_STATES:
                raise ValueError("invalid PE probe state")
            if (n==0 and (d is not None or raw!="no_observation" or col!="no_observation")
                or n>1 and (d is None or raw!="ambiguous" or col!="ambiguous")
                or n==1 and (d is None or raw in {"ambiguous","no_observation"} or col in {"ambiguous","no_observation"})):
                raise ValueError("inconsistent PE probe observation")
            rows[code]=(d,n,raw,col)
    if not rows or digest(path)!=sha:
        raise ValueError("empty or changed PE probe")
    return rows

def probe_hint(row, probe):
    if probe is None:
        return "probe_code_unavailable"
    d,n,raw,col=probe
    if d!=iso(row["website_date"]) or n!=1:
        return "probe_date_or_latest_count_not_comparable"
    if raw=="numeric_text":
        return "numeric_raw_key_now_present_recheck_original_export"
    if col=="numeric_text":
        return "numeric_dedicated_column_not_read_by_website"
    return "raw_"+raw+"_and_"+col

def build(root, fin_sha, review, review_sha, output, probe=None, probe_sha=None):
    root,review,output=(p.resolve() for p in (root,review,output))
    fin=load(root,fin_sha)
    snap=Path(fin["snapshot"]).resolve()
    a.separate(output,root,review,snap)
    rows=read_review(review,review_sha,fin_sha,fin)
    if (probe is None)!=(probe_sha is None):
        raise ValueError("PE probe path and approval required together")
    probe_rows={}
    if probe is not None:
        probe=probe.resolve()
        a.separate(output,probe)
        probe_rows=read_probe(probe,probe_sha)
    with closing(a.connection()) as con:
        evidence=stock_evidence(con,snap,fin)
        def read(name):
            return "read_parquet("+a.literal(root/(name+".parquet"))+")"
        data=con.execute("""SELECT f.code,f.period,f.selection_status,
          f.parent_profit_ttm,f.parent_profit_ttm_status,
          f.revenue_ytd_status,f.net_profit_ytd_status,f.parent_profit_ytd_status,
          f.operating_cashflow_ytd_status,v.has_price,v.has_daily_basic,v.market_status
          FROM """+read("financial_metrics")+" f JOIN "+read("valuation_metrics")+" v USING(code)").fetchall()
        statements=defaultdict(dict)
        for code,api,status in con.execute("SELECT code,api,statement_status FROM "+read("financial_statements")).fetchall():
            if api in statements[code]:
                raise ValueError("duplicate FIN21 statement")
            statements[code][api]=status
    lookup={r[0]:r[1:] for r in data}
    if len(data)!=len(lookup) or len(lookup)!=fin["codes"] or set(lookup)-set(rows):
        raise ValueError("FIN21 code grid mismatch")
    coverage=[]; pe=[]
    for code, fields in sorted(rows.items()):
        v=lookup.get(code)
        if v is None and any(r["status"]!="website_only_code" for r in fields.values()):
            raise ValueError("unexpected website-only code")
        if v is not None and set(statements[code])!=set(latest.APIS):
            raise ValueError("incomplete FIN21 statement grid")
        hint, status, listed, delisted=listing(evidence.get(code,[]),fin["asof"])
        missing_income=any(fields[f]["status"]=="website_observation_missing" for f in
                           ("revenue_ytd","net_profit_ytd","parent_profit_ytd"))
        missing_cash=fields["operating_cashflow_ytd"]["status"]=="website_observation_missing"
        coverage.append(dict(code=code,scope=fields["close_cny"]["status"] if fields["close_cny"]["status"] in
            ("fin21_only_code","website_only_code") else "both_codes",
            listing_hint=hint,list_status=status,list_date=listed,delist_date=delisted,
            stock_basic_version_ids=json.dumps([i for i,_ in evidence.get(code,[])]),
            fin21_period=v[0] if v else None,selection_status=v[1] if v else None,
            income_website_missing=missing_income,cashflow_website_missing=missing_cash,
            income_fin21_status=statements[code].get("income"),
            cashflow_fin21_status=statements[code].get("cashflow"),
            balance_fin21_status=statements[code].get("balancesheet"),
            revenue_status=v[4] if v else None,net_profit_status=v[5] if v else None,
            parent_profit_status=v[6] if v else None,operating_cashflow_status=v[7] if v else None,
            has_price=v[8] if v else None,has_daily_basic=v[9] if v else None,
            market_status=v[10] if v else None,
            close_reconciliation=fields["close_cny"]["status"]))
        r=fields["provider_pe_ttm"]
        pe.append(dict(code=code,reconciliation_status=r["status"],fin21_date=r["fin21_date"],
            website_date=r["website_date"],fin21_provider_pe=r["fin21_value"],website_provider_pe=r["website_value"],
            parent_profit_ttm=v[2] if v else None,parent_profit_ttm_status=v[3] if v else None,
            has_daily_basic=v[9] if v else None,
            diagnostic_hint=pe_hint(r,v[2] if v else None,v[3] if v else None,v[9] if v else False),
            probe_date=probe_rows.get(code,(None,None,None,None))[0],
            probe_raw_state=probe_rows.get(code,(None,None,None,None))[2],
            probe_column_state=probe_rows.get(code,(None,None,None,None))[3],
            probe_hint=probe_hint(r,probe_rows.get(code)) if probe is not None else "probe_not_supplied"))
    load(root,fin_sha)
    read_review(review,review_sha,fin_sha,fin)
    if probe is not None and digest(probe)!=probe_sha:
        raise ValueError("PE probe changed")
    output.parent.mkdir(parents=True,exist_ok=True)
    tmp=Path(tempfile.mkdtemp(prefix=".fin21-followup-",dir=output.parent))
    write_csv(tmp/"coverage.csv",coverage)
    write_csv(tmp/"pe_ttm.csv",pe)
    counts=lambda values:dict(sorted(Counter(values).items()))
    result={"state":"fin21_h2_h3_diagnostics","fin21_manifest_sha256":fin_sha,
        "h_report_sha256":review_sha,"codes":len(coverage),
        "scope_counts":counts(r["scope"] for r in coverage),
        "fin21_only_listing_hints":counts(r["listing_hint"] for r in coverage if r["scope"]=="fin21_only_code"),
        "website_income_missing_codes":sum(r["income_website_missing"] for r in coverage),
        "website_cashflow_missing_codes":sum(r["cashflow_website_missing"] for r in coverage),
        "website_both_reports_missing_codes":sum(r["income_website_missing"] and r["cashflow_website_missing"] for r in coverage),
        "website_either_report_missing_codes":sum(r["income_website_missing"] or r["cashflow_website_missing"] for r in coverage),
        "pe_diagnostic_counts":counts(r["diagnostic_hint"] for r in pe),
        "pe_probe_sha256":probe_sha,
        "website_missing_pe_probe_counts":counts(r["probe_hint"] for r in pe if r["reconciliation_status"]=="website_value_missing"),
        "files":{n:a.file_info(tmp/n) for n in ("coverage.csv","pe_ttm.csv")},
        "production_published":False,"pit_certified":False,"listing_certified":False,
        "limitations":["stock_basic observations are not daily listing/ST/suspension certification",
          "PE missing hints use FIN21 profit, not provider formula or causal proof",
          "optional PE probe is a new database observation, not the original H snapshot or proof of ETL cause"]}
    (tmp/"report.json").write_text(json.dumps(result,indent=2)+"\n")
    if output.exists():
        raise ValueError("output appeared")
    tmp.rename(output)
    print("FIN21_H2_H3_REVIEW",output,flush=True)
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("root","review","output"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--approve",required=True)
    p.add_argument("--review-sha",required=True)
    p.add_argument("--pe-probe",type=Path)
    p.add_argument("--pe-probe-sha")
    x=p.parse_args()
    build(x.root,x.approve,x.review,x.review_sha,x.output,x.pe_probe,x.pe_probe_sha)

if __name__=="__main__":
    main()
