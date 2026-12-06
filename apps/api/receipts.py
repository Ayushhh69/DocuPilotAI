"""Extract receipt candidates from spatially grouped OCR text."""
import hashlib
import re
import unicodedata
from datetime import date

from apps.api.line_extraction import NUM, PREFIX, lines, number, text, union

TOTAL = re.compile(rf'^\W*(?:grand\s*total|total(?:\s+for\s*\d+\s*items)?|amount\s+due)\s*:?\s*{PREFIX}({NUM})\s*$', re.I)
TIMESTAMP = re.compile(r'(?<!\d)(\d{1,4})([./-])(\d{1,2})\2(\d{2,4})\s+\d{1,2}:\d{2}')
JOINED_TIMESTAMP = re.compile(r'(?<=\d)(\d{2})([/.-])(\d{2})\2(\d{4})\s+\d{1,2}:\d{2}')
TOTAL_LABEL = re.compile(r'^\W*(?:grand\s*total|total(?:\s+for\s*\d+\s*items)?|amount\s+due)\s*:?$', re.I)
SUBTOTAL_LABEL = re.compile(r'^\s*sub\s*total\s*:?$', re.I)
TAX_LABEL = re.compile(r'^\s*(?:total\s+tax|(?:sales\s+)?tax\s*\d*)\s*:?$', re.I)
TENDER_LABEL = re.compile(r'^\s*(?:cash|debit|credit|shopping\s*card)\s*tend(?:er)?\s*:?$', re.I)
CHANGE_LABEL = re.compile(r'^\s*change\s+due\s*:?$', re.I)
MONEY = re.compile(rf'^\s*{PREFIX}(\d[\d,]*\.\d{{2}})\s*$')
MERCHANT_LINK = re.compile(r'\b(?:[a-z0-9-]+\.)+([a-z][a-z0-9-]{2,})\.com\b', re.I)
REFERENCE = re.compile(r'(?:\b(?:receipt|transaction|trans)\s*(?:no\.?|number|#|:)|(?<![A-Z])TR\s*#)\s*([A-Z0-9][A-Z0-9/-]+)', re.I)
ITEM = re.compile(rf'^(.+?)\s+{PREFIX}(\d[\d,]*\.\d{{2}})(?:\s*[A-Z]{{1,2}})?$', re.I)
NON_ITEM = re.compile(r'^(?:sub\s*total|tax|sales\s*tax|discount|savings|cash|change|tender|payment|balance|round|total|thank|manager|open|date|time)\b', re.I)
US_ADDRESS = re.compile(r'\b(?:AL|AK|AZ|AR|CA|CO|CT|DE|DC|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY)\s*\d{5}(?:-\d{4})?\b')
HEADER_NOISE = re.compile(r'https?[:/]|www\.|\.(?:com|net|org)\b|^(?:thank\s*you|welcome|survey|store\s*#|see\s*back|give\s*us|I?D\s*#)|\d{3}[- )]+\d{3}[- ]+\d{4}', re.I)


def _date(match, month_first):
    first, separator, second, third = match.groups()
    a, b, c = map(int, (first, second, third))
    if len(first) == 4:
        year, month, day = a, b, c
    else:
        year = c + (2000 if c < 70 else 1900) if len(third) == 2 else c
        if a > 12 or separator == '.' or (b <= 12 and not month_first and a == b):
            day, month = a, b
        elif b > 12 or month_first:
            month, day = a, b
        else:
            return ''
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return ''


