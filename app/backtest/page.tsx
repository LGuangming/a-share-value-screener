import BacktestStrategyPanel from "@/components/backtest-strategy-panel";
import ResearchTabs from "@/components/research-tabs";
import { Beaker } from "lucide-react";
import { findStrategy, strategies } from "@/lib/strategies";
import { readResearchResult } from "@/lib/backtest-publication";
import Link from "next/link";
import {queueEnabled,fundamentalQueueEnabled,oosQueueEnabled} from "@/lib/backtest-parameter-queue";
import {readParameterResult} from "@/lib/backtest-parameter-result";
import BacktestResearchResults from "@/components/backtest-research-results";
import OosDateResults from "@/components/backtest-oos-date-results";
import {readOosDateResult} from "@/lib/backtest-oos-date-result";
import BacktestOosResults,{hasOosResult} from "@/components/backtest-oos-results";

export const metadata={title:"历史策略回测"};
export const dynamic="force-dynamic";

type Query={strategy?:string;job?:string;period?:string};
export default async function BacktestPage({searchParams}:{searchParams:Promise<Query>}) {
  const query=await searchParams;
  const active=findStrategy(query.strategy??"")??strategies[0];
  const oosView=query.period==="oos"&&hasOosResult(active.id);
  const parameterEnabled=queueEnabled();
  const oosEnabled=await oosQueueEnabled();
  const {result,unavailable}=await readResearchResult(active.id);
  const selectedJob=parameterEnabled&&typeof query.job==="string"?query.job:null;
  const custom=oosView?null:selectedJob?await readParameterResult(selectedJob,active.id):null;
  const customOos=oosView&&active.id==="netnet_v1"&&selectedJob?await readOosDateResult(selectedJob):null;
  return <main className="page-container">
    <div className="page-top"><div>
      <div className="eyebrow">STRATEGY BACKTESTS</div>
      <h1>策略回测</h1>
      <p className="page-lead">{parameterEnabled?"查看历史研究回测及自定义回测结果。":"查看历史研究回测结果；自定义回测暂未开放。"}</p>
    </div><span className="date-tag"><Beaker size={16}/> {oosView||result?"研究版 · 未认证":"结果待发布"}</span></div>
    <div className="detail-grid backtest-workspace">
      <BacktestStrategyPanel initialId={active.id} researchAvailable={!!result} parameterEnabled={parameterEnabled} fundamentalEnabled={fundamentalQueueEnabled()} oosView={oosView} oosEnabled={oosEnabled}/>
      <section className="panel backtest-results-panel" key={active.id}>
        {hasOosResult(active.id)&&<nav className="bt-result-meta" aria-label="回测区间">
          <Link className={oosView?"tool-button":"filter-button"} aria-current={!oosView?"page":undefined} href={"/backtest?strategy="+encodeURIComponent(active.id)}>历史回测 · 2020–2025</Link>
          <Link className={oosView?"filter-button":"tool-button"} aria-current={oosView?"page":undefined} href={"/backtest?strategy="+encodeURIComponent(active.id)+"&period=oos"}>2026 样本外</Link>
        </nav>}
        {oosView?selectedJob?customOos?<><Link className="inline-link" href="/backtest?strategy=netnet_v1&period=oos">返回默认样本外结果</Link><OosDateResults r={customOos}/></>:<div className="backtest-empty">本次样本外结果暂不可用。</div>:<BacktestOosResults id={active.id}/>:selectedJob?<><Link className="inline-link" href={"/backtest?strategy="+encodeURIComponent(active.id)}>返回默认回测结果</Link>{custom?<><p>自定义回测结果</p><BacktestResearchResults result={custom}/></>:<div className="backtest-empty">本次回测结果暂不可用。</div>}</>:result?<BacktestResearchResults result={result}/>:<>
        <h2>回测绩效</h2>
        <div className="backtest-metrics">
          {["累计收益率","年化收益率","最大回撤","经济盈亏因子"].map(label=><div key={label}><span>{label}</span><strong>—</strong></div>)}
        </div>
        <ResearchTabs label="回测结果" tabs={[
          {id:"equity",label:"净值与基准",content:<div className="backtest-empty"><Beaker size={24}/><strong>{unavailable?"研究结果暂不可用。":"暂无已发布的历史回测绩效。"}</strong></div>},
          {id:"drawdown",label:"回撤",content:<div className="backtest-empty">暂无回撤序列</div>},
          {id:"monthly",label:"月度收益",content:<div className="backtest-empty">暂无月度收益记录</div>},
          {id:"trades",label:"交易明细",content:<div className="backtest-empty">暂无成交记录</div>},
          {id:"holdings",label:"持仓分析",content:<div className="backtest-empty">暂无持仓记录</div>},
        ]}/>
        </>}
      </section>
    </div>
  </main>;
}
