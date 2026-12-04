import Link from "next/link";
import { ArrowUpRight, Layers3 } from "lucide-react";
import { strategies, strategyStatusLabel, requirementLabels } from "@/lib/strategies";

import {latestSnapshot,screeningRowsStatus} from "@/lib/data";
import {technicalPublication} from "@/lib/technical-publication";
import {qualityPublication} from "@/lib/quality-publication";
import {isTechnicalId} from "@/lib/technical-screen";
export const dynamic="force-dynamic";
export const metadata = {title:"策略中心"};

export default async function StrategiesPage() {
  const [{snapshot},technical,quality]=await Promise.all([latestSnapshot(),technicalPublication(),qualityPublication()]);
  const counts=new Map<string,number>();
  if(snapshot)await Promise.all(strategies.filter(s=>s.status==="live").map(async s=>{const r=await screeningRowsStatus(snapshot.trade_date,s.id);if(!r.error&&(s.id==="netnet_v1"||r.rows.length))counts.set(s.id,r.rows.filter(x=>x.is_candidate).length);}));
  if(technical.state==="ready" && snapshot?.trade_date===technical.snapshot.trade_date){
    for(const s of strategies)if(isTechnicalId(s.id))counts.set(s.id,technical.snapshot.strategies[s.id].length);
  }
  if(quality.state==="ready"&&quality.snapshot.trade_date===snapshot?.trade_date)counts.set("quality_momentum_v0",quality.snapshot.rows.length);
  const enabled = counts.size;
  const research = strategies.filter(x => (x.status === "live" || isTechnicalId(x.id) || x.id==="quality_momentum_v0") && !counts.has(x.id)).length;
  const planned = strategies.filter(x=>x.status==="planned").length;
  return <main className="page-container">
    <div className="page-top"><div>
      <div className="eyebrow">STRATEGY WORKSPACE / REUSABLE CATALOG</div>
      <h1>策略中心</h1>
      <p className="page-lead">资产折价、技术趋势、超跌反转及质量动量策略。</p>
    </div><span className="date-tag"><Layers3 size={17}/> 已登记 {strategies.length} 套策略</span></div>
    <div className="stats-grid">
      <div className="stat-card"><span>策略总数</span><strong>{strategies.length}</strong><small>按策略独立管理</small></div>
      <div className="stat-card"><span>每日筛选运行中</span><strong className="stat-green">{enabled}</strong><small>含研究预筛，非盈利认证</small></div>
      <div className="stat-card"><span>每日筛选待更新</span><strong>{research}</strong><small>未取得当日结果</small></div>
      <div className="stat-card"><span>等待开发</span><strong>{planned}</strong><small>待上线</small></div>
    </div>
    <section className="panel strategy-library">
      <div className="panel-heading"><div><div className="section-kicker">STRATEGY LIBRARY</div>
        <h2>选股策略库</h2>
        <p>查看各策略的筛选条件、参数与数据要求。</p>
      </div></div>
      <div className="table-scroll">
        <table className="results-table strategy-library-table">
          <colgroup><col style={{width:205}}/><col style={{width:100}}/><col className="strategy-rule-col"/><col className="strategy-data-col"/><col style={{width:132}}/><col style={{width:100}}/><col style={{width:118}}/><col style={{width:90}}/><col style={{width:90}}/><col style={{width:92}}/><col style={{width:76}}/></colgroup>
          <thead><tr><th>策略 / 版本</th><th>分类</th><th>策略规则</th><th>数据要求</th><th>运行状态</th><th>最新候选数</th><th>持仓周期</th><th>回测收益</th><th>最大回撤</th><th>回测</th><th>详情</th></tr></thead>
          <tbody>{strategies.map(s=><tr key={s.id}>
            <td><Link className="stock-name" href={`/strategies/${encodeURIComponent(s.id)}`}>{s.name}</Link>
              <div className="stock-meta">v{s.version} · {s.id}</div></td>
            <td>{s.family}</td>
            <td className="strategy-description">{s.description}</td>
            <td className="strategy-description">{s.requirements.map(req=>requirementLabels[req] ?? req).join("、")}</td>
            <td><span className={`strategy-state strategy-state-${counts.has(s.id)?"live":s.status}`}>{(isTechnicalId(s.id)||s.id==="quality_momentum_v0")?counts.has(s.id)?"每日筛选运行中":"每日筛选待更新":s.status==="live"&&!counts.has(s.id)?"每日筛选待更新":strategyStatusLabel[s.status]}</span></td>
            <td>{counts.get(s.id)??"—"}{counts.has(s.id)&&snapshot&&<div className="stock-meta">{snapshot.trade_date}</div>}</td><td>{s.id==="oversold_reversion_v0"?"5–20交易日（拟）":"—"}</td><td>—</td><td>—</td>
            <td><Link className="inline-link" href={`/backtest?strategy=${encodeURIComponent(s.id)}`}>查看回测</Link></td>
            <td><Link className="inline-link" href={`/strategies/${encodeURIComponent(s.id)}`} aria-label={`查看${s.name}详情`}>查看 <ArrowUpRight size={14}/></Link></td>
          </tr>)}</tbody>
        </table>
      </div>
    </section>
  </main>;
}
