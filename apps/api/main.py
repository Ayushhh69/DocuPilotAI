"""Local single-workspace development API. Bind only to loopback."""
import csv
import hashlib
import io
import json
import os
import re
import sqlite3
import uuid
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from threading import Lock
from contextlib import contextmanager, asynccontextmanager, nullcontext

import pymupdf as fitz
from PIL import Image, ImageOps
from fastapi import BackgroundTasks, FastAPI, HTTPException, UploadFile, Query, Request, Header
from starlette.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response
from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from typing import Literal
from pydantic import BaseModel, Field, ValidationError
from apps.api.auth import tenant_path, actor_id, install_auth
from apps.api import jobs
from apps.api.receipts import extract_receipt
from apps.api.evidence import source_region, ocr_region
from apps.api.line_extraction import extract_line_items, NUM as TABLE_NUMBER
from apps.api.review_checks import AMOUNTS, REQUIRED, amount, refresh_checks
from apps.api.duplicates import find_candidates
from apps.api.database import connect_workspace, postgres, workspace_ids, bootstrap_lock
from apps.api.hardening import install_hardening
from apps.api.service_lock import service_lock
from apps.api.health import install_health
from apps.api.schema import ensure_scope, SchemaError
from apps.api.object_store import ArtifactStore, StorageError, selected_backend
from apps.api.artifact_integrity import record as record_artifact,read as read_artifact
from apps.api.handoff import build as build_handoff
from urllib.parse import quote
from fastapi.responses import JSONResponse

ROOT = Path(os.environ.get('DOCUPILOT_DATA_DIR', Path(__file__).resolve().parents[2] / 'data'))
ROOT.mkdir(parents=True, exist_ok=True)
LOCK = Lock()
EXPORT_BYTE_LIMIT=32*1024*1024
@asynccontextmanager
async def lifespan(app):
    with nullcontext() if postgres() else service_lock(ROOT,'api'):
        yield

app = FastAPI(title='DocuPilot AI', version='0.2.0',lifespan=lifespan)

@app.exception_handler(StorageError)
async def storage_error(request,exc):return JSONResponse({'detail':str(exc)},status_code=503)

@app.exception_handler(SchemaError)
async def schema_error(request,exc):return JSONResponse({'detail':'Database maintenance is required. Please contact your administrator.'},status_code=503)

def storage(): return tenant_path.get() or ROOT

@contextmanager
def db():
    c = connect_workspace(storage())
    try:
        with c:
            yield c
    finally:
        c.close()

def initialize(path):
    return ensure_scope(path,'workspace',provision=True)

if os.environ.get('DOCUPILOT_WORKER_CHILD')!='1':
    with bootstrap_lock(ROOT):
        ensure_scope(ROOT,'accounts')
        if not postgres() and (ROOT/'docupilot.db').exists():initialize(ROOT)
        for workspace_id in workspace_ids(ROOT):initialize(ROOT/'workspaces'/workspace_id)


def now(): return datetime.now(timezone.utc).isoformat()
def event(c, action, doc): c.execute('INSERT INTO audit(created,action,document_id,actor_id) VALUES(?,?,?,?)', (now(), action, doc, actor_id.get()))
def artifact_content(name,backend):
    with db() as c:
        integrity=c.execute('SELECT object_backend,sha256,size FROM artifact_integrity WHERE name=?',(name,)).fetchone()
        legacy=integrity is None and c.execute('SELECT name FROM legacy_artifacts WHERE name=? AND object_backend=?',(name,backend)).fetchone() is not None
    return read_artifact(ArtifactStore(storage()),name,backend,integrity,legacy)
def get(doc_id):
    with db() as c: row = c.execute('SELECT * FROM documents WHERE id=?', (doc_id,)).fetchone()
    if not row or row['status'] in ('purging','purged'): raise HTTPException(404, 'Document not found')
    return dict(row)
def public(row):
    result = dict(row)
    result['result'] = json.loads(result['result'] or '{}')
    if result['result'].get('fields'):refresh_checks(result['result'])
    return result

OCR_LOCK = Lock()
OCR_ENGINE = None

@contextmanager
def extraction_pdf(doc):
    global OCR_ENGINE
    if doc['mime']=='application/pdf':
        pdf=fitz.open(stream=artifact_content(doc['id'],doc['object_backend']),filetype='pdf')
    else:
        with Image.open(io.BytesIO(artifact_content(doc['id'],doc['object_backend']))) as source:
            image=ImageOps.exif_transpose(source)
            image.thumbnail((2500,2500))
            binary=io.BytesIO();image.convert('RGB').save(binary,format='PDF',resolution=150)
        pdf=fitz.open(stream=binary.getvalue(),filetype='pdf')
    try:
        texts=[];regions={}
        for index,page in enumerate(pdf):
            text=page.get_text(sort=True)
            if len(text.strip())>=30:texts.append(text);continue
            with OCR_LOCK:
                if OCR_ENGINE is None:
                    from rapidocr_onnxruntime import RapidOCR
                    OCR_ENGINE=RapidOCR()
                scale=min(2,(16_000_000/(page.rect.width*page.rect.height))**.5)
                pix=page.get_pixmap(matrix=fitz.Matrix(scale,scale))
                matches,_=OCR_ENGINE(pix.tobytes('png'))
            regions[index]=[];recognized=[]
            for box,text,score in matches or []:
                recognized.append(str(text))
                region=ocr_region(text,box,pix.width,pix.height)
                if region:regions[index].append(region)
            texts.append('\n'.join(recognized))
        yield pdf,texts,regions
    finally:pdf.close()

