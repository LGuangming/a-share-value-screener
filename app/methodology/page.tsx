import StrategySwitch from "@/components/strategy-switch";
import {technicalPublication} from "@/lib/technical-publication";
import {qualityPublication} from "@/lib/quality-publication";
export const dynamic="force-dynamic";

export const metadata = {title:"筛选方法"};

type Query = {strategy?: string};
export default async function MethodologyPage({searchParams}:{searchParams:Promise<Query>}){
  const query = await searchParams;
  const [technical,quality]=await Promise.all([technicalPublication(),qualityPublication()]);
  return <main className="page-container">
    <div className="page-top"><div>
      <div className="eyebrow">METHODOLOGY / MULTI-STRATEGY RESEARCH</div>
      <h1>筛选方法</h1>
      <p className="page-lead">查看策略条件、指标口径与筛选步骤。</p>
    </div></div>
    <StrategySwitch mode="methodology" requestedId={query.strategy} technicalReady={technical.state==="ready"} qualityReady={quality.state==="ready"}/>
  </main>;
}
