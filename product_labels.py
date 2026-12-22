"""Exact-size vector retail stickers. Code 128 B/C and existing product QR."""
from dataclasses import dataclass
from pathlib import Path
import re
from qrencoder import QRCode, QRErrorCorrectLevel
import pos
import struct, zlib

DPI=203
DOT_TO_PT=72/DPI
PAGE_MM={"50 x 25 mm":(50,25),"38 x 25 mm":(38,25),"60 x 30 mm":(60,30),"75 x 35 mm":(75,35)}
DEFAULT_SIZE="50 x 25 mm"
DEFAULT_KIND="Code 128 (1D)"
QR_KIND="QR (2D)"
MAX_LABELS=500
TEXT_PTS=7.5
TEXT_BASELINE_DOTS=12
# Code 128 symbol-element module widths; indexed 0..106 (including Stop).
# The standardized table describes factual width data, not GS1 item registration.
WIDTHS="""212222 222122 222221 121223 121322 131222 122213 122312 132212 221213 221312 231212 112232 122132 122231 113222 123122 123221 223211 221132 221231 213212 223112 312131 311222 321122 321221 312212 322112 322211 212123 212321 232121 111323 131123 131321 112313 132113 132311 211313 231113 231311 112133 112331 132131 113123 113321 133121 313121 211331 231131 213113 213311 213131 311123 311321 331121 312113 312311 332111 314111 221411 431111 111224 111422 121124 121421 141122 141221 112214 112412 122114 122411 142112 142211 241211 221114 413111 241112 134111 111242 121142 121241 114212 124112 124211 411212 421112 421211 212141 214121 412121 111143 111341 131141 114113 114311 411113 411311 113141 114131 311141 411131 211412 211214 211232 2331112""".split()

@dataclass(frozen=True)
class Label:
    w: int
    h: int
    mm: tuple
    rects: tuple  # x,y,w,h in nominal 203-dpi dots, y downward
    code: str
    module: int
    caption: str = ""

def marks_for_128(code):
    if not isinstance(code,str) or not re.fullmatch(r"[ -~]{1,90}",code):
        raise pos.Problem("1D Code 128 accepts plain ASCII text. Use a 2-D label for a different code.")
    if len(code)%2==0 and code.isascii() and code.isdigit():
        start=105
        payload=[int(code[i:i+2]) for i in range(0,len(code),2)]
    else:
        start=104
        payload=[ord(c)-32 for c in code]
    check=(start+sum(i*v for i,v in enumerate(payload,1)))%103
    return start,*payload,check,106

def scan_code(item):
    # Unmigrated existing items keep their SKU fallback; nothing changes on preview/print.
    return item.get("barcode") or item["sku"]

