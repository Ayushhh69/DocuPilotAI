import unittest
import pymupdf as fitz
from apps.api.line_extraction import extract_line_items,number

def invoice(rows=None,extra=False,rotation=0):
    pdf=fitz.open();page=pdf.new_page(width=600,height=800)
    headers=[(50,'Description'),(300,'Qty'),(380,'Unit price'),(500,'Amount')]
    if extra:headers=[(30,'S.No'),(80,'Description'),(250,'HSN'),(340,'Qty'),(390,'Unit'),(450,'Rate'),(530,'Amount')]
    for x,value in headers:page.insert_text((x,180),value,fontsize=10)
    for index,row in enumerate(rows or [('Paper bundles','2','250.00','500.00'),('Printer cartridges','1','500.00','500.00')]):
        if extra:values=[str(index+1),row[0],'4817',row[1],'Nos',row[2],row[3]]
        else:values=list(row)
        for (x,_),value in zip(headers,values):page.insert_text((x,205+index*24),value,fontsize=10)
    page.insert_text((50,300),'Subtotal: 1000.00',fontsize=10);page.set_rotation(rotation)
    return pdf

class LineExtractionTests(unittest.TestCase):
    def test_native_table_populates_reconciled_rows_with_source_regions(self):
        with invoice() as pdf:
            result=extract_line_items(pdf,{},'1000.00')
            self.assertEqual(result['status'],'extracted');self.assertEqual(len(result['rows']),2)
            self.assertEqual(result['rows'][0]['description'],'Paper bundles')
            self.assertEqual(result['rows'][0]['quantity'],'2');self.assertEqual(result['rows'][0]['unit_price'],'250.00')
            evidence=result['rows'][0]['evidence'][0]
            self.assertEqual(evidence['source'],'native');self.assertEqual(evidence['page'],1)
            self.assertTrue(all(0<=value<=1 for value in evidence['display_bbox']))
            self.assertNotEqual(result['rows'][0]['source_id'],result['rows'][1]['source_id'])

    def test_serial_hsn_and_unit_columns_do_not_become_item_values(self):
        with invoice(extra=True) as pdf:
            result=extract_line_items(pdf,{},'1000')
            self.assertEqual(result['status'],'extracted',result)
            self.assertEqual(result['rows'][0]['description'],'Paper bundles')
            self.assertEqual(result['rows'][0]['unit_price'],'250.00')

    def test_inconsistent_or_incomplete_tables_are_suggestions(self):
        with invoice() as pdf:self.assertEqual(extract_line_items(pdf,{},'1200')['status'],'suggestions')
        with invoice(rows=[('Paper bundles','2','250.00','500.00'),('Printer cartridges','1','400.00','500.00')]) as pdf:
            result=extract_line_items(pdf,{},'500.00')
            self.assertEqual(result['status'],'suggestions');self.assertTrue(result['warnings'])

    def test_missing_subtotal_does_not_claim_reconciliation(self):
        with invoice() as pdf:
            result=extract_line_items(pdf,{},'');self.assertEqual(result['status'],'suggestions');self.assertFalse(result['subtotal_matched'])

    def test_no_header_means_no_invented_rows(self):
        with fitz.open() as pdf:
            pdf.new_page().insert_text((50,50),'Consulting services 2 500.00 1000.00')
            self.assertEqual(extract_line_items(pdf,{},'1000')['rows'],[])

    def test_rotations_keep_the_same_values_and_rotate_evidence(self):
        for rotation in (0,90,180,270):
            with self.subTest(rotation=rotation),invoice(rotation=rotation) as pdf:
                result=extract_line_items(pdf,{},'1000');self.assertEqual(result['status'],'extracted')
                box=result['rows'][0]['evidence'][0]['display_bbox'];self.assertTrue(box[2]>box[0] and box[3]>box[1])

    def test_merged_ocr_lines_preserve_real_regions(self):
        regions={0:[{'text':'Description Qty Rate Amount','display_bbox':[.1,.2,.9,.23]}, {'text':'Paper bundles 2 250.00 500.00','display_bbox':[.1,.25,.9,.28]}, {'text':'Printer cartridges 1 500.00 500.00','display_bbox':[.1,.3,.9,.33]}, {'text':'Subtotal: 1000.00','display_bbox':[.1,.4,.5,.43]}]}
        with fitz.open() as pdf:
            pdf.new_page();result=extract_line_items(pdf,regions,'1000')
            self.assertEqual(result['status'],'extracted',result)
            self.assertEqual(result['rows'][1]['evidence'][0]['display_bbox'],[.1,.3,.9,.33])
            self.assertEqual(result['rows'][0]['evidence'][0]['source'],'ocr')

    def test_comma_formats_and_numeric_limits(self):
        self.assertEqual(number('₹ 1,25,000.50')[0],'125000.50')
        self.assertEqual(number('1,250.00')[0],'1250.00')
        for value in ('1,25.00','1e4','-5','NaN','0.00001','100000000000000'):
            with self.assertRaises(ValueError):number(value)

    def test_wrapped_descriptions_keep_the_entire_row_evidence(self):
        with invoice() as pdf:
            pdf[0].insert_text((50,216),'A4 recycled stock',fontsize=8)
            result=extract_line_items(pdf,{},'1000')
            self.assertEqual(result['status'],'extracted',result)
            self.assertIn('A4 recycled stock',result['rows'][0]['description'])
            self.assertIn('A4',result['rows'][0]['evidence'][0]['text'])

    def test_repeated_headers_on_multiple_pages_preserve_row_identity(self):
        with invoice(rows=[('Paper','2','250','500')]) as pdf,invoice(rows=[('Paper','2','250','500')]) as other:
            pdf.insert_pdf(other);result=extract_line_items(pdf,{},'1000')
            self.assertEqual(result['status'],'extracted');self.assertEqual([r['evidence'][0]['page'] for r in result['rows']],[1,2])
            self.assertNotEqual(result['rows'][0]['source_id'],result['rows'][1]['source_id'])

    def test_invalid_ocr_row_is_not_appended_as_description(self):
        regions={0:[{'text':'Description Qty Rate Amount','display_bbox':[.1,.2,.9,.23]}, {'text':'Paper 2 250.00 500.00','display_bbox':[.1,.25,.9,.28]}, {'text':'Missing amount 1 500.00','display_bbox':[.1,.3,.9,.33]}, {'text':'Subtotal: 500.00','display_bbox':[.1,.4,.5,.43]}]}
        with fitz.open() as pdf:
            pdf.new_page();result=extract_line_items(pdf,regions,'500')
            self.assertEqual(result['status'],'suggestions');self.assertEqual(result['rows'][0]['description'],'Paper')

    def test_missing_ocr_quantity_is_preserved_as_blank_without_arithmetic_inference(self):
        regions={0:[{'text':'Description','display_bbox':[.1,.2,.3,.23]},{'text':'Qty','display_bbox':[.5,.2,.54,.23]},{'text':'Rate','display_bbox':[.65,.2,.73,.23]},{'text':'Amount','display_bbox':[.85,.2,.94,.23]},{'text':'Ink','display_bbox':[.1,.3,.3,.33]},{'text':'500.00','display_bbox':[.65,.3,.73,.33]},{'text':'500.00','display_bbox':[.85,.3,.94,.33]}]}
        with fitz.open() as pdf:
            pdf.new_page();result=extract_line_items(pdf,regions,'500')
            self.assertEqual(result['status'],'suggestions');self.assertEqual(result['rows'][0]['quantity'],'')
            self.assertIn('quantity',result['rows'][0]['missing_fields'])

    def test_crop_and_user_unit_keep_row_evidence_on_the_visible_table(self):
        with invoice() as pdf:
            page=pdf[0];page.set_cropbox(fitz.Rect(20,40,590,760));pdf.xref_set_key(page.xref,'UserUnit','2');page=pdf.reload_page(page)
            result=extract_line_items(pdf,{},'1000')
            self.assertEqual(result['status'],'extracted')
            box=result['rows'][0]['evidence'][0]['display_bbox'];self.assertTrue(all(0<=value<=1 for value in box))
            first=page.search_for('Paper bundles')[0]
            self.assertLessEqual(box[0],first.x0/page.rect.width);self.assertGreaterEqual(box[3],first.y1/page.rect.height)

if __name__=='__main__':unittest.main()
