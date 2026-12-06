"""Conservative, workspace-local invoice identity candidates; never auto-merge."""
import unicodedata
from apps.api.database import postgres
from apps.api.review_checks import gstin_check

FIELDS=('supplier_name','gstin','invoice_number','invoice_date','invoice_total')

def normalize(value):
    return ' '.join(unicodedata.normalize('NFKC',str(value or '')).casefold().split())

def registration(value):
    try:return gstin_check(str(value or ''))
    except ValueError:return ''

def find_candidates(connection,document_id,fields):
    number=normalize(fields.get('invoice_number'));supplier=normalize(fields.get('supplier_name'));gstin=registration(fields.get('gstin'))
    if not number or not (supplier or gstin):return {'ready':False,'candidates':[]}
    # New uploads have a 300-page workspace quota. Imported legacy workspaces
    # can be larger; this still scans all active identities. Project fields in
    # SQL instead of transferring every line-item result to the API process.
    def value(key):
        return f"result::jsonb->'fields'->'{key}'->>'value'" if postgres() else f"json_extract(result,'$.fields.{key}.value')"
    columns=','.join(f'{value(key)} AS {key}' for key in FIELDS)
    currency="result::jsonb->>'currency'" if postgres() else "json_extract(result,'$.currency')"
    rows=connection.execute(f"SELECT id,name,mime,created,status,version,{columns},{currency} AS currency FROM documents WHERE id<>? AND status IN ('review_required','approved') ORDER BY created DESC,id",(document_id,))
    candidates=[]
    for row in rows:
        if normalize(row['invoice_number'])!=number:continue
        same_registration=bool(gstin and registration(row['gstin'])==gstin)
        same_supplier=bool(supplier and normalize(row['supplier_name'])==supplier)
        if not (same_registration or same_supplier):continue
        candidate=dict(row)
        for key in (*FIELDS,'currency'):candidate[key]=str(candidate[key] or '')
        candidate['reason']='gstin_and_number' if same_registration else 'supplier_and_number'
        candidates.append(candidate)
    return {'ready':True,'candidates':candidates}
