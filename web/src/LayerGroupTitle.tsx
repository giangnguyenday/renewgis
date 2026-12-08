import {ChevronDown,ChevronRight,Eye,EyeOff} from 'lucide-react';

export default function LayerGroupTitle({name,color,total,shown,expanded,onFold,onVisibility}:{name:string;color:string;total:number;shown:number;expanded:boolean;onFold:()=>void;onVisibility:()=>void}){
 const contentId=`layer-group-${name.toLowerCase().replace(/[^a-z0-9]+/g,'-')}`;
 return <div className="group-title interactive"><button className="group-collapse" aria-expanded={expanded} aria-controls={contentId} aria-label={`${expanded?'Collapse':'Expand'} ${name} layers`} onClick={onFold}><span className="group-marker" style={{background:color}}/><span>{name}</span><small>{total}</small>{expanded?<ChevronDown size={12}/>:<ChevronRight size={12}/>}</button><button className="group-visibility" aria-pressed={shown>0} aria-label={`${shown?'Hide':'Show'} ${name} layers on map`} title={`${shown} of ${total} visible`} onClick={onVisibility}>{shown?<Eye size={13}/>:<EyeOff size={13}/>}</button></div>;
}
