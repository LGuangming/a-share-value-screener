import type {WorkspaceStock} from "./workspace-types";
import type {PreloadedResults} from "./strategy-screen-data";
type CandidateRow=Pick<WorkspaceStock,"ts_code"|"name"|"industry">;
type Group={id:string;name:string;error:string|null;rows:CandidateRow[]};
type NetNetResult={rows:(CandidateRow&{is_candidate:boolean})[];error:string|null};
export function comparisonCandidates(catalog:{id:string;name:string}[],directory:WorkspaceStock[],netnet:NetNetResult,preloaded:PreloadedResults){
  const groups:Group[]=catalog.map(s=>{
    if(s.id==="netnet_v1")return {...s,error:netnet.error,rows:netnet.error?[]:netnet.rows.filter(r=>r.is_candidate)};
    const result=preloaded[s.id as keyof PreloadedResults];
    return {...s,error:result?.error??(result?.data?null:"暂无已发布结果"),rows:result?.data?.rows??[]};
  });
  const stocks=new Map(directory.map(s=>[s.ts_code,{...s,hits:[] as {id:string;name:string}[]}]));
  for(const g of groups){
    if(g.error)continue;
    for(const r of g.rows){
      const stock=stocks.get(r.ts_code)??{ts_code:r.ts_code,name:r.name,industry:r.industry,hits:[]};
      if(!stock.hits.some(h=>h.id===g.id))stock.hits.push({id:g.id,name:g.name});
      stocks.set(r.ts_code,stock);
    }
  }
  return {stocks:[...stocks.values()],groups:groups.map(({id,name,error,rows})=>({id,name,error,count:error?null:new Set(rows.map(r=>r.ts_code)).size}))};
}
