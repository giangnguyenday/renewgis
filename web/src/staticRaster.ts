import type {Catalogue, Layer} from './types';

const boundaries=new Map<string,any>();
const tiles=new Map<string,ImageData>();
function insideRing(point:number[],ring:number[][]){
 let inside=false;
 for(let i=0,j=ring.length-1;i<ring.length;j=i++){
  const a=ring[j],b=ring[i],cross=(point[0]-a[0])*(b[1]-a[1])-(point[1]-a[1])*(b[0]-a[0]);
  if(Math.abs(cross)<1e-12&&point[0]>=Math.min(a[0],b[0])-1e-10&&point[0]<=Math.max(a[0],b[0])+1e-10&&point[1]>=Math.min(a[1],b[1])-1e-10&&point[1]<=Math.max(a[1],b[1])+1e-10)return 2;
  if((a[1]>point[1])!==(b[1]>point[1])&&point[0]<(b[0]-a[0])*(point[1]-a[1])/(b[1]-a[1])+a[0])inside=!inside;
 }
 return inside?1:0;
}
function covers(data:any,point:number[]):boolean{
 if(data.type==='FeatureCollection')return data.features.some((feature:any)=>covers(feature,point));
 if(data.type==='Feature')return covers(data.geometry,point);
 const polygons=data.type==='Polygon'?[data.coordinates]:data.type==='MultiPolygon'?data.coordinates:[];
 return polygons.some((polygon:number[][][])=>insideRing(point,polygon[0])>0&&!polygon.slice(1).some(ring=>insideRing(point,ring)===1));
}
async function loadTile(url:string,signal?:AbortSignal|null):Promise<ImageData>{
 const cached=tiles.get(url);if(cached)return cached;
 const response=await fetch(url,{signal});if(!response.ok)throw new Error('This native source tile could not load. Try again.');
 const bitmap=await createImageBitmap(await response.blob(),{colorSpaceConversion:'none',premultiplyAlpha:'none'});
 const canvas=document.createElement('canvas');canvas.width=bitmap.width;canvas.height=bitmap.height;
 const context=canvas.getContext('2d',{willReadFrequently:true});if(!context){bitmap.close();throw new Error('Pixel inspection is unavailable in this browser.');}
 context.imageSmoothingEnabled=false;context.drawImage(bitmap,0,0);bitmap.close();
 const data=context.getImageData(0,0,canvas.width,canvas.height);
 if(tiles.size>=16)tiles.delete(tiles.keys().next().value!);tiles.set(url,data);return data;
}
export async function inspectStaticRaster(layer:Layer,catalogue:Catalogue,lng:number,lat:number,signal?:AbortSignal|null){
 const continuous=layer.rasterKind==='continuous';
 const common={layerId:layer.id,coordinates:[lng,lat],observationPeriod:layer.observation_period,unit:continuous?(layer.unit||'%'):'categorical label',...(continuous?{valueLabel:layer.valueLabel,valueMeaning:layer.valueMeaning,rasterKind:'continuous'}:{})};
 const result=(value:number|null,status:string,note?:string)=>({...common,value,status,...(!continuous?{class:value===null?null:(layer.classes||layer.legend||[]).find((item:any)=>Number(item.value)===value)||null}:{}),...(note?{note}:{})});
 if(!Number.isFinite(lng)||!Number.isFinite(lat))throw new Error('Choose a location on the map.');
 const boundaryUrl=catalogue.territory?.boundaryUrl||layer.displayClip?.boundaryUrl;
 if(boundaryUrl){
  let boundary=boundaries.get(boundaryUrl);
  if(!boundary){const response=await fetch(boundaryUrl,{signal});if(!response.ok)throw new Error('The province boundary could not load.');boundary=await response.json();boundaries.set(boundaryUrl,boundary);}
  if(!covers(boundary,[lng,lat]))return result(null,'outside_display_boundary',`This location is outside ${catalogue.territory?.name||'the province shown on this map'}.`);
 }
 const metadata=layer.staticRaster;
 if(metadata.crs!=='EPSG:4326'||!Array.isArray(metadata.transform)||metadata.transform.length!==6||!metadata.transform.every(Number.isFinite))throw new Error('The published source grid is invalid.');
 const [a,b,c,d,e,f]=metadata.transform,determinant=a*e-b*d;
 if(!determinant)throw new Error('The published source grid is invalid.');
 const column=Math.floor((e*(lng-c)-b*(lat-f))/determinant),row=Math.floor((-d*(lng-c)+a*(lat-f))/determinant);
 if(row<0||column<0||row>=metadata.height||column>=metadata.width)return result(null,'nodata');
 const rowTile=Math.floor(row/metadata.tileSize),columnTile=Math.floor(column/metadata.tileSize),tileKey=`${rowTile}-${columnTile}`;
 if(metadata.availableTiles&&!metadata.availableTiles.includes(tileKey))return result(null,'nodata');
 const relative=metadata.urlTemplate.replace('{row}',String(rowTile)).replace('{col}',String(columnTile));
 const url=relative.startsWith('/')||/^https?:/.test(relative)?relative:`${import.meta.env.BASE_URL}${relative}`;
 const tile=await loadTile(url,signal),x=column%metadata.tileSize,y=row%metadata.tileSize;
 if(x>=tile.width||y>=tile.height)throw new Error('The published source tile does not match its grid.');
 const value=tile.data[(y*tile.width+x)*4];
 if(value===metadata.nodata)return result(null,'nodata');
 return result(value,'valid');
}