def process(doc_id, job_id=None, lease_token=None):
    try:
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            if job_id and not c.execute("SELECT 1 FROM jobs WHERE id=? AND lease_token=? AND state='running' AND lease_until>?",(job_id,lease_token,time.time())).fetchone():return
            c.execute("UPDATE documents SET status='processing',error=NULL WHERE id=?", (doc_id,))
        doc = get(doc_id)
        with extraction_pdf(doc) as (pdf,texts,ocr_regions):
            if sum(len(t.strip()) for t in texts) < 30:
                raise ValueError('OCR found insufficient readable text. Try a clearer image.')
            fields = {}
            patterns = {
              'supplier_name': r'(?im)^\s*(?:supplier|vendor|from)\s*[:\-]\s*([^\n]+)',
              'gstin': r'\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b',
              'invoice_number': r'(?i)invoice\s*(?:number|no\.?|#)\s*[:\-]?\s*([A-Z0-9][A-Z0-9/\-]+)',
              'invoice_date': r'(?i)(?:invoice\s*)?date\s*[:\-]?\s*(\d{1,4}[./\-]\d{1,2}[./\-]\d{2,4})',
              'subtotal': rf'(?i)sub\s*total\s*:?\s*(?:INR|USD|EUR|GBP|Rs\.?|â‚¹|\$|â‚¬|Â£)?\s*({TABLE_NUMBER})(?![\d.,])',
              'tax': rf'(?i)(?:total\s*tax|tax\s*total|GST\s*amount)\s*:?\s*(?:INR|USD|EUR|GBP|Rs\.?|â‚¹|\$|â‚¬|Â£)?\s*({TABLE_NUMBER})(?![\d.,])',
              'invoice_total': rf'(?i)(?:grand\s*total|amount\s*due|invoice\s*total|total\s*amount)\s*:?\s*(?:INR|USD|EUR|GBP|Rs\.?|â‚¹|\$|â‚¬|Â£)?\s*({TABLE_NUMBER})(?![\d.,])'
            }
            for name, pattern in patterns.items():
                value, evidence = '', []
                for index, text in enumerate(texts):
                    match = re.search(pattern, text)
                    if match:
                        raw = match.group(1) if match.lastindex else match.group()
                        value = raw.strip().replace(',', '') if name in ('subtotal','tax','invoice_total') else raw.strip()
                        evidence = [{'page':index+1,**source_region(pdf[index],raw,match.group(),ocr_regions.get(index))}]
                        break
                fields[name] = {'value': value, 'raw': value, 'confidence': 'Rule match' if value else 'Missing', 'evidence': evidence}
            receipt = extract_receipt(ocr_regions[0]) if len(pdf) == 1 and 0 in ocr_regions and not fields['supplier_name']['value'] else None
            if receipt:
                for name, candidate in receipt[0].items():
                    if not fields[name]['value'] or name == 'invoice_date' and len(fields[name]['value'].split('/')[-1]) == 2:
                        fields[name] = candidate
            with db() as c:
                currency_row=c.execute("SELECT value FROM settings WHERE key='default_currency'").fetchone()
            currency_match=re.search(r'\b(INR|USD|EUR|GBP)\b', '\n'.join(texts))
            receipt_currency = receipt[2] if receipt else None
            currency = currency_match.group(1) if currency_match else receipt_currency or (currency_row['value'] if currency_row else 'INR')
            result = {'fields': fields, 'currency': currency, 'validation_flags': [], 'line_items': [], 'schema_version': 'invoice.v1'}
            detected=extract_line_items(pdf,ocr_regions,fields['subtotal']['value'])
            if receipt and receipt[1] and detected['status'] == 'not_found':
                detected = {'method':'receipt-ocr.v1','status':'suggestions','rows':receipt[1],
                            'subtotal_matched':False,'warnings':[],
                            'message':'Possible receipt items. Verify each amount and enter quantities and unit prices from the original.'}
            result['line_item_extraction']=detected
            if detected['status']=='extracted':result['line_items']=[{key:row[key] for key in ('description','quantity','unit_price','source_id')} for row in detected['rows']]
            refresh_checks(result)
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            if job_id and not c.execute("SELECT 1 FROM jobs WHERE id=? AND lease_token=? AND state='running' AND lease_until>?",(job_id,lease_token,time.time())).fetchone(): return
            if job_id: c.execute("UPDATE jobs SET state='completed',completed=? WHERE id=?",(time.time(),job_id))
            c.execute("UPDATE documents SET status='review_required',result=?,version=version+1 WHERE id=?", (json.dumps(result), doc_id))
            event(c, 'extraction.completed', doc_id)
    except Exception as e:
        message = str(e) if isinstance(e, (ValueError,StorageError)) else 'Extraction failed. Check the PDF and retry.'
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            if job_id and not c.execute("SELECT 1 FROM jobs WHERE id=? AND lease_token=? AND state='running' AND lease_until>?",(job_id,lease_token,time.time())).fetchone(): return
            if job_id:c.execute("UPDATE jobs SET state='failed',completed=?,error=? WHERE id=?",(time.time(),message,job_id))
            c.execute("UPDATE documents SET status='processing_failed',error=? WHERE id=?", (message, doc_id))
            event(c, 'extraction.failed', doc_id)

