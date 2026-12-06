import React from 'react';
import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import {act,cleanup,fireEvent,render,screen,waitFor} from '@testing-library/react';
import PendingInvitations from '../src/PendingInvitations';
import Team from '../src/Team';

const invitation=(index:number)=>({id:index.toString(16).padStart(64,'0'),email:`teammate-${index}@example.invalid`,role:'reviewer',expires:Date.now()/1000+86400});
const reply=(data:unknown,ok=true,status=200)=>({ok,status,json:async()=>data}) as Response;
const props={workspaceId:'a',revision:0,onRevoked:vi.fn()};
let records:ReturnType<typeof invitation>[],scope:string;
beforeEach(()=>{
 vi.clearAllMocks();scope='a';records=[invitation(1),invitation(2)];
 vi.stubGlobal('fetch',vi.fn(async(input:string,options:RequestInit={})=>{
  const url=new URL(String(input),'http://localhost');
  if(options.method==='DELETE'){records=records.filter(item=>!url.pathname.endsWith(item.id));return reply({ok:true});}
  const offset=Number(url.searchParams.get('offset')||0);
  return reply({workspace_id:scope,total:records.length,items:records.slice(offset,offset+10)});
 }));
});
afterEach(()=>{cleanup();vi.unstubAllGlobals();vi.restoreAllMocks();vi.useRealTimers();});

it('requires confirmation, supports cancel and sends revocation with the expected workspace',async()=>{
 render(<PendingInvitations {...props}/>);
 const trigger=await screen.findByRole('button',{name:'Revoke invitation for teammate-1@example.invalid'});
 fireEvent.click(trigger);
 expect(screen.getByRole('button',{name:'Keep invitation'})).toBe(document.activeElement);
 fireEvent.click(screen.getByRole('button',{name:'Keep invitation'}));
 expect(trigger).toBe(document.activeElement);
 expect(vi.mocked(fetch).mock.calls.filter(([,options])=>options?.method==='DELETE')).toHaveLength(0);
 fireEvent.click(trigger);fireEvent.click(screen.getByRole('button',{name:'Revoke invitation',exact:true}));
 expect(await screen.findByText('Invitation for teammate-1@example.invalid revoked. Existing members keep their access.')).toBeTruthy();
 await waitFor(()=>expect(screen.queryByText('teammate-1@example.invalid')).toBeNull());
 const mutation=vi.mocked(fetch).mock.calls.find(([,options])=>options?.method==='DELETE')!;
 expect(new Headers(mutation[1]?.headers).get('X-Workspace-ID')).toBe('a');
 expect(props.onRevoked).toHaveBeenCalledWith(invitation(1).id);
});

