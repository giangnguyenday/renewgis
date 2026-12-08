import type {Layer} from './types';
import SharedLandCoverLegend from './SharedLandCoverLegend';
import {displayLegend} from './landcover';

export default function RasterLegend({layer,compact=false}:{layer:Layer;compact?:boolean}){
 if(layer.displayLegend)return <SharedLandCoverLegend layer={layer} compact={compact}/>;
 const ramp=layer.colorRamp as {value:number;color:string}[]|undefined;
 if(layer.rasterKind==='continuous'&&ramp?.length){
  const range=layer.valueRange||layer.validRange||[ramp[0].value,ramp[ramp.length-1].value];
  const minimum=range[0],maximum=range[1];
  const gradient=ramp.map(stop=>`${stop.color} ${100*(stop.value-minimum)/(maximum-minimum)}%`).join(',');
  return <div className={`continuous-raster-legend ${compact?'compact':''}`} aria-label={`${layer.valueLabel||layer.name} legend`}><div className="continuous-ramp" style={{background:`linear-gradient(to right,${gradient})`}}/><div className="continuous-labels"><span>{minimum}{layer.unit||''}</span><span>{maximum}{layer.unit||''}</span></div><p>{layer.valueMeaning||'Frequency of observed open water.'}</p>{layer.displayNote&&<p>{layer.displayNote}</p>}</div>;
 }
 return <div className={`categorical-raster-legend ${compact?'compact':''}`} aria-label={`${layer.name} legend`}>{displayLegend(layer).map((entry:any,index:number)=><span key={entry.value??index}><i style={{background:entry.color}}/>{entry.label||entry.name}</span>)}</div>;
}
