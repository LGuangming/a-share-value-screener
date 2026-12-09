import "server-only";
import {readJobProjection} from "./backtest-parameter-queue";
import {validResearchResult,type ResearchResult} from "./backtest-publication";
export async function readParameterResult(id:string,strategy:string):Promise<ResearchResult|null>{
  try{
    const d=await readJobProjection(id);
    if(!d||d.job.parameters.strategy_id!==strategy)return null;
    const r=d.result as ResearchResult,p=d.job.parameters;
    if(!validResearchResult(r,strategy)||r.run_id!==d.job.run_id||(p.start_date&&p.end_date?(r.sessions<20||r.sessions>1338||r.start!==p.start_date||r.end!==p.end_date):r.sessions!==1338)||
       r.initial_cash!==p.initial_cash||r.config.initial_cash!==p.initial_cash||
       r.config.holding_sessions!==p.holding_sessions||r.config.max_positions!==p.max_positions||
       r.config.stop_loss_rate!==(p.stop_loss_percent===null?null:p.stop_loss_percent/100)||
       (r.policy?.exposure_cap??1)!==p.exposure_cap_percent/100||
       (r.policy?.min_reversal_signals??null)!==p.min_reversal_signals)return null;
    return r;
  }catch{return null;}
}
