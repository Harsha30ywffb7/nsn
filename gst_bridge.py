"""GST invoice preparation, strictly offline. Not a portal connector or tax engine."""
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
import json
from pathlib import Path
import re

EINVOICE_SCHEMA = 'https://einvoice6.gst.gov.in/content/notified-e-invoice-schema/'
EWAY_SCHEMA = 'https://docs.ewaybillgst.gov.in/apidocs/version1.03/generate-eway-bill.html'
MANUAL_GST = 'https://www.gst.gov.in/'
IST = timezone(timedelta(hours=5,minutes=30))
ZERO = Decimal('0.00')
PAISE = Decimal('0.01')
ALNUM = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'
STATE_CODES = {f'{i:02d}' for i in range(1,39)}
UQC = frozenset('BAG BAL BDL BKL BOU BOX BTL BUN CAN CBM CCM CMS CTN DOZ DRM GGK GMS GRS GYD KGS KLR KME LTR MLT MTR MTS NOS OTH PAC PCS PRS QTL ROL SET SQF SQM SQY TBS TGM THD TON TUB UGS UNT YDS'.split())
MAX_SOURCE = 2_000_000


class Problem(ValueError):
    pass


def _text(fields, key, minimum, maximum, label=None):
    label = label or key.replace('_',' ')
    value = fields.get(key,'')
    if not isinstance(value,str):
        raise Problem(f'Enter {label} as text.')
    value=value.strip()
    if not minimum <= len(value) <= maximum or any(ord(c)<32 for c in value):
        raise Problem(f'Check {label} ({minimum}–{maximum} characters).')
    return value


def _object(value,label):
    if not isinstance(value,dict):
        raise Problem(f'{label} must be an object.')
    return value


def _number(raw,label,scale=2,limit=10**12):
    if not isinstance(raw,(str,int,Decimal)) or type(raw) is bool:
        raise Problem(f'Use a decimal number for {label}.')
    value=str(raw).strip()
    if not re.fullmatch(r'[0-9]{1,13}(?:\.[0-9]{1,'+str(scale)+r'})?',value):
        raise Problem(f'Use a non-negative number with at most {scale} decimals for {label}.')
    result=Decimal(value)
    if not 0<=result<=limit:
        raise Problem(f'{label.capitalize()} exceeds the supported range.')
    return result


def rounding(n):
    return n.quantize(PAISE,rounding=ROUND_HALF_UP)


def gstin_check_digit(body):
    if not re.fullmatch('[0-9A-Z]{14}',body):
        raise Problem('Enter the first 14 alphanumeric GSTIN characters.')
    total=0
    for i,c in enumerate(reversed(body)):
        v=ALNUM.index(c)*(2 if i%2==0 else 1)
        q,r=divmod(v,36)
        total+=q+r
    return ALNUM[(-total)%36]


def _gstin(value,label,allow_urp=False):
    check=value.upper()
    if allow_urp and check=='URP':
        return check
    if not re.fullmatch(r'[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]',check) or check[-1]!=gstin_check_digit(check[:-1]):
        raise Problem(f'Check {label} GSTIN format or check character.')
    return check


def _date(value,label):
    try:
        result=date.fromisoformat(value)
        if result.isoformat()!=value:
            raise ValueError
        return result
    except (ValueError,TypeError) as e:
        raise Problem(f'Use YYYY-MM-DD for {label}.') from e


def _state(value,label):
    if value not in STATE_CODES:
        raise Problem(f'Enter an Indian two-digit state code for {label}.')
    return value


def _party(raw,section,allow_urp=False):
    f=_object(raw,section)
    gstin=_gstin(_text(f,'gstin',3,15,section+' GSTIN'),section,allow_urp)
    state=_state(_text(f,'state',2,2,section+' state'),section)
    if gstin!='URP' and gstin[:2]!=state:
        raise Problem(f'{section.capitalize()} GSTIN prefix must match the state code.')
    pin=_text(f,'pincode',6,6,section+' PIN code')
    if not re.fullmatch(r'[1-9][0-9]{5}',pin):
        raise Problem(f'Check the six-digit {section} PIN code.')
    return dict(Gstin=gstin,LglNm=_text(f,'legal_name',3,100,section+' legal name'),
                Addr1=_text(f,'address',1,100,section+' address'),
                Loc=_text(f,'city',1,50,section+' city'),Pin=int(pin),Stcd=state)


