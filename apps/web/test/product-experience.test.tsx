import React from 'react';
import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import {act,cleanup,fireEvent,render,screen} from '@testing-library/react';
import {SampleReview,TimeValueCalculator,HandoffStory} from '../src/ProductExperience';

beforeEach(()=>vi.stubGlobal('fetch',vi.fn()));
afterEach(()=>{cleanup();vi.unstubAllGlobals();vi.restoreAllMocks();});

it('requires a corrected total and source confirmation before sample approval or CSV download',()=>{
 render(<SampleReview/>);
 const approve=screen.getByRole('button',{name:'Approve sample'}),download=screen.getByRole('button',{name:'Download reviewed sample CSV'});
 expect(approve).toHaveProperty('disabled',true);expect(download).toHaveProperty('disabled',true);
 fireEvent.click(screen.getByRole('button',{name:'Locate the total in the sample'}));
 expect(document.activeElement?.getAttribute('aria-label')).toBe('Source grand total INR 1180.00');
 fireEvent.change(screen.getByRole('textbox',{name:'Invoice total (INR)'}),{target:{value:'1180.00'}});
 expect(approve).toHaveProperty('disabled',true);
 fireEvent.click(screen.getByRole('checkbox',{name:'I compared the total with the source invoice.'}));fireEvent.click(approve);
 expect(download).toHaveProperty('disabled',false);
 expect(screen.getByRole('textbox',{name:'Invoice total (INR)'})).toHaveProperty('disabled',true);
 fireEvent.click(screen.getByRole('button',{name:'Reset the sample'}));
 expect(download).toHaveProperty('disabled',true);expect(screen.getByRole('textbox',{name:'Invoice total (INR)'})).toHaveProperty('value','1188.00');
 expect(fetch).not.toHaveBeenCalled();
});

it('downloads the reviewed sample values locally and links a real sample PDF without account requests',async()=>{
 let captured:Blob|undefined;
 vi.stubGlobal('URL',{createObjectURL:vi.fn((blob:Blob)=>{captured=blob;return 'blob:sample';}),revokeObjectURL:vi.fn()});
 const click=vi.spyOn(HTMLAnchorElement.prototype,'click').mockImplementation(()=>{});
 render(<SampleReview/>);
 expect(screen.getByRole('link',{name:'Download this sample invoice (PDF)'}).getAttribute('href')).toBe('/samples/docupilot-sample-invoice.pdf');
 fireEvent.change(screen.getByRole('textbox',{name:'Invoice total (INR)'}),{target:{value:'1180'}});
 fireEvent.click(screen.getByRole('checkbox'));fireEvent.click(screen.getByRole('button',{name:'Approve sample'}));
 fireEvent.click(screen.getByRole('button',{name:'Download reviewed sample CSV'}));
 expect(click).toHaveBeenCalledOnce();expect(captured).toBeInstanceOf(Blob);
 const csv=await new Promise<string>((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result));reader.onerror=reject;reader.readAsText(captured!);});
 expect(csv).toContain('"SAMPLE-1042"');expect(csv).toContain('"1180.00"');expect(csv).not.toContain('1188.00');expect(csv).toContain('Paper bundles');
 expect(fetch).not.toHaveBeenCalled();
});

it('brings the original total into view on a narrow screen while respecting reduced motion',()=>{
 vi.stubGlobal('matchMedia',()=>({matches:true}));render(<SampleReview/>);
 const source=document.querySelector('.sample-original-total')!;const scroll=vi.fn();Object.defineProperty(source,'scrollIntoView',{value:scroll});
 fireEvent.click(screen.getByRole('button',{name:'Locate the total in the sample'}));
 expect(scroll).toHaveBeenCalledWith({behavior:'auto',block:'center'});expect(document.activeElement).toBe(source);
});

it('calculates from editable assumptions and reports added time rather than inventing savings',()=>{
 render(<TimeValueCalculator/>);
 fireEvent.change(screen.getByRole('spinbutton',{name:'Invoices per month'}),{target:{value:'60'}});
 fireEvent.change(screen.getByRole('spinbutton',{name:'Current minutes per invoice'}),{target:{value:'5'}});
 fireEvent.change(screen.getByRole('spinbutton',{name:'Estimated review + import minutes'}),{target:{value:'2'}});
 fireEvent.change(screen.getByRole('spinbutton',{name:'Hourly staff cost (INR, optional)'}),{target:{value:'1200'}});
 expect(screen.getByRole('status').textContent).toContain('3hours');expect(screen.getByRole('status').textContent).toContain('₹3,600');
 fireEvent.change(screen.getByRole('spinbutton',{name:'Estimated review + import minutes'}),{target:{value:'8'}});
 expect(screen.getByRole('status').textContent).toContain('additional time');expect(screen.getByRole('status').textContent).toContain('3hours');
 fireEvent.change(screen.getByRole('spinbutton',{name:'Invoices per month'}),{target:{value:'0'}});
 expect(screen.getByRole('status').textContent).toContain('0hours');
 fireEvent.change(screen.getByRole('spinbutton',{name:'Invoices per month'}),{target:{value:'1.5'}});
 expect(screen.getByRole('status').textContent).toContain('whole-number monthly volume');
 expect(screen.getByText(/illustrative assumptions/)).toBeTruthy();expect(fetch).not.toHaveBeenCalled();
});

it('describes the live handoff and explicitly distinguishes current exports from unavailable accounting connectors',()=>{
 render(<HandoffStory/>);
 fireEvent.click(screen.getByText('Does this connect directly to Tally or Zoho?'));
 expect(screen.getByText(/Direct accounting connectors are not available/)).toBeTruthy();
 expect(screen.getByText('Source-linked review report')).toBeTruthy();
 expect(screen.getByRole('link',{name:'Open your workspace to create a pack'}).getAttribute('href')).toBe('#workspace-access');
});
