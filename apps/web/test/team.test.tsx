import React from 'react';
import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import {act,cleanup,fireEvent,render,screen,waitFor} from '@testing-library/react';
import Team from '../src/Team';

const reply=(value:unknown)=>({ok:true,json:async()=>value}) as Response;
let members:{id:string;email:string;role:string}[];
beforeEach(()=>{
 members=[{id:'owner',email:'owner@example.invalid',role:'owner'},{id:'admin',email:'admin@example.invalid',role:'admin'},{id:'reviewer',email:'reviewer@example.invalid',role:'reviewer'}];
 vi.stubGlobal('fetch',vi.fn(async(input:string,options:RequestInit={})=>{
  const path=String(input).replace('/api/v1','');
  if(path==='/organization/members')return reply(members);
  if(path==='/auth/workspaces')return reply([{workspace_id:'a',name:'Client A',role:'owner',customer_type:'accounting'},{workspace_id:'b',name:'Client B',role:'viewer',customer_type:'distribution'}]);
  if(path.startsWith('/organization/invitations?'))return reply({workspace_id:'a',items:[],total:0});
  if(options.method==='DELETE'){members=members.filter(member=>!path.endsWith(member.id));return reply({ok:true});}
  if(path==='/auth/switch')return reply({ok:true});
  throw new Error('Unexpected team request '+path);
 }));
});
afterEach(()=>{cleanup();vi.unstubAllGlobals();vi.restoreAllMocks();});

it('aligns administrator controls with owner-only removal of administrators',async()=>{
 const view=render(<Team workspaceId="a" role="admin" onSwitch={vi.fn()}/>);
 await screen.findByText('admin@example.invalid');
 expect(screen.queryByRole('button',{name:'Remove owner@example.invalid'})).toBeNull();
 expect(screen.queryByRole('button',{name:'Remove admin@example.invalid'})).toBeNull();
 expect(screen.getByRole('button',{name:'Remove reviewer@example.invalid'})).toBeTruthy();
 expect(screen.getByText('Owner manages access')).toBeTruthy();
 view.rerender(<Team workspaceId="a" role="owner" onSwitch={vi.fn()}/>);
 expect(screen.getByRole('button',{name:'Remove admin@example.invalid'})).toBeTruthy();
 expect(screen.queryByRole('button',{name:'Remove owner@example.invalid'})).toBeNull();
});

it('marks the active workspace and switches only when a different workspace is chosen',async()=>{
 const switched=vi.fn().mockResolvedValue(undefined);
 render(<Team workspaceId="a" role="viewer" onSwitch={switched}/>);
 const current=await screen.findByRole('button',{name:/Client A/});
 expect(current).toHaveProperty('disabled',true);expect(current.getAttribute('aria-current')).toBe('true');
 fireEvent.click(current);expect(switched).not.toHaveBeenCalled();
 fireEvent.click(screen.getByRole('button',{name:/Client B/}));
 await waitFor(()=>expect(switched).toHaveBeenCalledTimes(1));
 const mutation=vi.mocked(fetch).mock.calls.find(([input])=>String(input).endsWith('/auth/switch'))!;
 expect(JSON.parse(mutation[1]?.body as string)).toEqual({workspace_id:'b'});
});

it('requires confirmation before removing a member, restores focus on cancel, and sends the workspace guard',async()=>{
 render(<Team workspaceId="a" role="owner" onSwitch={vi.fn()}/>);
 const trigger=await screen.findByRole('button',{name:'Remove reviewer@example.invalid'});
 fireEvent.click(trigger);
 expect(screen.getByRole('button',{name:'Keep member'})).toBe(document.activeElement);
 expect(vi.mocked(fetch).mock.calls.some(([,options])=>options?.method==='DELETE')).toBe(false);
 fireEvent.keyDown(screen.getByRole('button',{name:'Keep member'}),{key:'Escape'});
 expect(screen.queryByRole('button',{name:'Remove access',exact:true})).toBeNull();expect(trigger).toBe(document.activeElement);
 fireEvent.click(trigger);fireEvent.click(screen.getByRole('button',{name:'Remove access',exact:true}));
 expect(await screen.findByText('Member access removed. Their documents and review history were kept.')).toBeTruthy();
 expect(screen.queryByText('reviewer@example.invalid')).toBeNull();
 const mutation=vi.mocked(fetch).mock.calls.find(([,options])=>options?.method==='DELETE')!;
 expect(mutation[0]).toBe('/api/v1/organization/members/reviewer');
 expect(new Headers(mutation[1]?.headers).get('X-Workspace-ID')).toBe('a');
});

it('does not submit a duplicate invitation while its first response is pending',async()=>{
 const previousFetch=fetch;let release!:(value:Response)=>void;
 vi.stubGlobal('fetch',vi.fn(async(input:string,options:RequestInit={})=>options.method==='POST'?new Promise<Response>(resolve=>{release=resolve;}):previousFetch(input,options)));
 render(<Team workspaceId="a" role="owner" onSwitch={vi.fn()}/>);
 fireEvent.change(screen.getByLabelText('Email'),{target:{value:'new@example.invalid'}});
 const form=screen.getByRole('button',{name:'Create invitation'}).closest('form')!;
 fireEvent.submit(form);fireEvent.submit(form);
 expect(screen.getByLabelText('Email')).toHaveProperty('disabled',true);
 expect(vi.mocked(fetch).mock.calls.filter(([,options])=>options?.method==='POST')).toHaveLength(1);
 await act(async()=>release(reply({id:'a'.repeat(64),token:'new-synthetic-invitation-code'})));
 expect(screen.getByLabelText('Email')).toHaveProperty('disabled',false);
 expect(screen.getByDisplayValue('new-synthetic-invitation-code')).toBeTruthy();
});
