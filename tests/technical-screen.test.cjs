const test=require("node:test"),assert=require("node:assert/strict");
const fs=require("node:fs"),path=require("node:path"),ts=require("typescript");
const source=fs.readFileSync(path.join(__dirname,"../lib/technical-screen.ts"),"utf8");
const mod={exports:{}};
new Function("module","exports",ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020}}).outputText)(mod,mod.exports);
const {validateTechnicalSnapshot,TECHNICAL_IDS:[trend,reversal]}=mod.exports;
function fixture(){return {schema:"technical-daily-screen-v1",status:"research_preview",trade_date:"2026-12-04",window_start:"2026-06-01",sessions:120,
coverage:{eligible:100,observed_today:95,ready:{[trend]:90,[reversal]:92}},strategies:{[trend]:[],[reversal]:[]}};}
test("valid zero candidates is distinct from absent data",()=>{
 assert.equal(validateTechnicalSnapshot(fixture()).strategies[trend].length,0);
 const x=fixture();x.coverage.ready[trend]=0;assert.throws(()=>validateTechnicalSnapshot(x));
});
test("invalid or missing candidate data fails closed",()=>{
 const x=fixture();x.strategies[trend].push({ts_code:"300001.SZ",price:1,score:1});
 assert.throws(()=>validateTechnicalSnapshot(x));
});

test("technical strategy summary distinguishes published zero, unavailable, and stale day",()=>{
 const src=fs.readFileSync(path.join(__dirname,"../lib/strategy-summary.ts"),"utf8");
 const m={exports:{}};
 new Function("module","exports",ts.transpileModule(src,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020}}).outputText)(m,m.exports);
 const group=m.exports.technicalSummaryGroup;
 assert.equal(group(trend,"trend",fixture(),"2026-12-04").state,"ready");
 assert.deepEqual(group(trend,"trend",fixture(),"2026-12-04").rows,[]);
 assert.equal(group(trend,"trend",null,"2026-12-04").state,"error");
 assert.equal(group(trend,"trend",fixture(),"2026-12-03").state,"unpublished");
 const x=fixture();x.strategies[trend].push({ts_code:"600000.SH",name:"sample",industry:null,price:10});
 const r=group(trend,"trend",x,"2026-12-04").rows[0];
 assert.equal(r.market_cap_yuan,null);assert.equal(r.is_candidate,true);
});
