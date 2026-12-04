"""P3B reviewed financial base activation; default rehearsal only.

After successful apply, install the proposed scheduler configuration
separately; the durable review block is deliberately not cleared here.
"""
import argparse
import json
import os
from pathlib import Path
try:
    from . import fin24_production_finance_prepare as prep
except ImportError:
    import fin24_production_finance_prepare as prep
s=prep.s
p3=prep.p3
scheduled=prep.scheduled

def identity(base,config):
    meta={"schema":"fin24-display-v1","source_sha":base["source_sha"],"asof":base["asof"],
          "market_date":base["market_date"],"formula_version":base["formula_version"],
          "codes":base["codes"],"base_snapshot":base["snapshot_id"],
          "base_financial_sha":config["financial_sha"],"diagnostics_sha":config["diagnostics_sha"],
          "market_source_sha":config["financial_sha"],"security_evidence_asof":base["asof"],
          "listing_certified":False,"financial_freshness_certified":False,
          "production_published":False,"pit_certified":False}
    meta["snapshot_id"]=s.sha(s.canonical(meta).encode())
    return meta

def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config",type=Path,required=True)
    p.add_argument("--approve",required=True)
    p.add_argument("--expected-current",required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--apply",action="store_true")
    x=p.parse_args()
    s.require(os.geteuid()==0 and x.output.is_absolute() and x.output.resolve()==x.output,
              "private operator output")
    s.pinned(x.config,x.approve)
    cfg=scheduled.load_config(x.config)
    with p3.pipeline_lock(),p3.capture.archive_lock(cfg["raw"].parent.parent,"pipeline"):
        before=p3.current()
        scheduled.daily.route(before,p3.capture.today().isoformat())
        s.require(before["pointer"]==x.expected_current,"stale approved pointer")
        base,rows=s.prepare(cfg["reader"],cfg["financial_sha"],cfg["source_sha"],
                            cfg["diagnostics"],cfg["diagnostics_sha"],cfg["h_sha"])
        meta=identity(base,cfg)
        s.require(meta["asof"]>before["active_asof"] and meta["market_date"]==before["scan_day"],
                  "new financial cutoff/production scan required")
        receipt=p3.readiness.inspect(cfg["snapshot"],cfg["snapshot_sha"],cfg["weekend"],cfg["raw"],meta["market_date"])
        p3.source_gate(receipt)
        s.require(receipt["financial_cutoff"]==meta["asof"],"financial archive cutoff mismatch")
        source=p3.preview.load(cfg["base"],cfg["source_sha"])
        s.require(source["snapshot_manifest_sha256"]==cfg["snapshot_sha"] and
                  source["asof"]==meta["asof"] and source["market_date"]==meta["market_date"] and
                  source["market_evidence"]==receipt["market"]["evidence"],"new base provenance mismatch")
        s.pinned(x.config,x.approve)
        x.output.mkdir(parents=True,exist_ok=False)
        trial=s.decode(p3.db(p3.make_sql(meta,rows,x.expected_current,finance_refresh=True)))
        s.require(trial["snapshot_id"]==meta["snapshot_id"] and p3.current()==before,"rehearsal mismatch")
        result=trial
        if x.apply:
            s.require(p3.readiness.inspect(cfg["snapshot"],cfg["snapshot_sha"],cfg["weekend"],cfg["raw"],
                                         meta["market_date"])==receipt,"source changed after rehearsal")
            result=s.decode(p3.db(p3.make_sql(meta,rows,x.expected_current,commit=True,finance_refresh=True)))
        after=p3.current()
        s.require(after["pointer"]==(meta["snapshot_id"] if x.apply else before["pointer"]),"pointer mismatch")
        result.update({"status":"FINANCIAL_APPLIED" if x.apply else "FINANCIAL_REHEARSAL_ROLLED_BACK",
                       "active_after":after["pointer"],"proposed_config_sha256":x.approve,
                       "financial_freshness_certified":False,"scheduler_config_changed":False})
        scheduled.write(x.output/"report.json",result)
        print(json.dumps(result,indent=2))

if __name__=="__main__":main()
