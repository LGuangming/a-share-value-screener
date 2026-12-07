"""Explicit operator-reviewed corporate-action research evidence, not certification.

Supported: net cash dividend assumption and integer bonus/split shares, with
record date immediately before ex-date and bonus shares tradable on ex-date.
Cash is recognized as receivable on ex-date and becomes spendable on payment.
Unsupported rights, delayed share listing, fractional allocations, delisting
and missing events must block affected holdings; never infer cash from factors.
"""
from dataclasses import dataclass
from datetime import date
from math import isfinite
from .technical_strategies import MAINBOARD
from .technical_research import sha256
import json
from pathlib import Path

@dataclass(frozen=True)
class Action:
    code: str
    record: date
    ex: date
    pay: date
    cash_per_old_share_net: float
    share_multiplier: float
    factor_before: float
    factor_after: float
    source_ref: str
    shares_tradable_on: date|None=None

    def __post_init__(self):
        if not MAINBOARD.fullmatch(self.code) or not self.record<self.ex<=self.pay:
            raise ValueError("Invalid action identity/dates")
        if self.shares_tradable_on is not None and (self.share_multiplier<=1 or self.shares_tradable_on<self.ex):
            raise ValueError("Invalid share availability")
        if (not isinstance(self.source_ref,str) or not self.source_ref.strip()
                or any(not isfinite(x) for x in (self.cash_per_old_share_net,self.share_multiplier,self.factor_before,self.factor_after))
                or self.cash_per_old_share_net<0 or self.share_multiplier<1
                or min(self.factor_before,self.factor_after)<=0
                or (self.cash_per_old_share_net==0 and self.share_multiplier==1)):
            raise ValueError("Unsupported or invalid corporate action")

PROVIDER_STATUS="DIVIDEND_CANDIDATES_NOT_REVIEWED"
PROVIDER_POLICY="provider_candidates_explicit_assumption_not_reviewed"


