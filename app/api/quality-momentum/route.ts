import {NextResponse} from "next/server";
import {qualityPublication} from "@/lib/quality-publication";
export const dynamic="force-dynamic";
export async function GET(){
  const result=await qualityPublication();
  const headers={"Cache-Control":"no-store"};
  if(result.state==="ready")return NextResponse.json(result.snapshot,{headers});
  if(result.state==="stale")return NextResponse.json({error:"质量动量尚未完成最新交易日计算",available_date:result.available_date,market_date:result.market_date},{status:503,headers});
  return NextResponse.json({error:"质量动量结果尚未发布或校验失败"},{status:503,headers});
}
