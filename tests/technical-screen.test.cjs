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
