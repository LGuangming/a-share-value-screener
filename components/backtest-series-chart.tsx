"use client";

import {useId,useState} from "react";

type Point={day:string;value:number};
type Props={points:Point[];label:string;kind:"equity"|"drawdown"|"positions"};
export default function BacktestSeriesChart({points,label,kind}:Props){
  const [cursor,setCursor]=useState<number|null>(null);
  const gradient=useId();
  if(!points.length)return <div className="backtest-empty">暂无序列数据</div>;
  const initial=kind==="equity"?1:0;
  const values=points.map(p=>p.value);
  const low=Math.min(initial,...values),high=Math.max(initial,...values);
  const pad=high===low?Math.max(Math.abs(high)*.05,.05):(high-low)*.08;
  const min=kind==="drawdown"?low-pad:Math.max(0,low-pad);
  const max=kind==="drawdown"?0:high+pad;
  const span=max-min||1;
  const W=760,H=282,left=66,right=744,top=12,bottom=246;
  const x=(i:number)=>left+i*(right-left)/Math.max(1,points.length-1);
  const y=(v:number)=>top+(max-v)*(bottom-top)/span;
  const format=(v:number)=>kind==="drawdown"?(v*100).toFixed(1)+"%":kind==="positions"?Number(v.toFixed(1)).toLocaleString("zh-CN"):v.toFixed(3);
  const path=points.map((p,i)=>(i?"L":"M")+x(i).toFixed(2)+" "+y(p.value).toFixed(2)).join(" ");
  const baseY=y(kind==="equity"?1:0);
  const fillBase=kind==="drawdown"?top:bottom;
  const area=path+" L"+x(points.length-1)+" "+fillBase+" L"+left+" "+fillBase+" Z";
  const tickIndices=[...new Set(Array.from({length:5},(_,i)=>Math.round(i*(points.length-1)/4)))];
  const selected=cursor===null?points.length-1:Math.max(0,Math.min(points.length-1,cursor));
  const current=points[selected];
  return <div className="bt-chart">
    <div className="bt-chart-head"><div><span className="bt-chart-key"><i className={kind==="drawdown"?"bt-risk-key":""}/>{label}</span><small>{cursor===null?"期末":current.day}</small></div><strong>{format(current.value)}</strong></div>
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label+"；使用左右方向键查看日期与数值"} tabIndex={0}
      onPointerMove={e=>{const rect=e.currentTarget.getBoundingClientRect();if(rect.width<=0)return;const px=(e.clientX-rect.left)*W/rect.width;setCursor(Math.max(0,Math.min(points.length-1,Math.round((px-left)/(right-left)*(points.length-1)))));}}
      onPointerLeave={()=>setCursor(null)}
      onBlur={()=>setCursor(null)}
      onKeyDown={e=>{if(!["ArrowLeft","ArrowRight","Home","End"].includes(e.key))return;e.preventDefault();setCursor(e.key==="Home"?0:e.key==="End"?points.length-1:Math.max(0,Math.min(points.length-1,selected+(e.key==="ArrowLeft"?-1:1))));}}>
      <title>{label}</title>
      <defs><linearGradient id={gradient} x1="0" x2="0" y1="0" y2="1"><stop offset="0%" stopColor="currentColor" stopOpacity=".18"/><stop offset="100%" stopColor="currentColor" stopOpacity=".02"/></linearGradient></defs>
      {Array.from({length:5},(_,i)=>{const v=max-span*i/4,py=y(v);return <g key={i} className="bt-chart-grid"><line x1={left} x2={right} y1={py} y2={py}/><text x={left-8} y={py+4} textAnchor="end">{format(v)}</text></g>;})}
      {tickIndices.map((i,k)=><g key={i} className="bt-chart-grid"><line x1={x(i)} x2={x(i)} y1={top} y2={bottom}/><text x={x(i)} y={bottom+19} textAnchor={k===0?"start":k===tickIndices.length-1?"end":"middle"}>{points[i].day}</text></g>)}
      {kind==="equity"&&<line className="bt-chart-reference" x1={left} x2={right} y1={baseY} y2={baseY}/>}
      <g className={kind==="drawdown"?"bt-series bt-series-risk":"bt-series"}><path d={area} fill={`url(#${gradient})`}/><path d={path} fill="none" stroke="currentColor" strokeWidth="1.6" vectorEffect="non-scaling-stroke" strokeLinejoin="round"/></g>
      {cursor!==null&&<g className="bt-chart-cursor"><line x1={x(selected)} x2={x(selected)} y1={top} y2={bottom}/><circle cx={x(selected)} cy={y(current.value)} r="3.5"/></g>}
    </svg>
    <div className="bt-chart-readout" aria-live="off"><span>{current.day}</span><span>{label} <strong>{format(current.value)}</strong></span>{kind==="equity"&&<span>累计收益 <strong>{((current.value-1)*100).toFixed(2)}%</strong></span>}</div>
  </div>;
}
