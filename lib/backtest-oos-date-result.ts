import "server-only";
import {readJobProjection} from "./backtest-parameter-queue";
import {isOosDate,validOosDate} from "./backtest-parameter-contract";
type Metrics={total_return:number;annualized_return:number;max_drawdown:number;profit_factor:number|null;win_rate:number|null;buys:number;closed_trades:number;open_positions:number;fees_paid:number;blocked_sell_attempts:number;stale_mark_count:number};
export type OosDateResult={schema:"ashare-oos-date-proxy-result-v1";strategy_id:"netnet_v1";formal_backtest_ready:false;requested_start:string;requested_end:string;actual_first_day:string;actual_last_day:string;sessions:number;initial_cash:100000;holding_sessions:120;max_positions:15;stop_loss_rate:null;source_cutoff:string;metrics:Metrics;benchmark_total_return:number;equity:{day:string;equity:number;drawdown:number}[];monthly:{month:string;return:number}[];limitations:string[];source_report_sha256:string;source_equity_sha256:string;calendar_sha256:string;frozen_protocol_sha256:string;financial_manifest_sha256:string};
const finite=(v:unknown):v is number=>typeof v==="number"&&Number.isFinite(v);
const near=(a:unknown,b:number)=>finite(a)&&Math.abs(a-b)<=1e-9*Math.max(1,Math.abs(b));
const hash=(v:unknown)=>typeof v==="string"&&/^[a-f0-9]{64}$/.test(v);
const limits=["adjusted_price_proxy_not_cash_ledger","provisional_name_candidates_not_certified","industry_snapshot_not_historical","financial_revision_release_not_certified","historical_min_listing_age_execution_gate","fresh_cash_at_selected_start","pre_start_holdings_not_carried","fixed_20_session_rebalance_from_oos_start","no_future_parameter_selection","no_missing_dividend_zero_assumption"];
export function validOosDateResult(input:unknown,start:string,end:string):input is OosDateResult{
  try{
    if(!input||typeof input!=="object")return false;
    const r=input as OosDateResult;
    if(r.schema!=="ashare-oos-date-proxy-result-v1"||r.strategy_id!=="netnet_v1"||r.formal_backtest_ready!==false||r.requested_start!==start||r.requested_end!==end||!validOosDate(start)||!validOosDate(end)||start>=end||r.initial_cash!==100000||r.holding_sessions!==120||r.max_positions!==15||r.stop_loss_rate!==null||r.source_cutoff!=="2026-11-28")return false;
    if(r.calendar_sha256!=="8cbe1b3f0fb2624d7ee202529f14806c5bff34761b0ff122461091d9b2786d7a"||r.frozen_protocol_sha256!=="764248d37e0fbfad9da71b09430344ac78df3f7c2d70efdd099d727233dd2549"||r.financial_manifest_sha256!=="b8b2a21c734729524f57938d5cc7327f5b4b1127a42a09d60718799aa02c4f18"||!hash(r.source_report_sha256)||!hash(r.source_equity_sha256))return false;
    if(!Array.isArray(r.limitations)||r.limitations.length!==limits.length||!limits.every(k=>r.limitations.includes(k)))return false;
    if(!Number.isInteger(r.sessions)||r.sessions<20||r.sessions>218||!Array.isArray(r.equity)||r.equity.length!==r.sessions)return false;
    let last="",prev=100000,peak=100000,dd=0;
    const months=new Map<string,{start:number;end:number}>();
    for(const point of r.equity){
      if(!validOosDate(point.day)||point.day<start||point.day>end||point.day<=last||!finite(point.equity)||point.equity<=0)return false;
      peak=Math.max(peak,point.equity);
      const drawdown=point.equity/peak-1;
      if(!near(point.drawdown,drawdown))return false;
      dd=Math.min(dd,drawdown);
      const k=point.day.slice(0,7),m=months.get(k);
      if(m)m.end=point.equity;else months.set(k,{start:prev,end:point.equity});
      last=point.day;prev=point.equity;
    }
    if(r.actual_first_day!==r.equity[0].day||r.actual_last_day!==last||!near(r.equity[0].equity,100000))return false;
    const m=r.metrics;
    if(!near(m.total_return,prev/100000-1)||!near(m.annualized_return,(prev/100000)**(252/r.sessions)-1)||!near(m.max_drawdown,dd))return false;
    if(![m.buys,m.closed_trades,m.open_positions,m.blocked_sell_attempts,m.stale_mark_count].every(n=>Number.isInteger(n)&&n>=0)||m.buys!==m.closed_trades+m.open_positions||m.open_positions>15||!finite(m.fees_paid)||m.fees_paid<0||!(m.win_rate===null?m.closed_trades===0:finite(m.win_rate)&&m.closed_trades>0&&m.win_rate>=0&&m.win_rate<=1)||!(m.profit_factor===null||finite(m.profit_factor)&&m.profit_factor>=0)||!finite(r.benchmark_total_return)||r.benchmark_total_return<=-1)return false;
    return Array.isArray(r.monthly)&&r.monthly.length===months.size&&Array.from(months).every(([month,v],i)=>r.monthly[i].month===month&&near(r.monthly[i].return,v.end/v.start-1));
  }catch{return false;}
}
export async function readOosDateResult(id:string):Promise<OosDateResult|null>{
  try{
    const d=await readJobProjection(id);
    if(!d||d.job.parameters.strategy_id!=="netnet_v1"||!isOosDate(d.job.parameters))return null;
    const p=d.job.parameters;
    return validOosDateResult(d.result,p.start_date!,p.end_date!)?d.result:null;
  }catch{return null;}
}
