const test=require("node:test"),assert=require("node:assert/strict");
const fs=require("node:fs"),path=require("node:path"),ts=require("typescript");
const {Pool,types}=require("pg"),{randomBytes}=require("node:crypto");
const cache=new Map();
function load(name){
  if(cache.has(name))return cache.get(name).exports;
  const m={exports:{}};cache.set(name,m);
  const source=fs.readFileSync(path.join(__dirname,"../lib",name+".ts"),"utf8");
  const js=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
  new Function("module","exports","require",js)(m,m.exports,n=>n==="server-only"?{}:n.startsWith("./")?load(n.slice(2)):require(n));
  return m.exports;
}
const shadow=load("fin24-shadow"),display=load("fin24-shadow-display");
const id={snapshot_id:"a".repeat(64),source_sha:"b".repeat(64),asof:"2026-11-28",market_date:"2026-11-27",formula_version:"fin21-latest-v1"};
const row={...id,code:"000001.SZ",projection:{price:0,pb:null,providerPe:5,independentPe:6,ncav:40,ncavStatus:"ok",parentProfitTtm:null,profitStatus:"metric_missing",period:"20260930"}};
test("legacy is default and does not query shadow database; unknown modes rejected",async()=>{
  assert.equal(shadow.resolveShadowMode(undefined),"legacy");
  assert.equal(shadow.resolveShadowMode("shadow"),"shadow");
  assert.equal(shadow.resolveShadowMode("standardized"),"standardized");
  assert.throws(()=>shadow.resolveShadowMode("production"));
  const previous=process.env.FIN24_READ_MODE;
  try{process.env.FIN24_READ_MODE="legacy";assert.deepEqual(await shadow.shadowDetail("000001.SZ"),{state:"disabled"});
    assert.deepEqual(await shadow.shadowScreen("2026-11-27"),{state:"disabled"});
  }finally{if(previous===undefined)delete process.env.FIN24_READ_MODE;else process.env.FIN24_READ_MODE=previous;}
});
test("screen projection retains zero/null, provider versus independent PE, dates and exact grain",async()=>{
  const q=async(sql,params)=>{assert.match(sql,/shadow_current_listed/);assert.deepEqual(params,[]);return [row]};
  const r=await shadow.readShadowScreen(q,"2026-11-27");
  assert.equal(r.state,"ready");assert.equal(r.rows[0].price,0);assert.equal(r.rows[0].pb,null);
  assert.equal(r.rows[0].providerPe,5);assert.equal(r.rows[0].independentPe,6);
  assert.deepEqual(await shadow.readShadowScreen(q,"2026-11-26"),{state:"date_mismatch"});
  await assert.rejects(shadow.readShadowScreen(async()=>[row,row],"2026-11-27"),/duplicate/);
  await assert.rejects(shadow.readShadowScreen(async()=>[row,{...row,code:"000002.SZ",snapshot_id:"c".repeat(64)}],"2026-11-27"),/mixed snapshots/);
  await assert.rejects(shadow.readShadowScreen(async()=>[{...row,projection:{...row.projection,ncavStatus:"missing"}}],"2026-11-27"),/status/);
});
test("independent market date is permitted only in standardized display mode",async()=>{
  const next={...row,market_date:"2026-11-30"};
  await assert.rejects(shadow.readShadowScreen(async()=>[next],"2026-11-30"),/invalid dates/);
  const q=async(sql)=>{assert.match(sql,/fin24_display.display_current_listed/);return [next]};
  const r=await shadow.readShadowScreen(q,"2026-11-30","standardized");
  assert.equal(r.state,"ready");assert.equal(r.identity.displayMode,"standardized");
  assert.equal(r.identity.asof,"2026-11-28");assert.equal(r.identity.marketDate,"2026-11-30");
  assert.deepEqual(await shadow.readShadowScreen(q,"2026-11-27","standardized"),{state:"date_mismatch"});
});
test("comparison rejects mixed snapshot versions and missing/invalid codes never fabricate data",async()=>{
  const ready=x=>({state:"ready",identity:{snapshotId:x}});
  assert.equal(display.coherentShadowDetails([ready("a"),ready("a"),{state:"not_covered"}]),true);
  assert.equal(display.coherentShadowDetails([ready("a"),ready("b")]),false);
  assert.deepEqual(await shadow.readShadowDetail(async()=>{throw Error("should not query")},"x';DROP TABLE stocks"),{state:"not_covered"});
  assert.deepEqual(await shadow.readShadowDetail(async()=>[],"000001.SZ"),{state:"not_covered"});
});
test("real FIN24-B fixture, restricted PostgreSQL reader and no write access",{skip:!process.env.FIN24_DB_URL},async()=>{
  const u=new URL(process.env.FIN24_DB_URL);
  assert.equal(u.hostname,"127.0.0.1");assert.equal(u.pathname,"/ashare_test");assert.equal(u.username,"fixture_admin");
  const admin=new Pool({connectionString:u.href,max:1});
  const password=randomBytes(20).toString("hex");
  let p;
  try{
    await admin.query("CREATE ROLE fin24_fixture_reader LOGIN PASSWORD '"+password+"'");
    await admin.query("GRANT USAGE ON SCHEMA fin24_research TO fin24_fixture_reader; GRANT SELECT ON fin24_research.shadow_rows,fin24_research.shadow_current_listed TO fin24_fixture_reader; GRANT USAGE ON SCHEMA fin24_display TO fin24_fixture_reader; GRANT SELECT ON fin24_display.display_rows,fin24_display.display_current_listed TO fin24_fixture_reader");
    u.username="fin24_fixture_reader";u.password=password;
    p=new Pool({connectionString:u.href,max:1,options:"-c default_transaction_read_only=on",
      types:{getTypeParser:(oid,format)=>oid===1082&&format!=="binary"?x=>x:format==="binary"?types.getTypeParser(oid,"binary"):types.getTypeParser(oid,"text")}});
    const q=async(sql,values)=>(await p.query(sql,values)).rows;
    const d=await shadow.readShadowDetail(q,"000001.SZ");
    assert.equal(d.state,"ready");
    assert.equal(d.row.metrics.ncav.value,40);
    assert.equal(d.row.market.provider_pe_ttm,5);
    assert.equal(d.row.security.listing_certified,false);
    const split=await shadow.readShadowDetail(q,"000001.SZ","standardized");
    assert.equal(split.state,"ready");assert.equal(split.identity.displayMode,"standardized");
    assert.equal(split.row.metrics.ncav.value,40);
    assert.equal(split.identity.asof,"2026-11-28");
    const [dp]=await q("SELECT has_table_privilege('fin24_display.finance_versions','SELECT') AS direct_read,has_table_privilege('fin24_display.pointer','UPDATE') AS can_write",[]);
    assert.equal(dp.direct_read,false);assert.equal(dp.can_write,false);
    assert.equal((await shadow.readShadowScreen(q,"2026-11-27")).state,"not_covered");
    assert.equal((await q("SELECT current_setting('transaction_read_only') AS ro, has_table_privilege('fin24_research.row_versions','SELECT') AS direct_read, has_table_privilege('fin24_research.shadow_pointer','UPDATE') AS can_write",[]))[0].ro,"on");
    const [priv]=await q("SELECT has_table_privilege('fin24_research.row_versions','SELECT') AS direct_read,has_table_privilege('fin24_research.shadow_pointer','UPDATE') AS can_write",[]);
    assert.equal(priv.direct_read,false);assert.equal(priv.can_write,false);
    await assert.rejects(q("UPDATE fin24_research.shadow_pointer SET snapshot_id=NULL",[]),/read-only|permission denied/);
  }finally{
    if(p)await p.end();
    await admin.query("REVOKE ALL ON fin24_research.shadow_rows,fin24_research.shadow_current_listed FROM fin24_fixture_reader; REVOKE USAGE ON SCHEMA fin24_research FROM fin24_fixture_reader; REVOKE ALL ON fin24_display.display_rows,fin24_display.display_current_listed FROM fin24_fixture_reader; REVOKE USAGE ON SCHEMA fin24_display FROM fin24_fixture_reader; DROP ROLE fin24_fixture_reader").catch(()=>{});
    await admin.end();
  }
});
