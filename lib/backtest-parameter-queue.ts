import "server-only";
import {createHash} from "node:crypto";
import {constants} from "node:fs";
import {open,realpath,readdir,mkdir,rmdir,link,unlink} from "node:fs/promises";
import {join,isAbsolute} from "node:path";
import {engineIdentity,isFundamentalStrategy,isOosDate,NETNET_OOS_ENGINE_REVISION,PARAMETER_SCHEMA,validateParameterRequest,workerArguments,type ParameterRequest} from "./backtest-parameter-contract";
const MAX_REQUEST=4096,MAX_HISTORY=100,MAX_PENDING=2;
const ID=/^[a-f0-9]{64}$/;
export type RequestRecord={schema:string;profile:string;engine_revision:string;job_id:string;parameters:ParameterRequest;args:string[];submitted_at:string;formal_backtest_ready:false};
export type JobStatus={job_id:string;state:"queued"|"running"|"completed"|"failed"|"interrupted";run_id?:string;error_code?:string};
export class QueueError extends Error{constructor(public code:string){super(code);}}
function fail(code:string):never{throw new QueueError(code);}
export function queueEnabled():boolean{return process.env.BACKTEST_PARAMETER_QUEUE_ENABLED==="1"&&!!process.env.BACKTEST_PARAMETER_QUEUE_ROOT;}
export function fundamentalQueueEnabled(){return queueEnabled()&&process.env.BACKTEST_FUNDAMENTAL_QUEUE_ENABLED==="1";}
// Read-only results mount; installed worker readiness is fail-closed.
export async function oosQueueEnabled():Promise<boolean>{
  if(!fundamentalQueueEnabled())return false;
  try{
    const root=process.env.BACKTEST_PARAMETER_QUEUE_ROOT!;
    const results=join(root,"results");
    if(!isAbsolute(root)||await realpath(results)!==results)return false;
    const marker=await readBounded(join(results,"oos-v5-ready.json"));
    return marker.schema==="ashare-oos-worker-ready-v1"&&marker.engine_revision===NETNET_OOS_ENGINE_REVISION;
  }catch{return false;}
}
async function dirs(){
  if(!queueEnabled())fail("QUEUE_DISABLED");
  const root=process.env.BACKTEST_PARAMETER_QUEUE_ROOT!;
  if(!isAbsolute(root)||await realpath(root)!==root)fail("QUEUE_UNAVAILABLE");
  const requests=join(root,"requests"),statuses=join(root,"statuses");
  for(const p of [requests,statuses])if(await realpath(p)!==p)fail("QUEUE_UNAVAILABLE");
  return {requests,statuses};
}
function jobId(p:ParameterRequest){return createHash("sha256").update(JSON.stringify([PARAMETER_SCHEMA,engineIdentity(p.strategy_id,p).profile,engineIdentity(p.strategy_id,p).engine_revision,p])).digest("hex");}
async function readBounded(path:string,max=MAX_REQUEST){
  if(await realpath(path)!==path)fail("QUEUE_INVALID_RECORD");
  const f=await open(path,constants.O_RDONLY|constants.O_NOFOLLOW|constants.O_NONBLOCK);
  try{
    const stat=await f.stat();
    if(!stat.isFile()||stat.size<1||stat.size>max)fail("QUEUE_INVALID_RECORD");
    const b=Buffer.alloc(stat.size+1);let offset=0;
    while(offset<b.length){const {bytesRead}=await f.read(b,offset,b.length-offset,offset);if(!bytesRead)break;offset+=bytesRead;}
    if(offset!==stat.size||offset>max)fail("QUEUE_INVALID_RECORD");
    return JSON.parse(b.subarray(0,offset).toString("utf8"));
  }finally{await f.close();}
}
function missing(e:unknown){return (e as NodeJS.ErrnoException)?.code==="ENOENT";}
async function requestAt(requests:string,id:string):Promise<RequestRecord|null>{
  try{
    const d=await readBounded(join(requests,id+".json"));
    const p=validateParameterRequest(d.parameters);
    if(typeof d.submitted_at!=="string"||!Number.isFinite(Date.parse(d.submitted_at)))fail("QUEUE_INVALID_RECORD");
    if(d.schema!==PARAMETER_SCHEMA||d.profile!==engineIdentity(p.strategy_id,p).profile||d.engine_revision!==engineIdentity(p.strategy_id,p).engine_revision||d.job_id!==id||d.formal_backtest_ready!==false||jobId(p)!==id||JSON.stringify(d.args)!==JSON.stringify(workerArguments(p)))fail("QUEUE_INVALID_RECORD");
    return {...d,parameters:p} as RequestRecord;
  }catch(e){if(missing(e))return null;throw e;}
}
async function statusAt(statuses:string,id:string):Promise<JobStatus>{
  try{
    const s=await readBounded(join(statuses,id+".json"));
    if(s.job_id!==id||!["running","completed","failed","interrupted"].includes(s.state)||s.formal_backtest_ready!==false)fail("QUEUE_INVALID_RECORD");
    if(s.state==="completed"&&!ID.test(s.run_id??""))fail("QUEUE_INVALID_RECORD");
    if(s.error_code!==undefined&&(typeof s.error_code!=="string"||!/^[A-Z0-9_]{1,80}$/.test(s.error_code)))fail("QUEUE_INVALID_RECORD");
    return {job_id:id,state:s.state,...(s.state==="completed"?{run_id:s.run_id}:{}),...(s.error_code?{error_code:s.error_code}:{})};
  }catch(e){if(missing(e))return {job_id:id,state:"queued"};throw e;}
}
export async function getJob(id:string){
  if(!ID.test(id))fail("INVALID_JOB_ID");
  const {requests,statuses}=await dirs();
  const req=await requestAt(requests,id);
  if(!req)return null;
  return {...await statusAt(statuses,id),parameters:req.parameters,submitted_at:req.submitted_at,formal_backtest_ready:false};
}
export async function submitJob(input:unknown){
  const p=validateParameterRequest(input),id=jobId(p),{requests,statuses}=await dirs();
  if(isFundamentalStrategy(p.strategy_id)&&!fundamentalQueueEnabled())fail("QUEUE_DISABLED");
  if(isOosDate(p)&&!await oosQueueEnabled())fail("OOS_QUEUE_DISABLED");
  const guard=join(requests,".admission-lock");
  try{await mkdir(guard,{mode:0o700});}catch(e){if((e as NodeJS.ErrnoException).code==="EEXIST")fail("QUEUE_BUSY");throw e;}
  try{
    if(await requestAt(requests,id))return {...await statusAt(statuses,id),reused:true};
    const names=(await readdir(requests)).filter(n=>/^[a-f0-9]{64}\.json$/.test(n));
    if(names.length>=MAX_HISTORY)fail("QUEUE_HISTORY_FULL");
    let active=0;
    for(const n of names){
      const s=await statusAt(statuses,n.slice(0,-5));
      if(s.state==="queued"||s.state==="running")active++;
    }
    if(active>=MAX_PENDING)fail("QUEUE_FULL");
    const rec:RequestRecord={schema:PARAMETER_SCHEMA,...engineIdentity(p.strategy_id,p),job_id:id,parameters:p,args:workerArguments(p),submitted_at:new Date().toISOString(),formal_backtest_ready:false};
    const temp=join(guard,"request.json"),target=join(requests,id+".json");
    const f=await open(temp,constants.O_WRONLY|constants.O_CREAT|constants.O_EXCL|constants.O_NOFOLLOW,0o640);
    try{await f.writeFile(JSON.stringify(rec)+"\n");await f.sync();}finally{await f.close();}
    try{await link(temp,target);}finally{await unlink(temp);}
    return {job_id:id,state:"queued" as const,reused:false};
  }finally{await rmdir(guard);}
}

