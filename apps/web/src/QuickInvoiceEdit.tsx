import {useEffect,useRef,useState} from 'react';
import {Check,LoaderCircle,Save,X} from 'lucide-react';
import {responseFailure} from './RequestFailure';
import type {Checks} from './ReviewForm';

type QuickDocument={id:string;name:string;version:number;status:string;result:{fields?:Record<string,{value:string}>;line_items?:unknown[]}};
export type QuickValues=Record<string,string>;
export const quickNames={supplier_name:'Supplier name',invoice_number:'Invoice number',invoice_date:'Invoice date'};
export function quickValues(doc:QuickDocument){return Object.fromEntries(Object.keys(quickNames).map(key=>[key,doc.result.fields?.[key]?.value||'']));}
export default function QuickInvoiceEdit({doc,workspaceId,currentVersion,currentStatus,values,onChange,onClose,onSaved,onReview}:{doc:QuickDocument;workspaceId:string;currentVersion?:number;currentStatus?:string;values:QuickValues;onChange:(values:QuickValues)=>void;onClose:()=>void;onSaved:(doc:any)=>void;onReview:()=>void}){
 const [busy,setBusy]=useState(false),[error,setError]=useState(''),[discard,setDiscard]=useState(false);const controller=useRef<AbortController|null>(null),alive=useRef(true),acting=useRef(false);
 const dirty=Object.entries(quickValues(doc)).some(([key,value])=>values[key]!==value);
 const stale=currentVersion!==doc.version||currentStatus!=='review_required';
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;controller.current?.abort();};},[]);
 function close(){if(dirty)setDiscard(true);else onClose();}
 async function save(e:React.FormEvent){
  e.preventDefault();if(acting.current||stale||!dirty)return;acting.current=true;setBusy(true);setError('');
  const abort=new AbortController();controller.current=abort;let writing=false;
  const timeout=setTimeout(()=>abort.abort(),15000);
  async function call(path:string,method:string,body:unknown){const response=await fetch(`/api/v1/documents/${doc.id}${path}`,{method,headers:{'Content-Type':'application/json','X-Workspace-ID':workspaceId},body:JSON.stringify(body),signal:abort.signal});const data=await response.json();if(!response.ok)throw responseFailure(response,typeof data.detail==='string'?data.detail:'Check the invoice details and try again.');return data;}
  try{
   const fields={...Object.fromEntries(Object.entries(doc.result.fields||{}).map(([key,field])=>[key,field.value])),...values};
   const preview=await call('/review/validate','POST',{version:doc.version,fields,items:doc.result.line_items||[]});
   if(preview.workspace_id!==workspaceId||preview.document_id!==doc.id||preview.version!==doc.version||!preview.review_checks)throw new Error('The check did not match this invoice. Reopen the editor.');
   const issues=(preview.review_checks as Checks).items.filter(item=>item.status==='error'&&item.fields.some(key=>key in quickNames));
   if(issues.length)throw new Error(issues.map(item=>item.message).join(' '));
   writing=true;const saved=await call('/fields','PATCH',{version:doc.version,fields:values});
   if(alive.current&&!abort.signal.aborted)onSaved(saved);
  }catch(e){if(alive.current)setError(abort.signal.aborted?(writing?'Save could not be confirmed. Reopen the invoice to check its latest version.':'Checks took too long. Your edits are still here. Try again.'):(e as Error).message);}
  finally{clearTimeout(timeout);acting.current=false;if(alive.current)setBusy(false);}
 }
 return <form className="quick-invoice-edit" aria-label={`Quick edit ${doc.name}`} onSubmit={save}><div className="quick-edit-heading"><div><span>Draft details</span><strong>Small correction. Same review trail.</strong></div><button type="button" aria-label="Close quick editor" disabled={busy} onClick={close}><X size={18}/></button></div><p>Check these details against the original. Saving keeps this invoice in Needs review.</p>{stale&&<p role="alert" className="quick-edit-error">This invoice changed elsewhere. Reopen it before editing.</p>}{error&&<p role="alert" className="quick-edit-error">{error}</p>}<fieldset disabled={busy||stale}><div className="quick-edit-inputs">{Object.entries(quickNames).map(([key,label])=><label key={key}>{label}<input required autoFocus={key==='supplier_name'} maxLength={500} value={values[key]||''} placeholder={key==='invoice_date'?'DD/MM/YYYY or YYYY-MM-DD':undefined} onChange={e=>{onChange({...values,[key]:e.target.value});setError('');}}/></label>)}</div><div className="quick-edit-footer"><button type="button" onClick={onReview}>Open original & full review</button><button className="primary" disabled={busy||stale||!dirty||Object.values(values).some(value=>!value.trim())} type="submit">{busy?<LoaderCircle size={15}/>:<Save size={15}/>}Save draft details</button></div></fieldset>{discard&&<div className="quick-discard" role="alertdialog" aria-label="Discard quick edits?"><strong>Discard quick edits?</strong><p>These changes have not been saved.</p><button type="button" onClick={()=>setDiscard(false)}>Keep editing</button><button type="button" onClick={onClose}><Check size={14}/>Discard edits</button></div>}</form>;
}
