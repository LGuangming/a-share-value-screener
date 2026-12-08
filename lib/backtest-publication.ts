import "server-only";
import { constants } from "node:fs";
import { open, realpath } from "node:fs/promises";
import { join } from "node:path";

type Point={day:string;equity:number;cash:number;positions:number;drawdown:number};
type Trade={ts_code:string;entry_day:string;exit_day:string;shares:number;entry_price:number;exit_price:number;net_pnl:number;fees:number;held_sessions:number};
type Holding={ts_code:string;size:number;entry_day:string;entry_price:number};
export type ResearchResult={strategy_id:string;code_sha256:Record<string,string>;run_id:string;start:string;end:string;actual_first_day:string;actual_last_day:string;sessions:number;initial_cash:number;metrics:Record<string,number|null>;config:Record<string,unknown>;fee_periods:unknown;policy?:Record<string,unknown>;limitations:string[];source_summary_sha256:string;equity:Point[];monthly:{month:string;return:number|null}[];trades:Trade[];holdings:Holding[]};
const IDS=new Set(["ma_trend_research_v0","oversold_reversion_v0"]);
const FUNDAMENTAL_IDS=new Set(["netnet_v1","quality_momentum_v0"]);
const MAX=8*1024*1024;
const finite=(v:unknown):v is number=>typeof v==="number"&&Number.isFinite(v);
const day=(v:unknown):v is string=>typeof v==="string"&&/^\d{4}-\d{2}-\d{2}$/.test(v);
const hash=(v:unknown)=>typeof v==="string"&&/^[0-9a-f]{64}$/.test(v);
const code=(v:unknown)=>typeof v==="string"&&/^\d{6}\.(SH|SZ)$/.test(v);
const close=(a:unknown,b:number)=>finite(a)&&Math.abs(a-b)<=1e-7*Math.max(1,Math.abs(a),Math.abs(b));
function reconcile(x:ResearchResult):boolean{
  let peak=x.initial_cash,worst=0,previous=x.initial_cash;
  const months=new Map<string,{start:number;end:number}>();
  for(const p of x.equity){
    peak=Math.max(peak,p.equity);
    const drawdown=p.equity/peak-1;
    if(!close(p.drawdown,drawdown))return false;
    worst=Math.min(worst,drawdown);
    const month=p.day.slice(0,7),row=months.get(month);
    if(row)row.end=p.equity;else months.set(month,{start:previous,end:p.equity});
    previous=p.equity;
  }
  if(!close(x.metrics.total_return,previous/x.initial_cash-1)||!close(x.metrics.max_drawdown,worst))return false;
  if(previous>0?!close(x.metrics.annualized_return,(previous/x.initial_cash)**(252/x.sessions)-1):x.metrics.annualized_return!==null)return false;
  if(x.monthly.length!==months.size)return false;
  return [...months.entries()].every(([month,row],i)=>x.monthly[i].month===month&&(row.start>0?close(x.monthly[i].return,row.end/row.start-1):x.monthly[i].return===null));
}
export function validResearchResult(x:ResearchResult,id:string):boolean{
  return !!x&&x.strategy_id===id&&!!x.code_sha256&&Object.keys(x.code_sha256).length>0&&Object.values(x.code_sha256).every(hash)&&hash(x.run_id)&&hash(x.source_summary_sha256)
    &&day(x.start)&&day(x.end)&&day(x.actual_first_day)&&day(x.actual_last_day)&&x.start<=x.actual_first_day&&x.actual_last_day<=x.end
    &&Number.isInteger(x.sessions)&&x.sessions>=2&&x.sessions<=10000&&finite(x.initial_cash)&&x.initial_cash>0
    &&!!x.metrics&&["total_return","annualized_return","max_drawdown","economic_profit_factor","closed_trades","open_positions"].every(k=>Object.hasOwn(x.metrics,k))
    &&Object.values(x.metrics).every(v=>v===null||finite(v))
    &&Array.isArray(x.limitations)&&x.limitations.length>0&&x.limitations.every(v=>typeof v==="string")
    &&!!x.config&&typeof x.config==="object"&&!Array.isArray(x.config)
    &&Array.isArray(x.equity)&&x.equity.length===x.sessions&&x.equity.every((p,i)=>day(p.day)&&p.day>=x.start&&p.day<=x.end
      &&(!i||p.day>x.equity[i-1].day)&&finite(p.equity)&&p.equity>=0&&finite(p.cash)&&Number.isInteger(p.positions)&&p.positions>=0&&finite(p.drawdown)&&p.drawdown<=0&&p.drawdown>=-1)
    &&x.equity[0].day===x.actual_first_day&&x.equity[x.equity.length-1].day===x.actual_last_day
    &&Array.isArray(x.monthly)&&x.monthly.every((m,i)=>/^\d{4}-\d{2}$/.test(m.month)&&(!i||m.month>x.monthly[i-1].month)&&(m.return===null||finite(m.return)))
    &&Array.isArray(x.trades)&&x.trades.length===x.metrics.closed_trades&&x.trades.every(t=>code(t.ts_code)&&day(t.entry_day)&&day(t.exit_day)&&t.entry_day<=t.exit_day
      &&[t.shares,t.entry_price,t.exit_price,t.net_pnl,t.fees,t.held_sessions].every(finite))
    &&Array.isArray(x.holdings)&&x.holdings.length===x.metrics.open_positions&&x.holdings.every(h=>code(h.ts_code)&&day(h.entry_day)&&finite(h.size)&&finite(h.entry_price))&&reconcile(x);
}
export async function readResearchResult(id:string):Promise<{result:ResearchResult|null;unavailable:boolean}>{
  const fundamental=FUNDAMENTAL_IDS.has(id);
  if(!IDS.has(id)&&!fundamental)return {result:null,unavailable:false};
  if(process.env.ARCHIVE_STORAGE_DRIVER!=="local"||!process.env.ARCHIVE_LOCAL_ROOT)return {result:null,unavailable:false};
  try{
    const root=await realpath(process.env.ARCHIVE_LOCAL_ROOT);
    const path=join(root,"backtest-publication","v1",fundamental?id+".json":"results.json");
    if(await realpath(path)!==path)throw Error("Unsafe publication path");
    const f=await open(path,constants.O_RDONLY|constants.O_NOFOLLOW|constants.O_NONBLOCK);
    try{
      const stat=await f.stat();
      if(!stat.isFile()||stat.size<=0||stat.size>MAX)throw Error("Invalid publication size");
      const bytes=Buffer.alloc(stat.size+1);
      let read=0;
      while(read<bytes.length){
        const next=await f.read(bytes,read,bytes.length-read,read);
        if(!next.bytesRead)break;
        read+=next.bytesRead;
      }
      if(read!==stat.size)throw Error("Publication changed");
      const doc=JSON.parse(bytes.subarray(0,read).toString("utf8"));
      if(fundamental){
        if(doc.schema!=="ashare-fundamental-backtest-research-v1"||doc.formal_backtest_ready!==false||!validResearchResult(doc.result,id))throw Error("Invalid fundamental publication");
        return {result:doc.result as ResearchResult,unavailable:false};
      }
      if(doc.schema!=="ashare-backtest-research-v1"||doc.formal_backtest_ready!==false||!doc.results
        ||Object.keys(doc.results).length!==IDS.size||![...IDS].every(k=>validResearchResult(doc.results[k],k)))throw Error("Invalid publication");
      return {result:doc.results[id] as ResearchResult,unavailable:false};
    }finally{await f.close();}
  }catch(e){
    if((e as NodeJS.ErrnoException).code==="ENOENT")return {result:null,unavailable:false};
    return {result:null,unavailable:true};
  }
}
