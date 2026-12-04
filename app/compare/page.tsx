import StockComparison from "@/components/stock-comparison";
import {comparisonDirectory,latestSnapshot,screeningRowsStatus} from "@/lib/data";
import {strategies} from "@/lib/strategies";
import {technicalPublication} from "@/lib/technical-publication";
import {qualityPublication} from "@/lib/quality-publication";
import {preloadStrategyResults} from "@/lib/strategy-screen-data";
import {comparisonCandidates} from "@/lib/comparison-candidates";
export const metadata={title:"股票对比"};
export const dynamic="force-dynamic";
export default async function ComparePage({searchParams}:{searchParams:Promise<{codes?:string}>}){
  const [{codes},directory,{snapshot,error},technical,quality]=await Promise.all([searchParams,comparisonDirectory(),latestSnapshot(),technicalPublication(),qualityPublication()]);
  const selected=[...new Set((typeof codes==="string"?codes:"").split(",").filter(c=>/^\d{6}\.(SH|SZ|BJ)$/.test(c)))].slice(0,5);
  const publishedCount=snapshot?.metrics.rows_published;
  const expectedRows=snapshot?.metrics.screen_scope==="all_sh_sz_mainboard"&&typeof publishedCount==="number"&&Number.isSafeInteger(publishedCount)&&publishedCount>=0?publishedCount:undefined;
  const netnet=snapshot?await screeningRowsStatus(snapshot.trade_date,"netnet_v1",expectedRows):{rows:[],error:error??"暂无已发布结果"};
  const {stocks,groups}=comparisonCandidates(strategies,directory.stocks,netnet,preloadStrategyResults(snapshot?.trade_date??null,technical,quality));
  return <main className="page-container"><div className="page-top"><div><h1>股票对比</h1></div></div><StockComparison key={selected.join(",")} initialCodes={selected} stocks={stocks} groups={groups} day={snapshot?.trade_date??null} directoryError={directory.error}/></main>;
}
