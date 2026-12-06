import importlib
import os
import tempfile
import unittest

import pymupdf as fitz
from fastapi.testclient import TestClient

class WorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        os.environ['DOCUPILOT_DATA_DIR'] = cls.temp.name
        os.environ['DOCUPILOT_INLINE_JOBS']='1'
        cls.api = importlib.import_module('apps.api.main')
        cls.client = TestClient(cls.api.app)
        cls.client.post('/api/v1/auth/signup',json={'email':'test@example.com','password':'test-password-123','workspace':'Test workspace'})

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        cls.temp.cleanup()

    def fixture(self):
        pdf = fitz.open()
        page = pdf.new_page()
        page.insert_text((60,60), 'Supplier: Acme Supplies\nInvoice No: INV-1029\nDate: 15-11-2026\nSubtotal: 1000.00\nTotal Tax: 180.00\nGrand Total: 1180.00')
        content = pdf.tobytes()
        pdf.close()
        return content

    def table_fixture(self,image=False,subtotal='1000.00'):
        pdf=fitz.open();page=pdf.new_page(width=600,height=800)
        page.insert_text((50,45),'Supplier: Table Supplies\nInvoice No: TABLE-100\nDate: 15-11-2026',fontsize=12)
        columns=[(50,'Description'),(300,'Qty'),(380,'Unit price'),(500,'Amount')]
        for x,label in columns:page.insert_text((x,160),label,fontsize=11)
        for index,row in enumerate([('Paper bundles','2','250.00','500.00'),('Printer cartridges','1','500.00','500.00')]):
            for (x,_),value in zip(columns,row):page.insert_text((x,190+index*28),value,fontsize=11)
        page.insert_text((50,300),f'Subtotal: {subtotal}\nTotal Tax: 180.00\nGrand Total: 1180.00',fontsize=12)
        content=page.get_pixmap(matrix=fitz.Matrix(3,3)).tobytes('png') if image else pdf.tobytes();pdf.close();return content

    def test_detected_rows_keep_sources_through_review_and_export(self):
        import csv,io,json
        from openpyxl import load_workbook
        response=self.client.post('/api/v1/documents',files={'file':('table.pdf',self.table_fixture(),'application/pdf')});response.raise_for_status();identifier=response.json()['id']
        doc=next(row for row in self.client.get('/api/v1/documents').json() if row['id']==identifier)
        self.assertEqual(doc['result']['line_item_extraction']['status'],'extracted',doc)
        self.assertEqual(len(doc['result']['line_items']),2)
        self.assertEqual(doc['result']['review_checks']['error_count'],0)
        original_id=doc['result']['line_items'][0]['source_id']
        items=doc['result']['line_items'];items[0]['description']='=HYPERLINK("https://example.invalid")'
        saved=self.client.patch(f'/api/v1/documents/{identifier}/review',json={'version':doc['version'],'fields':{},'items':items,'approve':True})
        self.assertEqual(saved.status_code,200,saved.text)
        self.assertEqual(saved.json()['result']['line_items'][0]['source_id'],original_id)
        self.assertEqual(saved.json()['result']['line_item_extraction']['rows'][0]['description'],'Paper bundles')
        exported=self.client.post('/api/v1/exports',json={'ids':[identifier],'format':'csv'});exported.raise_for_status()
        row=next(csv.DictReader(io.StringIO(exported.content.decode('utf-8-sig'))));values=json.loads(row['line_items'])
        self.assertEqual(values[0]['description'],items[0]['description']);self.assertEqual(values[0]['line_total'],'500.00');self.assertNotIn('source_id',values[0])
        workbook=load_workbook(io.BytesIO(self.client.post('/api/v1/exports',json={'ids':[identifier],'format':'xlsx'}).content))
        self.assertEqual(workbook['Line items']['D2'].value,"'"+items[0]['description']);self.assertEqual(workbook['Line items']['D2'].data_type,'s')
        self.assertEqual(workbook['Line items']['G2'].value,'500.00');self.assertEqual(workbook['Line items'].max_row,3)
        workbook.close()

    def test_manual_upload_can_be_reviewed_and_exported_without_a_worker(self):
        from unittest.mock import patch

        content = self.fixture()
        with patch.dict(os.environ, {'DOCUPILOT_MANUAL_REVIEW': '1'}), patch.object(self.api.jobs, 'enqueue') as enqueue:
            upload = self.client.post('/api/v1/documents', files={'file': ('manual.pdf', content, 'application/pdf')})
            upload.raise_for_status()
            doc = upload.json()
            enqueue.assert_not_called()
        self.assertEqual(doc['status'], 'review_required')
        self.assertTrue(doc['result']['manual_entry'])
        self.assertFalse(any(field['value'] for field in doc['result']['fields'].values()))
        self.assertEqual(self.client.get(f"/api/v1/documents/{doc['id']}/original").content, content)
        saved = self.client.patch(f"/api/v1/documents/{doc['id']}/review", json={
            'version': doc['version'], 'items': [], 'approve': True,
            'fields': {'supplier_name': 'Manual supplier', 'invoice_number': 'M-123',
                       'invoice_date': '2026-11-28', 'invoice_total': '15.00'},
        })
        saved.raise_for_status()
        self.assertEqual(saved.json()['status'], 'approved')
        exported = self.client.post('/api/v1/exports', json={'ids': [doc['id']], 'format': 'csv'})
        exported.raise_for_status()
        self.assertIn(b'Manual supplier', exported.content)

    def test_storage_reports_original_and_saved_review_only_in_own_workspace(self):
        from hashlib import sha256

        content = self.fixture()
        upload = self.client.post('/api/v1/documents', files={'file': ('storage.pdf', content, 'application/pdf')})
        upload.raise_for_status()
        doc_id = upload.json()['id']
        path = f'/api/v1/documents/{doc_id}/storage'
        initial = self.client.get(path).json()
        self.assertEqual(initial['database'], 'SQLite')
        self.assertEqual(initial['original']['sha256'], sha256(content).hexdigest())
        self.assertEqual(initial['original']['size'], len(content))
        self.assertEqual(initial['revisions']['count'], 0)
        self.assertEqual(initial['record']['result']['fields']['supplier_name']['value'], 'Acme Supplies')
        payload = {'version': initial['record']['version'], 'fields': {'invoice_number': ''}, 'items': [], 'approve': True}
        self.assertEqual(self.client.patch(f'/api/v1/documents/{doc_id}/review', json=payload).status_code, 400)
        payload['receipt_without_number'] = True
        preview = self.client.post(f'/api/v1/documents/{doc_id}/review/validate', json=payload)
        self.assertEqual(preview.json()['review_checks']['error_count'], 0)
        saved = self.client.patch(f'/api/v1/documents/{doc_id}/review', json={
            **payload, 'fields': {'supplier_name': 'Reviewed supplier', 'invoice_number': ''},
        })
        self.assertEqual(saved.status_code, 200, saved.text)
        current = self.client.get(path).json()
        self.assertEqual(current['record']['status'], 'approved')
        self.assertEqual(current['record']['result']['fields']['supplier_name']['value'], 'Reviewed supplier')
        self.assertTrue(current['record']['result']['receipt_without_number'])
        self.assertGreater(current['record']['version'], initial['record']['version'])
        self.assertEqual(current['revisions']['count'], 1)
        self.assertEqual(initial['original'], current['original'])
        history = f'/api/v1/documents/{doc_id}/revisions/summary'
        revision = self.client.get(history).json()['items'][0]
        self.assertIn({'key': 'supplier_name', 'before': 'Acme Supplies', 'after': 'Reviewed supplier'}, revision['fields'])
        self.assertTrue(revision['receipt_confirmation'])
        oldest = revision['id']
        for index in range(10):
            saved = self.client.patch(f'/api/v1/documents/{doc_id}/review', json={
                'version': current['record']['version'] + index,
                'fields': {'supplier_name': f'Reviewed supplier {index}'},
                'items': [],
            })
            self.assertEqual(saved.status_code, 200, saved.text)
        page = self.client.get(history).json()
        self.assertEqual(len(page['items']), 10)
        older = self.client.get(history, params={'before': page['next_before']}).json()
        self.assertEqual([item['id'] for item in older['items']], [oldest])
        self.assertIsNone(older['next_before'])
        with TestClient(self.api.app) as other:
            other.post('/api/v1/auth/signup', json={'email': 'other-storage@example.com', 'password': 'test-password-123'}).raise_for_status()
            self.assertEqual(other.get(path).status_code, 404)
            self.assertEqual(other.get(history).status_code, 404)

    def test_row_sources_cannot_be_forged_or_duplicated(self):
        response=self.client.post('/api/v1/documents',files={'file':('sources.pdf',self.table_fixture(),'application/pdf')});response.raise_for_status();identifier=response.json()['id']
        doc=next(row for row in self.client.get('/api/v1/documents').json() if row['id']==identifier)
        row=doc['result']['line_items'][0]
        for items in ([{**row,'source_id':'f'*24}],[row,row]):
            payload={'version':doc['version'],'fields':{},'items':items,'approve':True}
            self.assertEqual(self.client.patch(f'/api/v1/documents/{identifier}/review',json=payload).status_code,400)
            self.assertEqual(self.client.post(f'/api/v1/documents/{identifier}/review/validate',json=payload).status_code,400)
        current=next(row for row in self.client.get('/api/v1/documents').json() if row['id']==identifier)
        self.assertEqual(current['version'],doc['version'])

    def test_ocr_tables_and_unreconciled_suggestions_are_honest(self):
        response=self.client.post('/api/v1/documents',files={'file':('scan-table.png',self.table_fixture(image=True),'image/png')});response.raise_for_status();identifier=response.json()['id']
        doc=next(row for row in self.client.get('/api/v1/documents').json() if row['id']==identifier)
        detection=doc['result']['line_item_extraction'];self.assertEqual(len(detection['rows']),2,detection)
        if detection['status']=='extracted':
            self.assertEqual(len(doc['result']['line_items']),2);self.assertEqual(detection['rows'][1]['quantity'],'1')
        else:
            self.assertEqual(detection['status'],'suggestions');self.assertEqual(doc['result']['line_items'],[])
            self.assertTrue(any(row.get('needs_review') for row in detection['rows']))
        self.assertEqual(detection['rows'][0]['evidence'][0]['source'],'ocr')
        response=self.client.post('/api/v1/documents',files={'file':('partial.pdf',self.table_fixture(subtotal='1200.00'),'application/pdf')});response.raise_for_status()
        partial=next(row for row in self.client.get('/api/v1/documents').json() if row['id']==response.json()['id'])
        self.assertEqual(partial['result']['line_items'],[]);self.assertEqual(partial['result']['line_item_extraction']['status'],'suggestions')

    def test_export_refuses_legacy_approval_with_invalid_rows(self):
        import sqlite3,json
        doc=self.upload();workspace=self.client.get('/api/v1/auth/me').json()['workspace_id'];conn=sqlite3.connect(self.api.ROOT/'workspaces'/workspace/'docupilot.db')
        try:
            result=doc['result'];result['line_items']=[{'description':'Broken legacy row','quantity':'NaN','unit_price':'10'}]
            conn.execute("UPDATE documents SET result=?,status='approved' WHERE id=?",(json.dumps(result),doc['id']));conn.commit()
        finally:conn.close()
        self.assertEqual(self.client.post('/api/v1/exports',json={'ids':[doc['id']]}).status_code,400)

    def test_oversized_export_does_not_create_history(self):
        from unittest.mock import patch
        doc=self.upload();self.client.post(f"/api/v1/documents/{doc['id']}/approve",json={'version':doc['version']}).raise_for_status()
        before=len(self.client.get('/api/v1/exports').json())
        with patch.object(self.api,'EXPORT_BYTE_LIMIT',32):
            response=self.client.post('/api/v1/exports',json={'ids':[doc['id']]})
        self.assertEqual(response.status_code,400);self.assertEqual(len(self.client.get('/api/v1/exports').json()),before)

    def test_amount_extraction_preserves_precision_and_rejects_partial_numbers(self):
        for subtotal,total,expected in [('1000.1234','1180.1234','1180.1234'),('1000','1180','1180'),('1000.12345','1180.12345',''),('1000','-1180.00',''),('1000','1,18.00','')]:
            with self.subTest(total=total):
                pdf=fitz.open();page=pdf.new_page();page.insert_text((50,50),f'Supplier: Precision Supplies\nInvoice No: PREC-001\nDate: 15-11-2026\nSubtotal: USD {subtotal}\nTotal Tax: USD 180\nGrand Total: USD {total}')
                content=pdf.tobytes();pdf.close();response=self.client.post('/api/v1/documents',files={'file':('precision.pdf',content,'application/pdf')});response.raise_for_status()
                doc=next(row for row in self.client.get('/api/v1/documents').json() if row['id']==response.json()['id'])
                self.assertEqual(doc['result']['fields']['invoice_total']['value'],expected)
                self.assertEqual(doc['result']['currency'],'USD')

    def test_live_draft_checks_do_not_mutate_invoice_or_audit(self):
        import sqlite3
        doc=self.upload();workspace=self.client.get('/api/v1/auth/me').json()['workspace_id']
        conn=sqlite3.connect(self.api.ROOT/'workspaces'/workspace/'docupilot.db')
        try:
            before=conn.execute('SELECT * FROM documents WHERE id=?',(doc['id'],)).fetchone()
            audit=conn.execute('SELECT COUNT(*) FROM audit WHERE document_id=?',(doc['id'],)).fetchone()[0]
            revisions=conn.execute('SELECT COUNT(*) FROM revisions WHERE document_id=?',(doc['id'],)).fetchone()[0]
            payload={'version':doc['version'],'fields':{'supplier_name':'Unsaved supplier','invoice_date':'31/02/2026'},'items':[{'description':'Paper','quantity':'2','unit_price':''}]}
            response=self.client.post(f"/api/v1/documents/{doc['id']}/review/validate",json=payload)
            self.assertEqual(response.status_code,200,response.text);draft=response.json()
            self.assertEqual(draft['workspace_id'],workspace);self.assertEqual(draft['document_id'],doc['id']);self.assertEqual(draft['version'],doc['version'])
            self.assertEqual(draft['review_checks']['error_count'],2)
            self.assertIn('line_items.0.unit_price',next(check for check in draft['review_checks']['items'] if check['code']=='item_format')['fields'])
            self.assertEqual(conn.execute('SELECT * FROM documents WHERE id=?',(doc['id'],)).fetchone(),before)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM audit WHERE document_id=?',(doc['id'],)).fetchone()[0],audit)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM revisions WHERE document_id=?',(doc['id'],)).fetchone()[0],revisions)
            payload['fields']['invoice_date']='15/11/2026';payload['items'][0]['unit_price']='500'
            good=self.client.post(f"/api/v1/documents/{doc['id']}/review/validate",json=payload).json()
            self.assertEqual(good['review_checks']['error_count'],0)
            saved=self.client.patch(f"/api/v1/documents/{doc['id']}/review",json={**payload,'approve':True})
            self.assertEqual(saved.status_code,200,saved.text);self.assertEqual(saved.json()['result']['review_checks'],good['review_checks'])
        finally:conn.close()

    def test_live_draft_checks_reject_stale_unready_and_unknown_documents(self):
        doc=self.upload();path=f"/api/v1/documents/{doc['id']}/review/validate"
        payload={'version':doc['version']-1,'fields':{},'items':[]}
        self.assertEqual(self.client.post(path,json=payload).status_code,409)
        payload['version']=doc['version'];payload['fields']={'unknown_field':'not allowed'}
        self.assertEqual(self.client.post(path,json=payload).status_code,400)
        self.assertEqual(self.client.post('/api/v1/documents/unknown/review/validate',json={**payload,'fields':{}}).status_code,404)
        self.client.delete('/api/v1/documents/'+doc['id']).raise_for_status()
        payload['version']=next(item['version'] for item in self.client.get('/api/v1/trash').json() if item['id']==doc['id'])
        self.assertEqual(self.client.post(path,json={**payload,'fields':{}}).status_code,400)

    def test_live_draft_checks_remain_read_only_for_viewers(self):
        import sqlite3
        doc=self.upload();user=self.client.get('/api/v1/auth/me').json();conn=sqlite3.connect(self.api.ROOT/'accounts.db')
        try:
            conn.execute("UPDATE memberships SET role='viewer' WHERE user_id=? AND workspace_id=?",(user['id'],user['workspace_id']));conn.commit()
            response=self.client.post(f"/api/v1/documents/{doc['id']}/review/validate",json={'version':doc['version'],'fields':{},'items':[]})
            self.assertEqual(response.status_code,403)
        finally:
            conn.execute('UPDATE memberships SET role=? WHERE user_id=? AND workspace_id=?',(user['role'],user['id'],user['workspace_id']));conn.commit();conn.close()

    def handoff_invoice(self):
        content=self.table_fixture()
        uploaded=self.client.post('/api/v1/documents',files={'file':('client invoice.pdf',content,'application/pdf')});uploaded.raise_for_status()
        doc=next(item for item in self.client.get('/api/v1/documents').json() if item['id']==uploaded.json()['id'])
        approved=self.client.post('/api/v1/documents/'+doc['id']+'/approve',json={'version':doc['version']});approved.raise_for_status()
        return approved.json(),content

    def test_reviewed_handoff_pack_keeps_originals_reviewed_rows_and_verifiable_manifest_together(self):
        import csv,hashlib,io,json,zipfile
        doc,content=self.handoff_invoice()
        response=self.client.post('/api/v1/exports',json={'ids':[doc['id'],doc['id']],'format':'zip'});response.raise_for_status()
        self.assertEqual(response.headers['content-type'],'application/zip')
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            manifest=json.loads(archive.read('manifest.json'))
            self.assertEqual({item['path'] for item in manifest['files']},set(archive.namelist())-{'manifest.json'})
            for item in manifest['files']:
                payload=archive.read(item['path']);self.assertEqual(len(payload),item['bytes']);self.assertEqual(hashlib.sha256(payload).hexdigest(),item['sha256'])
            report=json.loads(archive.read('review-report.json'));self.assertEqual(report['invoice_count'],1)
            invoice=report['invoices'][0];self.assertEqual(invoice['source_integrity'],'database-verified')
            self.assertEqual(invoice['record_version'],doc['version']);self.assertEqual(invoice['status'],'approved');self.assertTrue(invoice['approved_at'])
            self.assertEqual(archive.read(invoice['original_path']),content);self.assertEqual(len(invoice['line_items']),2)
            self.assertEqual(invoice['review_checks']['error_count'],0)
            csv_rows=list(csv.DictReader(io.StringIO(archive.read('reviewed-invoices.csv').decode('utf-8-sig'))))
            self.assertEqual(len(csv_rows),1);self.assertEqual(csv_rows[0]['invoice_number'],doc['result']['fields']['invoice_number']['value'])
        identifier=response.headers['X-Export-ID']
        self.assertEqual(self.client.get('/api/v1/exports/'+identifier+'/download').content,response.content)
        library=self.client.get('/api/v1/exports/page?format=zip').json()
        self.assertTrue(any(item['id']==identifier and item['format']=='zip' for item in library['items']))

    def test_handoff_integrity_failure_does_not_create_export_history_or_fingerprint(self):
        import sqlite3
        doc,content=self.handoff_invoice();workspace=self.client.get('/api/v1/auth/me').json()['workspace_id'];path=self.api.ROOT/'workspaces'/workspace
        connection=sqlite3.connect(path/'docupilot.db')
        try:
            before=connection.execute('SELECT COUNT(*) FROM exports').fetchone()[0]
            (path/doc['id']).write_bytes(bytes([content[0]^1])+content[1:])
            response=self.client.post('/api/v1/exports',json={'ids':[doc['id']],'format':'zip'})
            self.assertEqual(response.status_code,503);self.assertEqual(connection.execute('SELECT COUNT(*) FROM exports').fetchone()[0],before)
        finally:(path/doc['id']).write_bytes(content);connection.close()

    def test_handoff_rechecks_approval_and_version_after_reading_sources_without_a_writer_lock(self):
        from unittest.mock import patch
        doc,_=self.handoff_invoice();before=len(self.client.get('/api/v1/exports').json());original=self.api.build_handoff
        def concurrent_change(*args,**kwargs):
            content=original(*args,**kwargs)
            edited=self.client.patch('/api/v1/documents/'+doc['id']+'/fields',json={'version':doc['version'],'fields':{'supplier_name':'Changed during export'}})
            self.assertEqual(edited.status_code,200,edited.text)
            return content
        with patch.object(self.api,'build_handoff',side_effect=concurrent_change):
            response=self.client.post('/api/v1/exports',json={'ids':[doc['id']],'format':'zip'})
        self.assertEqual(response.status_code,409);self.assertEqual(len(self.client.get('/api/v1/exports').json()),before)

    def test_handoff_legacy_label_does_not_fabricate_a_database_integrity_baseline(self):
        import hashlib,io,json,sqlite3,zipfile
        doc,content=self.handoff_invoice();workspace=self.client.get('/api/v1/auth/me').json()['workspace_id'];connection=sqlite3.connect(self.api.ROOT/'workspaces'/workspace/'docupilot.db')
        fingerprint=connection.execute('SELECT * FROM artifact_integrity WHERE name=?',(doc['id'],)).fetchone()
        try:
            with connection:
                connection.execute('DELETE FROM artifact_integrity WHERE name=?',(doc['id'],))
                connection.execute('INSERT INTO legacy_artifacts VALUES(?,?)',(doc['id'],'local'))
            response=self.client.post('/api/v1/exports',json={'ids':[doc['id']],'format':'zip'});response.raise_for_status()
            with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                invoice=json.loads(archive.read('review-report.json'))['invoices'][0]
                self.assertEqual(invoice['source_integrity'],'legacy-unverified');self.assertEqual(invoice['original_sha256'],hashlib.sha256(content).hexdigest())
            self.assertIsNone(connection.execute('SELECT name FROM artifact_integrity WHERE name=?',(doc['id'],)).fetchone())
        finally:
            with connection:
                connection.execute('DELETE FROM legacy_artifacts WHERE name=?',(doc['id'],))
                connection.execute('INSERT INTO artifact_integrity VALUES(?,?,?,?,?)',fingerprint)
            connection.close()

    def test_handoff_respects_viewer_and_workspace_boundaries_and_keeps_saved_downloads_readable(self):
        import sqlite3
        doc,_=self.handoff_invoice();saved=self.client.post('/api/v1/exports',json={'ids':[doc['id']],'format':'zip'});saved.raise_for_status()
        user=self.client.get('/api/v1/auth/me').json();connection=sqlite3.connect(self.api.ROOT/'accounts.db')
        try:
            with connection:connection.execute("UPDATE memberships SET role='viewer' WHERE user_id=? AND workspace_id=?",(user['id'],user['workspace_id']))
            self.assertEqual(self.client.post('/api/v1/exports',json={'ids':[doc['id']],'format':'zip'}).status_code,403)
            self.assertEqual(self.client.get('/api/v1/exports/'+saved.headers['X-Export-ID']+'/download').status_code,200)
        finally:
            with connection:connection.execute('UPDATE memberships SET role=? WHERE user_id=? AND workspace_id=?',(user['role'],user['id'],user['workspace_id']))
            connection.close()
        other=self.client.post('/api/v1/auth/workspaces',json={'name':'Handoff scope check'});other.raise_for_status()
        try:
            self.client.post('/api/v1/auth/switch',json={'workspace_id':other.json()['workspace_id']}).raise_for_status()
            self.assertEqual(self.client.post('/api/v1/exports',json={'ids':[doc['id']],'format':'zip'}).status_code,400)
            self.assertEqual(self.client.get('/api/v1/exports/'+saved.headers['X-Export-ID']+'/download').status_code,404)
        finally:self.client.post('/api/v1/auth/switch',json={'workspace_id':user['workspace_id']}).raise_for_status()

    def test_new_original_and_saved_export_have_atomic_trusted_fingerprints_and_detect_corruption(self):
        import hashlib,sqlite3
        content=self.fixture();response=self.client.post('/api/v1/documents',files={'file':('integrity.pdf',content,'application/pdf')});response.raise_for_status()
        identifier=response.json()['id'];workspace=self.client.get('/api/v1/auth/me').json()['workspace_id'];path=self.api.ROOT/'workspaces'/workspace
        connection=sqlite3.connect(path/'docupilot.db')
        try:
            row=connection.execute('SELECT sha256,size,object_backend FROM artifact_integrity WHERE name=?',(identifier,)).fetchone()
            self.assertEqual(row,(hashlib.sha256(content).hexdigest(),len(content),'local'))
            doc=next(item for item in self.client.get('/api/v1/documents').json() if item['id']==identifier)
            self.client.post('/api/v1/documents/'+identifier+'/approve',json={'version':doc['version']}).raise_for_status()
            exported=self.client.post('/api/v1/exports',json={'ids':[identifier],'format':'csv'});exported.raise_for_status()
            saved={'id':exported.headers['X-Export-ID']};name=saved['id']+'.csv'
            self.assertEqual(connection.execute('SELECT sha256,size FROM artifact_integrity WHERE name=?',(name,)).fetchone(),(hashlib.sha256(exported.content).hexdigest(),len(exported.content)))
            original_export=(path/name).read_bytes()
            try:
                changed=bytes([original_export[0]^1])+original_export[1:];(path/name).write_bytes(changed)
                rejected=self.client.get('/api/v1/exports/'+saved['id']+'/download')
                self.assertEqual(rejected.status_code,503);self.assertIn('integrity check',rejected.json()['detail'])
            finally:(path/name).write_bytes(original_export)
            self.assertEqual(self.client.get('/api/v1/exports/'+saved['id']+'/download').content,exported.content)
            try:
                (path/identifier).write_bytes(bytes([content[0]^1])+content[1:])
                rejected=self.client.get('/api/v1/documents/'+identifier+'/original')
                self.assertEqual(rejected.status_code,503);self.assertIn('integrity check',rejected.json()['detail'])
            finally:(path/identifier).write_bytes(content)
            self.assertEqual(self.client.get('/api/v1/documents/'+identifier+'/original').content,content)
            self.client.delete('/api/v1/documents/'+identifier).raise_for_status()
            trashed=next(item for item in self.client.get('/api/v1/trash').json() if item['id']==identifier)
            self.client.post('/api/v1/documents/'+identifier+'/purge',json={'version':trashed['version'],'confirmation':'DELETE'}).raise_for_status()
            self.assertIsNone(connection.execute('SELECT name FROM artifact_integrity WHERE name=?',(identifier,)).fetchone())
            self.assertIsNotNone(connection.execute('SELECT name FROM artifact_integrity WHERE name=?',(name,)).fetchone())
        finally:connection.close()

    def test_corrupted_original_is_rejected_by_a_separate_worker_and_can_retry_after_recovery(self):
        from apps.api.worker import run_one
        content=self.fixture();previous=os.environ['DOCUPILOT_INLINE_JOBS'];os.environ['DOCUPILOT_INLINE_JOBS']='0'
        try:
            response=self.client.post('/api/v1/documents',files={'file':('worker-integrity.pdf',content,'application/pdf')});response.raise_for_status()
            identifier=response.json()['id'];workspace=self.client.get('/api/v1/auth/me').json()['workspace_id'];path=self.api.ROOT/'workspaces'/workspace
            (path/identifier).write_bytes(b'broken bytes')
            self.assertTrue(run_one(path))
            failed=next(item for item in self.client.get('/api/v1/documents').json() if item['id']==identifier)
            self.assertEqual(failed['status'],'processing_failed');self.assertIn('integrity check',failed['error'])
        finally:
            os.environ['DOCUPILOT_INLINE_JOBS']=previous
            if 'path' in locals():(path/identifier).write_bytes(content)
        self.client.post('/api/v1/documents/'+identifier+'/retry').raise_for_status()
        recovered=next(item for item in self.client.get('/api/v1/documents').json() if item['id']==identifier)
        self.assertEqual(recovered['status'],'review_required')

    def test_legacy_original_read_does_not_silently_create_a_trusted_fingerprint(self):
        import sqlite3
        doc=self.upload();workspace=self.client.get('/api/v1/auth/me').json()['workspace_id'];path=self.api.ROOT/'workspaces'/workspace
        connection=sqlite3.connect(path/'docupilot.db')
        try:
            with connection:
                connection.execute('DELETE FROM artifact_integrity WHERE name=?',(doc['id'],))
                connection.execute('INSERT INTO legacy_artifacts VALUES(?,?)',(doc['id'],'local'))
            self.assertEqual(self.client.get('/api/v1/documents/'+doc['id']+'/original').status_code,200)
            self.assertIsNone(connection.execute('SELECT name FROM artifact_integrity WHERE name=?',(doc['id'],)).fetchone())
        finally:connection.close()

    def test_failed_metadata_write_rolls_back_fingerprint_and_leaves_only_an_auditable_unreferenced_file(self):
        import sqlite3
        from unittest.mock import patch
        from apps.api.storage_audit import audit_workspace
        user=self.client.get('/api/v1/auth/me').json();path=self.api.ROOT/'workspaces'/user['workspace_id']
        files={entry.name for entry in path.iterdir()};used=self.client.get('/api/v1/usage').json()['pages_uploaded']
        connection=sqlite3.connect(path/'docupilot.db')
        try:
            before=connection.execute('SELECT COUNT(*) FROM artifact_integrity').fetchone()[0]
            with patch.object(self.api,'record_artifact',side_effect=RuntimeError('injected metadata failure')):
                response=self.client.post('/api/v1/documents',files={'file':('interrupted.pdf',self.fixture(),'application/pdf')})
            self.assertEqual(response.status_code,500)
            self.assertEqual(connection.execute('SELECT COUNT(*) FROM artifact_integrity').fetchone()[0],before)
            self.assertEqual(self.client.get('/api/v1/usage').json()['pages_uploaded'],used)
            orphan={entry.name for entry in path.iterdir()}-files;self.assertEqual(len(orphan),1)
            report=audit_workspace(self.api.ROOT,user['workspace_id'])
            self.assertTrue(any(item.get('artifact') in orphan and item['status']=='unreferenced_observed' for item in report['findings']))
            self.assertTrue(all((path/name).exists() for name in orphan));self.assertFalse(report['deletion_authorized'])
        finally:connection.close()

    def test_lost_fingerprint_cannot_downgrade_a_protected_original_to_legacy(self):
        import sqlite3
        doc=self.upload();workspace=self.client.get('/api/v1/auth/me').json()['workspace_id']
        connection=sqlite3.connect(self.api.ROOT/'workspaces'/workspace/'docupilot.db')
        try:
            fingerprint=connection.execute('SELECT * FROM artifact_integrity WHERE name=?',(doc['id'],)).fetchone()
            with connection:connection.execute('DELETE FROM artifact_integrity WHERE name=?',(doc['id'],))
            response=self.client.get('/api/v1/documents/'+doc['id']+'/original')
            self.assertEqual(response.status_code,503);self.assertIn('metadata is missing',response.json()['detail'])
            self.assertIsNone(connection.execute('SELECT name FROM legacy_artifacts WHERE name=?',(doc['id'],)).fetchone())
        finally:
            with connection:connection.execute('INSERT INTO artifact_integrity VALUES(?,?,?,?,?)',fingerprint)
            connection.close()

    def test_unknown_membership_role_denies_workspace_access_but_allows_account_recovery(self):
        import sqlite3
        doc=self.upload();user=self.client.get('/api/v1/auth/me').json()
        connection=sqlite3.connect(self.api.ROOT/'accounts.db')
        try:
            connection.execute("UPDATE memberships SET role='unexpected-legacy-role' WHERE user_id=? AND workspace_id=?",(user['id'],user['workspace_id']));connection.commit()
            # Deny reads as well as mutations, before any endpoint can load or modify tenant data.
            for method,path,kwargs in [
                ('GET','/documents',{}),('GET',f"/documents/{doc['id']}/original",{}),
                ('GET','/usage',{}),('GET','/settings',{}),('GET','/organization/members',{}),
                ('POST','/documents',{'files':{'file':('blocked.pdf',self.fixture(),'application/pdf')}}),
                ('DELETE',f"/documents/{doc['id']}",{}),
                ('POST','/exports',{'json':{'ids':[doc['id']],'format':'csv'}}),
            ]:
                with self.subTest(method=method,path=path):
                    response=self.client.request(method,'/api/v1'+path,**kwargs)
                    self.assertEqual(response.status_code,403,response.text)
                    self.assertEqual(response.json()['code'],'unsupported_role')
            profile=self.client.get('/api/v1/auth/me');self.assertEqual(profile.status_code,200)
            self.assertEqual(profile.json()['role'],'unexpected-legacy-role')
            self.assertEqual(self.client.get('/api/v1/auth/sessions').status_code,200)
            self.assertEqual(self.client.get('/api/v1/auth/workspaces').status_code,200)
            # Valid session holders can still switch their own membership to another workspace.
            workspace=self.client.post('/api/v1/auth/workspaces',json={'name':'Recovery workspace','customer_type':'finance'})
            self.assertEqual(workspace.status_code,201,workspace.text)
            self.assertEqual(self.client.post('/api/v1/auth/switch',json={'workspace_id':workspace.json()['workspace_id']}).status_code,200)
            self.assertEqual(self.client.get('/api/v1/documents').status_code,200)
        finally:
            connection.execute('UPDATE memberships SET role=? WHERE user_id=? AND workspace_id=?',(user['role'],user['id'],user['workspace_id']));connection.commit();connection.close()
            self.client.post('/api/v1/auth/switch',json={'workspace_id':user['workspace_id']}).raise_for_status()
        self.assertTrue(any(item['id']==doc['id'] for item in self.client.get('/api/v1/documents').json()))

    def test_upload_receipt_replays_without_extra_usage_jobs_or_audit(self):
        import uuid
        key=str(uuid.uuid4());body=self.fixture();headers={'Idempotency-Key':key}
        first=self.client.post('/api/v1/documents',files={'file':('receipt.pdf',body,'application/pdf')},headers=headers)
        self.assertEqual(first.status_code,202,first.text);identifier=first.json()['id']
        used=self.client.get('/api/v1/usage').json()['pages_uploaded']
        replay=self.client.post('/api/v1/documents',files={'file':('receipt.pdf',body,'application/pdf')},headers=headers)
        self.assertEqual(replay.status_code,202,replay.text);self.assertEqual(replay.json()['id'],identifier)
        self.assertEqual(self.client.get('/api/v1/usage').json()['pages_uploaded'],used)
        import sqlite3
        workspace=self.client.get('/api/v1/auth/me').json()['workspace_id']
        conn=sqlite3.connect(self.api.ROOT/'workspaces'/workspace/'docupilot.db')
        try:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM jobs WHERE document_id=?',(identifier,)).fetchone()[0],1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM audit WHERE document_id=? AND action='document.uploaded'",(identifier,)).fetchone()[0],1)
            conn.execute('UPDATE documents SET pages=300 WHERE id=?',(identifier,));conn.commit()
            self.assertEqual(self.client.post('/api/v1/documents',files={'file':('receipt.pdf',body,'application/pdf')},headers=headers).status_code,202)
        finally:
            conn.execute('UPDATE documents SET pages=1 WHERE id=?',(identifier,));conn.commit();conn.close()
        conflict=self.client.post('/api/v1/documents',files={'file':('changed.pdf',body,'application/pdf')},headers=headers)
        self.assertEqual(conflict.status_code,409)
        self.client.delete('/api/v1/documents/'+identifier).raise_for_status()
        self.assertEqual(self.client.post('/api/v1/documents',files={'file':('receipt.pdf',body,'application/pdf')},headers=headers).status_code,409)

    def test_concurrent_upload_attempts_create_one_document(self):
        import uuid
        from concurrent.futures import ThreadPoolExecutor
        key=str(uuid.uuid4());body=self.fixture()
        def upload(_):return self.client.post('/api/v1/documents',files={'file':('concurrent.pdf',body,'application/pdf')},headers={'Idempotency-Key':key})
        with ThreadPoolExecutor(max_workers=2) as pool:responses=list(pool.map(upload,range(2)))
        self.assertEqual([r.status_code for r in responses],[202,202])
        self.assertEqual(responses[0].json()['id'],responses[1].json()['id'])

    def test_upload_attempt_key_validation(self):
        response=self.client.post('/api/v1/documents',files={'file':('invoice.pdf',self.fixture(),'application/pdf')},headers={'Idempotency-Key':'invalid-key'})
        self.assertEqual(response.status_code,400)
        long_name=self.client.post('/api/v1/documents',files={'file':('x'*256+'.pdf',self.fixture(),'application/pdf')})
        self.assertEqual(long_name.status_code,400)

    def test_schema_mismatch_returns_maintenance_without_workspace_writes(self):
        import sqlite3
        from pathlib import Path
        from apps.api.schema import HEAD
        workspace=self.client.get('/api/v1/auth/me').json()['workspace_id']
        connection=sqlite3.connect(Path(self.temp.name)/'workspaces'/workspace/'docupilot.db')
        try:
            connection.execute("UPDATE alembic_version SET version_num='future'");connection.commit()
            response=self.client.get('/api/v1/documents')
            self.assertEqual(response.status_code,503)
            self.assertIn('maintenance',response.json()['detail'])
            self.assertFalse(self.client.get('/api/v1/health/ready').json()['checks']['schema'])
            self.assertEqual(self.client.post('/api/v1/documents',files={'file':('invoice.pdf',self.fixture(),'application/pdf')}).status_code,503)
        finally:
            connection.execute('UPDATE alembic_version SET version_num=?',(HEAD,));connection.commit();connection.close()

    def test_failed_workspace_provision_does_not_leave_registered_account(self):
        import sqlite3
        from pathlib import Path
        from unittest.mock import patch
        from apps.api.schema import SchemaError
        with patch.object(self.api,'ensure_scope',side_effect=SchemaError('injected provisioning failure')):
            response=self.client.post('/api/v1/auth/signup',json={'email':'failed-provision@example.invalid','password':'test-password-123'})
        self.assertEqual(response.status_code,503)
        connection=sqlite3.connect(Path(self.temp.name)/'accounts.db')
        try:self.assertEqual(connection.execute('SELECT COUNT(*) FROM users WHERE email=?',('failed-provision@example.invalid',)).fetchone()[0],0)
        finally:connection.close()

    def upload(self):
        r = self.client.post('/api/v1/documents', files={'file': ('invoice.pdf', self.fixture(), 'application/pdf')})
        self.assertEqual(r.status_code, 202, r.text)
        doc_id = r.json()['id']
        return next(d for d in self.client.get('/api/v1/documents').json() if d['id'] == doc_id)

    def test_review_approval_export_and_conflict(self):
        d = self.upload()
        self.assertEqual(d['status'], 'review_required')
        self.assertEqual(d['result']['fields']['invoice_total']['value'], '1180.00')
        self.assertTrue(d['result']['fields']['invoice_total']['evidence'][0]['bbox'])
        self.assertEqual(self.client.post('/api/v1/exports', json={'ids':[d['id']]}).status_code, 400)
        patch = {'version': d['version'], 'fields': {'supplier_name': '=HYPERLINK("bad")'}}
        saved = self.client.patch(f"/api/v1/documents/{d['id']}/fields", json=patch)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(self.client.patch(f"/api/v1/documents/{d['id']}/fields", json=patch).status_code, 409)
        approved = self.client.post(f"/api/v1/documents/{d['id']}/approve",json={'version':saved.json()['version']})
        self.assertEqual(approved.status_code,200, approved.text)
        exported = self.client.post('/api/v1/exports',json={'ids':[d['id']]})
        self.assertEqual(exported.status_code,200)
        self.assertIn("'=HYPERLINK",exported.text)
        self.assertIn('1180.00',exported.text)
        changed = self.client.patch(f"/api/v1/documents/{d['id']}/fields",json={'version':approved.json()['version'],'fields':{'invoice_total':'1200.00'}})
        self.assertEqual(changed.json()['status'],'review_required')
        self.assertEqual(self.client.post('/api/v1/exports',json={'ids':[d['id']]}).status_code,400)
        actions=[a['action'] for a in self.client.get('/api/v1/audit').json()]
        self.assertIn('document.approved',actions)
        self.assertIn('document.exported',actions)

    def test_upload_rejects_spoofed_type(self):
        r=self.client.post('/api/v1/documents',files={'file':('fake.pdf',b'not a PDF','application/pdf')})
        self.assertEqual(r.status_code,400)

    def test_scanned_pdf_fails_honestly(self):
        pdf=fitz.open()
        pdf.new_page()
        content=pdf.tobytes()
        pdf.close()
        r=self.client.post('/api/v1/documents',files={'file':('blank.pdf',content,'application/pdf')})
        d=next(d for d in self.client.get('/api/v1/documents').json() if d['id']==r.json()['id'])
        self.assertEqual(d['status'],'processing_failed')
        self.assertIn('OCR',d['error'])
        self.assertEqual(self.client.post('/api/v1/exports',json={'ids':[d['id']]}).status_code,400)

    def test_nonfinite_money_rejected(self):
        d=self.upload()
        r=self.client.patch(f"/api/v1/documents/{d['id']}/fields",json={'version':d['version'],'fields':{'invoice_total':'NaN'}})
        self.assertEqual(r.status_code,400)

    def test_tenant_isolation_and_sessions(self):
        d=self.upload()
        other=TestClient(self.api.app)
        self.assertEqual(other.get('/api/v1/documents').status_code,401)
        r=other.post('/api/v1/auth/signup',json={'email':'other@example.com','password':'other-password-123'})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(other.get('/api/v1/documents').json(),[])
        self.assertEqual(other.get(f"/api/v1/documents/{d['id']}/original").status_code,404)
        self.assertEqual(other.post(f"/api/v1/documents/{d['id']}/review/validate",json={'version':d['version'],'fields':{},'items':[]}).status_code,404)
        other.post('/api/v1/auth/logout')
        self.assertEqual(other.get('/api/v1/documents').status_code,401)
        other.close()

    def test_xlsx_history_and_trash(self):
        d=self.upload()
        self.client.post(f"/api/v1/documents/{d['id']}/approve",json={'version':d['version']})
        r=self.client.post('/api/v1/exports',json={'ids':[d['id']],'format':'xlsx'})
        self.assertEqual(r.status_code,200,r.text)
        self.assertTrue(r.content.startswith(b'PK'))
        history=self.client.get('/api/v1/exports').json()
        self.assertTrue(history)
        self.assertEqual(self.client.get(f"/api/v1/exports/{history[0]['id']}/download").status_code,200)
        self.assertEqual(self.client.delete(f"/api/v1/documents/{d['id']}").status_code,200)
        self.assertFalse(any(x['id']==d['id'] for x in self.client.get('/api/v1/documents').json()))
        self.assertEqual(self.client.post(f"/api/v1/documents/{d['id']}/restore").status_code,200)
        self.assertTrue(any(x['id']==d['id'] for x in self.client.get('/api/v1/documents').json()))

    def test_image_ocr_and_line_item_validation(self):
        pdf=fitz.open(stream=self.fixture(),filetype='pdf')
        image=pdf[0].get_pixmap(matrix=fitz.Matrix(3,3)).tobytes('png')
        pdf.close()
        response=self.client.post('/api/v1/documents',files={'file':('scan.png',image,'image/png')})
        d=next(x for x in self.client.get('/api/v1/documents').json() if x['id']==response.json()['id'])
        self.assertEqual(d['status'],'review_required',d.get('error'))
        self.assertEqual(d['result']['fields']['invoice_total']['value'],'1180.00')
        evidence=d['result']['fields']['invoice_total']['evidence'][0]
        self.assertEqual(evidence['source'],'ocr')
        self.assertTrue(all(0<=value<=1 for value in evidence['display_bbox']))
        saved=self.client.patch(f"/api/v1/documents/{d['id']}/items",json={'version':d['version'],'items':[{'description':'Service','quantity':'2','unit_price':'500'}]})
        self.assertEqual(saved.status_code,200,saved.text)
        self.assertEqual(self.client.post(f"/api/v1/documents/{d['id']}/approve",json={'version':saved.json()['version']}).status_code,200)

    def test_settings_persist_validate_and_control_exports(self):
        values={'display_name':'Finance desk','theme':'dark','density':'compact','default_export':'xlsx','csv_delimiter':';','date_format':'en-US','default_currency':'USD','default_period':'all','saved_search':'Acme','saved_status':'approved'}
        response=self.client.patch('/api/v1/settings',json=values)
        self.assertEqual(response.status_code,200,response.text)
        loaded=self.client.get('/api/v1/settings').json()
        for key,value in values.items(): self.assertEqual(loaded[key],value)
        self.assertEqual(self.client.patch('/api/v1/settings',json={**values,'theme':'invalid'}).status_code,422)
        d=self.upload()
        self.assertEqual(d['result']['currency'],'USD')
        self.client.post(f"/api/v1/documents/{d['id']}/approve",json={'version':d['version']})
        exported=self.client.post('/api/v1/exports',json={'ids':[d['id']]})
        self.assertIn('filename;supplier_name;',exported.text)
        self.client.patch('/api/v1/settings',json={'display_name':'Test workspace'})

    def test_team_invitation_roles_switch_and_revocation(self):
        owner=TestClient(self.api.app)
        viewer=TestClient(self.api.app)
        try:
            owner.post('/api/v1/auth/signup',json={'email':'team-owner@example.com','password':'strong-owner-password','workspace':'Shared accounting'})
            viewer.post('/api/v1/auth/signup',json={'email':'team-viewer@example.com','password':'strong-viewer-password'})
            shared=owner.get('/api/v1/auth/me').json()['workspace_id']
            self.assertEqual(viewer.post('/api/v1/auth/switch',json={'workspace_id':shared}).status_code,403)
            invitation=owner.post('/api/v1/organization/invitations',json={'email':'team-viewer@example.com','role':'viewer'})
            self.assertEqual(invitation.status_code,200,invitation.text)
            accepted=viewer.post('/api/v1/auth/accept-invitation',json={'token':invitation.json()['token']})
            self.assertEqual(accepted.status_code,200,accepted.text)
            self.assertEqual(viewer.post('/api/v1/auth/accept-invitation',json={'token':invitation.json()['token']}).status_code,400)
            self.assertEqual(viewer.post('/api/v1/auth/switch',json={'workspace_id':shared}).status_code,200)
            self.assertEqual(viewer.get('/api/v1/auth/me').json()['role'],'viewer')
            self.assertEqual(viewer.get('/api/v1/documents').status_code,200)
            self.assertEqual(viewer.patch('/api/v1/settings',json={'display_name':'Hacked'}).status_code,403)
            self.assertEqual(viewer.post('/api/v1/organization/invitations',json={'email':'bad@example.com'}).status_code,403)
            viewer_id=viewer.get('/api/v1/auth/me').json()['id']
            self.assertEqual(owner.delete('/api/v1/organization/members/'+viewer_id).status_code,200)
            self.assertEqual(viewer.get('/api/v1/auth/me').json()['workspace_id'],viewer_id)
            self.assertEqual(viewer.post('/api/v1/auth/switch',json={'workspace_id':shared}).status_code,403)
            owner_id=owner.get('/api/v1/auth/me').json()['id']
            self.assertEqual(owner.delete('/api/v1/organization/members/'+owner_id).status_code,403)
        finally:
            owner.close()
            viewer.close()

    def test_pending_invitations_are_paginated_without_exposing_join_codes(self):
        import hashlib
        before=self.client.get('/api/v1/organization/invitations').json()['total']
        created=[]
        for index in range(12):
            response=self.client.post('/api/v1/organization/invitations',json={'email':f'pending-{index}@example.invalid','role':'reviewer'})
            response.raise_for_status();created.append(response.json())
        page=self.client.get('/api/v1/organization/invitations?limit=10&offset=0');page.raise_for_status();data=page.json()
        self.assertEqual(data['workspace_id'],self.client.get('/api/v1/auth/me').json()['workspace_id'])
        self.assertEqual(data['total'],before+12);self.assertEqual(len(data['items']),10)
        self.assertTrue(all(set(row)=={'id','email','role','expires'} for row in data['items']))
        self.assertEqual({row['id'] for row in data['items']},{row['id'] for row in created[-10:]})
        second=self.client.get('/api/v1/organization/invitations?limit=10&offset=10').json()
        self.assertFalse({row['id'] for row in data['items']} & {row['id'] for row in second['items']})
        for invitation in created:
            self.assertEqual(invitation['id'],hashlib.sha256(invitation['token'].encode()).hexdigest())
            self.assertNotIn(invitation['token'],page.text)
        # Listing IDs are not bearer credentials for accepting an invitation.
        self.assertEqual(self.client.post('/api/v1/auth/accept-invitation',json={'token':created[0]['id']}).status_code,400)
        for query in ('limit=0','limit=51','offset=-1','offset=10001'):
            self.assertEqual(self.client.get('/api/v1/organization/invitations?'+query).status_code,422)

    def test_invitation_revocation_is_scoped_and_does_not_remove_existing_members(self):
        import sqlite3,time
        user=self.client.get('/api/v1/auth/me').json()
        invitation=self.client.post('/api/v1/organization/invitations',json={'email':user['email']}).json()
        path='/api/v1/organization/invitations/'+invitation['id']
        self.assertEqual(self.client.delete(path,headers={'X-Workspace-ID':user['workspace_id']}).status_code,200)
        self.assertEqual(self.client.post('/api/v1/auth/accept-invitation',json={'token':invitation['token']}).status_code,400)
        self.assertEqual(self.client.delete(path).status_code,404)
        used=self.client.post('/api/v1/organization/invitations',json={'email':user['email']}).json()
        self.client.post('/api/v1/auth/accept-invitation',json={'token':used['token']}).raise_for_status()
        self.assertEqual(self.client.delete('/api/v1/organization/invitations/'+used['id']).status_code,409)
        self.assertEqual(self.client.get('/api/v1/auth/me').json()['role'],'owner')
        expired=self.client.post('/api/v1/organization/invitations',json={'email':user['email']}).json()
        connection=sqlite3.connect(self.api.ROOT/'accounts.db')
        try:
            with connection:connection.execute('UPDATE invitations SET expires=? WHERE token=?',(time.time()-1,expired['id']))
        finally:connection.close()
        self.assertEqual(self.client.delete('/api/v1/organization/invitations/'+expired['id']).status_code,409)
        ids={row['id'] for row in self.client.get('/api/v1/organization/invitations?limit=50').json()['items']}
        self.assertNotIn(used['id'],ids);self.assertNotIn(expired['id'],ids)
        other=self.client.post('/api/v1/auth/workspaces',json={'name':'Invitation isolation','customer_type':'accounting'}).json()['workspace_id']
        try:
            self.client.post('/api/v1/auth/switch',json={'workspace_id':other}).raise_for_status()
            self.assertEqual(self.client.get('/api/v1/organization/invitations').json()['items'],[])
            self.assertEqual(self.client.delete('/api/v1/organization/invitations/'+used['id']).status_code,404)
            self.assertEqual(self.client.delete(path,headers={'X-Workspace-ID':user['workspace_id']}).status_code,409)
            self.assertEqual(self.client.delete('/api/v1/organization/invitations/not-an-id').status_code,404)
        finally:self.client.post('/api/v1/auth/switch',json={'workspace_id':user['workspace_id']}).raise_for_status()

    def test_only_administrators_can_list_or_revoke_pending_invitations(self):
        import sqlite3
        user=self.client.get('/api/v1/auth/me').json()
        invitation=self.client.post('/api/v1/organization/invitations',json={'email':'role-check@example.invalid'}).json()
        connection=sqlite3.connect(self.api.ROOT/'accounts.db')
        try:
            for role in ('reviewer','viewer'):
                connection.execute('UPDATE memberships SET role=? WHERE user_id=? AND workspace_id=?',(role,user['id'],user['workspace_id']));connection.commit()
                self.assertEqual(self.client.get('/api/v1/organization/invitations').status_code,403)
                self.assertEqual(self.client.delete('/api/v1/organization/invitations/'+invitation['id']).status_code,403)
            connection.execute("UPDATE memberships SET role='admin' WHERE user_id=? AND workspace_id=?",(user['id'],user['workspace_id']));connection.commit()
            self.assertEqual(self.client.get('/api/v1/organization/invitations').status_code,200)
            self.assertEqual(self.client.delete('/api/v1/organization/invitations/'+invitation['id']).status_code,200)
        finally:
            connection.execute('UPDATE memberships SET role=? WHERE user_id=? AND workspace_id=?',(user['role'],user['id'],user['workspace_id']));connection.commit();connection.close()

    def test_accepting_and_revoking_an_invitation_have_one_serialized_outcome(self):
        from concurrent.futures import ThreadPoolExecutor
        import threading
        member=TestClient(self.api.app);workspace=self.client.get('/api/v1/auth/me').json()['workspace_id']
        try:
            response=member.post('/api/v1/auth/signup',json={'email':'revocation-race@example.invalid','password':'revocation-race-password'})
            response.raise_for_status()
            invitation=self.client.post('/api/v1/organization/invitations',json={'email':'revocation-race@example.invalid','role':'viewer'}).json()
            barrier=threading.Barrier(2)
            def accept():
                barrier.wait(timeout=5)
                return member.post('/api/v1/auth/accept-invitation',json={'token':invitation['token']})
            def revoke():
                barrier.wait(timeout=5)
                return self.client.delete('/api/v1/organization/invitations/'+invitation['id'])
            with ThreadPoolExecutor(max_workers=2) as pool:
                accepted=pool.submit(accept);revoked=pool.submit(revoke)
                a=accepted.result(timeout=15);r=revoked.result(timeout=15)
            self.assertIn((a.status_code,r.status_code),((200,409),(400,200)))
            joined=workspace in {row['workspace_id'] for row in member.get('/api/v1/auth/workspaces').json()}
            self.assertEqual(joined,a.status_code==200)
        finally:member.close()

    def test_durable_queue_recovers_and_fences_old_worker(self):
        from pathlib import Path
        import sqlite3
        from apps.api import jobs
        from apps.api.auth import tenant_path
        os.environ['DOCUPILOT_INLINE_JOBS']='0'
        try:
            response=self.client.post('/api/v1/documents',files={'file':('durable.pdf',self.fixture(),'application/pdf')})
            document_id=response.json()['id']
            workspace_id=self.client.get('/api/v1/auth/me').json()['workspace_id']
            path=Path(self.temp.name)/'workspaces'/workspace_id
            first=jobs.claim(path,lease_seconds=-1)
            self.assertIsNotNone(first)
            second=jobs.claim(path)
            self.assertEqual(first['id'],second['id'])
            self.assertNotEqual(first['lease_token'],second['lease_token'])
            marker=tenant_path.set(path)
            try:
                self.api.process(document_id,first['id'],first['lease_token'])
                self.assertEqual(self.api.get(document_id)['status'],'processing')
                self.api.process(document_id,second['id'],second['lease_token'])
                self.assertEqual(self.api.get(document_id)['status'],'review_required')
            finally:tenant_path.reset(marker)
            with sqlite3.connect(path/'docupilot.db') as c:
                row=c.execute('SELECT state,attempts FROM jobs WHERE id=?',(first['id'],)).fetchone()
                self.assertEqual(row,('completed',2))
        finally:os.environ['DOCUPILOT_INLINE_JOBS']='1'

    def test_separate_worker_process_completes_persisted_job(self):
        from pathlib import Path
        from apps.api.worker import run_one
        os.environ['DOCUPILOT_INLINE_JOBS']='0'
        try:
            response=self.client.post('/api/v1/documents',files={'file':('worker.pdf',self.fixture(),'application/pdf')})
            document_id=response.json()['id']
            workspace_id=self.client.get('/api/v1/auth/me').json()['workspace_id']
            self.assertTrue(run_one(Path(self.temp.name)/'workspaces'/workspace_id))
            document=next(d for d in self.client.get('/api/v1/documents').json() if d['id']==document_id)
            self.assertEqual(document['status'],'review_required',document.get('error'))
        finally:os.environ['DOCUPILOT_INLINE_JOBS']='1'

    def test_security_headers_and_cross_origin_rejection(self):
        response=self.client.get('/api/v1/documents')
        self.assertEqual(response.headers['X-Content-Type-Options'],'nosniff')
        self.assertEqual(response.headers['Cache-Control'],'no-store')
        self.assertTrue(response.headers['X-Request-ID'])
        response=self.client.post('/api/v1/auth/login',headers={'Origin':'https://untrusted.example'},json={'email':'test@example.com','password':'test-password-123'})
        self.assertEqual(response.status_code,403)

    def test_worker_timeout_marks_document_failed(self):
        import subprocess
        from unittest.mock import patch
        from pathlib import Path
        from apps.api.worker import run_one
        os.environ['DOCUPILOT_INLINE_JOBS']='0'
        try:
            response=self.client.post('/api/v1/documents',files={'file':('timeout.pdf',self.fixture(),'application/pdf')})
            document_id=response.json()['id']
            workspace=self.client.get('/api/v1/auth/me').json()['workspace_id']
            with patch('apps.api.worker.subprocess.run',side_effect=subprocess.TimeoutExpired('worker',120)):
                self.assertTrue(run_one(Path(self.temp.name)/'workspaces'/workspace))
            document=next(d for d in self.client.get('/api/v1/documents').json() if d['id']==document_id)
            self.assertEqual(document['status'],'processing_failed')
            self.assertIn('120-second',document['error'])
        finally:os.environ['DOCUPILOT_INLINE_JOBS']='1'

    def test_production_configuration_fails_closed(self):
        from unittest.mock import patch
        from fastapi import FastAPI
        from apps.api.hardening import install_hardening
        with patch.dict(os.environ,{'DOCUPILOT_ENV':'production','COOKIE_SECURE':'0','ALLOWED_ORIGINS':'','ALLOWED_HOSTS':''}):
            with self.assertRaises(RuntimeError):install_hardening(FastAPI())

    def test_one_account_multiple_organizations_and_usage(self):
        original=self.client.get('/api/v1/auth/me').json()['workspace_id']
        created=self.client.post('/api/v1/auth/workspaces',json={'name':'Client North','customer_type':'accounting'})
        self.assertEqual(created.status_code,201,created.text)
        workspace=created.json()['workspace_id']
        try:
            self.assertNotEqual(original,workspace)
            self.assertEqual(self.client.post('/api/v1/auth/switch',json={'workspace_id':workspace}).status_code,200)
            self.assertEqual(self.client.get('/api/v1/auth/me').json()['customer_type'],'accounting')
            self.assertEqual(self.client.get('/api/v1/documents').json(),[])
            self.assertEqual(self.client.get('/api/v1/usage').json()['pages_uploaded'],0)
            d=self.upload()
            self.client.delete(f"/api/v1/documents/{d['id']}")
            usage=self.client.get('/api/v1/usage').json()
            self.assertEqual(usage['pages_uploaded'],1)
            self.assertEqual(usage['trashed'],1)
            self.assertEqual(self.client.patch('/api/v1/settings',json={'display_name':'Client North updated'}).status_code,200)
            workspaces=self.client.get('/api/v1/auth/workspaces').json()
            self.assertEqual(next(w for w in workspaces if w['workspace_id']==workspace)['name'],'Client North updated')
        finally:self.client.post('/api/v1/auth/switch',json={'workspace_id':original})
        self.assertFalse(any(d['id']==x['id'] for x in self.client.get('/api/v1/documents').json()))

    def test_account_recovery_and_verification_tokens(self):
        from unittest.mock import patch
        import sqlite3
        from pathlib import Path
        account=TestClient(self.api.app)
        try:
            account.post('/api/v1/auth/signup',json={'email':'recover@example.com','password':'original-password-123'})
            with patch('apps.api.mail.configured',return_value=False):
                self.assertEqual(account.post('/api/v1/auth/forgot-password',json={'email':'recover@example.com'}).status_code,503)
            with patch('apps.api.mail.configured',return_value=True),patch('apps.api.mail.send_account_email') as sender:
                generic=account.post('/api/v1/auth/forgot-password',json={'email':'nobody@example.com'})
                self.assertEqual(generic.status_code,200)
                sender.assert_not_called()
                known=account.post('/api/v1/auth/forgot-password',json={'email':'recover@example.com'})
                self.assertEqual(generic.json(),known.json())
                token=sender.call_args.args[2]
                self.assertEqual(account.post('/api/v1/auth/verify-email',json={'token':token}).status_code,400)
                reset=account.post('/api/v1/auth/reset-password',json={'token':token,'password':'replacement-password-123'})
                self.assertEqual(reset.status_code,200,reset.text)
                self.assertEqual(account.get('/api/v1/auth/me').status_code,401)
                self.assertEqual(account.post('/api/v1/auth/reset-password',json={'token':token,'password':'another-password-123'}).status_code,400)
                self.assertEqual(account.post('/api/v1/auth/login',json={'email':'recover@example.com','password':'original-password-123'}).status_code,401)
                self.assertEqual(account.post('/api/v1/auth/login',json={'email':'recover@example.com','password':'replacement-password-123'}).status_code,200)
                self.assertEqual(account.post('/api/v1/auth/send-verification').status_code,200)
                verify_token=sender.call_args.args[2]
                with patch.dict(os.environ,{'DOCUPILOT_ENV':'production'}):
                    self.assertEqual(account.get('/api/v1/documents').status_code,403)
                with sqlite3.connect(Path(self.temp.name)/'accounts.db') as c:
                    c.execute("UPDATE account_tokens SET expires=0 WHERE purpose='verify'")
                self.assertEqual(account.post('/api/v1/auth/verify-email',json={'token':verify_token}).status_code,400)
                account.post('/api/v1/auth/send-verification')
                verify_token=sender.call_args.args[2]
                self.assertEqual(account.post('/api/v1/auth/verify-email',json={'token':verify_token}).status_code,200)
                self.assertEqual(account.get('/api/v1/auth/me').json()['email_verified'],1)
                self.assertEqual(account.post('/api/v1/auth/verify-email',json={'token':verify_token}).status_code,400)
        finally:account.close()

    def test_password_change_and_account_session_isolation(self):
        account=TestClient(self.api.app)
        other=TestClient(self.api.app)
        try:
            account.post('/api/v1/auth/signup',json={'email':'sessions@example.com','password':'original-password-123'})
            other.post('/api/v1/auth/login',json={'email':'sessions@example.com','password':'original-password-123'})
            sessions=account.get('/api/v1/auth/sessions').json()
            self.assertEqual(len(sessions),2)
            target=next(s for s in sessions if not s['current'])['id']
            self.assertEqual(self.client.delete('/api/v1/auth/sessions/'+target).status_code,404)
            self.assertEqual(account.delete('/api/v1/auth/sessions/'+target).status_code,200)
            self.assertEqual(other.get('/api/v1/auth/me').status_code,401)
            other.post('/api/v1/auth/login',json={'email':'sessions@example.com','password':'original-password-123'})
            wrong=account.post('/api/v1/auth/change-password',json={'current_password':'wrong','new_password':'new-password-12345'})
            self.assertEqual(wrong.status_code,400)
            changed=account.post('/api/v1/auth/change-password',json={'current_password':'original-password-123','new_password':'new-password-12345'})
            self.assertEqual(changed.status_code,200,changed.text)
            self.assertEqual(other.get('/api/v1/auth/me').status_code,401)
            self.assertEqual(account.get('/api/v1/auth/me').status_code,200)
            self.assertEqual(other.post('/api/v1/auth/login',json={'email':'sessions@example.com','password':'original-password-123'}).status_code,401)
        finally:
            account.close()
            other.close()

    def test_permanent_delete_removes_data_preserves_usage_and_is_retryable(self):
        from unittest.mock import patch
        from apps.api.object_store import ArtifactStore,StorageError
        from apps.api.database import connect_workspace
        d=self.upload();doc_id=d['id']
        saved=self.client.patch(f'/api/v1/documents/{doc_id}/fields',json={'version':d['version'],'fields':{'supplier_name':'Private supplier'}}).json()
        payload={'version':saved['version'],'confirmation':'DELETE'}
        self.assertEqual(self.client.post(f'/api/v1/documents/{doc_id}/purge',json=payload).status_code,409)
        self.client.delete(f'/api/v1/documents/{doc_id}').raise_for_status()
        self.assertEqual(self.client.post(f'/api/v1/documents/{doc_id}/purge',json=payload).status_code,409)
        trashed=next(x for x in self.client.get('/api/v1/trash').json() if x['id']==doc_id)
        payload['version']=trashed['version']
        self.assertEqual(self.client.post(f'/api/v1/documents/{doc_id}/purge',json={**payload,'confirmation':'yes'}).status_code,422)
        before=self.client.get('/api/v1/usage').json()
        original_delete=ArtifactStore.delete
        def interrupted_delete(store,*args):
            original_delete(store,*args)
            raise StorageError('Storage unavailable')
        with patch.object(ArtifactStore,'delete',autospec=True,side_effect=interrupted_delete):
            self.assertEqual(self.client.post(f'/api/v1/documents/{doc_id}/purge',json=payload).status_code,503)
        pending=next(x for x in self.client.get('/api/v1/trash').json() if x['id']==doc_id)
        self.assertEqual(pending['status'],'purging')
        self.assertEqual(self.client.post(f'/api/v1/documents/{doc_id}/restore').status_code,409)
        self.assertEqual(self.client.get(f'/api/v1/documents/{doc_id}/original').status_code,404)
        self.client.post(f'/api/v1/documents/{doc_id}/purge',json=payload).raise_for_status()
        self.client.post(f'/api/v1/documents/{doc_id}/purge',json=payload).raise_for_status()
        self.assertFalse(any(x['id']==doc_id for x in self.client.get('/api/v1/trash').json()))
        self.assertFalse(any(x['id']==doc_id for x in self.client.get('/api/v1/documents').json()))
        self.assertEqual(self.client.get(f'/api/v1/documents/{doc_id}/original').status_code,404)
        self.assertEqual(self.client.post(f'/api/v1/documents/{doc_id}/restore').status_code,404)
        self.assertEqual(self.client.get('/api/v1/usage').json()['pages_uploaded'],before['pages_uploaded'])
        workspace=self.client.get('/api/v1/auth/me').json()['workspace_id']
        path=self.api.ROOT/'workspaces'/workspace
        self.assertFalse((path/doc_id).exists())
        c=connect_workspace(path)
        try:
            row=c.execute('SELECT * FROM documents WHERE id=?',(doc_id,)).fetchone()
            self.assertEqual(row['name'],'');self.assertIsNone(row['result'])
            for table in ('revisions','jobs'):
                self.assertFalse(c.execute(f'SELECT 1 FROM {table} WHERE document_id=?',(doc_id,)).fetchone())
            self.assertEqual(c.execute("SELECT COUNT(*) FROM audit WHERE document_id=? AND action='document.purged'",(doc_id,)).fetchone()[0],1)
        finally:c.close()

    def test_permanent_delete_requires_administrator_and_tenant_scope(self):
        d=self.upload();doc_id=d['id'];self.client.delete(f'/api/v1/documents/{doc_id}').raise_for_status()
        payload={'version':d['version']+1,'confirmation':'DELETE'}
        member=TestClient(self.api.app)
        try:
            member.post('/api/v1/auth/signup',json={'email':'purge-reviewer@example.invalid','password':'reviewer-password-123'}).raise_for_status()
            self.assertEqual(member.post(f'/api/v1/documents/{doc_id}/purge',json=payload).status_code,404)
            token=self.client.post('/api/v1/organization/invitations',json={'email':'purge-reviewer@example.invalid','role':'reviewer'}).json()['token']
            member.post('/api/v1/auth/accept-invitation',json={'token':token}).raise_for_status()
            workspace=self.client.get('/api/v1/auth/me').json()['workspace_id']
            member.post('/api/v1/auth/switch',json={'workspace_id':workspace}).raise_for_status()
            self.assertEqual(member.post(f'/api/v1/documents/{doc_id}/purge',json=payload).status_code,403)
            self.assertTrue(any(x['id']==doc_id for x in self.client.get('/api/v1/trash').json()))
        finally:member.close()

    def test_failed_export_does_not_record_success(self):
        from unittest.mock import patch
        from apps.api.object_store import StorageError
        doc=self.upload();identifier=doc['id']
        self.client.post(f'/api/v1/documents/{identifier}/approve',json={'version':doc['version']}).raise_for_status()
        before=self.client.get('/api/v1/exports').json()
        with patch('apps.api.object_store.ArtifactStore.put',side_effect=StorageError('Storage unavailable')):
            response=self.client.post('/api/v1/exports',json={'ids':[identifier]})
        self.assertEqual(response.status_code,503,response.text)
        self.assertEqual(self.client.get('/api/v1/exports').json(),before)
        events=self.client.get('/api/v1/audit').json()
        self.assertFalse(any(e['document_id']==identifier and e['action']=='document.exported' for e in events))

    def test_export_library_pagination_search_and_isolation(self):
        account=TestClient(self.api.app)
        try:
            account.post('/api/v1/auth/signup',json={'email':'export-library@example.invalid','password':'export-library-test-password'}).raise_for_status()
            account.post('/api/v1/documents',files={'file':('invoice.pdf',self.fixture(),'application/pdf')}).raise_for_status()
            doc=account.get('/api/v1/documents').json()[0]
            account.post('/api/v1/documents/'+doc['id']+'/approve',json={'version':doc['version']}).raise_for_status()
            identifiers=[]
            for index in range(12):
                response=account.post('/api/v1/exports',json={'ids':[doc['id']],'format':'csv' if index%2 else 'xlsx'})
                response.raise_for_status();identifiers.append(response.headers['X-Export-ID'])
                self.assertIn('text/csv' if index%2 else 'spreadsheetml',response.headers['Content-Type'])
            first=account.get('/api/v1/exports/page').json()
            self.assertEqual(first['total'],12);self.assertEqual(len(first['items']),10)
            self.assertEqual(first['workspace_id'],account.get('/api/v1/auth/me').json()['workspace_id'])
            second=account.get('/api/v1/exports/page?offset=10').json()
            self.assertEqual(len(second['items']),2)
            self.assertFalse({x['id'] for x in first['items']}&{x['id'] for x in second['items']})
            self.assertEqual(account.get('/api/v1/exports/page?format=csv').json()['total'],6)
            self.assertEqual(account.get('/api/v1/exports/page',params={'q':identifiers[0][:12]}).json()['total'],1)
            for query in ('%','_',"%' OR 1=1 --"):
                self.assertEqual(account.get('/api/v1/exports/page',params={'q':query}).json()['total'],0)
            for params in ({'offset':-1},{'limit':101},{'format':'pdf'},{'q':'x'*121}):
                self.assertEqual(account.get('/api/v1/exports/page',params=params).status_code,422)
            self.assertEqual(self.client.get('/api/v1/exports/page',params={'q':identifiers[0]}).json()['total'],0)
            self.assertEqual(self.client.get('/api/v1/exports/'+identifiers[0]+'/download').status_code,404)
        finally:account.close()

    def test_duplicate_comparison_uses_unsaved_values_without_writes(self):
        import sqlite3
        first=self.upload();second=self.upload();path=f"/api/v1/documents/{first['id']}/duplicates"
        workspace=self.client.get('/api/v1/auth/me').json()['workspace_id']
        connection=sqlite3.connect(self.api.ROOT/'workspaces'/workspace/'docupilot.db')
        try:
            before={table:connection.execute('SELECT * FROM '+table).fetchall() for table in ('documents','revisions','audit','jobs')}
            report=self.client.get(path,params={'version':first['version']});report.raise_for_status()
            self.assertIn(second['id'],[row['id'] for row in report.json()['candidates']])
            response=self.client.post(path+'/check',json={'version':first['version'],'fields':{'supplier_name':'New draft supplier','invoice_number':'NO-MATCH-92883'}})
            response.raise_for_status();self.assertTrue(response.json()['ready']);self.assertEqual(response.json()['candidates'],[])
            for table,rows in before.items():self.assertEqual(connection.execute('SELECT * FROM '+table).fetchall(),rows,table)
            self.assertEqual(self.client.post(path+'/check',json={'version':first['version']-1,'fields':{}}).status_code,409)
            self.assertEqual(self.client.post(path+'/check',json={'version':first['version'],'fields':{'unknown':'value'}}).status_code,400)
        finally:connection.close()
        self.client.delete('/api/v1/documents/'+second['id']).raise_for_status()
        report=self.client.get(path,params={'version':first['version']}).json()
        self.assertNotIn(second['id'],[row['id'] for row in report['candidates']])
        # Identity candidates are advisory and must not become an approval gate.
        self.upload()
        self.assertTrue(self.client.get(path,params={'version':first['version']}).json()['candidates'])
        self.client.post(f"/api/v1/documents/{first['id']}/approve",json={'version':first['version']}).raise_for_status()

    def test_duplicate_comparison_is_workspace_scoped_and_rejects_unready_sources(self):
        first=self.upload();original=self.client.get('/api/v1/auth/me').json()['workspace_id']
        response=self.client.post('/api/v1/auth/workspaces',json={'name':'Duplicate isolation','customer_type':'finance'});response.raise_for_status();other=response.json()['workspace_id']
        try:
            self.client.post('/api/v1/auth/switch',json={'workspace_id':other}).raise_for_status();second=self.upload()
            report=self.client.get(f"/api/v1/documents/{second['id']}/duplicates",params={'version':second['version']});report.raise_for_status();self.assertEqual(report.json()['candidates'],[])
            self.assertEqual(self.client.get(f"/api/v1/documents/{first['id']}/duplicates",params={'version':first['version']}).status_code,404)
            self.assertEqual(self.client.post(f"/api/v1/documents/{second['id']}/duplicates/check",headers={'X-Workspace-ID':original},json={'version':second['version'],'fields':{}}).status_code,409)
            self.client.delete('/api/v1/documents/'+second['id']).raise_for_status()
            trashed=next(row for row in self.client.get('/api/v1/trash').json() if row['id']==second['id'])
            self.assertEqual(self.client.get(f"/api/v1/documents/{second['id']}/duplicates",params={'version':trashed['version']}).status_code,400)
        finally:self.client.post('/api/v1/auth/switch',json={'workspace_id':original}).raise_for_status()

    def test_viewers_can_compare_saved_invoices_but_cannot_submit_drafts(self):
        import sqlite3
        first=self.upload();user=self.client.get('/api/v1/auth/me').json();connection=sqlite3.connect(self.api.ROOT/'accounts.db')
        try:
            connection.execute("UPDATE memberships SET role='viewer' WHERE user_id=? AND workspace_id=?",(user['id'],user['workspace_id']));connection.commit()
            path=f"/api/v1/documents/{first['id']}/duplicates"
            self.assertEqual(self.client.get(path,params={'version':first['version']}).status_code,200)
            self.assertEqual(self.client.post(path+'/check',json={'version':first['version'],'fields':{}}).status_code,403)
        finally:
            connection.execute('UPDATE memberships SET role=? WHERE user_id=? AND workspace_id=?',(user['role'],user['id'],user['workspace_id']));connection.commit();connection.close()

    def test_gstin_draft_approval_legacy_and_export_gates(self):
        import json,sqlite3
        from contextlib import closing
        doc=self.upload();identifier=doc['id'];url=f'/api/v1/documents/{identifier}'
        payload={'version':doc['version'],'fields':{'gstin':'27AAPFU0939F1ZO'},'items':[],'approve':True}
        preview=self.client.post(url+'/review/validate',json={key:value for key,value in payload.items() if key!='approve'})
        self.assertEqual(preview.status_code,200,preview.text)
        check=next(c for c in preview.json()['review_checks']['items'] if c['code']=='gstin')
        self.assertEqual(check['status'],'error');self.assertEqual(check['fields'],['gstin'])
        self.assertEqual(self.client.patch(url+'/review',json=payload).status_code,400)
        current=next(d for d in self.client.get('/api/v1/documents').json() if d['id']==identifier)
        self.assertEqual(current['version'],doc['version']);self.assertEqual(current['result']['fields']['gstin']['value'],'')
        draft=self.client.patch(url+'/review',json={**payload,'approve':False});self.assertEqual(draft.status_code,200,draft.text)
        self.assertEqual(self.client.post(url+'/approve',json={'version':draft.json()['version']}).status_code,400)
        corrected=self.client.patch(url+'/review',json={**payload,'version':draft.json()['version'],'fields':{'gstin':'27AAPFU0939F1ZV'}})
        self.assertEqual(corrected.status_code,200,corrected.text)
        self.assertEqual(self.client.post('/api/v1/exports',json={'ids':[identifier]}).status_code,200)
        # Old approved records must not bypass new checks when exported.
        workspace=self.client.get('/api/v1/auth/me').json()['workspace_id']
        with closing(sqlite3.connect(self.api.ROOT/'workspaces'/workspace/'docupilot.db')) as c:
            data=corrected.json()['result'];data['fields']['gstin']['value']='27AAPFU0939F1ZO'
            c.execute('UPDATE documents SET result=? WHERE id=?',(json.dumps(data),identifier))
            c.commit()
        self.assertEqual(self.client.post('/api/v1/exports',json={'ids':[identifier]}).status_code,400)

    def test_unified_review_approves_fields_and_rows_as_one_version(self):
        doc=self.upload();identifier=doc['id']
        response=self.client.patch(f'/api/v1/documents/{identifier}/review',json={'version':doc['version'],'fields':{'supplier_name':'Corrected supplier','invoice_date':'2028-02-29'},'items':[{'description':'Paper','quantity':'2','unit_price':'500'}],'approve':True})
        self.assertEqual(response.status_code,200,response.text)
        saved=response.json()
        self.assertEqual(saved['status'],'approved');self.assertEqual(saved['version'],doc['version']+1)
        self.assertEqual(saved['result']['fields']['supplier_name']['confidence'],'Edited')
        self.assertEqual(saved['result']['fields']['supplier_name']['raw'],'Acme Supplies')
        self.assertEqual(saved['result']['line_items'][0]['description'],'Paper')
        self.assertEqual(saved['result']['review_checks']['error_count'],0)
        self.assertEqual(len(self.client.get(f'/api/v1/documents/{identifier}/revisions').json()),1)
        stale=self.client.patch(f'/api/v1/documents/{identifier}/review',json={'version':doc['version'],'fields':{},'items':[]})
        self.assertEqual(stale.status_code,409)
        self.assertEqual(self.client.post('/api/v1/exports',json={'ids':[identifier]}).status_code,200)

    def test_unified_review_failed_approval_keeps_saved_version_unchanged(self):
        doc=self.upload();identifier=doc['id']
        payload={'version':doc['version'],'fields':{'supplier_name':'Unsaved draft','invoice_date':'31/02/2026'},'items':[{'description':'Paper','quantity':'2','unit_price':'400'}],'approve':True}
        rejected=self.client.patch(f'/api/v1/documents/{identifier}/review',json=payload)
        self.assertEqual(rejected.status_code,400,rejected.text)
        checks=rejected.json()['detail']['review_checks']
        self.assertEqual(checks['error_count'],2)
        current=next(d for d in self.client.get('/api/v1/documents').json() if d['id']==identifier)
        self.assertEqual(current['version'],doc['version']);self.assertEqual(current['result']['line_items'],[])
        self.assertEqual(current['result']['fields']['supplier_name']['value'],'Acme Supplies')
        self.assertEqual(self.client.get(f'/api/v1/documents/{identifier}/revisions').json(),[])
        payload['fields']['invoice_date']='15/11/2026';payload['items'][0]['unit_price']='500'
        corrected=self.client.patch(f'/api/v1/documents/{identifier}/review',json=payload)
        self.assertEqual(corrected.status_code,200,corrected.text)
        self.assertEqual(corrected.json()['result']['review_checks']['error_count'],0)

    def test_review_checks_recalculate_for_legacy_edits_and_reject_extreme_amounts(self):
        doc=self.upload();identifier=doc['id']
        bad=self.client.patch(f'/api/v1/documents/{identifier}/fields',json={'version':doc['version'],'fields':{'invoice_date':'31/02/2026','invoice_total':'1200'}}).json()
        self.assertEqual(bad['result']['review_checks']['error_count'],2)
        self.assertEqual(self.client.post(f'/api/v1/documents/{identifier}/approve',json={'version':bad['version']}).status_code,400)
        fixed=self.client.patch(f'/api/v1/documents/{identifier}/fields',json={'version':bad['version'],'fields':{'invoice_date':'15/11/2026','invoice_total':'1180'}}).json()
        self.assertEqual(fixed['result']['review_checks']['error_count'],0)
        self.assertFalse(any('does not equal' in flag for flag in fixed['result']['validation_flags']))
        response=self.client.patch(f'/api/v1/documents/{identifier}/review',json={'version':fixed['version'],'fields':{'invoice_total':'1e999999999999999999'},'items':[]})
        self.assertEqual(response.status_code,400,response.text)
        self.assertTrue(any(c['code']=='amounts' and c['status']=='error' for c in response.json()['detail']['review_checks']['items']))

    def test_production_csp_supports_local_pdf_preview_resources(self):
        from unittest.mock import patch
        from fastapi import FastAPI
        from apps.api.hardening import install_hardening
        with patch.dict(os.environ,{'DOCUPILOT_ENV':'production','COOKIE_SECURE':'1','ALLOWED_ORIGINS':'https://app.example.invalid','ALLOWED_HOSTS':'app.example.invalid','OBJECT_STORAGE':'local'}):
            app=FastAPI()
            @app.get('/')
            def index():return {'ok':True}
            install_hardening(app)
            with TestClient(app,base_url='https://app.example.invalid') as client:
                response=client.get('/');self.assertEqual(response.status_code,200)
                policy=response.headers['Content-Security-Policy']
                self.assertIn("worker-src 'self'",policy)
                self.assertIn("'wasm-unsafe-eval'",policy)
                self.assertNotIn("'unsafe-eval'",policy)
                self.assertIn("font-src 'self' blob: data:",policy)

    def test_source_evidence_retains_the_correct_page_and_display_region(self):
        pdf=fitz.open();cover=pdf.new_page();cover.insert_text((60,60),'Supporting document. Invoice details follow on the next page.')
        page=pdf.new_page();page.insert_text((100,200),'Supplier: Evidence Supplies\nInvoice No: EVD-001\nDate: 15-11-2026\nSubtotal: 1000.00\nTotal Tax: 180.00\nGrand Total: 1180.00')
        page.set_cropbox(fitz.Rect(40,50,550,760));page.set_rotation(90)
        response=self.client.post('/api/v1/documents',files={'file':('evidence.pdf',pdf.tobytes(),'application/pdf')});pdf.close()
        response.raise_for_status();doc=next(d for d in self.client.get('/api/v1/documents').json() if d['id']==response.json()['id'])
        self.assertEqual(doc['status'],'review_required',doc.get('error'))
        evidence=doc['result']['fields']['invoice_total']['evidence'][0]
        self.assertEqual(evidence['page'],2);self.assertEqual(evidence['source'],'native')
        self.assertTrue(all(0<=value<=1 for value in evidence['display_bbox']))
        self.assertLess(evidence['display_bbox'][0],evidence['display_bbox'][2])

    def test_stale_tab_cannot_upload_into_new_active_workspace(self):
        original=self.client.get('/api/v1/auth/me').json()['workspace_id']
        created=self.client.post('/api/v1/auth/workspaces',json={'name':'Tab isolation target'}).json()['workspace_id']
        self.client.post('/api/v1/auth/switch',json={'workspace_id':created}).raise_for_status()
        try:
            response=self.client.post('/api/v1/documents',headers={'X-Workspace-ID':original},files={'file':('stale.pdf',self.fixture(),'application/pdf')})
            self.assertEqual(response.status_code,409,response.text)
            self.assertEqual(response.json()['code'],'workspace_changed')
            self.assertEqual(self.client.get('/api/v1/documents').json(),[])
            self.assertEqual(self.client.get('/api/v1/usage').json()['pages_uploaded'],0)
        finally:self.client.post('/api/v1/auth/switch',json={'workspace_id':original})

if __name__=='__main__': unittest.main()
