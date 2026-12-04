const test=require("node:test"),assert=require("node:assert/strict");
const fs=require("node:fs"),path=require("node:path"),ts=require("typescript");
const read=p=>fs.readFileSync(path.join(__dirname,"..",p),"utf8");
const mod={exports:{}};
new Function("module","exports",ts.transpileModule(read("lib/strategy-screen-data.ts"),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020}}).outputText)(mod,mod.exports);
const {preloadStrategyResults}=mod.exports;
const day="2026-12-04",trend="ma_trend_research_v0",reversal="oversold_reversion_v0",quality="quality_momentum_v0";
const row={ts_code:"600001.SH",name:"sample",price:10,industry:null};
const technical={state:"ready",snapshot:{trade_date:day,coverage:{eligible:100,observed_today:99,ready:{[trend]:90,[reversal]:95}},strategies:{[trend]:[row],[reversal]:[]}}};
const q={state:"ready",snapshot:{trade_date:day,report_date:"2026-09-30",coverage:{eligible:95,market_ready:90,ready:80},rows:[row]}};
test("all strategies are immediately available from same-session server data, including valid zero candidates",()=>{
 const result=preloadStrategyResults(day,technical,q);
 assert.deepEqual(result[trend].data.rows,[row]);
 assert.equal(result[reversal].error,null);
 assert.deepEqual(result[reversal].data.rows,[]);
 assert.equal(result[reversal].data.coverage.ready,95);
 assert.equal(result[quality].data.report_date,"2026-09-30");
 assert.equal(result[quality].data.coverage.observed_today,90);
});
test("unavailable or mismatched data never appears as a successful zero-candidate screen",()=>{
 const result=preloadStrategyResults("2026-12-07",technical,{state:"stale",available_date:day,market_date:"2026-12-07"});
 for(const id of [trend,reversal,quality]){assert.equal(result[id].data,null);assert.ok(result[id].error);}
 assert.match(result[quality].error,/2026-12-04/);
 assert.equal(preloadStrategyResults(null,technical,q)[trend].data,null);
 assert.equal(preloadStrategyResults(day,null,{state:"error"})[quality].data,null);
});
test("strategy switches do not fetch results; refresh is explicitly user initiated",()=>{
 const component=read("components/technical-screen.tsx"),sw=read("components/strategy-switch.tsx");
 assert.doesNotMatch(component,/\bfetch\s*\(|正在读取已计算结果/);
 assert.match(component,/const \{data,error\}=result/);
 assert.match(sw,/result=\{preloaded\?\.\[selected.id\]/);
 assert.match(sw,/onClick=\{refreshResults\}/);
 const chooser=sw.slice(sw.indexOf("function chooseStrategy"),sw.indexOf("  return <>"));
 assert.doesNotMatch(chooser,/router\.refresh|fetch\(|refreshResults/);
 for(const p of ["app/page.tsx","app/signals/page.tsx"])assert.match(read(p),/preloaded=\{preloadStrategyResults\(snapshot\?\.trade_date\?\?null,technical,quality\)\}/);
});