def reconcile_total(rows):
    """Recover a missing total when tax math agrees with nearby total or tender evidence."""
    amounts = []
    for index, (value, box) in enumerate(rows):
        if match := MONEY.fullmatch(value):
            try:
                amounts.append((number(match[1])[1], box, index))
            except ValueError:
                continue

    def nearby(box, drift=.5):
        height = box[3] - box[1]
        center = (box[1] + box[3]) / 2
        return sorted(
            ((abs((right[1] + right[3]) / 2 - center), value, index)
             for value, right, index in amounts
             if right[0] >= box[2] and abs((right[1] + right[3]) / 2 - center) <= drift * height),
            key=lambda candidate: candidate[0],
        )

    for index, (label, box) in enumerate(rows):
        if not SUBTOTAL_LABEL.fullmatch(label) or not (subtotal := nearby(box)):
            continue
        total_labels = [i for i, (value, other) in enumerate(rows)
                        if TOTAL_LABEL.fullmatch(value) and 0 < other[1] - box[1] < .18]
        if len(total_labels) != 1:
            continue
        total_index = total_labels[0]
        total_box = rows[total_index][1]
        tax_rows = [(i, value, choices[0]) for i, (value, other) in enumerate(rows)
                    if box[1] < other[1] < total_box[1] + .17 and TAX_LABEL.fullmatch(value)
                    and (choices := nearby(other))]
        if not tax_rows:
            continue
        tax_rows = [row for row in tax_rows if row[1].lower().startswith('total')] or tax_rows
        expected = subtotal[0][1] + sum(choice[1] for _, _, choice in tax_rows)
        supporting = [total_index, index, subtotal[0][2]]
        for tax_index, _, choice in tax_rows:
            supporting.extend([tax_index, choice[2]])
        match = next((i for _, value, i in nearby(total_box, 1) if value == expected), None)
        if match is not None:
            return format(expected, '.2f'), supporting + [match]
        tender = [(i, choices[0]) for i, (value, other) in enumerate(rows)
                  if 0 < other[1] - total_box[1] < .08 and TENDER_LABEL.fullmatch(value)
                  and (choices := nearby(other))]
        change = [(i, choices[0]) for i, (value, other) in enumerate(rows)
                  if 0 < other[1] - total_box[1] < .10 and CHANGE_LABEL.fullmatch(value)
                  and (choices := nearby(other))]
        if len(tender) == len(change) == 1 and tender[0][1][1] - change[0][1][1] == expected:
            for label_index, (_, _, amount_index) in tender + change:
                supporting.extend([label_index, amount_index])
            return format(expected, '.2f'), supporting
    return None


