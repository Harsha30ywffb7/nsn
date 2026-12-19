"""Generate self-contained thermal-size PDF receipts with a crisp, vector claim QR."""
import io
import re
from qrencoder import QRCode,QRErrorCorrectLevel

def money(paise):
    return f"{paise//100:,}.{paise%100:02d}"

def receipt_items(sale):
    """Separate stored Buy/Get free units without changing invoice or stock lines."""
    if not re.search(r' \(Buy/Get\)(?: · [A-Z0-9-]+)?$',sale.get('offer_label','')):
        return sale['lines'], []
    paid=[]; free=[]
    for item in sale['lines']:
        price=item['price'];qty=item['qty'];discount=item.get('discount',0)
        pieces=discount//price if price>0 and 0<discount<=qty*price and discount%price==0 else 0
        if not pieces:
            paid.append(item);continue
        free.append(dict(item,qty=pieces,net=0,discount=price*pieces))
        if qty>pieces:
            paid.append(dict(item,qty=qty-pieces,discount=discount-price*pieces))
    return paid,free

def receipt_pricing(sale):
    """Items carry their pre-promotion amounts when a named Buy/Get discount is printed."""
    _,free=receipt_items(sale)
    if not free:return sale['lines'],[]
    paid=[]
    for item in sale['lines']:
        cut=item.get('discount',0);price=item['price'];qty=item['qty']
        was_free=price>0 and 0<cut<=price*qty and cut%price==0
        paid.append(dict(item,net=item['net']+cut,discount=0) if was_free else item)
    return paid,free

def _variant(item,fields):
    return " / ".join(str(item.get(k,'')).strip() for k in ('size','color','sku')
                      if k in fields and str(item.get(k,'')).strip())

def lines_for(sale, company, footer, fields=()):
    rows=[(company,12,True),("SALE RECEIPT - NOT A GST TAX INVOICE",7,False),
          (f"Bill {sale['ref']}   {sale.get('date','')}",8,False)]
    if "customer" in fields and sale.get("customer_name"):
        rows.append((str(sale["customer_name"]),8,False))
    rows.append(("-"*34,7,False))
    charged,free=receipt_pricing(sale)
    for item in charged:
        more=[str(item.get(k,'')).strip() for k in ('size','color','sku') if k in fields]
        more=[x for x in more if x]
        rows.append((str(item['name']),9,True))
        if more:rows.append((" / ".join(more),8,False))
        rows.append((f"{item['qty']} x INR {money(item['price'])}    INR {money(item['net'])}",8,False))
        if "discount" in fields and item.get("discount"):
            rows.append((f"Discount: INR {money(item['discount'])}",8,False))
    if free:
        rows.append((f"ITEMS SUBTOTAL INR {money(sum(x['net'] for x in charged))}",8,False))
        rows.append(("BUY/GET DISCOUNT",9,True))
        for item in free:
            rows.append((f"{item['qty']} x {item['name']}   -INR {money(item['discount'])}",9,True))
            tags=_variant(item,fields)
            if tags:rows.append((tags,8,False))
    rows.extend([("-"*34,7,False),(f"TOTAL INR {money(sale['net'])}",11,True),
                 (f"PAID INR {money(sale['paid'])}   DUE INR {money(sale['balance'])}",8,False)])
    if "method" in fields:
        for p in sale.get('payments',[]):rows.append((f"{p['mode'].upper()}: INR {money(p['amount'])}",8,False))
    if sale.get("adjustment_text"):rows.append((sale["adjustment_text"],8,False))
    if sale.get("coupon_text"):rows.append((sale["coupon_text"],8,True))
    if footer:rows.append((footer,9,True))
    return rows

