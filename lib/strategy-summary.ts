export type SummaryStock = {ts_code:string;name:string;industry:string|null;price:number|null;market_cap_yuan:number|null;is_candidate:boolean};
export type SummaryGroup = {id:string;name:string;state:"ready"|"unpublished"|"error";rows:SummaryStock[]};
export type SummaryRow = SummaryStock & {hits:{id:string;name:string}[]};
export function combineStrategyResults(groups:SummaryGroup[],selected:string[]):SummaryRow[]{
  const included=new Set(selected);
  const byCode=new Map<string,SummaryRow>();
  for(const group of groups){
    if(group.state!=="ready"||!included.has(group.id))continue;
    for(const row of group.rows){
      if(!row.is_candidate)continue;
      let entry=byCode.get(row.ts_code);
      if(!entry){entry={...row,hits:[]};byCode.set(row.ts_code,entry);}
      if(!entry.hits.some(h=>h.id===group.id))entry.hits.push({id:group.id,name:group.name});
    }
  }
  return [...byCode.values()].sort((a,b)=>b.hits.length-a.hits.length||a.ts_code.localeCompare(b.ts_code));
}

export type SummaryMode="union"|"intersection"|"minimum";
export function filterStrategyResults(groups:SummaryGroup[],selected:string[],mode:SummaryMode,minimum=2){
  const active=groups.filter(g=>selected.includes(g.id));
  const ready=active.filter(g=>g.state==="ready");
  const threshold=mode==="union"?1:mode==="intersection"?active.length:Math.max(1,Math.trunc(minimum));
  // Never silently treat unpublished strategies as satisfied or shrink the intersection.
  const complete=mode==="union"||active.length===ready.length;
  const rows=complete&&threshold>0&&threshold<=ready.length?combineStrategyResults(groups,selected).filter(r=>r.hits.length>=threshold):[];
  return {rows,complete,threshold};
}

/** Only merge independently validated same-session research rows. Missing capitalization stays null. */
export function technicalSummaryGroup(id:import("./technical-screen").TechnicalId,name:string,
  snapshot:import("./technical-screen").TechnicalSnapshot|null,day:string|null):SummaryGroup {
  if(!snapshot)return {id,name,state:"error",rows:[]};
  if(snapshot.trade_date!==day)return {id,name,state:"unpublished",rows:[]};
  return {id,name,state:"ready",rows:snapshot.strategies[id].map(r=>({
    ts_code:r.ts_code,name:r.name,industry:r.industry,price:r.price,market_cap_yuan:null,is_candidate:true
  }))};
}
