import React from 'react';
import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import {cleanup,fireEvent,render,screen,waitFor} from '@testing-library/react';
import HeroBackdrop from '../src/HeroBackdrop';

vi.mock('../src/HeroShaderScene',()=>({default:()=> <div data-testid="shader-renderer"/>}));
vi.mock('unicornstudio/react',()=>({default:({projectId,onError}:{projectId:string;onError:()=>void})=><div data-testid="unicorn-renderer" data-project={projectId}><button onClick={onError}>Simulate scene failure</button></div>}));
let reduce=false;let mediaUpdate:()=>void;
beforeEach(()=>{
 reduce=false;mediaUpdate=()=>{};
 Object.defineProperty(document,'hidden',{configurable:true,value:false});
 vi.stubGlobal('matchMedia',()=>({get matches(){return reduce;},addEventListener:(_event:string,fn:()=>void)=>{mediaUpdate=fn;},removeEventListener:()=>{}}));
 vi.stubGlobal('WebGL2RenderingContext',class {});
 vi.spyOn(HTMLCanvasElement.prototype,'getContext').mockReturnValue({getExtension:()=>({loseContext:vi.fn()})} as any);
 vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify({unicorn_project_id:null}))));
});
afterEach(()=>{cleanup();vi.unstubAllGlobals();vi.restoreAllMocks();});
it('loads ShaderGradient by default without a page motion control',async()=>{
 render(<HeroBackdrop/>);await screen.findByTestId('shader-renderer');expect(screen.queryByTestId('unicorn-renderer')).toBeNull();
 expect(screen.queryByRole('button',{name:/background motion/i})).toBeNull();
});
it('never loads an animated scene under reduced motion or without WebGL',async()=>{
 reduce=true;const view=render(<HeroBackdrop/>);await waitFor(()=>expect(fetch).toHaveBeenCalled());
 expect(screen.queryByTestId('shader-renderer')).toBeNull();expect(screen.queryByRole('button',{name:'Pause background motion'})).toBeNull();
 view.unmount();reduce=false;vi.stubGlobal('WebGL2RenderingContext',undefined);render(<HeroBackdrop/>);
 await waitFor(()=>expect(document.querySelector('.hero-backdrop')?.getAttribute('data-renderer')).toBe('static'));
 expect(screen.queryByTestId('shader-renderer')).toBeNull();
});
it('stops the renderer when the tab is hidden and cleans up the canvas on leave',async()=>{
 const view=render(<HeroBackdrop/>);await screen.findByTestId('shader-renderer');
 Object.defineProperty(document,'hidden',{configurable:true,value:true});fireEvent(document,new Event('visibilitychange'));expect(screen.queryByTestId('shader-renderer')).toBeNull();
 Object.defineProperty(document,'hidden',{configurable:true,value:false});fireEvent(document,new Event('visibilitychange'));await screen.findByTestId('shader-renderer');
 view.unmount();expect(document.querySelector('.hero-backdrop')).toBeNull();
});
it('uses a configured Unicorn scene exclusively and falls back after an error',async()=>{
 vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify({unicorn_project_id:'PublishedScene12345'}))));
 render(<HeroBackdrop/>);const scene=await screen.findByTestId('unicorn-renderer');expect(scene.getAttribute('data-project')).toBe('PublishedScene12345');expect(screen.queryByTestId('shader-renderer')).toBeNull();
 fireEvent.click(screen.getByRole('button',{name:'Simulate scene failure',hidden:true}));await screen.findByTestId('shader-renderer');expect(screen.queryByTestId('unicorn-renderer')).toBeNull();
});
it('retains the static background while configuration fails and then uses ShaderGradient',async()=>{
 vi.stubGlobal('fetch',vi.fn(async()=>{throw new Error('offline');}));render(<HeroBackdrop/>);await screen.findByTestId('shader-renderer');
 expect(screen.queryByText('offline')).toBeNull();
});
