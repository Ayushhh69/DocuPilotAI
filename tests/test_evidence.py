import unittest
import pymupdf as fitz
from PIL import Image
from apps.api.evidence import source_region,ocr_region

class EvidenceTests(unittest.TestCase):
    def test_native_regions_follow_rendered_text_on_cropped_rotated_scaled_pages(self):
        for rotation in (0,90,180,270):
            for user_unit in (1,2):
                with self.subTest(rotation=rotation,user_unit=user_unit):
                    document=fitz.open();page=document.new_page(width=600,height=800)
                    page.insert_text((100,200),'1180.00',fontsize=18,color=(1,0,0))
                    page.set_cropbox(fitz.Rect(40,50,560,750));page.set_rotation(rotation)
                    document.xref_set_key(page.xref,'UserUnit',str(user_unit))
                    content=document.tobytes();document.close()
                    with fitz.open(stream=content,filetype='pdf') as pdf:
                        page=pdf[0];region=source_region(page,'1180.00','1180.00')['display_bbox']
                        self.assertIsNotNone(region)
                        pix=page.get_pixmap(alpha=False)
                        image=Image.frombytes('RGB',(pix.width,pix.height),pix.samples)
                        # Compare to actual red ink pixels, independently of the coordinate formula.
                        import numpy as np
                        pixels=np.asarray(image);ys,xs=np.where((pixels[:,:,0]>180)&(pixels[:,:,1]<100)&(pixels[:,:,2]<100))
                        self.assertGreater(len(xs),10)
                        center=((xs.min()+xs.max())/2/pix.width,(ys.min()+ys.max())/2/pix.height)
                        self.assertLessEqual(region[0],center[0]);self.assertLessEqual(region[1],center[1])
                        self.assertGreaterEqual(region[2],center[0]);self.assertGreaterEqual(region[3],center[1])

    def test_repeated_amount_uses_the_matching_label(self):
        with fitz.open() as pdf:
            page=pdf.new_page();page.insert_text((60,100),'Subtotal: 1000.00');page.insert_text((60,200),'Grand Total: 1000.00')
            region=source_region(page,'1000.00','Grand Total: 1000.00')
            self.assertGreater(region['bbox'][1],170)

    def test_ocr_uses_detected_regions_instead_of_invisible_text_width(self):
        with fitz.open() as pdf:
            page=pdf.new_page()
            region=ocr_region('Grand Total: 1,180.00',[[100,200],[500,200],[500,240],[100,240]],1000,1000)
            evidence=source_region(page,'1,180.00','Grand Total: 1,180.00',[region])
            self.assertEqual(evidence['source'],'ocr');self.assertEqual(evidence['display_bbox'],[.1,.2,.5,.24])
            self.assertIsNone(ocr_region('bad',[[0,0],[float('nan'),1]],1000,1000))
            self.assertIsNone(ocr_region('bad',[[100,200],[float('nan'),240],[500,240]],1000,1000))
            self.assertIsNone(ocr_region('bad',[],1000,1000))

if __name__=='__main__':unittest.main()
