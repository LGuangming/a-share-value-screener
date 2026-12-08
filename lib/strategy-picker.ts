export type StrategyPickerOption={id:string;name:string;family:string;description?:string};
export type StrategyPickerGroup={family:string;options:StrategyPickerOption[]};

/** Registry metadata, not a fixed set of strategy IDs, determines the groups. */
export function groupStrategyOptions(options:readonly StrategyPickerOption[],query:string):StrategyPickerGroup[]{
  const tokens=query.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
  const groups=new Map<string,StrategyPickerOption[]>();
  for(const option of options){
    const family=option.family.trim()||"其他策略";
    const searchable=[option.id,option.name,family,option.description??""].join(" ").toLocaleLowerCase();
    if(!tokens.every(token=>searchable.includes(token)))continue;
    const group=groups.get(family);
    if(group)group.push(option);else groups.set(family,[option]);
  }
  return Array.from(groups,([family,options])=>({family,options}));
}
