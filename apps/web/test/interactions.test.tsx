import React,{useState} from 'react';
import {afterEach,expect,it,vi} from 'vitest';
import {cleanup,fireEvent,render,screen,within} from '@testing-library/react';
import {ActionTray,InvoiceStatus,ProcessingPipeline,RollingCount} from '../src/WorkspaceInteractions';
import WorkflowTour from '../src/WorkflowTour';
import QuickInvoiceEdit,{quickValues} from '../src/QuickInvoiceEdit';

afterEach(()=>{cleanup();vi.unstubAllGlobals();});
it('renders actual counts accessibly while keeping previous animated digits hidden',()=>{
 const view=render(<RollingCount value={41}/>);expect(view.container.querySelector('.sr-only')?.textContent).toBe('41');
 view.rerender(<RollingCount value={39}/>);expect(view.container.querySelector('.sr-only')?.textContent).toBe('39');
 expect(view.container.querySelector('[aria-hidden=true]')?.textContent).toBe('4139');
});
it('uses actual states and counts and navigates to each workflow queue',()=>{
 const onSelect=vi.fn();render(<ProcessingPipeline documents={[{status:'queued'},{status:'processing'},{status:'review_required'},{status:'approved'},{status:'processing_failed'}]} onSelect={onSelect}/>);
 for(const [name,status] of [['Queued','queued'],['Processing','processing'],['Needs review','review_required'],['Approved','approved']]){fireEvent.click(screen.getByRole('button',{name:`${name}: 1 invoices`}));expect(onSelect).toHaveBeenLastCalledWith(status);}
 fireEvent.click(screen.getByRole('button',{name:'1 need attention · View details'}));expect(onSelect).toHaveBeenLastCalledWith('processing_failed');
 expect(screen.queryByRole('progressbar')).toBeNull();
});
it('keeps unknown states honest instead of presenting them as approved',()=>{
 render(<InvoiceStatus status="future-state"/>);expect(screen.getByText('Unavailable')).toBeTruthy();
});
it('expands context actions, permits only eligible retries/exports, and clears selection',()=>{
 const props={count:2,approved:0,failed:0,busy:false,format:'csv',onReview:vi.fn(),onExport:vi.fn(),onRetry:vi.fn(),onTrash:vi.fn(),onClear:vi.fn()};
 const view=render(<ActionTray {...props}/>);expect(screen.getByRole('button',{name:/Export CSV/})).toHaveProperty('disabled',true);
 expect(screen.queryByRole('button',{name:/Retry failed/})).toBeNull();fireEvent.click(screen.getByRole('button',{name:'More selection actions'}));
 expect(screen.getByRole('button',{name:/Retry failed/})).toHaveProperty('disabled',true);
 view.rerender(<ActionTray {...props} approved={1} failed={1}/>);fireEvent.click(screen.getByRole('button',{name:/Export CSV/}));expect(props.onExport).toHaveBeenCalledOnce();
 fireEvent.click(screen.getByRole('button',{name:/Retry failed/}));expect(props.onRetry).toHaveBeenCalledOnce();
 fireEvent.click(screen.getByRole('button',{name:'Move to trash'}));expect(props.onTrash).toHaveBeenCalledOnce();
 fireEvent.click(screen.getByRole('button',{name:'Clear selection'}));expect(props.onClear).toHaveBeenCalledOnce();
});
it('locks all selection mutations while a batch is running',()=>{
 render(<ActionTray count={2} approved={1} failed={1} busy format="xlsx" onReview={vi.fn()} onExport={vi.fn()} onRetry={vi.fn()} onTrash={vi.fn()} onClear={vi.fn()}/>);
 for(const button of screen.getAllByRole('button'))expect(button).toHaveProperty('disabled',true);
 expect(screen.getByRole('status').textContent).toContain('Working on your selection');
});
it('supports keyboard exploration of the illustrative workflow and real section destinations',()=>{
 render(<WorkflowTour/>);const bring=screen.getByRole('tab',{name:'Bring it in'});fireEvent.keyDown(bring,{key:'ArrowRight'});
 expect(screen.getByRole('tab',{name:'Extract'}).getAttribute('aria-selected')).toBe('true');
 expect(screen.getByRole('tabpanel').textContent).toContain('Start from a draft');
 fireEvent.keyDown(screen.getByRole('tab',{name:'Extract'}),{key:'End'});
 expect(document.activeElement).toBe(screen.getByRole('tab',{name:'Hand off'}));
 expect(within(screen.getByRole('tabpanel')).getByRole('link',{name:'Explore handoff packs'}).getAttribute('href')).toBe('#handoff');
 expect(screen.getByText(/not a live processing job/)).toBeTruthy();
});

