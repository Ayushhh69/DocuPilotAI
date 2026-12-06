import React from 'react';
import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import {act,cleanup,fireEvent,render,screen,waitFor} from '@testing-library/react';
import ExportCenter from '../src/ExportCenter';

const records=Array.from({length:12},(_,index)=>({id:`saved-${index}`,created:'2026-11-15T10:00:00Z',format:index%2?'csv':'xlsx',count:index+1}));
const props={workspaceId:'a',approved:2,needsReview:3,canExport:true,initialFormat:'csv',dateLocale:'en-IN',onCreate:vi.fn(),onReview:vi.fn()};
function response(body:unknown,ok=true){return {ok,json:async()=>body} as Response;}
beforeEach(()=>{
 vi.clearAllMocks();
 vi.stubGlobal('fetch',vi.fn(async(input:string)=>{
  const url=new URL(String(input),'http://localhost');
  const offset=Number(url.searchParams.get('offset')||0),format=url.searchParams.get('format'),q=url.searchParams.get('q');
  const filtered=records.filter(r=>(!format||format==='all'||r.format===format)&&(!q||r.id.includes(q)));
  return response({items:filtered.slice(offset,offset+10),total:filtered.length,workspace_id:'a'});
 }));
});
afterEach(()=>{cleanup();vi.unstubAllGlobals();vi.restoreAllMocks();});
it('paginates and searches the saved library on the server',async()=>{
 render(<ExportCenter {...props}/>);
 await screen.findByRole('button',{name:'Download export saved-0'});
 fireEvent.click(screen.getByRole('button',{name:'Next export page'}));
 expect(await screen.findByRole('button',{name:'Download export saved-10'})).toBeTruthy();
 expect(screen.queryByRole('button',{name:'Download export saved-0'})).toBeNull();
 fireEvent.change(screen.getByRole('textbox',{name:'Search export library'}),{target:{value:'saved-3'}});
 await screen.findByRole('button',{name:'Download export saved-3'});
 expect(screen.getByText('Page 1 of 1')).toBeTruthy();
 fireEvent.change(screen.getByRole('combobox',{name:'Filter export format'}),{target:{value:'xlsx'}});
 expect(await screen.findByText('No matching exports')).toBeTruthy();
 fireEvent.click(screen.getByRole('button',{name:'Clear filters'}));
 expect(await screen.findByRole('button',{name:'Download export saved-0'})).toBeTruthy();
});
it('creates the selected format and keeps review navigation working',async()=>{
 const create=vi.fn().mockResolvedValue(undefined),review=vi.fn();
 render(<ExportCenter {...props} onCreate={create} onReview={review}/>);
 fireEvent.click(screen.getByRole('button',{name:'Excel format'}));
 fireEvent.click(screen.getByRole('button',{name:'Export 2 approved invoices'}));
 await waitFor(()=>expect(create).toHaveBeenCalledWith('xlsx'));
 expect(await screen.findByText('Export created. Your download has started.')).toBeTruthy();
 fireEvent.click(screen.getByRole('button',{name:/3 invoices still need review/}));
 expect(review).toHaveBeenCalledOnce();
});
it('creates a reviewed handoff pack and exposes its library filter without weakening viewer controls',async()=>{
 const create=vi.fn().mockResolvedValue(undefined);
 const view=render(<ExportCenter {...props} onCreate={create}/>);
 fireEvent.click(screen.getByRole('button',{name:'Reviewed handoff pack'}));
 expect(screen.getByText(/A ZIP with original invoice files/)).toBeTruthy();
 fireEvent.click(screen.getByRole('button',{name:'Create handoff for 2 approved invoices'}));
 await waitFor(()=>expect(create).toHaveBeenCalledWith('zip'));
 expect(screen.getByRole('option',{name:'Reviewed handoff packs'})).toHaveProperty('value','zip');
 view.rerender(<ExportCenter {...props} canExport={false} onCreate={create}/>);
 expect(screen.getByRole('button',{name:'Create handoff for 2 approved invoices'})).toHaveProperty('disabled',true);
});
it('supports an explicit smaller handoff batch while CSV exports retain their all-approved behavior',async()=>{
 const create=vi.fn().mockResolvedValue(undefined);
 render(<ExportCenter {...props} approvedDocuments={[{id:'one',name:'Client A.pdf',pages:1},{id:'two',name:'Client B.pdf',pages:2}]} onCreate={create}/>);
 fireEvent.click(screen.getByRole('button',{name:'Reviewed handoff pack'}));fireEvent.click(screen.getByRole('button',{name:'Clear batch'}));
 expect(screen.getByRole('button',{name:'Create handoff for 0 approved invoices'})).toHaveProperty('disabled',true);
 fireEvent.change(screen.getByRole('searchbox',{name:'Find approved invoices'}),{target:{value:'Client B'}});
 expect(screen.queryByRole('checkbox',{name:'Include Client A.pdf in handoff'})).toBeNull();
 fireEvent.click(screen.getByRole('checkbox',{name:'Include Client B.pdf in handoff'}));
 fireEvent.click(screen.getByRole('button',{name:'Create handoff for 1 approved invoice'}));
 await waitFor(()=>expect(create).toHaveBeenCalledWith('zip',['two']));
 fireEvent.click(screen.getByRole('button',{name:'CSV format'}));fireEvent.click(screen.getByRole('button',{name:'Export 2 approved invoices'}));
 await waitFor(()=>expect(create).toHaveBeenCalledWith('csv'));
});
it('lets viewers retry failed downloads without enabling export creation',async()=>{
 const click=vi.spyOn(HTMLAnchorElement.prototype,'click').mockImplementation(()=>{});
 const createObjectURL=vi.fn().mockReturnValue('blob:download');vi.stubGlobal('URL',Object.assign(URL,{createObjectURL,revokeObjectURL:vi.fn()}));
 const originalFetch=fetch;let fail=true;
 vi.stubGlobal('fetch',vi.fn(async(input:string)=>String(input).endsWith('/download')?(fail?response({detail:'Storage temporarily unavailable'},false):{ok:true,blob:async()=>new Blob(['csv'])} as Response):originalFetch(input)));
 render(<ExportCenter {...props} canExport={false}/>);
 const download=await screen.findByRole('button',{name:'Download export saved-0'});
 expect((screen.getByRole('button',{name:'Export 2 approved invoices'}) as HTMLButtonElement).disabled).toBe(true);
 fireEvent.click(download);expect(await screen.findByRole('alert')).toHaveProperty('textContent','Storage temporarily unavailable');
 fail=false;fireEvent.click(download);
 expect(await screen.findByText('Your download has started.')).toBeTruthy();expect(click).toHaveBeenCalledOnce();
});
it('discards late results after a filter change and rejects another active workspace',async()=>{
 let release:(()=>void)|undefined;
 vi.stubGlobal('fetch',vi.fn(async(input:string)=>String(input).includes('format=all')?new Promise<Response>(resolve=>{release=()=>resolve(response({items:records,total:12,workspace_id:'a'}));}):response({items:[],total:0,workspace_id:'b'})));
 render(<ExportCenter {...props}/>);await waitFor(()=>expect(release).toBeTypeOf('function'));
 fireEvent.change(screen.getByRole('combobox',{name:'Filter export format'}),{target:{value:'csv'}});
 expect(await screen.findByRole('alert')).toHaveProperty('textContent','Your active workspace changed. Refresh the page before viewing exports.');
 await act(async()=>release?.());
 expect(screen.queryByRole('button',{name:'Download export saved-0'})).toBeNull();
});
