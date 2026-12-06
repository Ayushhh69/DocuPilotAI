import {useEffect,useId,useRef,useState} from 'react';
import {Ban,Check,ChevronLeft,ChevronRight,Clock3,LoaderCircle,Mail,RefreshCw} from 'lucide-react';
import {responseFailure} from './RequestFailure';
import './invitations.css';

type Invitation={id:string;email:string;role:string;expires:number};
type Page={workspace_id:string;items:Invitation[];total:number};
type Props={workspaceId:string;revision:number;onRevoked:(id:string)=>void};

async function checked(response:Response){
 if(!response.ok){const data=await response.json().catch(()=>({}));throw responseFailure(response,typeof data.detail==='string'?data.detail:'Unable to load or update invitations. Please try again.');}
 return response;
}
function parsePage(data:Page,workspaceId:string){
 if(data?.workspace_id!==workspaceId)throw new Error('Your active workspace changed. Refresh before viewing invitations.');
 if(!Number.isInteger(data.total)||data.total<0||!Array.isArray(data.items)||data.items.length>10||data.items.some(item=>!item||!/^[a-f0-9]{64}$/.test(item.id)||typeof item.email!=='string'||!['admin','reviewer','viewer'].includes(item.role)||!Number.isFinite(item.expires)||!Number.isFinite(new Date(item.expires*1000).getTime())))throw new Error('Invitation details could not be loaded. Refresh or contact your workspace administrator.');
 return data;
}