def _line(raw,i,interstate):
    f=_object(raw,f'item {i}')
    product=_text(f,'description',1,100,f'item {i} description')
    hsn=_text(f,'hsn',4,8,f'item {i} HSN')
    if not re.fullmatch(r'(?:[0-9]{4}|[0-9]{6}|[0-9]{8})',hsn):
        raise Problem(f'Enter a 4, 6, or 8-digit goods HSN for item {i}.')
    if set(hsn)=={'0'} or hsn.startswith('99'):
        raise Problem(f'This draft supports goods HSN only (item {i}).')
    unit=_text(f,'uqc',3,3,f'item {i} UQC').upper()
    if unit not in UQC:
        raise Problem(f'Unknown UQC for item {i}. Enter an approved code such as PCS.')
    qty=_number(f.get('quantity',''),'item quantity',3,10**7)
    rate=_number(f.get('gst_rate',''),'accountant-confirmed GST percentage',2,100)
    price=_number(f.get('unit_price',''),'item unit price',3,10**9)
    discount=_number(f.get('discount','0'),'item discount')
    gross=rounding(qty*price)
    if not qty or not price or discount>=gross:
        raise Problem(f'Item {i} must have a positive quantity and taxable amount.')
    taxable=rounding(gross-discount)
    full_tax=rounding(taxable*rate/100)
    half=rounding(taxable*rate/200)
    a,b,c=(ZERO,ZERO,full_tax) if interstate else (half,half,ZERO)
    return dict(SlNo=str(i),PrdDesc=product,IsServc='N',HsnCd=hsn,Qty=qty,Unit=unit,
                UnitPrice=price,TotAmt=gross,Discount=discount,AssAmt=taxable,GstRt=rate,
                CgstAmt=a,SgstAmt=b,IgstAmt=c,TotItemVal=taxable+a+b+c)


def validate(raw, purpose='invoice'):
    """Basic validation of standard domestic goods invoice. Never asserts applicability."""
    if purpose not in ('invoice','eway'):
        raise Problem('Choose e-Invoice or e-Way Bill.')
    f=_object(raw,'draft')
    if f.get('confirmed_standard_goods') is not True:
        raise Problem('Confirm this is a standard forward-charge domestic goods sale, reviewed by your accountant.')
    seller=_party(f.get('seller'),'seller')
    buyer=_party(f.get('buyer'),'buyer',allow_urp=purpose=='eway')
    if buyer['Gstin']==seller['Gstin']:
        raise Problem('Buyer and seller GSTIN cannot be the same in this sale draft.')
    pos=_state(_text(f,'place_of_supply',2,2,'place of supply'),'place of supply')
    if buyer['Stcd']!=pos:
        raise Problem('This draft supports standard transactions only: buyer state and place of supply must match.')
    inv_no=_text(f,'invoice_number',1,16,'invoice number').upper()
    if not re.fullmatch(r'[1-9A-Z][-0-9A-Z/]{0,15}',inv_no):
        raise Problem('Use the existing invoice number (max 16 characters, letters, digits, / or -).')
    inv_dt=_date(f.get('invoice_date'),'invoice date')
    if inv_dt>datetime.now(IST).date():
        raise Problem('Invoice date cannot be in the future.')
    items=f.get('items')
    if not isinstance(items,list) or not 1<=len(items)<=1000:
        raise Problem('Enter 1 to 1,000 goods lines.')
    interstate=seller['Stcd']!=pos
    lines=[_line(item,i,interstate) for i,item in enumerate(items,1)]
    def sumfield(name):
        return sum((r[name] for r in lines),ZERO)
    totals=dict(AssVal=sumfield('AssAmt'),CgstVal=sumfield('CgstAmt'),SgstVal=sumfield('SgstAmt'),
                IgstVal=sumfield('IgstAmt'),TotInvVal=sumfield('TotItemVal'))
    if totals['TotInvVal']>10**12:
        raise Problem('Invoice value is outside the supported draft range.')
    reviewed=_number(f.get('reviewed_invoice_total',''),'verified final invoice total')
    if reviewed!=totals['TotInvVal']:
        raise Problem(f'The calculated total ₹{totals["TotInvVal"]:.2f} does not match the verified invoice total.')
    return (seller,buyer,pos,inv_no,inv_dt,lines,totals,interstate)


