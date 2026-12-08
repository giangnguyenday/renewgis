import {AlertCircle,ArrowRight,Download,Play,Sparkles,X} from 'lucide-react';
import {compactName,type AreaComparison,type AreaComparisonLayer,type Evidence,type Layer} from './types';
import {displayClassColor} from './landcover';
import {IS_STATIC,apiHref} from './runtime';

export const AREA_RESEARCH_IDS=['npa-us-bombing-quang-tri','zenodo-crater-predictions','historical-landuse-zenodo','esa-worldcover','jrc-water-occurrence','jrc-water-transitions','jrc-tropical-moist-forest'];
const number=(value:number|null|undefined,digits=2)=>typeof value==='number'&&Number.isFinite(value)?new Intl.NumberFormat('en',{maximumFractionDigits:digits}).format(value):'No data';
const percent=(value:number|null|undefined)=>typeof value==='number'&&Number.isFinite(value)?`${value>0&&value<.01?'<0.01':number(value)}%`:'Not known';
const name=(layer:AreaComparisonLayer)=>compactName({...layer,cluster:'',importance:1,acquisition:'ready'});

function ComparisonLayer({layer,sourceLayer,expanded=false}:{layer:AreaComparisonLayer;sourceLayer?:Layer;expanded?:boolean}){
 const classes=Array.from(new Map([...(layer.province.classes||[]),...(layer.unit.classes||[])].map(category=>[category.value,category])).values());
 const point=layer.kind==='points',continuous=layer.kind==='continuous';
 const unitNotes=layer.unit.notes||[],provinceNotes=layer.province.notes||[];
 const commonNotes=[...new Set([...unitNotes.filter(note=>provinceNotes.includes(note)),...(layer.notes||[]).filter(note=>!unitNotes.includes(note)&&!provinceNotes.includes(note))])];
 return <section className="area-layer-summary">
  <div className="area-layer-title"><h3>{name(layer)}</h3>{layer.status!=='available'&&<span className="area-coverage-status"><AlertCircle size={11}/>{layer.status==='unavailable'?'No coverage':point&&layer.unit.coveragePercent==null?'Coverage not known':'Partial coverage'}</span>}</div>
  {layer.period&&<p className="area-period">{layer.period}</p>}
  <div className="area-comparison-values"><div><span>Selected area</span><strong>{point?number(layer.unit.count,0):continuous?(typeof layer.unit.mean==='number'?percent(layer.unit.mean):'No data'):number(layer.unit.areaKm2)}{typeof (point?layer.unit.count:continuous?layer.unit.mean:layer.unit.areaKm2)==='number'&&<small>{point?' records':continuous?'mean water frequency':' km² mapped'}</small>}</strong></div><div><span>Whole province</span><strong>{point?number(layer.province.count,0):continuous?(typeof layer.province.mean==='number'?percent(layer.province.mean):'No data'):number(layer.province.areaKm2)}{typeof (point?layer.province.count:continuous?layer.province.mean:layer.province.areaKm2)==='number'&&<small>{point?' records':continuous?'mean water frequency':' km² mapped'}</small>}</strong></div></div>
  {layer.sharePercent!==null&&layer.sharePercent!==undefined&&<p className="area-share">{percent(layer.sharePercent)} of the province’s {point?'available records':'mapped area'} is in this area.</p>}
  {continuous&&<p className="area-comparison-note">Average over observed pixels, including valid pixels with no detected open water. This is not the proportion of land covered by water today.</p>}
  {!point&&<p className="area-coverage">Map coverage: <b>{percent(layer.unit.coveragePercent)}</b> of this area · <b>{percent(layer.province.coveragePercent)}</b> of the province.</p>}
  {point&&typeof layer.unit.coveragePercent==='number'&&<p className="area-coverage">Imagery coverage: <b>{percent(layer.unit.coveragePercent)}</b> of this area · <b>{percent(layer.province.coveragePercent)}</b> of the province.</p>}
  {!point&&!continuous&&classes.length>0&&<details className="area-class-breakdown" open={expanded||undefined}><summary>Land-cover breakdown</summary><p>Original source classes are retained. Each percentage uses valid labels in its own column.</p><table><thead><tr><th>Class</th><th>Selected area</th><th>Province</th></tr></thead><tbody>{classes.map(category=>{
   const unit=layer.unit.classes?.find(item=>item.value===category.value);
   const province=layer.province.classes?.find(item=>item.value===category.value);
   return <tr key={category.value}><th><i style={{background:displayClassColor(sourceLayer,category.value,category.color)||'#b8c2a9'}}/>{category.label}</th><td>{unit?`${number(unit.areaKm2)} km²`:'No data'}<small>{unit?percent(unit.sharePercent):'—'}</small></td><td>{province?`${number(province.areaKm2)} km²`:'No data'}<small>{province?percent(province.sharePercent):'—'}</small></td></tr>;
  })}</tbody></table></details>}
  {(unitNotes.length>0||provinceNotes.length>0||commonNotes.length>0)&&<details className="area-source-notes"><summary>Coverage and source notes</summary>{unitNotes.filter(note=>!provinceNotes.includes(note)).map((note,index)=><p key={`unit-${index}`}><b>Selected area:</b> {note}</p>)}{provinceNotes.filter(note=>!unitNotes.includes(note)).map((note,index)=><p key={`province-${index}`}><b>Province:</b> {note}</p>)}{commonNotes.map((note,index)=><p key={index}>{note}</p>)}</details>}
 </section>;
}

