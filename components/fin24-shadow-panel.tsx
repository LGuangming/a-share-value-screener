import type {ShadowDetail,ShadowScreen} from "@/lib/fin24-shadow-types";
import {shadowFacts,shadowStateLabel,compactPeriod} from "@/lib/fin24-shadow-display";
import {fixed,moneyCny} from "@/lib/format";
import Link from "next/link";

export function ShadowFinancialPanel({detail,compact=false}:{detail:ShadowDetail;compact?:boolean}){
  if(detail.state==="disabled")return null;
  if(detail.state!=="ready")return <p className="note" role="status">{shadowStateLabel[detail.state]}</p>;
  const facts=shadowFacts(detail);
  const content=<><h3>标准化财务{detail.identity.displayMode!=="standardized"?" · 影子数据":""}</h3><p className="note">财务截止日 {detail.identity.asof} · 行情日期 {detail.identity.marketDate} · {detail.identity.snapshotId.slice(0,12)}</p>
    <dl className={compact?"workspace-dl":"detail-list"}>{facts.map(([k,v])=><div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
    {!compact&&<details><summary>指标及报表状态</summary>
      <div className="table-scroll"><table className="results-table compact"><thead><tr><th>指标</th><th>数值</th><th>单位</th><th>状态</th></tr></thead><tbody>
        {Object.entries(detail.row.metrics).map(([key,m])=><tr key={key}><td>{key}</td><td>{m.value??"—"}</td><td>{m.unit??"—"}</td><td>{m.status}</td></tr>)}
      </tbody></table></div><dl className="detail-list">{Object.entries(detail.row.statements).map(([key,s])=><div key={key}><dt>{key}</dt><dd>{s.status} · {compactPeriod(s.candidate_date)}</dd></div>)}</dl>
    </details>}</>;
  return compact?<details><summary>标准化财务</summary>{content}</details>:<section className="panel">{content}</section>;
}
export function ShadowScreenPanel({screen,legacyRows}:{screen:ShadowScreen;legacyRows:{ts_code:string;name:string;is_candidate:boolean}[]}){
  if(screen.state==="disabled")return null;
  if(screen.state!=="ready")return <p className="note" role="status">{shadowStateLabel[screen.state]}</p>;
  const published=new Map(legacyRows.map(r=>[r.ts_code,r]));
  // Only the existing published candidate set. Research metrics do not recompute signals or eligibility.
  const matches=screen.rows.filter(r=>published.get(r.code)?.is_candidate);
  return <section className="panel"><div className="panel-heading"><div><h2>标准化策略指标{screen.identity.displayMode!=="standardized"?" · 影子数据":""}</h2><p>行情 {screen.identity.marketDate} · 财务截止 {screen.identity.asof} · 快照 {screen.identity.snapshotId.slice(0,12)} · 已发布候选覆盖 {matches.length}/{legacyRows.filter(r=>r.is_candidate).length}</p></div></div>
    <details><summary>候选股票标准化指标（{matches.length}只）</summary><div className="table-scroll"><table className="results-table compact"><thead><tr><th>股票</th><th>报告期</th><th>收盘价</th><th>PB</th><th>供应商PE</th><th>独立PE</th><th>NCAV</th><th>归母利润TTM</th></tr></thead><tbody>
    {matches.map(r=><tr key={r.code}><td><Link href={"/stocks/"+encodeURIComponent(r.code)}>{published.get(r.code)?.name??r.code}</Link><small>{r.code}</small></td><td>{compactPeriod(r.period)}</td><td>{fixed(r.price)}</td><td>{fixed(r.pb)}</td><td>{fixed(r.providerPe)}</td><td>{fixed(r.independentPe)}</td><td title={r.ncavStatus}>{moneyCny(r.ncav)}</td><td title={r.profitStatus}>{moneyCny(r.parentProfitTtm)}</td></tr>)}
    </tbody></table></div></details></section>;
}
