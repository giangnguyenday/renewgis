import type {Layer} from './types';

export const LAND_COVER_IDS=['historical-landuse-zenodo','esa-worldcover'];
export const isLandCover=(id:string)=>LAND_COVER_IDS.includes(id);

export function exclusiveLandCoverVisibility(ids:string[],preferred='esa-worldcover'):string[]{
 const active=ids.filter(isLandCover);
 const keep=active.includes(preferred)?preferred:active[0];
 return [...new Set(ids)].filter(id=>!isLandCover(id)||id===keep);
}

export function showLayer(visible:string[],id:string):string[]{
 return exclusiveLandCoverVisibility([...visible.filter(value=>value!==id),id],id);
}

export function toggleLayer(visible:string[],id:string):string[]{
 return visible.includes(id)?visible.filter(value=>value!==id):showLayer(visible,id);
}

export function displayLegend(layer:Layer):any[]{
 return layer.displayLegend||layer.legend||layer.classes||[];
}

export function displayClassColor(layer:Layer|undefined,value:number|string,fallback?:string):string|undefined{
 const group=layer?.displayClassGroups?.[String(value)];
 return layer?.displayLegend?.find((entry:any)=>String(entry.value)===String(group))?.color||fallback;
}