export async function listJobs(){
  const {requests,statuses}=await dirs();
  const names=(await readdir(requests)).filter(n=>/^[a-f0-9]{64}\.json$/.test(n));
  if(names.length>MAX_HISTORY)fail("QUEUE_HISTORY_FULL");
  const jobs=[];
  for(const n of names){
    const id=n.slice(0,-5),req=await requestAt(requests,id);
    if(req)jobs.push({...await statusAt(statuses,id),parameters:req.parameters,submitted_at:req.submitted_at,formal_backtest_ready:false});
  }
  return jobs.sort((a,b)=>b.submitted_at.localeCompare(a.submitted_at));
}
export async function readJobProjection(id:string){
  if(!ID.test(id))fail("INVALID_JOB_ID");
  const job=await getJob(id);
  if(!job||job.state!=="completed")return null;
  const root=process.env.BACKTEST_PARAMETER_QUEUE_ROOT!,results=join(root,"results");
  if(await realpath(results)!==results)fail("QUEUE_UNAVAILABLE");
  const doc=await readBounded(join(results,id+".json"),8*1024*1024);
  if(doc.schema!=="ashare-backtest-job-result-v1"||doc.job_id!==id||doc.run_id!==job.run_id||doc.formal_backtest_ready!==false)fail("QUEUE_INVALID_RECORD");
  return {job,result:doc.result};
}
