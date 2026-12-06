import React from 'react';
import {afterEach,expect,it,vi} from 'vitest';
import {cleanup,fireEvent,render,screen,waitFor} from '@testing-library/react';
import WorkspaceSettings,{defaults} from '../src/WorkspaceSettings';

afterEach(()=>{cleanup();vi.unstubAllGlobals();});
it('loads the workspace name without overwriting unsaved edits',()=>{
 const props={trash:[],used:0,onRestore:vi.fn(),onPurge:vi.fn(),onSignOut:vi.fn(),onSave:vi.fn()};
 const {rerender}=render(<WorkspaceSettings {...props} value={defaults}/>);
 rerender(<WorkspaceSettings {...props} value={{...defaults,display_name:'Client North'}}/>);
 const input=screen.getByLabelText('Workspace display name') as HTMLInputElement;
 expect(input.value).toBe('Client North');
 fireEvent.change(input,{target:{value:'Unsaved client name'}});
 rerender(<WorkspaceSettings {...props} value={{...defaults,display_name:'Server updated name'}}/>);
 expect(input.value).toBe('Unsaved client name');
});

it('saves preferences from every settings tab together and preserves a rejected draft',async()=>{
 let reject=true;
 const onSave=vi.fn(async()=>{if(reject)throw new Error('Settings are temporarily unavailable');});
 const props={trash:[],used:9,onRestore:vi.fn(),onPurge:vi.fn(),onSignOut:vi.fn(),onSave};
 vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify({checks:{database:true,schema:true,worker:true,storage_writable:true,disk_space:true}}))));
 render(<WorkspaceSettings {...props} value={defaults}/>);
 fireEvent.change(screen.getByLabelText('Workspace display name'),{target:{value:'Review test workspace'}});
 fireEvent.change(screen.getByLabelText('Date format'),{target:{value:'en-US'}});
 fireEvent.change(screen.getByLabelText('Default date range'),{target:{value:'all'}});
 fireEvent.change(screen.getByLabelText(/Fallback invoice currency/),{target:{value:'USD'}});
 fireEvent.click(screen.getByRole('button',{name:'Appearance',exact:true}));
 fireEvent.change(screen.getByLabelText('Color theme'),{target:{value:'dark'}});
 fireEvent.change(screen.getByLabelText('Document table spacing'),{target:{value:'compact'}});
 fireEvent.click(screen.getByRole('button',{name:'Exports',exact:true}));
 fireEvent.change(screen.getByLabelText('Default file type'),{target:{value:'xlsx'}});
 fireEvent.change(screen.getByLabelText(/CSV separator/),{target:{value:';'}});
 fireEvent.click(screen.getByRole('button',{name:'Save preferences'}));
 await screen.findByText('Settings are temporarily unavailable');
 expect(screen.getByLabelText('Default file type')).toHaveProperty('value','xlsx');reject=false;
 fireEvent.click(screen.getByRole('button',{name:'Save preferences'}));await screen.findByText('Preferences saved.');
 expect(onSave).toHaveBeenLastCalledWith({...defaults,display_name:'Review test workspace',date_format:'en-US',default_period:'all',default_currency:'USD',theme:'dark',density:'compact',default_export:'xlsx',csv_delimiter:';'});
 fireEvent.click(screen.getByRole('button',{name:'Storage',exact:true}));await screen.findByText('Your workspace is ready to process documents.');
 expect(screen.getByText('9 / 300 pages')).toBeTruthy();
});
it('prevents non-administrators from saving workspace settings',()=>{
 const onSave=vi.fn();render(<WorkspaceSettings value={defaults} canManage={false} trash={[]} used={0} onSave={onSave} onRestore={vi.fn()} onPurge={vi.fn()} onSignOut={vi.fn()}/>);
 expect(screen.getByRole('button',{name:'Save preferences'})).toHaveProperty('disabled',true);
 expect(screen.getByText(/Ask a workspace administrator/)).toBeTruthy();expect(onSave).not.toHaveBeenCalled();
});
