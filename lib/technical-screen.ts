export const TECHNICAL_IDS = ["ma_trend_research_v0","oversold_reversion_v0"] as const;
export type TechnicalId = typeof TECHNICAL_IDS[number];
export function isTechnicalId(id:string):id is TechnicalId {
  return TECHNICAL_IDS.some(x=>x===id);
}
export type TechnicalRow = {
  ts_code:string; name:string; industry:string|null; price:number; score:number;
  ma20:number|null; ma50:number|null; rsi14:number|null; prior_return:number|null;
  prior_rsi:number|null; prior_bias:number|null; amount20_yuan:number|null;
};
export type TechnicalSnapshot = {
  schema:"technical-daily-screen-v1"; status:"research_preview"; trade_date:string;
  window_start:string; sessions:120;
  coverage:{eligible:number; observed_today:number; ready:Record<TechnicalId,number>};
  strategies:Record<TechnicalId,TechnicalRow[]>;
};
const finite=(x:unknown):x is number=>typeof x==="number"&&Number.isFinite(x);
const natural=(x:unknown):x is number=>finite(x)&&Number.isSafeInteger(x)&&x>=0;
const day=(x:unknown):x is string=>typeof x==="string"&&/^\d{4}-\d{2}-\d{2}$/.test(x)&&
  Number.isFinite(Date.parse(x))&&new Date(x).toISOString().slice(0,10)===x;
export function validateTechnicalSnapshot(value:unknown):TechnicalSnapshot{
  const x=value as TechnicalSnapshot;
  if(!x||x.schema!=="technical-daily-screen-v1"||x.status!=="research_preview"||
    !day(x.trade_date)||!day(x.window_start)||x.window_start>=x.trade_date||x.sessions!==120||
    !x.coverage||!natural(x.coverage.eligible)||x.coverage.eligible===0||
    !natural(x.coverage.observed_today)||x.coverage.observed_today>x.coverage.eligible||
    !x.coverage.ready||!x.strategies)throw Error("Invalid technical snapshot");
  for(const id of TECHNICAL_IDS){
    const ready=x.coverage.ready[id],rows=x.strategies[id];
    if(!natural(ready)||ready===0||ready>x.coverage.observed_today||
      !Array.isArray(rows)||rows.length>ready)throw Error("Invalid technical coverage");
    const seen=new Set<string>();
    for(const r of rows){
      if(!r||typeof r.ts_code!=="string"||
        !/^(?:(?:600|601|603|605)\d{3}\.SH|(?:000|001|002|003)\d{3}\.SZ)$/.test(r.ts_code)||
        seen.has(r.ts_code)||typeof r.name!=="string"||!r.name||
        (r.industry!==null&&typeof r.industry!=="string")||!finite(r.price)||r.price<=0||
        !finite(r.score)||r.score<0||!finite(r.amount20_yuan)||r.amount20_yuan<50000000||
        [r.ma20,r.ma50,r.rsi14,r.prior_return,r.prior_rsi,r.prior_bias].some(v=>v!==null&&!finite(v)))
        throw Error("Invalid technical candidate");
      if(id===TECHNICAL_IDS[0]&&(!finite(r.ma20)||!finite(r.ma50)||r.ma20<=r.ma50||r.price<=r.ma20))
        throw Error("Invalid trend candidate");
      if(id===TECHNICAL_IDS[1]&&(!finite(r.prior_return)||r.prior_return>-.1||
        !finite(r.prior_rsi)||r.prior_rsi>=30||!finite(r.prior_bias)||r.prior_bias>=-.08))
        throw Error("Invalid reversal candidate");
      seen.add(r.ts_code);
    }
  }
  return x;
}
