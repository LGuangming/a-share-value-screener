const test=require("node:test"),assert=require("node:assert/strict");
const fs=require("node:fs"),path=require("node:path"),ts=require("typescript");
const read=p=>fs.readFileSync(path.join(__dirname,"..",p),"utf8");
const mod={exports:{}};
new Function("module","exports",ts.transpileModule(read("lib/comparison-candidates.ts"),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020}}).outputText)(mod,mod.exports);
const {comparisonCandidates}=mod.exports;
const ids=["netnet_v1","ma_trend_research_v0","oversold_reversion_v0","quality_momentum_v0"];
const catalog=ids.map(id=>({id,name:id}));
const a={ts_code:"600001.SH",name:"A",industry:"制造"},b={ts_code:"600002.SH",name:"B",industry:null},c={ts_code:"600003.SH",name:"C",industry:null};
const available=rows=>({data:{rows},error:null});
test("four strategies appear; overlapping hits deduplicate and valid zero stays zero",()=>{
 const {groups,stocks}=comparisonCandidates(catalog,[a,c],{rows:[{...a,is_candidate:true},{...c,is_candidate:false}],error:null},{[ids[1]]:available([a,b,a]),[ids[2]]:available([]),[ids[3]]:available([b])});
 assert.deepEqual(groups.map(g=>g.id),ids);
 assert.deepEqual(groups.map(g=>g.count),[1,2,0,1]);
 assert.equal(stocks.length,3);
 assert.deepEqual(stocks.find(s=>s.ts_code===a.ts_code).hits.map(h=>h.id),[ids[0],ids[1]]);
 assert.deepEqual(stocks.find(s=>s.ts_code===b.ts_code).hits.map(h=>h.id),[ids[1],ids[3]]);
 assert.deepEqual(stocks.find(s=>s.ts_code===c.ts_code).hits,[]);
});
test("unavailable data is unknown, not zero and does not create candidate hits",()=>{
 const {groups,stocks}=comparisonCandidates(catalog,[a],{rows:[{...a,is_candidate:true}],error:"invalid"},{[ids[1]]:{data:null,error:"stale"},[ids[2]]:available([])});
 assert.deepEqual(groups.map(g=>g.count),[null,null,0,null]);
 assert.deepEqual(stocks[0].hits,[]);
});
test("comparison uses the same validated date-matched publication readers as the screener",()=>{
 const page=read("app/compare/page.tsx"),ui=read("components/stock-comparison.tsx");
 assert.match(page,/technicalPublication\(\),qualityPublication\(\)/);
 assert.match(page,/preloadStrategyResults\(snapshot\?\.trade_date\?\?null,technical,quality\)/);
 assert.doesNotMatch(page,/strategies\.filter\(s=>s\.status/);
 assert.match(ui,/groups\.map\(g=><option/);
 assert.match(ui,/候选数量待确认/);
 assert.match(ui,/部分策略尚未发布/);
});

test("scope dropdown uses a subdued focus border and inset keyboard focus",()=>{
 const css=read("app/workspace.css");
 assert.match(css,/\.compare-picker-field select:focus\{outline:none;box-shadow:none;border-color:color-mix/);
 assert.match(css,/\.compare-picker-field select:focus-visible\{outline:2px solid var\(--accent\);outline-offset:-2px\}/);
});
