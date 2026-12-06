"""Build the fictional public sample; requires ReportLab in an authoring runtime."""
from pathlib import Path
from reportlab.pdfgen import canvas
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4

target=Path(__file__).resolve().parents[1]/'apps/web/public/samples/docupilot-sample-invoice.pdf'
target.parent.mkdir(parents=True,exist_ok=True)
page=canvas.Canvas(str(target),pagesize=A4,invariant=1)
page.setTitle('DocuPilot AI - fictional sample invoice');page.setAuthor('DocuPilot AI')
ink=HexColor('#25445a');muted=HexColor('#60768a');line=HexColor('#dce6ed')
def text(x,y,value,size=11,bold=False,color=ink):
    page.setFillColor(color);page.setFont('Helvetica-Bold' if bold else 'Helvetica',size);page.drawString(x,y,value)
text(48,786,'DOCUPILOT AI / WORKFLOW SAMPLE',10,True,muted)
text(48,741,'SAMPLE INVOICE',28,True)
text(48,708,'Fictional example - not a payable invoice',11,False,muted)
page.setStrokeColor(line);page.line(48,685,547,685)
text(48,654,'Supplier: Cedar Office Supplies',13,True)
text(48,625,'Invoice No: SAMPLE-1042');text(345,625,'Date: 15/11/2026')
text(48,597,'Currency: INR');text(48,569,'Bill to: Example Finance Team',11,False,muted)
page.setFillColor(HexColor('#edf4f8'));page.rect(48,505,499,32,fill=1,stroke=0)
for x,label in ((58,'Description'),(310,'Qty'),(375,'Unit price'),(470,'Amount')):text(x,516,label,10,True)
for y,row in ((475,('Paper bundles','2','250.00','500.00')),(433,('Printer cartridge','1','500.00','500.00'))):
    for x,value in zip((58,310,375,470),row):text(x,y,value,11)
    page.setStrokeColor(line);page.line(48,y-16,547,y-16)
text(345,366,'Subtotal: 1000.00',12);text(345,338,'Total Tax: 180.00',12)
page.setFillColor(HexColor('#edf6ef'));page.roundRect(329,275,218,42,7,fill=1,stroke=0)
text(345,291,'Grand Total: 1180.00',14,True)
text(48,198,'Try the review workflow',12,True)
text(48,175,'The public demo deliberately shows a mistyped total. Compare it with',10,False,muted)
text(48,157,'this source, correct the draft, approve the sample and download its CSV.',10,False,muted)
text(48,118,'You can also upload this PDF into your own workspace to test extraction.',10,False,muted)
page.setStrokeColor(line);page.line(48,83,547,83)
text(48,61,'Prepared sample content. No real supplier, customer or payment is represented.',9,False,muted)
text(507,61,'1 / 1',9,False,muted)
page.save()
print(str(target))
