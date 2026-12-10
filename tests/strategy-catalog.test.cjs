const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");

const dir=path.join(__dirname,"..");
const catalog=JSON.parse(fs.readFileSync(path.join(dir,"strategies/catalog.json"),"utf8"));
const file=p=>fs.readFileSync(path.join(dir,p),"utf8");

test("strategy registry has unique stable IDs and requires declared data",()=>{
  assert.ok(catalog.length>=4);
  const ids=catalog.map(x=>x.id);
  assert.equal(new Set(ids).size,ids.length);
  for(const row of catalog){
    assert.match(row.id,/^[a-z0-9_]+$/);
    assert.ok(row.version);
    assert.ok(["live","research","planned"].includes(row.status));
    assert.ok(Array.isArray(row.parameters));
    assert.ok(row.requirements.length>0);
    for(const p of row.parameters){
      assert.ok(p.min<=p.default && p.default<=p.max);
    }
  }
});

test("only Net-Net can claim current daily live status",()=>{
  assert.deepEqual(catalog.filter(x=>x.status==="live").map(x=>x.id),["netnet_v1"]);
  assert.equal(catalog.find(x=>x.id==="ma_trend_research_v0").status,"research");
});

test("catalog is used by strategy center, detail page and backtest experiment page",()=>{
  assert.match(file("lib/strategies.ts"),/catalogJson/);
  assert.match(file("app/strategies/page.tsx"),/strategies\.map/);
  assert.match(file("app/strategies/[id]/page.tsx"),/findStrategy/);
  assert.match(file("components/backtest-strategy-panel.tsx"),/<StrategyPicker/);
  assert.match(file("components/strategy-picker.tsx"),/options=strategies/);
  assert.match(file("components/nav.tsx"),/href: "\/strategies"/);
});

