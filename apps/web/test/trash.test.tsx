import React from 'react';
import {afterEach,expect,it,vi} from 'vitest';
import {cleanup,fireEvent,render,screen,waitFor} from '@testing-library/react';
import TrashManager from '../src/TrashManager';

afterEach(cleanup);
const document={id:'invoice',name:'Invoice.pdf',version:3};
it('requires explicit confirmation and allows retry after a storage failure',async()=>{
 const purge=vi.fn().mockRejectedValueOnce(new Error('Storage unavailable')).mockResolvedValue(undefined);
 render(<TrashManager documents={[document]} canManage onRestore={vi.fn()} onPurge={purge}/>);
 fireEvent.click(screen.getByRole('button',{name:'Delete Invoice.pdf permanently'}));
 const submit=screen.getByRole('button',{name:'Permanently delete'}) as HTMLButtonElement;
 expect(submit.disabled).toBe(true);
 expect(screen.getByText(/Existing exports/)).toBeTruthy();
 fireEvent.change(screen.getByLabelText('Type DELETE to confirm'),{target:{value:'DELETE'}});
 fireEvent.click(submit);
 expect(await screen.findByRole('alert')).toHaveProperty('textContent','Storage unavailable');
 expect(screen.getByRole('region',{name:'Confirm permanent deletion'})).toBeTruthy();
 fireEvent.click(submit);
 await waitFor(()=>expect(purge).toHaveBeenCalledTimes(2));
 expect(purge).toHaveBeenLastCalledWith(document);
 expect(await screen.findByRole('status')).toHaveProperty('textContent','Document permanently deleted from this workspace.');
 expect(screen.queryByRole('region',{name:'Confirm permanent deletion'})).toBeNull();
});
it('keeps permanent deletion disabled for non-administrators',()=>{
 render(<TrashManager documents={[document]} canManage={false} onRestore={vi.fn()} onPurge={vi.fn()}/>);
 expect((screen.getByRole('button',{name:'Delete Invoice.pdf permanently'}) as HTMLButtonElement).disabled).toBe(true);
 expect((screen.getByRole('button',{name:'Restore'}) as HTMLButtonElement).disabled).toBe(true);
});
it('allows retrying pending deletion while keeping restore disabled',()=>{
 render(<TrashManager documents={[{...document,status:'purging'}]} canManage onRestore={vi.fn()} onPurge={vi.fn()}/>);
 expect((screen.getByRole('button',{name:'Restore'}) as HTMLButtonElement).disabled).toBe(true);
 expect(screen.getByText('Deletion pending · Retry to finish')).toBeTruthy();
 expect((screen.getByRole('button',{name:'Delete Invoice.pdf permanently'}) as HTMLButtonElement).disabled).toBe(false);
});
