import {storage,requiredObject} from "./archive-storage";
import {RAW_PREFIX} from "./archive-paths";
import {connection} from "./db";
import {validateTechnicalSnapshot,type TechnicalSnapshot} from "./technical-screen";
export type TechnicalPublication =
  | {state:"ready";snapshot:TechnicalSnapshot}
  | {state:"stale";available_date:string;market_date:string}
  | {state:"error"};
/** Shared server-side reader. Validate coverage and latest market day before showing any results. */
export async function technicalPublication():Promise<TechnicalPublication>{
  try{
    const db=connection();
    if(!db)throw Error("No database");
    const rows=await db`SELECT trade_date FROM job_runs WHERE job_type='market_refresh'
      AND status='success' ORDER BY trade_date DESC,finished_at DESC LIMIT 1`;
    const rawDay=rows[0]?.trade_date;
    const latest=rawDay instanceof Date?rawDay.toISOString().slice(0,10):String(rawDay??"").slice(0,10);
    const s=storage();
    try{
      const bytes=await requiredObject(s,RAW_PREFIX+"/_research/technical-daily/latest.json",4*1024*1024,10000);
      const snapshot=validateTechnicalSnapshot(JSON.parse(new TextDecoder().decode(bytes)));
      if(snapshot.trade_date!==latest)return {state:"stale",available_date:snapshot.trade_date,market_date:latest};
      return {state:"ready",snapshot};
    }finally{s.close();}
  }catch{return {state:"error"};}
}
