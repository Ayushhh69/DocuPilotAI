"""Opt-in integration test against a private, disposable local S3 bucket."""
import os
import tempfile
import uuid
import sys
import hashlib
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from unittest.mock import patch
from urllib.parse import urlparse
import httpx
import pymupdf

def run():
    endpoint=os.environ.get('S3_ENDPOINT_URL','')
    if urlparse(endpoint).hostname not in ('127.0.0.1','localhost'):raise ValueError('This integration test is restricted to a local object store')
    with tempfile.TemporaryDirectory() as temporary:
        root=Path(temporary)/'data'
        os.environ.update(DOCUPILOT_DATA_DIR=str(root),OBJECT_STORAGE='s3',DOCUPILOT_INLINE_JOBS='0')
        from apps.api.main import app
        from apps.api.object_store import ArtifactStore,StorageError
        from apps.api.worker import run_one
        from apps.api.backup import create
        from fastapi.testclient import TestClient
        bucket=os.environ['S3_BUCKET']
        checks=[]
        with TestClient(app) as account:
            account.post('/api/v1/auth/signup',json={'email':'s3-'+uuid.uuid4().hex+'@example.invalid','password':uuid.uuid4().hex}).raise_for_status()
            workspace=account.get('/api/v1/auth/me').json()['workspace_id'];directory=root/'workspaces'/workspace
            store=ArtifactStore(directory)
            pdf=pymupdf.open();page=pdf.new_page();page.insert_text((60,60),'Supplier: Remote Supplies\nInvoice No: S3-1001\nDate: 15-11-2026\nSubtotal: 1000.00\nTotal Tax: 180.00\nGrand Total: 1180.00');content=pdf.tobytes();pdf.close()
            uploaded=account.post('/api/v1/documents',files={'file':('remote.pdf',content,'application/pdf')});uploaded.raise_for_status();doc_id=uploaded.json()['id']
            assert uploaded.json()['object_backend']=='s3';assert not (directory/doc_id).exists();checks.append('S3 original without local copy')
            assert run_one(directory)
            doc=next(d for d in account.get('/api/v1/documents').json() if d['id']==doc_id)
            assert doc['status']=='review_required',doc.get('error');assert doc['result']['fields']['invoice_total']['value']=='1180.00';checks.append('separate worker reads S3 original')
            assert account.get(f'/api/v1/documents/{doc_id}/original').content==content;checks.append('authorized proxy preview')
            response=account.post(f'/api/v1/documents/{doc_id}/approve',json={'version':doc['version']});response.raise_for_status()
            exported=account.post('/api/v1/exports',json={'ids':[doc_id],'format':'xlsx'});exported.raise_for_status();assert exported.content.startswith(b'PK')
            history=account.get('/api/v1/exports').json();assert account.get('/api/v1/exports/'+history[0]['id']+'/download').content==exported.content;checks.append('S3 export and repeat download')
            anonymous=httpx.get(endpoint+'/'+bucket+'/'+store.key(doc_id));assert anonymous.status_code in (401,403);checks.append('anonymous object access denied')
            other=TestClient(app)
            try:
                other.post('/api/v1/auth/signup',json={'email':'other-'+uuid.uuid4().hex+'@example.invalid','password':uuid.uuid4().hex}).raise_for_status()
                assert other.get(f'/api/v1/documents/{doc_id}/original').status_code==404
                assert other.get('/api/v1/exports/'+history[0]['id']+'/download').status_code==404
            finally:other.close()
            checks.append('cross-tenant original and export denied')
            before=account.get('/api/v1/usage').json()['pages_uploaded']
            with patch.object(ArtifactStore,'put',side_effect=StorageError('Storage temporarily unavailable')):
                assert account.post('/api/v1/documents',files={'file':('unavailable.pdf',content,'application/pdf')}).status_code==503
            assert account.get('/api/v1/usage').json()['pages_uploaded']==before;checks.append('storage failure rolls back document and quota')
            store.client().put_object(Bucket=bucket,Key=store.key(doc_id),Body=b'changed',Metadata={'sha256':'invalid'})
            assert account.get(f'/api/v1/documents/{doc_id}/original').status_code==503;checks.append('remote checksum mismatch rejected')
            changed=b'changed with matching remote metadata'
            store.client().put_object(Bucket=bucket,Key=store.key(doc_id),Body=changed,Metadata={'sha256':hashlib.sha256(changed).hexdigest()})
            rejected=account.get(f'/api/v1/documents/{doc_id}/original')
            assert rejected.status_code==503 and 'integrity check' in rejected.json()['detail']
            store.put(doc_id,content,'application/pdf')
            assert account.get(f'/api/v1/documents/{doc_id}/original').content==content
            checks.append('database fingerprint rejects changed remote bytes even with matching replacement object metadata')
            try:create(root,Path(temporary)/'snapshot')
            except ValueError:checks.append('local snapshot rejects incomplete remote backup')
            else:raise AssertionError('Remote artifacts must not be omitted silently')
        from apps.api.storage_audit import audit_workspace
        report=audit_workspace(root,workspace)
        assert report['complete'] and report['healthy'] and report['counts']=={'verified':2},report
        assert report['inventories']==['local','s3'] and not report['deletion_authorized']
        checks.append('read-only local/S3 inventory verifies original and export against trusted fingerprints')
        return {'passed':len(checks),'checks':checks}

if __name__=='__main__':
    import json
    print(json.dumps(run(),indent=2))
