import {useEffect,useRef,useState} from 'react';
import {ArrowUpRight,ChevronLeft,ChevronRight,FileText,LoaderCircle,RefreshCw,Crosshair,X} from 'lucide-react';
import {openPdf,type PDFDocumentProxy,type PDFDocumentLoadingTask,type RenderTask} from './pdfRenderer';
import {evidenceRegion,type EvidenceSelection,type PageGeometry} from './evidence';
import './source-preview.css';
import {responseFailure} from './RequestFailure';

export default function SourcePreview({id,mime,selection=null,onClear,comparison=false}:{id:string;mime:string;selection?:EvidenceSelection|null;onClear?:()=>void;comparison?:boolean}){
 const url=`/api/v1/documents/${id}/original`,isPdf=mime==='application/pdf';
 const [pdf,setPdf]=useState<PDFDocumentProxy|null>(null),[page,setPage]=useState(1),[zoom,setZoom]=useState(1),[phase,setPhase]=useState('loading'),[error,setError]=useState(''),[attempt,setAttempt]=useState(0),[width,setWidth]=useState(600),[pageText,setPageText]=useState(''),[rendered,setRendered]=useState<{page:number;width:number;height:number;geometry:PageGeometry;nativeText?:boolean}|null>(null),[reveal,setReveal]=useState(0);
 const stage=useRef<HTMLDivElement>(null),canvasHost=useRef<HTMLDivElement>(null),preview=useRef<HTMLDivElement>(null),paper=useRef<HTMLDivElement>(null);
 useEffect(()=>{const measure=()=>setWidth(stage.current?.clientWidth||600);measure();if(typeof ResizeObserver==='undefined'){window.addEventListener('resize',measure);return()=>window.removeEventListener('resize',measure);}const observer=new ResizeObserver(measure);if(stage.current)observer.observe(stage.current);return()=>observer.disconnect();},[]);
 useEffect(()=>{
  if(!isPdf)return;
  let cancelled=false,task:PDFDocumentLoadingTask|undefined;const controller=new AbortController();setPhase('loading');setError('');setPdf(null);setRendered(null);setPage(1);
  (async()=>{try{
   const response=await fetch(url,{signal:controller.signal});
   if(!response.ok)throw responseFailure(response,response.status===401?'Sign in again to view this original.':'The original is unavailable. Try again or open it separately.');
   const bytes=await response.arrayBuffer();if(cancelled)return;
   if(bytes.byteLength>20*1024*1024)throw new Error('This original exceeds the preview size limit.');
   task=await openPdf(new Uint8Array(bytes));if(cancelled){void task.destroy();return;}
   const document=await task.promise;if(cancelled)return;
   if(document.numPages>50)throw new Error('This PDF exceeds the 50-page preview limit.');
   setPdf(document);
  }catch(e){if(!cancelled){setError((e as Error).message||'The PDF could not be displayed.');setPhase('error');}}})();
  return()=>{cancelled=true;controller.abort();void task?.destroy();};
 },[url,isPdf,attempt]);
 useEffect(()=>{if(selection&&pdf&&Number.isInteger(selection.evidence.page)&&selection.evidence.page>=1&&selection.evidence.page<=pdf.numPages)setPage(selection.evidence.page);},[selection?.requestId,pdf]);
 useEffect(()=>{
  if(!pdf)return;
  let cancelled=false,render:RenderTask|undefined;setPhase('rendering');setError('');setPageText('');
  (async()=>{try{
   const documentPage=await pdf.getPage(page);if(cancelled)return;
   const base=documentPage.getViewport({scale:1});
   const fit=Math.max(100,width-28)/base.width;
   const displayScale=fit*zoom,pixelRatio=Math.min(window.devicePixelRatio||1,2);
   const scale=Math.min(displayScale*pixelRatio,Math.sqrt(4_000_000/(base.width*base.height)));
   const viewport=documentPage.getViewport({scale});const canvas=document.createElement('canvas');
   canvas.width=Math.ceil(viewport.width);canvas.height=Math.ceil(viewport.height);
   canvas.style.width=`${base.width*displayScale}px`;canvas.style.height=`${base.height*displayScale}px`;
   canvas.setAttribute('role','img');canvas.setAttribute('aria-label',`Original invoice page ${page}`);
   render=documentPage.render({canvas,viewport});await render.promise;
   if(cancelled)return;
   const unrotated=documentPage.getViewport({scale:1,rotation:0});
   canvasHost.current?.replaceChildren(canvas);setRendered({page,width:base.width*displayScale,height:base.height*displayScale,geometry:{width:unrotated.width,height:unrotated.height,rotation:documentPage.rotate||0}});setPhase('ready');
   try{const text=await documentPage.getTextContent();if(!cancelled){const plain=text.items.map(item=>'str' in item?item.str:'').join(' ');setPageText(plain.slice(0,20000));setRendered(previous=>previous?.page===page?{...previous,nativeText:plain.trim().length>=30}:previous);}}catch{if(!cancelled)setRendered(previous=>previous?.page===page?{...previous,nativeText:false}:previous);}
  }catch(e){if(!cancelled){setError('This page could not be displayed. Retry or open the original separately.');setPhase('error');}}})();
  return()=>{cancelled=true;render?.cancel();};
 },[pdf,page,zoom,width]);
 const selectedPage=selection?.evidence.page;
 const region=selection&&selectedPage===(isPdf?page:1)?evidenceRegion(selection.evidence,isPdf&&rendered?.page===page&&rendered.nativeText?rendered.geometry:undefined):null;
 const located=phase==='ready'&&region&&(!isPdf||rendered?.page===selectedPage);
 useEffect(()=>{
  if(!selection||!located||!region||!stage.current||!paper.current)return;
  const viewport=stage.current,frame=paper.current;
  viewport.scrollTo?.({left:Math.max(0,frame.offsetLeft+(region[0]+region[2])/2*frame.offsetWidth-viewport.clientWidth/2),top:Math.max(0,frame.offsetTop+(region[1]+region[3])/2*frame.offsetHeight-viewport.clientHeight/2),behavior:'auto'});
  if(window.innerWidth<=760)preview.current?.scrollIntoView?.({block:'nearest',behavior:window.matchMedia?.('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});
 },[selection?.requestId,phase,rendered,page,reveal]);
 const highlight=located&&region?<div className="source-highlight" role="img" aria-label={`${selection?.label} source highlight`} style={{left:`${region[0]*100}%`,top:`${region[1]*100}%`,width:`${(region[2]-region[0])*100}%`,height:`${(region[3]-region[1])*100}%`}}/>:null;
 const waiting=phase==='loading'||phase==='rendering';
 return <div className="source source-preview" ref={preview}><div className="source-heading"><FileText size={16}/>{comparison?'Comparison original':'Original document'}<a href={url} target="_blank" rel="noreferrer">Open <ArrowUpRight size={13}/></a></div>
  {isPdf&&<div className="source-toolbar"><div><button aria-label="Previous original page" disabled={waiting||page<=1} onClick={()=>setPage(value=>value-1)}><ChevronLeft size={16}/></button><span>Page {page} of {pdf?.numPages||'…'}</span><button aria-label="Next original page" disabled={waiting||!pdf||page>=pdf.numPages} onClick={()=>setPage(value=>value+1)}><ChevronRight size={16}/></button></div><select aria-label="Original document zoom" value={zoom} disabled={waiting||!pdf} onChange={e=>setZoom(Number(e.target.value))}><option value={1}>Fit width</option><option value={1.25}>125%</option><option value={1.5}>150%</option><option value={2}>200%</option></select></div>}
  <div className="source-evidence-caption" aria-live="polite">{selection?<><button className="source-evidence-return" onClick={()=>{if(pdf&&selection.evidence.page>=1&&selection.evidence.page<=pdf.numPages)setPage(selection.evidence.page);setReveal(value=>value+1);}} aria-label={`Return to ${selection.label} source`}><Crosshair size={16}/><span><strong>{selection.label} · Page {selection.evidence.page}</strong><small>{selectedPage!==(isPdf?page:1)?'Source is on another page':phase==='loading'||phase==='rendering'?'Locating original source…':region?selection.evidence.source==='ocr'?'OCR region · verify against the image':'Original extraction region':'Page only · exact region unavailable'}</small></span></button><button className="icon-btn" aria-label="Clear source highlight" onClick={onClear}><X size={14}/></button></>:<span><Crosshair size={15}/>{comparison?'Compare this original with the invoice you are reviewing.':'Choose a field’s source to locate it here.'}</span>}</div>
  <div className="source-stage" ref={stage} aria-busy={waiting}>{isPdf?<div className="source-canvas-host"><div className="source-paper" ref={paper} style={rendered?{width:rendered.width,height:rendered.height}:undefined}><div ref={canvasHost}/>{highlight}</div></div>:<div className="source-image-paper" ref={paper}><img key={attempt} alt="Original uploaded invoice" src={url} onLoad={()=>setPhase('ready')} onError={()=>{setPhase('error');setError('This image could not be displayed.');}}/>{highlight}</div>}

   {waiting&&<div className="source-loading" role="status"><LoaderCircle size={24}/>Loading original…</div>}
   {phase==='error'&&<div className="source-preview-error" role="alert"><FileText size={28}/><p>{error}</p><button className="secondary" onClick={()=>{setPhase('loading');setError('');setAttempt(value=>value+1);}}><RefreshCw size={15}/>Retry preview</button></div>}
  </div>
  {isPdf&&<details className="source-page-text"><summary>Read page text</summary><p>{waiting?'Loading page text…':pageText||'No embedded text is available on this page. Inspect the original image.'}</p></details>}
 </div>;
}
