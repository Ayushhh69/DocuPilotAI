import {expect,it} from 'vitest';
import RequestFailure,{responseFailure} from '../src/RequestFailure';
const id='11111111-1111-4111-8111-111111111111';
it('adds a validated support reference only to server failures',()=>{
 const failure=responseFailure(new Response('',{status:503,headers:{'X-Request-ID':id,'Retry-After':'3'}}),'Temporarily unavailable.');
 expect(failure.message).toBe('Temporarily unavailable. Reference: '+id);expect(failure.requestId).toBe(id);expect(failure.retryAfter).toBe(3);
 expect(new RequestFailure('Correct this field.',400,null,id).message).toBe('Correct this field.');
});
it('ignores arbitrary response reference text and invalid retry values',()=>{
 const failure=new RequestFailure('Retry.',500,'Infinity','PRIVATE-untrusted-header');
 expect(failure.message).toBe('Retry.');expect(failure.requestId).toBeNull();expect(failure.retryAfter).toBe(0);
 expect(new RequestFailure('Retry.',429,'99999999').retryAfter).toBe(3600);
});
