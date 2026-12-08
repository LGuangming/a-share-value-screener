"use client";

import {useEffect,useId,useMemo,useRef,useState,type KeyboardEvent} from "react";
import {Check,ChevronDown,Layers,Search} from "lucide-react";
import {strategies} from "@/lib/strategies";
import {groupStrategyOptions,type StrategyPickerOption} from "@/lib/strategy-picker";
import {useDismissOnOutside} from "@/components/use-dismiss-on-outside";

type Props={value:string;onChange:(id:string)=>void;label?:string;disabled?:boolean;extraOptions?:readonly StrategyPickerOption[];options?:readonly StrategyPickerOption[]};
const EMPTY:readonly StrategyPickerOption[]=[];

/** Shared, catalog-driven selector. Selection remains controlled by the caller. */
export default function StrategyPicker({value,onChange,label="选择策略",disabled=false,extraOptions=EMPTY,options=strategies}:Props){
  const [open,setOpen]=useState(false);
  const [query,setQuery]=useState("");
  const anchor=useRef<HTMLDivElement>(null),trigger=useRef<HTMLButtonElement>(null),search=useRef<HTMLInputElement>(null),list=useRef<HTMLDivElement>(null);
  const id=useId();
  const all=useMemo(()=>[...extraOptions,...options], [extraOptions,options]);
  const selected=all.find(s=>s.id===value);
  const groups=useMemo(()=>groupStrategyOptions(all,query),[all,query]);
  const count=groups.reduce((sum,g)=>sum+g.options.length,0);
  function close(restore=false){
    setOpen(false);setQuery("");
    if(restore)trigger.current?.focus();
  }
  useDismissOnOutside(anchor,reason=>{if(open)close(reason==="escape");});
  useEffect(()=>{if(open&&!disabled)search.current?.focus();},[open,disabled]);
  useEffect(()=>{if(disabled){setOpen(false);setQuery("");}},[disabled]);
  function select(next:string){
    if(disabled||!all.some(s=>s.id===next))return;
    close(true);
    if(next!==value)onChange(next);
  }
  function navigate(event:KeyboardEvent<HTMLElement>){
    if(event.key!=="ArrowDown"&&event.key!=="ArrowUp"&&event.key!=="Home"&&event.key!=="End")return;
    if((event.key==="Home"||event.key==="End")&&event.target===search.current)return;
    const buttons=Array.from(list.current?.querySelectorAll<HTMLButtonElement>("button")??[]);
    if(!buttons.length)return;
    const current=buttons.indexOf(document.activeElement as HTMLButtonElement);
    const next=event.key==="Home"?0:event.key==="End"?buttons.length-1:event.key==="ArrowDown"?current+1:current<0?buttons.length-1:current-1;
    event.preventDefault();
    if(next<0)search.current?.focus();else buttons[Math.min(next,buttons.length-1)]?.focus();
  }
  return <div className="catalog-strategy-picker" ref={anchor}>
    <button ref={trigger} type="button" className="catalog-strategy-trigger" aria-label={label+"："+(selected?.name??"未选择")} aria-expanded={open&&!disabled} aria-controls={open&&!disabled?id:undefined} disabled={disabled}
      onClick={()=>open?close():setOpen(true)}
      onKeyDown={e=>{if(e.key==="ArrowDown"&&!open){e.preventDefault();setOpen(true);}}}>
      <Layers size={19} aria-hidden="true"/><span><strong>{selected?.name??"请选择策略"}</strong><small>{selected?.family??label}</small></span><ChevronDown size={16} className={open?"is-open":""} aria-hidden="true"/>
    </button>
    {open&&!disabled&&<div className="catalog-strategy-popover" id={id} role="group" aria-label={label} onKeyDown={navigate}>
      <label className="catalog-strategy-search"><Search size={16} aria-hidden="true"/><input ref={search} type="search" aria-label="搜索策略" placeholder="搜索策略名称、分类或代码…" value={query} onChange={e=>setQuery(e.target.value)}/></label>
      <div className="catalog-strategy-list" ref={list}>
        {groups.map(group=><div className="catalog-strategy-group" key={group.family} role="group" aria-label={group.family}>
          <div className="catalog-strategy-family">{group.family}</div>
          {group.options.map(option=><button type="button" key={option.id} aria-pressed={option.id===value} className="catalog-strategy-option" onClick={()=>select(option.id)}>
            <span>{option.name}</span>{option.id===value&&<Check size={16} aria-hidden="true"/>}
          </button>)}
        </div>)}
        {!count&&<div className="catalog-strategy-empty" role="status">未找到匹配策略</div>}
      </div>
      <div className="catalog-strategy-footer">{count} / {all.length} 个选项</div>
    </div>}
  </div>;
}
