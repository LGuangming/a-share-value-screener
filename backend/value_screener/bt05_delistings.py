"""Explicit, point-in-time delisting stress events; no inferred recovery or sales."""
from dataclasses import dataclass
from datetime import date
from pathlib import Path
import json
from .technical_strategies import MAINBOARD
from .technical_research import sha256

POLICY="confirmed_delisting_zero_recovery_stress_not_certified"

@dataclass(frozen=True)
class Delisting:
    code: str
    announced: date
    last_trade: date
    effective: date
    source_ref: str
    def __post_init__(self):
        if (not MAINBOARD.fullmatch(self.code) or self.last_trade>=self.effective
                or self.announced>self.effective or not isinstance(self.source_ref,str)
                or not self.source_ref.strip()):
            raise ValueError("Invalid delisting evidence")

class Delistings:
    def __init__(self,events=()):
        self.events={}
        for e in events:
            if e.code in self.events:raise ValueError("Duplicate delisting")
            self.events[e.code]=e
    def ended(self,code,day):
        e=self.events.get(code)
        return e is not None and day>=e.effective
    @classmethod
    def load(cls,path,sessions,start,end):
        if path is None:return cls(),None
        p=Path(path)
        if p.is_symlink():raise ValueError("Symlink delisting evidence")
        h=sha256(p);doc=json.loads(p.read_text())
        if doc.get("policy")!=POLICY or doc.get("formal_backtest_ready") is not False:
            raise ValueError("Explicit stress policy required")
        if not date.fromisoformat(doc["from"])<=start<=end<=date.fromisoformat(doc["through"]):
            raise ValueError("Delisting scope mismatch")
        events=[];allowed=set(sessions)
        for r in doc["events"]:
            if set(r)!={"code","announced","last_trade","effective","source_ref"}:
                raise ValueError("Unexpected delisting field")
            e=Delisting(r["code"],date.fromisoformat(r["announced"]),date.fromisoformat(r["last_trade"]),date.fromisoformat(r["effective"]),r["source_ref"])
            if e.effective not in allowed or not start<=e.effective<=end or e.last_trade not in allowed:
                raise ValueError("Delisting dates must match research calendar")
            events.append(e)
        if sha256(p)!=h:raise ValueError("Delisting evidence changed")
        return cls(events),h
