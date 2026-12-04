export const QUALITY_ID="quality_momentum_v0" as const;
export type QualityRow={ts_code:string;name:string;industry:string|null;price:number;score:number;roa_ytd:number;cashflow_assets_ytd:number;pb:number;book_yield:number;momentum60:number;amount20_yuan:number;report_date:string};
export type QualitySnapshot={schema:"quality-momentum-daily-v1";status:"research_preview";strategy:typeof QUALITY_ID;version:"0.2.0";trade_date:string;report_date:string;coverage:{eligible:number;market_ready:number;ready:number;rank_cutoff_count:number};rows:QualityRow[];financial_source:"postgresql_financial_reports"};
const finite=(n:unknown):n is number=>typeof n==="number"&&Number.isFinite(n);
const count=(n:unknown):n is number=>finite(n)&&Number.isSafeInteger(n)&&n>=0;
const day=(n:unknown):n is string=>typeof n==="string"&&/^\d{4}-\d{2}-\d{2}$/.test(n)&&Number.isFinite(Date.parse(n))&&new Date(n).toISOString().slice(0,10)===n;
export function validateQualitySnapshot(value:unknown):QualitySnapshot{
  const x=value as QualitySnapshot;
  if(!x||x.schema!=="quality-momentum-daily-v1"||x.status!=="research_preview"||x.strategy!==QUALITY_ID||x.version!=="0.2.0"||x.financial_source!=="postgresql_financial_reports"||!day(x.trade_date)||!day(x.report_date)||x.report_date>=x.trade_date||!x.coverage)throw Error("Invalid quality snapshot");
  const c=x.coverage;
  if(![c.eligible,c.market_ready,c.ready,c.rank_cutoff_count].every(count)||c.ready===0||c.ready>c.market_ready||c.market_ready>c.eligible||c.rank_cutoff_count!==Math.ceil(c.ready/5)||!Array.isArray(x.rows)||x.rows.length>c.rank_cutoff_count)throw Error("Invalid quality coverage");
  const seen=new Set<string>();
  for(const r of x.rows){
    if(!r||typeof r.ts_code!=="string"||!/^(?:(?:600|601|603|605)\d{3}\.SH|(?:000|001|002|003)\d{3}\.SZ)$/.test(r.ts_code)||seen.has(r.ts_code)||typeof r.name!=="string"||!r.name||(r.industry!==null&&typeof r.industry!=="string")||![r.price,r.score,r.roa_ytd,r.cashflow_assets_ytd,r.pb,r.book_yield,r.momentum60,r.amount20_yuan].every(finite)||r.price<=0||r.score<0||r.score>1||r.roa_ytd<=0||r.cashflow_assets_ytd<=0||r.pb<=0||r.book_yield<=0||r.momentum60<=0||r.amount20_yuan<50000000||r.report_date!==x.report_date)throw Error("Invalid quality candidate");
    seen.add(r.ts_code);
  }
  return x;
}
