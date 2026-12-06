"""Bounded request telemetry; identifiers, bodies and exception messages stay out."""
import hmac
import json
import logging
import os
import time
import uuid
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import datetime,timezone
from threading import Lock
from prometheus_client import CollectorRegistry,Counter,Gauge,Histogram
from prometheus_client.exposition import choose_encoder
from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import JSONResponse,Response
from starlette.routing import Match
from apps.api.hardening import response_headers

request_id=ContextVar('request_id',default=None)
logger=logging.getLogger('docupilot.requests')
METHODS={'GET','HEAD','POST','PUT','PATCH','DELETE','OPTIONS'}

class RequestFormatter(logging.Formatter):
    def format(self,record):return json.dumps(record.observation,separators=(',',':'),ensure_ascii=True)

def configure_logging():
    if not any(isinstance(handler.formatter,RequestFormatter) for handler in logger.handlers):
        handler=logging.StreamHandler();handler.setFormatter(RequestFormatter());logger.addHandler(handler)
    logger.setLevel(logging.INFO);logger.propagate=False

class RequestMetrics:
    def __init__(self,max_series=2048):
        self.registry=CollectorRegistry();self.series=set();self.lock=Lock();self.max_series=max_series
        self.requests=Counter('docupilot_http_requests_total','HTTP requests excluding successful metrics scrapes.',['route','method','status'],registry=self.registry)
        self.duration=Histogram('docupilot_http_response_seconds','Server time through final ASGI body handoff; excludes background tasks.',['route','method','status'],buckets=(.005,.01,.025,.05,.1,.25,.5,1,2.5,5,10),registry=self.registry)
        self.failures=Counter('docupilot_http_failures_total','Unhandled, incomplete or aborted responses.',['route','method','kind'],registry=self.registry)
        Gauge('docupilot_process_start_time_seconds','Start time of this API metrics registry.',registry=self.registry).set(time.time())

    def observe(self,route,method,status,duration,failure):
        labels=(route,method,str(status) if status is not None else 'none')
        with self.lock:
            if labels not in self.series:
                if len(self.series)>=self.max_series:labels=('<overflow>','OTHER','other')
                else:self.series.add(labels)
            self.requests.labels(*labels).inc();self.duration.labels(*labels).observe(duration)
            if failure:self.failures.labels(labels[0],labels[1],failure).inc()

def canonical_route(scope,router):
    route=scope.get('route')
    if route is None:
        for candidate in router.routes:
            match,_=candidate.matches(scope)
            if match==Match.FULL:route=candidate;break
    return getattr(route,'path',None) or '<unmatched>'

class RequestObservability:
    def __init__(self,app,router,metrics,production):
        self.app=app;self.router=router;self.metrics=metrics;self.production=production

    async def __call__(self,scope,receive,send):
        if scope['type']!='http':return await self.app(scope,receive,send)
        identifier=str(uuid.uuid4());marker=request_id.set(identifier)
        scope.setdefault('state',{})['request_id']=identifier
        started=time.perf_counter();ended=None;status=None;sent_headers=False;failure='';error_type=None;error_frames=[]
        method=scope.get('method','');method=method if method in METHODS else 'OTHER'

        async def observed_send(message):
            nonlocal sent_headers,status,ended
            if message['type']=='http.response.start':
                status=message['status'];sent_headers=True
                headers=MutableHeaders(scope=message)
                path=scope.get('path','');root=(scope.get('root_path') or '').rstrip('/')
                if root and (path==root or path.startswith(root+'/')):path=path[len(root):] or '/'
                for key,value in response_headers(path,self.production).items():headers[key]=value
                headers['X-Request-ID']=identifier
            await send(message)
            if message['type']=='http.response.body' and not message.get('more_body',False):ended=time.perf_counter()

        try:
            await self.app(scope,receive,observed_send)
        except Exception as error:
            error_type=type(error).__name__
            trace=error.__traceback__
            while trace:
                error_frames.append({'module':str(trace.tb_frame.f_globals.get('__name__',''))[:120],'function':trace.tb_frame.f_code.co_name[:80],'line':trace.tb_lineno})
                if len(error_frames)>16:error_frames.pop(0)
                trace=trace.tb_next
            failure='background_error' if ended is not None else 'stream_error' if sent_headers else 'unhandled_error'
            if sent_headers:raise RuntimeError('Response interrupted. Reference: '+identifier) from None
            await JSONResponse({'detail':'An unexpected error occurred. Try again or contact support with the request reference.','request_id':identifier},status_code=500)(scope,receive,observed_send)
        except BaseException as error:
            failure='aborted';error_type=type(error).__name__;raise
        finally:
            duration=max(0,(ended if ended is not None else time.perf_counter())-started)
            if ended is None and not failure:failure='incomplete'
            route=canonical_route(scope,self.router)
            failed=bool(failure or (status or 0)>=500)
            try:
                if route!='/internal/metrics' or status not in (200,204):self.metrics.observe(route,method,status,duration,failure)
                observation={'event':'http_request','service':'docupilot-api','level':'error' if failed else 'info','timestamp':datetime.now(timezone.utc).isoformat(),'request_id':identifier,'method':method,'route':route,'status':status,'duration_ms':round(duration*1000,3),'outcome':failure or 'complete'}
                if error_type:observation['error_type']=error_type
                if error_frames:observation['error_frames']=error_frames
                logger.log(logging.ERROR if failed else logging.INFO,'http_request',extra={'observation':observation})
            except Exception:
                # A failed telemetry sink must not fail an already-served request.
                # Do not print the failing record or exception to another sink.
                pass
            finally:request_id.reset(marker)

def install_observability(app,production):
    token=os.environ.get('METRICS_TOKEN','')
    if token and not 32<=len(token.encode())<=256:raise RuntimeError('METRICS_TOKEN must contain 32 to 256 bytes; use a securely generated random secret')
    configure_logging();metrics=RequestMetrics();app.state.http_metrics=metrics
    root=getattr(app.state,'data_root',None)
    if token and root is not None:
        from apps.api.processing_metrics import ProcessingMetrics
        from starlette.concurrency import run_in_threadpool
        processing=ProcessingMetrics(root);metrics.registry.register(processing);app.state.processing_metrics=processing
        previous_lifespan=app.router.lifespan_context
        @asynccontextmanager
        async def metrics_lifespan(application):
            async with previous_lifespan(application) as state:
                processing.start()
                try:yield state
                finally:await run_in_threadpool(processing.close)
        app.router.lifespan_context=metrics_lifespan
    token_bytes=token.encode()
    def operator_metrics(request:Request):
        if not token_bytes:return JSONResponse({'detail':'Not found'},status_code=404,headers={'Cache-Control':'no-store'})
        supplied=[value for key,value in request.scope.get('headers',[]) if key.lower()==b'authorization']
        if len(supplied)!=1 or not hmac.compare_digest(supplied[0],b'Bearer '+token_bytes):return JSONResponse({'detail':'Operator authentication required'},status_code=401,headers={'WWW-Authenticate':'Bearer','Cache-Control':'no-store'})
        encoder,content_type=choose_encoder(request.headers.get('accept',''))
        payload=encoder(metrics.registry)
        return Response(b'' if request.method=='HEAD' else payload,headers={'Content-Type':content_type,'Content-Length':str(len(payload)),'Cache-Control':'no-store'})
    app.add_api_route('/internal/metrics',operator_metrics,methods=['GET','HEAD'],include_in_schema=False)
    app.add_middleware(RequestObservability,router=app.router,metrics=metrics,production=production)