def make_label(item,size=DEFAULT_SIZE,kind=DEFAULT_KIND):
    mm=PAGE_MM.get(size)
    if not mm:raise pos.Problem("Choose a supported label size.")
    if kind not in (DEFAULT_KIND,QR_KIND):raise pos.Problem("Choose 1D barcode or 2D QR.")
    w,h=(int(round(v*DPI/25.4)) for v in mm)
    code=scan_code(item)
    rects=[]
    if kind==DEFAULT_KIND:
        widths=tuple(int(i) for k in marks_for_128(code) for i in WIDTHS[k])
        modules=sum(widths)+20
        dx=min(3,(w-12)//modules)
        if dx<2:raise pos.Problem(f"{item['sku']}: 1D code doesn't fit this paper at a readable width. Choose a wider label or QR.")
        x=(w-modules*dx)//2+10*dx
        top=8; bottom=h-44
        for i,n in enumerate(widths):
            if i%2==0:rects.append((x,top,n*dx,bottom-top))
            x+=n*dx
    else:
        q=QRCode(None,QRErrorCorrectLevel.M);q.addData(code);q.make()
        matrix=q.modules
        bits=len(matrix)+8
        dx=(min(w,h)-8)//bits
        if dx<3:raise pos.Problem(f"{item['sku']}: QR doesn't fit this label. Choose a larger template.")
        side=bits*dx;left=(w-side)//2;top=(h-side)//2
        for y,row in enumerate(matrix):
            for x,on in enumerate(row):
                if on:rects.append((left+(x+4)*dx,top+(y+4)*dx,dx,dx))
    return Label(w,h,mm,tuple(rects),code,dx,code if kind==DEFAULT_KIND else "")

def batch(items,size=DEFAULT_SIZE,kind=DEFAULT_KIND,*,copies=1):
    if not items:raise pos.Problem("Select at least one product.")
    if type(copies) is not int or not 1<=copies or len(items)*copies>MAX_LABELS:
        raise pos.Problem(f"Choose positive copies per product, up to {MAX_LABELS} labels total.")
    return tuple(l for i in items for l in (make_label(i,size,kind),)*copies)

def pdf_bytes(labels):
    """Each page matches a single die-cut sticker's physical media size."""
    if not labels or len(labels)>MAX_LABELS:raise pos.Problem("No valid label batch.")
    objects=[b"<< /Type /Catalog /Pages 2 0 R /ViewerPreferences << /PrintScaling /None >> >>",None]
    children=[]
    for label in labels:
        wpt,hpt=[m*72/25.4 for m in label.mm]
        k=DOT_TO_PT
        lines=["0 g"]
        for x,y,w,h in label.rects:
            lines.append(f"{x*k:.4f} {hpt-(y+h)*k:.4f} {w*k:.4f} {h*k:.4f} re f")
        resources="<< >>"
        if label.caption:
            # Base-14 Courier Bold is monospaced, with 0.6 em advance.
            # Hex string keeps literal PDF delimiters in manual codes safe.
            resources="<< /Font << /Number << /Type /Font /Subtype /Type1 /BaseFont /Courier-Bold >> >> >>"
            advance=len(label.caption)*TEXT_PTS*.6
            x=(wpt-advance)/2
            y=TEXT_BASELINE_DOTS*k
            encoded=label.caption.encode("ascii").hex()
            lines.append(f"BT /Number {TEXT_PTS} Tf {x:.4f} {y:.4f} Td <{encoded}> Tj ET")
        content="\n".join(lines).encode("ascii")
        page=len(objects)+1;child=page+1;children.append(f"{page} 0 R")
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {wpt:.5f} {hpt:.5f}] /Resources {resources} /Contents {child} 0 R >>".encode())
        objects.append(f"<< /Length {len(content)} >>\nstream\n".encode()+content+b"\nendstream")
    objects[1]=f"<< /Type /Pages /Count {len(children)} /Kids [{' '.join(children)}] >>".encode()
    pdf=bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n");offsets=[]
    for i,obj in enumerate(objects,1):
        offsets.append(len(pdf))
        pdf.extend(f"{i} 0 obj\n".encode()+obj+b"\nendobj\n")
    xref=len(pdf)
    pdf.extend(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode())
    for n in offsets:pdf.extend(f"{n:010d} 00000 n \n".encode())
    pdf.extend(f"trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(pdf)

def write_pdf(path,labels):
    Path(path).write_bytes(pdf_bytes(labels))

def scan_test_png(path, label, scale=4):
    """Write a lossless integer-scaled black/white PNG for scanner testing."""
    scale=max(1,int(scale)); w,h=label.w*scale,label.h*scale
    rows=[]
    for y in range(h):
        row=bytearray([0]); sy=y//scale; bits=bytearray([255])*w
        for x0,y0,rw,rh in label.rects:
            if y0<=sy<y0+rh:
                a=x0*scale; b=(x0+rw)*scale; bits[a:b]=b'\0'*(b-a)
        row.extend(bits);rows.append(bytes(row))
    raw=b''.join(rows)
    def chunk(kind,data): return struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data)&0xffffffff)
    png=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,0,0,0,0))+chunk(b'IDAT',zlib.compress(raw,9))+chunk(b'IEND',b'')
    Path(path).write_bytes(png)


