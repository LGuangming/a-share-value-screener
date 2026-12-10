const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const read=(p)=>fs.readFileSync(path.join(__dirname,"..",p),"utf8");

test("both screener and trading observation use a shared strategy switch",()=>{
  assert.match(read("app/page.tsx"),/<StrategySwitch mode="screen"/);
  assert.match(read("app/signals/page.tsx"),/<StrategySwitch mode="signals"/);
  const sw=read("components/strategy-switch.tsx");
  assert.match(sw,/<StrategyPicker value=\{selectedId\} onChange=\{chooseStrategy\}/);
  assert.match(sw,/selected\.parameters\.map/);
  assert.match(sw,/selected\.requirements\.map/);
  assert.match(sw,/window\.history\.replaceState/);
  assert.match(sw,/netnet_v1/);
  assert.match(sw,/strategy-state/);
});

test("research and planned strategies cannot inherit Net-Net candidate stocks",()=>{
  const s=read("components/strategy-switch.tsx");
  assert.match(s,/selected\.status === "live" && selected\.id === "netnet_v1"/);
  assert.match(s,/hidden=\{!canShowLive\}/);
  assert.match(s,/尚未发布\{mode === "screen"/);
  assert.match(read("app/signals/page.tsx"),/Net-Net候选股票复核清单/);
});

test("screener tab changes and filtering are client-only and paginated",()=>{
  const s=read("components/screener-results.tsx");
  assert.match(s,/"use client"/);
  assert.match(s,/useMemo/);
  assert.match(s,/setView\(/);
  assert.match(s,/aria-selected=\{view === key\}/);
  assert.doesNotMatch(s,/window\.history\.replaceState/);
  assert.match(s,/Filter views and keystrokes are local-only UI state/);
  assert.match(s,/filtered\.slice\(0,visibleCount\)/);
  assert.match(s,/setVisibleCount\(n=>n\+100\)/);
  assert.doesNotMatch(s,/router\.refresh\(\)|router\.push\(/);
});

test("database queries are strategy-keyed, cached, and still require published scan",()=>{
  const s=read("lib/data.ts");
  assert.match(s,/unstable_cache/);
  assert.match(s,/revalidate: 90/);
  assert.match(s,/r\.strategy=\$\{strategy\}/);
  assert.match(s,/j\.status='success'/);
  assert.match(s,/screeningRows\(day: string, strategy: string/);
  assert.match(read("components/nav.tsx"),/label: "选股中心"/);
  assert.doesNotMatch(read("components/nav.tsx"),/ResizeObserver/);
});

test("loading fallback is present for uncached initial navigation",()=>{
  const loading = read("app/loading.tsx");
  assert.match(loading,/route-loading-indicator/);
  assert.doesNotMatch(loading,/A-SHARE RESEARCH WORKSPACE/);
  assert.doesNotMatch(loading,/正在加载研究数据/);
});

test("Net-Net is the default while explicit URL selection remains navigable",()=>{
  const sw=read("components/strategy-switch.tsx");
  assert.match(sw,/findStrategy\(id \?\? ""\)\?\.id \?\? "netnet_v1"/);
  assert.doesNotMatch(sw,/sessionStorage\.getItem/);
  const nav=read("components/nav.tsx");
  assert.match(nav,/href === "\/methodology"/);
  assert.doesNotMatch(nav,/sessionStorage\.getItem/);
});

test("screening methods are per strategy and carry explicit research limitations",()=>{
  const page=read("app/methodology/page.tsx");
  const method=read("components/strategy-methodology.tsx");
  assert.match(page,/<StrategySwitch mode="methodology"/);
  for(const id of ["netnet_v1","ma_trend_research_v0","oversold_reversion_v0","quality_momentum_v0"]){
    assert.ok(method.includes(id),"Missing strategy guide: "+id);
  }
  assert.match(method,/历史时点股票池另行验收/);
  assert.match(method,/20日调仓仅为待回测参数/);
  assert.doesNotMatch(method,/研究版|未正式认证/);
});

test("loading and screen errors do not pretend the saved Net-Net results are zero",()=>{
  const data=read("lib/data.ts");
  const page=read("app/page.tsx");
  assert.match(data,/screeningRowsStatus/);
  assert.match(data,/股票筛选结果暂不可用/);
  assert.match(page,/scan\.error/);
  assert.match(page,/筛选结果暂不可用/);
});

test("route and strategy change animations respect reduced-motion",()=>{
  assert.match(read("app/template.tsx"),/route-transition/);
  const css=read("app/globals.css");
  assert.match(css,/@keyframes route-fade-in/);
  assert.match(css,/@keyframes strategy-fade-in/);
  assert.match(css,/prefers-reduced-motion/);
});

test("Vercel keeps Neon HTTPS by default; VPS TCP uses only the reader credential",()=>{
  const data=read("lib/data.ts"),db=read("lib/db.ts");
  const pkg=JSON.parse(read("package.json"));
  assert.equal(typeof pkg.dependencies["@neondatabase/serverless"],"string");
  assert.equal(typeof pkg.dependencies.pg,"string");
  assert.match(data,/import \{ connection \} from "\.\/db"/);
  assert.match(db,/neon\(url, \{ arrayMode: false, fullResults: false \}\)/);
  assert.match(db,/process\.env\.DATABASE_READ_URL/);
  assert.doesNotMatch(db,/process\.env\.DATABASE_URL\b/);
});

test("Value Radar branding uses text only on desktop and mobile", () => {
  const nav = read("components/nav.tsx");
  assert.match(nav,/<strong>价值雷达<\/strong>/);
  assert.match(nav,/className="mobile-brand"[^>]*>价值雷达<\/Link>/);
  assert.doesNotMatch(nav,/className="brand-icon"/);
  assert.doesNotMatch(nav,/<Radar size=\{20\}/);
});

test("stock lookup filters on every keystroke, ranks exact and prefix codes first", () => {
  const search = read("components/screener-results.tsx");
  assert.match(search,/onChange=\{e => updateSearch\(e\.target\.value\)\}/);
  assert.match(search,/if \(code === needle\) return 0/);
  assert.match(search,/if \(name === needle\) return 1/);
  assert.match(search,/if \(code\.startsWith\(needle\)\) return 2/);
  assert.match(search,/if \(name\.startsWith\(needle\)\) return 3/);
  assert.match(search,/const filtered = needle \? matches : tabRows/);
  assert.match(search,/const suggestions = matches\.slice\(0, 8\)/);
  assert.match(search,/role="combobox"/);
  assert.match(search,/role="listbox"/);
  assert.match(search,/role="option"/);
  assert.match(search,/event\.key === "ArrowDown"/);
  assert.match(search,/event\.key === "Enter"/);
  assert.match(search,/onClick=\{\(\) => chooseSuggestion\(row\.ts_code\)\}/);
  assert.match(search,/当前选项卡/);
  assert.doesNotMatch(search,/fetch\(|router\.refresh\(|router\.push\(/);
});

test("live suggestions respect the current tab and thresholds and show no industry",()=>{
  const search = read("components/screener-results.tsx");
  assert.match(search,/const tabRows = useMemo\(\(\) => baseRows\.filter/);
  assert.match(search,/if \(view === "strict"\) return row\.is_candidate/);
  assert.match(search,/if \(view === "gaps"\) return row\.status === "DATA_GAP"/);
  assert.match(search,/matchesBounds\(row,\{maxPrice,maxPb,includeMissingPb\}\)/);
  assert.match(search,/return tabRows\.map\(\(row, index\)/);
  assert.match(search,/const filtered = needle \? matches : tabRows/);
  assert.match(search,/aria-label=\{\x60\$\{viewLabel\}股票搜索结果\x60\}/);
  assert.match(search,/className="stock-suggestion-name"/);
  assert.match(search,/className="stock-suggestion-code"/);
  const dropdown=search.slice(search.indexOf('className="stock-suggestions">'),search.indexOf('        <div className="column-control" ref={advancedAnchor}'));
  assert.doesNotMatch(dropdown,/row\.industry/);
  const css=read("app/globals.css");
  assert.match(css,/\.stock-suggestions\{position:absolute/);
  assert.match(css,/\.stock-suggestion\{display:grid/);
});

test("Git pushes do not automatically deploy; manually select the release commit",()=>{
  const config=JSON.parse(read("vercel.json"));
  assert.equal(config.git.deploymentEnabled,false);
});

test("Strategy selector shares the searchable picker and expandable strategy parameters",()=>{
  const component=read("components/strategy-switch.tsx");
  const css=read("app/theme-orange.css");
  assert.match(component,/selected\.parameters\.map/);
  assert.match(component,/selected\.requirements\.map/);
  assert.match(component,/<details className="strategy-context"/);
  assert.match(component,/<summary>策略参数与数据条件<\/summary>/);
  assert.match(css,/\.catalog-strategy-popover\{/);
  assert.match(css,/\.strategy-context\[open\]>\.strategy-context-body \{animation:/);
});

test("review table displays as many complete reasons as fit on two lines",()=>{
  const page=read("app/signals/page.tsx");
  const client=read("components/review-reasons.tsx");
  const css=read("app/theme-orange.css");
  assert.match(page,/import ReviewReasons from/);
  assert.match(page,/<ReviewReasons reasons=\{review\.reasons\.map/);
  assert.match(client,/new ResizeObserver\(update\)/);
  assert.match(client,/if \(line > 2\) return false/);
  assert.match(client,/const hiddenCount = reasons\.length - visibleCount/);
  assert.match(client,/另有\{hiddenCount\}项/);
  assert.match(client,/title=\{reasons\.map\(reason => reason\.label\)\.join/);
  assert.match(css,/\.review-table tbody tr\{height:72px;\}/);
  assert.match(css,/\.review-reasons \{/);
  assert.match(css,/gap:2px 4px/);
  assert.match(css,/\.review-table th:nth-child\(6\)\{width:auto;\}/);
});

test("V2 strategy center uses an accessible research table",()=>{
  const page=read("app/strategies/page.tsx");
  assert.match(page,/className="results-table strategy-library-table"/);
  assert.match(page,/<thead>/);
  assert.match(page,/strategies\.map/);
  assert.match(page,/strategyStatusLabel\[s\.status\]/);
  assert.match(page,/s\.requirements\.map/);
});

test("V2 orange accent is separate from semantic risk colors",()=>{
  const theme=read("app/theme-orange.css");
  const layout=read("app/layout.tsx");
  assert.match(layout,/import "\.\/theme-orange\.css"/);
  assert.match(theme,/--accent:#D04A02;/);
  assert.match(theme,/--green:#237551;/);
  assert.match(theme,/--orange:#EB8C00;/);
  assert.match(theme,/\.nav-link\.is-active/);
  assert.match(theme,/\.review-conclusion-pass/);
  assert.match(theme,/\.review-conclusion-block/);
  assert.match(theme,/prefers-reduced-motion:reduce/);
  assert.match(theme,/\.market-panel \.results-table thead th \{position:sticky/);
});

test("screener view switches never update Next.js searchParams or remount the loading fallback",()=>{
  const screen = read("components/screener-results.tsx");
  const loader = read("app/loading.tsx");
  const css = read("app/globals.css");
  assert.match(screen,/function setFilter\(_param: string, _value: string, update: \(\) => void\)/);
  assert.match(screen,/onClick=\{\(\) => setFilter\("view",key,\(\)=>setView\(key\)\)\}/);
  assert.doesNotMatch(screen,/window\.history\.replaceState/);
  assert.match(loader,/route-loading-indicator/);
  assert.doesNotMatch(loader,/A-SHARE RESEARCH WORKSPACE/);
  assert.match(css,/\.route-loading-indicator\{position:relative/);
});

test("V2 page controls preserve local filtering and use actual research data",()=>{
  const screen=read("components/screener-results.tsx");
  const stock=read("app/stocks/[code]/page.tsx");
  const backtest=read("app/backtest/page.tsx");
  const config=read("components/backtest-config.tsx");
  assert.match(screen,/function sortBy/);
  assert.match(screen,/aria-sort=/);
  assert.match(screen,/function exportRows/);
  assert.match(screen,/filtered\.map/);
  assert.match(screen,/if\(av===null\)/);
  assert.match(stock,/ResearchTabs/);
  assert.match(stock,/stock\.ncav_yuan/);
  assert.match(backtest,/BacktestStrategyPanel/);
  assert.match(read("components/backtest-strategy-panel.tsx"),/<BacktestConfig strategy=\{active\}/);
  assert.match(backtest,/暂无已发布的历史回测绩效/);
  assert.match(config,/draft_not_executable/);
  assert.match(config,/disabled>运行回测/);
  assert.doesNotMatch(config,/fetch\(/);
});

test("single-row toolbar keeps export and settings together with unclipped dropdowns",()=>{
  const css=read("app/theme-orange.css");
  const screen=read("components/screener-results.tsx");
  assert.match(css,/\.market-panel>\.filters \{[^}]*flex-wrap:nowrap[^}]*overflow:visible/);
  assert.match(css,/\.market-panel>\.filters>\.filter-form \{[^}]*justify-content:safe flex-end[^}]*min-width:0[^}]*flex-wrap:nowrap[^}]*overflow-x:auto/);
  assert.match(screen,/<ToolbarFlyout anchor=\{searchAnchor\}/);
  assert.match(screen,/<ToolbarFlyout anchor=\{columnAnchor\}/);
  assert.match(read("components/toolbar-flyout.tsx"),/createPortal/);
});
test("strategy summary is a selectable union, not a new strategy or fabricated result",()=>{
  const sw=read("components/strategy-switch.tsx");
  const page=read("app/page.tsx");
  const summary=read("components/strategy-summary.tsx");
  assert.ok(sw.includes('id:"summary",name:"策略汇总"'));assert.ok(sw.includes('extraOptions={mode==="screen"?SUMMARY_OPTIONS:undefined}'));
  assert.match(sw,/showSummary \? /);
  assert.match(page,/strategy.status !== "live"/);
  assert.match(page,/screeningRowsStatus\(snapshot.trade_date,strategy.id\)/);
  assert.match(summary,/type="checkbox"/);
  assert.match(summary,/命中策略/);
  const ts=require("typescript");
  const m={exports:{}};
  new Function("module","exports",ts.transpileModule(read("lib/strategy-summary.ts"),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020}}).outputText)(m,m.exports);
  const row=(code,candidate=true)=>({ts_code:code,name:code,industry:null,price:1,market_cap_yuan:10,is_candidate:candidate});
  const groups=[{id:"a",name:"A",state:"ready",rows:[row("001"),row("002"),row("004",false)]},{id:"b",name:"B",state:"ready",rows:[row("001"),row("003")]},{id:"c",name:"C",state:"unpublished",rows:[row("005")]}];
  const union=m.exports.combineStrategyResults(groups,["a","b","c"]);
  assert.deepEqual(union.map(r=>[r.ts_code,r.hits.length]),[["001",2],["002",1],["003",1]]);
  assert.deepEqual(m.exports.combineStrategyResults(groups,["b"]).map(r=>r.ts_code),["001","003"]);
  assert.deepEqual(m.exports.combineStrategyResults(groups,[]),[]);
});

test("V3 workstation shares actual archive chart and read-only candidate data",()=>{
  const page=read("app/research/page.tsx"),workspace=read("components/research-workspace.tsx");
  const detail=read("app/api/research/[code]/route.ts");
  assert.match(page,/combineStrategyResults/);
  assert.match(page,/screeningRowsStatus/);
  assert.match(workspace,/<MarketChart/);
  assert.match(workspace,/detail\?\.recent\.map/);
  assert.match(detail,/stockDetail\(code\)/);
  assert.match(read("lib/data.ts"),/FROM stocks\s+WHERE strpos/);
  assert.match(read("components/nav.tsx"),/label: "行情研究"/);
});
test("V3 controls persist browser-local preferences, and preview uses a modal",()=>{
  const prefs=read("components/workspace-preferences.tsx"),screen=read("components/screener-results.tsx");
  assert.match(prefs,/localStorage\.setItem/);
  assert.match(prefs,/value-radar-watchlist-v1/);
  assert.match(screen,/value-radar-columns-v3/);
  assert.match(screen,/setPointerCapture/);
  assert.match(screen,/moveColumn/);
  assert.match(screen,/<PreviewButton/);
  assert.match(read("components/stock-preview.tsx"),/showModal\(/);
  assert.match(read("components/global-command.tsx"),/e\.ctrlKey\|\|e\.metaKey/);
  const css=read("app/workspace.css");
  assert.match(css,/data-theme=dark/);
  assert.match(css,/data-density=compact/);
  assert.match(css,/prefers-reduced-motion:reduce/);
});

test("V3 mini trends are opt-in, capped and use the actual close history",()=>{const screen=read("components/screener-results.tsx");assert.match(screen,/useMiniTrends\(trendCodes,mini\)/);assert.match(screen,/slice\(0,25\)/);assert.match(read("lib/data.ts"),/recentMiniTrends/);assert.match(read("app/api/research/trends/route.ts"),/codes.length>25/);assert.match(screen,/watchOnly/);});

test("V3 polish keeps search height stable, preserves tabs, and uses readable strategy columns and review cards",()=>{
  const screen=read("components/screener-results.tsx"),home=read("app/page.tsx"),strategies=read("app/strategies/page.tsx"),signals=read("app/signals/page.tsx"),css=read("app/theme-orange.css");
  assert.doesNotMatch(screen,/匹配 \{matches\.length\} 只 \/ 当前/);
  assert.match(screen,/Net-Net筛选结果 <span className="count-badge" aria-live="polite">/);
  assert.doesNotMatch(home,/Net-Net筛选步骤|数据及交易状态/);
  assert.match(css,/\.market-panel>\.filters>\.tabs \{[^}]*min-width:max-content/);
  assert.match(strategies,/<colgroup>/);
  assert.match(css,/\.strategy-library-table \{table-layout:fixed;min-width:1460px/);
  assert.match(read("components/review-reasons.tsx"),/signal-expand-open">展开明细/);
  assert.match(read("components/review-reasons.tsx"),/signal-expand-close">收起明细/);
  assert.match(signals,/className="signal-reason-card"/);
  assert.match(css,/\.signal-reason-details\[open\] \.signal-expand-close \{display:inline/);
});

test("search keeps table height and anchors suggestions below the input",()=>{
  const screen=read("components/screener-results.tsx"),flyout=read("components/toolbar-flyout.tsx"),css=read("app/theme-orange.css");
  assert.match(screen,/resultsRegion\.current\?\.getBoundingClientRect\(\)\.height/);
  assert.match(screen,/minHeight:needle\?searchHeight:undefined/);
  assert.match(screen,/placement="below"/);
  assert.match(flyout,/placement==="auto"&&below<180/);
  assert.match(css,/\.screener-result-region \{overflow-anchor:none/);
});
test("review labels retain actual severity and compact typography",()=>{
  const page=read("app/signals/page.tsx"),reasons=read("components/review-reasons.tsx"),css=read("app/theme-orange.css");
  assert.match(page,/severity: reason\.severity/);
  assert.match(reasons,/reason\.severity\.toLowerCase\(\)/);
  assert.match(css,/\.review-table th:nth-child\(1\)\{width:112px;\}/);
  assert.match(css,/\.review-table \.signal-reason-card>strong \{[^}]*font-size:12px/);
});
test("backtest strategy navigation loads matching server results and retains strategy-specific draft fields",()=>{
  const panel=read("components/backtest-strategy-panel.tsx"),config=read("components/backtest-config.tsx");
  assert.match(panel,/<StrategyPicker value=\{active.id\} disabled=\{pending\} onChange=\{choose\}/);
  assert.match(panel,/router\.replace\("\/backtest\?strategy="\+encodeURIComponent\(next\),\{scroll:false\}\)/);
  assert.match(panel,/findStrategy\(initialId\)/);
  const page=read("app/backtest/page.tsx");
  assert.match(page,/readResearchResult\(active.id\)/);
  assert.match(page,/researchAvailable=\{!!result\}/);
  assert.match(page,/key=\{active.id\}/);
  assert.match(page,/<BacktestResearchResults result=\{result\}/);
  assert.match(panel,/active\.requirements\.map/);
  assert.match(config,/byStrategy\[strategy.id\]/);
  assert.match(config,/strategy\.parameters\.map/);
  assert.match(config,/needsHolding=strategy.id==="oversold_reversion_v0"/);
  assert.match(config,/Number\(params.ma_fast\)<Number\(params.ma_slow\)/);
  assert.match(config,/draft_not_executable/);
});

function loadV4Module(path){
  const ts=require("typescript"),m={exports:{}};
  new Function("module","exports",ts.transpileModule(read(path),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020}}).outputText)(m,m.exports);
  return m.exports;
}
test("V4 strategy modes exclude unpublished data from claimed intersections",()=>{
  const {filterStrategyResults}=loadV4Module("lib/strategy-summary.ts");
  const row=(ts_code)=>({ts_code,name:ts_code,industry:null,price:1,market_cap_yuan:10,is_candidate:true});
  const groups=[{id:"a",name:"A",state:"ready",rows:[row("1"),row("2"),row("2")]},{id:"b",name:"B",state:"ready",rows:[row("2"),row("3")]},{id:"c",name:"C",state:"unpublished",rows:[]}];
  assert.deepEqual(filterStrategyResults(groups,["a","b","c"],"union").rows.map(x=>x.ts_code),["2","1","3"]);
  assert.deepEqual(filterStrategyResults(groups,["a","b"],"intersection").rows.map(x=>x.ts_code),["2"]);
  assert.deepEqual(filterStrategyResults(groups,["a","b"],"minimum",2).rows.map(x=>x.ts_code),["2"]);
  assert.equal(filterStrategyResults(groups,["a","c"],"intersection").complete,false);
  assert.deepEqual(filterStrategyResults(groups,["a","c"],"intersection").rows,[]);
  assert.deepEqual(filterStrategyResults(groups,[],"intersection").rows,[]);
});
test("V4 financial history uses dated consolidated reports and preserves missing values",()=>{
  const {financialHistory,industryDistribution,reportDate}=loadV4Module("lib/research-analysis.ts");
  const base={end_date:"20241231",f_ann_date:"20250430",report_type:"1"};
  const pts=financialHistory({balancesheet:[{...base,total_assets:200,total_liab:60,total_cur_assets:100},{...base,report_type:"6",total_assets:500},{...base,f_ann_date:"20270101",total_assets:999}],income:[{...base,revenue:40,n_income:0},{...base,f_ann_date:"20250501",revenue:42,n_income:1}],cashflow:[{...base,f_ann_date:null,n_cashflow_act:9}],fina_indicator:[{end_date:"20241231",ann_date:"20250501",roe:5}]}, "2026-11-24");
  assert.equal(pts.length,1);
  assert.equal(pts[0].ncav,40);assert.equal(pts[0].leverage,.3);assert.equal(pts[0].revenue,42);
  assert.equal(pts[0].operatingCash,null);assert.equal(pts[0].roe,5);
  assert.equal(pts[0].inventory,null);assert.equal(reportDate("20250230"),null);
  assert.deepEqual(industryDistribution([{industry:"A"},{industry:"A"},{industry:null}]),[{name:"A",count:2},{name:"未分类",count:1}]);
});
test("V4 archive readers remain bounded, read-only and checksum verified",()=>{
  const source=read("lib/archive-research.ts");
  assert.match(source,/codes_sha256!==digest/);
  assert.match(source,/Financial checksum mismatch/);
  assert.match(source,/maxOutputLength/);
  assert.match(source,/m.status!=="research_not_pit_certified"/);
  assert.doesNotMatch(source,/PutObjectCommand|DeleteObjectCommand/);
  assert.match(source,/unknown>y.rows/);
  assert.match(read("app/data-center/page.tsx"),/Promise.allSettled/);
  assert.match(read("components/filter-presets.tsx"),/localStorage.setItem/);
  assert.match(read("components/compare-selection.tsx"),/v.length<5/);
  assert.match(read("app/stocks/[code]/page.tsx"),/<FinancialHistory/);
});

test("V4 candidate comparison is based on successful published results only",()=>{
  const data=read("lib/data.ts");
  assert.match(data,/export async function publishedCandidateDates/);
  assert.match(data,/FULL OUTER JOIN previous_candidates/);
  assert.match(data,/r.strategy='netnet_v1' AND r.trade_date=\$\{day\} AND r.is_candidate=true/);
  assert.match(read("app/candidate-history/page.tsx"),/publishedCandidateChanges\(day,previous\)/);
  assert.match(read("app/page.tsx"),/href="\/candidate-history"/);
});

test("review toggle shares the two-line chip packing and table headings own sorting",()=>{
  const reasons=read("components/review-reasons.tsx"),signals=read("app/signals/page.tsx"),screen=read("components/screener-results.tsx"),css=read("app/theme-orange.css");
  assert.match(signals,/inlineToggle\/><\/summary>/);
  assert.match(reasons,/if \(toggle\) sizes.push/);
  assert.match(reasons,/signal-expand-measure/);
  assert.match(css,/\.review-reasons-inline-toggle \{min-height:20px;max-height:42px/);
  assert.doesNotMatch(screen,/aria-label="排序字段"/);
  assert.match(screen,/onClick=\{\(\)=>sortBy/);
  assert.match(screen,/aria-sort=/);
});

test("site password gate uses signed, expiring, rotation-bound sessions and rejects unsafe return URLs",()=>{
  const ts=require("typescript"),m={exports:{}};
  new Function("module","exports","require",ts.transpileModule(read("lib/site-access.ts"),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020}}).outputText)(m,m.exports,id=>id==="server-only"?{}:require(id));
  const a=m.exports,config={password:"test-only-password-123",secret:"ab".repeat(32)},now=1700000000;
  assert.equal(a.passwordMatches(config.password,config),true);
  assert.equal(a.passwordMatches("wrong",config),false);
  const token=a.issueSession(config,now);
  assert.equal(a.validSession(token,config,now),true);
  assert.equal(a.validSession(token,config,now+a.SESSION_SECONDS),false);
  assert.equal(a.validSession(token,{...config,password:"new-test-password-123"},now),false);
  assert.equal(a.validSession(token,{...config,secret:"cd".repeat(32)},now),false);
  assert.equal(a.validSession(token.slice(0,-1)+(token.endsWith("0")?"1":"0"),config,now),false);
  assert.equal(a.validSession(token,null,now),false);
  assert.equal(a.sessionCookie(token).httpOnly,true);
  assert.equal(a.sessionCookie(token).path,"/");
  for(const path of ["//evil.invalid","/%2fexternal.invalid","/login","/api/quotes","/_next/data","https://evil.invalid","/\\evil.invalid"])assert.equal(a.safeReturnPath(path),"/");
  assert.equal(a.safeReturnPath("/research?code=000001.SZ"),"/research?code=000001.SZ");
});
test("site gate covers routes and APIs, fails closed, and login is isolated from research layout",()=>{
  const proxy=read("proxy.ts"),login=read("app/login/route.ts"),layout=read("app/layout.tsx");
  assert.match(proxy,/matcher:\["\/:path\*"\]/);
  assert.match(proxy,/if\(!config\)return NextResponse.json/);
  assert.match(proxy,/status:401/);
  assert.match(proxy,/validSession\(/);
  assert.match(layout,/validSession\(\(await cookies\(\)\)/);
  assert.match(login,/sameOriginPost/);
  assert.match(login,/response.cookies.set\(sessionCookie\(issueSession\(config\)\)\)/);
  assert.match(login,/type="password"/);
  assert.match(read("app/api/access/logout/route.ts"),/sessionCookie\("",0\)/);
});

test("collapsed navigation fully hides wordmark and displays a dedicated compact icon",()=>{
  const nav=read("components/nav.tsx"),css=read("app/workspace.css");
  assert.match(nav,/className="brand-compact" aria-hidden="true"><Radar/);
  assert.match(nav,/aria-label="价值雷达 · 返回选股中心"/);
  assert.match(css,/\.brand-compact\{display:none\}/);
  assert.match(css,/html\[data-sidebar=collapsed\] \.brand-compact\{display:flex/);
  assert.match(css,/html\[data-sidebar=collapsed\] \.brand-text,[^{}]+\{display:none\}/);
  assert.doesNotMatch(css,/\.brand-text strong\{font-size:0\}|\.brand-text strong:before/);
});

test("site access accepts any six-character password without composition rules",()=>{
  const ts=require("typescript"),m={exports:{}};
  new Function("module","exports","require",ts.transpileModule(read("lib/site-access.ts"),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020}}).outputText)(m,m.exports,id=>id==="server-only"?{}:require(id));
  const previousPassword=process.env.SITE_ACCESS_PASSWORD,previousSecret=process.env.SITE_SESSION_SECRET;
  try{
    process.env.SITE_SESSION_SECRET="ab".repeat(32);
    for(const password of ["123456","abcdef","!!!!!!","密码测试六位","😀😀😀😀😀😀"]){
      process.env.SITE_ACCESS_PASSWORD=password;
      const config=m.exports.accessConfig();
      assert.ok(config);
      assert.equal(m.exports.passwordMatches(password,config),true);
    }
    for(const password of ["12345","😀😀😀",""]){
      process.env.SITE_ACCESS_PASSWORD=password;
      assert.equal(m.exports.accessConfig(),null);
    }
  }finally{
    if(previousPassword===undefined)delete process.env.SITE_ACCESS_PASSWORD;else process.env.SITE_ACCESS_PASSWORD=previousPassword;
    if(previousSecret===undefined)delete process.env.SITE_SESSION_SECRET;else process.env.SITE_SESSION_SECRET=previousSecret;
  }
});

test("login origin validation supports browser forms behind Vercel without accepting cross-site requests",()=>{
  const ts=require("typescript"),m={exports:{}};
  new Function("module","exports","require",ts.transpileModule(read("lib/site-access.ts"),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020}}).outputText)(m,m.exports,id=>id==="server-only"?{}:require(id));
  const a=m.exports,publicOrigin="https://stock.guangming.blog";
  const req=(headers,method="POST")=>new Request("https://internal.example/login",{method,headers});
  assert.equal(a.PRIVATE_HEADERS["Referrer-Policy"],"same-origin");
  assert.equal(a.sameOriginPost(req({host:"stock.guangming.blog",origin:publicOrigin})),true);
  assert.equal(a.sameOriginPost(req({host:"internal.example",origin:publicOrigin,"sec-fetch-site":"same-origin"})),true);
  assert.equal(a.sameOriginPost(req({origin:"null","sec-fetch-site":"same-origin"})),true);
  assert.equal(a.sameOriginPost(req({"sec-fetch-site":"same-origin"})),true);
  assert.equal(a.sameOriginPost(req({origin:"null"})),false);
  assert.equal(a.sameOriginPost(req({})),false);
  assert.equal(a.sameOriginPost(req({origin:publicOrigin})),false);
  assert.equal(a.sameOriginPost(req({origin:publicOrigin,"x-forwarded-host":"stock.guangming.blog"})),false);
  for(const site of ["cross-site","same-site","none"]){
    assert.equal(a.sameOriginPost(req({host:"stock.guangming.blog",origin:publicOrigin,"sec-fetch-site":site})),false);
    assert.equal(a.sameOriginPost(req({origin:"null","sec-fetch-site":site})),false);
  }
  assert.equal(a.sameOriginPost(req({origin:"https://evil.example"})),false);
  assert.equal(a.sameOriginPost(req({origin:"garbage","sec-fetch-site":"same-origin"})),false);
  assert.equal(a.sameOriginPost(req({"sec-fetch-site":"same-origin"},"GET")),false);
});

test("arbitrary bounds and all-stock scope preserve missing PB and synchronize statistics",()=>{
  const {matchesBounds,screenCounts,parseBound,initialBound}=loadV4Module("lib/screener-filters.ts");
  const rows=[
    {price:8,pb:1,is_candidate:true,ncav_coverage:1.5,stress_coverage:1.1,status:"NET_NET"},
    {price:25,pb:2,is_candidate:true,ncav_coverage:1.8,stress_coverage:.8,status:"NET_NET"},
    {price:7,pb:null,is_candidate:false,ncav_coverage:null,stress_coverage:null,status:"FINANCIAL_IGNORED"},
    {price:17,pb:1.5,is_candidate:false,ncav_coverage:null,stress_coverage:null,status:"DATA_GAP"}
  ];
  const selected=rows.filter(r=>matchesBounds(r,{maxPrice:10,maxPb:1.2,includeMissingPb:true}));
  assert.deepEqual(screenCounts(selected,1.25),{total:2,candidates:1,stress:1,gaps:0,ignored:1});
  const wider=rows.filter(r=>matchesBounds(r,{maxPrice:27.5,maxPb:2.3,includeMissingPb:false}));
  assert.deepEqual(screenCounts(wider,1.25),{total:3,candidates:2,stress:1,gaps:1,ignored:0});
  assert.equal(rows.filter(r=>matchesBounds(r,{maxPrice:null,maxPb:null,includeMissingPb:true})).length,4);
  assert.equal(parseBound(""),null);assert.equal(parseBound("0"),0);assert.equal(parseBound("-1",true),-1);
  assert.equal(initialBound("20.5",10),"20.5");assert.equal(initialBound("all",10),"");
  assert.doesNotMatch(read("lib/data.ts"),/LIMIT 3000/);
  assert.match(read("backend/value_screener/cli.py"),/ScreenConfig\(max_price=None, max_pb=None\)/);
});


test("live parameter controls are always visible above cards and disclose full precompute count",()=>{
  const s=read("components/screener-results.tsx"),css=read("app/theme-orange.css");
  const start=s.indexOf('className="netnet-parameter-panel"'),cards=s.indexOf('className="stats-grid"'),toolbar=s.indexOf('className="filter-form"');
  assert.ok(start>=0&&start<cards&&cards<toolbar);
  const panel=s.slice(start,cards);
  for(const control of ["最高价格","市净率上限","不限股价/PB","恢复默认","包含PB缺失"])assert.ok(panel.includes(control));
  assert.ok(s.slice(cards,toolbar).includes('rows.length.toLocaleString("zh-CN")'));
  assert.match(css,/\.netnet-parameter-controls\{[^}]*flex-wrap:wrap/);
});


test("stress pass card selects the same qualified rows counted in statistics",()=>{
 const {passesStress,screenCounts}=loadV4Module("lib/screener-filters.ts");
 const r={price:8,pb:1,is_candidate:true,ncav_coverage:1.5,stress_coverage:1,status:"NET_NET"};
 const rows=[r,{...r,stress_coverage:.99},{...r,stress_coverage:null},{...r,is_candidate:false},{...r,ncav_coverage:1.1}];
 assert.equal(rows.filter(row=>passesStress(row,1.25)).length,1);
 assert.equal(screenCounts(rows,1.25).stress,1);
 assert.equal(screenCounts(rows,1.75).stress,0);
 const s=read("components/screener-results.tsx");
 assert.match(s,/if \(view === "stress"\) return passesStress\(row,minCoverage\)/);
 assert.match(s,/aria-pressed=\{view==="stress"\}/);
 assert.match(s,/\["stress","压力通过"\]/);
 assert.match(s,/stress-pass-value/);
 assert.match(read("components/filter-presets.tsx"),/"strict","stress","gaps"/);
});

test("compound Net-Net numeric fields use a single accessible outer focus ring",()=>{
  const css=read("app/theme-orange.css");
  assert.match(css,/\.screen-bound input:focus,\.screen-bound input:focus-visible\{outline:none;box-shadow:none;\}/);
  assert.match(css,/\.screen-bound:focus-within\{outline:2px solid var\(--accent\);outline-offset:-1px;\}/);
  assert.match(css,/\.screen-bound input\{[^}]*border:0;[^}]*background:transparent/);
  const panel=read("components/screener-results.tsx");
  assert.match(panel,/className="screen-bound"><span>股价≤<\/span><input[^>]*type="number"/);
  assert.match(panel,/className="screen-bound"><span>PB≤<\/span><input[^>]*type="number"/);
});

test("navigation loading grows from the content left edge without sliding or sidebar offsets",()=>{
  const css=read("app/globals.css"),theme=read("app/theme-orange.css"),layout=read("app/layout.tsx");
  assert.match(css,/\.route-loading-indicator\{position:relative;[^}]*width:100%/);
  assert.match(css,/\.route-loading-indicator-bar\{[^}]*transform-origin:left center;[^}]*animation:route-progress-grow[^}]*forwards/);
  assert.match(css,/@keyframes route-progress-grow\{\s*0%\{transform:scaleX\(\.04\);\}\s*100%\{transform:scaleX\(\.88\);\}/);
  assert.doesNotMatch(css,/route-progress-slide/);
  assert.doesNotMatch(css+"\n"+theme,/\.route-loading-indicator\s*\{[^}]*\bleft:/);
  assert.match(css,/prefers-reduced-motion:reduce\)\{\.route-loading-indicator-bar\{animation:none;transform:scaleX\(\.35\);\}\}/);
  assert.match(layout,/className="site-main"/);
  assert.match(layout,/<\/header>\{children\}/);
});

test("comparison grid bottom edge and distinct strategy chips",()=>{
  const compare=read("components/stock-comparison.tsx"),css=read("app/workspace.css");
  assert.match(css,/\.v4-compare-table tbody tr:last-child :is\(th,td\)\{border-bottom:1px solid var\(--border\)\}/);
  assert.match(compare,/s\.hits\.map\(h=><span className="compare-strategy-chip" data-strategy=\{h\.id\} key=\{h\.id\}>\{h\.name\}/);
  assert.match(css,/\.compare-strategy-hits\{[^}]*flex-wrap:wrap/);
  for(const strategy of JSON.parse(read("strategies/catalog.json"))){
    assert.ok(css.includes('.compare-strategy-chip[data-strategy="'+strategy.id+'"]'));
    assert.ok(css.includes('html[data-theme=dark] .compare-strategy-chip[data-strategy="'+strategy.id+'"]'));
  }
});

test("floating menus dismiss outside without treating their portal as outside",()=>{
  const hook=read("components/use-dismiss-on-outside.ts");
  assert.match(hook,/anchor\.current,panel\?\.current/);
  assert.match(hook,/path\.includes\(node\)/);
  for(const event of ["pointerdown","focusin"]){
    assert.ok(hook.includes('addEventListener("'+event+'",outside,true)'));
    assert.ok(hook.includes('removeEventListener("'+event+'",outside,true)'));
  }
  assert.match(hook,/event\.key==="Escape"/);
  const flyout=read("components/toolbar-flyout.tsx");
  assert.match(flyout,/useDismissOnOutside\(anchor/);
  assert.match(flyout,/ref=\{panel\}/);
  const screen=read("components/screener-results.tsx");
  for(const anchor of ["searchAnchor","advancedAnchor","columnAnchor"]){
    assert.ok(screen.includes('anchor={'+anchor+'} onDismiss='));
  }
  assert.match(read("components/filter-presets.tsx"),/anchor=\{anchor\} onDismiss=/);
  assert.match(read("components/stock-comparison.tsx"),/useDismissOnOutside\(industryMenu/);
});

test("research result reader isolates strategies, preserves negative returns and rejects invalid publications",async()=>{
  const ts=require("typescript"),m={exports:{}};
  const os=require("node:os");
  new Function("module","exports","require",ts.transpileModule(read("lib/backtest-publication.ts"),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020}}).outputText)(m,m.exports,(id)=>id==="server-only"?{}:require(id));
  const root=fs.mkdtempSync(path.join(os.tmpdir(),"ashare-research-fixture-"));
  const dir=path.join(root,"backtest-publication","v1");
  const filename=path.join(dir,"results.json");
  fs.mkdirSync(dir,{recursive:true});
  const oldRoot=process.env.ARCHIVE_LOCAL_ROOT,oldDriver=process.env.ARCHIVE_STORAGE_DRIVER;
  process.env.ARCHIVE_LOCAL_ROOT=root;process.env.ARCHIVE_STORAGE_DRIVER="local";
  const ids=["ma_trend_research_v0","oversold_reversion_v0"];
  const result=(id,end)=>({strategy_id:id,code_sha256:{"engine.py":"a".repeat(64)},run_id:"b".repeat(64),source_summary_sha256:"c".repeat(64),
    start:"2025-01-02",end:"2025-01-03",actual_first_day:"2025-01-02",actual_last_day:"2025-01-03",sessions:2,initial_cash:100,config:{initial_cash:100},
    fee_periods:[],limitations:["research_only"],metrics:{total_return:end/100-1,annualized_return:(end/100)**126-1,max_drawdown:Math.min(0,end/100-1),economic_profit_factor:null,closed_trades:0,open_positions:0},
    equity:[{day:"2025-01-02",equity:100,cash:100,positions:0,drawdown:0},{day:"2025-01-03",equity:end,cash:end,positions:0,drawdown:Math.min(0,end/100-1)}],
    monthly:[{month:"2025-01",return:end/100-1}],trades:[],holdings:[]});
  const doc={schema:"ashare-backtest-research-v1",formal_backtest_ready:false,results:{[ids[0]]:result(ids[0],90),[ids[1]]:result(ids[1],110)}};
  const save=()=>fs.writeFileSync(filename,JSON.stringify(doc));
  try{
    assert.deepEqual(await m.exports.readResearchResult(ids[0]),{result:null,unavailable:false});
    save();
    assert.ok((await m.exports.readResearchResult(ids[0])).result.metrics.total_return<0);
    assert.ok((await m.exports.readResearchResult(ids[1])).result.metrics.total_return>0);
    assert.deepEqual(await m.exports.readResearchResult("netnet_v1"),{result:null,unavailable:false});
    const net={schema:"ashare-fundamental-backtest-research-v1",formal_backtest_ready:false,result:result("netnet_v1",95)};
    fs.writeFileSync(path.join(dir,"netnet_v1.json"),JSON.stringify(net));
    assert.ok((await m.exports.readResearchResult("netnet_v1")).result.metrics.total_return<0);
    assert.deepEqual(await m.exports.readResearchResult("quality_momentum_v0"),{result:null,unavailable:false});
    fs.writeFileSync(path.join(dir,"quality_momentum_v0.json"),JSON.stringify(net));
    assert.deepEqual(await m.exports.readResearchResult("quality_momentum_v0"),{result:null,unavailable:true});
    assert.ok((await m.exports.readResearchResult(ids[1])).result.metrics.total_return>0);
    fs.writeFileSync(path.join(dir,"netnet_v1.json"),JSON.stringify({...net,formal_backtest_ready:true}));
    assert.deepEqual(await m.exports.readResearchResult("netnet_v1"),{result:null,unavailable:true});

    const prior=doc.results[ids[0]].metrics.total_return;
    doc.results[ids[0]].metrics.total_return=.9;save();
    assert.deepEqual(await m.exports.readResearchResult(ids[0]),{result:null,unavailable:true});
    doc.results[ids[0]].metrics.total_return=prior;
    doc.results[ids[1]].strategy_id=ids[0];save();
    assert.deepEqual(await m.exports.readResearchResult(ids[1]),{result:null,unavailable:true});
    doc.results[ids[1]].strategy_id=ids[1];
    doc.formal_backtest_ready=true;save();
    assert.deepEqual(await m.exports.readResearchResult(ids[0]),{result:null,unavailable:true});
    doc.formal_backtest_ready=false;save();
    fs.unlinkSync(filename);
    fs.symlinkSync(path.join(root,"not-a-publication"),filename);
    assert.equal((await m.exports.readResearchResult(ids[0])).result,null);
  }finally{
    if(oldRoot===undefined)delete process.env.ARCHIVE_LOCAL_ROOT;else process.env.ARCHIVE_LOCAL_ROOT=oldRoot;
    if(oldDriver===undefined)delete process.env.ARCHIVE_STORAGE_DRIVER;else process.env.ARCHIVE_STORAGE_DRIVER=oldDriver;
    fs.rmSync(root,{recursive:true,force:true});
  }
});

test("P1 portfolio parameter contract rejects unsupported execution settings and maps exact args",()=>{
  const {validateParameterRequest:v,workerArguments:a}=loadV4Module("lib/backtest-parameter-contract.ts");
  const p={strategy_id:"oversold_reversion_v0",initial_cash:100000,holding_sessions:10,max_positions:5,exposure_cap_percent:40,stop_loss_percent:null,min_reversal_signals:10};
  assert.deepEqual(a(v(p)),["run","oversold_reversion_v0","100000","10","5","40","none","10"]);
  for(const change of [{strategy_id:"netnet_v1"},{initial_cash:"100000"},{holding_sessions:21},{max_positions:0},{exposure_cap_percent:30},{stop_loss_percent:0},{min_reversal_signals:7},{strategy_id:"ma_trend_research_v0"},{date:"2026-12-01"},{args:["evil"]}])assert.throws(()=>v({...p,...change}));
  assert.throws(()=>v(null));
  assert.equal(v({...p,strategy_id:"ma_trend_research_v0",min_reversal_signals:null}).strategy_id,"ma_trend_research_v0");
});
test("P1 queue is disabled by default, deduplicates requests and enforces pending capacity",async()=>{
  const ts=require("typescript"),os=require("node:os");
  const m={exports:{}},contract=loadV4Module("lib/backtest-parameter-contract.ts");
  new Function("module","exports","require",ts.transpileModule(read("lib/backtest-parameter-queue.ts"),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020}}).outputText)(m,m.exports,(id)=>id==="server-only"?{}:id==="./backtest-parameter-contract"?contract:require(id));
  const q=m.exports,root=fs.mkdtempSync(path.join(os.tmpdir(),"ashare-queue-test-"));
  const saved=[process.env.BACKTEST_PARAMETER_QUEUE_ENABLED,process.env.BACKTEST_PARAMETER_QUEUE_ROOT];
  const p={strategy_id:"oversold_reversion_v0",initial_cash:100000,holding_sessions:10,max_positions:5,exposure_cap_percent:40,stop_loss_percent:null,min_reversal_signals:10};
  try{
    delete process.env.BACKTEST_PARAMETER_QUEUE_ENABLED;
    process.env.BACKTEST_PARAMETER_QUEUE_ROOT=root;
    assert.equal(q.queueEnabled(),false);
    await assert.rejects(q.submitJob(p),/QUEUE_DISABLED/);
    fs.mkdirSync(path.join(root,"requests"));fs.mkdirSync(path.join(root,"statuses"));
    process.env.BACKTEST_PARAMETER_QUEUE_ENABLED="1";
    const a=await q.submitJob(p);assert.equal(a.state,"queued");assert.equal(a.reused,false);
    const b=await q.submitJob(p);assert.equal(b.job_id,a.job_id);assert.equal(b.reused,true);
    assert.equal((await q.getJob(a.job_id)).state,"queued");
    assert.equal((await q.listJobs()).length,1);
    const c=await q.submitJob({...p,initial_cash:200000});assert.notEqual(c.job_id,a.job_id);
    await assert.rejects(q.submitJob({...p,initial_cash:300000}),/QUEUE_FULL/);
    fs.writeFileSync(path.join(root,"statuses",a.job_id+".json"),JSON.stringify({job_id:a.job_id,state:"completed",run_id:"a".repeat(64),formal_backtest_ready:false}));
    assert.equal((await q.getJob(a.job_id)).run_id,"a".repeat(64));
    fs.mkdirSync(path.join(root,"results"));fs.writeFileSync(path.join(root,"results",a.job_id+".json"),JSON.stringify({schema:"ashare-backtest-job-result-v1",job_id:a.job_id,run_id:"a".repeat(64),formal_backtest_ready:false,result:{}}));
    assert.equal((await q.readJobProjection(a.job_id)).job.run_id,"a".repeat(64));
    assert.equal(await q.readJobProjection(c.job_id),null);
    assert.equal((await q.submitJob({...p,initial_cash:300000})).state,"queued");
    await assert.rejects(q.getJob("../bad"),/INVALID_JOB_ID/);
  }finally{
    for(const [i,k] of ["BACKTEST_PARAMETER_QUEUE_ENABLED","BACKTEST_PARAMETER_QUEUE_ROOT"].entries())if(saved[i]===undefined)delete process.env[k];else process.env[k]=saved[i];
    fs.rmSync(root,{recursive:true,force:true});
  }
});

test("shared strategy picker preserves keyboard and parameter dropdown controls",()=>{const p=read("components/backtest-strategy-panel.tsx"),s=read("components/strategy-picker.tsx"),w=read("components/backtest-parameter-workspace.tsx"),c=read("app/theme-orange.css");assert.ok(p.includes("<StrategyPicker"));assert.ok(s.includes("options=strategies"));assert.ok(s.includes("groupStrategyOptions(all,query)"));assert.ok(s.includes('aria-pressed={option.id===value}'));assert.ok(s.includes('aria-expanded={open&&!disabled}'));assert.ok(s.includes('onKeyDown={navigate}'));assert.ok(s.includes('useDismissOnOutside'));assert.ok(s.includes('if(next!==value)onChange(next)'));assert.doesNotMatch(p,/<select/);assert.match(w,/backtest-select-shell/);assert.match(c,/\.backtest-select-shell:focus-within/);assert.match(c,/appearance:none/);});
test("strategy picker automatically groups and searches new catalog entries without a fixed ID list",()=>{const ts=require("typescript"),m={exports:{}};new Function("module","exports",ts.transpileModule(read("lib/strategy-picker.ts"),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020}}).outputText)(m,m.exports);const group=m.exports.groupStrategyOptions;const items=[...JSON.parse(read("strategies/catalog.json")),...Array.from({length:50},(_,i)=>({id:"future_"+i,name:"新策略 "+i,family:"组合策略",description:"动态配置"})),{id:"unknown",name:"未分类策略",family:""}];assert.equal(group(items,"").flatMap(g=>g.options).length,items.length);assert.equal(group(items,"组合策略")[0].options.length,50);assert.equal(group(items,"FUTURE_49 动态")[0].options[0].id,"future_49");assert.equal(group(items,"其他策略")[0].options[0].id,"unknown");assert.equal(group(items,"not-found").length,0);assert.equal(group(items,"ma20/50")[0].options[0].id,"ma_trend_research_v0");});
test("backtest dashboard uses published values and real dates without simulated benchmark",()=>{const p=read("components/backtest-research-results.tsx"),chart=read("components/backtest-series-chart.tsx");for(const key of ["total_return","annualized_return","max_drawdown","economic_profit_factor","economic_win_rate","sharpe_zero_rf","closed_trades","delisting_settlements","fees_paid"])assert.ok(p.includes("m."+key));assert.ok(p.includes('day:p.day,value:p.equity/r.initial_cash'));assert.ok(p.includes('day:p.day,value:p.drawdown'));assert.ok(p.includes('暂无基准收益及超额收益数据'));assert.ok(p.includes('正式回测认证尚未完成'));assert.ok(!p.includes('研究版 · 未认证'));assert.ok(p.includes('v==null?"bt-heat-missing"'));assert.ok(chart.includes('onKeyDown'));assert.ok(chart.includes('onPointerMove'));assert.ok(chart.includes('points[i].day'));});

test("P2 fundamental queue is opt-in and preserves P1 identity",async()=>{
  const ts=require("typescript"),os=require("node:os"),crypto=require("node:crypto");
  const m={exports:{}},contract=loadV4Module("lib/backtest-parameter-contract.ts");
  new Function("module","exports","require",ts.transpileModule(read("lib/backtest-parameter-queue.ts"),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020}}).outputText)(m,m.exports,(id)=>id==="server-only"?{}:id==="./backtest-parameter-contract"?contract:require(id));
  const q=m.exports,root=fs.mkdtempSync(path.join(os.tmpdir(),"ashare-p2-test-"));
  const keys=["BACKTEST_PARAMETER_QUEUE_ENABLED","BACKTEST_PARAMETER_QUEUE_ROOT","BACKTEST_FUNDAMENTAL_QUEUE_ENABLED"];
  const saved=keys.map(k=>process.env[k]);
  const p={strategy_id:"oversold_reversion_v0",initial_cash:100000,holding_sessions:10,max_positions:5,exposure_cap_percent:40,stop_loss_percent:null,min_reversal_signals:10};
  const f={...p,strategy_id:"quality_momentum_v0",min_reversal_signals:null};
  try{
    process.env[keys[0]]="1";process.env[keys[1]]=root;delete process.env[keys[2]];
    fs.mkdirSync(path.join(root,"requests"));fs.mkdirSync(path.join(root,"statuses"));
    const a=await q.submitJob(p);
    assert.equal(a.job_id,crypto.createHash("sha256").update(JSON.stringify(["ashare-backtest-parameter-v1","bt05_fixed_evidence_2020_2025","1ef512f0113f7e8e5cbbc72c0d2b077e827819ea",p])).digest("hex"));
    await assert.rejects(q.submitJob(f),/QUEUE_DISABLED/);
    process.env[keys[2]]="1";
    const b=await q.submitJob(f);
    assert.notEqual(a.job_id,b.job_id);
    assert.equal((await q.submitJob(f)).reused,true);
    assert.equal((await q.listJobs()).length,2);
    const record=JSON.parse(fs.readFileSync(path.join(root,"requests",b.job_id+".json"),"utf8"));
    assert.equal(record.profile,contract.FUNDAMENTAL_PROFILE);
    assert.equal(record.engine_revision,contract.FUNDAMENTAL_ENGINE_REVISION);
    delete process.env[keys[2]];
    assert.equal((await q.getJob(b.job_id)).parameters.strategy_id,"quality_momentum_v0");
    assert.equal((await q.getJob(a.job_id)).parameters.strategy_id,"oversold_reversion_v0");
  }finally{
    keys.forEach((k,i)=>{if(saved[i]===undefined)delete process.env[k];else process.env[k]=saved[i]});
    fs.rmSync(root,{recursive:true,force:true});
  }
});

test("investor-facing pages omit internal implementation descriptions but keep research disclosures",()=>{
  const sw=read("components/strategy-switch.tsx"),result=read("components/backtest-research-results.tsx"),jobs=read("components/backtest-parameter-workspace.tsx"),center=read("app/data-center/page.tsx"),draft=read("components/strategy-draft.tsx");
  assert.doesNotMatch(sw,/策略结果已随页面加载|切换策略无需重新请求|策略ID：/);
  assert.match(sw,/刷新筛选结果/);
  assert.match(sw,/router\.refresh\(\)/);
  assert.doesNotMatch(result,/源摘要 SHA-256：|<pre[ >]/);
  assert.match(result,/下载完整回测参数与来源记录/);
  assert.match(result,/正式回测认证尚未完成/);
  assert.doesNotMatch(result,/研究版|未认证/);
  assert.match(result,/r\.limitations\.map/);
  assert.doesNotMatch(jobs,/状态按实际回执更新|状态原因：\{j.error_code\}/);
  assert.doesNotMatch(center,/不重新读取行情分区|最近数据库任务/);
  assert.doesNotMatch(draft,/<textarea/);
  assert.match(draft,/参数预览不会修改当前策略/);
});

test("screener and trading observation share the compact strategy heading, without a separate selector card",()=>{
  const page=read("app/page.tsx"),signals=read("app/signals/page.tsx"),sw=read("components/strategy-switch.tsx"),css=read("app/theme-orange.css");
  assert.match(page,/<StrategySwitch mode="screen" screenHeader=/);
  assert.match(signals,/<StrategySwitch mode="signals" screenHeader=/);
  assert.match(page,/screenActions=/);
  assert.match(signals,/screenActions=/);
  assert.doesNotMatch(signals,/<div className="page-top">/);
  assert.match(sw,/mode!=="methodology" \? <header className="page-top screener-page-top">/);
  assert.match(sw,/className="screener-strategy-tools" role="group"/);
  assert.match(sw,/<\/header> :\s*<section className="panel strategy-switch-panel"/);
  assert.match(css,/\.screener-strategy-tools \.catalog-strategy-trigger small\{display:none\}/);
  assert.match(css,/\.screener-strategy-tools \.strategy-context-body\{position:absolute/);
  assert.match(css,/\.screener-strategy-tools\{flex:1 1 100%;order:2\}/);
});
