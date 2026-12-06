import React from 'react';
import {afterEach,expect,it,vi} from 'vitest';
import {cleanup,fireEvent,render,screen,waitFor} from '@testing-library/react';
import AccountSecurity from '../src/AccountSecurity';
import Recovery from '../src/Recovery';
import ServiceStatus from '../src/ServiceStatus';

function json(body:unknown,status=200){return new Response(JSON.stringify(body),{status,headers:{'Content-Type':'application/json'}});}
afterEach(()=>{cleanup();vi.unstubAllGlobals();vi.restoreAllMocks();window.history.replaceState(null,'','/');});
it('keeps delivery disabled and revokes only the chosen other session',async()=>{
 let revoked=false;
 const api=vi.fn(async(path:string,options:RequestInit={})=>{
  if(path.endsWith('/capabilities'))return json({email_delivery:false});
  if(path.endsWith('/sessions/other')&&options.method==='DELETE'){revoked=true;return json({ok:true});}
  if(path.endsWith('/sessions'))return json([{id:'current',current:true,expires:1900000000},...revoked?[]:[{id:'other',current:false,expires:1900000000}]]);
  throw new Error('Unexpected '+path);
 });vi.stubGlobal('fetch',api);
 render(<AccountSecurity email="audit@example.invalid" verified={false}/>);
 await screen.findByText('Another signed-in session');
 expect(screen.getByRole('button',{name:'Send verification email'})).toHaveProperty('disabled',true);
 fireEvent.click(screen.getByRole('button',{name:'Sign out',exact:true}));
 await screen.findByText('Session signed out.');expect(screen.queryByText('Another signed-in session')).toBeNull();
 expect(screen.getByText('This session')).toBeTruthy();
 expect(api.mock.calls.filter(([,o])=>o?.method==='DELETE').map(([p])=>p)).toEqual(['/api/v1/auth/sessions/other']);
});
it('retains password drafts after a rejection and clears them after a successful change',async()=>{
 let reject=true;
 const api=vi.fn(async(path:string,options:RequestInit={})=>{
  if(path.endsWith('/capabilities'))return json({email_delivery:false});
  if(path.endsWith('/sessions'))return json([{id:'current',current:true,expires:1900000000}]);
  if(path.endsWith('/change-password'))return reject?json({detail:'Current password is incorrect'},400):json({message:'Password updated.'});
  throw new Error('Unexpected '+path);
 });vi.stubGlobal('fetch',api);render(<AccountSecurity email="audit@example.invalid" verified={false}/>);
 fireEvent.change(screen.getByLabelText('Current password'),{target:{value:'old-synthetic-password'}});
 fireEvent.change(screen.getByLabelText('New password'),{target:{value:'new-synthetic-password'}});
 fireEvent.change(screen.getByLabelText('Confirm new password'),{target:{value:'different-password'}});
 fireEvent.click(screen.getByRole('button',{name:'Update password'}));
 await screen.findByText('The new passwords do not match.');expect(api.mock.calls.some(([p])=>p.endsWith('/change-password'))).toBe(false);
 fireEvent.change(screen.getByLabelText('Confirm new password'),{target:{value:'new-synthetic-password'}});
 fireEvent.click(screen.getByRole('button',{name:'Update password'}));await screen.findByText('Current password is incorrect');
 expect(screen.getByLabelText('New password')).toHaveProperty('value','new-synthetic-password');reject=false;
 fireEvent.click(screen.getByRole('button',{name:'Update password'}));await screen.findByText('Password updated.');
 for(const name of ['Current password','New password','Confirm new password'])expect(screen.getByLabelText(name)).toHaveProperty('value','');
});
it('does not offer email recovery or tokenless verification while delivery is disabled',async()=>{
 vi.stubGlobal('fetch',vi.fn(async()=>json({email_delivery:false})));
 window.history.replaceState(null,'','/recover');const view=render(<Recovery/>);
 await screen.findByText('Email recovery is disabled on this installation. Contact the workspace operator.');
 expect(screen.getByRole('button',{name:'Send recovery link'})).toHaveProperty('disabled',true);view.unmount();
 window.history.replaceState(null,'','/verify');render(<Recovery/>);
 expect(screen.getByRole('button',{name:'Verify email'})).toHaveProperty('disabled',true);
 expect(screen.getByRole('link',{name:'Back to workspace'}).getAttribute('href')).toBe('/');
});
it('preserves a rejected reset token and draft, then removes the token after success',async()=>{
 window.history.replaceState(null,'','/recover#token=synthetic-token');let fail=true;
 const api=vi.fn(async(path:string,options:RequestInit={})=>path.endsWith('/capabilities')?json({email_delivery:false}):fail?json({detail:'Link expired'},400):json({message:'Password reset.'}));
 vi.stubGlobal('fetch',api);render(<Recovery/>);
 fireEvent.change(screen.getByLabelText('New password'),{target:{value:'new-synthetic-password'}});
 fireEvent.change(screen.getByLabelText('Confirm new password'),{target:{value:'new-synthetic-password'}});
 fireEvent.click(screen.getByRole('button',{name:'Reset password'}));await screen.findByText('Link expired');
 expect(window.location.hash).toBe('#token=synthetic-token');expect(screen.getByLabelText('New password')).toHaveProperty('value','new-synthetic-password');fail=false;
 fireEvent.click(screen.getByRole('button',{name:'Reset password'}));await screen.findByText('Password reset.');
 expect(window.location.hash).toBe('');expect(screen.queryByLabelText('New password')).toBeNull();
 expect(JSON.parse(api.mock.calls.find(([p])=>p.endsWith('/reset-password'))![1].body as string)).toEqual({token:'synthetic-token',password:'new-synthetic-password'});
});
it('reports schema maintenance as unavailable and refreshes after recovery',async()=>{
 let schema=false;vi.stubGlobal('fetch',vi.fn(async()=>json({checks:{database:true,schema,storage_writable:true,disk_space:true,worker:true,object_storage:true}},schema?200:503)));
 render(<ServiceStatus/>);await screen.findByText(/A service needs attention/);
 expect(screen.getByText('Account service · Unavailable')).toBeTruthy();schema=true;
 fireEvent.click(screen.getByRole('button',{name:'Check again'}));await screen.findByText('Your workspace is ready to process documents.');
 expect(screen.getByText('Account service · Ready')).toBeTruthy();
});
it('does not display stale ready badges after the service becomes unreachable',async()=>{
 let offline=false;vi.stubGlobal('fetch',vi.fn(async()=>{if(offline)throw new Error('offline');return json({checks:{database:true,schema:true,storage_writable:true,disk_space:true,worker:true}});}));
 render(<ServiceStatus/>);await screen.findByText('Your workspace is ready to process documents.');offline=true;
 fireEvent.click(screen.getByRole('button',{name:'Check again'}));await screen.findByText('Cannot reach the processing service. Please try again.');
 expect(screen.queryByText('Processing worker · Ready')).toBeNull();
});
