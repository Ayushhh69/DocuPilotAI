"""Compare legacy evidence positions across the actual Python/PDF.js coordinate boundary."""
import base64
import argparse
import json
import subprocess
import sys
from pathlib import Path
import pymupdf as fitz
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from apps.api.evidence import source_region

fixtures=[]
for rotation in (0,90,180,270):
    for unit in (1,2):
        pdf=fitz.open();page=pdf.new_page(width=600,height=800)
        page.insert_text((100,200),'1180.00',fontsize=18)
        page.set_cropbox(fitz.Rect(40,50,560,750));page.set_rotation(rotation)
        pdf.xref_set_key(page.xref,'UserUnit',str(unit));content=pdf.tobytes();pdf.close()
        with fitz.open(stream=content,filetype='pdf') as loaded:evidence=source_region(loaded[0],'1180.00','1180.00')
        fixtures.append({'data':base64.b64encode(content).decode(),'bbox':evidence['bbox'],'expected':evidence['display_bbox']})

script="""
import {readFileSync} from 'node:fs';
import {getDocument} from 'pdfjs-dist/legacy/build/pdf.mjs';
import {evidenceRegion} from './apps/web/src/evidence.ts';
const fixtures=JSON.parse(readFileSync(0,'utf8'));
for(const fixture of fixtures){
 const task=getDocument({data:new Uint8Array(Buffer.from(fixture.data,'base64'))});
 const doc=await task.promise;const page=await doc.getPage(1);const viewport=page.getViewport({scale:1,rotation:0});
 const region=evidenceRegion({page:1,text:'1180.00',bbox:fixture.bbox},{width:viewport.width,height:viewport.height,rotation:page.rotate});
 if(!region||region.some((value,index)=>Math.abs(value-fixture.expected[index])>0.00001))throw new Error('PDF.js/PyMuPDF source position mismatch: '+JSON.stringify({region,expected:fixture.expected}));
 await task.destroy();
}
console.log(JSON.stringify({coordinate_cases:fixtures.length,legacy_pdf_evidence_matches:true}));
"""
parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--container',action='store_true',help='Use the locally built docupilot-web-geometry-check image');args=parser.parse_args()
command=['node','--input-type=module','-e',script]
if args.container:command=['docker','run','--pull=never','--rm','-i','--memory=512m','--cpus=1','--workdir=/src','docupilot-web-geometry-check',*command]
result=subprocess.run(command,input=json.dumps(fixtures),text=True,capture_output=True,cwd=Path(__file__).resolve().parents[1])
if result.returncode:raise RuntimeError(result.stderr or result.stdout)
print(result.stdout.strip())
