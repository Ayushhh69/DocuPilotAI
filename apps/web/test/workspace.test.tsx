import React from 'react';
import { afterEach,beforeEach,describe,it,expect,vi } from 'vitest';
import { act,cleanup,fireEvent,render,screen,waitFor,within } from '@testing-library/react';
import App from '../src/main';

let scope:string,role:string,holdDocuments:boolean,releaseDocuments:(()=>void)|undefined;
let holdUpload:boolean,releaseUpload:(()=>void)|undefined,uploads:string[];
function response(body:unknown,ok=true){return {ok,json:async()=>body} as Response;}
function doc(workspace:string){return {id:workspace+'-document',name:workspace==='a'?'Client-A-invoice.pdf':'Client-B-invoice.pdf',mime:'application/pdf',pages:1,status:'approved',created:new Date().toISOString(),version:2,error:null,result:{fields:{supplier_name:{value:'Supplier',confidence:'Rule match',evidence:[]},invoice_total:{value:'1180.00',confidence:'Rule match',evidence:[]}},currency:'INR'}};}
beforeEach(()=>{
 class UploadXHR{
  upload={};headers:Record<string,string>={};status=0;responseText='';timeout=0;
  onload:(()=>void)|undefined;onabort:(()=>void)|undefined;onloadend:(()=>void)|undefined;
  open(){}setRequestHeader(key:string,value:string){this.headers[key]=value;}
  send(body:FormData){void fetch('/api/v1/documents',{method:'POST',headers:this.headers,body}).then(async response=>{this.status=response.ok?202:409;this.responseText=JSON.stringify(await response.json());this.onload?.();this.onloadend?.();});}
  abort(){this.onabort?.();this.onloadend?.();}
 }
 vi.stubGlobal('XMLHttpRequest',UploadXHR);
 vi.stubGlobal('scrollTo',vi.fn());
 scope='a';role='owner';holdDocuments=false;releaseDocuments=undefined;holdUpload=false;releaseUpload=undefined;uploads=[];
 Object.defineProperty(document,'hidden',{configurable:true,value:false});
 vi.stubGlobal('matchMedia',()=>({matches:false,addEventListener:()=>{},removeEventListener:()=>{}}));
 vi.stubGlobal('fetch',vi.fn(async(input:string,options:RequestInit={})=>{
  const path=String(input).replace('/api/v1',''),method=options.method||'GET';
  if(path==='/auth/me')return response({id:'reviewer',email:'reviewer@example.invalid',workspace:scope==='a'?'Client A':'Client B',workspace_id:scope,role,customer_type:'finance'});
  if(path==='/auth/capabilities')return response({environment:'development',email_delivery:false});
  if(path==='/auth/switch'){scope=JSON.parse(options.body as string).workspace_id;return response({ok:true});}
  if(path==='/auth/workspaces')return response([{workspace_id:'a',name:'Client A',role:'owner',customer_type:'finance'},{workspace_id:'b',name:'Client B',role:'owner',customer_type:'finance'}]);
  if(path==='/organization/members')return response([{id:'reviewer',email:'reviewer@example.invalid',role}]);
  if(path.startsWith('/organization/invitations?'))return response({workspace_id:scope,total:0,items:[]});
  if(path==='/documents'&&method==='POST'){
   const expected=new Headers(options.headers).get('X-Workspace-ID')||'';uploads.push(expected);
   if(holdUpload){holdUpload=false;return new Promise<Response>(resolve=>{releaseUpload=()=>resolve(response({id:'uploaded'}));});}
   return expected===scope?response({id:'uploaded'}):response({detail:'Your active workspace changed. Refresh before retrying this action.'},false);
  }
  if(path==='/documents'){
   const captured=scope;
   if(holdDocuments){holdDocuments=false;return new Promise<Response>(resolve=>{releaseDocuments=()=>resolve(response([doc(captured)]));});}
   return response([doc(captured)]);
  }
  if(path==='/usage')return response({pages_uploaded:1});
  if(path==='/settings')return response({display_name:scope==='a'?'Client A':'Client B',default_export:'csv'});
  if(path==='/exports'||path==='/trash'||path==='/audit')return response([]);
  throw new Error('Unhandled test request '+method+' '+path);
 }));
});
afterEach(()=>{cleanup();window.history.replaceState(null,'','/');vi.unstubAllGlobals();vi.restoreAllMocks();});

