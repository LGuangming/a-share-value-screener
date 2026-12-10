import {NextRequest,NextResponse} from "next/server";
import {accessConfig,validSession,COOKIE_NAME,PRIVATE_HEADERS,sameOriginPost} from "@/lib/site-access";
import {getJob,listJobs,submitJob,queueEnabled,QueueError} from "@/lib/backtest-parameter-queue";
import {validateParameterRequest} from "@/lib/backtest-parameter-contract";
export const dynamic="force-dynamic";
export const runtime="nodejs";
const reply=(body:unknown,status=200)=>NextResponse.json(body,{status,headers:PRIVATE_HEADERS});
function authed(req:NextRequest){return validSession(req.cookies.get(COOKIE_NAME)?.value,accessConfig());}
async function bounded(req:NextRequest){
  if(!req.body||req.headers.get("content-type")?.split(";")[0].trim().toLowerCase()!=="application/json")throw Error("INVALID_BODY");
  const len=req.headers.get("content-length");
  if(len!==null&&(!/^\d+$/.test(len)||Number(len)>4096))throw Error("INVALID_BODY");
  const reader=req.body.getReader();let size=0;const chunks:Uint8Array[]=[];
  try{while(true){const {done,value}=await reader.read();if(done)break;size+=value.byteLength;if(size>4096){await reader.cancel();throw Error("INVALID_BODY");}chunks.push(value);}}
  finally{reader.releaseLock();}
  return JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(Buffer.concat(chunks)));
}
function queueFailure(e:unknown){
  if(e instanceof QueueError){
    if(["QUEUE_BUSY","QUEUE_FULL","QUEUE_HISTORY_FULL"].includes(e.code))return reply({error:e.code},429);
    if(e.code==="OOS_QUEUE_DISABLED")return reply({error:e.code},503);
    if(e.code==="INVALID_JOB_ID")return reply({error:e.code},400);
  }
  return reply({error:"QUEUE_UNAVAILABLE"},503);
}
export async function POST(req:NextRequest){
  if(!authed(req))return reply({error:"UNAUTHORIZED"},401);
  if(!sameOriginPost(req))return reply({error:"INVALID_ORIGIN"},403);
  if(!queueEnabled())return reply({error:"QUEUE_DISABLED"},503);
  let params;
  try{params=validateParameterRequest(await bounded(req));}catch{return reply({error:"INVALID_PARAMETERS"},400);}
  try{return reply(await submitJob(params),202);}catch(e){return queueFailure(e);}
}
export async function GET(req:NextRequest){
  if(!authed(req))return reply({error:"UNAUTHORIZED"},401);
  if(!queueEnabled())return reply({error:"QUEUE_DISABLED"},503);
  const id=req.nextUrl.searchParams.get("job_id");
  if(!id){try{return reply({jobs:await listJobs()});}catch(e){return queueFailure(e);}}
  try{const job=await getJob(id);return job?reply(job):reply({error:"NOT_FOUND"},404);}catch(e){return queueFailure(e);}
}
