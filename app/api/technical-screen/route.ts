import {NextResponse} from "next/server";
import {technicalPublication} from "@/lib/technical-publication";
export const dynamic="force-dynamic";
export async function GET(){
  const result=await technicalPublication();
  const headers={"Cache-Control":"no-store"};
  if(result.state==="ready")return NextResponse.json(result.snapshot,{headers});
  if(result.state==="stale")return NextResponse.json({
    error:"技术策略尚未完成最新交易日计算",available_date:result.available_date,market_date:result.market_date
  },{status:503,headers});
  return NextResponse.json({error:"技术策略结果尚未发布或数据校验失败"},{status:503,headers});
}
