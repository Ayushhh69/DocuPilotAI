import React from 'react';
import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import {act,cleanup,fireEvent,render,screen} from '@testing-library/react';
import App from '../src/main';

beforeEach(()=>{
 vi.stubGlobal('scrollTo',vi.fn());
 vi.stubGlobal('matchMedia',()=>({matches:false,addEventListener:()=>{},removeEventListener:()=>{}}));
});
afterEach(()=>{cleanup();vi.unstubAllGlobals();vi.restoreAllMocks();vi.useRealTimers();});

it('recovers a slow initial lookup with a GET-only check and retains form inputs',async()=>{
 vi.useFakeTimers();let available=false;
 const fetchMock=vi.fn(async(input:string)=>{
  if(String(input).endsWith('/auth/capabilities'))return {ok:true,json:async()=>({environment:'development'})};
  if(!available)return new Promise(()=>{});
  return {ok:false,status:401,json:async()=>({detail:'Sign in to continue'})};
 });
 vi.stubGlobal('fetch',fetchMock);render(<App/>);
 expect(screen.getByText('Checking your workspace.')).toBeTruthy();
 await act(async()=>{await vi.advanceTimersByTimeAsync(8000);});
 fireEvent.change(screen.getByLabelText('Email'),{target:{value:'person@example.invalid'}});
 fireEvent.change(screen.getByLabelText('Password'),{target:{value:'retained-test-password'}});
 available=true;
 await act(async()=>fireEvent.click(screen.getByRole('button',{name:'Check existing sign-in'})));
 expect(screen.getByLabelText('Email')).toHaveProperty('value','person@example.invalid');
 expect(screen.getByLabelText('Password')).toHaveProperty('value','retained-test-password');
 expect(fetchMock.mock.calls.every(([,options])=>!(options as RequestInit|undefined)?.method)).toBe(true);
});

it('releases a stalled submission and retains the draft without resending credentials',async()=>{
 const fetchMock=vi.fn(async(input:string,options:RequestInit={})=>{
  if(String(input).endsWith('/auth/capabilities'))return {ok:true,json:async()=>({environment:'development'})};
  if(options.method==='POST')return new Promise(()=>{});
  return {ok:false,status:401,json:async()=>({detail:'Sign in to continue'})};
 });
 vi.stubGlobal('fetch',fetchMock);render(<App/>);
 const submit=await screen.findByRole('button',{name:'Sign in',exact:true});
 fireEvent.change(screen.getByLabelText('Email'),{target:{value:'person@example.invalid'}});
 fireEvent.change(screen.getByLabelText('Password'),{target:{value:'retained-test-password'}});
 vi.useFakeTimers();await act(async()=>fireEvent.click(submit));
 expect(screen.getByLabelText('Email').closest('fieldset')).toHaveProperty('disabled',true);
 expect(screen.getByRole('button',{name:'Accounting firms'})).toHaveProperty('disabled',true);
 await act(async()=>{await vi.advanceTimersByTimeAsync(15000);});
 expect(screen.getByRole('button',{name:'Sign in',exact:true})).toHaveProperty('disabled',false);
 expect(screen.getByLabelText('Password')).toHaveProperty('value','retained-test-password');
 expect(screen.getByRole('button',{name:'Check existing sign-in'})).toBeTruthy();
 expect(fetchMock.mock.calls.filter(([,options])=>options?.method==='POST')).toHaveLength(1);
});

it('honors server retry timing, preserves inputs and never automatically resubmits credentials',async()=>{
 const fetchMock=vi.fn(async(input:string,options:RequestInit={})=>{
  if(String(input).endsWith('/auth/capabilities'))return {ok:true,json:async()=>({environment:'development'})};
  if(options.method==='POST')return {ok:false,status:429,headers:new Headers({'Retry-After':'3'}),json:async()=>({detail:'Too many attempts. Try again shortly.'})};
  return {ok:false,status:401,json:async()=>({detail:'Sign in to continue'})};
 });
 vi.stubGlobal('fetch',fetchMock);render(<App/>);
 const submit=await screen.findByRole('button',{name:'Sign in',exact:true});
 fireEvent.change(screen.getByLabelText('Email'),{target:{value:'person@example.invalid'}});
 fireEvent.change(screen.getByLabelText('Password'),{target:{value:'retained-test-password'}});
 vi.useFakeTimers();
 await act(async()=>fireEvent.click(submit));
 expect(screen.getByRole('button',{name:'Try again in 3s'})).toHaveProperty('disabled',true);
 await act(async()=>fireEvent.submit(submit.closest('form')!));
 expect(fetchMock.mock.calls.filter(([,options])=>options?.method==='POST')).toHaveLength(1);
 await act(async()=>{await vi.advanceTimersByTimeAsync(3000);});
 expect(screen.getByRole('button',{name:'Sign in',exact:true})).toHaveProperty('disabled',false);
 expect(screen.getByLabelText('Email')).toHaveProperty('value','person@example.invalid');
 expect(screen.getByLabelText('Password')).toHaveProperty('value','retained-test-password');
 expect(fetchMock.mock.calls.filter(([,options])=>options?.method==='POST')).toHaveLength(1);
});
