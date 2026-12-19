"""UI smoke test: owner login, real inventory controls, ten-label export and scan twice."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from tkinter import ttk
import time
import tkinter as tk
import desktop, pos

def walk(w):
    for c in w.winfo_children():
        yield c;yield from walk(c)
def select_widget(w, cls, name=None):
    return next(c for c in walk(w) if type(c) is cls and (name is None or c.cget('text')==name))
def click(w,name):
    select_widget(w,ttk.Button,name).invoke();root.update()
def put(entry,text):
    entry.delete(0,'end');entry.insert(0,text)
with patch("receipt_printer.printers",return_value=["Receipt Queue","Label Queue"]), TemporaryDirectory() as tmp:
    root=tk.Tk()
    desk=desktop.Desk(root,Path(tmp));errors=[]
    root.report_callback_exception=lambda t,v,tb:errors.append(v)
    root.update()
    click(root,"Use separate Wi-Fi test mode")
    entries=[x for x in walk(root) if type(x) is ttk.Entry]
    put(entries[1],"Test-only-password-45");put(entries[2],"Test-only-password-45")
    click(root,"Create owner password")
    assert desk.test and desk.user=="owner",errors
    setup=select_widget(root,tk.Toplevel)
    assert setup.title()=="Choose printers",setup.title()
    combos=[x for x in walk(setup) if type(x) is ttk.Combobox]
    combos[0].set("Receipt Queue");combos[1].set("Label Queue")
    click(setup,"Save choices")
    assert desk.cfg("receipt_printer")=="Receipt Queue" and desk.cfg("label_printer")=="Label Queue" and desk.cfg("printer_setup_done")=="1"
    click(root,"Items")
    itemtab=desk.book.nametowidget(desk.book.select())
    click(itemtab,"Add variant")
    wnd=select_widget(root,tk.Toplevel)
    es=[e for e in walk(wnd) if type(e) is ttk.Entry]
    put(es[0],"TEST-00");put(es[1],"Dummy generated")
    click(wnd,"Save variant")
    with closing(desk.db()) as db:
        barcode=pos.find_item(db,"TEST-00")["barcode"]
        assert len(barcode)==12,barcode
        for i in range(1,10):pos.upsert_item(db,f"TEST-{i:02}","Dummy item",retail=12500)
        pos.stock_purchase(db,"TEST-OPEN",[{"sku":"TEST-00","qty":4}],"owner",int(time.time()))
    q=select_widget(itemtab,ttk.Entry);put(q,"TEST")
    t=select_widget(itemtab,ttk.Treeview)
    assert len(t.get_children())==10
    t.selection_set(t.get_children())
    click(itemtab,"Print Barcodes")
    dialog=select_widget(root,tk.Toplevel)
    assert "Print Barcodes" in dialog.title(),errors
    printer_box=next(x for x in walk(dialog) if type(x) is ttk.Combobox and "Label Queue" in x["values"])
    assert printer_box.get()=="Label Queue"
    sent=[]
    def fake_print(path,printer): sent.append((Path(path).read_bytes(),printer))
    with patch("receipt_printer.print_pdf",side_effect=fake_print): click(dialog,"Print labels")
    assert sent and sent[0][0].startswith(b"%PDF") and sent[0][1]=="Label Queue"
    output=Path(tmp)/"ten.pdf"
    with patch("tkinter.filedialog.asksaveasfilename",return_value=str(output)):
        click(dialog,"Save labels PDF…")
    assert b"/Count 10" in output.read_bytes()
    click(dialog,"Close")
    click(root,"New bill")
    panel=desk.book.nametowidget(desk.book.select())
    field=[e for e in walk(panel) if type(e) is ttk.Entry][1]
    for _ in range(2):
        put(field,barcode)
        click(panel,"Scan / add")
    tree=select_widget(panel,ttk.Treeview)
    assert str(tree.item("TEST-00","values")[2])=="2",tree.item("TEST-00")
    assert not errors,errors
    root.destroy()
    print("Owner UI: generated barcode; selected ten; ten-page export; two scans -> quantity two.")
