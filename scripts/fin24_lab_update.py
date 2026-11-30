"""FIN24-D6: consume exactly one independently approved update descriptor.

No live collection, network download, automatic approval, or deletion. Intended
for a root-owned scheduler after a complete new FIN21/H2/H3 build is approved.
"""
import argparse
import json
import os
from pathlib import Path
import stat
try:
    from . import fin24_lab as lab
    from . import fin24_postgres_sync as s
except ImportError:
    import fin24_lab as lab
    import fin24_postgres_sync as s

def approved(path):
    require=s.require
    require(path.is_file() and not path.is_symlink(),"invalid approval file")
    st=path.stat()
    require(st.st_uid==os.geteuid() and not st.st_mode&(stat.S_IWGRP|stat.S_IWOTH),"unsafe approval permissions")
    return path.read_text().strip()

def run(descriptor,approval,root):
    require=s.require
    digest=approved(approval)
    d=s.decode(s.pinned(descriptor,digest))
    require(set(d)=={"schema","reader","diagnostics","financial_sha","source_sha","diagnostics_sha","h_sha","expected_current","activate_shadow"}
        and d["schema"]=="fin24-d-update-v1" and type(d["activate_shadow"]) is bool,"invalid approved descriptor")
    def inside(name):
        p=Path(d[name])
        require(p.is_absolute() and p.resolve().is_relative_to(root.resolve()) and not p.is_symlink(),"input outside approved root")
        return p
    meta,rows=s.prepare(inside("reader"),d["financial_sha"],d["source_sha"],inside("diagnostics"),d["diagnostics_sha"],d["h_sha"])
    current=s.execute(lab.guarded("SELECT snapshot_id FROM fin24_research.shadow_pointer WHERE singleton;")) or "none"
    if d["activate_shadow"] and current==meta["snapshot_id"]:
        return {"action":"already_active","snapshot_id":current,"parity":lab.verify_shadow(meta,rows),"production_published":False}
    comparison=None
    if d["activate_shadow"]:
        # Require the lab clone to have been refreshed from same-day legacy evidence.
        comparison=lab.compare_legacy(meta,rows,Path(__file__).with_name("fin21_website_export.sql"))
        require(comparison["comparison_pass"] is True,"legacy comparison gate failed")
    result=lab.stage_approved(meta,rows,d["expected_current"],d["activate_shadow"])
    return {"action":"approved_update","descriptor_sha":digest,"result":result,
        "legacy_comparison":comparison,"retention":lab.storage_report(20),"production_published":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--descriptor",type=Path,required=True)
    p.add_argument("--approval-file",type=Path,required=True)
    p.add_argument("--input-root",type=Path,required=True)
    p.add_argument("--execute",action="store_true",required=True)
    a=p.parse_args()
    print(json.dumps(run(a.descriptor,a.approval_file,a.input_root),indent=2))
if __name__=="__main__": main()
