#!/usr/bin/env python3
"""Publish only explicitly selected, complete BT05 research runs. No execution or DB writes."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import tempfile

SCHEMA = "ashare-backtest-research-v1"
STATUS = "BT05_ENGINEERING_ONLY_NOT_CERTIFIED"
STRATEGIES = {"netnet_v1", "quality_momentum_v0"}
MAX_BYTES = 8 * 1024 * 1024

def require(condition, reason):
    if not condition:
        raise ValueError(reason)

def read(path):
    require(path.is_file() and not path.is_symlink(), f"Missing/unsafe file: {path.name}")
    return json.loads(path.read_text(encoding="utf-8"))

def identity(body):
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()

def finite(value):
    return type(value) in (int, float) and math.isfinite(value)

def close(a, b):
    return finite(a) and finite(b) and math.isclose(a, b, rel_tol=1e-7, abs_tol=1e-7)

def export_run(root):
    run, summary = read(root / "run.json"), read(root / "summary.json")
    rid = run["run_id"]
    require(identity({k:v for k,v in run.items() if k != "run_id"}) == rid, "Run identity mismatch")
    require(summary["run_id"] == rid and summary["status"] == STATUS
            and summary["formal_backtest_ready"] is False, "Unsupported or incomplete research run")
    ids = set(summary["results"])
    require(ids and ids <= STRATEGIES and ids == set(run["strategies"]), "Unsupported strategy set")
    cash = run["config"]["initial_cash"]
    require(finite(cash) and cash > 0, "Invalid starting cash")
    results = {k: {"equity": [], "trades": []} for k in ids}
    prior = None
    last = ""
    sessions = 0
    for ref in summary["checkpoints"]:
        name = ref["file"]
        require(re.fullmatch(r"month-\d{4}-\d{2}\.json", name), "Invalid checkpoint path")
        doc = read(root / name)
        body = doc["body"]
        h = identity(body)
        require(h == doc["sha256"] == ref["sha256"] and body["run_id"] == rid
                and body["previous_hash"] == prior and name == "month-" + body["month"] + ".json",
                "Checkpoint identity/chain mismatch")
        prior = h
        dates = body["sessions"]
        for day in dates:
            require(re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) and day[:7] == body["month"]
                    and run["start"] <= day <= run["end"] and day > last, "Invalid session ordering")
            last = day
        sessions += len(dates)
        for k, result in results.items():
            records = body["records"][k]
            require(len(records) == len(dates), "Missing daily records")
            for day, record in zip(dates, records):
                point = record["equity"]
                require(point["day"] == day and finite(point["equity"]) and point["equity"] >= 0
                        and finite(point["cash"]) and type(point["positions"]) is int, "Invalid equity record")
                result["equity"].append({key: point[key] for key in ("day", "equity", "cash", "positions")})
                for trade in record["trades"]:
                    require(trade["exit_day"] == day and finite(trade["net_pnl"]), "Invalid trade")
                    result["trades"].append({key:trade[key] for key in ("ts_code","entry_day","exit_day","shares","entry_price","exit_price","net_pnl","fees","held_sessions")})
    require(sessions >= 2 and sessions == summary["sessions"], "Incomplete session coverage")
    for k, result in results.items():
        source = summary["results"][k]
        metrics = source["metrics"]
        points = result["equity"]
        peak, worst, previous = cash, 0, cash
        monthly = {}
        for point in points:
            value = point["equity"]
            peak = max(peak, value)
            point["drawdown"] = value / peak - 1
            worst = min(worst, point["drawdown"])
            month = point["day"][:7]
            if month not in monthly:
                monthly[month] = [previous, value]
            else:
                monthly[month][1] = value
            previous = value
        require(metrics["completed_sessions"] == sessions and metrics["closed_trades"] == len(result["trades"])
                and close(metrics["total_return"], previous / cash - 1)
                and close(metrics["max_drawdown"], worst), "Metrics do not reconcile")
        if previous > 0:
            require(close(metrics["annualized_return"], (previous / cash) ** (252 / sessions) - 1), "Annualization mismatch")
        else:
            require(metrics["annualized_return"] is None, "Undefined annualization must remain null")
        result["monthly"] = [{"month":month, "return":end/start-1 if start > 0 else None}
                             for month,(start,end) in monthly.items()]
        result["metrics"] = {key:metrics.get(key) for key in ("total_return","annualized_return","max_drawdown",
            "economic_profit_factor","economic_win_rate","sharpe_zero_rf","closed_trades","economic_exits",
            "delisting_settlements","fees_paid","open_positions","stale_mark_count","blocked_buys","blocked_sell_attempts")}
        require(all(v is None or finite(v) for v in result["metrics"].values()), "Invalid metrics")
        result["holdings"] = [{key:position[key] for key in ("ts_code","size","entry_day","entry_price")}
                             for position in source["final_positions"].values()]
        require(len(result["holdings"]) == metrics["open_positions"], "Holdings count mismatch")
        result.update(strategy_id=k, run_id=rid, code_sha256=run["code_sha256"], start=run["start"], end=run["end"],
                      sessions=sessions, initial_cash=cash, config=run["config"], fee_periods=run["fee_periods"],
                      limitations=run["limitations"], policy={key:run[key] for key in ("rebalance_sessions","fundamental_signal_manifest_sha256","fundamental_signal_sha256","exposure_cap","action_policy","delisting_policy","action_input_sha256","delisting_input_sha256","fee_input_sha256") if key in run}, source_summary_sha256=hashlib.sha256((root/"summary.json").read_bytes()).hexdigest(),
                      actual_first_day=points[0]["day"],actual_last_day=points[-1]["day"])
    return results

def select_run(strategy,rid,root):
    require(strategy in STRATEGIES and re.fullmatch(r"[0-9a-f]{64}",rid),"Invalid explicit strategy selection")
    run=read(root/"run.json")
    require(run.get("strategies")==[strategy] and run.get("formal_backtest_ready") is False,"Not an independent research run")
    require(run.get("status")==STATUS and run.get("rebalance_sessions")==20,"Invalid fundamental run")
    for key in ("fundamental_signal_manifest_sha256","fundamental_signal_sha256"):
        require(isinstance(run.get(key),str) and re.fullmatch(r"[0-9a-f]{64}",run[key]),"Missing signal identity")
    result=export_run(root)[strategy]
    require(result["run_id"]==rid and result["sessions"]==1338,"Run identity or history coverage mismatch")
    require(result["metrics"]["closed_trades"]>0,"No completed trades; do not publish an empty test")
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--strategy",choices=sorted(STRATEGIES),required=True)
    p.add_argument("--run-id",required=True)
    p.add_argument("--run",type=Path,required=True)
    p.add_argument("--archive",type=Path,required=True)
    p.add_argument("--publish",action="store_true")
    a=p.parse_args()
    result=select_run(a.strategy,a.run_id,a.run.resolve(strict=True))
    payload=json.dumps({"schema":"ashare-fundamental-backtest-research-v1","formal_backtest_ready":False,"result":result},ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()
    require(len(payload)<=MAX_BYTES,"Publication too large")
    print(json.dumps({"status":"VALIDATED_FUNDAMENTAL_RESEARCH_ONLY","strategy":a.strategy,"run_id":a.run_id,"sha256":hashlib.sha256(payload).hexdigest(),"sessions":result["sessions"],"metrics":result["metrics"]}))
    if a.publish:
        require(os.geteuid()==0,"Local root publication only")
        target=a.archive.resolve(strict=True)/"backtest-publication"/"v1"
        require(target.is_dir() and target.resolve(strict=True)==target,"Existing canonical publication directory required")
        dest=target/(a.strategy+".json")
        require(not dest.is_symlink(),"Unsafe destination")
        with tempfile.NamedTemporaryFile(dir=target,delete=False) as f:
            tmp=Path(f.name)
            try:
                f.write(payload);f.flush();os.fsync(f.fileno());os.fchmod(f.fileno(),0o644)
                os.replace(tmp,dest)
                d=os.open(target,os.O_DIRECTORY|os.O_RDONLY)
                try:os.fsync(d)
                finally:os.close(d)
            finally:tmp.unlink(missing_ok=True)
        print("PUBLISHED_FUNDAMENTAL_RESEARCH_ONLY",a.strategy)
if __name__=="__main__":main()
