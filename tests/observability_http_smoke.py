"""Check operator metrics and safe request correlation on a loopback test release."""
import argparse
import json
import os
import time
from pathlib import Path
import uuid
from urllib.parse import urlparse
import httpx
from prometheus_client.parser import text_string_to_metric_families
from release_smoke import wait_ready

MARKER='PRIVATE-observability-fixture'

def run(base):
    if urlparse(base).hostname not in ('127.0.0.1','localhost'):raise ValueError('Use an isolated loopback test release')
    wait_ready(base)
    token=os.environ.get('TEST_METRICS_TOKEN','local-release-metrics-token-only-20261117')
    with httpx.Client(base_url=base,timeout=10,trust_env=False) as client:
        probe=client.get('/api/v1/documents/'+MARKER+'/original?credential='+MARKER,headers={'X-Request-ID':MARKER,'Authorization':'Bearer '+MARKER,'Cookie':'fixture='+MARKER})
        assert probe.status_code==401,probe.text
        identifier=probe.headers['X-Request-ID'];assert str(uuid.UUID(identifier))==identifier
        assert client.get('/internal/metrics').status_code==401
        assert client.get('/internal/metrics',headers={'Authorization':'Bearer wrong'}).status_code==401
        response=client.get('/internal/metrics',headers={'Authorization':'Bearer '+token});response.raise_for_status()
        assert response.headers['Cache-Control']=='no-store' and 'version=0.0.4' in response.headers['Content-Type']
        samples=[sample for family in text_string_to_metric_families(response.text) for sample in family.samples]
        assert any(sample.name=='docupilot_http_requests_total' and sample.labels.get('route')=='/api/v1/documents/{doc_id}/original' and sample.labels.get('status')=='401' for sample in samples)
        assert any(sample.name=='docupilot_http_response_seconds_bucket' and sample.labels.get('le')=='+Inf' for sample in samples)
        assert MARKER not in response.text and token not in response.text
        deadline=time.monotonic()+45
        while True:
            samples=[sample for family in text_string_to_metric_families(response.text) for sample in family.samples]
            success=next(sample.value for sample in samples if sample.name=='docupilot_processing_snapshot_success')
            stamp=next(sample.value for sample in samples if sample.name=='docupilot_processing_snapshot_timestamp_seconds')
            workers=next((sample.value for sample in samples if sample.name=='docupilot_worker_heartbeats_fresh'),0)
            if success==1 and 0<=time.time()-stamp<90 and workers>=1:break
            if time.monotonic()>deadline:raise RuntimeError('Processing snapshot did not become available')
            time.sleep(.2)
            response=client.get('/internal/metrics',headers={'Authorization':'Bearer '+token});response.raise_for_status()
        jobs=[sample for sample in samples if sample.name=='docupilot_jobs']
        assert {sample.labels['state'] for sample in jobs}=={'queued','running','completed','failed','other'}
        assert all(set(sample.labels)=={'state'} for sample in jobs)
        assert any(sample.name=='docupilot_worker_heartbeats_fresh' and sample.value>=1 for sample in samples)
        assert MARKER not in response.text and token not in response.text
        head=client.head('/internal/metrics',headers={'Authorization':'Bearer '+token});head.raise_for_status()
        assert not head.content and int(head.headers['Content-Length'])>0
    return {'passed':4,'request_id':identifier,'checks':['server-generated request correlation and rejected unauthenticated original','metrics requires separate operator authentication and is not cached','valid bounded metric exposition without raw document/query/header identities','fresh read-only processing snapshot with fixed job labels and available worker heartbeats']}

def check_logs(path,identifier):
    text=Path(path).read_text(encoding='utf-8')
    assert MARKER not in text,'Raw request data appeared in container output'
    records=[]
    for line in text.splitlines():
        try:record=json.loads(line)
        except ValueError:continue
        if record.get('request_id')==identifier:records.append(record)
    assert len(records)==1,records
    assert records[0]['route']=='/api/v1/documents/{doc_id}/original' and records[0]['status']==401
    return {'passed':1,'checks':['container request log matches response reference without raw identifiers or credentials']}

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--base',default='http://127.0.0.1:18080');parser.add_argument('--log-path');parser.add_argument('--request-id');parser.add_argument('--probe-report');args=parser.parse_args()
    if args.log_path:
        identifier=args.request_id or (json.loads(Path(args.probe_report).read_text(encoding='utf-8'))['request_id'] if args.probe_report else None)
        if not identifier:parser.error('Log verification requires --request-id or --probe-report')
        result=check_logs(args.log_path,identifier)
    else:result=run(args.base)
    print(json.dumps(result,indent=2))
