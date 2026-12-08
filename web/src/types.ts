import type { Geometry, Feature, FeatureCollection } from 'geojson';
import {requestJson} from './runtime';
export interface Layer {
  id: string; name: string; cluster: string; importance: number;
  acquisition: string; capabilities?: {canRender:boolean;canInspect:boolean;canAnalyze:boolean};
  canRender?:boolean; canInspect?:boolean; canAnalyze?:boolean;
  source_url?:string; raw_asset_url?:string; observation_period?:string; release_version?:string;
  license?:string; coverage?:string; dataNature?:string; data_nature?:string;
  description?:string; limitations?:string[]|string; bounds?:number[];
  geojsonUrl?:string; imageUrl?:string; imageCoordinates?:number[][]; tilesUrl?:string;
  render?:Record<string,any>; legend?:{label:string;color:string;value?:number|string}[];
  [key:string]:any;
}
export type TerritoryId = 'pre2025'|'post2025';
export interface TerritoryProfile {
  id: TerritoryId;
  name: string;
  label: string;
  description: string;
  boundaryUrl: string;
  boundaryPath?: string;
  bounds: number[];
  attribution?: string;
  nationalProvinceCount?: number;
  source_url?: string;
  geometryYear?: string;
}
export interface Catalogue { sources:Layer[]; layers:Layer[]; territory?:TerritoryProfile; territories?:TerritoryProfile[]; [key:string]:any }
export type Scope = 'study'|'drawn'|'viewport'|'administrative';
export interface AreaStatistics {
  count?: number|null;
  areaKm2?: number|null;
  coveragePercent?: number|null;
  notes?: string[];
  mean?: number|null;
  min?: number|null;
  max?: number|null;
  unit?: string;
  classes?: {value:number;label:string;color?:string;areaKm2:number;sharePercent:number|null}[];
  [key:string]:any;
}
export interface AreaComparisonLayer {
  id:string;name:string;period?:string;kind:'points'|'raster'|'continuous';
  unit:AreaStatistics;province:AreaStatistics;sharePercent:number|null;
  status:'available'|'partial'|'unavailable';notes:string[];
}
export interface AreaComparison {
  unit:{id:string;unitId?:string;name:string;type?:string;areaKm2:number};
  province:{id:string;name:string;areaKm2:number};
  layers:AreaComparisonLayer[];
}
export type SelectedFeature = {layerId:string; feature:Feature; values?:any};
export type Evidence = Record<string,any>;
export type { Geometry, Feature, FeatureCollection };
export function capable(l:Layer,key:'canRender'|'canInspect'|'canAnalyze') { return l.capabilities?.[key] ?? l[key] ?? false; }
export function list(value:any):string[] { return Array.isArray(value)?value:value?[String(value)]:[]; }
export function pretty(value:any):string { if(value===null||value===undefined||value==='')return 'Not recorded'; if(typeof value==='object')return JSON.stringify(value); return String(value); }
export function compactName(l:Layer) { return l.id==='zenodo-crater-predictions'?'Historical crater detections':l.id==='esa-worldcover'?'ESA WorldCover':l.name.replace(/ — /g,' · '); }
export function territoryUrl(url:string, territory:TerritoryId):string {
  const target=new URL(url,window.location.origin);
  target.searchParams.set('territory',territory);
  return target.pathname+target.search;
}
export async function api<T=any>(url:string,options?:RequestInit):Promise<T> {
  return requestJson<T>(url,options);
}
export function download(data:any,name:string,type='application/json') {const url=URL.createObjectURL(new Blob([typeof data==='string'?data:JSON.stringify(data,null,2)],{type}));const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
