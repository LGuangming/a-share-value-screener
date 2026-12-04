import Link from "next/link";
import { CalendarDays, Database } from "lucide-react";
import { Empty } from "@/components/empty";
import StrategySwitch from "@/components/strategy-switch";
import StrategySummary from "@/components/strategy-summary";
import { strategies } from "@/lib/strategies";
import {technicalSummaryGroup,type SummaryGroup} from "@/lib/strategy-summary";
import {technicalPublication} from "@/lib/technical-publication";
import {qualityPublication} from "@/lib/quality-publication";
import {preloadStrategyResults} from "@/lib/strategy-screen-data";
import {isTechnicalId} from "@/lib/technical-screen";
import ScreenerResults, { type ScreenTableRow } from "@/components/screener-results";
import { latestSnapshot, screeningRowsStatus } from "@/lib/data";
import {shadowScreen} from "@/lib/fin24-shadow";
import {ShadowScreenPanel} from "@/components/fin24-shadow-panel";

export const dynamic = "force-dynamic";

type Query = { strategy?: string; q?: string; view?: string; order?: string;
  max_price?: string; min_coverage?: string; max_pb?: string; include_missing_pb?: string };

export default async function Dashboard({ searchParams }: { searchParams: Promise<Query> }) {
  const query = await searchParams;
  const { snapshot, error } = await latestSnapshot();
  // Technical research publications are independent of Net-Net and must match the scan day.
  const publishedCount=snapshot?.metrics.rows_published;
  const expectedRows=process.env.FIN24_READ_MODE==="standardized" &&
    snapshot?.metrics.screen_scope==="all_sh_sz_mainboard" &&
    typeof publishedCount==="number" && Number.isSafeInteger(publishedCount) && publishedCount>=0
      ? publishedCount : undefined;
  const [scan,technical,quality] = await Promise.all([
    snapshot ? screeningRowsStatus(snapshot.trade_date, "netnet_v1",expectedRows) : Promise.resolve({rows:[],error:null}),
    snapshot ? technicalPublication() : Promise.resolve(null),
    snapshot ? qualityPublication() : Promise.resolve(null)
  ]);
  const rows = scan.rows;
  const shadow = snapshot&&!scan.error?await shadowScreen(snapshot.trade_date):{state:"disabled" as const};
  const groups: SummaryGroup[] = await Promise.all(strategies.map(async (strategy): Promise<SummaryGroup> => {
    if(strategy.id==="quality_momentum_v0"){
      if(quality?.state!=="ready"||quality.snapshot.trade_date!==snapshot?.trade_date)return {id:strategy.id,name:strategy.name,state:quality?.state==="error"?"error":"unpublished",rows:[]};
      return {id:strategy.id,name:strategy.name,state:"ready",rows:quality.snapshot.rows.map(r=>({ts_code:r.ts_code,name:r.name,industry:r.industry,price:r.price,market_cap_yuan:null,is_candidate:true}))};
    }
    if(isTechnicalId(strategy.id)){
      if(!snapshot||technical?.state==="stale")return {id:strategy.id,name:strategy.name,state:error?"error":"unpublished",rows:[]};
      return technicalSummaryGroup(strategy.id,strategy.name,technical?.state==="ready"?technical.snapshot:null,snapshot.trade_date);
    }
    if(strategy.status !== "live") return {id:strategy.id,name:strategy.name,state:"unpublished",rows:[]};
    if(!snapshot) return {id:strategy.id,name:strategy.name,state:error?"error":"unpublished",rows:[]};
    const result = strategy.id === "netnet_v1" ? scan : await screeningRowsStatus(snapshot.trade_date,strategy.id);
    return {id:strategy.id,name:strategy.name,state:result.error?"error":strategy.id==="netnet_v1"||result.rows.length?"ready":"unpublished",rows:result.rows.filter(r=>r.is_candidate).map(({ts_code,name,industry,price,market_cap_yuan,is_candidate})=>({ts_code,name,industry,price,market_cap_yuan,is_candidate}))};
  }));
  // Minimize client-side hydration payload: the table only needs these fields.
  const tableRows: ScreenTableRow[] = rows.map(r => ({
    ts_code: r.ts_code, name: r.name, industry: r.industry, price: r.price, pb: r.pb,
    market_cap_yuan: r.market_cap_yuan, ncav_coverage: r.ncav_coverage,
    stress_coverage: r.stress_coverage, is_candidate: r.is_candidate,
    status: r.status, signal: r.signal,
  }));

  return <main className="page-container">
    <div className="page-top"><div>
      <div className="eyebrow">RESEARCH DASHBOARD / 多策略每日扫描</div>
      <h1>选股中心</h1>
    </div><div className="history-page-actions"><Link className="tool-button" href="/candidate-history">历史候选变化</Link><span className="date-tag"><CalendarDays size={17}/>{snapshot?.trade_date ?? "等待数据发布"}</span></div></div>

    <StrategySwitch mode="screen" requestedId={query.strategy} preloaded={preloadStrategyResults(snapshot?.trade_date??null,technical,quality)} technicalReady={technical?.state==="ready" && technical.snapshot.trade_date===snapshot?.trade_date} qualityReady={quality?.state==="ready"&&quality.snapshot.trade_date===snapshot?.trade_date} summary={<StrategySummary groups={groups} day={snapshot?.trade_date??null}/>}>
      {!snapshot && <div className="panel notice-panel">
        <Empty title="尚未取得每日筛选数据" detail={error || "请检查数据库和每日扫描任务。"} type="warning"/>
      </div>}
      {snapshot && <div className="source-note"><Database size={15}/><span>
        数据截止 {snapshot.trade_date} · 已取得行情 {snapshot.metrics.quoted_stocks ?? "—"} 只 /
        已上市 {snapshot.metrics.listed_stocks ?? "—"} 只 · 本轮财务刷新 {snapshot.metrics.financial_successes ?? 0} 家。
        
      </span></div>}
      {scan.error && <div className="panel notice-panel">
        <Empty title="Net-Net股票结果暂时无法读取" detail={scan.error} type="warning"/>
      </div>}
      {snapshot && !scan.error ? <ScreenerResults rows={tableRows} initial={query} fullScope={snapshot.metrics.screen_scope==="all_sh_sz_mainboard" && snapshot.metrics.rows_published===rows.length}/>
        : <section className="panel"><div className="section-kicker">NET-NET SCREEN RESULTS</div>
          <h2>筛选结果暂不可用</h2>
          <p className="note">筛选结果读取失败，请稍后重试。</p>
        </section>}
      <ShadowScreenPanel screen={shadow} legacyRows={rows}/>
    </StrategySwitch>
  </main>;
}