def prepare_invoice(raw):
    seller,buyer,pos,number,day,lines,totals,_=validate(raw,'invoice')
    return {'Version':'1.1',
            'TranDtls':{'TaxSch':'GST','SupTyp':'B2B','RegRev':'N'},
            'DocDtls':{'Typ':'INV','No':number,'Dt':day.strftime('%d/%m/%Y')},
            'SellerDtls':seller,'BuyerDtls':dict(buyer,Pos=pos),
            'ItemList':lines,'ValDtls':totals}


def prepare_eway(raw):
    seller,buyer,pos,number,day,lines,totals,interstate=validate(raw,'eway')
    tr=_object(raw.get('transport'),'transport')
    distance=_number(tr.get('distance_km',''),'route distance in km',1,3999)
    if not distance or distance!=int(distance):
        raise Problem('Enter a positive whole route distance in km.')
    vehicle=_text(tr,'vehicle_number',4,15,'road vehicle number').replace(' ','').upper()
    if not re.fullmatch(r'[A-Z0-9]{7,15}',vehicle) or not any(x.isdigit() for x in vehicle):
        raise Problem('Check the road vehicle number.')
    transporter=_text(tr,'transporter_id',0,15,'enrolled transporter ID').upper()
    if transporter and not re.fullmatch(r'[0-9]{2}[0-9A-Z]{13}',transporter):
        raise Problem('Transporter ID should be 15 alphanumeric characters.')
    doc_no=_text(tr,'document_number',0,15,'transport document number').upper()
    doc_date=_text(tr,'document_date',0,10,'transport document date')
    if bool(doc_no)!=bool(doc_date):
        raise Problem('Enter both the transporter document number and date, or neither.')
    if doc_no and not re.fullmatch(r'[0-9A-Z/-]{1,15}',doc_no):
        raise Problem('Check the transport document number.')
    encoded_dt=_date(doc_date,'transport document date').strftime('%d/%m/%Y') if doc_date else ''
    if doc_date and _date(doc_date,'transport document date')>datetime.now(IST).date():
        raise Problem('Transport document date cannot be in the future.')
    def address(p,direction):
        code=int(p['Stcd'])
        return {direction+'Gstin':p['Gstin'],direction+'TrdName':p['LglNm'],
                direction+'Addr1':p['Addr1'],direction+'Addr2':'',direction+'Place':p['Loc'],
                direction+'Pincode':p['Pin'],direction+'StateCode':code,
                'act'+direction.title()+'StateCode':code}
    release=dict(supplyType='O',subSupplyType='1',docType='INV',docNo=number,
                 docDate=day.strftime('%d/%m/%Y'),transactionType=1,
                 totalValue=totals['AssVal'],cgstValue=totals['CgstVal'],sgstValue=totals['SgstVal'],
                 igstValue=totals['IgstVal'],cessValue=ZERO,cessNonAdvolValue=ZERO,otherValue=ZERO,
                 totInvValue=totals['TotInvVal'],transporterId=transporter,
                 transporterName=_text(tr,'transporter_name',0,100,'transporter name'),
                 transMode='1',transDistance=str(int(distance)),vehicleNo=vehicle,vehicleType='R',
                 transDocNo=doc_no,transDocDate=encoded_dt)
    for optional in ('transporterId','transporterName','transDocNo','transDocDate'):
        if not release[optional]: release.pop(optional)
    release.update(address(seller,'from'));release.update(address(buyer,'to'))
    release['itemList']=[dict(productName=r['PrdDesc'],productDesc=r['PrdDesc'],hsnCode=int(r['HsnCd']),
                     quantity=r['Qty'],qtyUnit=r['Unit'],taxableAmount=r['AssAmt'],
                     cgstRate=ZERO if interstate else r['GstRt']/2,
                     sgstRate=ZERO if interstate else r['GstRt']/2,
                     igstRate=r['GstRt'] if interstate else ZERO,cessRate=ZERO,cessNonadvol=ZERO)
                  for r in lines]
    return release


