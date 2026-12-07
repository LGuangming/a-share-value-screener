"""Ex-post NAV and trade concentration arithmetic, not a counterfactual backtest."""
from collections import defaultdict
from math import isfinite,prod

def concentration(initial,curve,trade_pnls):
    if not isfinite(initial) or initial<=0 or not curve:
        raise ValueError("Invalid initial capital or NAV")
    dates=[d for d,_ in curve]
    if dates!=sorted(set(dates)) or any(not isfinite(v) or v<=0 for _,v in curve):
        raise ValueError("Invalid NAV series")
    if any(not isfinite(x) for x in trade_pnls):raise ValueError("Invalid trade P&L")
    prior=initial;peak=initial;peak_day=None;worst=0.;worst_peak=None;worst_trough=None
    months={};changes={}
    for day,nav in curve:
        month=day[:7]
        row=months.setdefault(month,[prior,nav])
        row[1]=nav
        changes[day]=nav/prior-1
        if nav>peak:peak=nav;peak_day=day
        dd=nav/peak-1
        if dd<worst:worst=dd;worst_peak=peak_day;worst_trough=day
        prior=nav
    monthly={m:en/st-1 for m,(st,en) in months.items()}
    mlist=list(monthly.values())
    windows=[prod(1+r for r in mlist[i:i+12])-1 for i in range(len(mlist)-11)]
    positive=sorted((x for x in trade_pnls if x>0),reverse=True)
    gain=sum(positive);loss=-sum(x for x in trade_pnls if x<0)
    final=curve[-1][1];realized=sum(trade_pnls)
    winners=sorted(((m,r) for m,r in monthly.items() if r>0),key=lambda x:(-x[1],x[0]))
    trade_stress={}
    for n in (1,3,5,10):
        removed=sum(positive[:n])
        trade_stress[f"TOP_{n}"]={"removed_winning_trades":min(n,len(positive)),
             "removed_realized_pnl":removed,"gross_profit_share":removed/gain if gain else None,
             "remaining_realized_net_pnl":realized-removed,
             "static_nav_return_after_subtraction":(final-initial-removed)/initial}
    month_stress={}
    for n in (1,3,5):
        excluded={m for m,_ in winners[:n]}
        month_stress[f"TOP_{n}"]={"removed_months":len(excluded),
             "return_with_selected_month_growth_set_to_one":prod(1+r for m,r in monthly.items() if m not in excluded)-1,
             "months":{m.replace("-",""):monthly[m] for m in sorted(excluded)}}
    daily=sorted(((d,r) for d,r in changes.items() if r>0),key=lambda x:(-x[1],x[0]))
    daily_stress={}
    for n in (1,5,10):
        excluded={d for d,_ in daily[:n]}
        daily_stress[f"TOP_{n}"]={"removed_sessions":len(excluded),
            "return_with_selected_day_growth_set_to_one":prod(1+r for d,r in changes.items() if d not in excluded)-1}
    return {"total_return":final/initial-1,"max_drawdown":worst,
        "drawdown_peak_date":int(worst_peak.replace("-","")) if worst_peak else None,
        "drawdown_trough_date":int(worst_trough.replace("-","")) if worst_trough else None,
        "month_count":len(monthly),"positive_months":sum(r>0 for r in mlist),
        "negative_months":sum(r<0 for r in mlist),"flat_months":sum(r==0 for r in mlist),
        "rolling_12_month_windows":len(windows),"rolling_12_month_positive_windows":sum(r>0 for r in windows),
        "rolling_12_month_min_return":min(windows) if windows else None,
        "rolling_12_month_max_return":max(windows) if windows else None,
        "realized_trade_count":len(trade_pnls),"gross_realized_profit":gain,"gross_realized_loss":loss,
        "realized_net_pnl":realized,"nav_gain_less_realized_pnl":final-initial-realized,
        "trade_concentration":trade_stress,"month_concentration":month_stress,"daily_concentration":daily_stress,
        "monthly_returns":{m.replace("-",""):r for m,r in monthly.items()}}