export default function PendingInvitations({workspaceId,revision,onRevoked}:Props){
 const [items,setItems]=useState<Invitation[]>([]),[total,setTotal]=useState(0),[page,setPage]=useState(0),[refresh,setRefresh]=useState(0);
 const [loading,setLoading]=useState(true),[working,setWorking]=useState(false),[confirmation,setConfirmation]=useState<Invitation|null>(null),[error,setError]=useState(''),[actionError,setActionError]=useState(''),[notice,setNotice]=useState('');
 const alive=useRef(true),generation=useRef(0),mutation=useRef<AbortController|null>(null),cancelFocus=useRef<HTMLButtonElement>(null),triggers=useRef(new Map<string,HTMLButtonElement>());
 const heading=useId();
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;mutation.current?.abort();};},[]);
 useEffect(()=>{setWorking(false);return()=>mutation.current?.abort();},[workspaceId]);
 useEffect(()=>{setPage(0);setConfirmation(null);setNotice('');setActionError('');},[workspaceId,revision]);
 useEffect(()=>{if(confirmation)cancelFocus.current?.focus();},[confirmation]);
 useEffect(()=>{
  const current=++generation.current;const controller=new AbortController();let active=true;
  setLoading(true);setItems([]);setError('');setConfirmation(null);
  const timer=setTimeout(()=>{if(!active)return;active=false;controller.abort();setError('The invitation list took too long to load. Check the connection and refresh.');setLoading(false);},10000);
  void(async()=>{
   try{
    const response=await checked(await fetch(`/api/v1/organization/invitations?limit=10&offset=${page*10}`,{signal:controller.signal}));
    const data=parsePage(await response.json(),workspaceId);
    if(!active||generation.current!==current)return;
    if(page>0&&page*10>=data.total){setPage(Math.max(0,Math.ceil(data.total/10)-1));return;}
    setItems(data.items);setTotal(data.total);
   }catch(e){if(active&&generation.current===current){setError((e as Error).message);setTotal(0);}}
   finally{clearTimeout(timer);if(active&&generation.current===current)setLoading(false);}
  })();
  return()=>{active=false;clearTimeout(timer);controller.abort();};
 },[workspaceId,revision,refresh,page]);

 function cancel(){const id=confirmation?.id;setConfirmation(null);if(id)triggers.current.get(id)?.focus();}
 async function revoke(){
  if(!confirmation||working)return;
  const invitation=confirmation,scope=workspaceId,current=generation.current;const controller=new AbortController();mutation.current=controller;
  let active=true;setWorking(true);setActionError('');setNotice('');
  const timer=setTimeout(()=>{if(!active||!alive.current||generation.current!==current)return;active=false;controller.abort();setWorking(false);setConfirmation(null);setActionError('Revocation could not be confirmed. Refresh the list before retrying; the server may already have revoked this code.');},15000);
  try{
   await checked(await fetch(`/api/v1/organization/invitations/${invitation.id}`,{method:'DELETE',headers:{'X-Workspace-ID':scope},signal:controller.signal}));
   if(!active||!alive.current||generation.current!==current)return;
   onRevoked(invitation.id);setNotice(`Invitation for ${invitation.email} revoked. Existing members keep their access.`);setConfirmation(null);setRefresh(value=>value+1);
  }catch(e){if(active&&alive.current&&generation.current===current){setActionError((e as Error).message);setConfirmation(null);setRefresh(value=>value+1);}}
  finally{active=false;clearTimeout(timer);if(mutation.current===controller){if(alive.current)setWorking(false);mutation.current=null;}}
 }

 return <section className="pending-invitations" aria-labelledby={heading} onKeyDown={event=>{if(event.key==='Escape'&&confirmation&&!working){event.preventDefault();cancel();}}}>
  <header><div><span className="eyebrow">Before they join</span><h3 id={heading}><Mail size={17}/>Pending invitations <span>{total}</span></h3></div><button type="button" className="secondary" aria-label="Refresh invitations" disabled={loading||working} onClick={()=>{setNotice('');setActionError('');setRefresh(value=>value+1);}}><RefreshCw size={14}/>Refresh</button></header>
  <p className="invitation-context">See who still has an active code. Revoke one if it went to the wrong person or is no longer needed.</p>
  {(error||actionError)&&<p className="error-banner" role="alert">{error||actionError}</p>}{notice&&<p className="invitation-notice" role="status"><Check size={14}/>{notice}</p>}
  <div aria-busy={loading}>{loading?<p className="invitation-empty" role="status"><LoaderCircle className="review-spin" size={18}/>Loading invitations…</p>:items.length?<ul className="invitation-list">{items.map(invitation=><li key={invitation.id}><div className="invitation-row"><span className="invitation-avatar"><Mail size={17}/></span><div><strong>{invitation.email}</strong><span className="invitation-role">{invitation.role}</span><small><Clock3 size={12}/>Expires <time dateTime={new Date(invitation.expires*1000).toISOString()}>{new Date(invitation.expires*1000).toLocaleString(undefined,{dateStyle:'medium',timeStyle:'short'})}</time></small></div><button type="button" className="invitation-revoke" ref={button=>{if(button)triggers.current.set(invitation.id,button);else triggers.current.delete(invitation.id);}} disabled={working} aria-label={`Revoke invitation for ${invitation.email}`} onClick={()=>{setActionError('');setConfirmation(invitation);}}><Ban size={14}/>Revoke</button></div>
   {confirmation?.id===invitation.id&&<div className="invitation-confirm" role="group" aria-label={`Confirm revocation for ${invitation.email}`}><strong>Revoke this invitation?</strong><p>This code will no longer let anyone join. Existing members keep their access.</p><div><button type="button" ref={cancelFocus} className="secondary" disabled={working} onClick={cancel}>Keep invitation</button><button type="button" className="danger-button" disabled={working} onClick={()=>void revoke()}>{working?<LoaderCircle className="review-spin" size={14}/>:<Ban size={14}/>}Revoke invitation</button></div></div>}
  </li>)}</ul>:!error&&<p className="invitation-empty"><Mail size={19}/>No pending invitations. New codes appear here until accepted or expired.</p>}</div>
  <footer><span>Codes expire after 24 hours. Email delivery is disabled.</span><div><button type="button" className="icon-btn" aria-label="Previous invitation page" disabled={loading||working||page===0} onClick={()=>setPage(value=>value-1)}><ChevronLeft size={16}/></button><span>Page {page+1} of {Math.max(1,Math.ceil(total/10))}</span><button type="button" className="icon-btn" aria-label="Next invitation page" disabled={loading||working||(page+1)*10>=total} onClick={()=>setPage(value=>value+1)}><ChevronRight size={16}/></button></div></footer>
 </section>;
}
