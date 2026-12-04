import {NextResponse} from "next/server";
import {storage,requiredObject} from "@/lib/archive-storage";
import {RAW_PREFIX} from "@/lib/archive-paths";
import {connection} from "@/lib/db";
import {validateTechnicalSnapshot} from "@/lib/technical-screen";
export const dynamic="force-dynamic";

export async function GET(){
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
      if(snapshot.trade_date!==latest)return NextResponse.json({
        error:"技术策略尚未完成最新交易日计算",available_date:snapshot.trade_date,market_date:latest
      },{status:503,headers:{"Cache-Control":"no-store"}});
      return NextResponse.json(snapshot,{headers:{"Cache-Control":"no-store"}});
    }finally{s.close();}
  }catch{
    return NextResponse.json({error:"技术策略结果尚未发布或数据校验失败"},{status:503,headers:{"Cache-Control":"no-store"}});
  }
}
