"""Research-only cash-election settlement, separate from the accepted engine."""
from datetime import date
from math import isclose
from .bt05_portfolio import Portfolio
CODE="000666.SZ"
RECORD=date(2023,9,22)
EXERCISE=date(2023,10,13)
SETTLEMENT=date(2023,10,16)
PRICE=9.24
SHARES=1800
ELECTION_POLICY="voluntary_delisting_cash_election_scenario_not_certified"
SOURCE="https://money.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?id=9559404&stockid=000666"
def require(ok,msg):
    if not ok:raise ValueError(msg)
class CashElectionPortfolio(Portfolio):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.election_registered=False
        self.election_exercised=False
        self.election_settled=False
        self.election_cash=0.
    def eligible_holding(self):
        p=self.holdings.get(CODE)
        require(p is not None and p.size==SHARES and p.entry_day<=RECORD and CODE not in self.share_locks,"cash election holding or lock mismatch")
        return p
    def step(self,day,bars,eligible,factors,candidates):
        if day>=SETTLEMENT:
            require(CODE not in bars,"cash election conflicts with market bar")
        last,peak,worst,ret_sum,ret_sq=self.last_equity,self.peak,self.worst,self.ret_sum,self.ret_sq
        result=super().step(day,bars,eligible,factors,candidates)
        if day==RECORD:
            self.eligible_holding()
            self.election_registered=True
        elif day==EXERCISE:
            require(self.election_registered,"missing registration")
            self.eligible_holding()
            self.election_exercised=True
        elif day==SETTLEMENT:
            require(self.election_exercised and not self.election_settled,"missing or duplicate election")
            p=self.eligible_holding()
            mark=self.marks[CODE]
            require(isclose(mark,8.97,rel_tol=0,abs_tol=1e-8),"cash election mark mismatch")
            cash=round(p.size*PRICE,2)
            cost=p.entry_price*p.size+p.buy_commission
            dividend=self.dividend_credit.pop(CODE,0.)
            pnl=cash+dividend-cost
            self.delisting_count+=1
            self.delisting_pnl+=pnl
            self.delisting_wins+=pnl>0
            self.delisting_profit+=max(0.,pnl)
            self.delisting_loss+=max(0.,-pnl)
            self.cash+=cash
            del self.holdings[CODE];self.marks.pop(CODE);self.factors.pop(CODE)
            self.pending.discard(CODE)
            self.election_settled=True;self.election_cash=cash
            # Settle at close only: no same-day reinvestment or released slot.
            equity=round(self.cash+sum(x["amount"] for x in self.receivables)+sum(v.size*self.marks[k] for k,v in self.holdings.items()),6)
            ret=equity/last-1 if last>0 else 0.
            self.ret_sum=ret_sum+ret;self.ret_sq=ret_sq+ret*ret
            self.peak=max(peak,equity);self.worst=min(worst,equity/self.peak-1);self.last_equity=equity
            result["equity"].update(equity=equity,cash=round(self.cash,6),positions=len(self.holdings))
            result["corporate_actions"].append({"type":"CASH_ELECTION_SCENARIO","code":CODE,"day":day.isoformat(),"record":RECORD.isoformat(),"exercise":EXERCISE.isoformat(),"shares":p.size,"gross_price":PRICE,"cash_received":cash,"cost_including_fee":cost,"net_dividend_entitlement":dividend,"net_pnl":pnl,"source_ref":SOURCE,"fees_assumed_zero":True})
        return result
