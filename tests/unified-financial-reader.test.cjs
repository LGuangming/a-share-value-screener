const test=require("node:test"),assert=require("node:assert/strict"),fs=require("node:fs"),os=require("node:os"),path=require("node:path"),crypto=require("node:crypto"),ts=require("typescript");
const source=fs.readFileSync(path.join(__dirname,"../lib/unified-financial-reader.ts"),"utf8");
const m={exports:{}};
new Function("module","exports","require",ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText)(m,m.exports,n=>n==="server-only"?{}:require(n));
const {parseFinancialSnapshot,openUnifiedFinancialReader}=m.exports;
const sha="a".repeat(64);
function fixture(){
  const metricNames=["ncav","book_value_per_share","debt_to_assets","current_ratio","quick_ratio","gross_margin_ytd",
    ...["revenue","parent_profit","net_profit","operating_cashflow","fcf"].flatMap(x=>["ytd","quarter","ttm"].map(y=>x+"_"+y)),
    "roe_ttm","roa_ttm","asset_turnover_ttm","revenue_yoy","parent_profit_yoy","cash_to_profit_ytd","ebit_pbt_plus_interest_ytd"];
  const metrics=Object.fromEntries(metricNames.map(k=>[k,{value:null,status:"missing",unit:null}]));
  metrics.ncav={value:0,status:"ok",unit:"CNY"};
  const market=Object.fromEntries(["close_cny","market_cap_cny","market_shares","provider_pb","provider_pe_ttm","parent_equity_cny","pb_cap_to_reported_equity","pe_latest_ttm","cap_to_positive_ncav","fcf_yield"].map(k=>[k,null]));
  Object.assign(market,{date:"2026-11-27",status:"no_same_day_price",has_price:false,has_daily_basic:false});
  const statements=Object.fromEntries(["balancesheet","income","cashflow"].map(k=>[k,{status:"missing_statement",group_id:null,candidate_date:null}]));
  return {schema:"fin24-financial-reader-v1",fin21_manifest_sha256:sha,asof:"2026-11-28",market_date:"2026-11-27",formula_version:"fin21-latest-v1",pit_certified:false,production_published:false,codes:1,rows:[{code:"000001.SZ",period:"20260930",company_type:"1",selection_status:"latest_observed_period",metrics,statements,market,quality:{checks:0,outside_tolerance:0,within_tolerance:0,unavailable:0}}]};
}
test("FIN24 accepts zero and explicit null, keeps provider vs independent ratios separate",()=>{
  const s=parseFinancialSnapshot(fixture(),sha);
  assert.equal(s.rows[0].metrics.ncav.value,0);
  assert.equal(s.rows[0].metrics.roe_ttm.value,null);
  assert.equal(s.rows[0].market.provider_pe_ttm,null);
  assert.equal(s.rows[0].market.pe_latest_ttm,null);
});
test("FIN24 rejects invalid identity, duplicate codes, dates, status/value and missing grid",()=>{
  for(const change of [
    s=>s.fin21_manifest_sha256="b".repeat(64),
    s=>{s.rows.push(s.rows[0]);s.codes=2},
    s=>s.market_date="2026-02-30",
    s=>s.rows[0].metrics.ncav.status="missing",
    s=>delete s.rows[0].metrics.ncav,
    s=>s.rows[0].market.provider_pe_ttm=Infinity,
    s=>s.rows[0].quality.checks=1,
    s=>s.production_published=true
  ]){
    const s=fixture();change(s);
    assert.throws(()=>parseFinancialSnapshot(s,sha),/FIN24-A/);
  }
});
test("FIN24 reads pinned bytes; unknown code is null and returned rows are isolated",async()=>{
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),"fin24-"));
  try{
    const file=path.join(dir,"financial.json"),bytes=Buffer.from(JSON.stringify(fixture()));
    fs.writeFileSync(file,bytes);
    const digest=crypto.createHash("sha256").update(bytes).digest("hex");
    const r=await openUnifiedFinancialReader(file,digest,sha);
    assert.deepEqual(r.listCodes(),["000001.SZ"]);
    assert.equal(r.get("000002.SZ"),null);
    r.get("000001.SZ").metrics.ncav.value=100;
    assert.equal(r.get("000001.SZ").metrics.ncav.value,0);
    await assert.rejects(openUnifiedFinancialReader(file,"0".repeat(64),sha),/hash mismatch/);
  }finally{fs.rmSync(dir,{recursive:true,force:true})}
});
