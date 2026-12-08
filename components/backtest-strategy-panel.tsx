"use client";

import Link from "next/link";
import {useRouter} from "next/navigation";
import {useTransition} from "react";
import {ArrowUpRight,Database,ChevronDown,ChartNoAxesCombined,Wallet,TrendingUp,Layers} from "lucide-react";
import {findStrategy,strategies,requirementLabels} from "@/lib/strategies";
import BacktestConfig from "@/components/backtest-config";
import BacktestParameterWorkspace from "@/components/backtest-parameter-workspace";

export default function BacktestStrategyPanel({initialId,researchAvailable=false,parameterEnabled=false}:{initialId:string;researchAvailable?:boolean;parameterEnabled?:boolean}){
  const router=useRouter();
  const [pending,startTransition]=useTransition();
  const active=findStrategy(initialId)??strategies[0];
  const executable=active.id==="ma_trend_research_v0"||active.id==="oversold_reversion_v0";
  const StrategyIcon=active.id==="netnet_v1"?Wallet:active.id==="quality_momentum_v0"?Layers:active.id==="ma_trend_research_v0"?TrendingUp:ChartNoAxesCombined;
  function choose(next:string){
    if(!findStrategy(next)||next===active.id)return;
    startTransition(()=>router.replace("/backtest?strategy="+encodeURIComponent(next),{scroll:false}));
  }
  return <section className="panel" aria-busy={pending}>
    <h2>选择回测策略</h2>
    <div className="backtest-strategy-form">
      <label htmlFor="backtest-strategy">策略类型</label>
      <div className="backtest-select-shell backtest-strategy-select"><StrategyIcon className="backtest-select-icon" size={19} aria-hidden="true"/><div className="backtest-select-content"><select id="backtest-strategy" name="strategy" value={active.id} disabled={pending} onChange={e=>choose(e.target.value)}>
        {strategies.map(s=><option value={s.id} key={s.id}>{s.name}</option>)}
      </select><span className="backtest-select-meta">{active.family} · {parameterEnabled&&executable?"可运行自定义回测":researchAvailable?"预计算研究结果":"历史回测开发中"}</span></div><ChevronDown className="backtest-select-chevron" size={17} aria-hidden="true"/></div>
    </div>
    <div className="strategy-selected">
      <span>{active.family} · v{active.version}</span>
      <h3>{active.name}</h3>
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
