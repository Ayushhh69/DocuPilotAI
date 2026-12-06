import unittest
from apps.api.review_checks import amount,invoice_date,review_checks,gstin_check

def result(**overrides):
    fields={'supplier_name':'Acme','invoice_number':'INV-1','invoice_date':'2026-11-15','subtotal':'1000','tax':'180','invoice_total':'1180'}
    fields.update(overrides)
    return {'fields':{key:{'value':value} for key,value in fields.items()},'line_items':[]}

class ReviewCheckTests(unittest.TestCase):
    def test_gstin_known_vector_case_and_single_character_errors(self):
        # Published python-stdnum GSTIN example; no registry data is queried.
        value='27AAPFU0939F1ZV'
        self.assertEqual(gstin_check(value),value)
        self.assertEqual(gstin_check('  '+value.lower()+'  '),value)
        alphabet='0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'
        for index,character in enumerate(value):
            for replacement in alphabet:
                if replacement==character:continue
                with self.assertRaises(ValueError,msg=f'{index}:{replacement}'):
                    gstin_check(value[:index]+replacement+value[index+1:])

    def test_gstin_format_rejects_unicode_separators_and_wrong_length(self):
        for value in ('','27AAPFU0939F1Z','27AAPFU0939F1ZVV','27AAPFU0939F1Z!','27-AAPFU0939F1ZV','２7AAPFU0939F1ZV','27AAPFU0939F1Zſ','27AAPFU0939F1Z\nV'):
            with self.assertRaises(ValueError,msg=value):gstin_check(value)

    def test_gstin_checks_are_optional_preserve_original_and_explain_limits(self):
        invoice=result(gstin='27AAPFU0939F1ZO')
        check=next(c for c in review_checks(invoice)['items'] if c['code']=='gstin')
        self.assertEqual(check['status'],'error');self.assertEqual(check['fields'],['gstin'])
        self.assertEqual(invoice['fields']['gstin']['value'],'27AAPFU0939F1ZO')
        invoice['fields']['gstin']['value']='27aapfu0939f1zv'
        check=next(c for c in review_checks(invoice)['items'] if c['code']=='gstin')
        self.assertEqual(check['status'],'pass');self.assertIn('have not been verified',check['message'])
        self.assertEqual(invoice['fields']['gstin']['value'],'27aapfu0939f1zv')
        invoice['fields']['gstin']['value']=' '
        checks=review_checks(invoice);self.assertEqual(checks['error_count'],0)
        self.assertEqual(next(c for c in checks['items'] if c['code']=='gstin')['status'],'info')

    def test_calendar_formats_and_leap_days(self):
        self.assertEqual(invoice_date('29/02/2028').isoformat(),'2028-02-29')
        self.assertEqual(invoice_date('15.11.2026').isoformat(),'2026-11-15')
        self.assertEqual(invoice_date('2026-11-15').day,15)
        for value in ('29/02/2026','31-04-2026','15/11/26','11/15/2026','2026-00-01','0000-01-01','2026/11/15','15/11-2026'):
            with self.assertRaises(ValueError,msg=value):invoice_date(value)

    def test_amount_bounds_reject_exponents_nonfinite_and_negative_values(self):
        for value in ('1e999999999999','NaN','Infinity','-2','1,000.00','100000000000000','0.12345',''):
            with self.assertRaises(ValueError,msg=value):amount(value)
        self.assertEqual(str(amount('99999999999999.1234')),'99999999999999.1234')

    def test_checks_update_after_correction_and_do_not_treat_missing_items_as_a_pass(self):
        bad=review_checks(result(invoice_date='31/02/2026',invoice_total='1200'))
        self.assertEqual(bad['error_count'],2)
        good=review_checks(result())
        self.assertEqual(good['error_count'],0)
        self.assertEqual(next(c for c in good['items'] if c['code']=='items')['status'],'info')
        self.assertEqual(good['required_completed'],4)

    def test_line_items_need_subtotal_and_must_reconcile(self):
        invoice=result();invoice['line_items']=[{'description':'Paper','quantity':'2','unit_price':'500'}]
        self.assertEqual(review_checks(invoice)['error_count'],0)
        invoice['line_items'][0]['unit_price']='400'
        self.assertEqual(next(c for c in review_checks(invoice)['items'] if c['code']=='items')['status'],'error')
        invoice['fields']['subtotal']['value']=''
        self.assertEqual(next(c for c in review_checks(invoice)['items'] if c['code']=='items')['status'],'error')

    def test_malformed_legacy_items_and_missing_fields_are_reported(self):
        invoice=result(supplier_name=' ',invoice_date='',invoice_total='1e300')
        invoice['line_items']=[{'description':'','quantity':'NaN','unit_price':'0'}]
        checks=review_checks(invoice)
        self.assertEqual(checks['required_completed'],2)
        self.assertTrue(any(c['code']=='amounts' and c['status']=='error' for c in checks['items']))
        self.assertTrue(any(c['code']=='items' and c['status']=='error' for c in checks['items']))

if __name__=='__main__':unittest.main()
