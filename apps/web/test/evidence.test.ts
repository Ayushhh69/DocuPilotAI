import {expect,it} from 'vitest';
import {evidenceRegion} from '../src/evidence';
it('uses normalized source regions directly, including OCR images',()=>{
 expect(evidenceRegion({page:1,text:'Total',bbox:null,display_bbox:[.1,.2,.6,.3],source:'ocr'})).toEqual([.1,.2,.6,.3]);
 expect(evidenceRegion({page:1,text:'Total',bbox:null,display_bbox:[-.1,.2,.6,1.1]})).toEqual([0,.2,.6,1]);
});
it('positions legacy PDF regions in all four page rotations',()=>{
 const evidence={page:1,text:'Total',bbox:[20,30,60,50]};
 expect(evidenceRegion(evidence,{width:200,height:100,rotation:0})).toEqual([.1,.3,.3,.5]);
 expect(evidenceRegion(evidence,{width:200,height:100,rotation:90})).toEqual([.5,.1,.7,.3]);
 expect(evidenceRegion(evidence,{width:200,height:100,rotation:180})).toEqual([.7,.5,.9,.7]);
 expect(evidenceRegion(evidence,{width:200,height:100,rotation:270})).toEqual([.3,.7,.5,.9]);
});
it('does not invent a region for missing, invalid or legacy image coordinates',()=>{
 expect(evidenceRegion({page:1,text:'Total',bbox:[20,30,60,50]})).toBeNull();
 expect(evidenceRegion({page:1,text:'Total',bbox:null,display_bbox:[0,0,Infinity,1]})).toBeNull();
 expect(evidenceRegion({page:1,text:'Total',bbox:null})).toBeNull();
});
