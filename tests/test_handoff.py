import io
import json
import unittest
import zipfile
from fastapi import HTTPException
from apps.api.handoff import source_name,build

class HandoffTests(unittest.TestCase):
    def test_source_paths_are_safe_unique_and_bounded(self):
        names=['../../invoice.pdf','C:\\private\\invoice.pdf','...pdf','\u202e'+'文'*120+'.pdf']
        paths=[source_name(index,name,'application/pdf') for index,name in enumerate(names,1)]
        self.assertEqual(len(paths),len(set(paths)))
        for path in paths:
            self.assertTrue(path.startswith('originals/'));self.assertEqual(path.count('/'),1)
            self.assertNotIn('\\',path);self.assertNotIn('\u202e',path);self.assertLess(len(path.encode('utf-8')),150)
        with self.assertRaises(HTTPException):source_name(1,'invoice.html','text/html')

    def test_raw_content_budget_is_enforced_even_for_compressible_sources(self):
        row={'id':'one','name':'invoice.pdf','mime':'application/pdf','result':json.dumps({'fields':{}}),'version':1}
        with self.assertRaisesRegex(HTTPException,'32 MB content limit'):
            build([row],b'csv',lambda row:(b'0'*4096,'database-verified'),{},limit=128)
