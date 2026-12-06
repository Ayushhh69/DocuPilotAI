import { useEffect, useState } from 'react';
import { CircleCheck, CircleAlert, RefreshCw } from 'lucide-react';
export default function ServiceStatus(){
 const [checks,setChecks]=useState<Record<string,boolean>|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 async function refresh(){setBusy(true);try{const response=await fetch('/api/v1/health/ready');const body=await response.json();if(!body.checks)throw new Error('Status is temporarily unavailable');setChecks(body.checks);setError('');}catch{setChecks(null);setError('Cannot reach the processing service. Please try again.');}finally{setBusy(false);}}
 useEffect(()=>{refresh();const timer=setInterval(()=>{if(!document.hidden)refresh();},15000);return()=>clearInterval(timer);},[]);
 const healthy=checks&&Object.values(checks).every(Boolean);
 return <section className="service-status"><div className="service-status-heading"><h3>{healthy?<CircleCheck size={17}/>:<CircleAlert size={17}/>}Processing status</h3><button disabled={busy} className="text-button" onClick={refresh}><RefreshCw size={13}/>{busy?'Checking…':'Check again'}</button></div><p>{error||(!checks?'Checking your services…':healthy?'Your workspace is ready to process documents.':'A service needs attention. Queued documents are preserved while processing is unavailable.')}</p>{checks&&<div className="service-checks">{[['Account service',checks.database&&checks.schema!==false],['Document storage',checks.storage_writable&&checks.disk_space&&checks.object_storage!==false],['Processing worker',checks.worker]].map(([label,ready])=><span className={`badge ${ready?'approved':'review_required'}`} key={String(label)}>{ready?<CircleCheck size={12}/>:<CircleAlert size={12}/>} {label} · {ready?'Ready':'Unavailable'}</span>)}</div>}</section>;
}