const doc={id:'draft',name:'invoice.pdf',version:3,status:'review_required',result:{fields:{supplier_name:{value:'Cedar'},invoice_number:{value:'SAMPLE-1042'},invoice_date:{value:'15/11/2026'},invoice_total:{value:'1180.00'}},line_items:[{description:'Paper',quantity:'2',unit_price:'250',source_id:'original-row'}]}};
function QuickHarness({version=3,status='review_required',onSaved=vi.fn(),onClose=vi.fn()}:{version?:number;status?:string;onSaved?:(d:unknown)=>void;onClose?:()=>void}){const [values,setValues]=useState(quickValues(doc));return <QuickInvoiceEdit doc={doc} workspaceId="client-a" currentVersion={version} currentStatus={status} values={values} onChange={setValues} onSaved={onSaved} onClose={onClose} onReview={vi.fn()}/>;}
function reply(body:unknown,status=200){return new Response(JSON.stringify(body),{status,headers:{'Content-Type':'application/json'}});}
const validation={workspace_id:'client-a',document_id:'draft',version:3,review_checks:{items:[],error_count:0}};
it('checks edits without saving, then saves only the draft fields with the original version and workspace',async()=>{
 const saved=vi.fn();const api=vi.fn(async(path:string)=>reply(path.endsWith('/validate')?validation:{...doc,version:4}));vi.stubGlobal('fetch',api);
 render(<QuickHarness onSaved={saved}/>);fireEvent.change(screen.getByLabelText('Supplier name'),{target:{value:'Cedar corrected'}});fireEvent.click(screen.getByRole('button',{name:'Save draft details'}));
 await screen.findByText('Small correction. Same review trail.');await vi.waitFor(()=>expect(saved).toHaveBeenCalledOnce());
 expect(api.mock.calls.map(([path])=>path)).toEqual(['/api/v1/documents/draft/review/validate','/api/v1/documents/draft/fields']);
 const calls=(api.mock.calls as unknown as [string,RequestInit][]);expect(new Headers(calls[1][1].headers).get('X-Workspace-ID')).toBe('client-a');
 expect(JSON.parse(calls[0][1].body as string).items).toEqual(doc.result.line_items);
 expect(JSON.parse(calls[1][1].body as string)).toEqual({version:3,fields:{...quickValues(doc),supplier_name:'Cedar corrected'}});
 expect(calls[1][1].method).toBe('PATCH');
});
it('retains an invalid date draft and never sends its write request',async()=>{
 const api=vi.fn(async()=>reply({...validation,review_checks:{items:[{status:'error',fields:['invoice_date'],message:'The invoice date does not exist.'}],error_count:1}}));vi.stubGlobal('fetch',api);
 render(<QuickHarness/>);fireEvent.change(screen.getByLabelText('Invoice date'),{target:{value:'31/02/2026'}});fireEvent.click(screen.getByRole('button',{name:'Save draft details'}));
 await screen.findByText('The invoice date does not exist.');expect(api).toHaveBeenCalledTimes(1);expect(screen.getByLabelText('Invoice date')).toHaveProperty('value','31/02/2026');
});
it('rejects mismatched validation scope and server version conflicts without losing changes',async()=>{
 const api=vi.fn(async()=>reply({...validation,workspace_id:'client-b'}));vi.stubGlobal('fetch',api);render(<QuickHarness/>);
 fireEvent.change(screen.getByLabelText('Supplier name'),{target:{value:'Unsaved supplier'}});fireEvent.click(screen.getByRole('button',{name:'Save draft details'}));
 await screen.findByText('The check did not match this invoice. Reopen the editor.');expect(api).toHaveBeenCalledTimes(1);
 api.mockImplementation(async()=>reply({detail:'Document changed. Reopen the review before saving.'},409));
 fireEvent.click(screen.getByRole('button',{name:'Save draft details'}));await screen.findByText('Document changed. Reopen the review before saving.');expect(screen.getByLabelText('Supplier name')).toHaveProperty('value','Unsaved supplier');
});
it('prevents writes after another user approves or edits the invoice',()=>{
 const api=vi.fn();vi.stubGlobal('fetch',api);const view=render(<QuickHarness version={4}/>);
 expect(screen.getByRole('button',{name:'Save draft details'})).toHaveProperty('disabled',true);
 view.rerender(<QuickHarness status="approved"/>);expect(screen.getByRole('button',{name:'Save draft details'})).toHaveProperty('disabled',true);expect(api).not.toHaveBeenCalled();
});
it('protects dirty quick edits until the user explicitly discards them',()=>{
 const close=vi.fn();render(<QuickHarness onClose={close}/>);fireEvent.change(screen.getByLabelText('Supplier name'),{target:{value:'Keep my edit'}});
 fireEvent.click(screen.getByRole('button',{name:'Close quick editor'}));fireEvent.click(screen.getByRole('button',{name:'Keep editing'}));expect(close).not.toHaveBeenCalled();expect(screen.getByLabelText('Supplier name')).toHaveProperty('value','Keep my edit');
 fireEvent.click(screen.getByRole('button',{name:'Close quick editor'}));fireEvent.click(screen.getByRole('button',{name:'Discard edits'}));expect(close).toHaveBeenCalledOnce();
});