def provider_document(path,expected_hash):
    """Explicit opt-in to unchanged candidate bytes, not operator review."""
    from .bt05_dividend_capture import identity
    from math import isclose
    path=Path(path)
    if (not isinstance(expected_hash,str) or len(expected_hash)!=64
            or sha256(path)!=expected_hash or path.is_symlink()):
        raise ValueError("Exact provider candidate SHA256 required")
    doc=json.loads(path.read_text(encoding="utf-8"))
    if doc.get("status")!=PROVIDER_STATUS or doc.get("formal_backtest_ready") is not False:
        raise ValueError("Unreviewed provider candidate required")
    tax=doc["withholding_assumption"]
    if type(tax) not in (float,int) or not isfinite(tax) or not 0<=tax<=1:
        raise ValueError("Invalid withholding assumption")
    seen=set();keys=set();supported=blocked=0
    for row in doc["events"]:
        key=(row["code"],row["ex"])
        eid=row["id"]
        if (identity({k:v for k,v in row.items() if k!="id"})!=eid or eid in seen or key in keys
                or not MAINBOARD.fullmatch(row["code"])
                or not date.fromisoformat(doc["from"])<=date.fromisoformat(row["ex"])<=date.fromisoformat(doc["through"])):
            raise ValueError("Invalid provider event identity/grain")
        seen.add(eid);keys.add(key)
        if row["kind"]=="blocked":
            blocked+=1
        elif row["kind"] in ("cash_only","cash_bonus_same_day","cash_bonus_delayed"):
            gross=row["cash_per_old_share_gross"]
            net=row["cash_per_old_share_net"]
            multiplier=row["share_multiplier"]
            expected=row["factor_ratio_expected"]
            observed=row["factor_ratio_observed"]
            zero_policy=row.get("repair_policy")=="explicit_subcent_cash_unchanged_factor_not_certified"
            if zero_policy:
                from decimal import Decimal,ROUND_HALF_UP
                import re
                prior=row.get("prior_close")
                if (row["kind"]!="cash_only" or multiplier!=1 or not 0<gross<=.005
                        or type(prior) not in (int,float) or not isfinite(prior) or prior<=gross
                        or row["factor_before"]!=row["factor_after"]
                        or not isclose(observed,1.,rel_tol=0,abs_tol=1e-12)
                        or not isclose(expected,prior/(prior-gross),rel_tol=1e-12,abs_tol=0.)
                        or (Decimal(str(prior))-Decimal(str(gross))).quantize(Decimal(".01"),rounding=ROUND_HALF_UP)!=Decimal(str(prior))
                        or any(not isinstance(row.get(k),str) or not re.fullmatch(r"[0-9a-f]{64}",row[k])
                               for k in ("original_blocked_id","raw_row_sha256","zero_factor_evidence_sha256"))):
                    raise ValueError("Invalid explicit subcent cash evidence")
            differential=row.get("repair_policy")=="documented_differential_share_distribution_not_certified"
            if differential:
                from decimal import Decimal,ROUND_HALF_UP
                from .bt05_dividend_capture import identity
                # Exact two independently documented cases; no general factor relaxation.
                allowed={
                    ("603990.SH","2022-06-30"):(165463488,163126188,"2022-051",24.86,1.8568,2.4054,"4880eacdce46a4fda8f3f354fb1327da9d211cfddcf51b2a596c6deccb1708fb"),
                    ("603990.SH","2023-07-07"):(235841478,234804178,"2023-070",23.69,2.4054,3.1242,"025cedf56bc37231f067c79bc38b075246ae616c99400cf4e011d9c654402b4f"),
                }
                documented=allowed.get(key)
                fields=(row.get("total_capital"),row.get("participating_capital"),row.get("announcement_no"),row.get("prior_close"),row["factor_before"],row["factor_after"],row.get("raw_row_sha256"))
                if documented is None or fields!=documented or gross!=0 or net!=0 or multiplier!=1.3 or row["kind"] not in ("cash_bonus_same_day","cash_bonus_delayed"):
                    raise ValueError("Unverified differential distribution")
                total,participating,_,prior,before,after,_=documented
                ratio=1+.3*participating/total
                price=(Decimal(str(prior))/(1+Decimal(".3")*Decimal(participating)/Decimal(total))).quantize(Decimal(".01"),rounding=ROUND_HALF_UP)
                if not isclose(expected,ratio,rel_tol=1e-12,abs_tol=0) or price<=0 or not (after-.00005)/(before+.00005)<=prior/float(price)<=(after+.00005)/(before-.00005):
                    raise ValueError("Differential reference price mismatch")
            if (any(type(x) not in (int,float) or not isfinite(x) or x<=0
                    for x in (expected,observed,row["factor_before"],row["factor_after"]))
                    or any(type(x) not in (int,float) or not isfinite(x) or x<0
                           for x in (gross,net))
                    or type(multiplier) not in (int,float) or not isfinite(multiplier)
                    or not isclose(net,gross*(1-tax),abs_tol=1e-12)
                    or not isclose(observed,row["factor_after"]/row["factor_before"],rel_tol=1e-12)
                    or (isclose(observed,1.,rel_tol=1e-9) and not zero_policy)
                    or not isclose(observed,expected,rel_tol=.005,abs_tol=1e-6)):
                raise ValueError("Invalid provider cash/share candidate")
            if row["kind"]=="cash_only":
                if multiplier!=1 or gross<=0 or row.get("shares_tradable_on") is not None:
                    raise ValueError("Invalid provider cash-only candidate")
            else:
                listing=date.fromisoformat(row["shares_tradable_on"]) if row.get("shares_tradable_on") else None
                ex=date.fromisoformat(row["ex"])
                if (multiplier<=1 or listing is None or listing<ex
                        or (row["kind"]=="cash_bonus_same_day")!=(listing==ex)
                        or (not differential and expected<multiplier and not isclose(expected,multiplier,rel_tol=1e-12,abs_tol=0.))
                        or (not differential and gross==0 and not isclose(expected,multiplier,rel_tol=1e-9))):
                    raise ValueError("Invalid provider share availability or multiplier")
            # Reuse the portfolio action contract. Calendar adjacency is
            # independently checked by Actions.load. Fractional entitlements
            # remain a hard stop at execution, never rounded silently.
            Action(row["code"],date.fromisoformat(row["record"]),date.fromisoformat(row["ex"]),
                   date.fromisoformat(row["pay"]),net,multiplier,row["factor_before"],
                   row["factor_after"],row["source_ref"],
                   date.fromisoformat(row["shares_tradable_on"]) if row.get("shares_tradable_on") else None)
            supported+=1
        else:
            raise ValueError("Unsupported provider action kind")
    if (doc["counts"]["candidate"]!=supported or doc["counts"]["blocked"]!=blocked
            or sha256(path)!=expected_hash):
        raise ValueError("Provider candidate counts or bytes changed")
    return doc


