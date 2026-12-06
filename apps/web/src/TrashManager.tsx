import { useEffect, useRef, useState } from 'react';
import { Archive, Trash2, AlertTriangle } from 'lucide-react';

export type TrashedDocument={id:string;name:string;version:number;status?:string};
export default function TrashManager({documents,canManage,onRestore,onPurge}:{documents:TrashedDocument[];canManage:boolean;onRestore:(id:string)=>Promise<void>;onPurge:(document:TrashedDocument)=>Promise<void>}){
 const [selected,setSelected]=useState<TrashedDocument|null>(null),[confirmation,setConfirmation]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
 const confirmationRef=useRef<HTMLInputElement>(null);
 useEffect(()=>{if(selected)confirmationRef.current?.focus();},[selected?.id]);
 async function run(action:()=>Promise<void>,success:string){
  setBusy(true);setError('');setNotice('');
  try{await action();setSelected(null);setConfirmation('');setNotice(success);}catch(e){setError((e as Error).message);}finally{setBusy(false);}
 }
 return <div className="trash-manager"><h3>Trash <small>({documents.length})</small></h3>
 {documents.length?documents.map(d=><div className="trash-row" key={d.id}><span title={d.name}>{d.name}{d.status==='purging'&&<small className="purge-pending">Deletion pending · Retry to finish</small>}</span><div className="trash-actions"><button disabled={!canManage||busy||d.status==='purging'} className="secondary" onClick={()=>run(()=>onRestore(d.id),'Document restored. Approval is required again.')}>Restore</button><button disabled={!canManage||busy} className="trash-delete" aria-label={`Delete ${d.name} permanently`} onClick={()=>{setSelected(d);setConfirmation('');setError('');setNotice('');}}><Trash2 size={15}/>{d.status==='purging'?'Retry deletion':'Delete'}</button></div></div>):<div className="settings-empty"><Archive size={24}/><p>Nothing in trash.</p></div>}
 {selected&&<section className="purge-confirm" aria-label="Confirm permanent deletion"><h4><AlertTriangle size={17}/>Permanently delete this document?</h4><strong className="purge-filename">{selected.name}</strong><p>This removes the original file, extracted data and review revisions from this workspace. You cannot restore it. Usage totals and audit history stay. Existing exports, downloaded copies, backups and object-storage versions may retain data.</p><label className="field">Type DELETE to confirm<input ref={confirmationRef} autoComplete="off" spellCheck={false} value={confirmation} disabled={busy} onChange={e=>setConfirmation(e.target.value)}/></label><div className="purge-actions"><button className="secondary" disabled={busy} onClick={()=>{setSelected(null);setError('');}}>Cancel</button><button className="danger-button" disabled={busy||confirmation!=='DELETE'||!canManage} onClick={()=>run(()=>onPurge(selected),'Document permanently deleted from this workspace.')}>{busy?'Deleting…':'Permanently delete'}</button></div></section>}
 {error&&<p className="error-banner" role="alert">{error}</p>}{notice&&<p className="settings-message" role="status">{notice}</p>}
 {!canManage&&<p className="trash-permission">Ask a workspace administrator to restore or permanently delete documents.</p>}
 </div>;
}