def process_inline(path):
    job=jobs.claim(path)
    if job:process(job['document_id'],job['id'],job['lease_token'])

@app.get('/api/v1/health/live')
def health(): return {'status': 'ok', 'mode': os.environ.get('DOCUPILOT_ENV','development')}

@app.get('/api/v1/documents')
def documents():
    with db() as c: return [public(r) for r in c.execute("SELECT * FROM documents WHERE status NOT IN ('deleted','purging','purged') ORDER BY created DESC")]

@app.get('/api/v1/usage')
def usage():
    with db() as c:
        row=c.execute("SELECT COALESCE(SUM(pages),0) AS pages_uploaded,COUNT(*) AS documents_uploaded,SUM(CASE WHEN status IN ('deleted','purging') THEN 1 ELSE 0 END) AS trashed FROM documents").fetchone()
        return {**dict(row),'page_limit':300,'quota_period':'lifetime-development','billing_enabled':False}

@app.post('/api/v1/documents', status_code=202)
async def upload(file: UploadFile, tasks: BackgroundTasks, idempotency_key: str|None=Header(default=None,max_length=128)):
    content = await file.read(20 * 1024 * 1024 + 1)
    doc_id=await run_in_threadpool(intake,file.filename,content,idempotency_key)
    if os.environ.get('DOCUPILOT_INLINE_JOBS')=='1' and os.environ.get('DOCUPILOT_MANUAL_REVIEW')!='1':
        tasks.add_task(process_inline, storage())
    return public(get(doc_id))

def intake(filename,content,idempotency_key=None):
    if not content or len(content) > 20 * 1024 * 1024: raise HTTPException(400, 'File must be between 1 byte and 20 MB')
    name=Path(filename or 'invoice').name
    if len(name)>255:raise HTTPException(400,'Use an invoice filename with at most 255 characters')
    receipt=None
    if idempotency_key:
        try:
            parsed=uuid.UUID(idempotency_key)
            if str(parsed)!=idempotency_key.lower():raise ValueError()
        except ValueError:raise HTTPException(400,'Use a UUID upload attempt key') from None
        receipt=hashlib.sha256(str(parsed).encode()).hexdigest()
    payload_hash=hashlib.sha256(name.encode()+b'\0'+content).hexdigest()
    doc_id = str(uuid.uuid4())
    if content.startswith(b'%PDF-'):
        try:
            with fitz.open(stream=content, filetype='pdf') as pdf:
                if pdf.needs_pass or not 1 <= len(pdf) <= 50: raise ValueError()
                pages = len(pdf)
        except Exception: raise HTTPException(400, 'Invalid, encrypted, or oversized PDF (maximum 50 pages)')
        mime = 'application/pdf'
    elif content.startswith(b'\x89PNG\r\n\x1a\n') or content.startswith(b'\xff\xd8\xff') or (content.startswith(b'RIFF') and content[8:12] == b'WEBP'):
        try:
            with Image.open(io.BytesIO(content)) as im:
                im.verify()
                mime = {'PNG':'image/png','JPEG':'image/jpeg','WEBP':'image/webp'}[im.format]
        except Exception: raise HTTPException(400, 'Invalid image')
        pages = 1
    else: raise HTTPException(400, 'Only PDF, JPEG, PNG, and WebP files are accepted')
    with nullcontext() if postgres() else LOCK:
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            if receipt:
                existing=c.execute('SELECT * FROM upload_receipts WHERE idempotency_hash=?',(receipt,)).fetchone()
                if existing:
                    if existing['payload_hash']!=payload_hash:raise HTTPException(409,'This upload attempt belongs to a different file. Choose the file again to start a new attempt.')
                    document=c.execute('SELECT id,status FROM documents WHERE id=?',(existing['document_id'],)).fetchone()
                    if not document or document['status'] in ('deleted','purging','purged'):raise HTTPException(409,'This upload was already received and later deleted. Check workspace trash, or choose the file again for a new upload.')
                    return document['id']
            used = c.execute('SELECT COALESCE(SUM(pages),0) FROM documents').fetchone()[0]
            if used + pages > 300: raise HTTPException(403, 'Local workspace page limit reached (300)')
            backend=ArtifactStore(storage()).put(doc_id,content,mime)
            record_artifact(c,doc_id,backend,content,now())
            manual = os.environ.get('DOCUPILOT_MANUAL_REVIEW') == '1'
            status, result = 'queued', None
            if manual:
                currency = c.execute("SELECT value FROM settings WHERE key='default_currency'").fetchone()
                fields = {key: {'value': '', 'raw': '', 'confidence': 'Manual entry', 'evidence': []}
                          for key in dict.fromkeys((*REQUIRED, 'gstin', *AMOUNTS))}
                result = json.dumps(refresh_checks({
                    'fields': fields, 'currency': currency['value'] if currency else 'INR',
                    'line_items': [], 'schema_version': 'invoice.v1', 'manual_entry': True,
                }))
                status = 'review_required'
            c.execute('INSERT INTO documents(id,name,mime,pages,status,created,object_backend,result) VALUES(?,?,?,?,?,?,?,?)',
                      (doc_id, name, mime, pages, status, now(), backend, result))
            if not manual:
                jobs.enqueue(c,doc_id)
            event(c, 'document.uploaded', doc_id)
            if receipt:c.execute('INSERT INTO upload_receipts(idempotency_hash,document_id,payload_hash,created) VALUES(?,?,?,?)',(receipt,doc_id,payload_hash,now()))
    return doc_id