def template():
    def party():
        return dict(gstin='',legal_name='',address='',city='',pincode='',state='')
    return dict(confirmed_standard_goods=False,invoice_number='',
                invoice_date=datetime.now(IST).date().isoformat(),
                seller=party(),buyer=party(),place_of_supply='',reviewed_invoice_total='',
                items=[dict(description='',hsn='',uqc='PCS',quantity='1',unit_price='',discount='0',gst_rate='')],
                transport=dict(distance_km='',vehicle_number='',transporter_id='',transporter_name='',
                               document_number='',document_date=''))


def from_sale(db, reference):
    """Read existing POS lines. Never guess GST metadata or republish a receipt as a tax invoice."""
    import pos
    r=pos.get_sale(db,reference)
    if r['returns']:
        raise Problem('A sale with returns needs accountant handling; use a separate source invoice.')
    prep=template()
    prep['invoice_date']=datetime.fromtimestamp(r['ts'],IST).date().isoformat()
    prep['review_only_pos_reference']=r['ref']
    prep['review_only_pos_net_inr']=f"{Decimal(r['net'])/100:.2f}"
    prep['items']=[]
    for item in r['lines']:
        desc=' '.join(x for x in (item['name'],item['size'],item['color']) if x)[:100]
        prep['items'].append(dict(description=desc,hsn='',uqc='',
            quantity=str(item['qty']),unit_price='',discount='',gst_rate='',
            review_only_pos_unit_price=f"{Decimal(item['price'])/100:.2f}",
            review_only_pos_discount=f"{Decimal(item['discount'])/100:.2f}"))
    return prep


def loads(raw):
    if len(raw)>MAX_SOURCE:
        raise Problem('Use a draft under 2 MB.')
    try:
        def unique(pairs):
            data={}
            for name,value in pairs:
                if name in data:raise Problem(f'Draft has duplicate field {name!r}.')
                data[name]=value
            return data
        def no_constant(_):
            raise Problem('Draft cannot contain NaN or Infinity.')
        return _object(json.loads(raw,parse_float=Decimal,object_pairs_hook=unique,parse_constant=no_constant),'draft')
    except (json.JSONDecodeError,RecursionError) as e:
        raise Problem('Check draft JSON formatting.') from e


def dumps(value):
    """Decimal values stay JSON numbers; exact currency values never pass through floats."""
    def encode(v,level=0):
        if isinstance(v,Decimal):
            if not v.is_finite():raise Problem('Invalid draft decimal value.')
            return format(v,'f')
        if isinstance(v,dict):
            return '{\n'+',\n'.join('  '*(level+1)+json.dumps(k,ensure_ascii=False)+': '+encode(x,level+1)
                for k,x in v.items())+'\n'+'  '*level+'}'
        if isinstance(v,list):
            return '[\n'+',\n'.join('  '*(level+1)+encode(x,level+1)
                for x in v)+'\n'+'  '*level+']'
        return json.dumps(v,ensure_ascii=False,allow_nan=False)
    return encode(value)+'\n'


