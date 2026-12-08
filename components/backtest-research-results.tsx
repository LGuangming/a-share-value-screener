import type { ResearchResult } from "@/lib/backtest-publication";
import ResearchTabs from "@/components/research-tabs";
import BacktestSeriesChart from "@/components/backtest-series-chart";
import {CalendarDays,Clock,Info,TrendingUp,ChartNoAxesCombined,Activity,Scale,Target,Receipt,Wallet,ArrowDownRight} from "lucide-react";

const pct=(v:number|null|undefined)=>v==null?"—":(v*100).toFixed(2)+"%";
const num=(v:number|null|undefined)=>v==null?"—":v.toLocaleString("zh-CN",{maximumFractionDigits:3});
function MonthlyHeatmap({months}:{months:ResearchResult["monthly"]}){
  if(!months.length)return <div className="backtest-empty">暂无月度收益记录。</div>;
  const years=[...new Set(months.map(m=>m.month.slice(0,4)))];
  const byMonth=new Map(months.map(m=>[m.month,m.return]));
  return <div className="bt-monthly">
    <div className="bt-monthly-legend"><span><i className="bt-heat-negative"/>负收益</span><span><i className="bt-heat-neutral"/>零收益 / 缺失以 — 标记</span><span><i className="bt-heat-positive"/>正收益</span></div>
    <div className="bt-heat-scroll"><table className="bt-heat-table"><thead><tr><th>年份</th>{Array.from({length:12},(_,i)=><th key={i}>{i+1}月</th>)}</tr></thead><tbody>{years.map(year=><tr key={year}><th scope="row">{year}</th>{Array.from({length:12},(_,i)=>{
      const month=year+"-"+String(i+1).padStart(2,"0"),v=byMonth.get(month);
      return <td key={month} className={v==null?"bt-heat-missing":v>0?"bt-heat-positive":v<0?"bt-heat-negative":"bt-heat-neutral"} title={month+" · "+pct(v)}>{pct(v)}</td>;
    })}</tr>)}</tbody></table></div>
  </div>;
}
function Table({headers,rows}:{headers:string[];rows:(string|number)[][]}){
  return rows.length?<div style={{overflowX:"auto"}}><table className="results-table"><thead><tr>{headers.map(h=><th key={h}>{h}</th>)}</tr></thead>
    <tbody>{rows.map((r,i)=><tr key={i}>{r.map((v,j)=><td key={j}>{v}</td>)}</tr>)}</tbody></table></div>:<div className="backtest-empty">本次运行无此类记录。</div>;
}
export default function BacktestResearchResults({result:r}:{result:ResearchResult}){
  const m=r.metrics;
  const trades=r.trades.slice(-200).reverse();
  return <>
    <header className="bt-results-heading"><h2>回测绩效</h2><span className="bt-research-tag"><Info size={13}/>研究版 · 未认证</span></header>
    <div className="bt-result-meta"><span><CalendarDays size={15}/>{r.actual_first_day} — {r.actual_last_day}</span><span><Clock size={15}/>{num(r.sessions)} 个交易日</span></div>
    <div className="bt-research-note"><Info size={15}/><span>实际历史回测，仅供策略研究；尚未完成正式认证，不构成投资建议。历史数据、费用及公司行为存在未认证限制。</span></div>
    <div className="bt-primary-metrics">
      {[{label:"累计收益率",value:pct(m.total_return),Icon:TrendingUp,kind:m.total_return==null?"":m.total_return<0?"negative":m.total_return>0?"positive":""},{label:"年化收益率",value:pct(m.annualized_return),Icon:ChartNoAxesCombined,kind:m.annualized_return==null?"":m.annualized_return<0?"negative":m.annualized_return>0?"positive":""},{label:"最大回撤",value:pct(m.max_drawdown),Icon:ArrowDownRight,kind:"risk"},{label:"经济盈亏因子",value:num(m.economic_profit_factor),Icon:Scale,kind:""}].map(({label,value,Icon,kind})=><div className="bt-kpi" key={label}><span><Icon size={15}/>{label}</span><strong className={kind}>{value}</strong></div>)}
    </div>
    <div className="bt-secondary-metrics">
      <div className="bt-kpi"><span><Target size={14}/>经济胜率</span><strong>{pct(m.economic_win_rate)}</strong>{m.economic_win_rate!=null&&m.economic_win_rate>=0&&m.economic_win_rate<=1&&<div className="bt-win-track" role="progressbar" aria-label="经济胜率" aria-valuemin={0} aria-valuemax={100} aria-valuenow={m.economic_win_rate*100}><i style={{width:m.economic_win_rate*100+"%"}}/></div>}</div>
      <div className="bt-kpi"><span><Activity size={14}/>夏普比率</span><strong>{num(m.sharpe_zero_rf)}</strong><small>无风险利率 0</small></div>
      <div className="bt-kpi"><span><ChartNoAxesCombined size={14}/>普通平仓</span><strong>{num(m.closed_trades)} <small>笔</small></strong></div>
      <div className="bt-kpi"><span><Wallet size={14}/>退市结算</span><strong>{num(m.delisting_settlements)} <small>笔</small></strong></div>
      <div className="bt-kpi"><span><Receipt size={14}/>交易费用</span><strong>{m.fees_paid==null?"—":m.fees_paid.toLocaleString("zh-CN",{minimumFractionDigits:2,maximumFractionDigits:2})}</strong><small>元</small></div>
    </div>
    <details className="bt-result-evidence"><summary>回测参数与限制</summary>
      <p>初始资金：{num(r.initial_cash)} 元；设定区间：{r.start} — {r.end}</p>
      <a className="inline-link" download="backtest-research-details.json" href={"data:application/json;charset=utf-8,"+encodeURIComponent(JSON.stringify({run_id:r.run_id,source_summary_sha256:r.source_summary_sha256,config:r.config,policy:r.policy??{},fee_periods:r.fee_periods,code_sha256:r.code_sha256},null,2))}>下载完整回测参数与来源记录</a>
      <ul>{r.limitations.map((x,i)=><li key={i}>{x}</li>)}</ul>
      <p>过期估值记录：{num(m.stale_mark_count)}；未能买入：{num(m.blocked_buys)}；未能卖出次数：{num(m.blocked_sell_attempts)}。</p>
    </details>
    <ResearchTabs label="回测结果" tabs={[
      {id:"equity",label:"净值与基准",content:<><BacktestSeriesChart label="策略净值（初始资金=1）" kind="equity" points={r.equity.map(p=>({day:p.day,value:p.equity/r.initial_cash}))}/><div className="bt-chart-note"><Info size={14}/>暂无基准收益及超额收益数据。</div></>},
      {id:"drawdown",label:"回撤",content:<BacktestSeriesChart label="日度回撤" kind="drawdown" points={r.equity.map(p=>({day:p.day,value:p.drawdown}))}/>},
      {id:"monthly",label:"月度收益",content:<MonthlyHeatmap months={r.monthly}/>},
      {id:"trades",label:"交易明细",content:<><p>普通平仓共 {r.trades.length} 笔，显示最近 {trades.length} 笔；退市结算不计入普通平仓明细。</p><Table headers={["股票","买入日","卖出日","数量","买入价","卖出价","净盈亏（元）","费用（元）","持仓日数"]} rows={trades.map(t=>[t.ts_code,t.entry_day,t.exit_day,t.shares,num(t.entry_price),num(t.exit_price),num(t.net_pnl),num(t.fees),t.held_sessions])}/></>},
      {id:"holdings",label:"持仓分析",content:<><BacktestSeriesChart label="每日持仓数量" kind="positions" points={r.equity.map(p=>({day:p.day,value:p.positions}))}/><h3>期末持仓</h3><Table headers={["股票","数量","买入日","入场价"]} rows={r.holdings.map(h=>[h.ts_code,h.size,h.entry_day,num(h.entry_price)])}/></>},
    ]}/>
  </>;
}
