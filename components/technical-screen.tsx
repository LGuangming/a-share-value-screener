"use client";
import {useEffect,useMemo,useRef,useState} from "react";
import Link from "next/link";
import {AlertTriangle,ArrowRight,ArrowUpRight,ArrowUpDown,BarChart3,Database,Download,Filter,Layers,Search,Settings2,ShieldCheck,ChevronDown} from "lucide-react";
import {TECHNICAL_IDS,validateTechnicalSnapshot,type TechnicalId,type TechnicalRow} from "@/lib/technical-screen";
import {Empty} from "@/components/empty";
import {QUALITY_ID,validateQualitySnapshot} from "@/lib/quality-momentum";
import ToolbarFlyout from "@/components/toolbar-flyout";
import {WatchButton,useWatchlist} from "@/components/workspace-preferences";
import {PreviewButton} from "@/components/stock-preview";
import {useCompareSelection,CompareCheckbox,CompareToolbar} from "@/components/compare-selection";
import {MiniTrend,useMiniTrends} from "@/components/mini-trends";

type Key="price"|"ma20"|"ma50"|"score"|"prior_return"|"prior_rsi"|"prior_bias"|"amount20_yuan"|"roa_ytd"|"cashflow_assets_ytd"|"pb"|"momentum60";
type ScreenRow=Pick<TechnicalRow,"ts_code"|"name"|"industry"|"price">&Partial<Record<Key,number|null>>;
type ScreenData={trade_date:string;coverage:{eligible:number;observed_today:number;ready:number};rows:ScreenRow[];report_date?:string};
type Column={key:Key;label:string;format?:"percent"|"amount"};
const common:Column[]=[{key:"price",label:"收盘价"}];
const trendColumns:Column[]=[...common,{key:"ma20",label:"MA20"},{key:"ma50",label:"MA50"},{key:"score",label:"均线强度",format:"percent"},{key:"amount20_yuan",label:"20日均成交额（亿元）",format:"amount"}];
const reversalColumns:Column[]=[...common,{key:"prior_return",label:"前日10日涨跌幅",format:"percent"},{key:"prior_rsi",label:"前日RSI14"},{key:"prior_bias",label:"前日MA20乖离",format:"percent"},{key:"amount20_yuan",label:"20日均成交额（亿元）",format:"amount"}];
const qualityColumns:Column[]=[...common,{key:"roa_ytd",label:"累计净利润 / 总资产",format:"percent"},{key:"cashflow_assets_ytd",label:"累计经营现金流 / 总资产",format:"percent"},{key:"pb",label:"市净率"},{key:"momentum60",label:"60日复权收益率",format:"percent"},{key:"score",label:"综合评分",format:"percent"},{key:"amount20_yuan",label:"20日均成交额（亿元）",format:"amount"}];
const fmt=(n:number|null,digits=2)=>n===null?"—":n.toFixed(digits);
function display(row:ScreenRow,c:Column){const n=row[c.key]??null;return c.format==="percent"?(n===null?"—":fmt(n*100)+"%"):c.format==="amount"?fmt(n===null?null:n/1e8):fmt(n);}
function csvCell(value:unknown){const raw=String(value??"");const safe=/^[=+@\t\r\n]/.test(raw)||(/^-/.test(raw)&&! /^-\d+(\.\d+)?$/.test(raw))?"'"+raw:raw;return '"'+safe.replace(/"/g,'""')+'"';}
const count=(n:number)=>n.toLocaleString("zh-CN");

export default function TechnicalScreen({id,mode}:{id:TechnicalId|typeof QUALITY_ID;mode:"screen"|"signals"}){
  const [data,setData]=useState<ScreenData|null>(null);
  const [error,setError]=useState("");
  const [loading,setLoading]=useState(true);
  const [reload,setReload]=useState(0);
  const [search,setSearch]=useState("");
  const [industry,setIndustry]=useState("");
  const [watchOnly,setWatchOnly]=useState(false);
  const [mini,setMini]=useState(false);
  const [price,setPrice]=useState("");
  const [limit,setLimit]=useState(100);
  const [order,setOrder]=useState<Key|null>(null);
  const [ascending,setAscending]=useState(false);
  const trend=id===TECHNICAL_IDS[0];
  const quality=id===QUALITY_ID;
  const available=quality?qualityColumns:trend?trendColumns:reversalColumns;
  const [hidden,setHidden]=useState<Key[]>([]);
  const columns=available.filter(c=>!hidden.includes(c.key));
  const [advanced,setAdvanced]=useState(false);
  const [columnMenu,setColumnMenu]=useState(false);
  const advancedAnchor=useRef<HTMLDivElement>(null);
  const columnAnchor=useRef<HTMLDivElement>(null);
  const {codes,toggle,clear}=useCompareSelection();
  const {items:watchlist}=useWatchlist();
  const watched=useMemo(()=>new Set(watchlist.map(w=>w.ts_code)),[watchlist]);
  const name=quality?"质量动量多因子":trend?"MA20/50 趋势观察":"短期超跌反转";
  const rules=quality?"累计净利润/总资产、累计经营现金流/总资产、1/PB及60日复权收益率等权百分位排名；综合排名前20%，且盈利、现金流、动量均为正。":trend?"MA20高于MA50、MA20五日上升、近五日回踩MA20±2%、收盘突破前日最高价。":"前日10日跌幅≤−10%、RSI14低于30、MA20乖离率低于−8%；当日收盘突破前日最高价且成交量高于前五日均量。";
  useEffect(()=>{
    const ctrl=new AbortController();
    setLoading(true);setError("");setData(null);
    fetch(quality?"/api/quality-momentum":"/api/technical-screen",{signal:ctrl.signal,cache:"no-store"})
      .then(async res=>{
        const body=await res.json();
        if(!res.ok)throw Error(body.error+(body.available_date?"（上次结果："+body.available_date+"）":""));
        if(id===QUALITY_ID){const x=validateQualitySnapshot(body);return {trade_date:x.trade_date,report_date:x.report_date,rows:x.rows,coverage:{eligible:x.coverage.eligible,observed_today:x.coverage.market_ready,ready:x.coverage.ready}};}
        const x=validateTechnicalSnapshot(body);return {trade_date:x.trade_date,rows:x.strategies[id],coverage:{eligible:x.coverage.eligible,observed_today:x.coverage.observed_today,ready:x.coverage.ready[id]}};
      }).then(doc=>{if(!ctrl.signal.aborted)setData(doc);})
      .catch(e=>{if(!ctrl.signal.aborted)setError(e instanceof Error?e.message:"读取失败");})
      .finally(()=>{if(!ctrl.signal.aborted)setLoading(false);});
    return ()=>ctrl.abort();
  },[reload,id,quality]);
  useEffect(()=>{const close=()=>{setAdvanced(false);setColumnMenu(false);};window.addEventListener("a-share-strategy-change",close);return()=>window.removeEventListener("a-share-strategy-change",close);},[]);
  const rows=useMemo(()=>data?.rows??[],[data]);
  const industries=useMemo(()=>[...new Set(rows.map(r=>r.industry).filter((v):v is string=>!!v))].sort((a,b)=>a.localeCompare(b,"zh-CN")),[rows]);
  const filtered=useMemo(()=>{
    const needle=search.trim().toLocaleLowerCase();
    const max=price===""?null:Number(price);
    const result=rows.filter(r=>(!industry||r.industry===industry)&&(!watchOnly||watched.has(r.ts_code))&&
      (max===null||r.price<=max)&&(!needle||[r.ts_code,r.name].some(v=>v.toLocaleLowerCase().includes(needle))));
    if(order)result.sort((a,b)=>{const av=a[order]??null,bv=b[order]??null;if(av===null)return bv===null?0:1;if(bv===null)return -1;return ascending?av-bv:bv-av;});
    return result;
  },[rows,search,industry,price,watchOnly,watched,order,ascending]);
  const trendCodes=filtered.slice(0,25).map(r=>r.ts_code);
  const miniTrend=useMiniTrends(trendCodes,mini);
  function sortBy(key:Key){if(order===key)setAscending(v=>!v);else{setOrder(key);setAscending(false);}setLimit(100);}
  function reset(){setPrice("");setIndustry("");setWatchOnly(false);setSearch("");setOrder(null);setAscending(false);setLimit(100);}
  function exportRows(){
    const lines=[["证券代码","股票名称","所属行业",...columns.map(c=>c.label)].map(csvCell).join(","),...filtered.map(r=>[r.ts_code,r.name,r.industry,...columns.map(c=>r[c.key]==null?"":c.format==="amount"?r[c.key]!/1e8:c.format==="percent"?display(r,c):r[c.key])].map(csvCell).join(","))];
    const url=URL.createObjectURL(new Blob(["\ufeff"+lines.join("\r\n")],{type:"text/csv;charset=utf-8"}));
    const a=document.createElement("a");a.href=url;a.download=id+"-"+(data?.trade_date??"")+".csv";a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  return <div className="strategy-view-enter" aria-live="polite">
    {loading&&<section className="panel market-panel"><p role="status">正在读取已计算结果…</p></section>}
    {error&&<section className="panel notice-panel"><Empty title="技术策略结果暂不可用" detail={error} type="warning"/><button type="button" className="tool-button" onClick={()=>setReload(v=>v+1)}>重试</button></section>}
    {data&&<>
      <div className="source-note"><Database size={15}/><span>数据截止 {data.trade_date} · {quality?"可比财报期 "+data.report_date:"120 个已验证市场交易日"} · 研究预筛，非买入结论；历史回测及次日可成交性尚未验收。</span></div>
      <section className="netnet-parameter-panel" aria-label="即时筛选参数">
        <div className="netnet-parameter-heading"><strong>即时筛选参数</strong><small>已计算命中 {count(rows.length)} 只</small></div>
        <div className="netnet-parameter-controls">
          <label className="screen-bound"><span>股价≤</span><input aria-label="最高价格" type="number" min="0" step="any" placeholder="不限" value={price} onChange={e=>{const v=e.target.value;if(v===""||(Number.isFinite(Number(v))&&Number(v)>=0)){setPrice(v);setLimit(100);}}}/><span>元</span></label>
          <button type="button" className="tool-button" onClick={reset}>恢复默认</button>
        </div>
        <p className="note">{rules} 20日平均成交额≥5000万元。以上规则为已计算的固定条件；即时筛选仅缩小命中范围。</p>
      </section>
      <div className="stats-grid" aria-live="polite">
        <div className="stat-card"><span><Layers size={16}/>筛选股票池</span><strong>{count(data.coverage.eligible)}</strong><small>{quality?"当前非ST沪深主板（排除金融行业）":"当前非ST沪深主板"}</small></div>
        <div className="stat-card"><span><ShieldCheck size={16}/>历史覆盖可计算</span><strong>{count(data.coverage.ready)}</strong><small>{quality?"行情窗口完整":"当日有记录"} {count(data.coverage.observed_today)} 只</small></div>
        <div className="stat-card"><span><BarChart3 size={16}/>满足策略条件</span><strong className="stat-green">{count(rows.length)}</strong><small>当前筛选 {count(filtered.length)} 只</small></div>
        <div className="stat-card"><span><AlertTriangle size={16}/>尚不可计算</span><strong className="stat-orange">{count(data.coverage.eligible-data.coverage.ready)}</strong><small>股票池与可计算数量之差</small></div>
      </div>
      <section className="panel market-panel">
        <div className="panel-heading"><div><div className="section-kicker">SCREENER RESULTS · {quality?"QUALITY MOMENTUM":"TECHNICAL"}</div>
          <h2>{name}{mode==="screen"?"筛选结果":"收盘观察信号"} <span className="count-badge">{filtered.length}</span></h2>
          <p>共 {count(filtered.length)} 只 · 当前显示 {count(Math.min(limit,filtered.length))} 只<span className="filter-local-hint" style={{marginInlineStart:10,whiteSpace:"nowrap",verticalAlign:"middle"}}><Filter size={13}/> 即时筛选</span></p>
        </div><Link className="inline-link" href={"/methodology?strategy="+encodeURIComponent(id)}>查看筛选口径 <ArrowUpRight size={15}/></Link></div>
        <div className="filters">
          <div className="tabs"><span className="tab active">策略命中</span></div>
          <div className="filter-form">
            <div className="stock-search"><div className="search-field"><Search size={16}/><input type="search" aria-label="搜索股票" autoComplete="off" placeholder="搜索名称 / 代码" value={search} onChange={e=>{setSearch(e.target.value);setLimit(100);}}/></div></div>
            <div className="column-control" ref={advancedAnchor} onKeyDown={e=>{if(e.key==="Escape")setAdvanced(false);}}>
              <button type="button" className="tool-button" aria-expanded={advanced} onClick={()=>{setAdvanced(v=>!v);setColumnMenu(false);}}><Filter size={14}/> 高级筛选{industry||watchOnly?" · "+(Number(!!industry)+Number(watchOnly)):""}</button>
              {advanced&&<ToolbarFlyout anchor={advancedAnchor} onDismiss={()=>setAdvanced(false)} align="right" width={240}><div className="column-menu advanced-filter-menu"><label>所属行业<select aria-label="按行业筛选" value={industry} onChange={e=>{setIndustry(e.target.value);setLimit(100);}}><option value="">全部行业</option>{industries.map(i=><option key={i}>{i}</option>)}</select></label><label><input type="checkbox" checked={watchOnly} onChange={e=>{setWatchOnly(e.target.checked);setLimit(100);}}/>仅显示自选股</label><label><input type="checkbox" checked={mini} onChange={e=>setMini(e.target.checked)}/>近20日走势（前25只）</label><button type="button" className="tool-button" onClick={()=>{setIndustry("");setWatchOnly(false);setLimit(100);setAdvanced(false);}}>清空高级筛选</button></div></ToolbarFlyout>}
            </div>
            <div className="column-control" ref={columnAnchor} onKeyDown={e=>{if(e.key==="Escape")setColumnMenu(false);}}>
              <button type="button" className="tool-button" aria-expanded={columnMenu} onClick={()=>{setColumnMenu(v=>!v);setAdvanced(false);}}><Settings2 size={14}/> 列设置 <ChevronDown size={12}/></button>
              {columnMenu&&<ToolbarFlyout anchor={columnAnchor} onDismiss={()=>setColumnMenu(false)} align="right" width={240}><div className="column-menu">{available.map(c=><label key={c.key}><input type="checkbox" checked={!hidden.includes(c.key)} onChange={e=>setHidden(prev=>e.target.checked?prev.filter(k=>k!==c.key):[...prev,c.key])}/>{c.label}</label>)}<button type="button" className="tool-button" onClick={()=>{setHidden([]);setColumnMenu(false);}}>恢复默认</button></div></ToolbarFlyout>}
            </div>
            <CompareToolbar codes={codes} clear={clear}/>
            <button type="button" className="tool-button" disabled={!filtered.length} onClick={exportRows}><Download size={14}/> 导出 CSV</button>
          </div>
        </div>
        {mini&&miniTrend.error&&<div className="stock-search-feedback" role="status">近期走势暂不可用</div>}
        <div className="screener-result-region">
          <div className="table-scroll"><table className="results-table resizable-results" style={{minWidth:280+(mini?105:0)+columns.reduce((n,c)=>n+(c.key==="amount20_yuan"?160:105),0)}}>
            <colgroup><col style={{width:180}}/>{columns.map(c=><col key={c.key} style={{width:c.key==="amount20_yuan"?160:105}}/>)}{mini&&<col style={{width:105}}/>}<col style={{width:100}}/></colgroup>
            <thead><tr><th className="security-col">股票 / 行业</th>{columns.map(c=><th key={c.key} className="numeric-col" aria-sort={order===c.key?(ascending?"ascending":"descending"):undefined}><button type="button" className="sort-heading" onClick={()=>sortBy(c.key)}>{c.label}<ArrowUpDown size={12} className={order===c.key?"sort-active":""}/></button></th>)}{mini&&<th>近20日走势</th>}<th aria-label="研究操作">操作</th></tr></thead>
            <tbody>{filtered.slice(0,limit).map(r=><tr key={r.ts_code}><td className="security-col"><div className="v4-security-compare"><CompareCheckbox code={r.ts_code} name={r.name} codes={codes} toggle={toggle}/><div><Link className="stock-name" href={"/stocks/"+encodeURIComponent(r.ts_code)}>{r.name}<ArrowUpRight size={13}/></Link><div className="stock-meta">{r.ts_code} · {r.industry||"行业待补充"}</div></div></div></td>
              {columns.map(c=><td key={c.key} className="number numeric-col">{display(r,c)}</td>)}
              {mini&&<td>{miniTrend.loading&&trendCodes.includes(r.ts_code)?<span className="muted">…</span>:<MiniTrend points={miniTrend.trends[r.ts_code]}/>}</td>}
              <td><div className="row-actions"><WatchButton stock={r}/><PreviewButton stock={r}/><Link aria-label={"查看"+r.name} href={"/stocks/"+encodeURIComponent(r.ts_code)}><ArrowRight size={16}/></Link></div></td></tr>)}</tbody>
          </table></div>
          {!filtered.length&&<Empty title={rows.length?"暂无符合筛选条件的股票":"本交易日无满足全部条件的股票"} detail={rows.length?"可调整即时筛选条件。":"当前策略已计算完成，未产生候选。"} />}
          {filtered.length>limit&&<button type="button" className="filter-button screener-load-more" onClick={()=>setLimit(v=>v+100)}>再显示100条（已显示{Math.min(limit,filtered.length)} / {filtered.length}）</button>}
        </div>
      </section>
    </>}
  </div>;
}

/** A registered strategy without published data uses the same workspace. */
export function UnpublishedStrategyScreen({mode}:{mode:"screen"|"signals"}){
  return <div className="strategy-view-enter" aria-live="polite">
    <div className="source-note"><Database size={15}/><span>质量动量多因子尚未接入每日计算与结果发布。</span></div>
    <section className="netnet-parameter-panel" aria-label="即时筛选参数">
      <div className="netnet-parameter-heading"><strong>即时筛选参数</strong><small>等待结果发布</small></div>
      <div className="netnet-parameter-controls"><label className="screen-bound"><span>股价≤</span><input aria-label="最高价格" type="number" placeholder="不限" disabled/><span>元</span></label><button type="button" className="tool-button" disabled>恢复默认</button></div>
      <p className="note">盈利质量、现金流、估值及价格动量；计算口径与发布条件尚待实现。</p>
    </section>
    <div className="stats-grid">{["筛选股票池","历史覆盖可计算","满足策略条件","尚不可计算"].map(label=><div className="stat-card" key={label}><span>{label}</span><strong>—</strong><small>待计算</small></div>)}</div>
    <section className="panel market-panel">
      <div className="panel-heading"><div><div className="section-kicker">SCREENER RESULTS · QUALITY MOMENTUM</div><h2>质量动量多因子{mode==="screen"?"筛选结果":"收盘观察信号"}</h2><p>尚未发布 · 候选数未知</p></div><Link className="inline-link" href="/methodology?strategy=quality_momentum_v0">查看筛选口径 <ArrowUpRight size={15}/></Link></div>
      <div className="filters"><div className="tabs"><span className="tab active">策略命中</span></div><div className="filter-form">
        <div className="stock-search"><div className="search-field"><Search size={16}/><input type="search" aria-label="搜索股票" placeholder="搜索名称 / 代码" disabled/></div></div>
        <button type="button" className="tool-button" disabled><Filter size={14}/> 高级筛选</button><button type="button" className="tool-button" disabled><Settings2 size={14}/> 列设置</button><button type="button" className="tool-button" disabled><Download size={14}/> 导出 CSV</button>
      </div></div>
      <div className="table-scroll"><table className="results-table resizable-results"><thead><tr>{["股票 / 行业","收盘价","盈利质量","估值因子","价格动量","综合评分","操作"].map(label=><th key={label}>{label}</th>)}</tr></thead><tbody/></table></div>
      <Empty title="尚未发布质量动量多因子结果" detail="计算器及数据校验接入后展示真实每日候选；当前不是零候选。"/>
    </section>
  </div>;
}
