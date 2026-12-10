import {Info,TrendingUp,ArrowDownRight,Scale} from "lucide-react";
import ResearchTabs from "@/components/research-tabs";
import BacktestSeriesChart from "@/components/backtest-series-chart";
import type {OosDateResult} from "@/lib/backtest-oos-date-result";
const pct=(n:number|null)=>n===null?"—":(n*100).toFixed(2)+"%";
const num=(n:number|null)=>n===null?"—":n.toLocaleString("zh-CN",{maximumFractionDigits:2});
export default function OosDateResults({r}:{r:OosDateResult}){
  const m=r.metrics,b=r.benchmark_total_return;
  return <>
    <header className="bt-results-heading"><h2>2026年自定义样本外回测结果</h2><span className="bt-research-tag"><Info size={13}/>研究版 · 未认证</span></header>
    <div className="bt-result-meta">请求区间 {r.requested_start} — {r.requested_end} · 实际区间 {r.actual_first_day} — {r.actual_last_day} · {r.sessions} 个交易日</div>
    <div className="bt-research-note"><Info size={15}/><span>冻结Net-Net参数，独立初始资金10万元，不继承区间前持仓。复权价格代理，非正式现金流水；财务数据截至 {r.source_cutoff}。禁止与历史结算净值直接拼接。</span></div>
    <div className="bt-primary-metrics">{[{label:"累计收益率",value:pct(m.total_return),Icon:TrendingUp,kind:m.total_return<0?"negative":"positive"},{label:"年化收益率",value:pct(m.annualized_return),Icon:TrendingUp,kind:m.annualized_return<0?"negative":"positive"},{label:"最大回撤",value:pct(m.max_drawdown),Icon:ArrowDownRight,kind:"risk"},{label:"相对市场收益",value:((m.total_return-b)*100).toFixed(2)+"个百分点",Icon:Scale,kind:m.total_return>=b?"positive":"negative"}].map(({label,value,Icon,kind})=><div className="bt-kpi" key={label}><span><Icon size={15}/>{label}</span><strong className={kind}>{value}</strong></div>)}</div>
    <div className="bt-secondary-metrics">{[["市场等权参考",pct(b)],["已平仓胜率",pct(m.win_rate)],["已平仓盈亏因子",num(m.profit_factor)],["买入次数",num(m.buys)],["已平仓",num(m.closed_trades)],["期末持仓数",num(m.open_positions)],["交易费用（元）",num(m.fees_paid)],["卖出受阻",num(m.blocked_sell_attempts)],["陈旧估值",num(m.stale_mark_count)]].map(([label,value])=><div className="bt-kpi" key={label}><span>{label}</span><strong>{value}</strong></div>)}</div>
    <ResearchTabs label="自定义样本外回测明细" tabs={[
      {id:"equity",label:"净值",content:<><BacktestSeriesChart label="研究净值（初始资金=1）" kind="equity" points={r.equity.map(p=>({day:p.day,value:p.equity/r.initial_cash}))}/><p>市场等权参考累计收益：{pct(b)}，无市场日度净值序列。</p></>},
      {id:"drawdown",label:"回撤",content:<BacktestSeriesChart label="日度回撤" kind="drawdown" points={r.equity.map(p=>({day:p.day,value:p.drawdown}))}/>},
      {id:"monthly",label:"月度收益",content:<><div className="table-scroll"><table className="results-table"><thead><tr><th>月份</th><th>收益率</th></tr></thead><tbody>{r.monthly.map(x=><tr key={x.month}><td>{x.month}</td><td>{pct(x.return)}</td></tr>)}</tbody></table></div><p>首末月按实际区间计算。</p></>},
      {id:"rules",label:"参数与限制",content:<><p>持仓120个交易日 · 最大15只 · 每20个交易日选股 · 不设止损。历史ST状态、财务版本发布时间、公司行为未正式认证；未将缺失分红视为零。不提供未生成的逐笔成交、持仓或现金流水明细。</p><details><summary>来源校验值</summary><p style={{overflowWrap:"anywhere"}}>报告：{r.source_report_sha256}</p><p style={{overflowWrap:"anywhere"}}>净值：{r.source_equity_sha256}</p></details></>}
    ]}/>
  </>;
}