it('returns to the preceding page when the last invitations on a page are revoked',async()=>{
 records=Array.from({length:11},(_,index)=>invitation(index));render(<PendingInvitations {...props}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Next invitation page'}));
 fireEvent.click(await screen.findByRole('button',{name:'Revoke invitation for teammate-10@example.invalid'}));
 fireEvent.click(screen.getByRole('button',{name:'Revoke invitation',exact:true}));
 expect(await screen.findByRole('button',{name:'Revoke invitation for teammate-0@example.invalid'})).toBeTruthy();
 expect(screen.getByText('Page 1 of 1')).toBeTruthy();
 expect(screen.getByRole('button',{name:'Next invitation page'})).toHaveProperty('disabled',true);
});

it('rejects a list returned for a different workspace',async()=>{
 scope='b';render(<PendingInvitations {...props}/>);
 expect(await screen.findByRole('alert')).toHaveProperty('textContent',expect.stringContaining('active workspace changed'));
 expect(screen.queryByText('teammate-1@example.invalid')).toBeNull();
});

it('times out a list request, supports refresh and ignores a late superseded list',async()=>{
 vi.useFakeTimers();let resolveOld!:(value:Response)=>void;let calls=0;
 vi.stubGlobal('fetch',vi.fn(async()=>{calls++;if(calls===1)return new Promise<Response>(resolve=>{resolveOld=resolve;});return reply({workspace_id:'a',total:1,items:[invitation(9)]});}));
 render(<PendingInvitations {...props}/>);
 await act(async()=>{await vi.advanceTimersByTimeAsync(10000);});
 expect(screen.getByRole('alert').textContent).toContain('took too long');
 expect(calls).toBe(1);
 await act(async()=>fireEvent.click(screen.getByRole('button',{name:'Refresh invitations'})));
 expect(screen.getByText('teammate-9@example.invalid')).toBeTruthy();
 await act(async()=>resolveOld(reply({workspace_id:'a',total:1,items:[invitation(1)]})));
 expect(screen.queryByText('teammate-1@example.invalid')).toBeNull();
});

it('does not retry an uncertain revocation or report late success',async()=>{
 const original=fetch;let resolveDelete!:(value:Response)=>void;
 vi.stubGlobal('fetch',vi.fn(async(input:string,options:RequestInit={})=>options.method==='DELETE'?new Promise<Response>(resolve=>{resolveDelete=resolve;}):original(input,options)));
 render(<PendingInvitations {...props}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Revoke invitation for teammate-1@example.invalid'}));
 vi.useFakeTimers();await act(async()=>fireEvent.click(screen.getByRole('button',{name:'Revoke invitation',exact:true})));
 await act(async()=>{await vi.advanceTimersByTimeAsync(60000);});
 expect(screen.getByRole('alert').textContent).toContain('could not be confirmed');
 expect(vi.mocked(fetch).mock.calls.filter(([,options])=>options?.method==='DELETE')).toHaveLength(1);
 await act(async()=>resolveDelete(reply({ok:true})));
 expect(props.onRevoked).not.toHaveBeenCalled();
 expect(screen.queryByText('Invitation for teammate-1@example.invalid revoked. Existing members keep their access.')).toBeNull();
});

it('preserves an already-used error while refreshing away the stale row',async()=>{
 const original=fetch;
 vi.stubGlobal('fetch',vi.fn(async(input:string,options:RequestInit={})=>{
  if(options.method==='DELETE'){records=[];return reply({detail:'Invitation already used. Existing members keep their access.'},false,409);}
  return original(input,options);
 }));
 render(<PendingInvitations {...props}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Revoke invitation for teammate-1@example.invalid'}));
 fireEvent.click(screen.getByRole('button',{name:'Revoke invitation',exact:true}));
 await screen.findByText('No pending invitations. New codes appear here until accepted or expired.');
 expect(screen.getByRole('alert').textContent).toContain('already used');expect(props.onRevoked).not.toHaveBeenCalled();
});

it('does not apply a pending revocation to a newly selected workspace',async()=>{
 const original=fetch;let resolveDelete!:(value:Response)=>void;
 vi.stubGlobal('fetch',vi.fn(async(input:string,options:RequestInit={})=>options.method==='DELETE'?new Promise<Response>(resolve=>{resolveDelete=resolve;}):original(input,options)));
 const view=render(<PendingInvitations {...props}/>);
 fireEvent.click(await screen.findByRole('button',{name:'Revoke invitation for teammate-1@example.invalid'}));
 fireEvent.click(screen.getByRole('button',{name:'Revoke invitation',exact:true}));
 scope='b';records=[invitation(8)];view.rerender(<PendingInvitations {...props} workspaceId="b"/>);
 const trigger=await screen.findByRole('button',{name:'Revoke invitation for teammate-8@example.invalid'});
 expect(trigger).toHaveProperty('disabled',false);
 await act(async()=>resolveDelete(reply({ok:true})));
 expect(props.onRevoked).not.toHaveBeenCalled();expect(screen.getByText('teammate-8@example.invalid')).toBeTruthy();
});

it('clears a newly issued code after its confirmed revocation and keeps invitation tools hidden from viewers',async()=>{
 const item=invitation(3);let created=false;
 vi.stubGlobal('fetch',vi.fn(async(input:string,options:RequestInit={})=>{
  if(String(input).endsWith('/organization/members'))return reply([]);
  if(String(input).endsWith('/auth/workspaces'))return reply([]);
  if(options.method==='POST'){created=true;return reply({...item,token:'one-time-synthetic-invitation-code'});}
  if(options.method==='DELETE'){created=false;return reply({ok:true});}
  return reply({workspace_id:'a',total:created?1:0,items:created?[item]:[]});
 }));
 const view=render(<Team workspaceId="a" role="owner" onSwitch={vi.fn()}/>);
 fireEvent.change(screen.getByLabelText('Email'),{target:{value:item.email}});
 fireEvent.click(screen.getByRole('button',{name:'Create invitation'}));
 await screen.findByDisplayValue('one-time-synthetic-invitation-code');
 fireEvent.click(await screen.findByRole('button',{name:`Revoke invitation for ${item.email}`}));
 fireEvent.click(screen.getByRole('button',{name:'Revoke invitation',exact:true}));
 await waitFor(()=>expect(screen.queryByDisplayValue('one-time-synthetic-invitation-code')).toBeNull());
 view.unmount();vi.mocked(fetch).mockClear();render(<Team workspaceId="a" role="viewer" onSwitch={vi.fn()}/>);
 expect(screen.queryByRole('heading',{name:/Pending invitations/})).toBeNull();
 expect(screen.queryByRole('button',{name:'Create invitation'})).toBeNull();
 expect(vi.mocked(fetch).mock.calls.some(([input])=>String(input).includes('/organization/invitations'))).toBe(false);
});
