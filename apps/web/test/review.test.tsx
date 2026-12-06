import React from 'react';
import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import {act,cleanup,fireEvent,render,screen,waitFor} from '@testing-library/react';
import ReviewForm,{type ReviewDocument,type Checks} from '../src/ReviewForm';

const checks:Checks={items:[{code:'date',label:'Invoice date',status:'pass',message:'The date exists on the calendar.',fields:[]}],error_count:0,required_completed:4,required_total:4};
const doc:ReviewDocument={id:'invoice',version:3,status:'review_required',result:{currency:'INR',fields:Object.fromEntries(Object.entries({supplier_name:'Supplier',invoice_number:'INV-1',invoice_date:'15/11/2026',subtotal:'1000',tax:'180',invoice_total:'1180'}).map(([key,value])=>[key,{value,confidence:'Rule match',evidence:[]}])),line_items:[],review_checks:checks}};
const props={doc,workspaceId:'client-a',readOnly:false,onSaved:vi.fn(),onDelete:vi.fn(),onBusy:vi.fn(),onDirty:vi.fn()};
beforeEach(()=>vi.clearAllMocks());
afterEach(()=>{cleanup();vi.unstubAllGlobals();vi.useRealTimers();});
it('saves the field draft and newly entered rows in one approval request',async()=>{
 const fetchMock=vi.fn().mockResolvedValue({ok:true,json:async()=>({...doc,status:'approved',version:4})});vi.stubGlobal('fetch',fetchMock);
 render(<ReviewForm {...props}/>);
 fireEvent.change(screen.getByRole('textbox',{name:'Supplier name'}),{target:{value:'Corrected supplier'}});
 fireEvent.click(screen.getByRole('button',{name:'Add row'}));
 fireEvent.change(screen.getByRole('textbox',{name:'Item 1 description'}),{target:{value:'Paper'}});
 fireEvent.change(screen.getByRole('spinbutton',{name:'Item 1 quantity'}),{target:{value:'2'}});
 fireEvent.change(screen.getByRole('spinbutton',{name:'Item 1 unit price'}),{target:{value:'500'}});
 fireEvent.click(screen.getByRole('button',{name:'Save & approve'}));
 await waitFor(()=>expect(props.onSaved).toHaveBeenCalledOnce());
 expect(fetchMock).toHaveBeenCalledOnce();
 const [url,options]=fetchMock.mock.calls[0];expect(url).toBe('/api/v1/documents/invoice/review');
 expect(options.headers['X-Workspace-ID']).toBe('client-a');
 expect(JSON.parse(options.body)).toMatchObject({version:3,fields:{supplier_name:'Corrected supplier'},items:[{description:'Paper',quantity:'2',unit_price:'500'}],approve:true});
});
it('retains rejected drafts and shows the current draft checks before retrying',async()=>{
 const invalid={...checks,error_count:1,items:[{code:'date',label:'Invoice date',status:'error',message:'Enter a real calendar date.',fields:['invoice_date']}]};
 const fetchMock=vi.fn().mockResolvedValueOnce({ok:false,json:async()=>({detail:{message:'Fix the highlighted checks before approval.',review_checks:invalid}})}).mockResolvedValueOnce({ok:true,json:async()=>({...doc,status:'approved',version:4})});vi.stubGlobal('fetch',fetchMock);
 render(<ReviewForm {...props}/>);
 const input=screen.getByRole('textbox',{name:'Invoice date'}) as HTMLInputElement;
 fireEvent.change(input,{target:{value:'31/02/2026'}});fireEvent.click(screen.getByRole('button',{name:'Save & approve'}));
 expect(await screen.findByRole('alert')).toHaveProperty('textContent','Fix the highlighted checks before approval.');
 expect(input.value).toBe('31/02/2026');expect(input.getAttribute('aria-invalid')).toBe('true');expect(screen.getByText('Draft checks')).toBeTruthy();
 fireEvent.change(input,{target:{value:'28/02/2026'}});fireEvent.click(screen.getByRole('button',{name:'Save & approve'}));
 await waitFor(()=>expect(props.onSaved).toHaveBeenCalledOnce());
});
it('prevents viewer edits and approval',()=>{
 render(<ReviewForm {...props} readOnly/>);
 expect((screen.getByRole('textbox',{name:'Supplier name'}) as HTMLInputElement).readOnly).toBe(true);
 for(const name of ['Add row','Save changes','Save & approve','Move invoice to trash'])expect((screen.getByRole('button',{name}) as HTMLButtonElement).disabled).toBe(true);
});
it('does not commit a late UI response after leaving the review',async()=>{
 let release:((value:unknown)=>void)|undefined;
 vi.stubGlobal('fetch',vi.fn(()=>new Promise(resolve=>{release=resolve;})));
 const {unmount}=render(<ReviewForm {...props}/>);fireEvent.click(screen.getByRole('button',{name:'Save changes'}));
 unmount();await act(async()=>release?.({ok:true,json:async()=>({...doc,version:4})}));
 expect(props.onSaved).not.toHaveBeenCalled();expect(props.onBusy).toHaveBeenLastCalledWith(false);
});
it('locates original evidence for an edited field without changing the draft',()=>{
 const evidence={page:2,text:'Original Supplier',bbox:[10,20,100,35],display_bbox:[.1,.2,.5,.3]};
 const original={...doc,result:{...doc.result,fields:{supplier_name:{value:'Corrected Supplier',confidence:'Edited',evidence:[evidence]}}}};
 const locate=vi.fn();render(<ReviewForm {...props} doc={original} readOnly onEvidence={locate}/>);
 fireEvent.click(screen.getByRole('button',{name:'Locate Supplier name source on page 2'}));
 expect(locate).toHaveBeenCalledWith('supplier_name','Supplier name',evidence);
 expect((screen.getByRole('textbox',{name:'Supplier name'}) as HTMLInputElement).value).toBe('Corrected Supplier');
});

