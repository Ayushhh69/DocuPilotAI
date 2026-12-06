import {useEffect,useRef,useState} from 'react';
import {CopyCheck,ChevronDown,ChevronUp,LoaderCircle,RefreshCw,ScanSearch} from 'lucide-react';
import SourcePreview from './SourcePreview';
import {responseFailure} from './RequestFailure';
type Candidate={id:string;name:string;mime:string;status:string;supplier_name:string;gstin:string;invoice_number:string;invoice_date:string;invoice_total:string;currency:string;reason:string};
type Report={document_id:string;workspace_id:string;version:number;ready:boolean;candidates:Candidate[]};
export default function DuplicateInvoices({id,version,workspaceId,fields,readOnly}:{id:string;version:number;workspaceId:string;fields:Record<string,string>;readOnly:boolean}){
 const [enabled,setEnabled]=useState(false),[report,setReport]=useState<Report|null>(null),[phase,setPhase]=useState('idle'),[error,setError]=useState(''),[attempt,setAttempt]=useState(0),[visible,setVisible]=useState(5),[expanded,setExpanded]=useState('');
 const sequence=useRef(0);
 const identity=JSON.stringify(Object.fromEntries(['supplier_name','gstin','invoice_number'].filter(key=>key in fields).map(key=>[key,fields[key]||''])));
 useEffect(()=>{setEnabled(false);setReport(null);setExpanded('');setError('');setPhase('idle');},[id,workspaceId]);
 useEffect(()=>{
  const current=++sequence.current;setReport(null);setError('');setExpanded('');setVisible(5);
  if(!enabled){setPhase('idle');return;}
  const controller=new AbortController();let deadline:ReturnType<typeof setTimeout>|undefined;setPhase('checking');
  const timer=setTimeout(async()=>{
   deadline=setTimeout(()=>{if(current===sequence.current&&!controller.signal.aborted){controller.abort();setError('Comparison took too long. Retry without losing your draft.');setPhase('error');}},10000);
   try{
    const response=await fetch(`/api/v1/documents/${id}/duplicates${readOnly?`?version=${version}`:'/check'}`,readOnly?{signal:controller.signal}:{method:'POST',signal:controller.signal,headers:{'Content-Type':'application/json','X-Workspace-ID':workspaceId},body:JSON.stringify({version,fields:JSON.parse(identity)})});
    const data=await response.json();if(controller.signal.aborted||current!==sequence.current)return;
    if(!response.ok)throw responseFailure(response,typeof data.detail==='string'?data.detail:'Comparison is unavailable. Try again.');
    if(data.document_id!==id||data.workspace_id!==workspaceId||data.version!==version||typeof data.ready!=='boolean'||!Array.isArray(data.candidates))throw new Error('The comparison did not match this invoice. Reopen the review.');
    setReport(data);setPhase('ready');
   }catch(error){if(!controller.signal.aborted&&current===sequence.current){setError((error as Error).message);setPhase('error');}}finally{clearTimeout(deadline);}
  },400);
  return()=>{clearTimeout(timer);clearTimeout(deadline);controller.abort();};
 },[id,version,workspaceId,identity,readOnly,enabled,attempt]);
 return <section className="duplicate-panel" aria-label="Possible duplicate invoices"><div className="duplicate-heading"><span><CopyCheck size={17}/><strong>Check for duplicate invoices</strong></span><button type="button" className="text-button" disabled={phase==='checking'} onClick={()=>{setEnabled(true);setAttempt(value=>value+1);}}>{phase==='checking'?<LoaderCircle className="review-spin" size={14}/>:<RefreshCw size={14}/>}{phase==='checking'?'Comparing…':enabled?'Check again':'Compare invoices'}</button></div>
  <p>Compare invoice number and supplier identity with other invoices in this workspace.</p>
  {error&&<p className="duplicate-error" role="status">{error}</p>}
  {enabled&&phase==='checking'&&<p role="status">Checking current {readOnly?'saved':'draft'} values. Nothing is being saved.</p>}
  {report&&!report.ready&&<p role="status">Enter an invoice number and supplier name or a GSTIN that passes the offline check to compare invoices.</p>}
  {report?.ready&&<><div className={`duplicate-outcome ${report.candidates.length?'has-matches':''}`} role="status"><ScanSearch size={17}/><span><strong>{report.candidates.length?`${report.candidates.length} possible match${report.candidates.length===1?'':'es'}`:'No matching invoice identities found'}</strong><small>Compared with current {readOnly?'saved':'draft'} values. This does not prove whether an invoice is a duplicate.</small></span></div>
   {report.candidates.slice(0,visible).map(candidate=><article className="duplicate-candidate" key={candidate.id}><div><strong>{candidate.name}</strong><span className={`badge ${candidate.status}`}>{candidate.status==='approved'?'Approved':'Needs review'}</span></div><p>{candidate.reason==='gstin_and_number'?'Same GSTIN and invoice number':'Same supplier name and invoice number'}</p><dl><div><dt>Supplier</dt><dd>{candidate.supplier_name||'—'}</dd></div><div><dt>Invoice</dt><dd>{candidate.invoice_number}</dd></div><div><dt>Date</dt><dd>{candidate.invoice_date||'Not entered'}</dd></div><div><dt>Total</dt><dd>{candidate.invoice_total||'Not entered'} {candidate.currency}</dd></div>{candidate.gstin&&<div><dt>GSTIN</dt><dd>{candidate.gstin}</dd></div>}</dl><button type="button" className="text-button" aria-expanded={expanded===candidate.id} onClick={()=>setExpanded(value=>value===candidate.id?'':candidate.id)}>{expanded===candidate.id?<ChevronUp size={15}/>:<ChevronDown size={15}/>} {expanded===candidate.id?'Hide original':'Compare original'}</button>{expanded===candidate.id&&<div className="duplicate-original" role="region" aria-label={`Comparison original for ${candidate.name}`}><SourcePreview key={candidate.id} id={candidate.id} mime={candidate.mime} comparison/></div>}</article>)}
   {report.candidates.length>visible&&<button type="button" className="text-button" onClick={()=>setVisible(value=>value+5)}>Show {Math.min(5,report.candidates.length-visible)} more matches</button>}
   {!!report.candidates.length&&<p className="duplicate-caveat">Verify dates, amounts, GSTIN and both originals before deciding. Matching does not merge, delete or block approval.</p>}
  </>}
 </section>;
}
