import {afterEach,expect,it,vi} from 'vitest';
import {authenticateSession,checkExistingSession,parseSession} from '../src/authSession';
import RequestFailure from '../src/RequestFailure';

const user={email:'person@example.invalid',workspace:'Finance',workspace_id:'a',role:'reviewer'};
const body={email:user.email,password:'test-password',workspace:'Finance',customer_type:'finance'};
const reply=(value:unknown)=>({json:async()=>value}) as Response;
const pending=()=>new Promise<Response>(()=>{});
afterEach(()=>vi.useRealTimers());

it('bounds an unavailable session check and ignores a late response even if fetch ignores abort',async()=>{
 vi.useFakeTimers();let resolve!:(response:Response)=>void;
 const api=vi.fn(()=>new Promise<Response>(done=>{resolve=done;}));
 const callbacks={onSuccess:vi.fn(),onFailure:vi.fn()};
 checkExistingSession(api,callbacks);
 await vi.advanceTimersByTimeAsync(8000);
 expect(callbacks.onFailure).toHaveBeenCalledWith(expect.objectContaining({canCheckSession:true}));
 resolve(reply(user));await vi.advanceTimersByTimeAsync(0);
 expect(callbacks.onSuccess).not.toHaveBeenCalled();
});

it('cancels an abandoned session check without updating the next screen',async()=>{
 vi.useFakeTimers();const callbacks={onSuccess:vi.fn(),onFailure:vi.fn()};
 const cancel=checkExistingSession(pending,callbacks);cancel();
 await vi.advanceTimersByTimeAsync(10000);
 expect(callbacks.onSuccess).not.toHaveBeenCalled();expect(callbacks.onFailure).not.toHaveBeenCalled();
});

it('does not automatically retry a timed out credential submission',async()=>{
 vi.useFakeTimers();const api=vi.fn(pending);
 const callbacks={onSuccess:vi.fn(),onFailure:vi.fn(),onAccepted:vi.fn()};
 authenticateSession(api,'signup',body,callbacks);
 await vi.advanceTimersByTimeAsync(60000);
 expect(api).toHaveBeenCalledTimes(1);expect(callbacks.onAccepted).not.toHaveBeenCalled();
 expect(callbacks.onFailure).toHaveBeenCalledWith(expect.objectContaining({canCheckSession:true}));
 expect(callbacks.onSuccess).not.toHaveBeenCalled();
});

it('keeps an accepted sign-in out of the workspace until the full profile loads',async()=>{
 vi.useFakeTimers();const callbacks={onSuccess:vi.fn(),onFailure:vi.fn(),onAccepted:vi.fn()};
 const api=vi.fn(async(path:string)=>{if(path==='/auth/login')return reply({email:user.email});throw new RequestFailure('Service unavailable',503,'3');});
 authenticateSession(api,'login',body,callbacks);await vi.advanceTimersByTimeAsync(0);
 expect(callbacks.onAccepted).toHaveBeenCalledTimes(1);expect(callbacks.onSuccess).not.toHaveBeenCalled();
 expect(callbacks.onFailure).toHaveBeenCalledWith(expect.objectContaining({canCheckSession:true,retryAfter:3}));
});

it('rejects an account changed in another tab during sign-in',async()=>{
 vi.useFakeTimers();const callbacks={onSuccess:vi.fn(),onFailure:vi.fn(),onAccepted:vi.fn()};
 authenticateSession(async()=>reply({...user,email:'other@example.invalid'}),'login',body,callbacks);
 await vi.advanceTimersByTimeAsync(0);
 expect(callbacks.onSuccess).not.toHaveBeenCalled();
 expect(callbacks.onFailure).toHaveBeenCalledWith(expect.objectContaining({message:expect.stringContaining('account changed'),canCheckSession:true}));
});

it('requires a complete profile and recognized role before opening a workspace',()=>{
 expect(parseSession(user)).toEqual(user);
 expect(()=>parseSession({email:user.email})).toThrow('account details');
 expect(()=>parseSession({...user,role:'unsupported'})).toThrow('account details');
});