def send_labels(labels,printer):
    """Submit a PDF to an installed label printer; keep Windows files for its asynchronous handler."""
    import os, tempfile, receipt_printer
    fd,path=tempfile.mkstemp(prefix="nsn-labels-",suffix=".pdf")
    os.close(fd)
    try:
        write_pdf(path,labels)
        receipt_printer.print_pdf(path,printer)
    except Exception:
        try: os.unlink(path)
        except OSError: pass
        raise
    if os.name!="nt":
        try: os.unlink(path)
        except OSError: pass

def show(desk,items):
    """Inventory -> Print Barcodes. Preview stays strictly local."""
    import os
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
    items=tuple(items)
    if not items:raise pos.Problem("Select one or more items to print.")
    win=tk.Toplevel(desk.root)
    win.title("Print Barcodes · one sticker per page")
    win.transient(desk.root)
    win.geometry("770x535");win.minsize(650,465)
    body=ttk.Frame(win,padding=14);body.pack(fill="both",expand=True)
    desk.heading(body,"Print Barcodes",f"{len(items)} selected products · Black barcode + code below; QR has no text")
    form=ttk.Frame(body);form.pack(fill="x",pady=(6,3))
    fmt=tk.StringVar(value=DEFAULT_KIND);paper=tk.StringVar(value=DEFAULT_SIZE);num=tk.StringVar(value="1")
    for title,var,options in (("Code type",fmt,(DEFAULT_KIND,QR_KIND)),("Sticker roll",paper,tuple(PAGE_MM))):
        cell=ttk.Frame(form);cell.pack(side="left",padx=(0,12))
        ttk.Label(cell,text=title).pack(anchor="w")
        ttk.Combobox(cell,textvariable=var,values=options,state="readonly",width=18).pack(anchor="w")
    cell=ttk.Frame(form);cell.pack(side="left")
    ttk.Label(cell,text="Copies per product").pack(anchor="w")
    ttk.Entry(cell,textvariable=num,width=8).pack(anchor="w")
    display=ttk.Frame(body);display.pack(fill="both",expand=True,pady=12)
    list_frame=ttk.Frame(display);list_frame.pack(side="left",fill="both",padx=(0,12))
    listing=ttk.Treeview(list_frame,columns=("product",),show="headings",selectmode="browse",height=10)
    listing.heading("product",text="Selected products");listing.column("product",width=210)
    scrollbar=ttk.Scrollbar(list_frame,orient="vertical",command=listing.yview)
    listing.configure(yscrollcommand=scrollbar.set)
    scrollbar.pack(side="right",fill="y");listing.pack(fill="both",expand=True)
    for posn,item in enumerate(items):
        listing.insert("","end",iid=str(posn),values=(f"{item['sku']}  {item['name']}",))
    preview_canvas=tk.Canvas(display,width=435,height=232,bg="#ececee",highlightthickness=0)
    preview_canvas.pack(side="left",fill="both",expand=True)
    status=tk.StringVar()
    ttk.Label(body,textvariable=status,wraplength=710).pack(anchor="w",pady=(0,2))
    ttk.Label(body,text="Set the printer paper size to match the roll and use Actual size / 100%. Test one sticker first.",
              wraplength=710).pack(anchor="w",pady=(0,8))
    import receipt_printer
    printer_row=ttk.Frame(body);printer_row.pack(fill="x",pady=(0,6))
    selected_printer=tk.StringVar(value=desk.cfg("label_printer"))
    ttk.Label(printer_row,text="Label printer").pack(side="left")
    printer_box=ttk.Combobox(printer_row,textvariable=selected_printer,state="readonly",width=35)
    printer_box.pack(side="left",padx=6)
    def refresh_printers():
        try:
            names=receipt_printer.printers()
        except Exception as e:
            printer_box["values"]=()
            selected_printer.set("")
            status.set(f"Could not list printers: {e}")
            return
        printer_box["values"]=names
        if selected_printer.get() not in names: selected_printer.set("")
    printer_box.configure(postcommand=refresh_printers)
    ttk.Button(printer_row,text="Refresh",command=refresh_printers).pack(side="left")
    refresh_printers()
    controls=ttk.Frame(body);controls.pack(fill="x")
    def copies():
        if not re.fullmatch(r"[1-9][0-9]{0,2}",num.get().strip()):
            raise pos.Problem("Enter a whole number of copies per product.")
        return int(num.get())
    def redraw(*_):
        preview_canvas.delete("all")
        try:
            chosen=listing.selection()
            i=int(chosen[0]) if chosen else 0
            label=make_label(items[i],paper.get(),fmt.get())
            count=copies()*len(items)
            if count>MAX_LABELS:raise pos.Problem(f"Select up to {MAX_LABELS} stickers per batch.")
        except pos.Problem as e:
            status.set(str(e));return
        cw=max(preview_canvas.winfo_width(),80)
        ch=max(preview_canvas.winfo_height(),80)
        scale=max(1,int(min((cw-18)/label.w,(ch-18)/label.h)))
        left=(cw-label.w*scale)/2;top=(ch-label.h*scale)/2
        preview_canvas.create_rectangle(left,top,left+label.w*scale,top+label.h*scale,fill="white",outline="")
        for x,y,w,h in label.rects:
            preview_canvas.create_rectangle(int(left+x*scale),int(top+y*scale),int(left+(x+w)*scale),int(top+(y+h)*scale),fill="black",outline="")
        if label.caption:
            preview_canvas.create_text(
                cw/2,top+(label.h-TEXT_BASELINE_DOTS+2)*scale,
                text=label.caption,fill="black",anchor="s",
                font=("Courier New",-max(1,round(TEXT_PTS/DOT_TO_PT*scale)),"bold"))
        status.set(f"Preview: {items[i]['sku']} · {count} total stickers · {paper.get()}.")
    def print_labels():
        try:
            printer=selected_printer.get()
            if not printer: raise ValueError("Choose an installed label printer first.")
            labels=batch(items,paper.get(),fmt.get(),copies=copies())
            send_labels(labels,printer)
        except Exception as e:
            messagebox.showerror("Labels not submitted",str(e),parent=win)
            return
        status.set(f"{len(labels)} labels submitted to {printer}. Check output and scale.")
    def save(open_print=False):
        try:
            labels=batch(items,paper.get(),fmt.get(),copies=copies())
            path=filedialog.asksaveasfilename(parent=win,initialfile="NSN-product-labels.pdf",
                             defaultextension=".pdf",filetypes=[("PDF","*.pdf")])
            if not path:return
            write_pdf(path,labels)
        except (pos.Problem,OSError) as e:
            messagebox.showerror("Labels not saved",str(e),parent=win);return
        if open_print and os.name=="nt":
            try:os.startfile(str(Path(path).resolve()))
            except OSError:
                messagebox.showwarning("PDF saved", "Open the saved PDF in your Windows PDF viewer, then press Ctrl+P.",parent=win)
                return
            status.set(f"{len(labels)} labels saved. In the PDF viewer press Ctrl+P; check paper size and 100%.")
        else:
            status.set(f"{len(labels)} labels saved. No physical print job was sent.")
    def save_scan_test():
        chosen=listing.selection(); i=int(chosen[0]) if chosen else 0
        label=make_label(items[i],paper.get(),fmt.get())
        path=filedialog.asksaveasfilename(parent=win,initialfile="barcode-scan-test.png",defaultextension=".png",filetypes=[("PNG","*.png")])
        if path: scan_test_png(path,label); status.set(f"Lossless scan-test PNG saved for {label.code}.")
    ttk.Button(controls,text="Save labels PDF…",command=save).pack(side="left",padx=(0,6))
    ttk.Button(controls,text="Save scan-test PNG",command=save_scan_test).pack(side="left",padx=6)
    ttk.Button(controls,text="Open PDF to print…",command=lambda:save(True)).pack(side="left")
    ttk.Button(controls,text="Print labels",command=print_labels).pack(side="left",padx=6)
    ttk.Button(controls,text="Close",command=win.destroy).pack(side="right")
    listing.selection_set("0");listing.bind("<<TreeviewSelect>>",redraw)
    preview_canvas.bind("<Configure>",redraw)
    for v in (paper,fmt,num):v.trace_add("write",redraw)
    return win
