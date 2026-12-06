"""Bounded, portable evidence bundles from an approved export snapshot."""
import hashlib
import io
import json
import re
import unicodedata
import zipfile
from datetime import datetime,timezone
from fastapi import HTTPException
from apps.api.review_checks import refresh_checks

LIMIT=32*1024*1024

def source_name(index,name,mime):
    basename=str(name).replace('\\','/').rsplit('/',1)[-1].rsplit('.',1)[0]
    stem=re.sub(r'[^\w .()-]','_',unicodedata.normalize('NFKC',basename)).strip(' .') or 'invoice'
    while len(stem.encode('utf-8'))>100:stem=stem[:-1]
    extension={'application/pdf':'pdf','image/jpeg':'jpg','image/png':'png','image/webp':'webp'}.get(mime)
    if not extension:raise HTTPException(400,'An invoice has an unsupported original type. Review it before creating a handoff pack.')
    return f'originals/{index:03d}-{stem}.{extension}'

def build(rows,csv_content,read_original,approvals,limit=LIMIT):
    output=io.BytesIO();members=[];reports=[];raw_size=0
    def write(archive,name,content):
        nonlocal raw_size
        raw_size+=len(content)
        if raw_size>limit:raise HTTPException(400,'This handoff pack exceeds the 32 MB content limit. Choose fewer invoices and try again.')
        archive.writestr(name,content)
        members.append({'path':name,'bytes':len(content),'sha256':hashlib.sha256(content).hexdigest()})
    with zipfile.ZipFile(output,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
        write(archive,'reviewed-invoices.csv',csv_content)
        for index,row in enumerate(rows,1):
            original,baseline=read_original(row)
            name=source_name(index,row['name'],row['mime'])
            write(archive,name,original)
            result=refresh_checks(json.loads(row['result']))
            reports.append({'filename':row['name'],'original_path':name,'original_sha256':hashlib.sha256(original).hexdigest(),'source_integrity':baseline,'record_version':row['version'],'status':'approved','approved_at':approvals.get(row['id']),'fields':result.get('fields',{}),'currency':result.get('currency'),'line_items':result.get('line_items',[]),'review_checks':result.get('review_checks',{})})
        report={'schema':'docupilot.handoff.v1','created':datetime.now(timezone.utc).isoformat(),'invoice_count':len(rows),'invoices':reports}
        write(archive,'review-report.json',json.dumps(report,ensure_ascii=False,indent=2).encode('utf-8'))
        write(archive,'README.txt',b'DocuPilot AI - reviewed handoff pack\n\nreviewed-invoices.csv: approved invoice data and reviewed line items.\noriginals/: unchanged source invoice files.\nreview-report.json: reviewed values, source evidence, checks and record versions.\nmanifest.json: SHA-256 and byte length of every other file.\n\nApproval reflects workspace records at export time. Database-verified originals\nmatched the stored fingerprint. Legacy-unverified originals lack that historical\nbaseline; the bundle hash describes the bytes packaged now. Missing approval\ntimestamps are reported as null. This bundle has no digital signature and does\nnot post transactions into an accounting system.\n')
        manifest={'schema':'docupilot.manifest.v1','algorithm':'SHA-256','files':members}
        content=json.dumps(manifest,ensure_ascii=False,indent=2).encode('utf-8');raw_size+=len(content)
        if raw_size>limit:raise HTTPException(400,'This handoff pack exceeds the 32 MB content limit. Choose fewer invoices and try again.')
        archive.writestr('manifest.json',content)
    if output.tell()>limit:raise HTTPException(400,'This handoff pack exceeds the 32 MB archive limit. Choose fewer invoices and try again.')
    return output.getvalue()