class Actions:
    def __init__(self,events=(),blocked=()):
        self.by_ex={};self.blocked={}
        for a in events:
            bucket=self.by_ex.setdefault(a.ex,{})
            if a.code in bucket:raise ValueError("Duplicate corporate action")
            bucket[a.code]=a
        for day,code in blocked:
            if not MAINBOARD.fullmatch(code):raise ValueError("Invalid blocked action code")
            if code in self.blocked.setdefault(day,set()) or code in self.by_ex.get(day,{}):
                raise ValueError("Duplicate/conflicting blocked action")
            self.blocked[day].add(code)

    @classmethod
    def load(cls,path,sessions,start,end,provider_candidate_sha256=None):
        if path is None:
            if provider_candidate_sha256 is not None:
                raise ValueError("Provider candidate path required")
            return cls(),None
        path=Path(path);h=sha256(path)
        if path.is_symlink():raise ValueError("Symlink action evidence")
        doc=(provider_document(path,provider_candidate_sha256)
             if provider_candidate_sha256 is not None else json.loads(path.read_text(encoding="utf-8")))
        expected_status=PROVIDER_STATUS if provider_candidate_sha256 is not None else "OPERATOR_REVIEWED_RESEARCH_NOT_CERTIFIED"
        if doc.get("status")!=expected_status or not date.fromisoformat(doc["from"])<=start<=end<=date.fromisoformat(doc["through"]):
            raise ValueError("Corporate action evidence does not cover run")
        prev={d:p for p,d in zip(sessions,sessions[1:])}
        session_set=set(sessions)
        events=[];blocked=[]
        for row in doc["events"]:
            ex=date.fromisoformat(row["ex"])
            if not start<=ex<=end:continue
            if row["kind"] not in ("cash_bonus_same_day","cash_bonus_delayed","cash_only"):
                if ex not in prev or not row.get("source_ref"):raise ValueError("Invalid unsupported action evidence")
                blocked.append((ex,row["code"]));continue
            listing=date.fromisoformat(row["shares_tradable_on"]) if row.get("shares_tradable_on") else None
            a=Action(row["code"],date.fromisoformat(row["record"]),ex,date.fromisoformat(row["pay"]),
                    row["cash_per_old_share_net"],row["share_multiplier"],row["factor_before"],row["factor_after"],row["source_ref"],listing)
            if (prev.get(ex)!=a.record or (a.share_multiplier!=1 and
                    (listing not in session_set or listing<ex or
                     (row["kind"]=="cash_bonus_same_day")!=(listing==ex)))):
                raise ValueError("Unsupported record-date or share availability")
            if row["kind"]=="cash_only" and a.share_multiplier!=1:
                raise ValueError("Cash-only action includes shares")
            events.append(a)
        if sha256(path)!=h:raise ValueError("Action evidence changed")
        return cls(events,blocked),h
