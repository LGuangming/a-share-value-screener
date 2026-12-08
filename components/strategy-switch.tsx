"use client";

import { useEffect, useState, useTransition, type ReactNode } from "react";
import Link from "next/link";
import {useRouter} from "next/navigation";
import {unavailableResult,type PreloadedResults} from "@/lib/strategy-screen-data";
import { ArrowUpRight, Database, SlidersHorizontal, RefreshCw } from "lucide-react";
import { findStrategy, requirementLabels, strategies, strategyStatusLabel } from "@/lib/strategies";
import StrategyMethodology from "@/components/strategy-methodology";
import StrategyPicker from "@/components/strategy-picker";
import type {StrategyPickerOption} from "@/lib/strategy-picker";

const SUMMARY_OPTIONS:readonly StrategyPickerOption[]=[{id:"summary",name:"策略汇总",family:"综合视图",description:"已发布候选的组合汇总"}];
import TechnicalScreen, {UnpublishedStrategyScreen} from "@/components/technical-screen";
import {isTechnicalId} from "@/lib/technical-screen";

/** Changing strategy only switches the local research view: no database query or route wait. */
export default function StrategySwitch({
  mode, requestedId, children, summary, technicalReady=false, qualityReady=false, preloaded, screenHeader, screenActions,
}: {
  mode: "screen" | "signals" | "methodology";
  requestedId?: string;
  children?: ReactNode;
  summary?: ReactNode;
  technicalReady?: boolean;
  qualityReady?: boolean;
  preloaded?: PreloadedResults;
  screenHeader?: ReactNode;
  screenActions?: ReactNode;
}) {
  const router=useRouter();
  const [refreshing,startRefresh]=useTransition();
  const refreshResults=()=>startRefresh(()=>router.refresh());
  const [selectedId, setSelectedId] = useState(
    mode==="screen" && requestedId==="summary" ? "summary" : findStrategy(requestedId ?? "")?.id ?? "netnet_v1"
  );

  useEffect(() => {
    // An explicit URL parameter owns the selection. A bare "/" ALWAYS
    // starts with the live Net-Net screener, not a stale research selection.
    const sync = () => {
      const id = new URLSearchParams(window.location.search).get("strategy");
      setSelectedId(mode==="screen" && id==="summary" ? "summary" : findStrategy(id ?? "")?.id ?? "netnet_v1");
    };
    sync();
    window.addEventListener("popstate", sync);
    return () => window.removeEventListener("popstate", sync);
  }, [requestedId,mode]);

  const selected = findStrategy(selectedId) ?? strategies[0];
  const showSummary = mode === "screen" && selectedId === "summary";
  const canShowLive = selected.status === "live" && selected.id === "netnet_v1";

  const strategyState = !showSummary && <span className={`strategy-state strategy-state-${(isTechnicalId(selected.id)&&technicalReady||selected.id==="quality_momentum_v0"&&qualityReady)?"live":selected.status}`}>{isTechnicalId(selected.id)&&!technicalReady?"每日筛选待更新":selected.id==="quality_momentum_v0"?(qualityReady?"每日筛选运行中":"每日筛选待更新"):strategyStatusLabel[selected.status]}</span>;
  const refreshButton = <button type="button" className="tool-button" onClick={refreshResults} disabled={refreshing}><RefreshCw size={14}/>{refreshing?"更新中…":"刷新筛选结果"}</button>;
  const strategyPicker = <div className="strategy-switch-picker"><StrategyPicker value={selectedId} onChange={chooseStrategy} label="选择研究策略" extraOptions={mode==="screen"?SUMMARY_OPTIONS:undefined}/></div>;
  const strategyContext = !showSummary && <details className="strategy-context" key={selected.id}>
        <summary>策略参数与数据条件</summary>
        <div className="strategy-context-body">
      <div className="strategy-switch-summary">
        <div>
          <span className="strategy-switch-label">当前策略 · v{selected.version}</span>
          <strong>{selected.name}</strong>
          <p>{selected.description}</p>
        </div>
        <div>
          <span className="strategy-switch-label">股票池</span>
          <p>{selected.universe}</p>
        </div>
      </div>
      <div className="strategy-switch-details">
        <div><SlidersHorizontal size={15}/><strong>核心参数</strong>
          {selected.parameters.map(p => <span key={p.key}>{p.name}：{p.default}{p.unit}</span>)}
        </div>
        <div><Database size={15}/><strong>数据条件</strong>
          {selected.requirements.map(k => <span key={k}>{requirementLabels[k] ?? k}</span>)}
        </div>
      </div>
      <div className="strategy-switch-footer">
        <Link href={`/strategies/${encodeURIComponent(selected.id)}`} className="inline-link">
          查看完整规则与参数 <ArrowUpRight size={14}/>
        </Link>
      </div>
        </div>
      </details>;

  function chooseStrategy(id: string) {
    if (!findStrategy(id) && !(mode==="screen" && id==="summary")) return;
    setSelectedId(id);
    // The URL persists selection across pages; do not persist an inactive
    // strategy as the default when the visitor opens the home page.
    const url = new URL(window.location.href);
    url.searchParams.set("strategy", id);
    window.history.replaceState(window.history.state, "", url.pathname + url.search + url.hash);
    window.dispatchEvent(new CustomEvent("a-share-strategy-change", { detail: id }));
  }

  return <>
    {mode==="screen" ? <header className="page-top screener-page-top">
      {screenHeader}
      <div className="screener-strategy-tools" role="group" aria-label="选股策略">
        {strategyPicker}
        {strategyState}
        {strategyContext}
        {refreshButton}
      </div>
      {screenActions}
    </header> :
    <section className="panel strategy-switch-panel" aria-label="策略选择">
      <div className="strategy-switch-top">
        <div>
          <div className="section-kicker">STRATEGY SELECTOR</div>
          <h2>{mode === "screen" ? "选股策略" : mode === "signals" ? "交易观察策略" : "筛选方法策略"}</h2>
          
        </div>
        {strategyState}
      </div>
      {mode!=="methodology"&&<div className="strategy-switch-footer">{refreshButton}</div>}
      {strategyPicker}
      {strategyContext}
    </section>}

    {showSummary ? <div className="strategy-view-enter">{summary}</div> : mode === "methodology"
      ? <StrategyMethodology key={selected.id} strategy={selected} technicalReady={technicalReady} qualityReady={qualityReady}/>
      : <>
          <div className={canShowLive ? "strategy-view-enter" : "strategy-inactive"} hidden={!canShowLive}>{children}</div>
          {!canShowLive && isTechnicalId(selected.id) &&
            <TechnicalScreen key={selected.id} id={selected.id} mode={mode} result={preloaded?.[selected.id]??unavailableResult} onRefresh={refreshResults} refreshing={refreshing}/>}
          {!canShowLive && selected.id==="quality_momentum_v0" && (qualityReady?<TechnicalScreen key={selected.id} id={selected.id} mode={mode} result={preloaded?.[selected.id]??unavailableResult} onRefresh={refreshResults} refreshing={refreshing}/>:<UnpublishedStrategyScreen mode={mode} detail={preloaded?.quality_momentum_v0.error??undefined}/>)}
          {!canShowLive && !isTechnicalId(selected.id) && selected.id!=="quality_momentum_v0" && <section key={selected.id} className="panel strategy-unavailable strategy-view-enter" aria-live="polite">
      <div className="section-kicker">STRATEGY DATA STATUS</div>
      <h2>{selected.name} · {mode === "screen" ? "选股结果" : "交易观察"}</h2>
      <p>尚未发布{mode === "screen" ? "每日筛选结果" : "交易观察信号"}。</p>
      <Link className="inline-link" href={`/strategies/${encodeURIComponent(selected.id)}`}>
        查看策略详情 <ArrowUpRight size={14}/>
      </Link>
    </section>}
        </>}
  </>;
}
