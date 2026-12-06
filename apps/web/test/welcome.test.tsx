import React from 'react';
import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import {cleanup,fireEvent,render,screen} from '@testing-library/react';
import App from '../src/main';

beforeEach(()=>{
 vi.stubGlobal('scrollTo',vi.fn());
 vi.stubGlobal('matchMedia',()=>({matches:false,addEventListener:()=>{},removeEventListener:()=>{}}));
});
afterEach(()=>{cleanup();window.history.replaceState(null,'','/');vi.unstubAllGlobals();});

it('renders the public landing and working account entry links while account lookup is pending',()=>{
 window.history.replaceState(null,'','/welcome');
 vi.stubGlobal('fetch',vi.fn(()=>new Promise(()=>{})));
 render(<App/>);
 expect(screen.getByRole('main')).toBeTruthy();
 expect(screen.getByRole('link',{name:'Go to workspace sign-in'}).getAttribute('href')).toBe('/');
 expect(screen.getByRole('link',{name:'New here? Create an account'}).getAttribute('href')).toBe('/?signup=1');
 expect(screen.queryByText('Loading workspace…')).toBeNull();
 for(const anchor of document.querySelectorAll<HTMLAnchorElement>('a[href^="#"]'))expect(document.getElementById(anchor.getAttribute('href')!.slice(1))).toBeTruthy();
});

it('opens account creation from the landing link and keeps audience selection connected to signup',async()=>{
 window.history.replaceState(null,'','/?signup=1');
 vi.stubGlobal('fetch',vi.fn(async(input:string)=>String(input).endsWith('/auth/capabilities')?{ok:true,json:async()=>({environment:'development'})}:{ok:false,status:401,json:async()=>({detail:'Sign in to continue'})}));
 render(<App/>);
 await screen.findByRole('button',{name:'Create account',exact:true});
 expect(screen.getByLabelText('Workspace name')).toBeTruthy();
 fireEvent.click(screen.getByRole('button',{name:'Accounting firms'}));
 expect(screen.getByRole('button',{name:'Accounting firms'}).getAttribute('aria-pressed')).toBe('true');
 expect(screen.getByRole('combobox',{name:'Your team'})).toHaveProperty('value','accounting');
 fireEvent.click(screen.getByRole('button',{name:'Distributors'}));
 expect(screen.getByRole('combobox',{name:'Your team'})).toHaveProperty('value','distribution');
});
