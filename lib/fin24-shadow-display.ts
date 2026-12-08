import {fixed,moneyCny,pct} from "./format";
import type {ShadowDetail,ShadowScreen} from "./fin24-shadow-types";
export const shadowStateLabel={disabled:"",unavailable:"标准化数据暂不可用",not_covered:"暂无该证券的标准化财务数据",date_mismatch:"标准化行情日期与筛选日期不同"} as const;
export function compactPeriod(s:string|null){return s?s.slice(0,4)+"-"+s.slice(4,6)+"-"+s.slice(6):"—";}
export function shadowFacts(d:ShadowDetail):[string,string][]{
  if(d.state!=="ready")return [];
  const m=d.row.metrics,v=d.row.market;
  return [
    ["财务报告期",compactPeriod(d.row.period)],["财务截止日",d.identity.asof],["行情日期",d.identity.marketDate],
    ["营业收入（累计）",moneyCny(m.revenue_ytd.value)],["归母净利润（累计）",moneyCny(m.parent_profit_ytd.value)],
    ["合并净利润（累计）",moneyCny(m.net_profit_ytd.value)],["经营现金流（累计）",moneyCny(m.operating_cashflow_ytd.value)],
    ["归母净利润（TTM）",moneyCny(m.parent_profit_ttm.value)],["资产负债率",pct(m.debt_to_assets.value,1)],
    ["ROE（TTM）",pct(m.roe_ttm.value,1)],["NCAV",moneyCny(m.ncav.value)],
    ["总市值",moneyCny(v.market_cap_cny)],["供应商 PB",fixed(v.provider_pb)],
    ["供应商 PE（TTM）",fixed(v.provider_pe_ttm)],["独立计算 PE（TTM）",fixed(v.pe_latest_ttm)],
  ];
}
// Comparisons must use a single immutable snapshot; never mix concurrent pointer versions.
export function coherentShadowDetails(details:(ShadowDetail|undefined)[]):boolean{
  const ids=new Set(details.flatMap(d=>d?.state==="ready"?[d.identity.snapshotId]:[]));
  return ids.size<=1;
}
export function screenFacts(s:ShadowScreen){return s.state==="ready"?s.rows:[];}
