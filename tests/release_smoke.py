"""Exercise the built HTTP release on loopback with synthetic invoices only."""
import argparse
import io
import time
import uuid
from urllib.parse import urlparse
import httpx
import pymupdf

def wait_ready(base,seconds=60):
    deadline=time.monotonic()+seconds
    while True:
        try:
            response=httpx.get(base+'/api/v1/health/ready',timeout=3)
            if response.status_code==200:return
        except httpx.HTTPError:pass
        if time.monotonic()>deadline:raise RuntimeError('Release stack did not become ready within the bounded startup wait')
        time.sleep(.5)

def run(base):
    if urlparse(base).hostname not in ('127.0.0.1','localhost'):raise ValueError('Release smoke test is restricted to loopback')
    checks=[]
    wait_ready(base)
    with httpx.Client(base_url=base,timeout=15) as client:
        response=client.get('/api/v1/health/ready');response.raise_for_status();checks.append('readiness')
        response=client.get('/');response.raise_for_status();assert 'root' in response.text;checks.append('compiled React entry')
        email='release-'+uuid.uuid4().hex+'@example.invalid'
        response=client.post('/api/v1/auth/signup',json={'email':email,'password':uuid.uuid4().hex,'workspace':'Isolated release check'})
        response.raise_for_status();checks.append('signup and session')
        workspace=client.get('/api/v1/auth/me').json()['workspace_id']
        invitation=client.post('/api/v1/organization/invitations',json={'email':email,'role':'reviewer'});invitation.raise_for_status();invitation=invitation.json()
        pending=client.get('/api/v1/organization/invitations?limit=10&offset=0');pending.raise_for_status()
        assert pending.json()['workspace_id']==workspace and pending.json()['total']==1
        assert pending.json()['items'][0]['id']==invitation['id'] and invitation['token'] not in pending.text
        assert client.post('/api/v1/auth/accept-invitation',json={'token':invitation['id']}).status_code==400
        alternate=client.post('/api/v1/auth/workspaces',json={'name':'Invitation isolation','customer_type':'accounting'});alternate.raise_for_status()
        client.post('/api/v1/auth/switch',json={'workspace_id':alternate.json()['workspace_id']}).raise_for_status()
        assert client.get('/api/v1/organization/invitations').json()['items']==[]
        assert client.delete('/api/v1/organization/invitations/'+invitation['id']).status_code==404
        assert client.delete('/api/v1/organization/invitations/'+invitation['id'],headers={'X-Workspace-ID':workspace}).status_code==409
        client.post('/api/v1/auth/switch',json={'workspace_id':workspace}).raise_for_status()
        client.delete('/api/v1/organization/invitations/'+invitation['id'],headers={'X-Workspace-ID':workspace}).raise_for_status()
        assert client.post('/api/v1/auth/accept-invitation',json={'token':invitation['token']}).status_code==400
        assert client.get('/api/v1/organization/invitations').json()['items']==[]
        checks.append('pending invitation codes stay private, listing and revocation are scoped, and revoked codes cannot join')
        pdf=pymupdf.open();page=pdf.new_page()
        page.insert_text((60,60),'Supplier: Release Supplies\nInvoice No: RELEASE-001\nDate: 15-11-2026\nSubtotal: 1000.00\nTotal Tax: 180.00\nGrand Total: 1180.00')
        files=[('invoice.pdf',pdf.tobytes(),'application/pdf'),('scan.png',page.get_pixmap(matrix=pymupdf.Matrix(3,3)).tobytes('png'),'image/png')]
        pdf.close()
        ids=[];attempts=[]
        for filename,content,mime in files:
            key=str(uuid.uuid4());attempts.append(key)
            response=client.post('/api/v1/documents',files={'file':(filename,content,mime)},headers={'Idempotency-Key':key})
            response.raise_for_status();doc_id=response.json()['id'];deadline=time.monotonic()+45
            used=client.get('/api/v1/usage').json()['pages_uploaded']
            replay=client.post('/api/v1/documents',files={'file':(filename,content,mime)},headers={'Idempotency-Key':key});replay.raise_for_status()
            assert replay.json()['id']==doc_id and client.get('/api/v1/usage').json()['pages_uploaded']==used
            assert client.post('/api/v1/documents',files={'file':('changed-'+filename,content,mime)},headers={'Idempotency-Key':key}).status_code==409
            while True:
                documents=client.get('/api/v1/documents');documents.raise_for_status()
                doc=next(d for d in documents.json() if d['id']==doc_id)
                if doc['status'] not in ('queued','processing'):break
                if time.monotonic()>deadline:raise RuntimeError('Worker did not complete the release fixture')
                time.sleep(.5)
            assert doc['status']=='review_required',doc.get('error')
            assert doc['result']['fields']['invoice_total']['value']=='1180.00'
            evidence=doc['result']['fields']['invoice_total']['evidence'][0]
            assert evidence['source']==('native' if filename=='invoice.pdf' else 'ocr')
            assert len(evidence['display_bbox'])==4 and all(0<=value<=1 for value in evidence['display_bbox'])
            assert client.post('/api/v1/exports',json={'ids':[doc_id]}).status_code==400
            original=client.get(f'/api/v1/documents/{doc_id}/original');original.raise_for_status();assert original.content==content
            if filename=='invoice.pdf':
                review={'version':doc['version'],'fields':{'invoice_date':'31/02/2026'},'items':[{'description':'Release supplies','quantity':'2','unit_price':'500'}],'approve':True}
                preview=client.post(f'/api/v1/documents/{doc_id}/review/validate',json=review);preview.raise_for_status()
                assert preview.json()['review_checks']['error_count']==1
                unchanged=next(item for item in client.get('/api/v1/documents').json() if item['id']==doc_id)
                assert unchanged['version']==doc['version'] and unchanged['result']['fields']['invoice_date']==doc['result']['fields']['invoice_date']
                rejected=client.patch(f'/api/v1/documents/{doc_id}/review',json=review)
                assert rejected.status_code==400 and rejected.json()['detail']['review_checks']['error_count']==1
                review['fields']['invoice_date']='15/11/2026'
                corrected=client.post(f'/api/v1/documents/{doc_id}/review/validate',json=review);corrected.raise_for_status()
                assert corrected.json()['review_checks']['error_count']==0
                response=client.patch(f'/api/v1/documents/{doc_id}/review',json=review);response.raise_for_status()
                saved=response.json();assert saved['status']=='approved' and saved['version']==doc['version']+1
                assert saved['result']['line_items'][0]['quantity']=='2' and saved['result']['review_checks']['error_count']==0
                checks.append('atomic field/line-item review rejects an invalid date and approves the corrected draft')
                checks.append('live draft validation preserves stored fields/version and agrees with approval checks')
            else:
                response=client.post(f'/api/v1/documents/{doc_id}/approve',json={'version':doc['version']});response.raise_for_status()
            ids.append(doc_id)
            checks.append(filename+' upload, worker extraction, preview and approval')
        checks.append('native and OCR extraction retain normalized original-source regions')
        handoff=client.post('/api/v1/exports',json={'ids':ids,'format':'zip'});handoff.raise_for_status()
        import zipfile,hashlib,json
        with zipfile.ZipFile(io.BytesIO(handoff.content)) as archive:
            report=json.loads(archive.read('review-report.json'));manifest=json.loads(archive.read('manifest.json'))
            assert report['invoice_count']==2 and len(report['invoices'])==2
            for item in manifest['files']:
                data=archive.read(item['path']);assert len(data)==item['bytes'] and hashlib.sha256(data).hexdigest()==item['sha256']
            for item in report['invoices']:assert item['status']=='approved' and item['source_integrity']=='database-verified' and item['approved_at']
        saved=client.get('/api/v1/exports/'+handoff.headers['X-Export-ID']+'/download');saved.raise_for_status();assert saved.content==handoff.content
        listed=client.get('/api/v1/exports/page?format=zip');listed.raise_for_status();assert any(item['id']==handoff.headers['X-Export-ID'] for item in listed.json()['items'])
        checks.append('reviewed handoff ZIP preserves approved source files, current checks and file hashes and supports saved download')
        doc=next(d for d in client.get('/api/v1/documents').json() if d['id']==ids[0])
        draft={'version':doc['version'],'fields':{'gstin':'27AAPFU0939F1ZO'},'items':doc['result']['line_items'],'approve':True}
        rejected=client.patch(f'/api/v1/documents/{doc["id"]}/review',json=draft)
        assert rejected.status_code==400
        assert any(c['code']=='gstin' and c['status']=='error' for c in rejected.json()['detail']['review_checks']['items'])
        unchanged=next(d for d in client.get('/api/v1/documents').json() if d['id']==doc['id'])
        assert unchanged['version']==doc['version'] and unchanged['result']['fields']['gstin']['value']==doc['result']['fields']['gstin']['value']
        draft['fields']['gstin']='27AAPFU0939F1ZV'
        corrected=client.patch(f'/api/v1/documents/{doc["id"]}/review',json=draft);corrected.raise_for_status()
        assert next(c for c in corrected.json()['result']['review_checks']['items'] if c['code']=='gstin')['status']=='pass'
        checks.append('GSTIN checksum rejection preserves saved data and corrected review approves')
        export=client.post('/api/v1/exports',json={'ids':ids,'format':'xlsx'});export.raise_for_status();assert export.content.startswith(b'PK');checks.append('approved-only XLSX export')
        history=client.get('/api/v1/exports');history.raise_for_status();assert client.get('/api/v1/exports/'+history.json()[0]['id']+'/download').content==export.content;checks.append('export history and download')
        export_id=export.headers['X-Export-ID']
        library=client.get('/api/v1/exports/page',params={'format':'xlsx','q':export_id[:12],'limit':1}).json()
        assert library['total']==1 and library['items'][0]['id']==export_id
        assert library['workspace_id']==client.get('/api/v1/auth/me').json()['workspace_id']
        assert client.get('/api/v1/exports/page',params={'q':'%'}).json()['total']==0
        older=client.get('/api/v1/exports/page',params={'offset':1}).json()['items']
        assert len(older)==1 and older[0]['id']==handoff.headers['X-Export-ID'] and older[0]['format']=='zip'
        checks.append('paginated export library, literal search and workspace scope')
        with httpx.Client(base_url=base) as anonymous:
            assert anonymous.get(f'/api/v1/documents/{ids[0]}/original').status_code==401
        checks.append('original access requires session')
        usage_before=client.get('/api/v1/usage').json()['pages_uploaded']
        client.delete(f'/api/v1/documents/{ids[0]}').raise_for_status()
        trashed=next(d for d in client.get('/api/v1/trash').json() if d['id']==ids[0])
        client.post(f'/api/v1/documents/{ids[0]}/purge',json={'version':trashed['version'],'confirmation':'DELETE'}).raise_for_status()
        assert client.get(f'/api/v1/documents/{ids[0]}/original').status_code==404
        assert client.post(f'/api/v1/documents/{ids[0]}/restore').status_code==404
        assert client.get('/api/v1/usage').json()['pages_uploaded']==usage_before
        assert client.get('/api/v1/exports/'+history.json()[0]['id']+'/download').content==export.content
        checks.append('permanent deletion prevents restore and preserves usage and existing exports')
        assert client.post('/api/v1/documents',files={'file':files[0]},headers={'Idempotency-Key':attempts[0]}).status_code==409
        assert client.get('/api/v1/usage').json()['pages_uploaded']==usage_before
        checks.append('upload receipts replay without extra usage, reject changed payloads and cannot revive purged uploads')
        table=pymupdf.open();page=table.new_page(width=600,height=800)
        page.insert_text((50,45),'Supplier: Table Supplies\nInvoice No: TABLE-RELEASE\nDate: 15-11-2026',fontsize=12)
        columns=[(50,'Description'),(300,'Qty'),(380,'Unit price'),(500,'Amount')]
        for x,label in columns:page.insert_text((x,160),label,fontsize=11)
        for index,values in enumerate([('Paper bundles','2','250.00','500.00'),('Printer cartridges','1','500.00','500.00')]):
            for (x,_),value in zip(columns,values):page.insert_text((x,190+index*28),value,fontsize=11)
        page.insert_text((50,300),'Subtotal: 1000.00\nTotal Tax: 180.00\nGrand Total: 1180.00',fontsize=12)
        response=client.post('/api/v1/documents',files={'file':('table.pdf',table.tobytes(),'application/pdf')});table.close();response.raise_for_status();table_id=response.json()['id'];deadline=time.monotonic()+45
        while True:
            document=next(d for d in client.get('/api/v1/documents').json() if d['id']==table_id)
            if document['status'] not in ('queued','processing'):break
            if time.monotonic()>deadline:raise RuntimeError('Table fixture did not complete')
            time.sleep(.5)
        assert document['result']['line_item_extraction']['status']=='extracted'
        rows=document['result']['line_items'];assert len(rows)==2
        source=rows[0]['source_id'];rows[0]['description']='Reviewed paper bundles'
        saved=client.patch(f'/api/v1/documents/{table_id}/review',json={'version':document['version'],'fields':{},'items':rows,'approve':True});saved.raise_for_status()
        assert saved.json()['result']['line_items'][0]['source_id']==source
        import csv,json
        data=client.post('/api/v1/exports',json={'ids':[table_id],'format':'csv'});data.raise_for_status()
        decoded=json.loads(next(csv.DictReader(io.StringIO(data.content.decode('utf-8-sig'))))['line_items'])
        assert decoded[0]['description']=='Reviewed paper bundles' and 'source_id' not in decoded[0]
        from openpyxl import load_workbook
        data=client.post('/api/v1/exports',json={'ids':[table_id],'format':'xlsx'});data.raise_for_status()
        workbook=load_workbook(io.BytesIO(data.content));assert workbook['Line items'].max_row==3 and workbook['Line items']['G2'].value=='500.00';workbook.close()
        checks.append('table rows retain original sources through review and export to CSV/XLSX')
        # A separate upload can contain the same invoice identity. It remains a
        # separate document; comparison does not merge or mutate either record.
        duplicate=client.post('/api/v1/documents',files={'file':('duplicate-invoice.pdf',files[0][1],'application/pdf')});duplicate.raise_for_status();duplicate_id=duplicate.json()['id']
        deadline=time.monotonic()+45
        while True:
            current=next(item for item in client.get('/api/v1/documents').json() if item['id']==duplicate_id)
            if current['status'] not in ('queued','processing'):break
            if time.monotonic()>deadline:raise RuntimeError('Duplicate fixture did not process')
            time.sleep(.5)
        assert current['status']=='review_required'
        # The native RELEASE-001 record was purged above. First compare against
        # the scanned record using its reviewed supplier spelling.
        existing=next(item for item in client.get('/api/v1/documents').json() if item['id']==ids[1])
        identity={key:existing['result']['fields'][key]['value'] for key in ('supplier_name','invoice_number','gstin')}
        report=client.post(f'/api/v1/documents/{duplicate_id}/duplicates/check',json={'version':current['version'],'fields':identity});report.raise_for_status()
        assert ids[1] in [candidate['id'] for candidate in report.json()['candidates']]
        assert ids[0] not in [candidate['id'] for candidate in report.json()['candidates']]
        assert all('line_items' not in candidate for candidate in report.json()['candidates'])
        unchanged=next(item for item in client.get('/api/v1/documents').json() if item['id']==duplicate_id)
        assert unchanged['version']==current['version'] and unchanged['result']['fields']==current['result']['fields']
        changed=client.post(f'/api/v1/documents/{duplicate_id}/duplicates/check',json={'version':current['version'],'fields':{'invoice_number':'UNSAVED-NO-MATCH-882'}});changed.raise_for_status();assert changed.json()['candidates']==[]
        checks.append('duplicate identity candidates use draft values without saving and exclude purged originals')
    return {'passed':len(checks),'checks':checks}

if __name__=='__main__':
    import json
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--base',default='http://127.0.0.1:18080');args=parser.parse_args()
    print(json.dumps(run(args.base),indent=2))