def show(desk,pane):
    """Owner opens local review editor. It writes a file only on explicit export."""
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    if getattr(desk,'role',None)!='owner':
        ttk.Label(pane,text='Owner access required.').pack(anchor='w')
        return
    desk.heading(pane,'GST & transport drafts',
        'Prepare standard goods data for CA review. This does not make or file an invoice, IRN or e-Way Bill.')
    top=ttk.Frame(pane);top.pack(fill='x')
    ref=tk.StringVar(pane)
    ttk.Label(top,text='Read existing POS bill').pack(side='left',padx=(0,4))
    ttk.Entry(top,textvariable=ref,width=16).pack(side='left',padx=(0,4))
    purpose=tk.StringVar(pane,value='e-Invoice (B2B)')
    chooser=ttk.Combobox(top,textvariable=purpose,state='readonly',width=18,
                        values=('e-Invoice (B2B)','e-Way Bill (road)'));chooser.pack(side='right')
    status=tk.StringVar(pane,value='Fill the worksheet with accountant-verified invoice values; no GSTIN or HSN guesswork.')
    bottom=ttk.Frame(pane);bottom.pack(side='bottom',fill='x')
    ttk.Label(bottom,textvariable=status,wraplength=850).pack(anchor='w',pady=5)
    frame=ttk.Frame(pane);frame.pack(fill='both',expand=True,pady=6)
    scroll=ttk.Scrollbar(frame);scroll.pack(side='right',fill='y')
    editor=tk.Text(frame,wrap='none',height=13,undo=True,yscrollcommand=scroll.set)
    editor.pack(fill='both',expand=True);scroll.configure(command=editor.yview)
    def set_text(data):
        editor.delete('1.0',tk.END);editor.insert('1.0',dumps(data))
    set_text(template())
    def staged():
        content=loads(editor.get('1.0','end-1c'))
        return (prepare_invoice(content) if purpose.get().startswith('e-Invoice') else prepare_eway(content))
    def refresh():
        try:
            payload=staged()
            if 'ValDtls' in payload:
                v=payload['ValDtls']; amount=v['TotInvVal']
                tax=v['CgstVal']+v['SgstVal']+v['IgstVal']
            else:
                amount=payload['totInvValue']
                tax=payload['cgstValue']+payload['sgstValue']+payload['igstValue']
            status.set(f'Local checks passed. Total ₹{amount:,.2f}; GST ₹{tax:,.2f}. Not submitted or portal-validated.')
            return payload
        except ValueError as e:
            status.set(str(e))
    def export_payload():
        payload=refresh()
        if payload is None:return
        label='einvoice' if purpose.get().startswith('e-Invoice') else 'eway'
        dest=filedialog.asksaveasfilename(parent=desk.root,initialfile=f'NSN-{label}-REVIEW-ONLY.draft.json',
                                          defaultextension='.json',filetypes=(('JSON draft','*.json'),))
        if dest:
            Path(dest).write_text(dumps(payload),encoding='utf-8')
            status.set('Saved draft locally. Confirm eligibility, values, official format and approval before any portal use.')
    def load():
        src=filedialog.askopenfilename(parent=desk.root,filetypes=(('JSON worksheet','*.json'),))
        if not src:return
        p=Path(src)
        try:
            if p.stat().st_size>MAX_SOURCE:raise Problem('Use a draft under 2 MB.')
            set_text(loads(p.read_text(encoding='utf-8-sig')))
            status.set('Worksheet loaded locally. Validate before exporting a draft.')
        except (ValueError,OSError) as e:
            messagebox.showwarning('GST worksheet',str(e),parent=desk.root)
    def worksheet_save():
        try:
            data=loads(editor.get('1.0','end-1c'))
        except ValueError as e:
            status.set(str(e));return
        dest=filedialog.asksaveasfilename(parent=desk.root,initialfile='NSN-GST-Worksheet.json',
                                          defaultextension='.json',filetypes=(('JSON worksheet','*.json'),))
        if dest:
            Path(dest).write_text(dumps(data),encoding='utf-8')
            status.set('Saved editable worksheet. Contains sensitive invoice fields; keep it private.')
    def source_sale():
        if not ref.get().strip():return
        try:
            with closing(desk.db()) as db:
                source=from_sale(db,ref.get().strip())
            set_text(source)
            status.set('Copied item descriptions and quantities only. Verify a separate source invoice and enter its actual tax fields.')
        except ValueError as e:
            status.set(str(e))
    def reset():
        if messagebox.askyesno('New worksheet','Clear unsaved edits and start a blank worksheet?',parent=desk.root):
            set_text(template());status.set('Blank worksheet. No amounts or rates are assumed.')
    ttk.Button(top,text='Load items',command=source_sale).pack(side='left')
    bar=ttk.Frame(bottom);bar.pack(fill='x')
    for label,fn in [('Blank worksheet',reset),('Load worksheet',load),('Save worksheet',worksheet_save),
                     ('Validate',refresh),('Export review JSON',export_payload)]:
        ttk.Button(bar,text=label,command=fn).pack(side='left',padx=(0,3))
