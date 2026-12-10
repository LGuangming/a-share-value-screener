"use client";

import Link from "next/link";
import {useRouter} from "next/navigation";
import {useTransition} from "react";
import {ArrowUpRight,Database} from "lucide-react";
import {findStrategy,strategies,requirementLabels} from "@/lib/strategies";
import BacktestConfig from "@/components/backtest-config";
import StrategyPicker from "@/components/strategy-picker";
import {isFundamentalStrategy,type ParameterRequest} from "@/lib/backtest-parameter-contract";
import BacktestParameterWorkspace from "@/components/backtest-parameter-workspace";

export default function BacktestStrategyPanel({initialId,researchAvailable=false,parameterEnabled=false,fundamentalEnabled=false,oosView=false,oosEnabled=false}:{initialId:string;researchAvailable?:boolean;parameterEnabled?:boolean;fundamentalEnabled?:boolean;oosView?:boolean;oosEnabled?:boolean}){
  const router=useRouter();
  const [pending,startTransition]=useTransition();
  const active=findStrategy(initialId)??strategies[0];
  const executable=active.id==="ma_trend_research_v0"||active.id==="oversold_reversion_v0"||(fundamentalEnabled&&isFundamentalStrategy(active.id));
  function choose(next:string){
    if(!findStrategy(next)||next===active.id)return;
    startTransition(()=>router.replace("/backtest?strategy="+encodeURIComponent(next),{scroll:false}));
  }
  return <section className="panel" aria-busy={pending}>
    <h2>选择回测策略</h2>
    <div className="backtest-catalog-picker"><StrategyPicker value={active.id} disabled={pending} onChange={choose} label="选择回测策略"/></div>
    <div className="strategy-selected bt-strategy-context">
      <span>版本 v{active.version}</span>
      <p>{active.description}</p>
      <div>回测状态：<strong>{pending?"正在切换策略":oosView?"样本外研究已完成 · 未认证":parameterEnabled&&executable?"可执行 · 未正式认证":researchAvailable?"研究结果已发布 · 未正式认证":"结果待发布"}</strong></div>
      <Link className="inline-link" href={"/strategies/"+encodeURIComponent(active.id)}>查看策略参数 <ArrowUpRight size={14}/></Link>
    </div>
    {oosView&&oosEnabled&&active.id==="netnet_v1"?<BacktestParameterWorkspace key="netnet-oos" strategyId="netnet_v1" oosMode/>:oosView?<div className="bt-research-note">2026年样本外结果使用冻结参数，暂不支持修改。<Link className="inline-link" href={"/backtest?strategy="+encodeURIComponent(active.id)}>返回历史自定义回测</Link></div>:parameterEnabled&&executable?<BacktestParameterWorkspace key={active.id} strategyId={active.id as ParameterRequest["strategy_id"]}/>:<BacktestConfig strategy={active}/>}
    <section className="backtest-data-requirements">
      <h3><Database size={15}/> 所选策略数据要求</h3>
      <div>{active.requirements.map(req=><span key={req}>{requirementLabels[req]??req}</span>)}</div>
    </section>
  </section>;
}
