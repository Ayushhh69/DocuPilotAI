import hashlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
import uuid
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch,MagicMock

from apps.api import schema,storage_audit
from apps.api.artifact_integrity import record,read
from apps.api.object_store import ArtifactStore,StorageError
from apps.api.service_lock import service_lock

class StorageAuditTests(unittest.TestCase):
    def setUp(self):
        self.environment=patch.dict(os.environ,{'DATABASE_URL':'','DOCUPILOT_ENV':'development','DOCUPILOT_SCHEMA_MODE':'auto','OBJECT_STORAGE':'local','S3_BUCKET':''});self.environment.start()
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)/'data';self.workspace=uuid.uuid4().hex
        self.path=self.root/'workspaces'/self.workspace;schema.upgrade_scope(self.root,'accounts');schema.upgrade_scope(self.path,'workspace')
        connection=sqlite3.connect(self.root/'accounts.db')
        try:
            with connection:connection.execute('INSERT INTO organizations VALUES(?,?,?,?,?)',(self.workspace,'PRIVATE-workspace','finance',self.workspace,1))
        finally:connection.close()
        self.store=ArtifactStore(self.path);self.original=str(uuid.uuid4());self.export=str(uuid.uuid4())+'.csv'
        connection=sqlite3.connect(self.path/'docupilot.db')
        try:
            with connection:
                connection.execute('INSERT INTO documents(id,name,status,object_backend) VALUES(?,?,?,?)',(self.original,'PRIVATE-invoice.pdf','approved','local'))
                connection.execute('INSERT INTO exports(id,format,count,object_backend) VALUES(?,?,?,?)',(self.export[:-4],'csv',1,'local'))
                for name in (self.original,self.export):
                    content=b'example stored artifact';self.store.put(name,content,'application/octet-stream');record(connection,name,'local',content,'now')
        finally:connection.close()

    def tearDown(self):self.temp.cleanup();self.environment.stop()

    def test_healthy_audit_checks_new_originals_and_exports_without_changing_database_or_files(self):
        before={path.name:hashlib.sha256(path.read_bytes()).hexdigest() for path in self.path.iterdir()}
        report=storage_audit.audit_workspace(self.root,self.workspace)
        self.assertTrue(report['healthy']);self.assertTrue(report['complete']);self.assertEqual(report['counts'],{'verified':2})
        self.assertFalse(report['deletion_authorized']);self.assertEqual(report['consistency'],'offline-local')
        self.assertEqual(before,{path.name:hashlib.sha256(path.read_bytes()).hexdigest() for path in self.path.iterdir()})

    def test_corruption_missing_objects_and_legacy_bytes_are_distinct_and_never_backfilled(self):
        (self.path/self.original).write_bytes(b'changed stored artifact')
        report=storage_audit.audit_workspace(self.root,self.workspace)
        self.assertEqual(report['counts']['unavailable_or_invalid'],1);self.assertFalse(report['healthy'])
        (self.path/self.original).unlink();report=storage_audit.audit_workspace(self.root,self.workspace)
        self.assertEqual(report['counts']['missing'],1)
        self.store.put(self.original,b'legacy bytes','application/pdf')
        connection=sqlite3.connect(self.path/'docupilot.db')
        try:
            with connection:
                connection.execute('DELETE FROM artifact_integrity WHERE name=?',(self.original,))
                connection.execute('INSERT INTO legacy_artifacts VALUES(?,?)',(self.original,'local'))
            report=storage_audit.audit_workspace(self.root,self.workspace)
            self.assertEqual(report['counts']['legacy_unverified'],1);self.assertFalse(report['healthy'])
            self.assertIsNone(connection.execute('SELECT name FROM artifact_integrity WHERE name=?',(self.original,)).fetchone())
        finally:connection.close()

    def test_unreferenced_objects_and_fingerprints_are_reported_without_deletion_or_original_names(self):
        orphan=str(uuid.uuid4());self.store.put(orphan,b'orphan','application/pdf')
        connection=sqlite3.connect(self.path/'docupilot.db')
        try:
            with connection:record(connection,orphan,'local',b'orphan','now')
        finally:connection.close()
        (self.path/'PRIVATE-sensitive-name.txt').write_text('PRIVATE',encoding='utf-8')
        report=storage_audit.audit_workspace(self.root,self.workspace)
        self.assertEqual(report['counts']['unreferenced_observed'],1);self.assertEqual(report['counts']['unreferenced_fingerprint'],1)
        self.assertEqual(report['counts']['unrecognized_entry'],1);self.assertNotIn('PRIVATE',json.dumps(report))
        self.assertEqual((self.path/orphan).read_bytes(),b'orphan');self.assertFalse(report['deletion_authorized'])

    def test_active_local_service_and_unregistered_or_missing_roots_are_refused(self):
        with service_lock(self.root,'api'):
            with self.assertRaisesRegex(RuntimeError,'api service'):storage_audit.audit_workspace(self.root,self.workspace)
        with self.assertRaisesRegex(storage_audit.AuditError,'not registered'):storage_audit.audit_workspace(self.root,uuid.uuid4().hex)
        missing=self.root/'not-present'
        with self.assertRaises(storage_audit.AuditError):storage_audit.audit_workspace(missing,self.workspace)
        self.assertFalse(missing.exists())

    def test_pending_purge_is_not_classified_as_an_unexpected_missing_original(self):
        connection=sqlite3.connect(self.path/'docupilot.db')
        try:
            with connection:connection.execute("UPDATE documents SET status='purging' WHERE id=?",(self.original,))
        finally:connection.close()
        (self.path/self.original).unlink()
        report=storage_audit.audit_workspace(self.root,self.workspace)
        self.assertEqual(report['counts']['pending_deletion'],1);self.assertNotIn('missing',report['counts'])

    def test_failed_remote_inventory_never_claims_a_complete_clean_audit(self):
        client=MagicMock();client.get_paginator.side_effect=RuntimeError('PRIVATE-provider-error')
        with patch.dict(os.environ,{'S3_BUCKET':'synthetic-bucket'}),patch.object(ArtifactStore,'client',return_value=client):
            report=storage_audit.audit_workspace(self.root,self.workspace)
        self.assertFalse(report['complete']);self.assertFalse(report['healthy']);self.assertEqual(report['counts']['remote_inventory_unavailable'],1)
        self.assertNotIn('PRIVATE',json.dumps(report))

    def test_report_creation_is_exclusive_and_outside_the_data_directory(self):
        destination=Path(self.temp.name)/'report.json'
        arguments=['storage_audit','--root',str(self.root),'--workspace',self.workspace,'--report',str(destination)]
        with patch('sys.argv',arguments),redirect_stdout(io.StringIO()):self.assertEqual(storage_audit.main(),0)
        before=destination.read_bytes();self.assertEqual(json.loads(before)['counts'],{'verified':2})
        with patch('sys.argv',arguments),redirect_stdout(io.StringIO()):self.assertEqual(storage_audit.main(),1)
        self.assertEqual(destination.read_bytes(),before)
        with patch('sys.argv',arguments[:-1]+[str(self.root/'report.json')]),self.assertRaises(SystemExit):storage_audit.main()
        self.assertFalse((self.root/'report.json').exists())

    def test_local_reads_are_bounded_and_trusted_metadata_cannot_be_silently_ignored(self):
        oversized=str(uuid.uuid4())
        with (self.path/oversized).open('wb') as target:target.truncate(32*1024*1024+1)
        with self.assertRaisesRegex(StorageError,'download limit'):self.store.read(oversized)
        metadata={'object_backend':'s3','sha256':'0'*64,'size':1}
        with self.assertRaisesRegex(StorageError,'metadata is invalid'):read(self.store,self.original,'local',metadata)

    def test_details_are_bounded_while_all_fingerprint_findings_are_counted(self):
        connection=sqlite3.connect(self.path/'docupilot.db')
        try:
            with connection:
                for _ in range(1001):record(connection,str(uuid.uuid4()),'local',b'unreferenced','now')
        finally:connection.close()
        report=storage_audit.audit_workspace(self.root,self.workspace)
        self.assertEqual(report['counts']['unreferenced_fingerprint'],1001);self.assertEqual(len(report['findings']),1000)
        self.assertTrue(report['details_truncated']);self.assertTrue(report['complete'])
