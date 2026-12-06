import io
import json
import logging
import os
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from fastapi import FastAPI,HTTPException,Request
from fastapi.testclient import TestClient
from starlette.background import BackgroundTask
from starlette.responses import JSONResponse,StreamingResponse
from prometheus_client.parser import text_string_to_metric_families
from apps.api import observability as telemetry
from apps.api.hardening import install_hardening

class ObservabilityTests(unittest.TestCase):
    def setUp(self):
        self.environment=patch.dict(os.environ,{'DOCUPILOT_ENV':'development','METRICS_TOKEN':''});self.environment.start()
        self.output=io.StringIO();self.handlers=telemetry.logger.handlers[:]
        handler=logging.StreamHandler(self.output);handler.setFormatter(telemetry.RequestFormatter());telemetry.logger.handlers=[handler]

    def tearDown(self):telemetry.logger.handlers=self.handlers;self.environment.stop()

    def records(self):return [json.loads(line) for line in self.output.getvalue().splitlines()]

    def app(self):
        app=FastAPI()
        @app.post('/api/private/{identifier}')
        async def private(identifier:str,request:Request):
            await request.body()
            return JSONResponse({'request_id':telemetry.request_id.get()},status_code=201)
        @app.get('/api/failure')
        def failure():raise ValueError('PRIVATE-invoice-and-password-must-not-leak')
        @app.get('/api/expected')
        def expected():raise HTTPException(409,'Existing business validation',headers={'Retry-After':'9'})
        install_hardening(app);return app

    def test_json_log_and_response_share_server_generated_id_without_sensitive_inputs(self):
        with TestClient(self.app()) as client:
            response=client.post('/api/private/PRIVATE-document-id?token=PRIVATE-query',content=b'PRIVATE-invoice-body',headers={'Authorization':'Bearer PRIVATE-token','Cookie':'session=PRIVATE-cookie','X-Request-ID':'PRIVATE-supplied-id'})
        self.assertEqual(response.status_code,201)
        identifier=response.headers['X-Request-ID'];self.assertEqual(str(uuid.UUID(identifier)),identifier)
        self.assertEqual(response.json()['request_id'],identifier)
        record=self.records()[0];self.assertEqual(record['request_id'],identifier)
        self.assertEqual(record['route'],'/api/private/{identifier}');self.assertEqual(record['status'],201)
        self.assertGreaterEqual(record['duration_ms'],0);self.assertEqual(record['outcome'],'complete')
        self.assertNotIn('PRIVATE',self.output.getvalue());self.assertIsNone(telemetry.request_id.get())

    def test_unhandled_failure_is_generic_and_keeps_security_headers_and_reference(self):
        with TestClient(self.app()) as client:response=client.get('/api/failure')
        self.assertEqual(response.status_code,500)
        self.assertEqual(response.json()['request_id'],response.headers['X-Request-ID'])
        self.assertEqual(response.headers['Cache-Control'],'no-store');self.assertEqual(response.headers['X-Content-Type-Options'],'nosniff')
        self.assertNotIn('PRIVATE',response.text);self.assertNotIn('PRIVATE',self.output.getvalue())
        self.assertEqual(self.records()[0]['outcome'],'unhandled_error');self.assertEqual(self.records()[0]['error_type'],'ValueError')
        self.assertTrue(any(frame['function']=='failure' for frame in self.records()[0]['error_frames']))
        self.assertTrue(all(set(frame)=={'module','function','line'} for frame in self.records()[0]['error_frames']))

    def test_expected_http_errors_preserve_status_detail_and_retry_header(self):
        with TestClient(self.app()) as client:response=client.get('/api/expected')
        self.assertEqual(response.status_code,409);self.assertEqual(response.json()['detail'],'Existing business validation')
        self.assertEqual(response.headers['Retry-After'],'9');self.assertTrue(response.headers['X-Request-ID'])
        self.assertEqual(self.records()[0]['outcome'],'complete')

    def test_metrics_disabled_by_default_and_operator_auth_is_independent_of_cookies(self):
        with TestClient(self.app()) as client:self.assertEqual(client.get('/internal/metrics').status_code,404)
        token='synthetic-operator-token-'+uuid.uuid4().hex
        with patch.dict(os.environ,{'METRICS_TOKEN':token}),TestClient(self.app()) as client:
            self.assertEqual(client.get('/internal/metrics?token='+token).status_code,401)
            self.assertEqual(client.get('/internal/metrics',headers={'Authorization':'Bearer wrong'}).status_code,401)
            self.assertEqual(client.post('/api/private/PRIVATE-metric-document').status_code,201)
            response=client.get('/internal/metrics',headers={'Authorization':'Bearer '+token})
            self.assertEqual(response.status_code,200);self.assertEqual(response.headers['Cache-Control'],'no-store')
            self.assertIn('version=0.0.4',response.headers['Content-Type'])
            head=client.head('/internal/metrics',headers={'Authorization':'Bearer '+token})
            self.assertEqual(head.content,b'');self.assertEqual(int(head.headers['Content-Length']),len(response.content))
            samples=[sample for family in text_string_to_metric_families(response.text) for sample in family.samples]
            counts=[sample for sample in samples if sample.name=='docupilot_http_requests_total']
            self.assertEqual(sum(sample.value for sample in counts),3)
            private=next(sample for sample in counts if sample.labels['route']=='/api/private/{identifier}')
            self.assertEqual(private.labels,{'route':'/api/private/{identifier}','method':'POST','status':'201'})
            self.assertTrue(any(sample.name=='docupilot_http_response_seconds_bucket' and sample.labels['le']=='+Inf' for sample in samples))
            self.assertNotIn('PRIVATE',response.text);self.assertNotIn(token,self.output.getvalue())
            negotiated=client.get('/internal/metrics',headers={'Authorization':'Bearer '+token,'Accept':'application/openmetrics-text; version=1.0.0'})
            self.assertIn('application/openmetrics-text',negotiated.headers['Content-Type']);self.assertTrue(negotiated.text.endswith('# EOF\n'))
            self.assertEqual(client.post('/internal/metrics',headers={'Authorization':'Bearer '+token}).status_code,405)

    def test_metrics_registry_is_bounded_and_overflow_retains_total_counts(self):
        metrics=telemetry.RequestMetrics(max_series=1)
        for index in range(6):metrics.observe('/test/'+str(index),'GET',200,.25,'')
        samples=[sample for family in metrics.registry.collect() for sample in family.samples if sample.name=='docupilot_http_requests_total']
        self.assertEqual(len(samples),2);self.assertEqual(sum(sample.value for sample in samples),6)
        self.assertTrue(any(sample.labels['route']=='<overflow>' for sample in samples))

    def test_concurrent_requests_keep_distinct_contexts_and_log_ids(self):
        app=self.app()
        with TestClient(app) as client,ThreadPoolExecutor(max_workers=4) as pool:
            responses=list(pool.map(lambda index:client.post('/api/private/'+str(index)),range(8)))
        ids={response.headers['X-Request-ID'] for response in responses};self.assertEqual(len(ids),8)
        for response in responses:self.assertEqual(response.json()['request_id'],response.headers['X-Request-ID'])
        self.assertEqual({record['request_id'] for record in self.records()},ids)

    def test_short_circuit_and_unknown_routes_do_not_log_raw_paths(self):
        app=FastAPI()
        @app.get('/api/private/{identifier}')
        def private(identifier:str):return {}
        @app.middleware('http')
        async def block(request,call_next):return JSONResponse({'detail':'Not allowed'},status_code=403)
        install_hardening(app)
        with TestClient(app) as client:
            client.get('/api/private/PRIVATE-document');client.get('/PRIVATE-unmatched-secret')
        self.assertEqual([record['route'] for record in self.records()],['/api/private/{identifier}','<unmatched>'])
        self.assertNotIn('PRIVATE',self.output.getvalue())

    def test_background_work_is_excluded_from_response_duration(self):
        clock=[0.0];app=FastAPI()
        def background():clock[0]=999
        @app.get('/timing')
        def timing():clock[0]=2;return JSONResponse({},background=BackgroundTask(background))
        install_hardening(app)
        with patch.object(telemetry.time,'perf_counter',side_effect=lambda:clock[0]),TestClient(app) as client:client.get('/timing')
        self.assertEqual(self.records()[0]['duration_ms'],2000)

    def test_stream_error_does_not_append_a_second_response_or_expose_exception_message(self):
        app=FastAPI()
        async def stream():
            yield b'partial'
            raise ValueError('PRIVATE-stream-error')
        @app.get('/stream')
        def streaming():return StreamingResponse(stream())
        install_hardening(app)
        with TestClient(app,raise_server_exceptions=False) as client:response=client.get('/stream')
        self.assertEqual(response.status_code,200);self.assertNotIn('unexpected error',response.text)
        self.assertEqual(self.records()[0]['outcome'],'stream_error');self.assertNotIn('PRIVATE',self.output.getvalue())
        with TestClient(app) as client,self.assertRaisesRegex(RuntimeError,'Response interrupted') as caught:client.get('/stream')
        import traceback
        self.assertNotIn('PRIVATE',''.join(traceback.format_exception(caught.exception)))

    def test_logging_sink_failure_does_not_fail_a_served_request(self):
        app=self.app()
        with patch.object(telemetry.logger,'log',side_effect=OSError('PRIVATE sink')),TestClient(app) as client:
            self.assertEqual(client.post('/api/private/document').status_code,201)

    def test_weak_metrics_token_fails_at_configuration(self):
        with patch.dict(os.environ,{'METRICS_TOKEN':'short'}),self.assertRaisesRegex(RuntimeError,'32 to 256'):self.app()

    def test_metrics_respects_production_host_guard_and_root_path_keeps_api_cache_protection(self):
        token='synthetic-'+uuid.uuid4().hex
        with patch.dict(os.environ,{'METRICS_TOKEN':token,'DOCUPILOT_ENV':'production','COOKIE_SECURE':'1','ALLOWED_ORIGINS':'https://app.example.invalid','ALLOWED_HOSTS':'app.example.invalid'}):
            with TestClient(self.app(),base_url='https://untrusted.example.invalid') as client:
                self.assertEqual(client.get('/internal/metrics',headers={'Authorization':'Bearer '+token}).status_code,400)
        app=FastAPI()
        @app.get('/api/ping')
        def ping():return {}
        install_hardening(app)
        with TestClient(app,root_path='/pilot') as client:response=client.get('/pilot/api/ping')
        self.assertEqual(response.status_code,200);self.assertEqual(response.headers['Cache-Control'],'no-store')

if __name__=='__main__':unittest.main()
