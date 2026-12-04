"use client";
import {useEffect,useMemo,useState} from "react";
import Link from "next/link";
import {TECHNICAL_IDS,validateTechnicalSnapshot,type TechnicalId,type TechnicalSnapshot} from "@/lib/technical-screen";

const fmt=(n:number|null,digits=2)=>n===null?"—":n.toFixed(digits);
const pct=(n:number|null)=>n===null?"—":(n*100).toFixed(2)+"%";

export default function TechnicalScreen({id,mode}:{id:TechnicalId;mode:"screen"|"signals"}){
  const [data,setData]=useState<TechnicalSnapshot|null>(null);
  const [error,setError]=useState("");
  const [loading,setLoading]=useState(true);
  const [reload,setReload]=useState(0);
  const [search,setSearch]=useState("");
  const [industry,setIndustry]=useState("");
  const [limit,setLimit]=useState(100);
  useEffect(()=>{
    const ctrl=new AbortController();
    setLoading(true);setError("");setData(null);
    fetch("/api/technical-screen",{signal:ctrl.signal,cache:"no-store"})
      .then(async res=>{
        const body=await res.json();
        if(!res.ok)throw Error(body.error+(body.available_date?"（上次结果："+body.available_date+"）":""));
        return validateTechnicalSnapshot(body);
      }).then(doc=>{if(!ctrl.signal.aborted)setData(doc);})
      .catch(e=>{if(!ctrl.signal.aborted)setError(e instanceof Error?e.message:"读取失败");})
      .finally(()=>{if(!ctrl.signal.aborted)setLoading(false);});
    return ()=>ctrl.abort();
  },[reload]);
  const rows=useMemo(()=>data?.strategies[id]??[],[data,id]);
  const industries=useMemo(()=>[...new Set(rows.map(r=>r.industry).filter((v):v is string=>!!v))].sort(),[rows]);
  const filtered=useMemo(()=>rows.filter(r=>(!industry||r.industry===industry)&&
    (!search||[r.ts_code,r.name].some(v=>v.toLowerCase().includes(search.trim().toLowerCase())))),[rows,search,industry]);
  const trend=id===TECHNICAL_IDS[0];
  return <section className="panel strategy-view-enter" aria-live="polite">
    <div className="section-kicker">TECHNICAL RESEARCH SCREEN / CLOSE SIGNAL</div>
    <h2>{trend?"MA20/50 趋势观察":"短期超跌反转"} · {mode==="screen"?"选股结果":"收盘观察信号"}</h2>
    <p className="note">研究预筛，非买入结论。使用120个已验证市场交易日、复权价格及当前非ST主板股票池；历史回测及次日可成交性尚未验收。</p>
    {loading&&<p role="status">正在读取已计算结果…</p>}
    {error&&<p role="alert">{error} <button type="button" onClick={()=>setReload(v=>v+1)}>重试</button></p>}
    {data&&<>
      <p>行情日期：{data.trade_date} · 股票池 {data.coverage.eligible} 只 · 当日有记录 {data.coverage.observed_today} 只 · 历史覆盖可计算 {data.coverage.ready[id]} 只 · 命中 {rows.length} 只</p>
      <p className="note">{trend?"MA20高于MA50、MA20五日上升、近五日回踩MA20±2%、收盘突破前日最高价。":"前日10日跌幅≤−10%、RSI14低于30、MA20乖离率低于−8%；当日收盘突破前日最高价且成交量高于前五日均量。"} 两者均要求20日平均成交额≥5000万元。</p>
      <div className="filters">
        <label>股票搜索 <input value={search} onChange={e=>{setSearch(e.target.value);setLimit(100);}} placeholder="代码或名称"/></label>
        <label>行业 <select value={industry} onChange={e=>{setIndustry(e.target.value);setLimit(100);}}><option value="">全部</option>{industries.map(v=><option key={v} value={v}>{v}</option>)}</select></label>
      </div>
      {!filtered.length?<p>{rows.length?"当前条件下没有匹配股票。":"本交易日无满足全部条件的股票。"}</p>:
      <div style={{overflowX:"auto"}}><table className="results-table"><thead><tr>
        <th>股票</th><th>行业</th><th>收盘价</th><th>{trend?"MA20":"前日10日涨跌幅"}</th>
        <th>{trend?"MA50":"前日RSI14"}</th><th>{trend?"均线强度":"前日MA20乖离"}</th><th>20日均成交额（亿元）</th>
      </tr></thead><tbody>{filtered.slice(0,limit).map(r=><tr key={r.ts_code}>
        <td><Link href={"/stocks/"+encodeURIComponent(r.ts_code)}>{r.name} {r.ts_code}</Link></td>
        <td>{r.industry??"—"}</td><td>{fmt(r.price)}</td><td>{trend?fmt(r.ma20):pct(r.prior_return)}</td>
        <td>{trend?fmt(r.ma50):fmt(r.prior_rsi)}</td><td>{pct(trend?r.score:r.prior_bias)}</td>
        <td>{fmt(r.amount20_yuan===null?null:r.amount20_yuan/1e8)}</td>
      </tr>)}</tbody></table></div>}
      {filtered.length>limit&&<button type="button" className="filter-button" onClick={()=>setLimit(v=>v+100)}>显示更多（{filtered.length-limit}）</button>}
    </>}
  </section>;
}
