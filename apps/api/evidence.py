"""Source regions normalized to the original page as displayed, including rotation."""
import math

def rotate_box(box,rotation):
    x0,y0,x1,y1=box
    if rotation==90:return [1-y1,x0,1-y0,x1]
    if rotation==180:return [1-x1,1-y1,1-x0,1-y0]
    if rotation==270:return [y0,1-x1,y1,1-x0]
    return list(box)

def normalized_rect(page,rect):
    if not all(math.isfinite(value) for value in rect):return None
    # Rotation-matrix translation offsets in PyMuPDF do not include UserUnit.
    # Normalize in unrotated dimensions first, then rotate the unit square.
    width,height=page.rect.width,page.rect.height
    if page.rotation in (90,270):width,height=height,width
    box=rotate_box([rect[0]/width,rect[1]/height,rect[2]/width,rect[3]/height],page.rotation)
    box=[max(0,min(1,value)) for value in box]
    return box if box[2]>box[0] and box[3]>box[1] else None

def source_region(page,raw,matched_text,ocr_regions=None):
    evidence={'text':matched_text,'bbox':None,'display_bbox':None,'source':'ocr' if ocr_regions is not None else 'native'}
    if not raw.strip():return evidence
    if ocr_regions is not None:
        # OCR positions refer to the rendered (already rotated/cropped) page.
        candidates=[region for region in ocr_regions if raw.strip().casefold() in region['text'].casefold()]
        if candidates:
            region=min(candidates,key=lambda item:len(item['text']))
            evidence['display_bbox']=region['display_bbox']
            x0,y0,x1,y1=rotate_box(region['display_bbox'],(-page.rotation)%360)
            width,height=page.rect.width,page.rect.height
            if page.rotation in (90,270):width,height=height,width
            evidence['bbox']=[x0*width,y0*height,x1*width,y1*height]
        return evidence
    boxes=page.search_for(raw.strip())
    context=page.search_for(matched_text.strip())
    if boxes:
        # Repeated amounts on a page must use their matching label's region.
        contextual=[box for box in boxes if any(box.intersects(region) for region in context)]
        box=(contextual or boxes)[0]
    elif context:box=context[0]
    else:return evidence
    evidence['bbox']=list(box)
    evidence['display_bbox']=normalized_rect(page,box)
    return evidence

def ocr_region(text,box,width,height):
    try:
        points=[(float(point[0]),float(point[1])) for point in box]
        if not points or not all(math.isfinite(value) for point in points for value in point) or not width>0 or not height>0:return None
        values=[min(point[0] for point in points)/width,min(point[1] for point in points)/height,max(point[0] for point in points)/width,max(point[1] for point in points)/height]
    except (TypeError,ValueError,IndexError):return None
    if not all(math.isfinite(value) for value in values):return None
    values=[max(0,min(1,float(value))) for value in values]
    if values[2]<=values[0] or values[3]<=values[1]:return None
    return {'text':str(text),'display_bbox':values}
