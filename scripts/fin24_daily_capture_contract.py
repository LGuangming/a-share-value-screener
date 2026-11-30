"""Shared immutable daily financial archive contract (no network dependency)."""
from datetime import date,datetime
from pathlib import Path
import re
import json
import hashlib
from zoneinfo import ZoneInfo

ROOT="_incremental/financial"
SCHEMA="fin24-daily-financial-capture-v1"
KINDS=("balancesheet","income","cashflow","fina_indicator","disclosure_date")
CODE=re.compile(r"(60[0135][0-9]{3}[.]SH|00[0123][0-9]{3}[.]SZ)")
SHA=re.compile(r"[a-f0-9]{64}")
COMMON="ts_code ann_date f_ann_date end_date report_type comp_type end_type update_flag"
FIELDS={
    "balancesheet":COMMON+" total_assets total_liab total_cur_assets total_cur_liab total_hldr_eqy_exc_min_int total_hldr_eqy_inc_min_int inventories total_share minority_int money_cap accounts_receiv prepayment oth_cur_assets",
    "income":COMMON+" revenue oper_cost n_income n_income_attr_p total_profit fin_exp_int_exp ebit ebitda income_tax operate_profit",
    "cashflow":COMMON+" n_cashflow_act c_pay_acq_const_fiolta free_cashflow n_incr_cash_cash_equ n_cashflow_inv_act n_cash_flows_fnc_act eff_fx_flu_cash c_cash_equ_end_period c_cash_equ_beg_period",
    "fina_indicator":"ts_code ann_date end_date update_flag roe roe_dt roa npta roic",
    "disclosure_date":"ts_code ann_date end_date pre_date actual_date",
}
FIELDS={k:tuple(v.split()) for k,v in FIELDS.items()}

def require(ok,msg):
    if not ok:raise ValueError(msg)

def day(value):
    require(isinstance(value,str) and re.fullmatch(r"[0-9]{8}",value),"invalid compact date")
    return date.fromisoformat(value[:4]+"-"+value[4:6]+"-"+value[6:])

def identity(doc):
    require(doc.get("schema")==SCHEMA and doc.get("status")=="complete_requested_tasks_not_coverage_certified"
        and doc.get("provider")=="Tushare official per-symbol" and doc.get("currency")=="CNY"
        and doc.get("financial_amount_unit")=="RMB yuan"
        and doc.get("coverage_certified") is False and doc.get("pit_certified") is False
        and doc.get("production_published") is False,"invalid daily finance commit")
    d=date.fromisoformat(doc["capture_date"])
    require(d.isoformat()==doc["capture_date"] and SHA.fullmatch(doc["plan_sha256"]),"invalid capture identity")
    t=datetime.fromisoformat(doc["captured_at_utc"])
    require(t.tzinfo is not None and t.astimezone(ZoneInfo("Asia/Shanghai")).date()==d,"invalid capture timestamp")
    require(set(doc["files"])==set(KINDS),"daily capture file grid")
    for api,info in doc["files"].items():
        require(info["file"]==api+".jsonl.gz" and SHA.fullmatch(info["sha256"])
            and type(info["bytes"]) is int and info["bytes"]>0
            and type(info["rows"]) is int and info["rows"]>=0
            and info["fields"]==list(FIELDS[api]),"invalid daily capture file entry")
    plan=doc["plan"]
    encoded=json.dumps(plan,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()+b"\n"
    require(hashlib.sha256(encoded).hexdigest()==doc["plan_sha256"] and
        plan["schema"]=="fin24-daily-financial-plan-v1" and plan["config"]["asof"]==d.isoformat(),
        "plan identity mismatch")
    require(plan["config"]["fields"]=={k:list(v) for k,v in FIELDS.items()} and
        len(plan["tasks"])==len(doc["tasks"]),"task grid mismatch")
    counts={k:0 for k in KINDS}
    counts["disclosure_date"]=plan["disclosure_rows"]
    seen=set()
    for t,r in zip(plan["tasks"],doc["tasks"]):
        key=(t["code"],t["period"],t["api"])
        require(t["api"] in KINDS[:-1] and CODE.fullmatch(t["code"]) and key not in seen
            and day(t["period"])<d,"invalid task identity")
        seen.add(key)
        require(all(r.get(k)==v for k,v in t.items()) and SHA.fullmatch(r["response_sha256"])
            and type(r["rows"]) is int and 0<=r["rows"]<100,"invalid task receipt")
        stamp=datetime.fromisoformat(r["captured_at_utc"])
        require(stamp.tzinfo is not None and stamp.astimezone(ZoneInfo("Asia/Shanghai")).date()==d and stamp<=t_capture(doc),"task timestamp mismatch")
        counts[t["api"]]+=r["rows"]
    require(all(counts[k]==doc["files"][k]["rows"] for k in KINDS),"daily task row totals mismatch")
    return Path(ROOT)/("day="+d.strftime("%Y%m%d"))/("batch="+doc["plan_sha256"])

def t_capture(doc):
    return datetime.fromisoformat(doc["captured_at_utc"])

def rows_valid(api,rows,period,code=None):
    require(isinstance(rows,list) and len(rows)<(6000 if api=="disclosure_date" else 100),"possible provider truncation")
    for row in rows:
        require(isinstance(row,dict) and set(FIELDS[api])<=set(row),"missing requested fields in response")
        require(row["end_date"]==period and isinstance(row["ts_code"],str)
            and re.fullmatch(r"[0-9]{6}[.](SH|SZ|BJ)",row["ts_code"]),"wrong response grain")
        if code is not None:require(row["ts_code"]==code,"wrong response code")
    return rows

def validate_commit(path,doc):
    relative=identity(doc)
    require(path.name=="commit.json" and path.parent.name==relative.name
        and path.parent.parent.name==relative.parent.name,"daily commit path mismatch")
    return relative
