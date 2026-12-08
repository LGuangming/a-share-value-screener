"use client";

import Link from "next/link";
import {useRouter} from "next/navigation";
import {useTransition} from "react";
import {ArrowUpRight,Database,Check,ChartNoAxesCombined,Wallet,TrendingUp,Layers} from "lucide-react";
import {findStrategy,strategies,requirementLabels} from "@/lib/strategies";
import BacktestConfig from "@/components/backtest-config";
import BacktestParameterWorkspace from "@/components/backtest-parameter-workspace";

export default function BacktestStrategyPanel({initialId,researchAvailable=false,parameterEnabled=false}:{initialId:string;researchAvailable?:boolean;parameterEnabled?:boolean}){
  const router=useRouter();
  const [pending,startTransition]=useTransition();
  const active=findStrategy(initialId)??strategies[0];
  const executable=active.id==="ma_trend_research_v0"||active.id==="oversold_reversion_v0";
  function choose(next:string){
    if(!findStrategy(next)||next===active.id)return;
    startTransition(()=>router.replace("/backtest?strategy="+encodeURIComponent(next),{scroll:false}));
  }
  return <section className="panel" aria-busy={pending}>
    <h2>选择回测策略</h2>
    <div className="bt-strategy-picker" role="group" aria-label="策略类型">
      {[{label:"基本面策略",items:strategies.filter(s=>s.id==="netnet_v1"||s.id==="quality_momentum_v0")},{label:"技术面策略",items:strategies.filter(s=>s.id!=="netnet_v1"&&s.id!=="quality_momentum_v0")}].map(group=><div className="bt-strategy-group" key={group.label}>
        <span className="bt-group-label">{group.label}</span>
        {group.items.map(s=>{
          const Icon=s.id==="netnet_v1"?Wallet:s.id==="quality_momentum_v0"?Layers:s.id==="ma_trend_research_v0"?TrendingUp:ChartNoAxesCombined;
          return <button key={s.id} type="button" className="bt-strategy-option" aria-pressed={s.id===active.id} disabled={pending} onClick={()=>choose(s.id)}>
            <Icon size={19} aria-hidden="true"/><span><strong>{s.name}</strong><small>{s.family}</small></span>{s.id===active.id&&<Check size={16} aria-hidden="true"/>}
          </button>;
        })}
      </div>)}
    </div>
    <div className="strategy-selected bt-strategy-context">
      <span>{active.family} · v{active.version}</span>
      
      <p>{active.description}</p>
      <div>历史回测状态：<strong>{pending?"正在切换策略":parameterEnabled&&executable?"可执行 · 未正式认证":researchAvailable?"研究结果已发布 · 未正式认证":"结果待发布"}</strong></div>
      <Link className="inline-link" href={"/strategies/"+encodeURIComponent(active.id)}>查看策略参数 <ArrowUpRight size={14}/></Link>
    </div>
    {parameterEnabled&&executable?<BacktestParameterWorkspace key={active.id} strategyId={active.id as "ma_trend_research_v0"|"oversold_reversion_v0"}/>:<BacktestConfig strategy={active}/>}
    <section className="backtest-data-requirements">
      <h3><Database size={15}/> 所选策略数据要求</h3>
      <div>{active.requirements.map(req=><span key={req}>{requirementLabels[req]??req}</span>)}</div>
    </section>
  </section>;
}
