import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from contextlib import contextmanager

@contextmanager
def connect(file):
    conn=sqlite3.connect(file)
    try:
        with conn:yield conn
    finally:conn.close()

from unittest.mock import patch
from apps.api import schema
from apps.api.service_lock import service_lock


class SchemaTests(unittest.TestCase):
    def setUp(self):
        self.environment=patch.dict(os.environ,{},clear=False);self.environment.start()
        for key in ('DATABASE_URL','DOCUPILOT_SCHEMA_MODE','DOCUPILOT_ENV'):os.environ.pop(key,None)
        self.temporary=tempfile.TemporaryDirectory();self.root=Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup();self.environment.stop()

    def legacy_accounts(self):
        with connect(self.root/'accounts.db') as conn:
            conn.executescript("CREATE TABLE users(id TEXT PRIMARY KEY,email TEXT UNIQUE,password TEXT,salt TEXT,workspace TEXT);CREATE TABLE sessions(token TEXT PRIMARY KEY,user_id TEXT,expires REAL);")
            conn.execute('INSERT INTO users VALUES(?,?,?,?,?)',('abc','legacy@example.invalid','unchanged-hash','unchanged-salt','Legacy workspace'))
            conn.execute('INSERT INTO sessions VALUES(?,?,?)',('session','abc',9999999999))

    def test_read_only_plan_and_production_fail_closed(self):
        root=self.root/'absent'
        self.assertEqual(schema.status_scope(root,'accounts')['status'],'uninitialized')
        self.assertFalse(schema.at_head(root,'accounts'));self.assertFalse(root.exists())
        with patch.dict(os.environ,{'DOCUPILOT_ENV':'production'}):
            with self.assertRaises(schema.SchemaError):schema.ensure_scope(root,'accounts')
            self.assertFalse(root.exists())
            schema.ensure_scope(root,'workspace',provision=True)
            self.assertTrue(schema.at_head(root,'workspace'))
        with patch.dict(os.environ,{'DOCUPILOT_ENV':'production','DOCUPILOT_SCHEMA_MODE':'auto'}):
            with self.assertRaises(schema.SchemaError):schema.mode()

    def test_legacy_accounts_preserve_identity_and_backfill_scope(self):
        self.legacy_accounts();schema.upgrade_scope(self.root,'accounts')
        with connect(self.root/'accounts.db') as conn:
            self.assertEqual(conn.execute('SELECT password,salt,email_verified FROM users').fetchone(),('unchanged-hash','unchanged-salt',0))
            self.assertEqual(conn.execute('SELECT workspace_id FROM sessions').fetchone()[0],'abc')
            self.assertEqual(conn.execute('SELECT role FROM memberships').fetchone()[0],'owner')
            self.assertEqual(conn.execute('SELECT name FROM organizations').fetchone()[0],'Legacy workspace')
            before=conn.execute('SELECT * FROM schema_migration_log ORDER BY revision').fetchall()
        schema.upgrade_scope(self.root,'accounts')
        with connect(self.root/'accounts.db') as conn:self.assertEqual(conn.execute('SELECT * FROM schema_migration_log ORDER BY revision').fetchall(),before)

    def test_legacy_workspace_keeps_documents_and_queues_stranded_jobs_once(self):
        with connect(self.root/'docupilot.db') as conn:
            conn.executescript("CREATE TABLE documents(id TEXT PRIMARY KEY,name TEXT,mime TEXT,pages INTEGER,status TEXT,created TEXT,result TEXT,version INTEGER DEFAULT 1,error TEXT);CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT);")
            conn.execute('INSERT INTO documents(id,name,status,result,version) VALUES(?,?,?,?,?)',('doc','invoice.pdf','processing','{"source":"preserved"}',7))
            conn.execute('INSERT INTO settings VALUES(?,?)',('theme','dark'))
        for _ in range(2):schema.upgrade_scope(self.root,'workspace')
        with connect(self.root/'docupilot.db') as conn:
            self.assertEqual(conn.execute('SELECT result,version,object_backend FROM documents').fetchone(),('{"source":"preserved"}',7,'local'))
            self.assertEqual(conn.execute('SELECT value FROM settings').fetchone()[0],'dark')
            self.assertEqual(conn.execute('SELECT document_id,state FROM jobs').fetchall(),[('doc','queued')])

    def test_failed_revision_rolls_back_ddl_data_and_version(self):
        self.legacy_accounts()
        original=schema.command.upgrade
        def fail_after_upgrade(*args,**kwargs):
            original(*args,**kwargs)
            raise RuntimeError('injected failure')
        with patch.object(schema.command,'upgrade',side_effect=fail_after_upgrade):
            with self.assertRaisesRegex(RuntimeError,'injected failure'):schema.upgrade_scope(self.root,'accounts')
        with connect(self.root/'accounts.db') as conn:
            self.assertEqual({row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")},{'users','sessions'})
            self.assertEqual(len(conn.execute('PRAGMA table_info(users)').fetchall()),5)
            self.assertEqual(conn.execute('SELECT password FROM users').fetchone()[0],'unchanged-hash')

    def test_unknown_legacy_layout_rolls_back(self):
        with connect(self.root/'accounts.db') as conn:conn.execute('CREATE TABLE unexpected(secret TEXT)')
        with self.assertRaisesRegex(RuntimeError,'Unrecognized tables'):schema.upgrade_scope(self.root,'accounts')
        with connect(self.root/'accounts.db') as conn:self.assertEqual(conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(),[('unexpected',)])

    def test_changed_ledger_future_revision_and_missing_index_fail_closed(self):
        schema.upgrade_scope(self.root,'accounts')
        with connect(self.root/'accounts.db') as conn:conn.execute("UPDATE schema_migration_log SET checksum='tampered' WHERE revision=?",(schema.HEAD,))
        self.assertIn('checksum',schema.status_scope(self.root,'accounts')['errors'][0])
        with connect(self.root/'accounts.db') as conn:
            conn.execute('UPDATE schema_migration_log SET checksum=? WHERE revision=?',(schema.checksums()[schema.HEAD],schema.HEAD))
            conn.execute("UPDATE alembic_version SET version_num='future_revision'")
        self.assertIn('unknown',schema.status_scope(self.root,'accounts')['errors'][0]);self.assertFalse(schema.at_head(self.root,'accounts'))
        with connect(self.root/'accounts.db') as conn:
            conn.execute('UPDATE alembic_version SET version_num=?',(schema.HEAD,));conn.execute('DROP INDEX ix_sessions_expiry')
        self.assertEqual(schema.status_scope(self.root,'accounts')['status'],'incompatible')

    def test_reversible_index_revision_and_scope_isolation(self):
        for kind in ('accounts','workspace'):schema.upgrade_scope(self.root,kind)
        schema.upgrade_scope(self.root,'workspace','20261115_01',downgrade=True)
        self.assertFalse(schema.at_head(self.root,'workspace'));self.assertTrue(schema.at_head(self.root,'accounts'))
        self.assertEqual([item['revision'] for item in schema.status_scope(self.root,'workspace')['pending']],['20261115_02','20261115_03','20261116_04','20261117_05',schema.HEAD])
        schema.upgrade_scope(self.root,'workspace');self.assertTrue(schema.at_head(self.root,'workspace'))

    def test_offline_upgrade_respects_service_lock(self):
        with service_lock(self.root,'worker'):
            with self.assertRaisesRegex(RuntimeError,'worker service'):schema.upgrade_all(self.root)
        self.assertFalse((self.root/'accounts.db').exists())

    def test_legacy_wrong_types_or_missing_email_uniqueness_are_refused(self):
        with connect(self.root/'accounts.db') as conn:
            conn.execute('CREATE TABLE users(id TEXT PRIMARY KEY,email TEXT,password TEXT,salt TEXT,workspace TEXT)')
        with self.assertRaisesRegex(RuntimeError,'email uniqueness'):schema.upgrade_scope(self.root,'accounts')
        with connect(self.root/'accounts.db') as conn:
            conn.execute('DROP TABLE users')
            conn.execute('CREATE TABLE users(id TEXT PRIMARY KEY,email TEXT UNIQUE,password TEXT,salt TEXT,workspace TEXT,email_verified TEXT)')
        with self.assertRaisesRegex(RuntimeError,'column type'):schema.upgrade_scope(self.root,'accounts')

    def test_active_job_predicate_corruption_is_detected(self):
        schema.upgrade_scope(self.root,'workspace')
        with connect(self.root/'docupilot.db') as conn:
            conn.execute('DROP INDEX one_active_job')
            conn.execute("CREATE UNIQUE INDEX one_active_job ON jobs(document_id) WHERE state='finished'")
        self.assertIn('predicate',schema.status_scope(self.root,'workspace')['errors'][0])

    def test_auth_limit_upgrade_types_index_and_populated_rollback_guard(self):
        schema.upgrade_scope(self.root,'accounts','20261115_03')
        with connect(self.root/'accounts.db') as conn:
            conn.execute("INSERT INTO users(id,email,password,salt,workspace) VALUES('owner','owner@example.invalid','hash','salt','Original')")
        schema.upgrade_scope(self.root,'accounts')
        with connect(self.root/'accounts.db') as conn:
            self.assertEqual(conn.execute('SELECT workspace,password FROM users').fetchone(),('Original','hash'))
            conn.execute("INSERT INTO auth_rate_limits VALUES('key',60,2,120)")
        with self.assertRaisesRegex(RuntimeError,'populated'):schema.upgrade_scope(self.root,'accounts','20261115_03',downgrade=True)
        self.assertTrue(schema.at_head(self.root,'accounts'))
        with connect(self.root/'accounts.db') as conn:conn.execute('DROP INDEX ix_auth_rate_limits_expiry')
        self.assertIn('expiry index',schema.status_scope(self.root,'accounts')['errors'][0])
        with connect(self.root/'accounts.db') as conn:
            conn.execute('CREATE INDEX ix_auth_rate_limits_expiry ON auth_rate_limits(expires)')
            conn.execute('ALTER TABLE auth_rate_limits RENAME TO old_limits')
            conn.execute('CREATE TABLE auth_rate_limits(bucket_key TEXT PRIMARY KEY,window_start TEXT NOT NULL,hits INTEGER NOT NULL,expires FLOAT NOT NULL)')
            conn.execute('DROP TABLE old_limits')
        self.assertIn('columns do not match',schema.status_scope(self.root,'accounts')['errors'][0])

    def test_integrity_upgrade_preserves_legacy_rows_without_backfill_and_guards_populated_rollback(self):
        schema.upgrade_scope(self.root,'workspace','20261116_04')
        with connect(self.root/'docupilot.db') as connection:
            connection.execute("INSERT INTO documents(id,name,status) VALUES('legacy','Old invoice','approved')")
        schema.upgrade_scope(self.root,'workspace')
        with connect(self.root/'docupilot.db') as connection:
            self.assertEqual(connection.execute('SELECT COUNT(*) FROM artifact_integrity').fetchone()[0],0)
            self.assertEqual(connection.execute('SELECT name,status FROM documents').fetchone(),('Old invoice','approved'))
            self.assertEqual(connection.execute('SELECT name FROM legacy_artifacts').fetchone(),('legacy',))
        with self.assertRaisesRegex(RuntimeError,'Legacy artifact enrollments'):schema.upgrade_scope(self.root,'workspace','20261117_05',downgrade=True)
        with connect(self.root/'docupilot.db') as connection:
            connection.execute('DELETE FROM legacy_artifacts')
        schema.upgrade_scope(self.root,'workspace','20261116_04',downgrade=True)
        schema.upgrade_scope(self.root,'workspace')
        with connect(self.root/'docupilot.db') as connection:
            connection.execute('DELETE FROM legacy_artifacts')
            connection.execute('INSERT INTO artifact_integrity VALUES(?,?,?,?,?)',('legacy','local','0'*64,42,'now'))
        with self.assertRaisesRegex(RuntimeError,'Populated artifact fingerprints'):schema.upgrade_scope(self.root,'workspace','20261116_04',downgrade=True)
        self.assertTrue(schema.at_head(self.root,'workspace'))

    def test_backup_restore_keeps_revision_ledgers_and_invalidates_sessions(self):
        from apps.api.backup import create,restore
        source=self.root/'source';source.mkdir()
        schema.upgrade_scope(source,'accounts')
        with connect(source/'accounts.db') as conn:
            conn.execute("INSERT INTO sessions(token,user_id,expires,workspace_id) VALUES('old','user',9999999999,'user')")
        workspace=source/'workspaces'/'tenant';schema.upgrade_scope(workspace,'workspace')
        create(source,self.root/'snapshot');restore(self.root/'snapshot',self.root/'restored')
        restored=self.root/'restored'
        self.assertTrue(schema.ready(restored))
        self.assertTrue(all(item['status']=='current' for item in schema.status_all(restored)))
        with connect(restored/'accounts.db') as conn:self.assertEqual(conn.execute('SELECT COUNT(*) FROM sessions').fetchone()[0],0)


if __name__=='__main__':unittest.main()

