"""Explicit, evidence-bound non-subscription rights issue research stress.

No new shares, payment, proceeds, or external capital. This is not general
rights settlement and does not authorize any other factor mismatch.
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from math import isclose,isfinite
from pathlib import Path
import json
from .technical_strategies import MAINBOARD
from .technical_research import sha256

POLICY="documented_rights_no_subscription_stress_not_certified"

@dataclass(frozen=True)
class RightsEvent:
    code:str
    record:date
    ex:date
    subscription_price:float
    offered_ratio:float
    old_capital:int
    new_shares:int
    listed:date
    record_close:float
    factor_before:float
    factor_after:float
    factor_basis:str
    source_ref:str
    candidate_id:str
    def __post_init__(self):
        if not MAINBOARD.fullmatch(self.code) or not self.record<self.ex<=self.listed:
            raise ValueError("Invalid rights event identity")
        if type(self.old_capital) is not int or type(self.new_shares) is not int or not 0<self.new_shares<=self.old_capital:
            raise ValueError("Invalid rights issue capital")
        if any(type(x) not in (float,int) or not isfinite(x) or x<=0 for x in
               (self.subscription_price,self.offered_ratio,self.record_close,self.factor_before,self.factor_after)):
            raise ValueError("Invalid rights event numbers")
        if self.offered_ratio>1 or self.new_shares/self.old_capital>self.offered_ratio+1e-8 or self.subscription_price>=self.record_close:
            raise ValueError("Unsupported rights terms")
        if self.factor_basis not in ("issued","offered") or not isinstance(self.source_ref,str) or not self.source_ref.strip():
            raise ValueError("Missing rights evidence")
        if not isinstance(self.candidate_id,str) or len(self.candidate_id)!=64 or any(c not in "0123456789abcdef" for c in self.candidate_id):
            raise ValueError("Invalid blocked candidate identity")
        # Compare with cent-rounded reference price; basis is an explicitly
        # recorded reconciliation choice, not a certified exchange rule.
        d=Decimal
        ratio=(d(self.new_shares)/d(self.old_capital) if self.factor_basis=="issued" else d(str(self.offered_ratio)))
        p=d(str(self.record_close))
        theoretical=((p+d(str(self.subscription_price))*ratio)/(1+ratio)).quantize(d("0.01"),rounding=ROUND_HALF_UP)
        if theoretical<=0 or not isclose(self.factor_after/self.factor_before,float(p/theoretical),rel_tol=5e-5,abs_tol=0):
            raise ValueError("Rights factor does not reconcile")

class RightsStress:
    def __init__(self,events=()):
        self.by_ex={}
        for e in events:
            bucket=self.by_ex.setdefault(e.ex,{})
            if e.code in bucket:raise ValueError("Duplicate rights event")
            bucket[e.code]=e

    @classmethod
    def load(cls,path,sessions,start,end,actions,candidate,candidate_hash):
        if path is None:return cls(),None
        p=Path(path)
        if p.is_symlink():raise ValueError("Symlink rights evidence")
        h=sha256(p);doc=json.loads(p.read_text())
        if set(doc)!={"policy","formal_backtest_ready","candidate_sha256","events"} or doc["policy"]!=POLICY or doc["formal_backtest_ready"] is not False:
            raise ValueError("Explicit rights stress policy required")
        if not candidate or not candidate_hash or doc["candidate_sha256"]!=candidate_hash:
            raise ValueError("Rights evidence must bind original provider candidate")
        blocked={(r["code"],r["ex"]):r for r in candidate["events"] if r["kind"]=="blocked"}
        allowed=set(sessions);events=[]
        for row in doc["events"]:
            if set(row)!=set(RightsEvent.__dataclass_fields__):
                raise ValueError("Invalid rights event fields")
            e=RightsEvent(**{**row,**{k:date.fromisoformat(row[k]) for k in ("record","ex","listed")}})
            r=blocked.get((e.code,e.ex.isoformat()))
            if (not r or r["id"]!=e.candidate_id or r["reason"]!="missing_prior_or_current_market_bar"
                    or e.code not in actions.blocked.get(e.ex,set()) or e.code in actions.by_ex.get(e.ex,{})):
                raise ValueError("Rights stress requires matching blocked candidate")
            if not (start<=e.ex<=end and e.record in allowed and e.ex in allowed and e.listed in allowed):
                raise ValueError("Rights dates outside research scope")
            events.append(e)
        if not events or sha256(p)!=h:raise ValueError("Empty or changed rights evidence")
        return cls(events),h
