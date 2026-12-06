"""Conservative native/OCR table rules. Every result still requires human review."""
import hashlib
import json
import re
from decimal import Decimal,localcontext
from apps.api.evidence import rotate_box

ALIASES={
 'description':{'description','item','itemdescription','itemdetails','product','productdescription','particulars'},
 'quantity':{'qty','quantity'},
 'unit_price':{'unitprice','unitrate','rate','price'},
 'amount':{'amount','linetotal','taxablevalue','taxableamount','value','total'},
 'ignore':{'hsn','sac','hsnsac','unit','uom','sno','srno','no','serialno','cgst','sgst','igst','gst','discount','disc'},
}
FOOTER=re.compile(r'^(?:sub\s*total|grand\s*total|invoice\s*total|total|tax\s*total|total\s*tax|cgst|sgst|igst|gst|tax|amount\s*due|balance\s*due|round\s*off|terms|payment|bank|notes?|thank|amount\s+in\s+words)\b',re.I)
NUM=r'(?:\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})*,\d{3}|\d+)(?:\.\d{1,4})?'
PREFIX=r'(?:(?:INR|USD|EUR|GBP|Rs\.?|₹|\$|€|£)\s*)?'
TEXT_ROW=re.compile(rf'^(.+?)\s+({NUM})\s+{PREFIX}({NUM})\s+{PREFIX}({NUM})$',re.I)
TEXT_HEADER=re.compile(r'^(?:(?:s\.?\s*no\.?|sr\.?\s*no\.?|#)\s+)?(?:description|item(?:\s+description|\s+details)?|product(?:\s+description)?|particulars)\s+(?:qty\.?|quantity)\s+(?:unit\s+price|unit\s+rate|rate|price)\s+(?:amount|line\s+total|total|value)$',re.I)

def union(tokens):return [min(t['box'][0] for t in tokens),min(t['box'][1] for t in tokens),max(t['box'][2] for t in tokens),max(t['box'][3] for t in tokens)]
def text(tokens):return ' '.join(t['text'] for t in sorted(tokens,key=lambda t:t['box'][0])).strip()
def number(value,component=False):
    value=re.sub(r'^(?:INR|USD|EUR|GBP|Rs\.?|₹|\$|€|£)\s*','',str(value).strip(),flags=re.I)
    if not re.fullmatch(NUM,value):raise ValueError('Unsupported number')
    value=value.replace(',','');whole=value.split('.')[0].lstrip('0') or '0'
    if len(whole)>(10 if component else 14):raise ValueError('Number exceeds review limits')
    parsed=Decimal(value)
    return format(parsed,'f'),parsed

def page_tokens(page,regions):
    width,height=page.rect.width,page.rect.height
    if page.rotation in (90,270):width,height=height,width
    if regions is not None:
        return [{'text':r['text'],'box':rotate_box(r['display_bbox'],(-page.rotation)%360)} for r in regions]
    return [{'text':word[4],'box':[word[0]/width,word[1]/height,word[2]/width,word[3]/height]} for word in page.get_text('words',sort=True)]

def lines(tokens):
    result=[];bounds=[]
    for token in sorted(tokens,key=lambda t:((t['box'][1]+t['box'][3])/2,t['box'][0])):
        box=token['box'];target=None
        for index in range(len(result)-1,max(-1,len(result)-4),-1):
            rect=bounds[index];overlap=min(rect[3],box[3])-max(rect[1],box[1])
            if overlap>=.5*min(rect[3]-rect[1],box[3]-box[1]):target=index;break
        if target is None:result.append([token]);bounds.append(box)
        else:result[target].append(token);bounds[target]=union([{'box':bounds[target]},token])
    return result

def header(tokens):
    ordered=sorted(tokens,key=lambda t:(t['box'][0],t['box'][1]));found=[];index=0
    while index<len(ordered):
        match=None
        for length in (3,2,1):
            part=ordered[index:index+length]
            if len(part)!=length:continue
            if length>1 and any(part[i+1]['box'][0]-part[i]['box'][2]>1.5*max(part[i]['box'][3]-part[i]['box'][1],part[i+1]['box'][3]-part[i+1]['box'][1]) for i in range(length-1)):continue
            label=re.sub(r'[^a-z0-9]','',text(part).lower())
            label=re.sub(r'(?:inr|usd|eur|gbp)$','',label)
            kind=next((key for key,aliases in ALIASES.items() if label in aliases),None)
            if kind:match=(kind,union(part)[0],length);break
        if match:
            found.append((match[0],match[1]));index+=match[2]
        elif re.fullmatch(r'[\W_]+|INR|USD|EUR|GBP',ordered[index]['text'],re.I):index+=1
        else:found=[];break
    required=('description','quantity','unit_price','amount')
    if found and all(sum(key==kind for key,_ in found)==1 for kind in required):
        anchors=sorted(found,key=lambda item:item[1])
        if all(anchors[i+1][1]-anchors[i][1]>.025 for i in range(len(anchors)-1)):
            return {'mode':'geometry','columns':anchors,'simple':[kind for kind,_ in anchors]==list(required)}
    flat=text(tokens)
    if TEXT_HEADER.fullmatch(flat):return {'mode':'text','simple':True,'serial':bool(re.match(r'^(?:s\.?\s*no|sr\.?\s*no|#)',flat,re.I))}
    return None

def cells(tokens,layout):
    result={};anchors=layout['columns']
    for token in tokens:
        center=(token['box'][0]+token['box'][2])/2
        selected=0
        for index,(_,left) in enumerate(anchors):
            if center>=left-.012:selected=index
        kind=anchors[selected][0]
        if kind!='ignore':result.setdefault(kind,[]).append(token)
    return {key:text(value) for key,value in result.items()}

