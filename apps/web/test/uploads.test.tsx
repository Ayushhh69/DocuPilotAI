import React from 'react';
import {act,cleanup,fireEvent,render,renderHook,screen,waitFor} from '@testing-library/react';
import {afterEach,expect,it,vi} from 'vitest';
import {sendUpload,useUploadQueue,type UploadTransport,validateUpload,UploadError} from '../src/uploadQueue';
import UploadCenter from '../src/UploadCenter';

afterEach(()=>{cleanup();vi.unstubAllGlobals();});
const file=(name='invoice.pdf')=>new File(['%PDF-fixture'],name,{type:'application/pdf'});
function deferred<T>(){let resolve!:(value:T)=>void;const promise=new Promise<T>(done=>{resolve=done;});return {promise,resolve};}

it('continues a mixed batch and retries an interrupted file using the original attempt key',async()=>{
 let failed=false;const received=vi.fn();
 const transport=vi.fn<UploadTransport>().mockImplementation(async(f)=>{if(f.name==='first.pdf'&&!failed){failed=true;throw new Error('Connection interrupted');}return {id:f.name,status:'queued'};});
 const {result}=renderHook(()=>useUploadQueue('a',received,transport));
 act(()=>{result.current.add([file('first.pdf'),file('bad.txt'),file('last.pdf')]);});
 await waitFor(()=>expect(result.current.items.map(item=>item.status)).toEqual(['error','error','received']));
 expect(transport).toHaveBeenCalledTimes(2);const key=transport.mock.calls[0][1];
 act(()=>result.current.retry(result.current.items[0].id));
 await waitFor(()=>expect(result.current.items[0].status).toBe('received'));
 expect(transport.mock.calls[2][1]).toBe(key);expect(received).toHaveBeenCalledTimes(2);
 expect(result.current.busy).toBe(false);
});

it('pauses a waiting file without sending it and can resume it later',async()=>{
 const first=deferred<{id:string;status:string}>();
 const transport=vi.fn<UploadTransport>().mockImplementationOnce(()=>first.promise).mockResolvedValue({id:'second',status:'queued'});
 const {result}=renderHook(()=>useUploadQueue('a',vi.fn(),transport));
 act(()=>{result.current.add([file('first.pdf'),file('second.pdf')]);});
 act(()=>result.current.pause(result.current.items[1].id));
 await act(async()=>first.resolve({id:'first',status:'queued'}));
 expect(transport).toHaveBeenCalledTimes(1);expect(result.current.items[1].status).toBe('paused');
 act(()=>result.current.retry(result.current.items[1].id));
 await waitFor(()=>expect(result.current.items[1].status).toBe('received'));
});

it('aborts an active transfer and resumes safely with the same key',async()=>{
 const transport=vi.fn<UploadTransport>().mockImplementationOnce((_f,_k,_s,_p,signal)=>new Promise((_resolve,reject)=>signal.addEventListener('abort',()=>reject(new DOMException('paused','AbortError'))))).mockResolvedValue({id:'received',status:'queued'});
 const {result}=renderHook(()=>useUploadQueue('a',vi.fn(),transport));
 act(()=>result.current.add([file()]));const key=result.current.items[0].id;
 act(()=>result.current.pause(key));await waitFor(()=>expect(result.current.items[0].status).toBe('paused'));
 act(()=>result.current.retry(key));await waitFor(()=>expect(result.current.items[0].status).toBe('received'));
 expect(transport.mock.calls[0][1]).toBe(transport.mock.calls[1][1]);
});

it('ignores late progress and responses from the previous workspace',async()=>{
 const old=deferred<{id:string;status:string}>(),current=deferred<{id:string;status:string}>();const received=vi.fn();
 const transport=vi.fn<UploadTransport>().mockImplementationOnce(()=>old.promise).mockImplementationOnce(()=>current.promise);
 const {result,rerender}=renderHook(({scope})=>useUploadQueue(scope,received,transport),{initialProps:{scope:'a'}});
 act(()=>result.current.add([file('old.pdf')]));rerender({scope:'b'});
 act(()=>result.current.add([file('new.pdf')]));
 act(()=>transport.mock.calls[0][3](88));
 await act(async()=>old.resolve({id:'old',status:'queued'}));
 expect(result.current.items).toHaveLength(1);expect(result.current.items[0].file.name).toBe('new.pdf');expect(result.current.items[0].progress).toBe(0);expect(received).not.toHaveBeenCalled();
 await act(async()=>current.resolve({id:'new',status:'queued'}));expect(received).toHaveBeenCalledTimes(1);
 expect(transport.mock.calls.map(call=>call[2])).toEqual(['a','b']);
});