@app.get('/api/v1/documents/{doc_id}/original')
def original(doc_id: str):
    doc = get(doc_id)
    return Response(artifact_content(doc['id'],doc['object_backend']),media_type=doc['mime'],headers={'Content-Disposition':"inline; filename*=UTF-8''"+quote(doc['name'],safe='')})

@app.get('/api/v1/documents/{doc_id}/storage')
def document_storage(doc_id: str):
    with db() as c:
        row = c.execute("""
            SELECT d.id,d.name,d.mime,d.status,d.version,d.created,d.result,d.object_backend,
                   a.size,a.sha256,
                   (SELECT COUNT(*) FROM revisions WHERE document_id=d.id) AS revision_count,
                   (SELECT MAX(created) FROM revisions WHERE document_id=d.id) AS last_revision
            FROM documents d LEFT JOIN artifact_integrity a ON a.name=d.id
            WHERE d.id=? AND d.status NOT IN ('deleted','purging','purged')
        """, (doc_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'Document not found')
    backend = row['object_backend']
    return {
        'database': 'PostgreSQL' if postgres() else 'SQLite',
        'original': {
            'backend': backend,
            'key': ArtifactStore(storage()).key(doc_id) if backend == 's3' else f'workspaces/{storage().name}/{doc_id}',
            'filename': row['name'],
            'mime': row['mime'],
            'size': row['size'],
            'sha256': row['sha256'],
        },
        'record': {
            'id': row['id'], 'version': row['version'], 'status': row['status'], 'created': row['created'],
            'result': json.loads(row['result']) if row['result'] else None,
        },
        'revisions': {'count': row['revision_count'], 'latest': row['last_revision']},
    }

def apply_review_fields(result,values,validate_amounts=True):
    for key,value in values.items():
        if key not in result['fields'] or len(value)>500:raise HTTPException(400,'Invalid field')
        value=value.strip()
        if validate_amounts and key in ('subtotal','tax','invoice_total') and value:
            try:amount(value)
            except ValueError as error:raise HTTPException(400,str(error)) from None
        if result['fields'][key]['value']!=value:result['fields'][key]['confidence']='Edited'
        result['fields'][key]['value']=value

class Edit(BaseModel):
    version: int
    fields: dict[str, str] = Field(max_length=20)

@app.patch('/api/v1/documents/{doc_id}/fields')
def edit(doc_id: str, body: Edit):
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        row = c.execute('SELECT * FROM documents WHERE id=?', (doc_id,)).fetchone()
        if not row: raise HTTPException(404, 'Document not found')
        if row['version'] != body.version: raise HTTPException(409, 'Document changed. Close and reopen the review.')
        if row['status'] not in ('review_required','approved'): raise HTTPException(400, 'Document is not ready for review')
        result = json.loads(row['result'])
        apply_review_fields(result,body.fields)
        refresh_checks(result)
        c.execute("UPDATE documents SET result=?,version=version+1,status='review_required' WHERE id=?", (json.dumps(result),doc_id))
        c.execute('INSERT INTO revisions(document_id,created,changes) VALUES(?,?,?)',(doc_id,now(),json.dumps({'before':json.loads(row['result']), 'after':result})))
        event(c, 'fields.edited', doc_id)
    return public(get(doc_id))

class Version(BaseModel): version: int
class LineItem(BaseModel):
    description: str = Field(min_length=1,max_length=500)
    quantity: Decimal = Field(gt=0,max_digits=14,decimal_places=4)
    unit_price: Decimal = Field(ge=0,max_digits=14,decimal_places=4)
    source_id:str|None=Field(default=None,pattern=r'^[a-f0-9]{24}$')

class Items(BaseModel):
    version: int
    items: list[LineItem] = Field(max_length=500)

class ReviewUpdate(BaseModel):
    version:int=Field(ge=1)
    fields:dict[str,str]=Field(max_length=20)
    items:list[LineItem]=Field(max_length=500)
    approve:bool=False
    receipt_without_number:bool|None=None

class DraftItem(BaseModel):
    description:str=Field(max_length=500)
    quantity:str=Field(max_length=80)
    unit_price:str=Field(max_length=80)
    source_id:str|None=Field(default=None,pattern=r'^[a-f0-9]{24}$')

def check_item_sources(result,items):
    allowed={row['source_id'] for row in result.get('line_item_extraction',{}).get('rows',[]) if row.get('source_id')}
    seen=set()
    for item in items:
        key=item.source_id
        if key and (key not in allowed or key in seen):raise HTTPException(400,'A row source does not belong to this invoice, or was used more than once. Reopen the review.')
        if key:seen.add(key)

class ReviewDraft(BaseModel):
    version:int=Field(ge=1)
    fields:dict[str,str]=Field(max_length=20)
    items:list[DraftItem]=Field(max_length=500)
    receipt_without_number:bool|None=None

def apply_receipt_confirmation(result, confirmed):
    if str(result['fields'].get('invoice_number', {}).get('value') or '').strip() or confirmed is False:
        result.pop('receipt_without_number', None)
    elif confirmed is True:
        result['receipt_without_number'] = True

class DuplicateDraft(BaseModel):
    version:int=Field(ge=1)
    fields:dict[str,str]=Field(max_length=20)

def duplicate_report(doc_id,version,fields=None):
    row=get(doc_id)
    if row['version']!=version:raise HTTPException(409,'Document changed. Reopen the review before comparing invoices.')
    if row['status'] not in ('review_required','approved'):raise HTTPException(400,'Document is not ready for review')
    result=json.loads(row['result'])
    if fields is not None:apply_review_fields(result,fields,validate_amounts=False)
    values={key:field.get('value','') for key,field in result['fields'].items()}
    with db() as connection:report=find_candidates(connection,doc_id,values)
    return {'document_id':doc_id,'version':version,'workspace_id':storage().name,**report}

@app.get('/api/v1/documents/{doc_id}/duplicates')
def saved_duplicates(doc_id:str,version:int=Query(ge=1)):
    return duplicate_report(doc_id,version)

@app.post('/api/v1/documents/{doc_id}/duplicates/check')
def draft_duplicates(doc_id:str,body:DuplicateDraft):
    return duplicate_report(doc_id,body.version,body.fields)

@app.post('/api/v1/documents/{doc_id}/review/validate')
def validate_review(doc_id:str,body:ReviewDraft):
    # A preview never updates document data, status, version, revisions or audit.
    row=get(doc_id)
    if row['version']!=body.version:raise HTTPException(409,'Document changed. Reopen the review before checking this draft.')
    if row['status'] not in ('review_required','approved'):raise HTTPException(400,'Document is not ready for review')
    result=json.loads(row['result']);apply_review_fields(result,body.fields,validate_amounts=False)
    apply_receipt_confirmation(result, body.receipt_without_number)
    check_item_sources(result,body.items)
    normalized=[];invalid=[]
    for index,item in enumerate(body.items):
        try:normalized.append(LineItem(**item.model_dump()).model_dump(mode='json',exclude_none=True))
        except ValidationError as error:
            normalized.append(item.model_dump())
            invalid.extend(f'line_items.{index}.{part["loc"][0]}' for part in error.errors())
    result['line_items']=normalized;refresh_checks(result);checks=result['review_checks']
    if invalid:
        checks['items']=[check for check in checks['items'] if check['code']!='items']
        checks['items'].append({'code':'item_format','label':'Row formats','status':'error','message':'Each row needs a description, positive quantity and nonnegative unit price. Numbers allow up to 14 total digits and 4 decimal places.','fields':invalid})
        checks['error_count']=sum(check['status']=='error' for check in checks['items'])
    return {'document_id':doc_id,'version':row['version'],'workspace_id':storage().name,'review_checks':checks}

@app.patch('/api/v1/documents/{doc_id}/review')
def update_review(doc_id:str,body:ReviewUpdate):
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        row=c.execute('SELECT * FROM documents WHERE id=?',(doc_id,)).fetchone()
        if not row or row['status'] in ('purging','purged'):raise HTTPException(404,'Document not found')
        if row['version']!=body.version:raise HTTPException(409,'Document changed. Reopen the review before saving.')
        if row['status'] not in ('review_required','approved'):raise HTTPException(400,'Document is not ready for review')
        before=json.loads(row['result']);result=json.loads(row['result'])
        apply_review_fields(result,body.fields,validate_amounts=False)
        apply_receipt_confirmation(result, body.receipt_without_number)
        check_item_sources(result,body.items)
        result['line_items']=[item.model_dump(mode='json',exclude_none=True) for item in body.items]
        refresh_checks(result)
        invalid_amount=any(check['code']=='amounts' and check['status']=='error' for check in result['review_checks']['items'])
        if invalid_amount or (body.approve and result['review_checks']['error_count']):
            raise HTTPException(400,{'message':'Fix the highlighted checks before approval. Your draft is still here.','review_checks':result['review_checks']})
        status='approved' if body.approve else 'review_required'
        c.execute('INSERT INTO revisions(document_id,created,changes) VALUES(?,?,?)',(doc_id,now(),json.dumps({'before':before,'after':result})))
        c.execute('UPDATE documents SET result=?,status=?,version=version+1 WHERE id=?',(json.dumps(result),status,doc_id))
        event(c,'review.updated',doc_id)
        if body.approve:event(c,'document.approved',doc_id)
    return public(get(doc_id))

@app.patch('/api/v1/documents/{doc_id}/items')
def update_items(doc_id: str, body: Items):
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        row=c.execute('SELECT * FROM documents WHERE id=?',(doc_id,)).fetchone()
        if not row: raise HTTPException(404,'Document not found')
        if row['version']!=body.version: raise HTTPException(409,'Document changed. Reopen review.')
        if row['status'] not in ('approved','review_required'): raise HTTPException(400,'Document is not ready')
        result=json.loads(row['result'])
        check_item_sources(result,body.items)
        result['line_items']=[i.model_dump(mode='json',exclude_none=True) for i in body.items]
        refresh_checks(result)
        c.execute('INSERT INTO revisions(document_id,created,changes) VALUES(?,?,?)',(doc_id,now(),json.dumps({'before':json.loads(row['result']),'after':result})))
        c.execute("UPDATE documents SET result=?,status='review_required',version=version+1 WHERE id=?",(json.dumps(result),doc_id))
        event(c,'line_items.edited',doc_id)
    return public(get(doc_id))

@app.post('/api/v1/documents/{doc_id}/approve')
def approve(doc_id: str, body: Version):
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        row = c.execute('SELECT * FROM documents WHERE id=?', (doc_id,)).fetchone()
        if not row: raise HTTPException(404, 'Document not found')
        if row['version'] != body.version: raise HTTPException(409, 'Document changed. Reopen review.')
        if row['status'] != 'review_required': raise HTTPException(400, 'Document is not awaiting review')
        result=refresh_checks(json.loads(row['result']))
        errors=[check['message'] for check in result['review_checks']['items'] if check['status']=='error']
        if errors:raise HTTPException(400,errors[0])
        c.execute("UPDATE documents SET status='approved',version=version+1 WHERE id=?", (doc_id,))
        event(c, 'document.approved', doc_id)
    return public(get(doc_id))

@app.post('/api/v1/documents/{doc_id}/retry', status_code=202)
def retry(doc_id: str, tasks: BackgroundTasks):
    with db() as c:
        cur = c.execute("UPDATE documents SET status='queued' WHERE id=? AND status='processing_failed'", (doc_id,))
        if cur.rowcount != 1: raise HTTPException(400, 'Only failed documents can be retried')
        jobs.enqueue(c,doc_id)
        event(c, 'document.retried', doc_id)
    if os.environ.get('DOCUPILOT_INLINE_JOBS')=='1':tasks.add_task(process_inline, storage())
    return {'status': 'queued'}

class Export(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=300)
    format: Literal['csv','xlsx','zip'] = 'csv'
def export_content(rows,format,delimiter):
    keys=['supplier_name','gstin','invoice_number','invoice_date','subtotal','tax','invoice_total']
    headers=['filename',*keys,'currency'];item_count=0
    def safe(value):
        value=str(value)
        return "'"+value if value.lstrip().startswith(('=','+','-','@','\t','\r','\n')) else value
    if format=='csv':
        out=io.StringIO(newline='');writer=csv.writer(out,delimiter=delimiter);writer.writerow([*headers,'line_items'])
    else:
        workbook=Workbook(write_only=True);sheet=workbook.create_sheet('Invoices');details=workbook.create_sheet('Line items')
        for page,width in ((sheet,len(headers)),(details,8)):
            page.freeze_panes='A2'
            for index in range(1,width+1):page.column_dimensions[get_column_letter(index)].width=24
        details.column_dimensions['D'].width=48;sheet.append(headers)
        details.append(['filename','invoice_number','row','description','quantity','unit_price','line_total','currency'])
    for row in rows:
        result=json.loads(row['result']);fields=result['fields'];currency=result['currency']
        invoice=[safe(row['name']),*[safe(fields[key]['value']) for key in keys],safe(currency)]
        if format!='csv':sheet.append(invoice)
        exported=[]
        for index,item in enumerate(result.get('line_items',[])):
            with localcontext() as context:
                context.prec=50;product=Decimal(str(item['quantity']))*Decimal(str(item['unit_price']));total=f'{product:f}'
            values={key:str(item[key]) for key in ('description','quantity','unit_price')};values['line_total']=total
            if format=='csv':exported.append(values)
            else:details.append([safe(row['name']),safe(fields['invoice_number']['value']),str(index+1),safe(values['description']),values['quantity'],values['unit_price'],total,safe(currency)])
            item_count+=1
        if format=='csv':writer.writerow([*invoice,json.dumps(exported,ensure_ascii=False)])
    if format=='csv':content=('\ufeff'+out.getvalue()).encode('utf-8')
    else:
        sheet.auto_filter.ref=f'A1:{get_column_letter(len(headers))}{len(rows)+1}';details.auto_filter.ref=f'A1:H{item_count+1}'
        binary=io.BytesIO();workbook.save(binary);workbook.close();content=binary.getvalue()
    if len(content)>EXPORT_BYTE_LIMIT:raise HTTPException(400,'This export exceeds the 32 MB file limit. Export fewer invoices at a time.')
    return content

def export_mime(format):
    if format=='zip':return 'application/zip'
    return 'text/csv' if format=='csv' else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'

@app.post('/api/v1/exports')
def export(body:Export):
    export_id=str(uuid.uuid4())
    fingerprints={};legacy={};approvals={}
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        rows=[c.execute('SELECT * FROM documents WHERE id=?',(identifier,)).fetchone() for identifier in dict.fromkeys(body.ids)]
        if any(not row or row['status']!='approved' for row in rows):raise HTTPException(400,'Only approved documents can be exported')
        if any(refresh_checks(json.loads(row['result']))['review_checks']['error_count'] for row in rows):raise HTTPException(400,'An approved invoice needs review under the current checks. Reopen it, correct the issues and approve it again.')
        rows=[dict(row) for row in rows]
        setting=c.execute("SELECT value FROM settings WHERE key='csv_delimiter'").fetchone();delimiter=setting['value'] if setting else ','
        if body.format=='zip':
            for row in rows:
                identifier=row['id']
                value=c.execute('SELECT object_backend,sha256,size FROM artifact_integrity WHERE name=?',(identifier,)).fetchone()
                fingerprints[identifier]=dict(value) if value else None
                legacy[identifier]=value is None and c.execute('SELECT name FROM legacy_artifacts WHERE name=? AND object_backend=?',(identifier,row['object_backend'])).fetchone() is not None
                approval=c.execute("SELECT created FROM audit WHERE document_id=? AND action='document.approved' ORDER BY id DESC LIMIT 1",(identifier,)).fetchone()
                approvals[identifier]=approval['created'] if approval else None
    # Do not retain a writer lock while originals are read from remote storage.
    if body.format=='zip':
        store=ArtifactStore(storage())
        def original(row):
            identifier=row['id'];content=read_artifact(store,identifier,row['object_backend'],fingerprints[identifier],legacy[identifier])
            return content,'database-verified' if fingerprints[identifier] else 'legacy-unverified'
        content=build_handoff(rows,export_content(rows,'csv',delimiter),original,approvals)
    else:content=export_content(rows,body.format,delimiter)
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        for row in rows:
            current=c.execute('SELECT version,status,result FROM documents WHERE id=?',(row['id'],)).fetchone()
            if not current or current['status']!='approved' or current['version']!=row['version'] or current['result']!=row['result']:raise HTTPException(409,'An invoice changed while the export was prepared. Refresh, review it and export again.')
        backend=ArtifactStore(storage()).put(export_id+'.'+body.format,content,export_mime(body.format))
        record_artifact(c,export_id+'.'+body.format,backend,content,now())
        c.execute('INSERT INTO exports(id,created,format,count,object_backend) VALUES(?,?,?,?,?)',(export_id,now(),body.format,len(rows),backend))
        for row in rows:event(c,'document.exported',row['id'])
        event(c,'export.created',export_id)
    return Response(content,media_type=export_mime(body.format),headers={'Content-Disposition':f'attachment; filename="docupilot-invoices.{body.format}"','X-Export-ID':export_id})

@app.get('/api/v1/audit')
def audit():
    with db() as c: return [dict(r) for r in c.execute('SELECT * FROM audit ORDER BY id DESC LIMIT 100')]

@app.get('/api/v1/exports')
def export_history():
    with db() as c: return [dict(r) for r in c.execute('SELECT * FROM exports ORDER BY created DESC')]

@app.get('/api/v1/exports/page')
def export_history_page(request:Request,limit:int=Query(10,ge=1,le=100),offset:int=Query(0,ge=0),q:str=Query('',max_length=120),format:Literal['all','csv','xlsx','zip']='all'):
    clauses=[];parameters=[]
    if format!='all':clauses.append('format=?');parameters.append(format)
    if q.strip():
        needle='%'+q.strip().lower().replace('!','!!').replace('%','!%').replace('_','!_')+'%'
        clauses.append("(LOWER(id) LIKE ? ESCAPE '!' OR LOWER(created) LIKE ? ESCAPE '!')")
        parameters.extend([needle,needle])
    where=' WHERE '+' AND '.join(clauses) if clauses else ''
    with db() as c:
        total=c.execute('SELECT COUNT(*) AS total FROM exports'+where,parameters).fetchone()['total']
        items=[dict(row) for row in c.execute('SELECT * FROM exports'+where+' ORDER BY created DESC,id DESC LIMIT ? OFFSET ?',(*parameters,limit,offset))]
    return {'items':items,'total':total,'limit':limit,'offset':offset,'workspace_id':request.state.user['workspace_id']}

@app.get('/api/v1/exports/{export_id}/download')
def export_download(export_id: str):
    with db() as c: row=c.execute('SELECT * FROM exports WHERE id=?',(export_id,)).fetchone()
    if not row: raise HTTPException(404,'Export not found')
    return Response(artifact_content(row['id']+'.'+row['format'],row['object_backend']),media_type=export_mime(row['format']),headers={'Content-Disposition':'attachment; filename=docupilot-invoices.'+row['format']})

@app.delete('/api/v1/documents/{doc_id}')
def delete_document(doc_id: str):
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        doc=c.execute('SELECT * FROM documents WHERE id=?',(doc_id,)).fetchone()
        if not doc or doc['status']=='purged':raise HTTPException(404,'Document not found')
        if doc['status']=='purging':raise HTTPException(409,'Permanent deletion has started. Retry it from trash.')
        if doc['status'] in ('queued','processing'): raise HTTPException(409,'Wait until processing finishes')
        if doc['status']=='deleted':return {'ok':True}
        c.execute("UPDATE documents SET status='deleted',version=version+1 WHERE id=?",(doc_id,))
        event(c,'document.deleted',doc_id)
    return {'ok':True}

@app.get('/api/v1/trash')
def trash():
    with db() as c: return [public(r) for r in c.execute("SELECT * FROM documents WHERE status IN ('deleted','purging')")]

@app.post('/api/v1/documents/{doc_id}/restore')
def restore(doc_id: str):
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        doc=c.execute('SELECT * FROM documents WHERE id=?',(doc_id,)).fetchone()
        if not doc or doc['status']=='purged':raise HTTPException(404,'Document not found')
        if doc['status']=='purging':raise HTTPException(409,'Permanent deletion has started. This document cannot be restored.')
        if doc['status']!='deleted': raise HTTPException(400,'Document is not in trash')
        c.execute("UPDATE documents SET status=?,version=version+1 WHERE id=?",('review_required' if doc['result'] else 'processing_failed',doc_id))
        event(c,'document.restored',doc_id)
    return {'ok':True}

class PurgeDocument(BaseModel):
    version:int = Field(ge=1)
    confirmation:Literal['DELETE']

@app.post('/api/v1/documents/{doc_id}/purge')
def purge_document(doc_id:str,body:PurgeDocument):
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        doc=c.execute('SELECT * FROM documents WHERE id=?',(doc_id,)).fetchone()
        if not doc:raise HTTPException(404,'Document not found')
        if doc['status']=='purged':return {'ok':True}
        if doc['status'] not in ('deleted','purging'):raise HTTPException(409,'Move the document to trash before deleting permanently')
        if doc['status']=='deleted':
            if doc['version']!=body.version:raise HTTPException(409,'The document changed. Refresh trash before deleting.')
            # Commit irreversible intent before touching storage. An interrupted
            # request must never permit restoring a potentially missing file.
            c.execute("UPDATE documents SET status='purging',version=version+1 WHERE id=?",(doc_id,))
            event(c,'document.purge_requested',doc_id)
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        doc=c.execute('SELECT * FROM documents WHERE id=?',(doc_id,)).fetchone()
        if doc['status']=='purged':return {'ok':True}
        if doc['status']!='purging':raise HTTPException(409,'Document is not awaiting permanent deletion')
        # Storage deletion is idempotent. Keep pending intent on storage errors
        # or commit failures so retry can safely finish after a partial delete.
        ArtifactStore(storage()).delete(doc_id,doc['object_backend'])
        c.execute('DELETE FROM revisions WHERE document_id=?',(doc_id,))
        c.execute('DELETE FROM jobs WHERE document_id=?',(doc_id,))
        c.execute('DELETE FROM artifact_integrity WHERE name=?',(doc_id,))
        c.execute('DELETE FROM legacy_artifacts WHERE name=?',(doc_id,))
        # Keep only the usage/audit identity; deletion cannot reset lifetime quota.
        c.execute("UPDATE documents SET status='purged',name='',mime='',result=NULL,error=NULL,version=version+1 WHERE id=?",(doc_id,))
        event(c,'document.purged',doc_id)
    return {'ok':True}

@app.get('/api/v1/settings')
def settings():
    with db() as c: return {r['key']:r['value'] for r in c.execute('SELECT * FROM settings')}

class Preferences(BaseModel):
    display_name: str = Field(min_length=1,max_length=80)
    default_export: Literal['csv','xlsx'] = 'csv'
    theme: Literal['light','dark','system'] = 'light'
    density: Literal['comfortable','compact'] = 'comfortable'
    date_format: Literal['en-IN','en-US','en-GB'] = 'en-IN'
    default_currency: Literal['INR','USD','EUR','GBP'] = 'INR'
    default_period: Literal['today','week','month','all'] = 'month'
    csv_delimiter: Literal[',',';'] = ','
    saved_search: str = Field(default='',max_length=200)
    saved_status: Literal['all','queued','review_required','processing','approved','processing_failed'] = 'all'

@app.patch('/api/v1/settings')
def preferences(body: Preferences):
    with db() as c:
        if not postgres():c.execute('ATTACH DATABASE ? AS accounts',(str(ROOT/'accounts.db'),))
        c.execute('BEGIN IMMEDIATE')
        for key,value in body.model_dump().items(): c.execute('INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',(key,value))
        c.execute('UPDATE accounts.organizations SET name=? WHERE id=?',(body.display_name,storage().name))
        event(c,'settings.updated','workspace')
    return body

@app.get('/api/v1/documents/{doc_id}/revisions')
def revisions(doc_id: str):
    get(doc_id)
    with db() as c: return [dict(r) for r in c.execute('SELECT * FROM revisions WHERE document_id=? ORDER BY id DESC',(doc_id,))]

@app.get('/api/v1/documents/{doc_id}/revisions/summary')
def revision_summary(doc_id: str, before: int | None = Query(default=None, gt=0, le=2**63-1)):
    get(doc_id)
    with db() as c:
        rows = c.execute(
            'SELECT id,created,changes FROM revisions WHERE document_id=? ORDER BY id DESC LIMIT 11'
            if before is None else
            'SELECT id,created,changes FROM revisions WHERE document_id=? AND id < ? ORDER BY id DESC LIMIT 11',
            (doc_id,) if before is None else (doc_id, before),
        ).fetchall()
    items = []
    for row in rows[:10]:
        changes = json.loads(row['changes'])
        old, new = changes.get('before') or {}, changes.get('after') or {}
        old_fields, new_fields = old.get('fields', {}), new.get('fields', {})
        fields = []
        for key in sorted(old_fields.keys() | new_fields.keys()):
            previous = old_fields.get(key, {}).get('value') or ''
            current = new_fields.get(key, {}).get('value') or ''
            if previous != current:
                fields.append({'key': key, 'before': previous, 'after': current})
        old_items, new_items = old.get('line_items', []), new.get('line_items', [])
        items.append({
            'id': row['id'], 'created': row['created'], 'fields': fields,
            'line_items': {'before': len(old_items), 'after': len(new_items)} if old_items != new_items else None,
            'receipt_confirmation': new.get('receipt_without_number', False)
                if old.get('receipt_without_number', False) != new.get('receipt_without_number', False) else None,
        })
    return {'items': items, 'next_before': items[-1]['id'] if len(rows) > 10 else None}

app.state.data_root=ROOT
install_health(app, ROOT)
if os.environ.get('DOCUPILOT_WORKER_CHILD')!='1':
    with bootstrap_lock(ROOT):install_auth(app, ROOT, initialize)
install_hardening(app)

# Serve the compiled React application in the single-service deployment.
from fastapi.staticfiles import StaticFiles
WEB_DIST = Path(__file__).resolve().parents[1] / 'web' / 'dist'
if WEB_DIST.exists():
    @app.get('/welcome',include_in_schema=False)
    @app.get('/recover',include_in_schema=False)
    @app.get('/verify',include_in_schema=False)
    def welcome_page():return FileResponse(WEB_DIST/'index.html')
    app.mount('/', StaticFiles(directory=WEB_DIST, html=True), name='web')
