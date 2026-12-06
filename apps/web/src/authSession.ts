import RequestFailure from './RequestFailure';

export type SessionUser={email:string;workspace:string;workspace_id:string;role:'owner'|'admin'|'reviewer'|'viewer';email_verified?:number;customer_type?:'accounting'|'distribution'|'finance'};
export type AuthFailure={message:string;canCheckSession:boolean;retryAfter:number};
export type CancelAuth=()=>void;
type Api=(path:string,options?:RequestInit)=>Promise<Response>;
type Task={signal:AbortSignal;active:()=>boolean};
type Callbacks<T>={onSuccess:(value:T)=>void;onFailure:(failure:AuthFailure)=>void};
export class SessionDataError extends Error{}

export function parseSession(value:unknown):SessionUser{
 if(!value||typeof value!=='object')throw new SessionDataError('Your account details could not be loaded completely. Check your existing sign-in or contact the workspace operator.');
 const user=value as Record<string,unknown>;
 if(typeof user.email!=='string'||!user.email.trim()||typeof user.workspace!=='string'||!user.workspace.trim()||typeof user.workspace_id!=='string'||!user.workspace_id.trim()||typeof user.role!=='string'||!['owner','admin','reviewer','viewer'].includes(user.role))throw new SessionDataError('Your account details could not be loaded completely. Check your existing sign-in or contact the workspace operator.');
 return user as SessionUser;
}

function bounded<T>(perform:(task:Task)=>Promise<T>,callbacks:Callbacks<T>,timeout:number,onTimeout:()=>AuthFailure,onError:(error:unknown)=>AuthFailure):CancelAuth{
 const controller=new AbortController();let active=true;
 const finish=(action:()=>void)=>{if(!active)return;active=false;clearTimeout(deadline);controller.abort();action();};
 const deadline=setTimeout(()=>finish(()=>callbacks.onFailure(onTimeout())),timeout);
 void(async()=>{try{const value=await perform({signal:controller.signal,active:()=>active});finish(()=>callbacks.onSuccess(value));}catch(error){finish(()=>callbacks.onFailure(onError(error)));}})();
 return()=>{active=false;clearTimeout(deadline);controller.abort();};
}

export function checkExistingSession(api:Api,callbacks:Callbacks<SessionUser|null>&{onEnvironment?:(environment:string)=>void}):CancelAuth{
 return bounded(async task=>{
  void(async()=>{try{const response=await api('/auth/capabilities',{signal:task.signal});if(!task.active())return;const data=await response.json();if(task.active()&&['production','development'].includes(data.environment))callbacks.onEnvironment?.(data.environment);}catch{}})();
  try{
   const response=await api('/auth/me',{signal:task.signal});if(!task.active())throw new Error('Cancelled');
   const data=await response.json();if(!task.active())throw new Error('Cancelled');return parseSession(data);
  }catch(error){if(error instanceof RequestFailure&&error.status===401)return null;throw error;}
 },callbacks,8000,()=>({message:'Your session check took too long. Check the connection again, or sign in below.',canCheckSession:true,retryAfter:0}),error=>({message:error instanceof RequestFailure||error instanceof SessionDataError?error.message:'We could not check your existing sign-in. Check the connection and try again.',canCheckSession:true,retryAfter:error instanceof RequestFailure?error.retryAfter:0}));
}

export function authenticateSession(api:Api,mode:'login'|'signup',body:{email:string;password:string;workspace:string;customer_type:string},callbacks:Callbacks<SessionUser>&{onAccepted:()=>void}):CancelAuth{
 let accepted=false;
 return bounded(async task=>{
  await api('/auth/'+mode,{method:'POST',signal:task.signal,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  if(!task.active())throw new Error('Cancelled');accepted=true;callbacks.onAccepted();
  const response=await api('/auth/me',{signal:task.signal});if(!task.active())throw new Error('Cancelled');
  const data=await response.json();if(!task.active())throw new Error('Cancelled');const user=parseSession(data);
  if(user.email.trim().toLowerCase()!==body.email.trim().toLowerCase())throw new SessionDataError('The signed-in account changed before the workspace opened. Check your existing sign-in before continuing.');
  return user;
 },callbacks,15000,()=>({message:'The account request took too long to confirm. Check your existing sign-in before submitting the form again.',canCheckSession:true,retryAfter:0}),error=>({message:error instanceof SessionDataError?error.message:error instanceof RequestFailure?(accepted?'Your sign-in was accepted, but the workspace could not be opened. ':'')+error.message:'The account request could not be confirmed. Check your existing sign-in before submitting the form again.',canCheckSession:accepted||!(error instanceof RequestFailure)||error.status>=500,retryAfter:error instanceof RequestFailure?error.retryAfter:0}));
}
