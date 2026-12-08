import BacktestStrategyPanel from "@/components/backtest-strategy-panel";
import ResearchTabs from "@/components/research-tabs";
import { Beaker } from "lucide-react";
import { findStrategy, strategies } from "@/lib/strategies";
import { readResearchResult } from "@/lib/backtest-publication";
import Link from "next/link";
import {queueEnabled,fundamentalQueueEnabled} from "@/lib/backtest-parameter-queue";
import {readParameterResult} from "@/lib/backtest-parameter-result";
import BacktestResearchResults from "@/components/backtest-research-results";

export const metadata={title:"历史策略回测"};
export const dynamic="force-dynamic";

type Query={strategy?:string;job?:string};
export default async function BacktestPage({searchParams}:{searchParams:Promise<Query>}) {
  const query=await searchParams;
  const active=findStrategy(query.strategy??"")??strategies[0];
  const parameterEnabled=queueEnabled();
  const {result,unavailable}=await readResearchResult(active.id);
  const selectedJob=parameterEnabled&&typeof query.job==="string"?query.job:null;
  const custom=selectedJob?await readParameterResult(selectedJob,active.id):null;
  return <main className="page-container">
    <div className="page-top"><div>
      <div className="eyebrow">STRATEGY BACKTESTS</div>
      <h1>策略回测</h1>
      <p className="page-lead">{parameterEnabled?"查看预计算研究及独立自定义回测结果；正式认证尚未开放。":"查看已发布的预计算研究结果；自定义任务及正式认证尚未开放。"}</p>
    </div><span className="date-tag"><Beaker size={16}/> {result?"研究版 · 未认证":"结果待发布"}</span></div>
    <div className="detail-grid backtest-workspace">
      <BacktestStrategyPanel initialId={active.id} researchAvailable={!!result} parameterEnabled={parameterEnabled} fundamentalEnabled={fundamentalQueueEnabled()}/>
      <section className="panel backtest-results-panel" key={active.id}>
        {selectedJob?<><Link className="inline-link" href={"/backtest?strategy="+encodeURIComponent(active.id)}>返回预计算研究结果</Link>{custom?<><p>自定义任务结果 · 独立于默认研究结果</p><BacktestResearchResults result={custom}/></>:<div className="backtest-empty">本次任务结果暂不可用，不使用默认研究结果替代。</div>}</>:result?<BacktestResearchResults result={result}/>:<>
        <h2>回测绩效</h2>
        <div className="backtest-metrics">
          {["累计收益率","年化收益率","最大回撤","经济盈亏因子"].map(label=><div key={label}><span>{label}</span><strong>—</strong></div>)}
        </div>
        <ResearchTabs label="回测结果" tabs={[
          {id:"equity",label:"净值与基准",content:<div className="backtest-empty"><Beaker size={24}/><strong>{unavailable?"研究结果暂不可用，等待重新验收。":"暂无已发布的历史回测绩效。"}</strong></div>},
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
