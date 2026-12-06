"""Deterministic invoice checks; these do not establish extraction accuracy."""
import re
from datetime import date
from decimal import Decimal,InvalidOperation,localcontext

REQUIRED={'supplier_name':'supplier','invoice_number':'invoice number','invoice_date':'invoice date','invoice_total':'invoice total'}
AMOUNTS=('subtotal','tax','invoice_total')

def gstin_check(value):
    """Check the general identifier envelope and Luhn mod-36 check digit only.

    Deliberately does not assume PAN/Z layout: TAN and other registration
    categories have different components. No registry or current state lookup.
    """
    value=value.strip()
    if not re.fullmatch(r'[0-9]{2}[0-9A-Za-z]{13}',value):
        raise ValueError('Use a 15-character GSTIN starting with two digits, followed by letters or digits. Check it against the original.')
    value=value.upper()
    alphabet='0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'
    total=0
    for index,character in enumerate(reversed(value)):
        product=alphabet.index(character)*(2 if index%2 else 1)
        total+=product//36+product%36
    if total%36:
        raise ValueError('The GSTIN check digit does not match. Check every character against the original; the app will not guess a replacement.')
    return value

def amount(value):
    value=str(value).strip()
    if not re.fullmatch(r'\d{1,14}(?:\.\d{1,4})?',value):raise ValueError('Use nonnegative amounts with up to 14 whole digits and 4 decimal places; omit commas and currency symbols.')
    return Decimal(value)

def invoice_date(value):
    match=re.fullmatch(r'(\d{4})-(\d{1,2})-(\d{1,2})',value)
    if match:year,month,day=map(int,match.groups())
    else:
        match=re.fullmatch(r'(\d{1,2})([./-])(\d{1,2})\2(\d{4})',value)
        if not match:raise ValueError('Use DD/MM/YYYY or YYYY-MM-DD with a four-digit year.')
        day,_,month,year=match.groups();day,month,year=int(day),int(month),int(year)
    try:return date(year,month,day)
    except ValueError:raise ValueError('Enter a real calendar date in DD/MM/YYYY or YYYY-MM-DD format.') from None

def review_checks(result):
    fields=result.get('fields',{})
    values={key:str(value.get('value') or '').strip() for key,value in fields.items()}
    checks=[]
    def add(code,label,status,message,affected=()):checks.append({'code':code,'label':label,'status':status,'message':message,'fields':list(affected)})
    required = {key: label for key, label in REQUIRED.items()
                if key != 'invoice_number' or result.get('receipt_without_number') is not True}
    missing=[key for key in required if not values.get(key)]
    add('required','Required details','error' if missing else 'pass',
        'Fill '+', '.join(required[key] for key in missing)+'.' if missing else 'All required details are present.',missing)
    if values.get('invoice_date'):
        try:invoice_date(values['invoice_date'])
        except ValueError as error:add('date','Invoice date','error',str(error),['invoice_date'])
        else:add('date','Invoice date','pass','The date exists on the calendar. Day-first dates use DD/MM/YYYY.')
    else:add('date','Invoice date','info','Enter the invoice date to check it.')
    if values.get('gstin'):
        try:gstin_check(values['gstin'])
        except ValueError as error:add('gstin','GSTIN format and check digit','error',str(error),['gstin'])
        else:add('gstin','GSTIN format and check digit','pass','The format and check digit pass the offline check. Registration status, state allocation and supplier ownership have not been verified.')
    else:add('gstin','GSTIN format and check digit','info','No GSTIN entered. This optional offline check does not verify registration status or supplier ownership.')
    parsed={};invalid=[]
    for key in AMOUNTS:
        if values.get(key):
            try:parsed[key]=amount(values[key])
            except ValueError:invalid.append(key)
    add('amounts','Amount format','error' if invalid else 'pass' if parsed else 'info','Use nonnegative amounts with up to 14 whole digits and 4 decimal places, without commas or currency symbols.' if invalid else 'Entered amounts use a supported nonnegative decimal format.' if parsed else 'Enter invoice amounts to check their format.',invalid)
    with localcontext() as context:
        context.prec=50
        if all(key in parsed for key in AMOUNTS):
            difference=parsed['subtotal']+parsed['tax']-parsed['invoice_total']
            add('totals','Subtotal + tax','pass' if abs(difference)<=Decimal('.02') else 'error','Subtotal plus tax equals the invoice total (within 0.02).' if abs(difference)<=Decimal('.02') else f"Subtotal plus tax must equal total. Difference: {difference:.4f}.",[] if abs(difference)<=Decimal('.02') else AMOUNTS)
        else:add('totals','Subtotal + tax','info','Enter subtotal, tax and total to compare them.')
        items=result.get('line_items',[])
        if not items:add('items','Line items','info','No rows entered. Add and verify rows if the invoice has an item table.')
        else:
            try:
                total=Decimal(0)
                for item in items:
                    if not str(item.get('description','')).strip():raise ValueError()
                    quantity=amount(item.get('quantity',''));price=amount(item.get('unit_price',''))
                    if quantity<=0:raise ValueError()
                    total+=quantity*price
            except (ValueError,InvalidOperation):add('items','Line items','error','Each row needs a description, positive quantity and valid nonnegative unit price.',['line_items'])
            else:
                if 'subtotal' not in parsed:add('items','Line items','error','Enter subtotal to compare the line items.',['subtotal','line_items'])
                else:
                    matched=abs(total-parsed['subtotal'])<=Decimal('.02')
                    add('items','Line items','pass' if matched else 'error',f"{len(items)} row{'s' if len(items)!=1 else ''} add{'s' if len(items)==1 else ''} up to subtotal." if matched else f'Line items total {total:.4f}; they must add up to subtotal {parsed["subtotal"]:.4f}.',[] if matched else ['subtotal','line_items'])
    return {'items':checks,'error_count':sum(c['status']=='error' for c in checks),'required_completed':len(required)-len(missing),'required_total':len(required)}

def refresh_checks(result):
    result['review_checks']=review_checks(result)
    review_message = ('Enter and verify the details against the original.' if result.get('manual_entry') else
                      'Rule-based extraction requires human verification. Confidence scores are not calibrated.')
    result['validation_flags']=[review_message,*[check['message'] for check in result['review_checks']['items'] if check['status']=='error']]
    return result
