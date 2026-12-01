"""FIN24-D: authenticated, loopback-only full-stack test; no browser automation."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import json
from html.parser import HTMLParser
import re
from pathlib import Path
import statistics
import time
from urllib.parse import urlencode
from urllib.request import Request,build_opener,HTTPRedirectHandler,ProxyHandler
from urllib.error import HTTPError
try:
    from . import fin24_postgres_sync as s
except ImportError:
    import fin24_postgres_sync as s

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw): return None

def request(url,path,cookie=None,data=None):
    require= s.require
    require(path.startswith("/") and not path.startswith("//"),"invalid request path")
    headers={}
    if cookie: headers["Cookie"]=cookie
    if data is not None:
        headers.update({"Content-Type":"application/x-www-form-urlencoded","Origin":url,"Sec-Fetch-Site":"same-origin"})
        data=urlencode(data).encode()
    opener=build_opener(ProxyHandler({}),NoRedirect())
    req=Request(url+path,data=data,headers=headers)
    try: response=opener.open(req,timeout=25)
    except HTTPError as e: response=e
    with response:
        return response.status,response.headers,response.read(16*1024*1024)

def percentile(values,q):
    a=sorted(values)
    return round(a[min(len(a)-1,max(0,int((len(a)-1)*q+0.999999)))],3)

class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden=None
        self.parts=[]
    def handle_starttag(self,tag,attrs):
        if tag in ("script","style"):self.hidden=tag
    def handle_endtag(self,tag):
        if tag==self.hidden:self.hidden=None
    def handle_data(self,data):
        if self.hidden is None:self.parts.append(data)

def homepage_counts(body,meta,expected_rows,expected_candidates,expected_covered):
    parser=VisibleText()
    parser.feed(body.decode("utf-8",errors="replace"))
    visible="".join(parser.parts)
    rows=re.findall(r"当前筛选\s*[\d,]+\s*/\s*([\d,]+)\s*只",visible)
    candidates=re.findall(r"已发布候选覆盖\s*([\d,]+)\s*/\s*([\d,]+)",visible)
    rows=[int(x.replace(",","")) for x in rows]
    candidates=[tuple(int(x.replace(",","")) for x in pair) for pair in candidates]
    aligned=bool(re.search(r"行情\s*"+re.escape(meta["market_date"])+r"\s*·\s*财务截止\s*"+re.escape(meta["asof"])+r"\s*·\s*快照\s*"+re.escape(meta["snapshot_id"][:12]),visible))
    return {"rendered_row_totals":rows,"rendered_candidate_coverage":candidates,
        "expected_rows":expected_rows,"expected_candidates":expected_candidates,
        "expected_covered_candidates":expected_covered,"date_snapshot_aligned":aligned,
        "pass":rows==[expected_rows] and candidates==[(expected_covered,expected_candidates)] and aligned}

def run(args):
    s.require(1024<=args.port<=65535 and 1<=args.workers<=8 and 10<=args.samples<=5000,"test bounds")
    url="http://127.0.0.1:"+str(args.port)
    env=dict(line.split("=",1) for line in args.web_env.read_text().splitlines() if line and not line.startswith("#"))
    password=env["SITE_ACCESS_PASSWORD"]
    meta,rows=s.prepare(args.reader,args.financial_sha,args.source_sha,args.diagnostics,args.diagnostics_sha,args.h_sha)
    display_mode=bool(args.preview)
    if display_mode:
        try:
            from . import fin24_display_lab as display
        except ImportError:
            import fin24_display_lab as display
        found=None
        for identity,payload in display.inputs(args):
            if identity["snapshot_id"]==args.target:found=(identity,payload)
        s.require(found is not None,"approved display target not found")
        meta,rows=found
    expected={c:p for c,_,p in rows if p["security"]["scope"]=="both_codes"}
    coverage=s.read_csv(args.diagnostics/"coverage.csv",s.decode(s.pinned(args.diagnostics/"report.json",args.diagnostics_sha))["files"]["coverage.csv"])
    pe=s.read_csv(args.diagnostics/"pe_ttm.csv",s.decode(s.pinned(args.diagnostics/"report.json",args.diagnostics_sha))["files"]["pe_ttm.csv"])
    gap=sorted(c for c,r in coverage.items() if c in expected and r["income_website_missing"]=="True")
    pe_gap=sorted(c for c,r in pe.items() if c in expected and r["reconciliation_status"]=="website_value_missing")
    positive=sorted(c for c,r in pe.items() if c in expected and r["diagnostic_hint"]=="provider_pe_missing_positive_fin21_ttm_profit")
    codes=sorted(expected)
    # Explicit stratification: all originally missing report pairs and positive-profit PE exceptions,
    # plus a bounded provider PE sample and systematic remainder.
    forced=set(gap+positive+pe_gap[:min(20,args.samples)])
    step=max(1,len(codes)//args.samples)
    selected=codes if args.full_universe else sorted(forced|set(codes[::step][:args.samples]))
    s.require(bool(selected),"no overlap codes")
    status,_,_=request(url,"/api/research/"+codes[0])
    s.require(status==401,"unauthenticated API did not reject")
    status,headers,_=request(url,"/login",data={"password":password,"next":"/"})
    s.require(status==303 and headers.get("Set-Cookie"),"test site authentication failed")
    cookie=headers["Set-Cookie"].split(";",1)[0]
    def one(code):
        t=time.perf_counter()
        try:
            st,headers,b=request(url,"/api/research/"+code,cookie)
            elapsed=round((time.perf_counter()-t)*1000,3)
            s.require(st==200 and "no-store" in headers.get("Cache-Control",""),"HTTP status/cache")
            d=s.decode(b)
            sh=d["shadow"]
            s.require(d["identity"]["ts_code"]==code and sh["state"]=="ready","API identity/state")
            ident=sh["identity"]
            s.require(ident["snapshotId"]==meta["snapshot_id"] and ident["sourceSha"]==meta["source_sha"]
                and ident["marketDate"]==meta["market_date"] and ident["asof"]==meta["asof"]
                and ident["formulaVersion"]==meta["formula_version"],"API snapshot identity")
            s.require((ident.get("displayMode")=="standardized")==display_mode,"API display mode mismatch")
            s.require(sh["row"]==expected[code],"API payload mismatch")
            return {"code":code,"ms":elapsed,"status":"pass"}
        except Exception as e:
            return {"code":code,"ms":round((time.perf_counter()-t)*1000,3),"status":"fail","error":type(e).__name__}
    t=time.perf_counter()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        results=list(pool.map(one,selected))
    elapsed=round(time.perf_counter()-t,3)
    times=[r["ms"] for r in results]
    pages={}
    for path in ("/","/research?code="+codes[0],"/stocks/"+codes[0],"/compare?codes="+",".join(codes[:2])):
        st,_,body=request(url,path,cookie)
        pages[path]={"status":st,"bytes":len(body)}
        # Next server-rendered stock tab contains shadow content in HTML/RSC.
        if path.startswith("/stocks/"): pages[path]["shadow_label_present"]="标准化财务".encode() in body
        if path=="/":
            pages[path]["shadow_label_present"]="标准化策略指标".encode() in body and "已发布候选覆盖".encode() in body
            if display_mode:
                pages[path]["screen_counts"]=homepage_counts(body,meta,args.expected_screen_rows,args.expected_candidates,args.expected_covered_candidates)
    failures=[r for r in results if r["status"]!="pass"]
    out={"state":"fin24-d-http-acceptance","snapshot_id":meta["snapshot_id"],
        "display_mode":"standardized" if display_mode else "shadow","financial_cutoff":meta["asof"],"market_date":meta["market_date"],"sampled_codes":len(selected),
        "universe":len(codes),"report_gap_sampled":len(set(gap)&set(selected)),
        "provider_pe_gap_sampled":len(set(pe_gap)&set(selected)),"positive_profit_pe_gap_sampled":len(set(positive)&set(selected)),
        "workers":args.workers,"full_universe":args.full_universe,"elapsed_seconds":elapsed,"p50_ms":percentile(times,.5),"p95_ms":percentile(times,.95),
        "max_ms":max(times),"failures":failures,"pages":pages,
        "http_pass":not failures and all(p["status"]==200 for p in pages.values()) and
            all(p.get("shadow_label_present",True) and p.get("screen_counts",{"pass":True})["pass"] for p in pages.values()),
        "performance_gate_pass":percentile(times,.95)<=args.p95_limit_ms and max(times)<=args.max_limit_ms,
        "p95_limit_ms":args.p95_limit_ms,"max_limit_ms":args.max_limit_ms,
        "browser_interaction_certified":False,"production_published":False}
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port",type=int,default=3198);p.add_argument("--workers",type=int,default=4);p.add_argument("--samples",type=int,default=40)
    p.add_argument("--full-universe",action="store_true");p.add_argument("--p95-limit-ms",type=float,default=500);p.add_argument("--max-limit-ms",type=float,default=5000)
    for k in ("reader","diagnostics","web-env","output"):p.add_argument("--"+k,type=Path,required=True)
    for k in ("financial-sha","source-sha","diagnostics-sha","h-sha"):p.add_argument("--"+k,required=True)
    p.add_argument("--preview",type=Path);p.add_argument("--preview-sha");p.add_argument("--target")
    for name in ("expected-screen-rows","expected-candidates","expected-covered-candidates"):p.add_argument("--"+name,type=int)
    a=p.parse_args();s.require(not a.output.exists(),"output already exists")
    s.require(bool(a.preview)==bool(a.preview_sha)==bool(a.target),"display test requires preview, hash and target")
    if a.preview:
        s.require(all(isinstance(x,int) for x in (a.expected_screen_rows,a.expected_candidates,a.expected_covered_candidates)),"standardized acceptance requires independent screen/candidate/covered counts")
        s.require(0<=a.expected_covered_candidates<=a.expected_candidates<=a.expected_screen_rows and a.expected_screen_rows>0,"invalid expected screen counts")
    s.require(0<a.p95_limit_ms<=a.max_limit_ms<=25000,"invalid latency thresholds")
    out=run(a)
    with a.output.open("x") as f:json.dump(out,f,indent=2);f.write("\n")
    print(json.dumps(out,indent=2))
    if not (out["http_pass"] and out["performance_gate_pass"]):raise SystemExit(1)
if __name__=="__main__":main()
