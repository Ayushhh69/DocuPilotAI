import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from apps.api import schema

class UploadMigrationTests(unittest.TestCase):
    def test_upgrade_existing_database_and_preserve_receipts_on_unsafe_downgrade(self):
        with tempfile.TemporaryDirectory() as temporary,patch.dict(os.environ,{},clear=False):
            os.environ.pop('DATABASE_URL',None);root=Path(temporary)
            schema.upgrade_scope(root,'workspace','20261115_02')
            self.assertEqual(schema.status_scope(root,'workspace')['pending'][0]['revision'],'20261115_03')
            schema.upgrade_scope(root,'workspace')
            conn=sqlite3.connect(root/'docupilot.db')
            try:
                conn.execute("INSERT INTO upload_receipts VALUES('key','doc','hash','2026-11-15')");conn.commit()
                with self.assertRaisesRegex(RuntimeError,'cannot be dropped'):schema.upgrade_scope(root,'workspace','20261115_02',downgrade=True)
                self.assertEqual(conn.execute('SELECT document_id FROM upload_receipts').fetchone()[0],'doc')
                self.assertTrue(schema.at_head(root,'workspace'))
            finally:conn.close()

if __name__=='__main__':unittest.main()