def extract_receipt(regions):
    tokens = [{'text': region['text'], 'box': region['display_bbox']} for region in regions]
    grouped = [(unicodedata.normalize('NFKC', text(line)), union(line)) for line in lines(tokens)]
    # Wide row groups can merge adjacent text on skewed receipts. Keep standalone
    # OCR spans as alternate evidence for fields that fit in a single span.
    standalone = [(unicodedata.normalize('NFKC', token['text']), token['box']) for token in tokens]
    evidence_rows = grouped + standalone
    for label, left in standalone:
        if not TOTAL_LABEL.fullmatch(label):
            continue
        candidates = []
        for value, right in standalone:
            overlap = min(left[3], right[3]) - max(left[1], right[1])
            if right[0] >= left[2] and overlap >= .6 * min(left[3] - left[1], right[3] - right[1]):
                candidates.append((right[0], value, right))
        if candidates:
            _, value, right = min(candidates, key=lambda candidate: candidate[0])
            evidence_rows.append((f'{label} {value}', union([{'box': left}, {'box': right}])))
    totals = [(index, match) for index, (value, _) in enumerate(evidence_rows)
              if (match := TOTAL.fullmatch(re.sub(r'(?<=\d),\s+(?=\d)', ',', value)))]
    timestamps = [(index, match) for index, (value, _) in enumerate(evidence_rows)
                  if (match := TIMESTAMP.search(value) or JOINED_TIMESTAMP.search(value))]
    references = [(index, match) for index, (value, _) in enumerate(evidence_rows) if (match := REFERENCE.search(value))]
    item_rows = [(index, match) for index, (value, _) in enumerate(grouped)
                 if len(value) <= 100 and not NON_ITEM.match(value)
                 and (match := ITEM.fullmatch(value)) and re.search(r'[A-Za-z]{3}', match[1])]
    if not ((totals and (timestamps or references)) or (item_rows and (timestamps or references))
            or (len(item_rows) >= 3 and any(re.search(r'\btax\b', value, re.I) for value, _ in grouped))):
        return None

    def evidence(index):
        raw, box = evidence_rows[index]
        return {'page': 1, 'text': raw, 'display_bbox': box, 'bbox': None, 'source': 'ocr'}

    def field(value, index):
        return {'value': value, 'raw': evidence_rows[index][0], 'confidence': 'Receipt candidate', 'evidence': [evidence(index)]}

    fields = {}
    try:
        numbers = {number(match[1])[1] for _, match in totals}
    except ValueError:
        numbers = set()
    if len(numbers) == 1:
        total_index, _ = totals[0]
        fields['invoice_total'] = field(number(totals[0][1][1])[0], total_index)
    elif not totals and (reconciled := reconcile_total(standalone)):
        amount, indices = reconciled
        indices = [len(grouped) + index for index in indices]
        fields['invoice_total'] = field(amount, indices[0])
        fields['invoice_total']['confidence'] = 'Reconciled receipt candidate'
        fields['invoice_total']['evidence'] = [evidence(index) for index in indices]
    us_address = any(US_ADDRESS.search(value) for value, _ in grouped[:12])
    month_first = us_address or any(int(match[3]) > 12 for _, match in timestamps)
    dates = [(index, value) for index, match in timestamps if (value := _date(match, month_first))]
    if dates and len({value for _, value in dates}) == 1:
        fields['invoice_date'] = field(dates[0][1], dates[0][0])

    total_top = min((box[1] for value, box in standalone if TOTAL_LABEL.fullmatch(value)), default=1)
    total_top = min(total_top, *(evidence_rows[index][1][1] for index, _ in totals)) if totals else total_top
    first_item = min((grouped[index][1][1] for index, _ in item_rows), default=total_top)
    header_indexes = sorted(range(len(grouped)), key=lambda index: grouped[index][1][1])
    shop_index = next((index for index in header_indexes
                       if (value := grouped[index][0]) and (box := grouped[index][1])
                       and box[1] < min(total_top, first_item, .36) and len(value) <= 70
                       and sum(letter.isalpha() for letter in value) >= 3
                       and sum(letter.isdigit() for letter in value) <= 2
                       and not NON_ITEM.match(value) and not HEADER_NOISE.search(value)), None)
    if shop_index is not None:
        shop, shop_box = grouped[shop_index]
        fields['supplier_name'] = field(shop, shop_index)
        next_index = shop_index + 1
        if next_index < len(grouped):
            suffix, suffix_box = grouped[next_index]
            center_offset = abs(sum(shop_box[0::2]) - sum(suffix_box[0::2])) / 2
            if (re.fullmatch(r'[A-Z]{3,12}', suffix) and center_offset < .04
                    and suffix_box[1] - shop_box[3] < .015
                    and suffix_box[3] <= min(first_item, total_top, .30)):
                fields['supplier_name'] = field(f'{shop} {suffix}', shop_index)
                fields['supplier_name']['evidence'].append(evidence(next_index))
    elif references:
        # Prefer the printed header. A single merchant subdomain can supply a
        # candidate when the logo cropped out of a POS receipt.
        domains = [(i, match[1]) for i, (value, _) in enumerate(standalone)
                   if (match := MERCHANT_LINK.search(value)) and not value.lower().startswith('www.')]
        if domains and len({name.lower() for _, name in domains}) == 1:
            index, name = domains[0]
            fields['supplier_name'] = field(name.capitalize(), len(grouped) + index)
    if references and len({match[1] for _, match in references}) == 1:
        index, match = references[0]
        fields['invoice_number'] = field(match[1], index)

    suggestions = []
    if shop_index is not None:
        shop_bottom = evidence_rows[shop_index][1][3]
        for index, match in item_rows:
            value, box = grouped[index]
            if not shop_bottom <= box[1] < total_top:
                continue
            description = re.sub(r'\s+\d{6,}[A-Z]*$', '', match[1]).strip()
            try:
                line_total, _ = number(match[2])
            except ValueError:
                continue
            source_id = hashlib.sha256(repr((index, box, value)).encode()).hexdigest()[:24]
            suggestions.append({'description': description[:500], 'quantity': '', 'unit_price': '',
                                'line_total': line_total, 'source_id': source_id, 'evidence': [evidence(index)],
                                'needs_review': True, 'missing_fields': ['quantity', 'unit_price']})
            if len(suggestions) == 500:
                break
    currency = 'USD' if us_address else None
    return fields, suggestions, currency