it('shows file errors, a real receipt count, and working queue actions',async()=>{
 const transport=vi.fn<UploadTransport>().mockResolvedValue({id:'invoice',status:'queued'});const view=vi.fn();
 function Harness(){const queue=useUploadQueue('a',vi.fn(),transport);return <UploadCenter queue={queue} onView={view}/>;}
 render(<Harness/>);
 fireEvent.change(screen.getByLabelText('Choose invoice files'),{target:{files:[file('invoice.pdf'),new File([],'empty.pdf')]}});
 await screen.findByText('1 of 2 received');expect(screen.getByText('This file is empty. Choose a PDF, JPEG, PNG or WebP.')).toBeTruthy();
 expect(screen.getByRole('progressbar',{name:'Batch received'}).getAttribute('aria-valuenow')).toBe('1');
 fireEvent.click(screen.getByRole('button',{name:'View documents'}));expect(view).toHaveBeenCalledOnce();
 fireEvent.click(screen.getByRole('button',{name:'Remove empty.pdf from upload list'}));await screen.findByText('1 of 1 received');
 fireEvent.click(screen.getByRole('button',{name:'Clear finished'}));expect(screen.queryByRole('region',{name:'Upload queue'})).toBeNull();
});

it('bounds selection and validates size before transfer',()=>{
 const large=file();Object.defineProperty(large,'size',{value:20*1024*1024+1});expect(validateUpload(large)).toContain('over 20 MB');
 const transport=vi.fn<UploadTransport>();const {result}=renderHook(()=>useUploadQueue('a',vi.fn(),transport));
 let skipped;act(()=>{skipped=result.current.add(Array.from({length:105},()=>new File([],'empty.pdf')));});
 expect(skipped).toBe(5);expect(result.current.items).toHaveLength(100);expect(transport).not.toHaveBeenCalled();
});

it('does not offer ineffective retries for a permanent server rejection',async()=>{
 const transport=vi.fn<UploadTransport>().mockRejectedValue(new UploadError('Invalid PDF. Choose another file.',false));
 function Harness(){const queue=useUploadQueue('a',vi.fn(),transport);return <UploadCenter queue={queue} onView={vi.fn()}/>;}
 render(<Harness/>);fireEvent.change(screen.getByLabelText('Choose invoice files'),{target:{files:[file('damaged.pdf')]}});
 await screen.findByText('Invalid PDF. Choose another file.');
 expect(screen.queryByRole('button',{name:'Retry damaged.pdf'})).toBeNull();
 expect(screen.getByRole('button',{name:'Remove damaged.pdf from upload list'})).toBeTruthy();
});

it('sends workspace and receipt headers and reports actual transfer progress',async()=>{
 let xhr:any;
 class FakeXHR{
  upload:any={};status=202;responseText=JSON.stringify({id:'server',status:'queued'});timeout=0;
  onload:any;onerror:any;onabort:any;onloadend:any;ontimeout:any;
  headers:Record<string,string>={};open=vi.fn();send=vi.fn();abort=()=>this.onabort();setRequestHeader=(key:string,value:string)=>{this.headers[key]=value;};
  constructor(){xhr=this;}
 }
 vi.stubGlobal('XMLHttpRequest',FakeXHR);const progress=vi.fn();const controller=new AbortController();
 const pending=sendUpload(file(),'attempt','workspace',progress,controller.signal);
 expect(xhr.headers).toEqual({'X-Workspace-ID':'workspace','Idempotency-Key':'attempt'});expect(xhr.send.mock.calls[0][0]).toBeInstanceOf(FormData);
 xhr.upload.onprogress({lengthComputable:true,loaded:1,total:2});expect(progress).toHaveBeenLastCalledWith(50);
 xhr.upload.onprogress({lengthComputable:true,loaded:2,total:2});expect(progress).toHaveBeenLastCalledWith(99);
 xhr.onload();xhr.onloadend();expect(await pending).toEqual({id:'server',status:'queued'});
 const malformed=sendUpload(file(),'attempt','workspace',vi.fn(),new AbortController().signal);
 const rejection=expect(malformed).rejects.toThrow('The server response could not be read');
 xhr.responseText='null';xhr.onload();xhr.onloadend();await rejection;
});
