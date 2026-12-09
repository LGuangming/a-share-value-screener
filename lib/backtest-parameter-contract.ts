export const PARAMETER_ENGINE_REVISION="1ef512f0113f7e8e5cbbc72c0d2b077e827819ea";
export const PARAMETER_SCHEMA="ashare-backtest-parameter-v1";
export const PARAMETER_PROFILE="bt05_fixed_evidence_2020_2025";
export const FUNDAMENTAL_ENGINE_REVISION="13deb654fec8581f26d4fdf84cff0fd450656601";
export const NETNET_LONG_ENGINE_REVISION="15ea25de3b1daf6c08c0f5c67fb1d45f00eed9d6";
export const NETNET_LONG_PROFILE="netnet_long_horizon_2020_2025_v3";
export const FUNDAMENTAL_PROFILE="fundamental_fixed_evidence_2020_2025_v2";
export const STRATEGY_IDS=["ma_trend_research_v0","oversold_reversion_v0","netnet_v1","quality_momentum_v0"] as const;
export function isFundamentalStrategy(id:string){return id==="netnet_v1"||id==="quality_momentum_v0";}
export function engineIdentity(id:string,p?:{holding_sessions:number;max_positions:number}){if(id==="netnet_v1"&&p&&(p.holding_sessions>20||p.max_positions>10))return {profile:NETNET_LONG_PROFILE,engine_revision:NETNET_LONG_ENGINE_REVISION};return isFundamentalStrategy(id)?{profile:FUNDAMENTAL_PROFILE,engine_revision:FUNDAMENTAL_ENGINE_REVISION}:{profile:PARAMETER_PROFILE,engine_revision:PARAMETER_ENGINE_REVISION};}
export type ParameterRequest={
  strategy_id:typeof STRATEGY_IDS[number];initial_cash:number;holding_sessions:number;
  max_positions:number;exposure_cap_percent:number;stop_loss_percent:number|null;min_reversal_signals:number|null;
};
const FIELDS=["strategy_id","initial_cash","holding_sessions","max_positions","exposure_cap_percent","stop_loss_percent","min_reversal_signals"];
function integer(x:unknown,lo:number,hi:number):x is number{return typeof x==="number"&&Number.isInteger(x)&&x>=lo&&x<=hi;}
export function validateParameterRequest(input:unknown):ParameterRequest{
  if(!input||typeof input!=="object"||Array.isArray(input))throw Error("INVALID_PARAMETERS");
  const d=input as Record<string,unknown>;
  if(Object.keys(d).length!==FIELDS.length||!FIELDS.every(k=>Object.hasOwn(d,k)))throw Error("INVALID_FIELDS");
  if(!STRATEGY_IDS.includes(d.strategy_id as ParameterRequest["strategy_id"]))throw Error("UNSUPPORTED_STRATEGY");
  if(!integer(d.initial_cash,10000,10000000)||!integer(d.holding_sessions,5,d.strategy_id==="netnet_v1"?250:20)||!integer(d.max_positions,1,d.strategy_id==="netnet_v1"?20:10))throw Error("OUT_OF_RANGE");
  if(typeof d.exposure_cap_percent!=="number"||![20,40,60,80,100].includes(d.exposure_cap_percent))throw Error("INVALID_EXPOSURE");
  if(d.stop_loss_percent!==null&&!integer(d.stop_loss_percent,1,20))throw Error("INVALID_STOP");
  if(d.min_reversal_signals!==null&&(d.strategy_id!=="oversold_reversion_v0"||typeof d.min_reversal_signals!=="number"||![5,10,15,20].includes(d.min_reversal_signals)))throw Error("INVALID_DENSITY");
  return {strategy_id:d.strategy_id as ParameterRequest["strategy_id"],initial_cash:d.initial_cash,holding_sessions:d.holding_sessions,max_positions:d.max_positions,exposure_cap_percent:d.exposure_cap_percent,stop_loss_percent:d.stop_loss_percent as number|null,min_reversal_signals:d.min_reversal_signals as number|null};
}
export function workerArguments(p:ParameterRequest):string[]{
  return ["run",p.strategy_id,String(p.initial_cash),String(p.holding_sessions),String(p.max_positions),String(p.exposure_cap_percent),p.stop_loss_percent===null?"none":String(p.stop_loss_percent),p.min_reversal_signals===null?"none":String(p.min_reversal_signals)];
}
