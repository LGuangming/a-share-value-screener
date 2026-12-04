import type {TechnicalPublication} from "./technical-publication";
import type {QualityPublication} from "./quality-publication";
import type {TechnicalId,TechnicalRow} from "./technical-screen";

export type ScreenKey="price"|"ma20"|"ma50"|"score"|"prior_return"|"prior_rsi"|"prior_bias"|"amount20_yuan"|"roa_ytd"|"cashflow_assets_ytd"|"pb"|"momentum60";
export type ScreenRow=Pick<TechnicalRow,"ts_code"|"name"|"industry"|"price">&Partial<Record<ScreenKey,number|null>>;
export type ScreenData={trade_date:string;coverage:{eligible:number;observed_today:number;ready:number};rows:ScreenRow[];report_date?:string};
export type ScreenResult={data:ScreenData;error:null}|{data:null;error:string};
export type ScreenId=TechnicalId|"quality_momentum_v0";
export type PreloadedResults=Record<ScreenId,ScreenResult>;
export const unavailableResult:ScreenResult={data:null,error:"尚未取得当日有效筛选结果，请在结果发布后刷新。"};

function unavailable(publication:TechnicalPublication|QualityPublication|null,day:string|null):ScreenResult{
  if(publication?.state==="stale")return {data:null,error:"筛选结果尚未更新至 "+publication.market_date+"（上次结果："+publication.available_date+"）"};
  if(publication?.state==="ready")return {data:null,error:"策略结果日期与选股中心不一致（策略："+publication.snapshot.trade_date+"；选股中心："+(day??"未发布")+"）"};
  return unavailableResult;
}

/** Server readers already validate snapshots. Only transfer same-session rows.
 * A successful empty candidate set remains distinct from unavailable data.
 */
export function preloadStrategyResults(day:string|null,technical:TechnicalPublication|null,quality:QualityPublication|null):PreloadedResults{
  function tech(id:TechnicalId):ScreenResult{
    if(!day||technical?.state!=="ready"||technical.snapshot.trade_date!==day)return unavailable(technical,day);
    const x=technical.snapshot;
    return {data:{trade_date:x.trade_date,rows:x.strategies[id],coverage:{eligible:x.coverage.eligible,observed_today:x.coverage.observed_today,ready:x.coverage.ready[id]}},error:null};
  }
  let q:ScreenResult=unavailable(quality,day);
  if(day&&quality?.state==="ready"&&quality.snapshot.trade_date===day){
    const x=quality.snapshot;
    q={data:{trade_date:x.trade_date,report_date:x.report_date,rows:x.rows,coverage:{eligible:x.coverage.eligible,observed_today:x.coverage.market_ready,ready:x.coverage.ready}},error:null};
  }
  return {ma_trend_research_v0:tech("ma_trend_research_v0"),oversold_reversion_v0:tech("oversold_reversion_v0"),quality_momentum_v0:q};
}
