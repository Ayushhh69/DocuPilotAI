"""Run against a disposable local PostgreSQL database; never touches live data."""
import os
import sys
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse,urlunparse
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import psycopg
from psycopg import sql
import pymupdf

def run():
    base=os.environ['TEST_POSTGRES_URL']
    parsed=urlparse(base)
    if parsed.hostname not in ('127.0.0.1','localhost'):raise ValueError('This test only uses disposable local databases')
    name='docupilot_check_'+uuid.uuid4().hex
    with psycopg.connect(base,autocommit=True) as admin:admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
    database=urlunparse(parsed._replace(path='/'+name))
    with tempfile.TemporaryDirectory() as temporary:
        os.environ.update(DATABASE_URL=database,DOCUPILOT_DATA_DIR=temporary,DOCUPILOT_INLINE_JOBS='1')
        from apps.api.main import app
        from apps.api.database import connect_workspace,heartbeat,worker_alive
        from apps.api.jobs import claim
        from apps.api.worker import run_one
        from fastapi.testclient import TestClient
        checks=[]
        client=TestClient(app);other=TestClient(app)
        try:
            response=client.post('/api/v1/auth/signup',json={'email':'pg@example.invalid','password':'postgres-test-password'});response.raise_for_status()
            workspace=client.get('/api/v1/auth/me').json()['workspace_id'];path=Path(temporary)/'workspaces'/workspace
            checks.append('PostgreSQL account and tenant schema')
            pdf=pymupdf.open();page=pdf.new_page();page.insert_text((60,60),'Supplier: PG Supplies\nInvoice No: PG-1001\nDate: 15-11-2026\nSubtotal: 1000.00\nTotal Tax: 180.00\nGrand Total: 1180.00');content=pdf.tobytes();pdf.close()
            key=str(uuid.uuid4())
            def upload(_):return client.post('/api/v1/documents',files={'file':('pg.pdf',content,'application/pdf')},headers={'Idempotency-Key':key})
            with ThreadPoolExecutor(max_workers=2) as pool:responses=list(pool.map(upload,range(2)))
            for response in responses:response.raise_for_status()
            identifier=responses[0].json()['id'];assert responses[1].json()['id']==identifier
            assert client.get('/api/v1/usage').json()['pages_uploaded']==1;checks.append('concurrent PostgreSQL upload receipts create exactly one document')
            document=next(d for d in client.get('/api/v1/documents').json() if d['id']==identifier)
            assert document['status']=='review_required',document.get('error');checks.append('native extraction and durable PostgreSQL jobs')
            payload={'version':document['version'],'fields':{'supplier_name':'Reviewed PG Supplies'}}
            with ThreadPoolExecutor(max_workers=2) as pool:
                statuses=list(pool.map(lambda _:client.patch(f'/api/v1/documents/{identifier}/fields',json=payload).status_code,range(2)))
            assert sorted(statuses)==[200,409],statuses;checks.append('concurrent review accepts exactly one version')
            document=next(d for d in client.get('/api/v1/documents').json() if d['id']==identifier)
            client.post(f'/api/v1/documents/{identifier}/approve',json={'version':document['version']}).raise_for_status()
            exported=client.post('/api/v1/exports',json={'ids':[identifier],'format':'xlsx'});exported.raise_for_status();assert exported.content.startswith(b'PK');checks.append('approval and export')
            other.post('/api/v1/auth/signup',json={'email':'other-pg@example.invalid','password':'postgres-test-password'}).raise_for_status()
            assert other.get(f'/api/v1/documents/{identifier}/original').status_code==404
            assert other.get('/api/v1/documents').json()==[];checks.append('workspace schema isolation through API')
            same_key=other.post('/api/v1/documents',files={'file':('pg.pdf',content,'application/pdf')},headers={'Idempotency-Key':key});same_key.raise_for_status()
            assert same_key.json()['id']!=identifier;checks.append('upload attempt keys are scoped to one workspace')
            invitation=client.post('/api/v1/organization/invitations',json={'email':'other-pg@example.invalid','role':'viewer'});invitation.raise_for_status();invitation=invitation.json()
            listed=client.get('/api/v1/organization/invitations');listed.raise_for_status()
            assert listed.json()['items'][0]['id']==invitation['id'] and invitation['token'] not in listed.text
            assert other.get('/api/v1/organization/invitations').json()['items']==[]
            assert other.delete('/api/v1/organization/invitations/'+invitation['id']).status_code==404
            import threading
            barrier=threading.Barrier(2)
            def accept_invitation():
                barrier.wait(timeout=5)
                return other.post('/api/v1/auth/accept-invitation',json={'token':invitation['token']}).status_code
            def revoke_invitation():
                barrier.wait(timeout=5)
                return client.delete('/api/v1/organization/invitations/'+invitation['id']).status_code
            with ThreadPoolExecutor(max_workers=2) as pool:
                accepted=pool.submit(accept_invitation);revoked=pool.submit(revoke_invitation)
                outcome=(accepted.result(timeout=15),revoked.result(timeout=15))
            assert outcome in ((200,409),(400,200)),outcome
            assert (workspace in {row['workspace_id'] for row in other.get('/api/v1/auth/workspaces').json()})==(outcome[0]==200)
            checks.append('PostgreSQL invitation privacy, workspace scope and concurrent acceptance/revocation')
            client.patch('/api/v1/settings',json={'display_name':'PG renamed'}).raise_for_status()
            assert client.get('/api/v1/auth/me').json()['workspace']=='PG renamed';checks.append('atomic workspace settings and account metadata')
            os.environ['DOCUPILOT_INLINE_JOBS']='0'
            for _ in range(2):client.post('/api/v1/documents',files={'file':('queued.pdf',content,'application/pdf')}).raise_for_status()
            with ThreadPoolExecutor(max_workers=2) as pool:claimed=list(pool.map(lambda _:claim(path),range(2)))
            assert len({job['id'] for job in claimed})==2;checks.append('concurrent workers claim distinct jobs')
            connection=connect_workspace(path)
            with connection:connection.execute("UPDATE jobs SET lease_until=0 WHERE state='running'")
            connection.close()
            assert run_one(path);checks.append('separate worker recovers expired PostgreSQL lease')
            heartbeat(Path(temporary),'test-worker')
            assert worker_alive(Path(temporary));checks.append('shared database worker heartbeat')
            from apps.api.processing_metrics import read_snapshot
            from threading import Event
            before=client.get('/api/v1/documents').json()
            snapshot=read_snapshot(Path(temporary),Event())
            assert snapshot.workspaces==2 and snapshot.fresh_workers==1
            assert snapshot.jobs['queued']>=1 and snapshot.jobs['completed']>=2
            assert snapshot.expired_leases==0
            assert client.get('/api/v1/documents').json()==before
            checks.append('read-only PostgreSQL processing snapshot aggregates all workspaces and worker heartbeats without changing jobs')
            from apps.api.storage_audit import audit_workspace
            report=audit_workspace(Path(temporary),workspace)
            assert report['complete'] and report['healthy'] and report['counts']['verified']==4,report
            assert report['consistency']=='live-observation' and not report['deletion_authorized']
            checks.append('read-only PostgreSQL storage inventory verifies originals and exports without mutation')
            return {'passed':len(checks),'checks':checks}
        finally:client.close();other.close()

if __name__=='__main__':
    import json
    print(json.dumps(run(),indent=2))
