import React from 'react';
import {afterEach,expect,it,vi} from 'vitest';
import {cleanup,fireEvent,render,screen} from '@testing-library/react';
import LineItems,{type RowExtraction} from '../src/LineItems';
const extraction:RowExtraction={status:'extracted',message:'Verify every row.',warnings:[],rows:[{source_id:'a'.repeat(24),description:'Paper',quantity:'2',unit_price:'250',line_total:'500',evidence:[{page:1,text:'Paper 2 250 500',bbox:null,display_bbox:[.1,.2,.9,.3]}]},{source_id:'b'.repeat(24),description:'Ink',quantity:'1',unit_price:'500',line_total:'500',evidence:[{page:2,text:'Ink 1 500 500',bbox:null,display_bbox:[.1,.3,.9,.4]}]}]};
afterEach(cleanup);
it('imports detected suggestions as an unsaved edit with original source identities',()=>{
 const change=vi.fn();render(<LineItems items={[]} extraction={{...extraction,status:'suggestions'}} onChange={change}/>);
 fireEvent.click(screen.getByRole('button',{name:'Use detected rows'}));
 expect(change.mock.calls[0][0]).toEqual(extraction.rows.map(({description,quantity,unit_price,source_id})=>({description,quantity,unit_price,source_id})));
});
it('retains the right source after removing an earlier row or editing its values',()=>{
 const source=vi.fn();render(<LineItems items={[{...extraction.rows[1],description:'Edited ink'}]} extraction={extraction} onChange={vi.fn()} onEvidence={source}/>);
 fireEvent.click(screen.getByRole('button',{name:'Locate item 1 source on page 2'}));
 expect(source).toHaveBeenCalledWith('item.'+'b'.repeat(24),'Original row 2',extraction.rows[1].evidence[0]);
});
it('confirms replacement and can keep the current draft intact',()=>{
 const change=vi.fn();render(<LineItems items={[{description:'Manual',quantity:'1',unit_price:'1000'}]} extraction={extraction} onChange={change}/>);
 fireEvent.click(screen.getByRole('button',{name:'Restore detected rows'}));fireEvent.click(screen.getByRole('button',{name:'Keep current rows'}));expect(change).not.toHaveBeenCalled();
 fireEvent.click(screen.getByRole('button',{name:'Restore detected rows'}));fireEvent.click(screen.getByRole('button',{name:'Replace draft rows'}));expect(change).toHaveBeenCalledOnce();
});
it('keeps sources available to viewers while preventing replacement',()=>{
 render(<LineItems items={[extraction.rows[0]]} extraction={extraction} readOnly onChange={vi.fn()} onEvidence={vi.fn()}/>);
 expect(screen.getByRole('button',{name:'Restore detected rows'})).toHaveProperty('disabled',true);
 expect(screen.getByRole('button',{name:'Locate item 1 source on page 1'})).toHaveProperty('disabled',false);
});
