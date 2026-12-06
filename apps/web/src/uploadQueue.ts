import {useEffect,useRef,useState} from 'react';

export type ReceivedDocument={id:string;status:string};
export type UploadItem={id:string;file:File;status:'waiting'|'uploading'|'received'|'error'|'paused';progress:number;message:string;retryable:boolean;document?:ReceivedDocument};
export type UploadTransport=(file:File,key:string,workspace:string,progress:(value:number)=>void,signal:AbortSignal)=>Promise<ReceivedDocument>;
export class UploadError extends Error{constructor(message:string,public retryable:boolean){super(message);}}

export const sendUpload:UploadTransport=(file,key,workspace,progress,signal)=>new Promise((resolve,reject)=>{
 const xhr=new XMLHttpRequest();
 const abort=()=>xhr.abort();
 xhr.open('POST','/api/v1/documents');xhr.timeout=120000;
 xhr.setRequestHeader('X-Workspace-ID',workspace);xhr.setRequestHeader('Idempotency-Key',key);
 xhr.upload.onprogress=event=>{if(event.lengthComputable)progress(Math.min(99,Math.round(event.loaded/event.total*100)));};
 xhr.onload=()=>{let body;try{body=JSON.parse(xhr.responseText);}catch{reject(new Error('The server response could not be read. Retry this attempt safely.'));return;}
  if(xhr.status>=200&&xhr.status<300){
   if(body&&typeof body.id==='string'&&body.id)resolve(body);
   else reject(new Error('The server response could not be read. Retry this attempt safely.'));
  }else reject(new UploadError(typeof body?.detail==='string'?body.detail:'This file could not be uploaded. Please try again.',xhr.status>=500||[401,408,425,429].includes(xhr.status)));
 };
 xhr.onerror=()=>reject(new Error('Connection interrupted. Retry safely when you are back online.'));
 xhr.ontimeout=()=>reject(new Error('The upload timed out. Retry this attempt safely.'));
 xhr.onabort=()=>reject(new DOMException('Upload paused','AbortError'));
 xhr.onloadend=()=>signal.removeEventListener('abort',abort);
 signal.addEventListener('abort',abort,{once:true});
 if(signal.aborted){reject(new DOMException('Upload paused','AbortError'));return;}
 const form=new FormData();form.append('file',file);xhr.send(form);
});

export function validateUpload(file:File):string{
 if(file.size===0)return 'This file is empty. Choose a PDF, JPEG, PNG or WebP.';
 if(file.size>20*1024*1024)return 'This file is over 20 MB. Split or compress it before uploading.';
 if(!/\.(pdf|png|jpe?g|webp)$/i.test(file.name))return 'Choose a PDF, JPEG, PNG or WebP file.';
 return '';
}

export function useUploadQueue(workspace:string,onReceived:()=>void,transport:UploadTransport=sendUpload){
 const [items,setItems]=useState<UploadItem[]>([]);
 const model=useRef<UploadItem[]>([]),scope=useRef(workspace),generation=useRef(0),running=useRef(false),controller=useRef<AbortController|null>(null),received=useRef(onReceived);
 received.current=onReceived;
 const publish=()=>setItems([...model.current]);
 const update=(id:string,changes:Partial<UploadItem>)=>{model.current=model.current.map(item=>item.id===id?{...item,...changes}:item);publish();};
 useEffect(()=>{
  generation.current++;controller.current?.abort();controller.current=null;running.current=false;scope.current=workspace;model.current=[];setItems([]);
  return()=>{generation.current++;controller.current?.abort();running.current=false;};
 },[workspace]);
 useEffect(()=>{const prevent=(event:BeforeUnloadEvent)=>{if(model.current.some(item=>item.status==='uploading'||item.status==='waiting'))event.preventDefault();};window.addEventListener('beforeunload',prevent);return()=>window.removeEventListener('beforeunload',prevent);},[]);
 async function pump(){
  if(running.current||!scope.current)return;
  running.current=true;const epoch=generation.current;const target=scope.current;
  try{
   while(epoch===generation.current){
    const item=model.current.find(row=>row.status==='waiting');if(!item)break;
    controller.current=new AbortController();update(item.id,{status:'uploading',progress:0,message:''});
    try{
     const document=await transport(item.file,item.id,target,value=>{if(epoch===generation.current)update(item.id,{progress:value});},controller.current.signal);
     if(epoch!==generation.current)break;
     update(item.id,{status:'received',progress:100,document,message:''});received.current();
    }catch(error){
     if(epoch!==generation.current)break;
     update(item.id,{status:(error as Error).name==='AbortError'?'paused':'error',retryable:!(error instanceof UploadError)||error.retryable,message:(error as Error).name==='AbortError'?'Transfer paused. Resume safely with the same attempt.':(error as Error).message});
    }
   }
  }finally{if(epoch===generation.current){controller.current=null;running.current=false;}}
 }
 function add(files:FileList|File[]|null){
  if(!files||!workspace||scope.current!==workspace)return;
  const available=100-model.current.length;
  const next=Array.from(files).slice(0,available).map(file=>{const message=validateUpload(file);return {id:crypto.randomUUID(),file,status:message?'error':'waiting',progress:0,message,retryable:!message} as UploadItem;});
  model.current=[...model.current,...next];publish();void pump();
  return Math.max(0,files.length-available);
 }
 function retry(id:string){const item=model.current.find(row=>row.id===id);if(!item||!item.retryable||!['error','paused'].includes(item.status)||validateUpload(item.file))return;update(id,{status:'waiting',message:'',progress:0});void pump();}
 function pause(id:string){const item=model.current.find(row=>row.id===id);if(item?.status==='uploading')controller.current?.abort();else if(item?.status==='waiting')update(id,{status:'paused',message:'Paused before upload.'});}
 function remove(id:string){if(model.current.some(item=>item.id===id&&item.status==='uploading'))return;model.current=model.current.filter(item=>item.id!==id);publish();}
 function clearFinished(){model.current=model.current.filter(item=>!['received','error'].includes(item.status));publish();}
 return {items,add,retry,pause,remove,clearFinished,busy:items.some(item=>item.status==='uploading'||item.status==='waiting')};
}
