import type { ResearchResult } from "@/lib/backtest-publication";
import ResearchTabs from "@/components/research-tabs";

const pct=(v:number|null|undefined)=>v==null?"—":(v*100).toFixed(2)+"%";
const num=(v:number|null|undefined)=>v==null?"—":v.toLocaleString("zh-CN",{maximumFractionDigits:3});
function Series({values,label,format}:{values:number[];label:string;format:(n:number)=>string}){
  const lo=Math.min(...values),hi=Math.max(...values),span=hi-lo||1;
  const coords=values.map((v,i)=>[40+i*580/Math.max(1,values.length-1),20+(hi-v)*150/span]);
  return <svg viewBox="0 0 640 205" role="img" aria-label={label} style={{width:"100%",height:"auto",maxHeight:300}}>
    <title>{label}</title><path d="M40 20V170H620" fill="none" stroke="currentColor" opacity=".25"/>
    <polyline points={coords.map(p=>p.join(",")).join(" ")} fill="none" stroke="var(--accent,#D04A02)" strokeWidth="1.7" vectorEffect="non-scaling-stroke"/>
    <text x="40" y="14" fontSize="11" fill="currentColor">{format(hi)}</text><text x="40" y="190" fontSize="11" fill="currentColor">{format(lo)}</text>
    <text x="620" y="190" textAnchor="end" fontSize="11" fill="currentColor">期末 {format(values[values.length-1])}</text>
  </svg>;
}
function Table({headers,rows}:{headers:string[];rows:(string|number)[][]}){
  return rows.length?<div style={{overflowX:"auto"}}><table className="results-table"><thead><tr>{headers.map(h=><th key={h}>{h}</th>)}</tr></thead>
    <tbody>{rows.map((r,i)=><tr key={i}>{r.map((v,j)=><td key={j}>{v}</td>)}</tr>)}</tbody></table></div>:<div className="backtest-empty">本次运行无此类记录。</div>;
}
export default function BacktestResearchResults({result:r}:{result:ResearchResult}){
  const m=r.metrics;
  const trades=r.trades.slice(-200).reverse();
  return <>
    <h2>回测绩效 · 研究版</h2>
    <p>{r.actual_first_day} — {r.actual_last_day} · {r.sessions} 个交易日</p>
    <p>实际历史回测，尚未完成正式认证。结果仅供策略研究，不构成投资建议；历史数据、费用及公司行为存在未认证限制。</p>
    <div className="backtest-metrics">
      {[["累计收益率",pct(m.total_return)],["年化收益率",pct(m.annualized_return)],["最大回撤",pct(m.max_drawdown)],["经济盈亏因子",num(m.economic_profit_factor)]].map(([label,value])=><div key={label}><span>{label}</span><strong>{value}</strong></div>)}
    </div>
    <p>经济胜率 {pct(m.economic_win_rate)} · 夏普比率（无风险利率0） {num(m.sharpe_zero_rf)} · 普通平仓 {num(m.closed_trades)} 笔 · 退市结算 {num(m.delisting_settlements)} 笔 · 费用 {num(m.fees_paid)} 元</p>
    <details><summary>实际运行参数、来源及限制</summary>
      <p>初始资金：{num(r.initial_cash)} 元；请求区间：{r.start} — {r.end}</p>
      <p style={{overflowWrap:"anywhere"}}>运行 ID：{r.run_id}<br/>源摘要 SHA-256：{r.source_summary_sha256}</p>
      <pre style={{whiteSpace:"pre-wrap",overflowWrap:"anywhere"}}>{JSON.stringify({config:r.config,policy:r.policy??{},fee_periods:r.fee_periods,code_sha256:r.code_sha256},null,2)}</pre>
      <ul>{r.limitations.map((x,i)=><li key={i}>{x}</li>)}</ul>
      <p>过期估值记录：{num(m.stale_mark_count)}；阻断买入：{num(m.blocked_buys)}；阻断卖出尝试：{num(m.blocked_sell_attempts)}。</p>
    </details>
    <ResearchTabs label="回测结果" tabs={[
      {id:"equity",label:"净值与基准",content:<><Series label="策略净值（初始资金=1）" values={[1,...r.equity.map(p=>p.equity/r.initial_cash)]} format={v=>v.toFixed(3)}/><p>未提供独立基准序列，不显示模拟基准或超额收益。</p></>},
      {id:"drawdown",label:"回撤",content:<Series label="日度回撤" values={[0,...r.equity.map(p=>p.drawdown)]} format={pct}/>},
      {id:"monthly",label:"月度收益",content:<Table headers={["月份","收益率"]} rows={r.monthly.map(p=>[p.month,pct(p.return)])}/>},
      {id:"trades",label:"交易明细",content:<><p>普通平仓共 {r.trades.length} 笔，显示最近 {trades.length} 笔；退市结算不计入普通平仓明细。</p><Table headers={["股票","买入日","卖出日","数量","买入价","卖出价","净盈亏（元）","费用（元）","持仓日数"]} rows={trades.map(t=>[t.ts_code,t.entry_day,t.exit_day,t.shares,num(t.entry_price),num(t.exit_price),num(t.net_pnl),num(t.fees),t.held_sessions])}/></>},
      {id:"holdings",label:"持仓分析",content:<><Series label="每日持仓数量" values={r.equity.map(p=>p.positions)} format={num}/><h3>期末持仓</h3><Table headers={["股票","数量","买入日","入场价"]} rows={r.holdings.map(h=>[h.ts_code,h.size,h.entry_day,num(h.entry_price)])}/></>},
    ]}/>
  </>;
}
