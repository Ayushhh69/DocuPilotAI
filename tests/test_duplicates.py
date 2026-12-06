import json
import sqlite3
import unittest
from unittest.mock import patch
from apps.api.duplicates import find_candidates

class DuplicateTests(unittest.TestCase):
    def setUp(self):
        self.database=sqlite3.connect(':memory:');self.database.row_factory=sqlite3.Row
        self.database.execute('CREATE TABLE documents(id TEXT,name TEXT,mime TEXT,created TEXT,status TEXT,version INTEGER,result TEXT)')
        self.environment=patch('apps.api.duplicates.postgres',return_value=False);self.environment.start()

    def tearDown(self):self.database.close();self.environment.stop()

    def add(self,id,**fields):
        status=fields.pop('status','review_required')
        result={'fields':{key:{'value':value} for key,value in fields.items()},'currency':'INR','line_items':[{'description':'This data must not appear in comparison metadata'}]}
        self.database.execute('INSERT INTO documents VALUES(?,?,?,?,?,?,?)',(id,id+'.pdf','application/pdf','2026-11-17',status,2,json.dumps(result)))

    def test_normalizes_case_spacing_and_compatibility_but_preserves_number_punctuation(self):
        self.add('match',supplier_name='ACME  Supplies',invoice_number='A-01')
        self.add('different-number',supplier_name='ACME Supplies',invoice_number='A01')
        self.add('other-supplier',supplier_name='Another supplier',invoice_number='A-01')
        report=find_candidates(self.database,'current',{'supplier_name':'  ＡＣＭＥ Supplies ','invoice_number':'a-01'})
        self.assertEqual([row['id'] for row in report['candidates']],['match'])
        self.assertEqual(report['candidates'][0]['reason'],'supplier_and_number')
        self.assertNotIn('line_items',report['candidates'][0])

    def test_valid_gstin_can_match_a_different_supplier_label_and_invalid_gstin_cannot(self):
        self.add('same-registration',supplier_name='Another trading name',gstin='27AAPFU0939F1ZV',invoice_number='GST-2')
        self.add('invalid-registration',gstin='27AAPFU0939F1ZO',invoice_number='GST-2')
        report=find_candidates(self.database,'current',{'gstin':'27aapfu0939f1zv','invoice_number':'gst-2'})
        self.assertEqual([row['id'] for row in report['candidates']],['same-registration'])
        self.assertEqual(report['candidates'][0]['reason'],'gstin_and_number')
        self.assertFalse(find_candidates(self.database,'current',{'gstin':'27AAPFU0939F1ZO','invoice_number':'GST-2'})['ready'])

    def test_excludes_self_and_inactive_records_and_requires_identity(self):
        values={'supplier_name':'Acme','invoice_number':'DUP-1'}
        for id,status in [('current','approved'),('trash','deleted'),('purge','purging'),('gone','purged'),('working','processing'),('match','approved')]:self.add(id,status=status,**values)
        report=find_candidates(self.database,'current',values)
        self.assertEqual([row['id'] for row in report['candidates']],['match'])
        self.assertFalse(find_candidates(self.database,'current',{'supplier_name':'Acme'})['ready'])
        self.assertFalse(find_candidates(self.database,'current',{'invoice_number':'DUP-1'})['ready'])

    def test_different_dates_amounts_and_gstins_remain_visible_for_human_comparison(self):
        self.add('candidate',supplier_name='Acme',invoice_number='REUSED',invoice_date='2025-11-17',invoice_total='12.34',gstin='27AAPFU0939F1ZV')
        report=find_candidates(self.database,'current',{'supplier_name':'Acme','invoice_number':'REUSED','invoice_date':'2026-11-17','invoice_total':'88'})
        self.assertEqual(report['candidates'][0]['invoice_total'],'12.34')
        self.assertEqual(report['candidates'][0]['invoice_date'],'2025-11-17')
        self.assertEqual(report['candidates'][0]['gstin'],'27AAPFU0939F1ZV')

if __name__=='__main__':unittest.main()
