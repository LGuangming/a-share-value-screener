import {storage,requiredObject} from "./archive-storage";
import {RAW_PREFIX} from "./archive-paths";
import {connection} from "./db";
import {validateQualitySnapshot,type QualitySnapshot} from "./quality-momentum";
export type QualityPublication={state:"ready";snapshot:QualitySnapshot}|{state:"stale";available_date:string;market_date:string}|{state:"error"};
export async function qualityPublication():Promise<QualityPublication>{
  try{
    const db=connection();if(!db)throw Error("No database");
    const rows=await db`SELECT trade_date FROM job_runs WHERE job_type='market_refresh' AND status='success' ORDER BY trade_date DESC,finished_at DESC LIMIT 1`;
    const raw=rows[0]?.trade_date;
    const latest=raw instanceof Date?raw.toISOString().slice(0,10):String(raw??"").slice(0,10);
    const s=storage();
    try{
      const bytes=await requiredObject(s,RAW_PREFIX+"/_research/quality-momentum-daily/latest.json",4*1024*1024,10000);
      const snapshot=validateQualitySnapshot(JSON.parse(new TextDecoder().decode(bytes)));
      if(snapshot.trade_date!==latest)return {state:"stale",available_date:snapshot.trade_date,market_date:latest};
      return {state:"ready",snapshot};
    }finally{s.close();}
  }catch{return {state:"error"};}
}
