import sqlite3
import tempfile
import unittest
from pathlib import Path
from apps.api.backup import create,validate,restore
from apps.api.service_lock import service_lock
from apps.api.health import check

class OperationsTests(unittest.TestCase):
    def fixture(self,source):
        source.mkdir()
        c=sqlite3.connect(source/'accounts.db')
        with c:c.executescript('''CREATE TABLE sessions(token TEXT);INSERT INTO sessions VALUES('old-session');CREATE TABLE account_tokens(used INTEGER);INSERT INTO account_tokens VALUES(0);CREATE TABLE invitations(accepted INTEGER);INSERT INTO invitations VALUES(0);''')
        c.close()
        workspace=source/'workspaces'/'tenant-a'
        workspace.mkdir(parents=True)
        (workspace/'original-invoice').write_bytes(b'%PDF-test-fixture')

    def test_snapshot_restore_integrity_and_session_invalidation(self):
        with tempfile.TemporaryDirectory() as temporary:
            base=Path(temporary);source=base/'data';snapshot=base/'snapshot';destination=base/'restored'
            self.fixture(source)
            self.assertEqual(create(source,snapshot)['files'],2)
            self.assertTrue(validate(snapshot))
            restore(snapshot,destination)
            self.assertEqual((destination/'workspaces/tenant-a/original-invoice').read_bytes(),b'%PDF-test-fixture')
            c=sqlite3.connect(destination/'accounts.db')
            try:
                self.assertEqual(c.execute('SELECT COUNT(*) FROM sessions').fetchone()[0],0)
                self.assertEqual(c.execute('SELECT used FROM account_tokens').fetchone()[0],1)
                self.assertEqual(c.execute('SELECT accepted FROM invitations').fetchone()[0],1)
            finally:c.close()
            with self.assertRaises(ValueError):restore(snapshot,destination)
            (snapshot/'workspaces/tenant-a/original-invoice').write_bytes(b'tampered')
            with self.assertRaises(ValueError):validate(snapshot)

    def test_snapshot_refuses_running_service_and_nested_destination(self):
        with tempfile.TemporaryDirectory() as temporary:
            base=Path(temporary);source=base/'data'
            self.fixture(source)
            with service_lock(source,'api'):
                with self.assertRaises(RuntimeError):create(source,base/'backup')
            with service_lock(source,'worker'):
                with self.assertRaises(RuntimeError):create(source,base/'backup')
            with self.assertRaises(ValueError):create(source,source/'nested')

    def test_readiness_detects_missing_worker(self):
        with tempfile.TemporaryDirectory() as temporary:
            source=Path(temporary)/'data';self.fixture(source)
            self.assertFalse(check(source)['worker'])
            (source/'worker.heartbeat').touch()
            checks=check(source)
            self.assertTrue(checks['worker'])
            self.assertTrue(checks['database'])
            self.assertTrue(checks['storage_writable'])

if __name__=='__main__':unittest.main()
