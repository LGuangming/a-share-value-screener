export const FIRST_MARKET_DAY="2020-01-01";
export type MarketPeriod={from:string;to:string};
export function validMarketDay(value:string){
  if(!/^\d{4}-\d{2}-\d{2}$/.test(value))return false;
  const t=Date.parse(value);
  return Number.isFinite(t)&&new Date(t).toISOString().slice(0,10)===value;
}
export function periodSource(from:string,to:string,maxDay:string){
  if(!validMarketDay(from)||!validMarketDay(to)||from<FIRST_MARKET_DAY||to>maxDay||from>to)return null;
  return from+":"+to;
}
export function sourcePeriod(source:string):MarketPeriod|null{
  const parts=source.split(":");
  if(parts.length!==2||!validMarketDay(parts[0])||!validMarketDay(parts[1])||parts[0]<FIRST_MARKET_DAY||parts[0]>parts[1])return null;
  return {from:parts[0],to:parts[1]};
}
export function yearsFor(source:string){
  const p=sourcePeriod(source);if(!p)return [];
  const first=Number(p.from.slice(0,4)),last=Number(p.to.slice(0,4));
  return Array.from({length:last-first+1},(_,i)=>first+i);
}
export function withinPeriod<T extends {day:string}>(rows:T[],source:string):T[]{
  const p=sourcePeriod(source);
  return p?rows.filter(r=>r.day>=p.from&&r.day<=p.to):rows;
}
