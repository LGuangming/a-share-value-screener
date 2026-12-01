import "server-only";
import {Pool,types} from "pg";
import {parseFinancialSnapshot} from "./unified-financial-reader";
import type {ShadowDetail,ShadowIdentity,ShadowRow,ShadowScreen,ShadowScreenRow} from "./fin24-shadow-types";
const SHA=/^[0-9a-f]{64}$/;
const CODE=/^(60[0135][0-9]{3}\.SH|00[0123][0-9]{3}\.SZ)$/;
type RecordRow=Record<string,unknown>;
type Query=(sql:string,values:unknown[])=>Promise<RecordRow[]>;
type ReadMode="shadow"|"standardized";
export function resolveShadowMode(value:string|undefined):"legacy"|ReadMode{
  if(value===undefined||value===""||value==="legacy")return "legacy";
  if(value==="shadow"||value==="standardized")return value;
  throw Error("Invalid FIN24_READ_MODE");
}
let pool:Pool|null=null;
function reader():Query{
  const url=process.env.FIN24_READ_URL;
  if(!url)throw Error("Dedicated FIN24 reader not configured");
  if(!pool){
    pool=new Pool({connectionString:url,max:3,connectionTimeoutMillis:3000,
      idleTimeoutMillis:30000,statement_timeout:5000,
      options:"-c default_transaction_read_only=on -c TimeZone=UTC",
      types:{getTypeParser:(oid,format)=>oid===1082&&format!=="binary"?(x:string)=>x:
        format==="binary"?types.getTypeParser(oid,"binary"):types.getTypeParser(oid,"text")}});
    pool.on("error",()=>console.error("FIN24 shadow reader idle connection failed"));
  }
  const p=pool;
  return async(sql,values)=>(await p.query(sql,values)).rows;
}
function need(condition:unknown,message:string):asserts condition {
  if(!condition)throw Error("FIN24 shadow: "+message);
}
const iso=(x:unknown):x is string=>{
  if(typeof x!=="string"||!/^\d{4}-\d{2}-\d{2}$/.test(x))return false;
  const d=new Date(x+"T00:00:00Z");
  return Number.isFinite(d.getTime())&&d.toISOString().slice(0,10)===x;
};
function identity(r:RecordRow,mode:ReadMode):ShadowIdentity{
  need(typeof r.snapshot_id==="string"&&SHA.test(r.snapshot_id)&&typeof r.source_sha==="string"&&SHA.test(r.source_sha),"invalid identity");
  need(iso(r.asof)&&iso(r.market_date)&&(mode==="standardized"||r.market_date<=r.asof)&&typeof r.formula_version==="string"&&r.formula_version.length>0,"invalid dates/version");
  return {snapshotId:r.snapshot_id,sourceSha:r.source_sha,asof:r.asof,marketDate:r.market_date,formulaVersion:r.formula_version,...(mode==="standardized"?{displayMode:"standardized" as const}:{})};
}
function parseRow(r:RecordRow,id:ShadowIdentity):ShadowRow{
  need(r.payload!==null&&typeof r.payload==="object"&&!Array.isArray(r.payload),"invalid payload");
  const row=r.payload as ShadowRow;
  need(row.code===r.code,"code mismatch");
  parseFinancialSnapshot({schema:"fin24-financial-reader-v1",fin21_manifest_sha256:id.sourceSha,
    asof:id.asof,market_date:id.marketDate,formula_version:id.formulaVersion,
    pit_certified:false,production_published:false,codes:1,rows:[row]},id.sourceSha,id.displayMode==="standardized");
  const s=row.security;
  need(s&&s.listing_certified===false&&["both_codes","fin21_only_code"].includes(s.scope)&&
    typeof s.listing_hint==="string"&&Array.isArray(s.stock_basic_version_ids)&&
    s.stock_basic_version_ids.every(n=>Number.isSafeInteger(n)&&n>=0),"invalid security evidence");
  need((s.list_date===null||iso(s.list_date))&&(s.delist_date===null||iso(s.delist_date))&&
    (s.list_status===null||typeof s.list_status==="string"),"invalid security dates/status");
  return row;
}
// One SQL statement, one MVCC snapshot. Never read an unpinned second pointer.
export async function readShadowDetail(query:Query,code:string,mode:ReadMode="shadow"):Promise<ShadowDetail>{
  if(!CODE.test(code))return {state:"not_covered"};
  const rows=await query(`SELECT snapshot_id,source_sha,asof,market_date,formula_version,code,payload
    FROM ${mode==="standardized"?"fin24_display.display_rows":"fin24_research.shadow_rows"} WHERE code=$1`,[code]);
  if(!rows.length)return {state:"not_covered"};
  need(rows.length===1&&rows[0].code===code,"duplicate or wrong code");
  const id=identity(rows[0],mode);
  return {state:"ready",identity:id,row:parseRow(rows[0],id)};
}
const number=(v:unknown):number|null=>{
  need(v===null||(typeof v==="number"&&Number.isFinite(v)),"invalid numeric projection");return v as number|null;
};
const metricStatus=(v:unknown,n:number|null):string=>{
  need(typeof v==="string"&&v.length>0&&((v==="ok")===(n!==null)),"invalid metric projection status/value");return v;
};
export async function readShadowScreen(query:Query,day:string,mode:ReadMode="shadow"):Promise<ShadowScreen>{
  if(!iso(day))return {state:"date_mismatch"};
  const rows=await query(`SELECT snapshot_id,source_sha,asof,market_date,formula_version,code,
    jsonb_build_object('price',payload->'market'->'close_cny','pb',payload->'market'->'provider_pb',
    'providerPe',payload->'market'->'provider_pe_ttm','independentPe',payload->'market'->'pe_latest_ttm',
    'ncav',payload->'metrics'->'ncav'->'value','ncavStatus',payload->'metrics'->'ncav'->'status',
    'parentProfitTtm',payload->'metrics'->'parent_profit_ttm'->'value',
    'profitStatus',payload->'metrics'->'parent_profit_ttm'->'status','period',payload->'period') AS projection
    FROM ${mode==="standardized"?"fin24_display.display_current_listed":"fin24_research.shadow_current_listed"} ORDER BY code`,[]);
  if(!rows.length)return {state:"not_covered"};
  const id=identity(rows[0],mode);if(id.marketDate!==day)return {state:"date_mismatch"};
  const seen=new Set<string>();const result:ShadowScreenRow[]=[];
  for(const r of rows){
    const other=identity(r,mode);
    need(JSON.stringify(other)===JSON.stringify(id),"mixed snapshots");
    need(typeof r.code==="string"&&CODE.test(r.code)&&!seen.has(r.code),"invalid or duplicate code");
    seen.add(r.code);
    need(r.projection!==null&&typeof r.projection==="object","invalid projection");
    const p=r.projection as RecordRow;
    const ncav=number(p.ncav),profit=number(p.parentProfitTtm);
    need(p.period===null||(typeof p.period==="string"&&/^\d{8}$/.test(p.period)&&iso(p.period.slice(0,4)+"-"+p.period.slice(4,6)+"-"+p.period.slice(6))),"invalid period");
    result.push({code:r.code,price:number(p.price),pb:number(p.pb),providerPe:number(p.providerPe),
      independentPe:number(p.independentPe),ncav,ncavStatus:metricStatus(p.ncavStatus,ncav),
      parentProfitTtm:profit,profitStatus:metricStatus(p.profitStatus,profit),period:p.period as string|null});
  }
  return {state:"ready",identity:id,rows:result};
}
export async function shadowDetail(code:string):Promise<ShadowDetail>{
  try{
    const mode=resolveShadowMode(process.env.FIN24_READ_MODE);
    if(mode==="legacy")return {state:"disabled"};
    return await readShadowDetail(reader(),code,mode);
  }catch{console.error("FIN24 shadow detail unavailable");return {state:"unavailable"};}
}
export async function shadowScreen(day:string):Promise<ShadowScreen>{
  try{
    const mode=resolveShadowMode(process.env.FIN24_READ_MODE);
    if(mode==="legacy")return {state:"disabled"};
    return await readShadowScreen(reader(),day,mode);
  }catch{console.error("FIN24 shadow screen unavailable");return {state:"unavailable"};}
}
