import {useEffect,useRef,useState} from 'react';
import maplibregl, {type Map as GLMap, type GeoJSONSource} from 'maplibre-gl';
import type {Feature, FeatureCollection, Geometry} from 'geojson';
import {Plus,Minus,LocateFixed,MousePointer2,Scan,SquareDashedMousePointer,X,Layers2,AlertCircle,Map as MapIcon} from 'lucide-react';
import {type Layer,type SelectedFeature,type TerritoryProfile,capable,compactName} from './types';
import SharedLandCoverLegend from './SharedLandCoverLegend';
import RasterLegend from './RasterLegend';
import {IS_STATIC} from './runtime';
const empty:FeatureCollection={type:'FeatureCollection',features:[]};
const usesPointIndex=(layer:Layer)=>['crater-index','point-index'].includes(layer.render?.type);
const inspectableRaster=(layer:Layer)=>capable(layer,'canInspect')&&Boolean(layer.rasterPath);
const drawing=(a:number[],b:number[]):Feature=>({type:'Feature',properties:{label:'User-drawn analysis area'},geometry:{type:'Polygon',coordinates:[[[a[0],a[1]],[b[0],a[1]],[b[0],b[1]],[a[0],b[1]],[a[0],a[1]]]]}});
const collapseAttribution=(m:GLMap)=>{const node=m.getContainer().querySelector('details.maplibregl-ctrl-attrib');node?.classList.remove('maplibregl-compact-show');node?.removeAttribute('open');};
const fallback:maplibregl.StyleSpecification={version:8,sources:{},layers:[{id:'background',type:'background',paint:{'background-color':'#171b1c'}}]};
export default function ResearchMap({territory,selectedLayerId,layers,visible,opacity,order,fitId,aoi,onAoi,onViewport,onInspect,support,onReady,selectedAdministrativeUnit,onAdministrativeSelect,onAdministrativeClear}:{territory?:TerritoryProfile;selectedLayerId?:string;layers:Layer[];visible:string[];opacity:Record<string,number>;order:string[];fitId:string|null;aoi:Geometry|null;onAoi:(x:Geometry|null)=>void;onViewport:(x:Geometry)=>void;onInspect:(x:SelectedFeature)=>void;support:FeatureCollection|null;onReady?:(map:GLMap)=>void;selectedAdministrativeUnit?:Feature|null;onAdministrativeSelect?:(feature:Feature)=>void;onAdministrativeClear?:()=>void}) {
 const container=useRef<HTMLDivElement>(null),mapRef=useRef<GLMap|null>(null), latest=useRef({layers,visible,order,selectedLayerId,onAoi,onViewport,onInspect,onAdministrativeSelect});
 latest.current={layers,visible,order,selectedLayerId,onAoi,onViewport,onInspect,onAdministrativeSelect};
 const [ready,setReady]=useState(false),[draw,setDraw]=useState(false),[drawStarted,setDrawStarted]=useState(false),[coords,setCoords]=useState(''),[error,setError]=useState(''),[basemap,setBasemap]=useState(true),[loadStatus,setLoadStatus]=useState<Record<string,string>>({}),[zoom,setZoom]=useState(9);
 const [selectAdministrative,setSelectAdministrative]=useState(Boolean(onAdministrativeSelect));
 const administrativeLayer=layers.find(layer=>layer.render?.type==='administrative-boundary'&&capable(layer,'canRender'));
 const administrativeAvailable=Boolean(administrativeLayer&&onAdministrativeSelect);
 const administrativeMode=selectAdministrative&&administrativeAvailable&&!draw;
 const administrativeModeRef=useRef(administrativeMode);administrativeModeRef.current=administrativeMode;
 const administrativeRecords=useRef(new Map<string,Feature>());
 const unitLabel=territory?.id==='post2025'?'commune':'district';
 const [displayNotes,setDisplayNotes]=useState<Record<string,string>>({});
 const pointAbort=useRef<AbortController|null>(null),attrRef=useRef<maplibregl.AttributionControl|null>(null);
 const mapBoundary=layers.find(l=>l.displayClip?.boundaryUrl)?.displayClip;
 const boundaryLabel=territory?.name||(mapBoundary?`${mapBoundary.boundaryName||'Quảng Trị province'}${mapBoundary.boundaryYear?` · ${mapBoundary.boundaryYear}`:''}`:'Historical imagery study area');
 const limitedLayers=layers.filter(layer=>visible.includes(layer.id)&&layer.territoryCoverage?.status==='limited');
 const visibleLandCover=layers.find(layer=>visible.includes(layer.id)&&layer.displayLegend);
 const drawRef=useRef(false),corner=useRef<number[]|null>(null);drawRef.current=draw;
 const fit=(id?:string|null)=> {const m=mapRef.current;const choices=id?latest.current.layers.filter(l=>l.id===id):latest.current.layers.filter(l=>capable(l,'canRender'));const bounds=!id&&territory?.bounds?[territory.bounds]:choices.map(l=>l.bounds||l.render?.bounds).filter((b:any)=>Array.isArray(b)&&b.length===4);if(m&&bounds.length)m.fitBounds([[Math.min(...bounds.map((b:any)=>b[0])),Math.min(...bounds.map((b:any)=>b[1]))],[Math.max(...bounds.map((b:any)=>b[2])),Math.max(...bounds.map((b:any)=>b[3]))]],{padding:Math.min(55,m.getContainer().clientWidth*.08),duration:900,maxZoom:14});};
 useEffect(()=>{
  if(!container.current)return;
  const m=new maplibregl.Map({container:container.current,style:fallback,center:[106.96,16.76],zoom:9,attributionControl:false,maxZoom:19});mapRef.current=m;
  attrRef.current=new maplibregl.AttributionControl({compact:true,customAttribution:'© OpenFreeMap · © OpenMapTiles · © OpenStreetMap contributors'});m.addControl(attrRef.current,'bottom-right');collapseAttribution(m);m.addControl(new maplibregl.ScaleControl({maxWidth:100,unit:'metric'}),'bottom-left');
  const reportViewport=()=>{const b=m.getBounds();latest.current.onViewport(drawing([b.getWest(),b.getSouth()],[b.getEast(),b.getNorth()]).geometry);};
  m.on('load',()=>{
    m.addLayer({id:'base-anchor',type:'background',paint:{'background-color':'#171b1c','background-opacity':0}});
    m.addSource('selection',{type:'geojson',data:empty});m.addLayer({id:'selection-fill',source:'selection',type:'fill',paint:{'fill-color':'#c8d6c8','fill-opacity':0.1}});m.addLayer({id:'selection-line',source:'selection',type:'line',paint:{'line-color':'#e5e7dc','line-width':1.5,'line-dasharray':[3,2]}});
    m.addSource('administrative-selection',{type:'geojson',data:empty});m.addLayer({id:'administrative-selection-fill',source:'administrative-selection',type:'fill',paint:{'fill-color':'#e5bd78','fill-opacity':0.17}},'selection-fill');m.addLayer({id:'administrative-selection-line',source:'administrative-selection',type:'line',paint:{'line-color':'#ffe0a8','line-width':2.3,'line-opacity':0.95}},'selection-fill');
    m.addSource('support',{type:'geojson',data:empty});m.addLayer({id:'support-fill',source:'support',type:'fill',filter:['==',['geometry-type'],'Polygon'],paint:{'fill-color':'#facc15','fill-opacity':0.14}});m.addLayer({id:'support-line',source:'support',type:'line',paint:{'line-color':'#facc15','line-width':1}});m.addLayer({id:'support-points',source:'support',type:'circle',filter:['==',['geometry-type'],'Point'],paint:{'circle-color':'#fff6a4','circle-radius':4,'circle-stroke-color':'#171717','circle-stroke-width':1}});
    // Basemap is a separate display reference; analytics always use local canonical inputs.
    fetch('https://tiles.openfreemap.org/styles/dark').then(r=>{if(!r.ok)throw Error('Basemap unavailable');return r.json();}).then(style=>{
      if(!mapRef.current)return;
      if(style.glyphs)m.setGlyphs(style.glyphs);
      for(const [id,source] of Object.entries(style.sources))if(!m.getSource(`base-${id}`))m.addSource(`base-${id}`,source as any);
      for(const layer of style.layers){if(layer.type==='background')continue;const next={...layer,id:`base-${layer.id}`,source:layer.source?`base-${layer.source}`:undefined};try{m.addLayer(next,'base-anchor');}catch{/* icons with unavailable sprites are omitted */}}

    }).catch(()=>setError('Basemap unavailable. Research layers remain usable.'));
    setReady(true);reportViewport();onReady?.(m);
  });
  m.on('moveend',reportViewport);m.on('zoomend',()=>setZoom(m.getZoom()));
  m.on('mousemove',e=>{setCoords(`${e.lngLat.lat.toFixed(5)}° N  ${e.lngLat.lng.toFixed(5)}° E`);if(drawRef.current&&corner.current)(m.getSource('selection') as GeoJSONSource)?.setData(drawing(corner.current,[e.lngLat.lng,e.lngLat.lat]));});
  m.on('click',e=>{
    if(drawRef.current){const point=[e.lngLat.lng,e.lngLat.lat];if(!corner.current){corner.current=point;setDrawStarted(true);}else{const geom=drawing(corner.current,point).geometry;latest.current.onAoi(geom);corner.current=null;setDraw(false);setDrawStarted(false);}return;}
    if(administrativeModeRef.current){
      const hits=m.getLayer('administrative-pick-fill')?m.queryRenderedFeatures(e.point,{layers:['administrative-pick-fill']}):[];
      const hit=hits[0];
      if(hit){
        const id=String(hit.properties?.record_id??hit.id??'');
        const canonical=administrativeRecords.current.get(id);
        if(canonical)latest.current.onAdministrativeSelect?.(canonical);
      }
      return;
    }
    const inspectPixel=(layer:Layer)=>latest.current.onInspect({layerId:layer.id,feature:{type:'Feature',properties:{longitude:e.lngLat.lng,latitude:e.lngLat.lat},geometry:{type:'Point',coordinates:[e.lngLat.lng,e.lngLat.lat]}}});
    const selectedRaster=latest.current.layers.find(layer=>layer.id===latest.current.selectedLayerId&&latest.current.visible.includes(layer.id)&&inspectableRaster(layer));
    if(selectedRaster){inspectPixel(selectedRaster);return;}
    const ids=latest.current.visible.flatMap(id=>{
      const layer=latest.current.layers.find(layer=>layer.id===id);
      return layer?.render?.type==='administrative-boundary'
        ? [`${id}-labels`,`${id}-line`]
        : [`${id}-points`,`${id}-fill`,`${id}-grid-fill`];
    }).filter(id=>m.getLayer(id));
    const features=ids.length?m.queryRenderedFeatures([[e.point.x-5,e.point.y-5],[e.point.x+5,e.point.y+5]],{layers:ids}):[];
    if(features.length){const f=features[0];const id=f.layer.id.replace(/-(grid-fill|points|fill|labels|line)$/,'');latest.current.onInspect({layerId:id,feature:{type:'Feature',id:f.id,properties:f.properties,geometry:f.geometry}});}
    else{const raster=latest.current.order.map(id=>latest.current.layers.find(layer=>layer.id===id)).find(layer=>layer&&latest.current.visible.includes(layer.id)&&inspectableRaster(layer));if(raster)inspectPixel(raster);}
  });
  m.on('error',e=>{if(e.error?.message?.includes('Failed to fetch'))setError('A map resource could not load. Check its layer details.');});
  const observer=new ResizeObserver(()=>m.resize());observer.observe(container.current);
  return()=>{observer.disconnect();pointAbort.current?.abort();mapRef.current=null;m.remove();};
 },[]);
 useEffect(()=>{
  const m=mapRef.current;
  if(!ready||!m||!administrativeLayer||!onAdministrativeSelect)return;
  const url=administrativeLayer.render?.url||administrativeLayer.geojsonUrl;
  if(!url)return;
  const controller=new AbortController();
  administrativeRecords.current.clear();
  if(!m.getSource('administrative-pick')){
   m.addSource('administrative-pick',{type:'geojson',data:empty,promoteId:administrativeLayer.render?.idField||'record_id'});
   m.addLayer({id:'administrative-pick-fill',source:'administrative-pick',type:'fill',paint:{'fill-opacity':0}},'selection-fill');
  }
  fetch(url,{signal:controller.signal})
   .then(response=>{if(!response.ok)throw Error('Administrative areas unavailable');return response.json();})
   .then((data:FeatureCollection)=>{
    if(controller.signal.aborted||mapRef.current!==m)return;
    if(data.type!=='FeatureCollection'||!Array.isArray(data.features))throw Error('Invalid administrative area data');
    const features=data.features.filter(feature=>['Polygon','MultiPolygon'].includes(feature.geometry?.type));
    for(const feature of features){const id=feature.properties?.record_id??feature.id;if(id!==undefined&&id!==null)administrativeRecords.current.set(String(id),feature);}
    (m.getSource('administrative-pick') as GeoJSONSource)?.setData({...data,features});
   })
   .catch(error=>{if(error.name!=='AbortError')setError('Administrative areas could not load. Try reloading the map.');});
  return()=>controller.abort();
 },[ready,administrativeLayer?.render?.url,administrativeLayer?.geojsonUrl,Boolean(onAdministrativeSelect)]);
 useEffect(()=>{const m=mapRef.current;if(!ready||!m)return;for(const l of layers){if(!capable(l,'canRender')||m.getSource(l.id))continue;const render=l.render||{};const geo=l.geojsonUrl||render.url||render.geojsonUrl||l.display_url;const image=l.imageUrl||render.imageUrl||(render.type==='image'?render.url:undefined);const tiles=l.tilesUrl||render.tilesUrl;try{
   if(image&&(l.imageCoordinates||l.rasterCoordinates||render.coordinates)){m.addSource(l.id,{type:'image',url:image,coordinates:(l.imageCoordinates||l.rasterCoordinates||render.coordinates) as any});m.addLayer({id:`${l.id}-raster`,type:'raster',source:l.id,paint:{'raster-opacity':0.65,'raster-resampling':'nearest'}},'selection-fill');}
   else if(tiles||render.type==='raster'){m.addSource(l.id,{type:'raster',tiles:[tiles||render.url],tileSize:256});m.addLayer({id:`${l.id}-raster`,type:'raster',source:l.id,paint:{'raster-opacity':0.65,'raster-resampling':'nearest'}},'selection-fill');}
   else if(render.type==='administrative-boundary'&&geo){
     m.addSource(l.id,{type:'geojson',data:render.lineUrl||geo,promoteId:render.idField,attribution:l.attribution||l.name});
     m.addSource(`${l.id}-labels`,{type:'geojson',data:render.labelUrl||geo,promoteId:render.idField});
     m.addLayer({id:`${l.id}-line`,type:'line',source:l.id,paint:{'line-color':render.color||'#e5e3d6','line-width':['interpolate',['linear'],['zoom'],8,0.8,12,1.5],'line-opacity':0.85}},'selection-fill');
     m.addLayer({id:`${l.id}-labels`,type:'symbol',source:`${l.id}-labels`,layout:{'text-field':['get',render.labelField||'name'],'text-font':['Noto Sans Regular'],'text-size':['interpolate',['linear'],['zoom'],8,10,12,13],'text-padding':4,'text-max-width':8},paint:{'text-color':'#f4f1df','text-halo-color':'#161b18','text-halo-width':1.5}},'selection-fill');
   }
   else if(usesPointIndex(l)){
     m.addSource(l.id,{type:'geojson',data:empty,attribution:l.attribution||l.name});
     m.addSource(`${l.id}-grid`,{type:'geojson',data:render.gridUrl,attribution:l.attribution||l.name});
     m.addLayer({id:`${l.id}-grid-fill`,type:'fill',source:`${l.id}-grid`,...(render.staticGridOnly?{}:{maxzoom:12}),paint:{'fill-color':render.color||'#d7b480','fill-opacity':['interpolate',['linear'],['get','count'],0,0.03,50,0.09,150,0.22,400,0.48]}},'selection-fill');
     m.addLayer({id:`${l.id}-grid-line`,type:'line',source:`${l.id}-grid`,...(render.staticGridOnly?{}:{maxzoom:12}),paint:{'line-color':render.color||'#c6ad82','line-opacity':0.15,'line-width':0.4}},'selection-fill');
     m.addLayer({id:`${l.id}-points`,type:'circle',source:l.id,minzoom:12,paint:{'circle-color':render.color||['match',['get','value'],1,'#a3a3a3',2,'#d4d4d4',3,'#facc15',4,'#fb923c',5,'#60a5fa','#ddba87'],'circle-radius':['interpolate',['linear'],['zoom'],12,1.6,16,4.3],'circle-stroke-color':'#191b16','circle-stroke-width':0.3,'circle-opacity':0.8}},'selection-fill');
   }
   else if(geo){m.addSource(l.id,{type:'geojson',data:geo,promoteId:render.idField||'detection_id',attribution:l.attribution||l.license||l.name});m.addLayer({id:`${l.id}-fill`,type:'fill',source:l.id,filter:['==',['geometry-type'],'Polygon'],paint:{'fill-color':'#c8ad7b','fill-opacity':0.16}},'selection-fill');m.addLayer({id:`${l.id}-line`,type:'line',source:l.id,filter:['!=',['geometry-type'],'Point'],paint:{'line-color':'#c8ad7b','line-width':0.6}},'selection-fill');m.addLayer({id:`${l.id}-points`,type:'circle',source:l.id,filter:['==',['geometry-type'],'Point'],paint:{'circle-color':['match',['get','value'],1,'#a3a3a3',2,'#d4d4d4',3,'#facc15',4,'#fb923c',5,'#60a5fa','#ddba87'],'circle-radius':['interpolate',['linear'],['zoom'],8,1.2,12,2.3,16,5],'circle-opacity':0.8,'circle-stroke-color':'#272219','circle-stroke-width':0.3}},'selection-fill');}
   setLoadStatus(s=>({...s,[l.id]:'loading'}));
  }catch(e){setLoadStatus(s=>({...s,[l.id]:'failed'}));setError(`${l.name}: ${e instanceof Error?e.message:'map error'}`);}}
  if(attrRef.current)m.removeControl(attrRef.current);attrRef.current=new maplibregl.AttributionControl({compact:true,customAttribution:['© OpenFreeMap · © OpenMapTiles · © OpenStreetMap contributors',...layers.filter(l=>capable(l,'canRender')).map(l=>l.attribution||l.name)]});m.addControl(attrRef.current,'bottom-right');collapseAttribution(m);
  const displayBoundary=layers.find(l=>l.displayClip?.boundaryUrl)?.displayClip;
  const boundaryUrl=territory?.boundaryUrl||displayBoundary?.boundaryUrl||layers.find(l=>l.coverageUrl)?.coverageUrl;
  if(boundaryUrl&&!m.getSource('display-boundary')){m.addSource('display-boundary',{type:'geojson',data:boundaryUrl,attribution:territory?.attribution||displayBoundary?.attribution||'Published KH-9 imagery study area, Barthelme et al. (2024)'});m.addLayer({id:'display-boundary-line',type:'line',source:'display-boundary',paint:{'line-color':'#d8decf','line-width':1.2,'line-opacity':0.9,'line-dasharray':[4,3]}},'selection-fill');}
  const loaded=(e:any)=>{if(e.sourceId&&layers.some(l=>l.id===e.sourceId||`${l.id}-grid`===e.sourceId)&&e.isSourceLoaded)setLoadStatus(s=>({...s,[e.sourceId.replace(/-grid$/,'')]:'ready'}));};m.on('sourcedata',loaded);fit();return()=>{m.off('sourcedata',loaded);};
 },[layers,ready]);
 useEffect(()=>{const m=mapRef.current;if(!m||!ready)return;for(const l of layers){for(const suffix of ['fill','line','points','raster','grid-fill','grid-line','labels']){const id=`${l.id}-${suffix}`;if(!m.getLayer(id))continue;m.setLayoutProperty(id,'visibility',visible.includes(l.id)?'visible':'none');if(suffix.startsWith('grid-')){m.setPaintProperty(id,suffix==='grid-fill'?'fill-opacity':'line-opacity',suffix==='grid-fill'?['interpolate',['linear'],['get','count'],0,0.03*(opacity[l.id]??l.defaultOpacity??0.8),50,0.09*(opacity[l.id]??l.defaultOpacity??0.8),150,0.22*(opacity[l.id]??l.defaultOpacity??0.8),400,0.48*(opacity[l.id]??l.defaultOpacity??0.8)]:(opacity[l.id]??l.defaultOpacity??0.8)*0.18);continue;}const prop=suffix==='points'?'circle-opacity':suffix==='raster'?'raster-opacity':suffix==='line'?'line-opacity':suffix==='labels'?'text-opacity':'fill-opacity';m.setPaintProperty(id,prop,(opacity[l.id]??l.defaultOpacity??0.8)*(suffix==='fill'?0.2:1));}}for(const id of [...order].reverse())for(const suffix of ['fill','line','raster','points','grid-fill','grid-line','labels'])if(m.getLayer(`${id}-${suffix}`))m.moveLayer(`${id}-${suffix}`,'selection-fill');
  for(const layer of layers.filter(layer=>layer.render?.type==='administrative-boundary')){
    for(const suffix of ['line','labels'])if(m.getLayer(`${layer.id}-${suffix}`))m.moveLayer(`${layer.id}-${suffix}`,'selection-fill');
  }
  if(m.getLayer('display-boundary-line'))m.moveLayer('display-boundary-line','selection-fill');
  for(const id of ['administrative-selection-fill','administrative-selection-line'])if(m.getLayer(id))m.moveLayer(id,'selection-fill');
 },[layers,visible,opacity,order,ready]);
 useEffect(()=>{
  const map=mapRef.current;
  if(!map||!ready)return;
  const update=()=>{
   pointAbort.current?.abort();
   const pointLayers=latest.current.layers.filter(layer=>usesPointIndex(layer)&&!layer.render?.staticGridOnly&&latest.current.visible.includes(layer.id));
   if(!pointLayers.length||map.getZoom()<12){setDisplayNotes({});return;}
   const controller=new AbortController();
   pointAbort.current=controller;
   const bounds=map.getBounds();
   const params=new URLSearchParams({west:String(bounds.getWest()),south:String(bounds.getSouth()),east:String(bounds.getEast()),north:String(bounds.getNorth()),limit:'20000'});
   params.set('territory',territory?.id||'pre2025');
   for(const layer of pointLayers){
    fetch(`${layer.render!.pointsUrl}?${params}`,{signal:controller.signal})
     .then(response=>{if(!response.ok)throw Error('Point display failed');return response.json();})
     .then(data=>{
      if(controller.signal.aborted)return;
      (map.getSource(layer.id) as GeoJSONSource)?.setData(data);
      const note=data.metadata?.truncated?`${compactName(layer)}: showing 20,000 of ${Number(data.metadata.matchedCount).toLocaleString()} records. Zoom in to see all points.`:'';
      setDisplayNotes(notes=>({...notes,[layer.id]:note}));
     })
     .catch(error=>{if(error.name!=='AbortError')setDisplayNotes(notes=>({...notes,[layer.id]:`${compactName(layer)}: individual records could not load.`}));});
   }
  };
  update();
  map.on('moveend',update);
  return()=>{map.off('moveend',update);pointAbort.current?.abort();};
 },[ready,layers,visible]);
 useEffect(()=>{if(fitId)fit(fitId.split('|')[0]);},[fitId]);
 useEffect(()=>{if(ready)(mapRef.current?.getSource('selection') as GeoJSONSource)?.setData(aoi?{type:'Feature',properties:{},geometry:aoi}:empty);},[aoi,ready]);
 useEffect(()=>{if(ready)(mapRef.current?.getSource('administrative-selection') as GeoJSONSource)?.setData(selectedAdministrativeUnit||empty);},[selectedAdministrativeUnit,ready]);
 useEffect(()=>{if(ready&&mapRef.current)mapRef.current.getCanvas().style.cursor=draw?'crosshair':administrativeMode?'pointer':'';},[draw,administrativeMode,ready]);
 useEffect(()=>{if(ready)(mapRef.current?.getSource('support') as GeoJSONSource)?.setData(support||empty);},[support,ready]);
 useEffect(()=>{if(!mapRef.current||!ready)return;for(const l of mapRef.current.getStyle().layers||[])if(l.id.startsWith('base-'))mapRef.current.setLayoutProperty(l.id,'visibility',basemap?'visible':'none');},[basemap,ready]);
 return <div className={`map-workspace ${draw?'drawing':''}`}>
  <div ref={container} className="map-canvas" aria-label="Interactive research map of Quảng Trị" />
  <div className="map-heading"><span className="eyebrow">VIETNAM / RESEARCH ATLAS</span><h1>Quảng Trị</h1><p>Traces of war. Landscapes of change.</p></div>
  <div className="map-toolbar glass">{administrativeAvailable&&<button title={`Select ${unitLabel} to compare with province`} aria-label={`Select ${unitLabel}`} aria-pressed={administrativeMode} className={administrativeMode?'selected':''} onClick={()=>{setSelectAdministrative(true);setDraw(false);corner.current=null;setDrawStarted(false);}}><MapIcon size={17}/></button>}<button title="Inspect feature" aria-label="Inspect feature" aria-pressed={!draw&&!administrativeMode} className={!draw&&!administrativeMode?'selected':''} onClick={()=>{setSelectAdministrative(false);setDraw(false);corner.current=null;setDrawStarted(false);}}><MousePointer2 size={17}/></button><span/><button title={IS_STATIC?'Custom areas are available in the local research app':'Draw analysis area (two corners)'} disabled={IS_STATIC} aria-label="Draw analysis area" aria-pressed={draw} className={draw?'selected':''} onClick={()=>{setDraw(!draw);corner.current=null;setDrawStarted(false);}}><SquareDashedMousePointer size={18}/></button><button title="Clear selection" aria-label="Clear selection" disabled={!aoi&&!draw&&!selectedAdministrativeUnit} onClick={()=>{if(selectedAdministrativeUnit)onAdministrativeClear?.();else onAoi(null);setDraw(false);corner.current=null;setDrawStarted(false);}}><X size={17}/></button><span/><button title="Fit verified data" aria-label="Fit verified data" onClick={()=>fit()}><Scan size={18}/></button></div>
  {draw&&<div className="map-hint" role="status">{drawStarted?'Click the opposite corner to finish your area.':'Click the first corner of your analysis area.'}<button onClick={()=>{setDraw(false);corner.current=null;onAoi(null);}}>Cancel</button></div>}
  {administrativeMode&&<div className="map-selection-hint glass" role="status">{selectedAdministrativeUnit?`${selectedAdministrativeUnit.properties?.nativeName||'Area'} selected. Click another ${unitLabel} to compare.`:`Click a ${unitLabel} to compare its layers with the province.`}</div>}
  {error&&<div className="map-error" role="status">{error}<button aria-label="Dismiss map message" onClick={()=>setError('')}><X size={14}/></button></div>}
  {limitedLayers.length>0&&<aside className="coverage-notice glass" aria-label="Layer coverage notices">
   <div><AlertCircle size={15}/><strong>Limited coverage</strong></div>
   {limitedLayers.map(layer=><p key={layer.id}><strong>{compactName(layer)}</strong><span>{layer.territoryCoverage.message}</span></p>)}
  </aside>}
  <div className="map-legend glass">
   <div className="micro">VISIBLE EVIDENCE</div>
   {visible.length===0?<p>No layers visible</p>:layers.filter(layer=>visible.includes(layer.id)).map(layer=>(
    <div key={layer.id} className="legend-entry">
     <span className={`swatch ${inspectableRaster(layer)?'cover':''}`} style={{background:layer.render?.color}}/>
     <span>{compactName(layer)}<small>{layer.observation_period||'Period unverified'}{usesPointIndex(layer)?(layer.render?.staticGridOnly||zoom<12?' · 1 km count grid':' · individual records'):''}</small></span>
     {layer.territoryCoverage?.status==='limited'&&<span className="coverage-flag" title={layer.territoryCoverage.message} aria-label="Limited coverage">!</span>}
     {loadStatus[layer.id]==='loading'&&<span className="spinner"/>}
    </div>
   ))}
   {layers.filter(layer=>visible.includes(layer.id)&&usesPointIndex(layer)&&(zoom<12||layer.render?.staticGridOnly)).map(layer=>(
    <div className="count-grid-key" key={layer.id}>
     <span>{layer.render?.gridLabel||'Observed detections / 1 km cell'}</span>
     <div><i style={{opacity:.18,background:layer.render?.color}}/>50<i style={{opacity:.45,background:layer.render?.color}}/>150<i style={{opacity:.85,background:layer.render?.color}}/>400+</div>
    </div>
   ))}
   {visibleLandCover&&<div className="shared-landcover-map-key"><div className="micro">SHARED LAND-COVER LEGEND</div><SharedLandCoverLegend layer={visibleLandCover} compact/></div>}
   {layers.filter(layer=>visible.includes(layer.id)&&layer.rasterPath&&!layer.displayLegend&&(layer.rasterKind==='continuous'||layer.legend||layer.classes)).map(layer=><div className="supplemental-raster-key" key={layer.id}><div className="micro">{compactName(layer)}</div><RasterLegend layer={layer} compact/></div>)}
   {layers.some(layer=>layer.coverageUrl||layer.displayClip?.boundaryUrl)&&<div className="footprint-legend"><i/>{boundaryLabel}</div>}
   {layers.some(layer=>visible.includes(layer.id)&&layer.render?.staticGridOnly)&&<p className="display-note">Published 1 km count grids. Individual historical records are available in the local research app.</p>}{Object.entries(displayNotes).filter(([id,note])=>visible.includes(id)&&note).map(([id,note])=><p className="display-note" key={id}>{note}</p>)}
   <button className="map-reference" onClick={()=>setBasemap(!basemap)}><Layers2 size={13}/>{basemap?'Reference basemap on':'Reference basemap off'}</button>
  </div>
  <div className="map-navigation glass"><button aria-label="Zoom in" onClick={()=>mapRef.current?.zoomIn()}><Plus size={17}/></button><button aria-label="Zoom out" onClick={()=>mapRef.current?.zoomOut()}><Minus size={17}/></button><button aria-label="Reset north" onClick={()=>mapRef.current?.resetNorth()}><LocateFixed size={17}/></button></div>
  <div className="coordinates">{coords||'Move over map to inspect coordinates'}</div>
 </div>;
}
