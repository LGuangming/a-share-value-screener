// Public serializable research contract; no database or credentials in client code.
import type {UnifiedFinancialRow} from "./unified-financial-reader";

export type ShadowIdentity={snapshotId:string;sourceSha:string;asof:string;marketDate:string;formulaVersion:string;displayMode?:"standardized"};
export type ShadowSecurity={scope:"both_codes"|"fin21_only_code";listing_hint:string;list_status:string|null;list_date:string|null;delist_date:string|null;stock_basic_version_ids:number[];listing_certified:false};
export type ShadowRow=UnifiedFinancialRow & {security:ShadowSecurity};
export type ShadowDetail=
  | {state:"ready";identity:ShadowIdentity;row:ShadowRow}
  | {state:"disabled"|"unavailable"|"not_covered"};
export type ShadowScreenRow={code:string;price:number|null;pb:number|null;providerPe:number|null;
  independentPe:number|null;ncav:number|null;ncavStatus:string;parentProfitTtm:number|null;profitStatus:string;
  period:string|null};
export type ShadowScreen=
  | {state:"ready";identity:ShadowIdentity;rows:ShadowScreenRow[]}
  | {state:"disabled"|"unavailable"|"not_covered"|"date_mismatch"};
