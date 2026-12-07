"use client";

import Link from "next/link";
import {useRouter} from "next/navigation";
import {useTransition} from "react";
import {ArrowUpRight,Database} from "lucide-react";
import {findStrategy,strategies,requirementLabels} from "@/lib/strategies";
import BacktestConfig from "@/components/backtest-config";
import BacktestParameterWorkspace from "@/components/backtest-parameter-workspace";

export default function BacktestStrategyPanel({initialId,researchAvailable=false,parameterEnabled=false}:{initialId:string;researchAvailable?:boolean;parameterEnabled?:boolean}){
  const router=useRouter();
  const [pending,startTransition]=useTransition();
  const active=findStrategy(initialId)??strategies[0];
  function choose(next:string){
    if(!findStrategy(next)||next===active.id)return;
    startTransition(()=>router.replace("/backtest?strategy="+encodeURIComponent(next),{scroll:false}));
  }
  return <section className="panel" aria-busy={pending}>
    <h2>选择回测策略</h2>
    <div className="backtest-strategy-form">
      <label htmlFor="backtest-strategy">策略类型</label>
      <select id="backtest-strategy" name="strategy" value={active.id} disabled={pending} onChange={e=>choose(e.target.value)}>
        {strategies.map(s=><option value={s.id} key={s.id}>{s.name}</option>)}
      </select>
    </div>
    <div className="strategy-selected">
      <span>{active.family} · v{active.version}</span>
      <h3>{active.name}</h3>
      <p>{active.description}</p>
      <div>历史回测状态：<strong>{pending?"正在切换策略":researchAvailable?"研究结果已发布 · 未正式认证":"结果待发布"}</strong></div>
      <Link className="inline-link" href={"/strategies/"+encodeURIComponent(active.id)}>查看策略参数 <ArrowUpRight size={14}/></Link>
    </div>
    {parameterEnabled&&(active.id==="ma_trend_research_v0"||active.id==="oversold_reversion_v0")?<BacktestParameterWorkspace key={active.id} strategyId={active.id}/>:<BacktestConfig strategy={active}/>}
    <section className="backtest-data-requirements">
      <h3><Database size={15}/> 所选策略数据要求</h3>
      <div>{active.requirements.map(req=><span key={req}>{requirementLabels[req]??req}</span>)}</div>
    </section>
  </section>;
}
