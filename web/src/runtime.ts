import type {Catalogue, Layer, TerritoryId} from './types';
import {inspectStaticRaster} from './staticRaster';

const backend=(import.meta.env.VITE_API_BASE_URL||'').trim().replace(/\/$/,'');
export const IS_STATIC=import.meta.env.MODE==='pages'&&!backend;
export const IS_PAGES=import.meta.env.MODE==='pages';
export const publicAssetUrl=(path:string)=>`${import.meta.env.BASE_URL}${path.replace(/^\//,'')}`;

/** Resolve app-owned links without changing external source or attribution URLs. */
export function apiHref(value:string):string {
 if(!value.startsWith('/api/'))return value;
 if(!IS_STATIC)return backend?`${backend}${value}`:value;
 const url=new URL(value,window.location.origin),path=url.pathname;
 if(path.startsWith('/api/data/'))return publicAssetUrl(`research/data/${path.slice('/api/data/'.length)}`);
 if(path==='/api/access-report')return publicAssetUrl('research/access-report.json');
 const analysis=path.match(/^\/api\/analysis\/(analysis-[a-f0-9]+)(?:\/(export|aoi|province-aoi))?$/);
 if(analysis){
  const suffix=analysis[2]==='export'?`.${url.searchParams.get('format')||'json'}`:analysis[2]==='aoi'?'.aoi.geojson':analysis[2]==='province-aoi'?'.province-aoi.geojson':'.json';
  return publicAssetUrl(`research/analyses/${analysis[1]}${suffix}`);
 }
 return value;
}

export function resolveResearchUrls<T>(value:T):T {
 if(typeof value==='string')return apiHref(value) as T;
 if(Array.isArray(value))return value.map(resolveResearchUrls) as T;
 if(value&&typeof value==='object')return Object.fromEntries(Object.entries(value).map(([key,item])=>[key,resolveResearchUrls(item)])) as T;
 return value;
}

async function readJson<T=any>(url:string,options?:RequestInit):Promise<T>{
 const response=await fetch(url,options);
 const body=await response.json().catch(()=>({detail:IS_STATIC?'This published research file could not be read. Try reloading the map.':'Server returned an unreadable response.'}));
 if(!response.ok||body?.detail&&typeof body.detail==='string'&&!body.type&&!body.layers)throw new Error(typeof body.detail==='string'?body.detail:body.detail?.message||body.error||JSON.stringify(body.detail)||`Request failed (${response.status})`);
 return body;
}

const catalogues=new Map<TerritoryId,Catalogue>();
async function staticCatalogue(territory:TerritoryId,signal?:AbortSignal|null):Promise<Catalogue>{
 const known=catalogues.get(territory);if(known)return known;
 const data=resolveResearchUrls(await readJson<Catalogue>(publicAssetUrl(`research/catalog-${territory}.json`),{signal}));
 catalogues.set(territory,data);return data;
}

export async function requestJson<T=any>(value:string,options?:RequestInit):Promise<T>{
 if(!IS_STATIC){const result=await readJson<T>(apiHref(value),options);return backend?resolveResearchUrls(result):result;}
 const url=new URL(value,window.location.origin),territory=(url.searchParams.get('territory')||'pre2025') as TerritoryId;
 if(url.pathname==='/api/catalog')return await staticCatalogue(territory,options?.signal) as T;
 if(url.pathname==='/api/health'){
  const catalogue=await staticCatalogue(territory,options?.signal);
  return {status:'ok',staticMode:true,aiConfigured:false,aiStatus:'AI is available in the local research app',readyLayers:catalogue.layers.filter(layer=>layer.acquisition==='ready').map(layer=>layer.id)} as T;
 }
 if(url.pathname==='/api/administrative/analysis'){
  const request=JSON.parse(String(options?.body||'{}'));
  if(!['pre2025','post2025'].includes(request.territory)||typeof request.unitId!=='string')throw new Error('Choose a district or commune on the map.');
  const result=await readJson(publicAssetUrl(`research/administrative/${request.territory}/${request.unitId.replace(/[^A-Za-z0-9_-]/g,'_')}.json`),{signal:options?.signal});
  return resolveResearchUrls(result) as T;
 }
 if(url.pathname==='/api/inspect'){
  const catalogue=await staticCatalogue(territory,options?.signal);
  const layer=catalogue.layers.find(item=>item.id===url.searchParams.get('layerId')) as Layer|undefined;
  if(!layer?.staticRaster)throw new Error('Individual records are available in the local research app. This public map publishes count grids.');
  return await inspectStaticRaster(layer,catalogue,Number(url.searchParams.get('lng')),Number(url.searchParams.get('lat')),options?.signal) as T;
 }
 if(url.pathname==='/api/insights'||url.pathname==='/api/analysis')throw new Error('AI and custom-area analysis are available in the local research app. Select a district or commune to read its published comparison.');
 if(url.pathname.startsWith('/api/features/'))throw new Error('Individual records are available in the local research app. The public map shows source count grids.');
 return resolveResearchUrls(await readJson<T>(apiHref(value),options));
}
