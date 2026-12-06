import React from 'react';
import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import {act,cleanup,fireEvent,render,screen,waitFor} from '@testing-library/react';
import SourcePreview from '../src/SourcePreview';
import {openPdf} from '../src/pdfRenderer';
vi.mock('../src/pdfRenderer',()=>({openPdf:vi.fn()}));

let destroy:ReturnType<typeof vi.fn>,getPage:ReturnType<typeof vi.fn>;
beforeEach(()=>{
 destroy=vi.fn();getPage=vi.fn().mockResolvedValue({getViewport:({scale}:{scale:number})=>({width:600*scale,height:800*scale}),render:()=>({promise:Promise.resolve(),cancel:vi.fn()}),getTextContent:async()=>({items:[{str:'Original invoice text'}]})});
 vi.mocked(openPdf).mockResolvedValue({promise:Promise.resolve({numPages:2,getPage}),destroy} as any);
 vi.stubGlobal('fetch',vi.fn().mockResolvedValue({ok:true,arrayBuffer:async()=>new Uint8Array([1,2,3]).buffer}));
});
afterEach(()=>{cleanup();vi.unstubAllGlobals();vi.clearAllMocks();});
it('labels a comparison original without offering irrelevant field-source instructions',async()=>{
 render(<SourcePreview id="other-invoice" mime="application/pdf" comparison/>);
 await screen.findByRole('img',{name:'Original invoice page 1'});
 expect(screen.getByText('Comparison original')).toBeTruthy();
 expect(screen.getByText('Compare this original with the invoice you are reviewing.')).toBeTruthy();
 expect(screen.queryByText('Choose a field’s source to locate it here.')).toBeNull();
});

it('renders a page, supports navigation and zoom, and releases the PDF worker',async()=>{
 const {unmount}=render(<SourcePreview id="invoice" mime="application/pdf"/>);
 await screen.findByRole('img',{name:'Original invoice page 1'});
 await waitFor(()=>expect(screen.getByRole('button',{name:'Next original page'})).toHaveProperty('disabled',false));
 fireEvent.click(screen.getByRole('button',{name:'Next original page'}));
 await screen.findByRole('img',{name:'Original invoice page 2'});expect(getPage).toHaveBeenCalledWith(2);
 fireEvent.change(screen.getByRole('combobox',{name:'Original document zoom'}),{target:{value:'2'}});
 await waitFor(()=>expect((screen.getByRole('combobox',{name:'Original document zoom'}) as HTMLSelectElement).disabled).toBe(false));
 expect(screen.getByText('Original invoice text')).toBeTruthy();
 unmount();expect(destroy).toHaveBeenCalledOnce();
});
it('shows a retryable error instead of a blank preview',async()=>{
 vi.stubGlobal('fetch',vi.fn().mockResolvedValueOnce({ok:false,status:503}).mockResolvedValueOnce({ok:true,arrayBuffer:async()=>new Uint8Array([1]).buffer}));
 render(<SourcePreview id="invoice" mime="application/pdf"/>);
 expect(await screen.findByRole('alert')).toHaveProperty('textContent',expect.stringContaining('original is unavailable'));
 fireEvent.click(screen.getByRole('button',{name:'Retry preview'}));
 expect(await screen.findByRole('img',{name:'Original invoice page 1'})).toBeTruthy();
});
it('does not start a PDF worker after leaving a pending preview',async()=>{
 let release:((value:unknown)=>void)|undefined;vi.stubGlobal('fetch',vi.fn(()=>new Promise(resolve=>{release=resolve;})));
 const {unmount}=render(<SourcePreview id="invoice" mime="application/pdf"/>);unmount();
 await act(async()=>release?.({ok:true,arrayBuffer:async()=>new Uint8Array([1]).buffer}));
 expect(openPdf).not.toHaveBeenCalled();
});
it('jumps to a selected source page and overlays the source at every zoom',async()=>{
 const selection={field:'invoice_total',label:'Invoice total',requestId:1,evidence:{page:2,text:'Grand total',bbox:null,display_bbox:[.2,.3,.6,.4]}};
 const clear=vi.fn();
 render(<SourcePreview id="invoice" mime="application/pdf" selection={selection} onClear={clear}/>);
 await screen.findByRole('img',{name:'Original invoice page 2'});
 const highlight=await screen.findByRole('img',{name:'Invoice total source highlight'});
 expect(highlight.style.left).toBe('20%');expect(highlight.style.top).toBe('30%');
 fireEvent.change(screen.getByRole('combobox',{name:'Original document zoom'}),{target:{value:'1.5'}});
 await waitFor(()=>expect((screen.getByRole('combobox',{name:'Original document zoom'}) as HTMLSelectElement).disabled).toBe(false));
 expect(screen.getByRole('img',{name:'Invoice total source highlight'}).style.left).toBe('20%');
 fireEvent.click(screen.getByRole('button',{name:'Clear source highlight'}));expect(clear).toHaveBeenCalledOnce();
});
it('shows page-only evidence when there is no reliable source rectangle',async()=>{
 render(<SourcePreview id="invoice" mime="application/pdf" selection={{field:'supplier_name',label:'Supplier name',requestId:1,evidence:{page:1,text:'Supplier',bbox:null}}}/>);
 await screen.findByRole('img',{name:'Original invoice page 1'});
 expect(await screen.findByText('Page only · exact region unavailable')).toBeTruthy();
 expect(screen.queryByRole('img',{name:'Supplier name source highlight'})).toBeNull();
});
it('does not mistake legacy OCR coordinates for native text evidence',async()=>{
 const selection={field:'invoice_total',label:'Invoice total',requestId:1,evidence:{page:1,text:'Grand total',bbox:[100,200,200,220]}};
 render(<SourcePreview id="legacy-scan" mime="application/pdf" selection={selection}/>);
 await screen.findByRole('img',{name:'Original invoice page 1'});
 expect(await screen.findByText('Page only · exact region unavailable')).toBeTruthy();
 expect(screen.queryByRole('img',{name:'Invoice total source highlight'})).toBeNull();
});
it('supports legacy PDF rectangles when the original has native text',async()=>{
 getPage.mockResolvedValue({getViewport:({scale}:{scale:number})=>({width:600*scale,height:800*scale}),rotate:0,render:()=>({promise:Promise.resolve(),cancel:vi.fn()}),getTextContent:async()=>({items:[{str:'Supplier: Legacy Supplies. Invoice number LEGACY-1. Grand total: 1180.00'}]})});
 render(<SourcePreview id="legacy-native" mime="application/pdf" selection={{field:'invoice_total',label:'Invoice total',requestId:1,evidence:{page:1,text:'Grand total: 1180.00',bbox:[100,200,200,220]}}}/>);
 const highlight=await screen.findByRole('img',{name:'Invoice total source highlight'});
 expect(highlight.style.top).toBe('25%');
});
