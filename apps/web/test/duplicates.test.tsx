import React from 'react';
import {afterEach,expect,it,vi} from 'vitest';
import {act,cleanup,fireEvent,render,screen,waitFor} from '@testing-library/react';
import DuplicateInvoices from '../src/DuplicateInvoices';
vi.mock('../src/SourcePreview',()=>({default:({id,comparison}:{id:string;comparison:boolean})=><div>Original {id} {comparison?'comparison':''}</div>}));
const props={id:'current',version:2,workspaceId:'client-a',fields:{supplier_name:'Draft supplier',invoice_number:'INV-1',gstin:''},readOnly:false};
const candidate={id:'match',name:'Prior invoice.pdf',mime:'application/pdf',status:'approved',supplier_name:'Draft supplier',gstin:'',invoice_number:'INV-1',invoice_date:'2025-11-17',invoice_total:'1180.00',currency:'INR',reason:'supplier_and_number'};
const report={document_id:'current',version:2,workspace_id:'client-a',ready:true,candidates:[candidate]};
const response=(body=report)=>({ok:true,json:async()=>body});
afterEach(()=>{cleanup();vi.unstubAllGlobals();vi.useRealTimers();});

it('compares only on request and opens a comparison original without leaving or saving the draft',async()=>{
 const fetchMock=vi.fn().mockResolvedValue(response());vi.stubGlobal('fetch',fetchMock);
 render(<DuplicateInvoices {...props}/>);expect(fetchMock).not.toHaveBeenCalled();
 fireEvent.click(screen.getByRole('button',{name:'Compare invoices'}));
 expect(await screen.findByText('Prior invoice.pdf')).toBeTruthy();
 const [url,options]=fetchMock.mock.calls[0];expect(url).toBe('/api/v1/documents/current/duplicates/check');
 expect(options.headers['X-Workspace-ID']).toBe('client-a');
 expect(JSON.parse(options.body)).toEqual({version:2,fields:props.fields});
 fireEvent.click(screen.getByRole('button',{name:'Compare original'}));
 expect(screen.getByRole('region',{name:'Comparison original for Prior invoice.pdf'})).toBeTruthy();
 expect(screen.getByText('Original match comparison')).toBeTruthy();
 fireEvent.click(screen.getByRole('button',{name:'Hide original'}));
 expect(screen.queryByText('Original match comparison')).toBeNull();expect(fetchMock).toHaveBeenCalledOnce();
});

it('uses the saved read endpoint for viewers',async()=>{
 const fetchMock=vi.fn().mockResolvedValue(response());vi.stubGlobal('fetch',fetchMock);
 render(<DuplicateInvoices {...props} readOnly/>);fireEvent.click(screen.getByRole('button',{name:'Compare invoices'}));
 await screen.findByText('Prior invoice.pdf');
 expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/documents/current/duplicates?version=2');
 expect(fetchMock.mock.calls[0][1].method).toBeUndefined();
});

it('rechecks edited identity and ignores late results for older draft values',async()=>{
 let finish:((response:unknown)=>void)|undefined;
 const fetchMock=vi.fn().mockImplementationOnce(()=>new Promise(resolve=>{finish=resolve;})).mockResolvedValue(response({...report,candidates:[]}));vi.stubGlobal('fetch',fetchMock);
 const {rerender}=render(<DuplicateInvoices {...props}/>);fireEvent.click(screen.getByRole('button',{name:'Compare invoices'}));
 await waitFor(()=>expect(fetchMock).toHaveBeenCalledOnce());
 rerender(<DuplicateInvoices {...props} fields={{...props.fields,invoice_number:'NEW-2'}}/>);
 await screen.findByText('No matching invoice identities found');
 await act(async()=>finish?.(response()));
 expect(screen.queryByText('Prior invoice.pdf')).toBeNull();
 expect(JSON.parse(fetchMock.mock.calls[1][1].body).fields.invoice_number).toBe('NEW-2');
});

it('times out safely and lets the reviewer retry',async()=>{
 vi.useFakeTimers();const fetchMock=vi.fn().mockImplementationOnce(()=>new Promise(()=>{})).mockResolvedValue(response());vi.stubGlobal('fetch',fetchMock);
 render(<DuplicateInvoices {...props}/>);fireEvent.click(screen.getByRole('button',{name:'Compare invoices'}));
 await act(async()=>vi.advanceTimersByTimeAsync(10400));
 expect(screen.getByText('Comparison took too long. Retry without losing your draft.')).toBeTruthy();
 fireEvent.click(screen.getByRole('button',{name:'Check again'}));await act(async()=>vi.advanceTimersByTimeAsync(400));
 expect(screen.getByText('Prior invoice.pdf')).toBeTruthy();
});

it('rejects a result associated with another workspace',async()=>{
 vi.stubGlobal('fetch',vi.fn().mockResolvedValue(response({...report,workspace_id:'other-client'})));
 render(<DuplicateInvoices {...props}/>);fireEvent.click(screen.getByRole('button',{name:'Compare invoices'}));
 expect(await screen.findByText('The comparison did not match this invoice. Reopen the review.')).toBeTruthy();
 expect(screen.queryByText('Prior invoice.pdf')).toBeNull();
});

it('reveals more results in small groups and opens at most one original',async()=>{
 vi.stubGlobal('fetch',vi.fn().mockResolvedValue(response({...report,candidates:Array.from({length:7},(_,index)=>({...candidate,id:'match-'+index,name:`Prior ${index}.pdf`}))})));
 render(<DuplicateInvoices {...props}/>);fireEvent.click(screen.getByRole('button',{name:'Compare invoices'}));
 await screen.findByText('Prior 0.pdf');expect(screen.getAllByRole('button',{name:'Compare original'})).toHaveLength(5);
 fireEvent.click(screen.getByRole('button',{name:'Show 2 more matches'}));expect(screen.getAllByRole('button',{name:'Compare original'})).toHaveLength(7);
 fireEvent.click(screen.getAllByRole('button',{name:'Compare original'})[0]);
 fireEvent.click(screen.getAllByRole('button',{name:'Compare original'})[0]);
 expect(screen.getAllByRole('region',{name:/Comparison original for/})).toHaveLength(1);
});
