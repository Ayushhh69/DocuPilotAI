"""Verify offline migration with a synthetic SQLite workspace and empty local PG database."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from urllib.parse import urlparse,urlunparse
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import psycopg
from psycopg import sql

FIXTURE='''
from apps.api.main import app
from fastapi.testclient import TestClient
import pymupdf,json
client=TestClient(app)
client.post('/api/v1/auth/signup',json={'email':'migration@example.invalid','password':'migration-test-password'}).raise_for_status()
pdf=pymupdf.open();p=pdf.new_page();p.insert_text((60,60),'Supplier: Migration Supplies\\nInvoice No: MIG-001\\nDate: 15-11-2026\\nSubtotal: 1000.00\\nTotal Tax: 180.00\\nGrand Total: 1180.00');content=pdf.tobytes();pdf.close()
response=client.post('/api/v1/documents',files={'file':('migration.pdf',content,'application/pdf')},headers={'Idempotency-Key':'05776fb0-daa8-44b3-987a-48e921457685'});response.raise_for_status();doc=client.get('/api/v1/documents').json()[0]
client.post('/api/v1/documents/'+doc['id']+'/approve',json={'version':doc['version']}).raise_for_status()
client.post('/api/v1/exports',json={'ids':[doc['id']],'format':'xlsx'}).raise_for_status()
purged=client.post('/api/v1/documents',files={'file':('purged.pdf',content,'application/pdf')}).json()['id']
client.delete('/api/v1/documents/'+purged).raise_for_status()
trashed=next(d for d in client.get('/api/v1/trash').json() if d['id']==purged)
client.post('/api/v1/documents/'+purged+'/purge',json={'version':trashed['version'],'confirmation':'DELETE'}).raise_for_status()
pending=client.post('/api/v1/documents',files={'file':('pending.pdf',content,'application/pdf')}).json()['id']
client.delete('/api/v1/documents/'+pending).raise_for_status()
trashed=next(d for d in client.get('/api/v1/trash').json() if d['id']==pending)
from unittest.mock import patch
from apps.api.object_store import ArtifactStore,StorageError
original_delete=ArtifactStore.delete
def interrupt(store,*args):
 original_delete(store,*args)
 raise StorageError('Interrupted after storage deletion')
with patch.object(ArtifactStore,'delete',autospec=True,side_effect=interrupt):
 assert client.post('/api/v1/documents/'+pending+'/purge',json={'version':trashed['version'],'confirmation':'DELETE'}).status_code==503
print(json.dumps({'document_id':doc['id'],'purged_id':purged,'pending_id':pending,'workspace_id':client.get('/api/v1/auth/me').json()['workspace_id']}))
client.close()
'''

def run():
    base=os.environ['TEST_POSTGRES_URL'];parsed=urlparse(base)
    if parsed.hostname not in ('127.0.0.1','localhost'):raise ValueError('Migration checks only use local disposable databases')
    name='docupilot_migration_'+uuid.uuid4().hex
    with psycopg.connect(base,autocommit=True) as admin:admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
    with tempfile.TemporaryDirectory() as temporary:
        root=Path(temporary);source=root/'sqlite';destination=root/'postgres-data'
        env={**os.environ,'DOCUPILOT_DATA_DIR':str(source),'DOCUPILOT_INLINE_JOBS':'1','OBJECT_STORAGE':'local'};env.pop('DATABASE_URL',None)
        result=subprocess.run([sys.executable,'-c',FIXTURE],env=env,check=True,capture_output=True,text=True)
        data=json.loads(result.stdout)
        before=hashlib.sha256((source/'accounts.db').read_bytes()).hexdigest()
        os.environ.update(DATABASE_URL=urlunparse(parsed._replace(path='/'+name)),DOCUPILOT_DATA_DIR=str(destination),OBJECT_STORAGE='local')
        from apps.api.migrate_postgres import migrate
        receipt=migrate(source,destination)
        assert hashlib.sha256((source/'accounts.db').read_bytes()).hexdigest()==before
        import sqlite3
        original=sqlite3.connect(source/'accounts.db')
        try:budgets=original.execute('SELECT bucket_key,window_start,hits,expires FROM auth_rate_limits ORDER BY bucket_key').fetchall()
        finally:original.close()
        with psycopg.connect(os.environ['DATABASE_URL']) as connection:
            assert connection.execute('SELECT bucket_key,window_start,hits,expires FROM accounts.auth_rate_limits ORDER BY bucket_key').fetchall()==budgets
        from apps.api.main import app
        from fastapi.testclient import TestClient
        client=TestClient(app)
        try:
            client.post('/api/v1/auth/login',json={'email':'migration@example.invalid','password':'migration-test-password'}).raise_for_status()
            doc=client.get('/api/v1/documents').json()[0];assert doc['id']==data['document_id'];assert doc['status']=='approved'
            assert client.get('/api/v1/documents/'+doc['id']+'/original').content==(source/'workspaces'/data['workspace_id']/doc['id']).read_bytes()
            replay=client.post('/api/v1/documents',files={'file':('migration.pdf',(source/'workspaces'/data['workspace_id']/doc['id']).read_bytes(),'application/pdf')},headers={'Idempotency-Key':'05776fb0-daa8-44b3-987a-48e921457685'});replay.raise_for_status()
            assert replay.json()['id']==doc['id']
            history=client.get('/api/v1/exports').json();assert history
            assert client.get('/api/v1/exports/'+history[0]['id']+'/download').content.startswith(b'PK')
            original=__import__('sqlite3').connect(source/'workspaces'/data['workspace_id']/'docupilot.db')
            try:fingerprints=original.execute('SELECT name,object_backend,sha256,size,created FROM artifact_integrity ORDER BY name').fetchall()
            finally:original.close()
            from apps.api.database import workspace_schema
            with psycopg.connect(os.environ['DATABASE_URL']) as connection:
                copied=connection.execute(sql.SQL('SELECT name,object_backend,sha256,size,created FROM {}.artifact_integrity ORDER BY name').format(sql.Identifier(workspace_schema(Path(data['workspace_id']))))).fetchall()
                assert copied==fingerprints and len(copied)==3
            assert len(client.get('/api/v1/documents').json())==1
            assert client.get('/api/v1/usage').json()['pages_uploaded']==3
            assert client.get('/api/v1/documents/'+data['purged_id']+'/original').status_code==404
            assert client.post('/api/v1/documents/'+data['purged_id']+'/restore').status_code==404
            pending=next(d for d in client.get('/api/v1/trash').json() if d['id']==data['pending_id'])
            assert pending['status']=='purging'
            assert client.post('/api/v1/documents/'+pending['id']+'/restore').status_code==409
            client.post('/api/v1/documents/'+pending['id']+'/purge',json={'version':pending['version'],'confirmation':'DELETE'}).raise_for_status()
            client.post('/api/v1/exports',json={'ids':[doc['id']]}).raise_for_status()
            try:migrate(source,root/'refuse-second-import')
            except ValueError:pass
            else:raise AssertionError('Migration must refuse a populated target')
        finally:client.close()
        return {'migration':receipt,'verified':['source database preserved','authentication budgets preserved','password login','approved invoice identity/state','original bytes','export history/download','trusted artifact fingerprints preserved without backfill or reassignment','purged tombstone and lifetime quota preserved','interrupted deletion remains non-restorable and can finish','post-migration audit sequence','nonempty target refusal']}

if __name__=='__main__':print(json.dumps(run(),indent=2))
