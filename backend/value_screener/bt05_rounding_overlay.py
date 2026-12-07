"""Independent provisional corporate action reconciliation overlay.
Only explicitly reported cash terms and exact cent-rounded factor intervals.
The original archived candidate file is never modified.
"""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from math import isfinite
from .bt05_dividend_reconcile import equivalent_implementation,number
from .bt05_dividend_capture import identity,parse_day

def repair(row, inventory, raw, sessions, withholding, rejection=None,zero_evidence=None):
    def reject(reason):
        if rejection is not None:rejection.append(reason)
        return None
    if row["kind"]!="blocked" or inventory["candidate_id"]!=row["id"]:
        raise ValueError("candidate mismatch")
    if inventory["gap_sessions"] or inventory["raw_rows"]!=len(raw):
        return reject("GAP_OR_ROW_COUNT")
    selected, hashes=equivalent_implementation(raw)
    if selected is None or not hashes:
        return reject("NO_EQUIVALENT_IMPLEMENTATION")
    try:
        phase="CASH_OR_TOTAL_SHARES"
        gross=number(selected["cash_div_tax"])
        shares=number(selected["stk_div"])
        phase="EVENT_DATES"
        day=date.fromisoformat(row["ex"])
        prior=sessions[sessions.index(day)-1]
        if sessions.index(day)==0 or parse_day(selected["record_date"])!=prior:
            return reject("RECORD_DATE")
        imp=parse_day(selected["imp_ann_date"])
        if imp is None or imp>prior or (gross==0 and shares==0):
            return reject("IMPLEMENTATION_DATE_OR_ZERO_EVENT")
        pay=parse_day(selected["pay_date"])
        listing=parse_day(selected["div_listdate"])
        if gross>0 and (pay is None or pay<day):return reject("PAY_DATE")
        if shares>0:
            if listing is None or listing<day or listing not in sessions:return reject("LIST_DATE")
            phase="SHARE_COMPONENT_FIELDS"
            # Require explicit component values; do not assume null is zero.
            if abs(number(selected["stk_bo_rate"])+number(selected["stk_co_rate"])-shares)>1e-8:return reject("SHARE_COMPONENT_MISMATCH")
        elif any(selected[k] is not None and number(selected[k])!=0 for k in ("stk_bo_rate","stk_co_rate")):
            return reject("ZERO_SHARE_COMPONENT_MISMATCH")
        phase="MARKET_FACTORS"
        p=number(inventory["prior_close"]); before=number(inventory["before_factor"]);after=number(inventory["after_factor"])
        if not 0<=gross<p or before<=.00005 or after<=.00005:return reject("INVALID_FACTOR_OR_PRICE")
        if not isfinite(withholding) or not 0<=withholding<=1:return reject("WITHHOLDING")
        expected=p*(1+shares)/(p-gross)
        q=((Decimal(str(p))-Decimal(str(gross)))/(1+Decimal(str(shares)))).quantize(Decimal(".01"),rounding=ROUND_HALF_UP)
        if q<=0:return reject("NONPOSITIVE_ROUNDED_PRICE")
        rounded=p/float(q); observed=after/before
        if not (after-.00005)/(before+.00005)<=rounded<=(after+.00005)/(before-.00005):return reject("ROUNDING_INTERVAL")
        # Retain the existing loader tolerance, so candidates cannot bypass it.
        if abs(observed-expected)>max(.005*max(abs(observed),abs(expected)),1e-6):return reject("ORIGINAL_LOADER_TOLERANCE")
        zero=abs(observed-1)<=1e-9
        if zero:
            if zero_evidence is None:return reject("ZERO_FACTOR_CHANGE")
            evidence,eh=zero_evidence
            if (evidence["classification"]!="SUBCENT_CASH_ROUNDS_TO_PRIOR_CLOSE"
                or not 0<gross<=.005 or shares!=0 or before!=after or float(q)!=p
                or any(evidence[k]!=v for k,v in (("gross_cash",gross),("share_rate",shares),("prior_close",p),
                    ("factor_before",before),("factor_after",after),("rounded_reference_price",float(q))))):
                return reject("ZERO_FACTOR_EVIDENCE_MISMATCH")
        result={"code":row["code"],"ex":row["ex"],"kind":("cash_bonus_same_day" if listing==day else "cash_bonus_delayed") if shares else "cash_only",
                "record":prior.isoformat(),"pay":(pay or day).isoformat(),"shares_tradable_on":listing.isoformat() if shares else None,
                "cash_per_old_share_gross":gross,"cash_per_old_share_net":gross*(1-withholding),"share_multiplier":1+shares,
                "factor_before":before,"factor_after":after,"factor_ratio_expected":expected,"factor_ratio_observed":observed,
                "source_ref":row["source_ref"],"raw_row_sha256":identity(selected),"original_blocked_id":row["id"],
                "repair_policy":"explicit_terms_cent_rounding_interval_not_certified"}
        if zero:
            result.update(repair_policy="explicit_subcent_cash_unchanged_factor_not_certified",prior_close=p,zero_factor_evidence_sha256=eh)
        result["id"]=identity(result)
        return result
    except (ValueError,TypeError,KeyError,ArithmeticError):
        return reject("INVALID_OR_MISSING_"+phase)