test("parameter editor is explicitly a non-executing draft",()=>{
  const editor=file("components/strategy-draft.tsx");
  assert.match(editor,/draft_not_executable/);
  assert.match(editor,/setValues/);
  assert.match(editor,/navigator\.clipboard\.writeText/);
  assert.doesNotMatch(editor,/fetch\(|localStorage\.setItem/);
});

test("production homepage still labels the running Net-Net strategy",()=>{
  assert.match(file("app/page.tsx"),/<StrategySwitch mode="screen"/);
  assert.match(file("components/strategy-switch.tsx"),/strategyStatusLabel\[selected\.status\]/);
  assert.match(file("components/strategy-switch.tsx"),/selected\.status === "live" && selected\.id === "netnet_v1"/);
  assert.match(file("app/backtest/page.tsx"),/暂无已发布的历史回测绩效/);
});

test("technical daily display status is driven by verified publication rather than backtest status",()=>{
  assert.match(file("components/strategy-switch.tsx"),/isTechnicalId\(selected.id\)&&!technicalReady\?"每日筛选待更新"/);
  assert.match(file("app/page.tsx"),/technical\?\.state==="ready"/);
  assert.match(file("app/strategies/page.tsx"),/counts.has\(s.id\)\?"每日筛选运行中":"每日筛选待更新"/);
  assert.match(file("components/technical-screen.tsx"),/当前不是零候选/);
  assert.match(file("components/strategy-switch.tsx"),/UnpublishedStrategyScreen/);
});

test("Net-Net historical dates execute the actual web validator and match the VPS job identity",()=>{
  const ts=require("typescript");
  const vm=require("node:vm");
  const crypto=require("node:crypto");
  const mod={exports:{}};
  vm.runInNewContext(ts.transpileModule(file("lib/backtest-parameter-contract.ts"),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,{exports:mod.exports});
  const v=mod.exports;
  const legacy={strategy_id:"netnet_v1",initial_cash:100000,holding_sessions:120,max_positions:15,exposure_cap_percent:100,stop_loss_percent:null,min_reversal_signals:null};
  const p={...legacy,start_date:"2024-01-01",end_date:"2024-12-31"};
  const validated=v.validateParameterRequest(p);
  assert.equal(JSON.stringify(validated),JSON.stringify(p));
  const engine=v.engineIdentity(p.strategy_id,validated);
  assert.equal(crypto.createHash("sha256").update(JSON.stringify([v.PARAMETER_SCHEMA,engine.profile,engine.engine_revision,validated])).digest("hex"),"4743ca562c189be4a9f174c48fa303a6c5846ce960a8df0b52134d3a03a54c7c");
  assert.equal(JSON.stringify(v.workerArguments(validated).slice(-2)),JSON.stringify(["2024-01-01","2024-12-31"]));
  assert.equal(JSON.stringify(v.validateParameterRequest(legacy)),JSON.stringify(legacy));
  assert.equal(v.validHistoricalDate("2024-02-29"),true);
  for(const bad of [{...legacy,start_date:"2024-01-01"},{...p,start_date:"2024-02-30"},{...p,start_date:"2025-01-01"},{...p,end_date:"2026-01-01"},{...p,strategy_id:"quality_momentum_v0"}])assert.throws(()=>v.validateParameterRequest(bad));
});

test("V5 OOS browser contract matches actual VPS job and rejects parameter changes and cross-year intervals",()=>{
  const ts=require("typescript"),crypto=require("node:crypto"),mod={exports:{}};
  new Function("exports",ts.transpileModule(file("lib/backtest-parameter-contract.ts"),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText)(mod.exports);
  const v=mod.exports;
  const p={strategy_id:"netnet_v1",initial_cash:100000,holding_sessions:120,max_positions:15,exposure_cap_percent:100,stop_loss_percent:null,min_reversal_signals:null,start_date:"2026-04-01",end_date:"2026-09-30"};
  const valid=v.validateParameterRequest(p),engine=v.engineIdentity(p.strategy_id,valid);
  assert.deepEqual(valid,p);
  assert.equal(crypto.createHash("sha256").update(JSON.stringify([v.PARAMETER_SCHEMA,engine.profile,engine.engine_revision,valid])).digest("hex"),"9a8a421d27effe4f9f72b06e1d892defabcc904bb3af08204ea601cd04149408");
  assert.deepEqual(v.workerArguments(valid),["run","2026-04-01","2026-09-30"]);
  for(const change of [{initial_cash:200000},{holding_sessions:119},{max_positions:14},{exposure_cap_percent:80},{stop_loss_percent:5},{start_date:"2025-12-01"},{end_date:"2026-11-30"},{start_date:"2026-02-30"},{strategy_id:"quality_momentum_v0"}])assert.throws(()=>v.validateParameterRequest({...p,...change}));
  assert.match(file("lib/backtest-parameter-queue.ts"),/if\(isOosDate\(p\)&&!await oosQueueEnabled\(\)\)fail\("OOS_QUEUE_DISABLED"\)/);
  assert.match(file("app/backtest/page.tsx"),/readOosDateResult\(selectedJob\)/);
  assert.match(file("components/backtest-parameter-workspace.tsx"),/isOosDate\(j.parameters\)===oosMode/);
});

test("backtest parameter typography isolates native checkbox from full-width inputs",()=>{
  const css=file("app/theme-orange.css"),ui=file("components/backtest-parameter-workspace.tsx");
  assert.match(ui,/className="backtest-config backtest-parameter-workspace"/);
  assert.match(ui,/className="bt-param-checkbox"><input type="checkbox"/);
  assert.match(ui,/className="bt-param-job-header"/);
  assert.doesNotMatch(css,/\.backtest-config input\s*\{/);
  assert.match(css,/\.bt-param-checkbox input\[type="checkbox"\]\s*\{[^}]*width:16px;height:16px/);
  assert.match(css,/\.backtest-parameter-workspace input:not\(\[type="checkbox"\]\),\.backtest-parameter-workspace \.backtest-select-shell select\s*\{[^}]*font-size:14px/);
  assert.match(css,/\.backtest-parameter-workspace \.backtest-select-shell\s*\{background:var\(--surface\)/);
});

test("parameter explanations share the strategy introduction typography; no repeated version badges",()=>{
  const css=file("app/theme-orange.css");
  assert.match(css,/\.bt-strategy-context\.strategy-selected p,\.backtest-parameter-workspace \.bt-param-note\{[^}]*font-size:12px;[^}]*font-weight:400;[^}]*line-height:1\.65;[^}]*color:var\(--muted\)/);
  for(const name of ["app/backtest/page.tsx","components/backtest-parameter-workspace.tsx","components/backtest-strategy-panel.tsx","components/backtest-research-results.tsx","components/backtest-oos-results.tsx","components/backtest-oos-date-results.tsx"]){
    assert.doesNotMatch(file(name),/研究版|未认证|未正式认证/);
  }
  assert.match(file("components/backtest-research-results.tsx"),/正式回测认证尚未完成/);
  assert.match(file("components/backtest-oos-date-results.tsx"),/复权价格代理，非正式现金流水/);
});