function previewResponse(review_checks:Checks){return {ok:true,json:async()=>({document_id:doc.id,workspace_id:props.workspaceId,version:doc.version,review_checks})};}
const invalidDate:Checks={...checks,error_count:1,items:[{code:'date',label:'Invoice date',status:'error',message:'Enter a real calendar date.',fields:['invoice_date']}]};
it('checks the current draft automatically without saving and focuses a failing field',async()=>{
 const fetchMock=vi.fn().mockResolvedValue(previewResponse(invalidDate));vi.stubGlobal('fetch',fetchMock);
 render(<ReviewForm {...props}/>);const input=screen.getByRole('textbox',{name:'Invoice date'});
 fireEvent.change(input,{target:{value:'31/02/2026'}});
 expect(await screen.findByRole('button',{name:'Fix Invoice date'})).toBeTruthy();
 expect(props.onSaved).not.toHaveBeenCalled();expect(fetchMock).toHaveBeenCalledOnce();
 expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/documents/invoice/review/validate');
 expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toMatchObject({version:3,fields:{invoice_date:'31/02/2026'}});
 fireEvent.click(screen.getByRole('button',{name:'Fix Invoice date'}));expect(document.activeElement).toBe(input);
 expect(input.getAttribute('aria-invalid')).toBe('true');expect(screen.getByText('Draft checked. Your changes are still unsaved.')).toBeTruthy();
});

it('ignores checks for an older draft when its response arrives late',async()=>{
 let finish:((response:unknown)=>void)|undefined;
 const fetchMock=vi.fn().mockImplementationOnce(()=>new Promise(resolve=>{finish=resolve;})).mockResolvedValueOnce(previewResponse(checks));vi.stubGlobal('fetch',fetchMock);
 render(<ReviewForm {...props}/>);const input=screen.getByRole('textbox',{name:'Invoice date'});
 fireEvent.change(input,{target:{value:'31/02/2026'}});await waitFor(()=>expect(fetchMock).toHaveBeenCalledTimes(1));
 fireEvent.change(input,{target:{value:'28/02/2026'}});await waitFor(()=>expect(fetchMock).toHaveBeenCalledTimes(2));
 await screen.findByText('Draft checked. Your changes are still unsaved.');
 await act(async()=>finish?.(previewResponse(invalidDate)));
 expect(screen.queryByRole('button',{name:'Fix Invoice date'})).toBeNull();expect(input.getAttribute('aria-invalid')).toBe('false');
});

