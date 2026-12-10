"use client";
import {useCallback,useEffect,useState} from "react";
import Link from "next/link";
import {ChevronDown} from "lucide-react";
import {validateParameterRequest,isFundamentalStrategy,isOosDate,type ParameterRequest} from "@/lib/backtest-parameter-contract";
type Job={job_id:string;state:"queued"|"running"|"completed"|"failed"|"interrupted";parameters:ParameterRequest;submitted_at:string;error_code?:string};
const labels={queued:"排队中",running:"回测执行中",completed:"已完成",failed:"失败",interrupted:"已中断"};
const api="/api/backtest/jobs";
const errors:Record<string,string>={OOS_QUEUE_DISABLED:"2026年自定义回测尚未开放",QUEUE_FULL:"任务队列已满",QUEUE_HISTORY_FULL:"历史任务已达上限，请联系管理员",QUEUE_BUSY:"正在提交其他任务，请重试",QUEUE_DISABLED:"自定义回测尚未开放",UNAUTHORIZED:"登录已失效，请重新登录",INVALID_PARAMETERS:"参数无效",QUEUE_UNAVAILABLE:"自定义回测暂不可用"};
export default function BacktestParameterWorkspace({strategyId,oosMode=false}:{strategyId:ParameterRequest["strategy_id"];oosMode?:boolean}){
  const reversal=strategyId==="oversold_reversion_v0",fundamental=isFundamentalStrategy(strategyId),netnet=strategyId==="netnet_v1";
  const [cash,setCash]=useState("100000"),[holding,setHolding]=useState(netnet?"120":fundamental?"20":"10"),[positions,setPositions]=useState(netnet?"15":"5"),[cap,setCap]=useState(reversal?"40":"100"),[stop,setStop]=useState(reversal||fundamental?"none":"5"),[density,setDensity]=useState("10");
  const [customDates,setCustomDates]=useState(oosMode),[startDate,setStartDate]=useState(oosMode?"2026-01-05":"2020-07-01"),[endDate,setEndDate]=useState(oosMode?"2026-11-27":"2025-12-31");
  const [jobs,setJobs]=useState<Job[]>([]),[error,setError]=useState(""),[busy,setBusy]=useState(false),[loaded,setLoaded]=useState(false),[notice,setNotice]=useState("");
  let params:ParameterRequest|null=null;
  try{params=validateParameterRequest({strategy_id:strategyId,initial_cash:Number(cash),holding_sessions:Number(holding),max_positions:Number(positions),exposure_cap_percent:Number(cap),stop_loss_percent:stop==="none"?null:Number(stop),min_reversal_signals:!reversal||density==="none"?null:Number(density),...(netnet&&customDates?{start_date:startDate,end_date:endDate}:{})});if(isOosDate(params)!==oosMode)params=null;}catch{}
  const refresh=useCallback(async(signal?:AbortSignal)=>{
    try{
      const res=await fetch(api,{cache:"no-store",signal});
      const data=await res.json();
      if(!res.ok)throw Error(errors[data.error]??"读取任务失败");
      setJobs(data.jobs);setError("");setLoaded(true);
    }catch(e){if(!signal?.aborted)setError(e instanceof Error?e.message:"读取任务失败");}
  },[]);
  useEffect(()=>{
    const controller=new AbortController();
    void refresh(controller.signal);
    const timer=setInterval(()=>{if(document.visibilityState==="visible")void refresh(controller.signal);},10000);
    return()=>{controller.abort();clearInterval(timer);};
  },[refresh]);
  async function submit(){
    if(!params||busy||!loaded)return;
    setBusy(true);setNotice("");
    try{
      const res=await fetch(api,{method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify(params)});
      const data=await res.json();
      if(!res.ok)throw Error(errors[data.error]??"任务提交失败");
      setNotice(data.reused?"已找到相同参数任务":"回测任务已提交");
      await refresh();
    }catch(e){setNotice(e instanceof Error?e.message:"任务提交失败");}
    finally{setBusy(false);}
  }
  return <div className="backtest-config backtest-parameter-workspace">
    <h3>{oosMode?"自定义样本外日期 · 冻结参数":"自定义组合参数 · 研究版"}</h3>
    {oosMode?<p className="bt-param-note">仅支持2026-01-05至2026-11-27，区间至少20个交易日。固定10万元、120日、15只、100%仓位上限、不设止损；独立建仓，复权价格代理，未认证。</p>:<p className="bt-param-note">回测区间为2020年7月至2025年12月，使用既定信号及历史交易费用假设。{netnet?"Net-Net支持自定义历史起止日期。":"当前策略使用固定历史区间。"}暂不支持修改信号阈值或费用。仓位限制适用于买入时，不是强制再平衡上限。{fundamental?"基本面信号固定每20个交易日生成，持仓周期独立。退市现金选择权仅采用已记录的研究假设。":""}</p>}
    {netnet&&<>{!oosMode&&<label className="bt-param-checkbox"><input type="checkbox" checked={customDates} onChange={e=>setCustomDates(e.target.checked)}/><span>自定义历史日期</span></label>}{customDates&&<><label>开始日期<input type="date" min={oosMode?"2026-01-05":"2020-07-01"} max={endDate} value={startDate} onChange={e=>setStartDate(e.target.value)}/></label><label>结束日期<input type="date" min={startDate} max={oosMode?"2026-11-27":"2025-12-31"} value={endDate} onChange={e=>setEndDate(e.target.value)}/></label><p className="bt-param-note">区间至少20个交易日，按所选起点独立建仓，沿用历史信号生成日历。</p></>}</>}
    {!oosMode&&<><label>初始资金（元）<input type="number" min="10000" max="10000000" step="1" value={cash} onChange={e=>setCash(e.target.value)}/></label>
    <label>持仓周期（交易日）<input type="number" min="5" max={netnet?250:20} step="1" value={holding} onChange={e=>setHolding(e.target.value)}/></label>
    <label>最大持仓数<input type="number" min="1" max={netnet?20:10} step="1" value={positions} onChange={e=>setPositions(e.target.value)}/></label>
    <label>买入仓位上限<span className="backtest-select-shell"><select value={cap} onChange={e=>setCap(e.target.value)}>{[20,40,60,80,100].map(n=><option key={n} value={n}>{n}%</option>)}</select><ChevronDown className="backtest-select-chevron" size={15} aria-hidden="true"/></span></label>
    <label>止损比例<span className="backtest-select-shell"><select value={stop} onChange={e=>setStop(e.target.value)}><option value="none">不设止损</option>{Array.from({length:20},(_,i)=>i+1).map(n=><option key={n} value={n}>{n}%</option>)}</select><ChevronDown className="backtest-select-chevron" size={15} aria-hidden="true"/></span></label>
    {reversal&&<label>最低信号数量<span className="backtest-select-shell"><select value={density} onChange={e=>setDensity(e.target.value)}><option value="none">不限制</option>{[5,10,15,20].map(n=><option key={n} value={n}>{n}只</option>)}</select><ChevronDown className="backtest-select-chevron" size={15} aria-hidden="true"/></span></label>}
    </>}
    <button type="button" className="filter-button" disabled={!params||busy||!loaded||!!error} onClick={submit}>{busy?"提交中…":"运行回测"}</button>
    <p className="bt-param-status" role="status">{notice}</p>
    <h3 className="bt-param-history-heading">历史任务（当前策略）</h3>
    <button type="button" className="tool-button" onClick={()=>void refresh()}>刷新任务</button>
    {error&&<p className="bt-param-status" role="alert">{error}</p>}
    {!loaded&&!error&&<p className="bt-param-note">正在读取任务…</p>}
    {loaded&&!jobs.some(j=>j.parameters.strategy_id===strategyId&&isOosDate(j.parameters)===oosMode)&&<p className="bt-param-note">暂无历史任务</p>}
    {jobs.filter(j=>j.parameters.strategy_id===strategyId&&isOosDate(j.parameters)===oosMode).map(j=><div key={j.job_id} className="bt-param-job">
      <div className="bt-param-job-header"><strong>{labels[j.state]}</strong><time dateTime={j.submitted_at}>{j.submitted_at.slice(0,16).replace("T"," ")} UTC</time></div>
      {j.parameters.start_date&&<p>{j.parameters.start_date} — {j.parameters.end_date}</p>}
      <p>资金 {j.parameters.initial_cash.toLocaleString("zh-CN")} 元 · {j.parameters.holding_sessions}日 · {j.parameters.max_positions}只 · {j.parameters.exposure_cap_percent}%仓位 · 止损 {j.parameters.stop_loss_percent===null?"关闭":j.parameters.stop_loss_percent+"%"}{reversal?" · 信号 "+(j.parameters.min_reversal_signals??"不限"):""}</p>
      {j.state==="completed"&&<Link className="inline-link" href={"/backtest?strategy="+encodeURIComponent(strategyId)+"&job="+encodeURIComponent(j.job_id)+(oosMode?"&period=oos":"")}>查看本次回测结果</Link>}
      {j.error_code&&<p>{errors[j.error_code]??"本次回测未能完成，请稍后重试。"}</p>}
    </div>)}
  </div>;
}
