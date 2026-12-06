import {Component,lazy,Suspense,useCallback,useEffect,useState,type ReactNode} from 'react';

const ShaderScene=lazy(()=>import('./HeroShaderScene'));
const UnicornScene=lazy(()=>import('unicornstudio/react'));
class BackdropBoundary extends Component<{children:ReactNode},{failed:boolean}>{
 state={failed:false};
 static getDerivedStateFromError(){return {failed:true};}
 render(){return this.state.failed?null:this.props.children;}
}
export function supportsBackdrop(){
 if(typeof window.WebGL2RenderingContext==='undefined')return false;
 try{const gl=document.createElement('canvas').getContext('webgl2',{powerPreference:'low-power'});if(!gl)return false;gl.getExtension('WEBGL_lose_context')?.loseContext();return true;}catch{return false;}
}
export default function HeroBackdrop(){
 const [enabled,setEnabled]=useState(false),[reduced,setReduced]=useState(true),[supported,setSupported]=useState(false),[project,setProject]=useState(''),[configured,setConfigured]=useState(false),[unicornFailed,setUnicornFailed]=useState(false);
 const failUnicorn=useCallback(()=>setUnicornFailed(true),[]);
 useEffect(()=>{
  const media=window.matchMedia('(prefers-reduced-motion: reduce)');
  const sync=()=>{setReduced(media.matches);setEnabled(!document.hidden);};sync();setSupported(supportsBackdrop());
  media.addEventListener('change',sync);document.addEventListener('visibilitychange',sync);
  return()=>{media.removeEventListener('change',sync);document.removeEventListener('visibilitychange',sync);};
 },[]);
 useEffect(()=>{
  if(import.meta.env.VITE_DOCUPILOT_UI_ONLY==='1'){setConfigured(true);return;}
  const controller=new AbortController();const timeout=setTimeout(()=>controller.abort(),5000);let alive=true;
  fetch('/api/v1/auth/capabilities',{signal:controller.signal}).then(response=>response.ok?response.json():{}).then((data:{unicorn_project_id?:unknown})=>{if(alive&&typeof data.unicorn_project_id==='string'&&/^[A-Za-z0-9_-]{12,100}$/.test(data.unicorn_project_id))setProject(data.unicorn_project_id);}).catch(()=>{}).finally(()=>{clearTimeout(timeout);if(alive)setConfigured(true);});
  return()=>{alive=false;clearTimeout(timeout);controller.abort();};
 },[]);
 const run=enabled&&supported&&!reduced&&configured;
 return <div className="hero-backdrop" aria-hidden="true" data-renderer={run?(project&&!unicornFailed?'unicorn':'shadergradient'):'static'}><div className="hero-scene">{run&&<BackdropBoundary><Suspense fallback={null}>{project&&!unicornFailed?<UnicornScene projectId={project} production dpi={1} fps={30} scale={0.75} lazyLoad={false} width="100%" height="100%" onError={failUnicorn}/>:<ShaderScene/>}</Suspense></BackdropBoundary>}</div></div>;
}