it('retries a failed draft check without discarding edits',async()=>{
 const fetchMock=vi.fn().mockRejectedValueOnce(new Error('Service unavailable')).mockResolvedValueOnce(previewResponse(checks));vi.stubGlobal('fetch',fetchMock);
 render(<ReviewForm {...props}/>);const input=screen.getByRole('textbox',{name:'Supplier name'}) as HTMLInputElement;
 fireEvent.change(input,{target:{value:'Draft supplier'}});await screen.findByText('Service unavailable');
 fireEvent.click(screen.getByRole('button',{name:'Retry checks'}));await screen.findByText('Draft checked. Your changes are still unsaved.');
 expect(input.value).toBe('Draft supplier');expect(props.onSaved).not.toHaveBeenCalled();
});

it('navigates to the exact invalid line-item input',async()=>{
 const itemChecks:Checks={...checks,error_count:1,items:[{code:'item_format',label:'Row formats',status:'error',message:'Enter a valid unit price.',fields:['line_items.0.unit_price']}]};
 vi.stubGlobal('fetch',vi.fn().mockResolvedValue(previewResponse(itemChecks)));
 render(<ReviewForm {...props}/>);fireEvent.click(screen.getByRole('button',{name:'Add row'}));
 fireEvent.click(await screen.findByRole('button',{name:'Fix Row formats'}));
 expect(document.activeElement).toBe(screen.getByRole('spinbutton',{name:'Item 1 unit price'}));
 expect(document.activeElement?.getAttribute('aria-invalid')).toBe('true');
});

it('ignores a pending preview after saving the draft',async()=>{
 let finish:((response:unknown)=>void)|undefined;
 const fetchMock=vi.fn().mockImplementationOnce(()=>new Promise(resolve=>{finish=resolve;})).mockResolvedValueOnce({ok:true,json:async()=>({...doc,version:4})});vi.stubGlobal('fetch',fetchMock);
 render(<ReviewForm {...props}/>);fireEvent.change(screen.getByRole('textbox',{name:'Supplier name'}),{target:{value:'Saved supplier'}});
 await waitFor(()=>expect(fetchMock).toHaveBeenCalledTimes(1));fireEvent.click(screen.getByRole('button',{name:'Save changes'}));
 await waitFor(()=>expect(props.onSaved).toHaveBeenCalledOnce());
 await act(async()=>finish?.(previewResponse(invalidDate)));
 expect(screen.queryByRole('button',{name:'Fix Invoice date'})).toBeNull();expect(screen.queryByText('Draft checks')).toBeNull();
});

it('times out a stalled check while retaining the editable draft',async()=>{
 vi.useFakeTimers();vi.stubGlobal('fetch',vi.fn(()=>new Promise(()=>{})));
 render(<ReviewForm {...props}/>);fireEvent.change(screen.getByRole('textbox',{name:'Supplier name'}),{target:{value:'Retained draft'}});
 await act(async()=>{await vi.advanceTimersByTimeAsync(500);});
 await act(async()=>{await vi.advanceTimersByTimeAsync(10000);});
 expect(screen.getByText('Draft checks took too long. Try again; your edits are still here.')).toBeTruthy();
 expect(screen.getByRole('button',{name:'Retry checks'})).toHaveProperty('disabled',false);
 expect(screen.getByRole('textbox',{name:'Supplier name'})).toHaveProperty('value','Retained draft');
});