describe('workspace interactions',()=>{
 it('follows the filtered review queue and guards edits before moving',async()=>{
  const previousFetch=fetch;
  const first={...doc('a'),status:'review_required'};
  const second={...first,id:'second-review',name:'Second-invoice.pdf',
   result:{...first.result,fields:{...first.result.fields,supplier_name:{value:'Second supplier',confidence:'Rule match',evidence:[]}}}};
  vi.stubGlobal('fetch',vi.fn(async(input:string,options:RequestInit={})=>
   input==='/api/v1/documents'&&!options.method?response([first,second,doc('b')]):previousFetch(input,options)));
  render(<App/>);
  await screen.findByRole('button',{name:'Open Client-A-invoice.pdf',exact:true});
  fireEvent.click(within(screen.getByRole('group',{name:'Filter invoices by status'})).getByRole('button',{name:/^Needs review/}));
  fireEvent.click(screen.getByRole('button',{name:'Open Client-A-invoice.pdf',exact:true}));
  expect(screen.getByText('Document 1 of 2')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Next document'}));
  expect(screen.getByRole('textbox',{name:'Supplier name'})).toHaveProperty('value','Second supplier');
  expect(screen.getByRole('button',{name:'Next document'})).toHaveProperty('disabled',true);
  fireEvent.change(screen.getByRole('textbox',{name:'Supplier name'}),{target:{value:'Unsaved supplier'}});
  expect(screen.getByRole('button',{name:'Previous document'})).toHaveProperty('disabled',true);
  expect(screen.getByText('Save your changes to continue')).toBeTruthy();
 });
 it('keeps a batch running when its panel closes and reopens',async()=>{
  render(<App/>);await screen.findByText('Client-A-invoice.pdf');
  fireEvent.click(screen.getByRole('button',{name:'Upload documents',exact:true}));holdUpload=true;
  fireEvent.change(screen.getByLabelText('Choose invoice files'),{target:{files:[new File(['one'],'one.pdf'),new File(['two'],'two.pdf')]}});
  await waitFor(()=>expect(releaseUpload).toBeTypeOf('function'));
  fireEvent.click(screen.getByRole('button',{name:'Close dialog'}));
  expect(screen.queryByRole('dialog',{name:'upload'})).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Open upload queue'}));
  expect(await screen.findByText('0 of 2 received')).toBeTruthy();
  await act(async()=>releaseUpload?.());
  expect(await screen.findByText('2 of 2 received')).toBeTruthy();expect(uploads).toEqual(['a','a']);
 });
 it('keeps an unsaved review open when discarding is cancelled',async()=>{
  render(<App/>);fireEvent.click(await screen.findByRole('button',{name:'Open Client-A-invoice.pdf',exact:true}));
  fireEvent.change(screen.getByRole('textbox',{name:'Supplier name'}),{target:{value:'Unsaved supplier'}});
  fireEvent.click(screen.getByRole('button',{name:'Close dialog'}));
  expect(screen.getByRole('alertdialog',{name:'Discard unsaved changes?'})).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Keep editing'}));
  expect((screen.getByRole('textbox',{name:'Supplier name'}) as HTMLInputElement).value).toBe('Unsaved supplier');
  fireEvent.click(screen.getByRole('button',{name:'Close dialog'}));
  fireEvent.click(screen.getByRole('button',{name:'Discard changes'}));
  expect(screen.queryByRole('dialog',{name:'Review invoice'})).toBeNull();
 });

 it('uses Escape to cancel the in-app discard prompt while keeping the draft',async()=>{
  render(<App/>);fireEvent.click(await screen.findByRole('button',{name:'Open Client-A-invoice.pdf',exact:true}));
  fireEvent.change(screen.getByRole('textbox',{name:'Supplier name'}),{target:{value:'Keep this draft'}});
  fireEvent.keyDown(window,{key:'Escape'});expect(screen.getByRole('alertdialog')).toBeTruthy();
  fireEvent.keyDown(window,{key:'Escape'});expect(screen.queryByRole('alertdialog')).toBeNull();
  expect(screen.getByRole('textbox',{name:'Supplier name'})).toHaveProperty('value','Keep this draft');
 });

 it('exports every approved invoice from the export center despite an old table selection',async()=>{
  const previousFetch=fetch;let exported:string[]=[];
  vi.stubGlobal('fetch',vi.fn(async(input:string,options:RequestInit={})=>{
   if(input==='/api/v1/documents'&&!options.method)return response([doc('a'),{...doc('a'),id:'second-document',name:'Second-invoice.pdf'}]);
   if(input==='/api/v1/exports'&&options.method==='POST'){exported=JSON.parse(options.body as string).ids;return {ok:true,blob:async()=>new Blob(['csv'])} as Response;}
   if(String(input).startsWith('/api/v1/exports/page?'))return response({items:[],total:0,workspace_id:'a'});
   return previousFetch(input,options);
  }));
  vi.stubGlobal('URL',Object.assign(URL,{createObjectURL:vi.fn().mockReturnValue('blob:download'),revokeObjectURL:vi.fn()}));
  vi.spyOn(HTMLAnchorElement.prototype,'click').mockImplementation(()=>{});
  render(<App/>);await screen.findByText('Client-A-invoice.pdf');
  fireEvent.click(screen.getByRole('checkbox',{name:'Select Client-A-invoice.pdf'}));
  fireEvent.click(screen.getByRole('link',{name:'DocuPilot AI home'}));
  fireEvent.click(screen.getByRole('button',{name:/Export approved data/}));
  fireEvent.click(screen.getByRole('button',{name:'Export 2 approved invoices'}));
  await waitFor(()=>expect(exported).toEqual(['a-document','second-document']));
 });

 it('opens profile settings and activity, and closes the menu with Escape',async()=>{
  render(<App/>);await screen.findByText('Client-A-invoice.pdf');
  const trigger=screen.getByRole('button',{name:'Open profile menu'});
  fireEvent.click(trigger);
  expect(trigger.getAttribute('aria-expanded')).toBe('true');
  expect(screen.getByText('My account')).toBeTruthy();
  fireEvent.keyDown(document,{key:'Escape'});
  expect(trigger.getAttribute('aria-expanded')).toBe('false');
  expect(document.activeElement).toBe(trigger);
  fireEvent.click(trigger);
  fireEvent.click(within(document.getElementById('profile-menu')!).getByRole('button',{name:'Workspace settings',exact:true}));
  expect(await screen.findByRole('dialog',{name:'settings'})).toBeTruthy();
  expect(trigger.getAttribute('aria-expanded')).toBe('false');
  fireEvent.click(screen.getByRole('button',{name:'Close dialog'}));
  fireEvent.click(trigger);
  fireEvent.click(screen.getByRole('button',{name:'Account activity'}));
  expect(await screen.findByRole('heading',{name:'Workspace activity'})).toBeTruthy();
 });

 it('updates read-only controls after the server changes the membership role',async()=>{
  render(<App/>);await screen.findByText('Client-A-invoice.pdf');
  expect((screen.getByRole('button',{name:'Upload documents',exact:true}) as HTMLButtonElement).disabled).toBe(false);
  role='viewer';await act(async()=>document.dispatchEvent(new Event('visibilitychange')));
  await waitFor(()=>expect((screen.getByRole('button',{name:'Upload documents',exact:true}) as HTMLButtonElement).disabled).toBe(true));
  expect(screen.getByText('Your workspace access changed. The view has been refreshed.')).toBeTruthy();
 });

 it('clears private workspace content after an unsupported role and allows an explicit session recheck',async()=>{
  render(<App/>);await screen.findByText('Client-A-invoice.pdf');
  fireEvent.click(screen.getByRole('button',{name:'Open Client-A-invoice.pdf',exact:true}));
  role='unsupported';await act(async()=>document.dispatchEvent(new Event('visibilitychange')));
  expect(await screen.findByRole('button',{name:'Check existing sign-in'})).toBeTruthy();
  expect(screen.queryByRole('dialog',{name:'Review invoice'})).toBeNull();
  expect(screen.queryByText('Client-A-invoice.pdf')).toBeNull();
  expect(screen.queryByRole('button',{name:'Upload documents',exact:true})).toBeNull();
  role='viewer';fireEvent.click(screen.getByRole('button',{name:'Check existing sign-in'}));
  expect(await screen.findByText('Client-A-invoice.pdf')).toBeTruthy();
  expect(screen.getByRole('button',{name:'Upload documents',exact:true})).toHaveProperty('disabled',true);
 });

 it('clears the workspace after a session expires instead of retaining actionable private controls',async()=>{
  render(<App/>);await screen.findByText('Client-A-invoice.pdf');
  const previousFetch=fetch;
  vi.stubGlobal('fetch',vi.fn(async(input:string,options:RequestInit={})=>String(input).endsWith('/auth/me')?{ok:false,status:401,json:async()=>({detail:'Sign in to continue'})} as Response:previousFetch(input,options)));
  await act(async()=>document.dispatchEvent(new Event('visibilitychange')));
  expect(await screen.findByText('Your session has ended. Sign in again or check your existing sign-in.')).toBeTruthy();
  expect(screen.queryByText('Client-A-invoice.pdf')).toBeNull();
  expect(screen.getByRole('button',{name:'Sign in',exact:true})).toBeTruthy();
 });

 it('requires an explicit session check when another tab changes the signed-in account',async()=>{
  render(<App/>);await screen.findByText('Client-A-invoice.pdf');
  const previousFetch=fetch;
  vi.stubGlobal('fetch',vi.fn(async(input:string,options:RequestInit={})=>String(input).endsWith('/auth/me')?response({email:'other@example.invalid',workspace:'Client A',workspace_id:'a',role:'owner'}):previousFetch(input,options)));
  await act(async()=>document.dispatchEvent(new Event('visibilitychange')));
  expect(await screen.findByText('Your signed-in account changed. Check your existing sign-in before continuing.')).toBeTruthy();
  expect(screen.queryByText('Client-A-invoice.pdf')).toBeNull();
  expect(screen.getByRole('button',{name:'Check existing sign-in'})).toBeTruthy();
 });

 it('ignores a pending profile refresh after explicit sign-out',async()=>{
  render(<App/>);await screen.findByText('Client-A-invoice.pdf');
  const previousFetch=fetch;let releaseProfile:((value:Response)=>void)|undefined;
  vi.stubGlobal('fetch',vi.fn(async(input:string,options:RequestInit={})=>{
   if(String(input).endsWith('/auth/me'))return new Promise<Response>(resolve=>{releaseProfile=resolve;});
   if(String(input).endsWith('/auth/logout'))return response({ok:true});
   return previousFetch(input,options);
  }));
  await act(async()=>document.dispatchEvent(new Event('visibilitychange')));
  await waitFor(()=>expect(releaseProfile).toBeTypeOf('function'));
  fireEvent.click(screen.getByRole('button',{name:'Open profile menu'}));
  fireEvent.click(screen.getByRole('button',{name:'Sign out',exact:true}));
  await screen.findByRole('button',{name:'Sign in',exact:true});
  // This role change used to let the old refresh install a signed-in user again.
  await act(async()=>releaseProfile?.(response({email:'reviewer@example.invalid',workspace:'Client A',workspace_id:'a',role:'viewer'})));
  expect(screen.getByRole('button',{name:'Sign in',exact:true})).toBeTruthy();
  expect(screen.queryByRole('button',{name:'Upload documents',exact:true})).toBeNull();
  expect(screen.queryByText('Client-A-invoice.pdf')).toBeNull();
 });

 it('refuses an incomplete profile returned after a workspace switch',async()=>{
  render(<App/>);await screen.findByText('Client-A-invoice.pdf');
  fireEvent.click(screen.getByRole('button',{name:'Team',exact:true}));
  const switchButton=await screen.findByRole('button',{name:/Client B/});const previousFetch=fetch;
  vi.stubGlobal('fetch',vi.fn(async(input:string,options:RequestInit={})=>String(input).endsWith('/auth/me')?response({email:'reviewer@example.invalid'}):previousFetch(input,options)));
  fireEvent.click(switchButton);
  expect(await screen.findByRole('button',{name:'Check existing sign-in'})).toBeTruthy();
  expect(screen.queryByText('Client-A-invoice.pdf')).toBeNull();
  expect(screen.queryByRole('heading',{name:'Overview',exact:true})).toBeNull();
 });

 it('does not let a late account lookup restore a workspace left by an explicit switch',async()=>{
  render(<App/>);await screen.findByText('Client-A-invoice.pdf');
  const previousFetch=fetch;let releaseProfile:((value:Response)=>void)|undefined;let held=false;
  vi.stubGlobal('fetch',vi.fn(async(input:string,options:RequestInit={})=>{
   if(String(input).endsWith('/auth/me')&&!held){held=true;return new Promise<Response>(resolve=>{releaseProfile=resolve;});}
   return previousFetch(input,options);
  }));
  await act(async()=>document.dispatchEvent(new Event('visibilitychange')));
  await waitFor(()=>expect(releaseProfile).toBeTypeOf('function'));
  fireEvent.click(screen.getByRole('button',{name:'Team',exact:true}));
  fireEvent.click(await screen.findByRole('button',{name:/Client B/}));
  await screen.findByRole('heading',{name:'Overview',exact:true});
  await act(async()=>releaseProfile?.(response({email:'reviewer@example.invalid',workspace:'Client A',workspace_id:'a',role:'owner'})));
  await act(async()=>document.dispatchEvent(new Event('visibilitychange')));
  expect(await screen.findByText('Client-B-invoice.pdf')).toBeTruthy();
  expect(screen.queryByText('Client-A-invoice.pdf')).toBeNull();
 });

 it('does not render a late response from the workspace the user has left',async()=>{
  render(<App/>);await screen.findByText('Client-A-invoice.pdf');
  holdDocuments=true;await act(async()=>document.dispatchEvent(new Event('visibilitychange')));
  await waitFor(()=>expect(releaseDocuments).toBeTypeOf('function'));
  fireEvent.click(screen.getByRole('button',{name:'Team',exact:true}));
  fireEvent.click(await screen.findByRole('button',{name:/Client B/}));
  await screen.findByRole('heading',{name:'Overview',exact:true});
  await act(async()=>releaseDocuments?.());
  expect(screen.queryByText('Client-A-invoice.pdf')).toBeNull();
  await act(async()=>document.dispatchEvent(new Event('visibilitychange')));
  expect(await screen.findByText('Client-B-invoice.pdf')).toBeTruthy();
  expect(screen.queryByText('Client-A-invoice.pdf')).toBeNull();
 });

 it('discards pending uploads after a workspace switch and ignores a late receipt',async()=>{
  render(<App/>);await screen.findByText('Client-A-invoice.pdf');
  fireEvent.click(screen.getByRole('button',{name:'Upload documents',exact:true}));
  holdUpload=true;
  fireEvent.change(document.querySelector('input[type=file]')!,{target:{files:[new File(['one'],'one.pdf'),new File(['two'],'two.pdf')]}});
  await waitFor(()=>expect(releaseUpload).toBeTypeOf('function'));
  scope='b';await act(async()=>document.dispatchEvent(new Event('visibilitychange')));
  await screen.findByText('Client B');
  await act(async()=>releaseUpload?.());
  await waitFor(()=>expect(uploads).toEqual(['a']));
  expect(screen.queryByRole('button',{name:'Open upload queue'})).toBeNull();
  expect(screen.queryByText('one.pdf')).toBeNull();
 });
});

it('returns an account opened through signup to sign-in after logout and removes only the signup query flag',async()=>{
 window.history.replaceState(null,'','/?signup=1&campaign=sample#workspace-access');
 const originalFetch=fetch;
 vi.stubGlobal('fetch',vi.fn(async(input:string,options:RequestInit={})=>input==='/api/v1/auth/logout'?response({ok:true}):originalFetch(input,options)));
 render(<App/>);await screen.findByText('Client-A-invoice.pdf');
 fireEvent.click(screen.getByRole('button',{name:'Open profile menu'}));
 fireEvent.click(screen.getByRole('button',{name:'Sign out',exact:true}));
 await screen.findByRole('button',{name:'Sign in',exact:true});
 expect(screen.queryByLabelText('Workspace name')).toBeNull();expect(window.location.search).toBe('?campaign=sample');expect(window.location.hash).toBe('#workspace-access');
});