def render(sale,company,footer,fields=(),qr_url=None,width_mm=80,font="Helvetica",font_size=9,custom_logo=None):
    from pathlib import Path
    from textwrap import wrap
    import zlib
    if width_mm not in (58,80):raise ValueError("Choose 58 mm or 80 mm receipt paper.")
    family={"Helvetica":("Helvetica","Helvetica-Bold"),"Times":("Times-Roman","Times-Bold"),"Courier":("Courier","Courier-Bold")}.get(font)
    if not family or font_size not in (8,9,10,11):raise ValueError("Choose a valid receipt font and size.")
    width=width_mm*72/25.4; left=12; right=width-12; inner=right-left
    if qr_url and not re.fullmatch(r'https?://[a-zA-Z0-9.:-]+/bill/[a-f0-9]{32}',qr_url):
        raise ValueError("Receipt QR must be a local rewards link.")
    # Layout coordinates are top-down; emitted as native text and vector lines.
    marks=[]; y=12; shift=font_size-9
    def clean(v):return re.sub(r'\s+',' ',str(v)).strip()
    def text(v,x,pt=8,bold=False,align='left'):
        val=clean(v)
        if val:marks.append(('t',val,x,y,pt,bold,align))
    def run(v,pt=8,bold=False,align='left',span=None,gap=4):
        nonlocal y
        ww=span or inner
        for row in wrap(clean(v),max(6,int(ww/(pt*.57))),break_long_words=True) or ['']:
            text(row, width/2 if align=='center' else left,pt,bold,align);y+=pt+gap
    def rule(gap=7,bold=False):
        nonlocal y
        marks.append(('l',left,right,y,0.95 if bold else 0.44));y+=gap
    logo=Path(__file__).with_name('receipt-fox.pgm')
    img=None
    dimensions=None
    if custom_logo is not None:
        dimensions=custom_logo
    elif logo.is_file():
        head,wh,mx,bitmap=logo.read_bytes().split(b'\n',3)
        if head==b'P5' and mx==b'255':
            w,h=map(int,wh.split())
            dimensions=(w,h,bitmap)
    if dimensions:
        w,h,bitmap=dimensions
        if len(bitmap)==w*h and 0<w<=512 and 0<h<=512:
            size=39;iw=size*w/max(w,h);ih=size*h/max(w,h)
            img=(w,h,zlib.compress(bitmap))
            marks.append(('i',(width-iw)/2,y,iw,ih));y+=ih+12
    if not img:y+=3
    run(company, 12+shift,True,'center',gap=2)
    y+=1
    run("SALE RECEIPT",8,True,'center',gap=3)
    run("NOT A GST TAX INVOICE",7,False,'center',gap=5)
    rule()
    run("BILL  "+sale['ref'],8+shift,True,gap=3)
    run(sale.get('date',''),8,gap=5)
    if "customer" in fields and sale.get("customer_name"):run(sale["customer_name"],8)
    rule(gap=8)
    text("ITEM",left,7,True);text("QTY",right-61,7,True,"right");text("AMOUNT (INR)",right,7,True,"right");y+=8
    rule(gap=8)
    charged,free=receipt_pricing(sale)
    for item in charged:
        run(item['name'],9+shift,True,gap=3)
        tags=[str(item.get(k,'')).strip() for k in ('size','color','sku') if k in fields and item.get(k)]
        if tags:run(" / ".join(tags),8+shift,gap=4)
        pt=8+shift
        text("@ "+money(item['price']),left,pt)
        text(str(item['qty']),right-61,pt,False,'right')
        text(money(item['net']),right,pt,True,'right');y+=pt+4
        if 'discount' in fields and item.get('discount'):run("Discount INR "+money(item['discount']),8,gap=2)
        y+=1
        rule(gap=8)
    if free:
        text("ITEMS SUBTOTAL",left,8+shift,True)
        text(money(sum(x['net'] for x in charged)),right,8+shift,True,'right');y+=14+shift
        rule(gap=9)
        run("BUY/GET DISCOUNT",9+shift,True,gap=4)
        for item in free:
            run(f"{item['qty']} x {item['name']}",9+shift,True,gap=3)
            tags=_variant(item,fields)
            if tags:run(tags,8+shift,gap=3)
            text("-"+money(item['discount']),right,9+shift,True,"right")
            y+=13+shift
        rule(gap=8)
    y+=6+shift
    text("TOTAL INR",left,11+shift,True)
    text(money(sale['net']),right,13+shift,True,'right');y+=17+shift
    text("Paid INR",left,8+shift);text(money(sale['paid']),right,9+shift,False,'right');y+=13
    text("Balance due INR",left,8+shift);text(money(sale['balance']),right,9+shift,False,'right');y+=13
    if 'method' in fields and sale.get("payments"):
        for p in sale['payments']:run(p["mode"].upper()+": INR "+money(p['amount']),7+shift,gap=4)
    if sale.get('adjustment_text'):run(sale['adjustment_text'],8,gap=3)
    if sale.get('coupon_text'):run(sale['coupon_text'],8,True,gap=3)
    rule(gap=10,bold=True)
    if footer:run(footer,9+shift,True,'center',gap=4)
    if qr_url:
        y+=1;run("SCAN TO CLAIM YOUR STAMP",8,True,'center',gap=3)
        q=QRCode(None,QRErrorCorrectLevel.M);q.addData(qr_url);q.make()
        side=min(102,inner-4); marks.append(('q',q.modules,(width-side)/2,y-4,side));y+=side+5
        run(("Scan once · Rewards card") if sale.get("mobile_data_qr") else "Shop Wi-Fi only · One use per bill",7,False,'center',gap=3)
    height=y+9
    if height>14000:raise ValueError("This receipt is too long for one thermal page. Export the item report instead.")
    def esc(v):return v.encode('cp1252','replace').decode('latin1').replace('\\','\\\\').replace('(','\\(').replace(')','\\)')
    def estimate(v,pt):
        if font=='Courier':return len(v)*pt*.6
        return sum(.27 if c in ' ilI.,:!' else .83 if c in 'MW@#' else .61 if c.isupper() else .51 for c in v)*pt
    cmds=[f"0.57 w 5 5 {width-10:.3f} {height-10:.3f} re S"]
    for row in marks:
        kind,*o=row
        if kind=='t':
            val,x,yy,pt,bold,align=o
            if align!='left':x-=estimate(val,pt)*(1 if align=='right' else .5)
            cmds.append(f"BT /F{2 if bold else 1} {pt} Tf {max(8,x):.2f} {height-yy:.2f} Td ({esc(val)}) Tj ET")
        elif kind=='l':
            a,b,yy,th=o;line_y=height-yy
            cmds.append(f"{th} w {a:.2f} {line_y:.2f} m {b:.2f} {line_y:.2f} l S")
        elif kind=='i':
            x,yy,w,h=o;cmds.append(f"q {w:.3f} 0 0 {h:.3f} {x:.3f} {height-yy-h:.3f} cm /Logo Do Q")
        else:
            m,x,yy,side=o;n=len(m);cell=side/(n+8);bottom=height-yy-side
            for r,line in enumerate(m):
                for j,on in enumerate(line):
                    if on:cmds.append(f"{x+(j+4)*cell:.4f} {bottom+(n-r+3)*cell:.4f} {cell:.4f} {cell:.4f} re f")
    stream='\n'.join(cmds).encode('latin1')
    logo_resource=" /XObject << /Logo 7 0 R >>" if img else ""
    objects=[b'<< /Type /Catalog /Pages 2 0 R >>',b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width:.2f} {height:.2f}] /Resources << /Font << /F1 4 0 R /F2 5 0 R >>{logo_resource} >> /Contents 6 0 R >>'.encode(),
        f'<< /Type /Font /Subtype /Type1 /BaseFont /{family[0]} /Encoding /WinAnsiEncoding >>'.encode(),
        f'<< /Type /Font /Subtype /Type1 /BaseFont /{family[1]} /Encoding /WinAnsiEncoding >>'.encode(),
        f'<< /Length {len(stream)} >>\nstream\n'.encode()+stream+b'\nendstream']
    if img:
        w,h,raw=img
        objects.append(f'<< /Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode /Length {len(raw)} >>\nstream\n'.encode()+raw+b'\nendstream')
    out=io.BytesIO();out.write(b'%PDF-1.4\n%\xe2\xe3\xcf\xd3\n');offsets=[]
    for i,obj in enumerate(objects,1):
        offsets.append(out.tell());out.write(f'{i} 0 obj\n'.encode()+obj+b'\nendobj\n')
    xref=out.tell();out.write(f'xref\n0 {len(objects)+1}\n0000000000 65535 f \n'.encode())
    for entry in offsets:out.write(f'{entry:010d} 00000 n \n'.encode())
    out.write(f'trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode())
    return out.getvalue()
