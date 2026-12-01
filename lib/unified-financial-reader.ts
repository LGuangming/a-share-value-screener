import "server-only";
import { readFile } from "node:fs/promises";
import { createHash } from "node:crypto";

// FIN24-A: internal read-only adapter. No production route or default-source switch.
const METRICS = ["ncav","book_value_per_share","debt_to_assets","current_ratio","quick_ratio","gross_margin_ytd",
  "revenue_ytd","revenue_quarter","revenue_ttm","parent_profit_ytd","parent_profit_quarter","parent_profit_ttm",
  "net_profit_ytd","net_profit_quarter","net_profit_ttm","operating_cashflow_ytd","operating_cashflow_quarter","operating_cashflow_ttm",
  "fcf_ytd","fcf_quarter","fcf_ttm","roe_ttm","roa_ttm","asset_turnover_ttm","revenue_yoy","parent_profit_yoy","cash_to_profit_ytd",
  "ebit_pbt_plus_interest_ytd"] as const;
const MARKET = ["close_cny","market_cap_cny","market_shares","provider_pb","provider_pe_ttm","parent_equity_cny",
  "pb_cap_to_reported_equity","pe_latest_ttm","cap_to_positive_ncav","fcf_yield"] as const;
const APIS = ["balancesheet","income","cashflow"] as const;
const SHA = /^[0-9a-f]{64}$/;
const CODE = /^(60[0135][0-9]{3}\.SH|00[0123][0-9]{3}\.SZ)$/;
type Metric = {value:number|null;status:string;unit:string|null};
type Statement = {status:string;group_id:string|null;candidate_date:string|null};
type Market = Record<typeof MARKET[number],number|null> & {
  date:string;status:string;has_price:boolean;has_daily_basic:boolean};
type Quality = {checks:number;outside_tolerance:number;within_tolerance:number;unavailable:number};
export type UnifiedFinancialRow = {
  code:string;period:string|null;company_type:string|null;selection_status:string;
  metrics:Record<typeof METRICS[number],Metric>;statements:Record<typeof APIS[number],Statement>;
  market:Market;quality:Quality;
};
export type UnifiedFinancialSnapshot = {
  schema:"fin24-financial-reader-v1";fin21_manifest_sha256:string;asof:string;market_date:string;
  formula_version:string;pit_certified:false;production_published:false;codes:number;rows:UnifiedFinancialRow[];
};
function requireValue(ok:unknown,message:string):asserts ok {
  if (!ok) throw Error("FIN24-A: "+message);
}
function obj(x:unknown):Record<string,unknown>{
  requireValue(x!==null && typeof x==="object" && !Array.isArray(x),"expected object");
  return x as Record<string,unknown>;
}
const text=(v:unknown):v is string=>typeof v==="string"&&v.length>0;
const nullableText=(v:unknown)=>v===null||typeof v==="string";
const numeric=(v:unknown)=>v===null||(typeof v==="number"&&Number.isFinite(v));
const count=(v:unknown):v is number=>typeof v==="number"&&Number.isSafeInteger(v)&&v>=0;
function date(v:unknown):v is string {
  if(typeof v!=="string"||!/^\d{4}-\d{2}-\d{2}$/.test(v))return false;
  const d=new Date(v+"T00:00:00Z");
  return Number.isFinite(d.getTime())&&d.toISOString().slice(0,10)===v;
}
function compactDate(v:unknown){
  return v===null || (typeof v==="string"&&/^\d{8}$/.test(v)&&date(v.slice(0,4)+"-"+v.slice(4,6)+"-"+v.slice(6)));
}
function keys(o:Record<string,unknown>,expected:readonly string[]){
  return Object.keys(o).length===expected.length&&expected.every(k=>Object.prototype.hasOwnProperty.call(o,k));
}
export function parseFinancialSnapshot(input:unknown,sourceSha:string,allowIndependentMarketDate=false):UnifiedFinancialSnapshot{
  const s=obj(input);
  requireValue(SHA.test(sourceSha)&&s.fin21_manifest_sha256===sourceSha,"source identity mismatch");
  requireValue(s.schema==="fin24-financial-reader-v1"&&s.pit_certified===false&&s.production_published===false,"unsupported snapshot state");
  requireValue(date(s.asof)&&date(s.market_date)&&(allowIndependentMarketDate||s.market_date<=s.asof)&&text(s.formula_version),"invalid snapshot dates/version");
  requireValue(count(s.codes)&&s.codes>0&&Array.isArray(s.rows)&&s.rows.length===s.codes,"code count mismatch");
  const seen=new Set<string>();
  for(const item of s.rows){
    const r=obj(item);
    requireValue(typeof r.code==="string"&&CODE.test(r.code)&&!seen.has(r.code),"invalid or duplicate code");
    seen.add(r.code);
    requireValue(compactDate(r.period)&&nullableText(r.company_type)&&text(r.selection_status),"invalid selection metadata");
    const metrics=obj(r.metrics);
    requireValue(keys(metrics,METRICS),"metric grid mismatch");
    for(const key of METRICS){
      const m=obj(metrics[key]);
      requireValue(text(m.status)&&numeric(m.value)&&nullableText(m.unit)&&((m.status==="ok")===(m.value!==null)),"invalid metric "+key);
    }
    const statements=obj(r.statements);
    requireValue(keys(statements,APIS),"statement grid mismatch");
    for(const api of APIS){
      const t=obj(statements[api]);
      requireValue(text(t.status)&&nullableText(t.group_id)&&compactDate(t.candidate_date),"invalid statement "+api);
    }
    const m=obj(r.market);
    requireValue(m.date===s.market_date&&text(m.status)&&typeof m.has_price==="boolean"&&typeof m.has_daily_basic==="boolean","market date/status mismatch");
    for(const k of MARKET)requireValue(numeric(m[k]),"invalid market "+k);
    const q=obj(r.quality);
    requireValue(count(q.checks)&&count(q.outside_tolerance)&&count(q.within_tolerance)&&count(q.unavailable)&&q.checks===q.outside_tolerance+q.within_tolerance+q.unavailable,"quality counts mismatch");
  }
  return input as UnifiedFinancialSnapshot;
}
export async function openUnifiedFinancialReader(file:string,fileSha:string,sourceSha:string){
  // Only caller-supplied trusted server configuration; never accept a path from HTTP.
  requireValue(SHA.test(fileSha),"invalid file approval");
  const bytes=await readFile(file);
  requireValue(createHash("sha256").update(bytes).digest("hex")===fileSha,"file hash mismatch");
  const snapshot=parseFinancialSnapshot(JSON.parse(bytes.toString("utf8")),sourceSha);
  const index=new Map(snapshot.rows.map(r=>[r.code,r]));
  const copy=<T>(x:T):T=>structuredClone(x);
  return {
    identity:{schema:snapshot.schema,asof:snapshot.asof,marketDate:snapshot.market_date,
      formulaVersion:snapshot.formula_version,sourceSha,codes:snapshot.codes,pitCertified:false as const},
    get(code:string):UnifiedFinancialRow|null {
      if(!CODE.test(code))return null;
      const row=index.get(code);
      return row?copy(row):null;
    },
    listCodes():string[]{return [...index.keys()];}
  };
}
