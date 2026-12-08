import type {Layer} from './types';
import {displayLegend} from './landcover';

export default function SharedLandCoverLegend({layer,compact=false}:{layer:Layer;compact?:boolean}){
 return <div className={`shared-landcover-legend ${compact?'compact':''}`} aria-label="Shared land-cover legend">
  <div className="shared-landcover-colors">{displayLegend(layer).map((entry:any)=><span key={entry.value} title={entry.description||entry.label}><i style={{background:entry.color}}/><span>{entry.label}</span>{entry.sourceOnly&&<small title={entry.sourceOnly==='historical'?'Not separately mapped by WorldCover':'Not separately mapped by the historical source'}>{entry.sourceOnly==='historical'?'H':'W'}</small>}</span>)}</div>
  <p>H: historical only · W: WorldCover only, as separate classes.</p>
  <p>{layer.displayLegendNote||'Shared broad display groups. Original source classes and map dates differ.'}</p>
 </div>;
}
