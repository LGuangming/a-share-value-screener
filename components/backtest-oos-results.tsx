import Link from "next/link";
import ResearchTabs from "@/components/research-tabs";
import BacktestSeriesChart from "@/components/backtest-series-chart";
import equitySource from "@/strategies/oos-2026-equity.json";
import {CalendarDays,Info,TrendingUp,ArrowDownRight,Target,Scale} from "lucide-react";
import source from "@/strategies/oos-2026-results.json";
import equitySource from "@/strategies/oos-2026-series.json";
import BacktestSeriesChart from "@/components/backtest-series-chart";

type Metrics={total_return:number;annualized_return:number;max_drawdown:number;profit_factor:number;win_rate:number;buys:number;closed_trades:number;open_positions:number;fees_paid:number;blocked_sell_attempts:number;stale_mark_count:number};
const pct=(v:number)=>(v*100).toFixed(2)+"%";
const date=(v:number)=>String(v).replace(/^(\d{4})(\d{2})(\d{2})$/,"$1-$2-$3");
const num=(v:number)=>v.toLocaleString("zh-CN",{maximumFractionDigits:2});
export function hasOosResult(id:string){return id==="netnet_v1"||id==="ma_trend_research_v0";}
function MetricsPanel({m,benchmark}:{m:Metrics;benchmark:number}){
  return <>
    <div className="bt-primary-metrics">
      {[{label:"累计收益率",value:pct(m.total_return),Icon:TrendingUp,kind:m.total_return<0?"negative":"positive"},{label:"年化收益率",value:pct(m.annualized_return),Icon:TrendingUp,kind:m.annualized_return<0?"negative":"positive"},{label:"最大回撤",value:pct(m.max_drawdown),Icon:ArrowDownRight,kind:"risk"},{label:"相对市场收益",value:((m.total_return-benchmark)*100).toFixed(2)+"个百分点",Icon:Scale,kind:m.total_return>=benchmark?"positive":"negative"}].map(({label,value,Icon,kind})=><div className="bt-kpi" key={label}><span><Icon size={15}/>{label}</span><strong className={kind}>{value}</strong></div>)}
    </div>
    <div className="bt-secondary-metrics">
      {[["市场等权参考",pct(benchmark)],["已平仓胜率",pct(m.win_rate)],["已平仓盈亏因子",num(m.profit_factor)],["买入次数",num(m.buys)],["已平仓",num(m.closed_trades)],["期末持仓",num(m.open_positions)],["交易费用（元）",num(m.fees_paid)],["卖出受阻次数",num(m.blocked_sell_attempts)],["陈旧估值次数",num(m.stale_mark_count)]].map(([label,value])=><div className="bt-kpi" key={label}><span>{label}</span><strong>{value}</strong></div>)}
    </div>
  </>;
}
export default function BacktestOosResults({id}:{id:string}){
  if(!hasOosResult(id))return <div className="backtest-empty">该策略暂无2026年样本外结果。</div>;
  const net=id==="netnet_v1",doc=net?source.netnet:source.ma;
  const report=doc.report,benchmark=report.market_equal_weight_proxy_return;
  const primary=net?source.netnet.report.netnet:source.ma.report.frozen_v2;
  const curve=net?equitySource.series.netnet:equitySource.series.frozen;
  let peak=100000;
  const drawdown=curve.points.map(p=>{peak=Math.max(peak,p.equity);return {day:p.day,value:p.equity/peak-1};});
  const monthly:Record<string,{start:number;end:number}>={};let previous=100000;
  for(const p of curve.points){const month=p.day.slice(0,7);if(!monthly[month])monthly[month]={start:previous,end:p.equity};else monthly[month].end=p.equity;previous=p.equity;}
  const raw=net?equitySource.netnet.series.netnet:equitySource.ma.series.frozen;
  const original=equitySource.ma.series.original;
  const points=(rows:(string|number)[][])=>rows.map(([day,value])=>({day:String(day),value:Number(value)/100000}));
  const series=points(raw);
  let peak=1;
  const drawdown=series.map(p=>{peak=Math.max(peak,p.value);return {day:p.day,value:p.value/peak-1};});
  return <>
    <header className="bt-results-heading"><h2>2026年样本外验证</h2><span className="bt-research-tag"><Info size={13}/>研究版 · 未认证</span></header>
    <div className="bt-result-meta"><span><CalendarDays size={15}/>{date(report.start)} — {date(report.end)}</span><span>{report.sessions} 个交易日</span></div>
    <div className="bt-research-note"><Info size={15}/><span>使用固定参数、独立初始资金10万元及复权价格代理。并非正式现金流水回测；不得据此反向挑选2026年最佳参数。{net?"财务来源截至2026-11-28，尚未覆盖完整计划区间。":"原版与冻结改进版使用同一市场参考。"}市场参考为研究股票池等权序列，并非官方指数。</span></div>
    <MetricsPanel m={primary} benchmark={benchmark}/>
    <ResearchTabs label="样本外验证明细" tabs={[
      {id:"equity",label:"净值",content:<><BacktestSeriesChart label="策略净值（初始资金=1）" kind="equity" points={curve.points.map(p=>({day:p.day,value:p.equity/100000}))}/>{!net&&<BacktestSeriesChart label="原始MA20/50对照净值" kind="equity" points={equitySource.series.original.points.map(p=>({day:p.day,value:p.equity/100000}))}/>}<div className="bt-chart-note">市场参考累计收益：{pct(benchmark)}。暂无已发布的市场日度净值序列。</div></>},
      {id:"drawdown",label:"回撤",content:<BacktestSeriesChart label="策略日度回撤" kind="drawdown" points={drawdown}/>},
      {id:"monthly",label:"月度收益",content:<div style={{overflowX:"auto"}}><table className="results-table"><thead><tr><th>月份</th><th>收益率</th><th>期末权益（元）</th></tr></thead><tbody>{Object.entries(monthly).map(([m,v])=><tr key={m}><td>{m}</td><td className={v.end>=v.start?"positive":"negative"}>{pct(v.end/v.start-1)}</td><td>{num(v.end)}</td></tr>)}</tbody></table><p>首月及末月按实际研究区间计算，非完整自然月。</p></div>},
      {id:"equity",label:"净值",content:<><BacktestSeriesChart label={net?"Net-Net 样本外净值":"冻结MA20/50净值"} kind="equity" points={series}/>{!net&&<BacktestSeriesChart label="原始MA20/50净值" kind="equity" points={points(original)}/>}<div className="bt-chart-note"><Info size={14}/>仅显示实际研究净值序列；市场参考目前仅提供区间累计收益。</div></>},
      {id:"drawdown",label:"回撤",content:<BacktestSeriesChart label="日度回撤" kind="drawdown" points={drawdown}/>},
      {id:"rules",label:"策略参数",content:<>
        <h3>{net?"冻结Net-Net策略":"冻结MA20/50改进版"}</h3>
        <div className="bt-result-meta">{net?"持仓120个交易日 · 15只 · 每20个交易日选股 · 不设固定止损":"持仓40个交易日 · 10只 · 不设固定止损 · 均线价差不超过5% · 市场MA50过滤"}</div>
        <p>{net?"跑赢市场参考，但累计收益为负，已平仓样本仅3笔，不能确认稳定有效。":"较原版明显改善，但仍亏损并落后市场参考，不能确认有效。"}</p>
        {!net&&<><h3>原始MA20/50对照</h3><p>持仓10个交易日 · 5只 · 5%止损</p><MetricsPanel m={source.ma.report.original} benchmark={benchmark}/></>}
      </>},
      ...(net?[{id:"coverage",label:"财务覆盖",content:<div style={{overflowX:"auto"}}><table className="results-table"><thead><tr><th>选股日</th><th>合格股票</th><th>财务可用</th><th>覆盖率</th><th>信号数</th></tr></thead><tbody>{Object.entries(source.netnet.report.rebalance_coverage).map(([d,r])=><tr key={d}><td>{date(Number(d))}</td><td>{num(r.eligible)}</td><td>{num(r.financial_ready)}</td><td>{pct(r.financial_ready/r.eligible)}</td><td>{r.signals}</td></tr>)}</tbody></table></div>}]:[]),
      {id:"evidence",label:"数据限制",content:<><p>历史财务版本发布时间、ST历史状态及公司行为尚未正式认证；未将缺失分红假定为零。</p><p>市场数据和交易费用均采用研究口径，不能与2020–2025年现金流水研究结果直接拼接。</p><Link className="inline-link" href={doc.source} target="_blank" rel="noreferrer">查看回测来源回执</Link><details className="bt-result-evidence"><summary>来源校验值</summary><p>执行版本：{doc.revision}</p><p style={{overflowWrap:"anywhere"}}>结果归档SHA256：{doc.archive_sha256}</p><p style={{overflowWrap:"anywhere"}}>净值序列SHA256：{curve.detail_sha256}</p><Link href={curve.source} target="_blank" rel="noreferrer" className="inline-link">查看净值序列核验回执</Link></details></>},
    ]}/>
  </>;
}