def parse_row(tokens,layout,pending):
    values=cells(tokens,layout) if layout['mode']=='geometry' else {}
    if layout['simple'] and not all(values.get(key) for key in ('quantity','unit_price','amount')):
        match=TEXT_ROW.fullmatch(text(tokens))
        if match:
            description,quantity,price,total=match.groups()
            if layout.get('serial'):description=re.sub(r'^\d+[.)]?\s+','',description)
            values={'description':description,'quantity':quantity,'unit_price':price,'amount':total}
    if pending:values['description']=' '.join([text(pending),values.get('description','')]).strip()
    if not values.get('description') or len(values['description'])>500:return None,values
    parsed={};missing=[]
    for key in ('quantity','unit_price','amount'):
        try:
            normalized,value=number(values.get(key,''),key!='amount')
            if key=='quantity' and value<=0:raise ValueError()
            parsed[key]=(normalized,value)
        except ValueError:missing.append(key)
    if not parsed:return None,values
    matched=False
    if not missing:
        with localcontext() as context:
            context.prec=50;matched=abs(parsed['quantity'][1]*parsed['unit_price'][1]-parsed['amount'][1])<=Decimal('.02')
    row={'description':values['description'],'quantity':parsed.get('quantity',('',None))[0],'unit_price':parsed.get('unit_price',('',None))[0],'line_total':parsed.get('amount',('',None))[0]}
    if missing or not matched:row.update(needs_review=True,missing_fields=missing)
    return row,values

def extract_line_items(pdf,ocr_regions,subtotal):
    rows=[];warnings=[];incomplete=False
    for page_index,page in enumerate(pdf):
        tokens=page_tokens(page,ocr_regions.get(page_index))
        if len(tokens)>20000:incomplete=True;warnings.append('A page has too much text for table detection.');continue
        grouped=lines(tokens);index=0;layout=None;pending=[];previous=None;last_bottom=None
        while index<len(grouped):
            current=grouped[index];box=union(current);detected=header(current);consumed=1
            if not detected and index+1<len(grouped):
                following=grouped[index+1]
                if union(following)[1]-box[3]<max(.004,box[3]-box[1]):
                    detected=header(current+following)
                    if detected:consumed=2
            if detected:
                if any(kind=='ignore' for kind,_ in detected.get('columns',[])):warnings.append('Additional table columns are not captured as separate fields. Check HSN, units and row taxes in the original.')
                layout=detected;pending=[];previous=None;last_bottom=None;index+=consumed;continue
            index+=1
            if not layout:continue
            parsed,values=parse_row(current,layout,pending)
            if parsed and not FOOTER.fullmatch(parsed['description']):
                if parsed.get('needs_review'):incomplete=True
                all_tokens=pending+current;pending=[]
                parsed['_box']=union(all_tokens);parsed['_page']=page_index+1;parsed['_rotation']=page.rotation;parsed['_source']='ocr' if page_index in ocr_regions else 'native';parsed['_text']=text(all_tokens)
                rows.append(parsed);previous=parsed;last_bottom=box[3]
                if len(rows)>=500:incomplete=True;warnings.append('The 500-row detection limit was reached.');break
                continue
            if FOOTER.match(text(current)):
                if pending:incomplete=True
                layout=None;pending=[];previous=None;continue
            numeric=any(values.get(key) for key in ('quantity','unit_price','amount')) or (layout['mode']=='text' and bool(re.search(r'\d',text(current))))
            description=values.get('description','') if layout['mode']=='geometry' else text(current)
            height=max(.005,box[3]-box[1])
            if not numeric and description and (last_bottom is None or box[1]-last_bottom<height*1.7):
                if previous and not pending:
                    combined=previous['description']+' '+description
                    if len(combined)<=500:previous['description']=combined;previous['_box']=union([{'box':previous['_box']},*current]);previous['_text']+=' '+text(current)
                    else:incomplete=True
                else:pending.extend(current)
                last_bottom=box[3]
            else:
                if numeric or pending:incomplete=True
                pending=[];previous=None;last_bottom=None
        if pending:incomplete=True
        if len(rows)>=500:break
    result=[]
    for row in rows:
        box=row.pop('_box');page=row.pop('_page');rotation=row.pop('_rotation');source=row.pop('_source');raw=row.pop('_text')
        row['source_id']=hashlib.sha256(json.dumps([page,box,row],sort_keys=True).encode()).hexdigest()[:24]
        display=[max(0,min(1,value)) for value in rotate_box(box,rotation)]
        row['evidence']=[{'page':page,'text':raw,'source':source,'bbox':None,'display_bbox':display if display[2]>display[0] and display[3]>display[1] else None}];result.append(row)
    matched=False
    try:
        _,expected=number(subtotal)
        with localcontext() as context:
            context.prec=50;matched=all(row['line_total'] for row in result) and abs(sum((Decimal(row['line_total']) for row in result),Decimal(0))-expected)<=Decimal('.02')
    except (ValueError,TypeError):pass
    complete=bool(result) and matched and not incomplete
    if result and not matched:warnings.append('Detected row amounts do not reconcile with the extracted subtotal. Check for missing rows, discounts or OCR errors.')
    if incomplete:warnings.append('Some table content could not be interpreted reliably. Review the original before using these rows.')
    return {'method':'table-rules.v1','status':'extracted' if complete else 'suggestions' if result else 'not_found','rows':result,'subtotal_matched':matched if result else False,'warnings':list(dict.fromkeys(warnings)),'message':f'{len(result)} rows detected. Verify every row against the original.' if complete else 'Detected rows need review before use.' if result else 'No reliable item table found. Add rows manually when needed.'}
