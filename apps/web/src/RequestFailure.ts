export default class RequestFailure extends Error{
 readonly retryAfter:number;
 readonly requestId:string|null;
 constructor(message:string,readonly status:number,retryAfter:string|null,requestId:string|null=null){
  const reference=requestId&&/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(requestId)?requestId.toLowerCase():null;
  super(status>=500&&reference?`${message} Reference: ${reference}`:message);
  this.requestId=reference;
  const seconds=Number(retryAfter);
  this.retryAfter=(status===429||status===503)&&Number.isFinite(seconds)&&seconds>0?Math.min(3600,Math.ceil(seconds)):0;
 }
}
export function responseFailure(response:Response,message:string){return new RequestFailure(message,response.status,response.headers?.get('Retry-After')||null,response.headers?.get('X-Request-ID')||null);}