it('shows GSTIN errors, focuses the identifier and retains the original draft',async()=>{
 const invalid:Checks={...checks,error_count:1,items:[{code:'gstin',label:'GSTIN format and check digit',status:'error',message:'The GSTIN check digit does not match.',fields:['gstin']}]};
 vi.stubGlobal('fetch',vi.fn().mockResolvedValue(previewResponse(invalid)));
 const invoice={...doc,result:{...doc.result,fields:{...doc.result.fields,gstin:{value:'',confidence:'Missing',evidence:[]}}}};
 render(<ReviewForm {...props} doc={invoice}/>);
 const input=screen.getByRole('textbox',{name:'GSTIN'});
 fireEvent.change(input,{target:{value:'27AAPFU0939F1ZO'}});
 fireEvent.click(await screen.findByRole('button',{name:'Fix GSTIN format and check digit'}));
 expect(document.activeElement).toBe(input);expect(input).toHaveProperty('value','27AAPFU0939F1ZO');
 expect(input.getAttribute('aria-invalid')).toBe('true');expect(props.onSaved).not.toHaveBeenCalled();
 expect(document.getElementById('review-gstin-status')?.textContent).toBe('The GSTIN check digit does not match.');
 expect(input.getAttribute('aria-describedby')).toContain('review-gstin-status');
 expect(screen.getByText('Optional. Checks format and check digit only; registration and supplier ownership are not verified.')).toBeTruthy();
});

it('compares the current unsaved invoice identity and keeps edits in the form',async()=>{
 const fetchMock=vi.fn(async(url:string,options:any)=>url.endsWith('/duplicates/check')?{ok:true,json:async()=>({document_id:doc.id,version:doc.version,workspace_id:props.workspaceId,ready:true,candidates:[]})}:previewResponse(checks));vi.stubGlobal('fetch',fetchMock);
 render(<ReviewForm {...props}/>);
 fireEvent.change(screen.getByRole('textbox',{name:'Invoice number'}),{target:{value:'UNSAVED-204'}});
 fireEvent.click(screen.getByRole('button',{name:'Compare invoices'}));
 await screen.findByText('No matching invoice identities found');
 const request=fetchMock.mock.calls.find(([url])=>url.endsWith('/duplicates/check'))!;
 expect(JSON.parse(request[1].body).fields.invoice_number).toBe('UNSAVED-204');
 expect(screen.getByRole('textbox',{name:'Invoice number'})).toHaveProperty('value','UNSAVED-204');
 expect(props.onSaved).not.toHaveBeenCalled();
});

it('shows the support reference for a server failure while preserving unsaved edits',async()=>{
 const reference='11111111-1111-4111-8111-111111111111';
 vi.stubGlobal('fetch',vi.fn().mockResolvedValue({ok:false,status:500,headers:new Headers({'X-Request-ID':reference}),json:async()=>({detail:'An unexpected error occurred.'})}));
 render(<ReviewForm {...props}/>);
 fireEvent.change(screen.getByRole('textbox',{name:'Invoice number'}),{target:{value:'RETAINED-42'}});
 fireEvent.click(screen.getByRole('button',{name:'Save changes'}));
 expect((await screen.findByRole('alert')).textContent).toContain('Reference: '+reference);
 expect(screen.getByRole('textbox',{name:'Invoice number'})).toHaveProperty('value','RETAINED-42');
 expect(props.onSaved).not.toHaveBeenCalled();
});

it('clears source selection when its detected row is removed',()=>{
 const id='a'.repeat(24),clear=vi.fn();const item={description:'Paper',quantity:'2',unit_price:'500',source_id:id};
 const detected={...doc,result:{...doc.result,line_items:[item],line_item_extraction:{status:'extracted',message:'Verify rows',warnings:[],rows:[{...item,line_total:'1000',evidence:[]}]}}};
 render(<ReviewForm {...props} doc={detected} activeEvidenceField={'item.'+id} onClearEvidence={clear}/>);
 fireEvent.click(screen.getByRole('button',{name:'Remove item 1'}));expect(clear).toHaveBeenCalledOnce();
});
