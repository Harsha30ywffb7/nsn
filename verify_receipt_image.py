"""Optional print-geometry and QR decoding verification, no physical printer needed."""
from tempfile import TemporaryDirectory
from pathlib import Path
from PIL import Image
import fitz, zxingcpp
from receipt import render
qr='http://192.168.50.3:8780/bill/' + ('3a'*16)
sample={'ref':'TEST-001','date':'18 Dec 2026','net':250000,'paid':250000,'balance':0,
        'lines':[dict(name='Demo Kurta',qty=1,price=250000,net=250000,sku='K-1',size='M',color='Navy')],
        'payments':[dict(mode='upi',amount=250000)]}
for width in (58,80):
    raw=render(sample,"NSN Textiles and Collections","Thank you for visiting",("color","size","method"),qr,width)
    with fitz.open(stream=raw,filetype='pdf') as doc:
        p=doc[0]
        assert abs(p.rect.width-width*72/25.4)<.02
        px=p.get_pixmap(dpi=203)
        img=Image.frombytes("RGB",(px.width,px.height),px.samples)
        found=zxingcpp.read_barcodes(img)
        assert any(x.text==qr for x in found),repr(found)
        print(f"PASS: {width} mm receipt raster at 203 dpi; printed vector QR decodes to exact paid-bill URL.")
