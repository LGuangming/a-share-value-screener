"""FIN24-A: produce a pinned, read-only website financial interface snapshot."""
import argparse
from contextlib import closing
from decimal import Decimal
import json
import math
from pathlib import Path
import re
import tempfile
try:
    from . import fin20_archive as a
    from . import fin21_latest as latest
    from .fin21_acceptance import load
    from .fin19_standardize import digest
except ImportError:
    import fin20_archive as a
    import fin21_latest as latest
    from fin21_acceptance import load
    from fin19_standardize import digest

MARKET_FIELDS=("close_cny","market_cap_cny","market_shares","provider_pb",
    "provider_pe_ttm","parent_equity_cny","pb_cap_to_reported_equity",
    "pe_latest_ttm","cap_to_positive_ncav","fcf_yield")
SCHEMA="fin24-financial-reader-v1"

def json_number(value):
    """Convert DuckDB numerics to the JS number contract, without silent loss.
    Decimal values must round-trip through the shortest decimal float string.
    Integers outside JS safe range are not accepted by this v1 projection.
    """
    if value is None:
        return None
    if isinstance(value,bool):
        raise ValueError("boolean in numeric field")
    if isinstance(value,int):
        if abs(value)>2**53-1:
            raise ValueError("integer exceeds JavaScript safe range")
        return value
    if isinstance(value,Decimal):
        if not value.is_finite():
            raise ValueError("nonfinite decimal")
        converted=float(value)
        if not math.isfinite(converted) or Decimal(str(converted))!=value:
            raise ValueError("decimal cannot round-trip through JSON number")
        if value==value.to_integral_value() and abs(value)>2**53-1:
            raise ValueError("integer exceeds JavaScript safe range")
        return converted
    if isinstance(value,float) and math.isfinite(value):
        if value.is_integer() and abs(value)>2**53-1:
            raise ValueError("integer exceeds JavaScript safe range")
        return value
    raise ValueError("invalid numeric field")

def build(root,approve,output):
    root,output=root.resolve(),output.resolve()
    a.separate(output,root)
    doc=load(root,approve)
    rows={}
    with closing(a.connection()) as con:
        def read(name):
            return "read_parquet("+a.literal(root/(name+".parquet"))+")"
        for code,period,ctype,selection in con.execute(
            "SELECT code,period,comp_type,selection_status FROM "+read("financial_metrics")+" ORDER BY code").fetchall():
            if code in rows or not re.fullmatch(latest.CODE_PATTERN,code):
                raise ValueError("invalid financial reader code grain")
            rows[code]={"code":code,"period":period,"company_type":ctype,
                        "selection_status":selection,"metrics":{},"statements":{}}
        def row(code):
            if code not in rows:
                raise ValueError("unexpected code")
            return rows[code]
        for code,metric,value,status,unit in con.execute(
            'SELECT code,metric,"value",status,unit FROM '+read("financial_metric_detail")).fetchall():
            r=row(code)["metrics"]
            if metric not in latest.METRICS or metric in r or not status:
                raise ValueError("invalid metric grain")
            if (status=="ok") != (value is not None):
                raise ValueError("invalid metric value/status")
            r[metric]={"value":json_number(value),"status":status,"unit":unit}
        for code,api,status,group,candidate in con.execute(
            "SELECT code,api,statement_status,group_id,candidate_date FROM "+read("financial_statements")).fetchall():
            r=row(code)["statements"]
            if api not in latest.APIS or api in r:
                raise ValueError("invalid statement grain")
            r[api]={"status":status,"group_id":str(group) if group is not None else None,
                    "candidate_date":candidate}
        for code,d,market_status,has_price,has_basic,*values in con.execute(
            "SELECT code,market_date,market_status,has_price,has_daily_basic,"+
            ",".join(MARKET_FIELDS)+" FROM "+read("valuation_metrics")).fetchall():
            r=row(code)
            if "market" in r or d.isoformat()!=doc["market_date"]:
                raise ValueError("invalid market grain/date")
            r["market"]={"date":d.isoformat(),"status":market_status,"has_price":has_price,
                "has_daily_basic":has_basic,**dict(zip(MARKET_FIELDS,map(json_number,values)))}
        for code,n,bad,ok,unavailable in con.execute(
            "SELECT code,check_count,outside_tolerance,within_tolerance,unavailable FROM "+read("financial_quality")).fetchall():
            r=row(code)
            if "quality" in r or n!=bad+ok+unavailable:
                raise ValueError("invalid quality grain/count")
            r["quality"]={"checks":json_number(n),"outside_tolerance":json_number(bad),"within_tolerance":json_number(ok),"unavailable":json_number(unavailable)}
    if not rows or len(rows)!=doc["codes"]:
        raise ValueError("financial reader universe mismatch")
    for r in rows.values():
        if set(r["metrics"])!=set(latest.METRICS) or set(r["statements"])!=set(latest.APIS) or not {"market","quality"}<=r.keys():
            raise ValueError("incomplete financial reader row")
    load(root,approve)
    output.parent.mkdir(parents=True,exist_ok=True)
    tmp=Path(tempfile.mkdtemp(prefix=".fin24-a-",dir=output.parent))
    data={"schema":SCHEMA,"fin21_manifest_sha256":approve,"asof":doc["asof"],
          "market_date":doc["market_date"],"formula_version":doc["formula_version"],
          "pit_certified":False,"production_published":False,"codes":len(rows),
          "rows":list(rows.values())}
    path=tmp/"financial.json"
    path.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(",",":"))+"\n",encoding="utf-8")
    manifest={"schema":SCHEMA,"source_manifest_sha256":approve,"codes":len(rows),
              "files":{"financial.json":a.file_info(path)},"production_published":False}
    (tmp/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
    if output.exists():
        raise ValueError("output appeared")
    tmp.rename(output)
    print("FIN24_A_STAGED",output,flush=True)
    print("FIN24_A_FINANCIAL_SHA256",manifest["files"]["financial.json"]["sha256"],flush=True)
    return manifest

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("root","output"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--approve",required=True)
    x=p.parse_args()
    build(x.root,x.approve,x.output)

if __name__=="__main__":
    main()