function ComparisonBody({comparison,layers=[],expanded=false}:{comparison:AreaComparison;layers?:Layer[];expanded?:boolean}){
 return <><div className="area-overview"><div><span>Selected area</span><strong>{number(comparison.unit.areaKm2)} <small>km²</small></strong></div><div><span>Province</span><strong>{number(comparison.province.areaKm2)} <small>km²</small></strong></div></div><p className="area-comparison-note">The same source and calculation are used for both columns. Dates and coverage vary by layer.</p>{[...comparison.layers].sort((a,b)=>AREA_RESEARCH_IDS.indexOf(a.id)-AREA_RESEARCH_IDS.indexOf(b.id)).map(layer=><ComparisonLayer key={layer.id} layer={layer} sourceLayer={layers.find(source=>source.id===layer.id)} expanded={expanded}/>)}</>;
}

export default function AdministrativeSummary({unitName,unitLabel,layers,evidence,busy,error,onClear,onAnalysis,onInsights,onRetry}:{unitName:string;unitLabel:string;layers:Layer[];evidence:Evidence|null;busy:boolean;error:string;onClear:()=>void;onAnalysis:()=>void;onInsights:()=>void;onRetry:()=>void}){
 const comparison=evidence?.comparison as AreaComparison|undefined;
 return <div className="administrative-summary" aria-busy={busy}>
  <div className="section-intro"><div className="intro-label"><span>SELECTED {unitLabel.toUpperCase()}</span><button className="text-button" aria-label="Clear selected area" onClick={onClear}>Clear<X size={12}/></button></div><h2>{comparison?.unit.name||unitName}</h2><p className="editorial">Compare this area with the whole province across the available research layers.</p></div>
  {busy&&<div className="area-loading" role="status"><span className="spinner"/><div>Reading this area and the province…<small>The first comparison can take a little longer.</small></div></div>}
  {error&&<div className="notice error" role="alert"><AlertCircle size={15}/><div>{error}<button className="text-button" onClick={onRetry}>Try again<ArrowRight size={12}/></button></div></div>}
  {!comparison&&!busy&&!error&&<button className="secondary-button" onClick={onRetry}>Read area data<ArrowRight size={13}/></button>}
  {comparison&&!busy&&<><div className="area-summary-actions"><button className="primary-button" onClick={onAnalysis}>Open analysis<ArrowRight size={14}/></button>{!IS_STATIC&&<button className="secondary-button" onClick={onInsights}><Sparkles size={13}/>AI insights</button>}</div><ComparisonBody comparison={comparison} layers={layers}/><p className="muted">Prepared research layers are included. Missing data is not treated as zero or as evidence of land safety.</p></>}
 </div>;
}

export function AdministrativeAnalysis({unitName,layers,selectedLayers,evidence,stale,busy,error,onLayerToggle,onRun,onInsights}:{unitName:string;layers:Layer[];selectedLayers:string[];evidence:Evidence|null;stale:boolean;busy:boolean;error:string;onLayerToggle:(id:string)=>void;onRun:()=>void;onInsights:()=>void}){
 const comparison=evidence?.comparison as AreaComparison|undefined;
 const analysisId=evidence?.analysisId||evidence?.id;
 return <><div className="section-intro"><span className="eyebrow">AREA AND PROVINCE</span><h2>Compare {unitName}</h2><p>Use the selected administrative boundary to compare available research data with the whole province.</p></div><div className="analysis-setup">{IS_STATIC?<p className="area-comparison-note">This published comparison includes all seven prepared research sources. Use the local app to calculate a different selection.</p>:<><div className="subheading"><h3>Choose layers</h3><span className="micro">{selectedLayers.length} SELECTED</span></div>{layers.map(layer=><label className="analysis-input" key={layer.id}><input type="checkbox" checked={selectedLayers.includes(layer.id)} onChange={()=>onLayerToggle(layer.id)}/><span>{compactName(layer)}<small>{layer.observation_period}</small></span></label>)}</>}<div className="analysis-scope"><span className="micro">CHOSEN AREA</span><strong>{unitName}</strong><p>Calculations use the source boundary, cropped to the selected province. Panning the map does not change this area.</p></div><button className="primary-button" disabled={busy||!selectedLayers.length} onClick={onRun}>{busy?<span className="spinner"/>:<Play size={14}/>} {busy?'Reading comparison…':IS_STATIC?'Read published comparison':'Run area analysis'}<ArrowRight size={14}/></button>{error&&<div className="notice error" role="alert"><AlertCircle size={15}/><div>{error}</div></div>}</div>
  {comparison&&<div className="analysis-results">{stale&&<div className="notice stale"><AlertCircle size={15}/><div>The chosen layers have changed. Run area analysis to update these results.</div></div>}<div className="subheading"><h3>Area compared with province</h3><span className="badge">{stale?'Outdated':'Complete'}</span></div><ComparisonBody comparison={comparison} layers={layers}/><div className="info-section"><h3>How to read this comparison</h3><p>These are separate summaries of each source. Historical and modern land-cover classes differ; their differences are not a measured land-use trend.</p><details className="area-source-notes"><summary>Calculation and coverage notes</summary>{evidence?.caveats?.map((note:string,index:number)=><p key={index}>{note}</p>)}</details></div><div className="export-actions">{['json','csv','geojson'].map(format=><a key={format} href={apiHref(`/api/analysis/${analysisId}/export?format=${format}`)} download><Download size={12}/>{format.toUpperCase()}</a>)}</div>{!IS_STATIC&&<button className="secondary-button" disabled={stale||busy} onClick={onInsights}><Sparkles size={14}/>Ask AI about this area<ArrowRight size={14}/></button>}</div>}
 </>;
}
