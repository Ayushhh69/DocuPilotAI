import {useId,useRef,useState} from 'react';
import {Check,CheckCheck,Clock3,Download,Ellipsis,LoaderCircle,RotateCcw,Trash2,X} from 'lucide-react';
import './interactions.css';

export function RollingCount({value}:{value:number}){
 const previous=useRef(value);const before=previous.current;previous.current=value;
 return <span className="rolling-count"><span className="sr-only">{value.toLocaleString()}</span><span aria-hidden="true" className="count-window"><span key={value} className={before===value?'count-track':'count-track count-changed'}><span>{before.toLocaleString()}</span><span>{value.toLocaleString()}</span></span></span></span>;
}

const states:Record<string,{label:string;hint:string}>={queued:{label:'Queued',hint:'Received and waiting for a processing worker.'},processing:{label:'Processing',hint:'Extraction is running. No completion percentage is estimated.'},review_required:{label:'Needs review',hint:'Compare extracted details with the original before approval.'},approved:{label:'Approved',hint:'This reviewed version is available for export.'},processing_failed:{label:'Needs attention',hint:'Processing failed. Open the invoice for details and retry.'}};
export function InvoiceStatus({status}:{status:string}){
 const state=states[status]||{label:'Unavailable',hint:'Refresh to check this invoice’s current state.'};
 return <span className={`invoice-state ${status}`} title={state.hint}><span className="state-indicator" aria-hidden="true">{status==='approved'?<Check size={12}/>:status==='processing'?<LoaderCircle size={12}/>:<span/>}</span>{state.label}</span>;
}

export function ProcessingPipeline({documents,onSelect}:{documents:{status:string}[];onSelect:(status:string)=>void}){
 return <section className="processing-pipeline" aria-label="Live invoice workflow"><div className="pipeline-heading"><span>Your live workflow</span><small>Actual invoice states</small></div><div className="pipeline-stages">{['queued','processing','review_required','approved'].map(status=><button type="button" key={status} aria-label={`${states[status].label}: ${documents.filter(d=>d.status===status).length} invoices`} onClick={()=>onSelect(status)}><InvoiceStatus status={status}/><strong><RollingCount value={documents.filter(d=>d.status===status).length}/></strong></button>)}</div>{documents.some(d=>d.status==='processing_failed')&&<button className="pipeline-failures" onClick={()=>onSelect('processing_failed')}>{documents.filter(d=>d.status==='processing_failed').length} need attention · View details</button>}</section>;
}

export function ActionTray({count,approved,failed,busy,format,onReview,onExport,onRetry,onTrash,onClear}:{count:number;approved:number;failed:number;busy:boolean;format:string;onReview:()=>void;onExport:()=>void;onRetry:()=>void;onTrash:()=>void;onClear:()=>void}){
 const [expanded,setExpanded]=useState(false);const details=useId();
 return <aside className="invoice-action-tray" aria-label="Selected invoice actions"><div className="tray-main"><div className="tray-selection"><span>{count}</span><div><strong>Invoice{count===1?'':'s'} selected</strong><small>{approved} approved · {failed} failed</small></div></div><div className="tray-primary"><button disabled={busy} onClick={onReview}><CheckCheck size={17}/><span>Review document</span></button><button className="tray-export" disabled={busy||approved===0} onClick={onExport}><Download size={17}/><span>Export {format.toUpperCase()}</span><small>{approved}</small></button></div><button className="tray-more" disabled={busy} aria-label="More selection actions" aria-expanded={expanded} aria-controls={details} onClick={()=>setExpanded(v=>!v)}><Ellipsis size={20}/></button><button disabled={busy} aria-label="Clear selection" onClick={onClear}><X size={18}/></button></div><div className="tray-extra" id={details} hidden={!expanded}><p>Actions apply to this selection.</p><button disabled={busy||failed===0} onClick={onRetry}><RotateCcw size={15}/>Retry failed <span>{failed}</span></button><button disabled={busy} onClick={onTrash}><Trash2 size={15}/>Move to trash</button><small>Trashed invoices can be restored in Settings.</small></div>{busy&&<div className="tray-working" role="status"><LoaderCircle size={14}/>Working on your selection…</div>}</aside>;
}
