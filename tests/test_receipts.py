import unittest

from apps.api.receipts import extract_receipt


def regions(*rows):
    return [
        {'text': value, 'display_bbox': [left, index * .03, right, index * .03 + .02]}
        for index, row in enumerate(rows)
        for value, left, right in row
    ]


class ReceiptTests(unittest.TestCase):
    def test_reads_spatial_total_and_timestamp_with_source_and_unverified_item(self):
        fields, items, currency = extract_receipt(regions(
            [('shop.example.com', .1, .5)],
            [('Corner Market', .1, .5)],
            [('Houston, TX 77002', .1, .5)],
            [('APPLES 0000012345', .1, .5), ('3.00N', .7, .9)],
            [('SUBTOTAL', .1, .4), ('3.00', .7, .9)],
            [('TOTAL', .1, .4), ('$3.25', .7, .9)],
            [('CASH TENDER', .1, .4), ('5.00', .7, .9)],
            [('08/20/10 13:12:01', .1, .5), ('TR#123', .7, .9)],
        ))
        self.assertEqual(fields['supplier_name']['value'], 'Corner Market')
        self.assertEqual(fields['invoice_date']['value'], '2010-08-20')
        self.assertEqual(fields['invoice_total']['value'], '3.25')
        self.assertEqual(fields['invoice_number']['value'], '123')
        self.assertEqual(currency, 'USD')
        self.assertEqual(fields['invoice_total']['evidence'][0]['display_bbox'][0::2], [.1, .9])
        self.assertEqual([(item['description'], item['quantity'], item['unit_price'], item['line_total'])
                          for item in items], [('APPLES', '', '', '3.00')])

    def test_leaves_ambiguous_dates_totals_and_missing_reference_unfilled(self):
        fields, _, currency = extract_receipt(regions(
            [('Corner Market', .1, .5)],
            [('TOTAL 175, 000', .1, .9)],
            [('TOTAL 13.00', .1, .9)],
            [('06/08/21 12:55', .1, .5)],
        ))
        self.assertEqual(set(fields), {'supplier_name'})
        self.assertIsNone(currency)

    def test_plain_total_alone_does_not_trigger_receipt_header_guess(self):
        self.assertIsNone(extract_receipt(regions(
            [('A business', .1, .5)],
            [('TOTAL 23.00', .1, .9)],
        )))

    def test_recovers_unreadable_total_only_when_tender_and_tax_math_agree(self):
        def receipt(change):
            return regions(
                [('Corner Market', .1, .5)],
                [('APPLES', .1, .5), ('3.00N', .7, .9)],
                [('SUBTOTAL', .1, .4), ('3.00', .7, .9)],
                [('TAX1', .1, .4), ('0.25', .7, .9)],
                [('TOTAL', .1, .4)],
                [('CASH TEND', .1, .4), ('5.00', .7, .9)],
                [('CHANGE DUE', .1, .4), (change, .7, .9)],
                [('08/20/10 13:12:01', .1, .5), ('TR#123', .7, .9)],
            )
        fields, _, _ = extract_receipt(receipt('1.75'))
        self.assertEqual(fields['invoice_total']['value'], '3.25')
        self.assertIn('1.75', [entry['text'] for entry in fields['invoice_total']['evidence']])
        fields, _, _ = extract_receipt(receipt('1.50'))
        self.assertNotIn('invoice_total', fields)
