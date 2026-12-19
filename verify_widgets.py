"""Counter widget integration, requires DISPLAY; payment values are entirely fictional."""
from tempfile import TemporaryDirectory
from contextlib import closing
from unittest.mock import patch
from tkinter import ttk
from pathlib import Path
import tkinter as tk
import json
import desktop, pos, ledger_bridge, time
from desk_sales import current

def walk(w):
    for d in w.winfo_children():
        yield d;yield from walk(d)
def get(root,cls,text):
    return next(z for z in walk(root) if type(z) is cls and z.cget('text')==text)
def invoke(root,label,sub=None):
    get(sub or root,ttk.Button,label).invoke();root.update()
def fields(p):
    return [x for x in walk(p) if type(x) is ttk.Entry]
def put(e,s):
    e.delete(0,'end');e.insert(0,s)

with TemporaryDirectory() as temp:
    r=tk.Tk(); d=desktop.Desk(r,Path(temp)); errors=[]
    d.root.report_callback_exception=lambda t,v,tb:errors.append(v)
    try:
        r.geometry('950x645');r.update();invoke(r,"Use separate Wi-Fi test mode")
        es=fields(r);put(es[1],"Testing-Password-45");put(es[2],"Testing-Password-45");invoke(r,"Create owner password")
        assert d.test and d.user=='owner',errors
        with closing(d.db()) as db:
            pos.upsert_item(db,'K-1','Test kurta',size='M',color='Navy',retail=250000)
            ledger_bridge.stock_purchase(db,'STOCK-1',[dict(sku='K-1',qty=4,cost=100000)],'owner',current())
            db.execute("INSERT INTO shop_item_offers VALUES(?,?,?,?,?,?,?,?,?)",('Test offer','percent',1,10,json.dumps(['K-1']),current()+3600,1,'TEST10',0))
        def tab(label):
            for t in d.book.tabs():
                if d.book.tab(t,'text')==label:
                    invoke(r,label);assert d.book.select()==t;return d.book.nametowidget(t)
            raise RuntimeError(label)
        p=tab("New bill")
        e=fields(p);put(e[0],"9000000001");put(e[1],"K-1")
        get(p,ttk.Checkbutton,"Confirmed this mobile at the counter").invoke();invoke(r,"Scan / add",p)
        tab("QR / NFC")
        p=tab("New bill")
        grid=next(x for x in walk(p) if type(x) is ttk.Treeview)
        labels=[str(r.getvar(z.cget('textvariable'))) for z in walk(p) if type(z) is ttk.Label and z.cget('textvariable')]
        assert any('TEST10' in val for val in labels)
        assert grid.item('K-1','values')[-1]=='2,500.00'  # nothing applied automatically
        invoke(r,"Matching offers…",p)
        offer_win=next(x for x in walk(r) if type(x) is tk.Toplevel and x.title()=="Matching offers")
        offer_grid=next(x for x in walk(offer_win) if type(x) is ttk.Treeview)
        assert offer_grid.selection()==("0",)
        apply=get(offer_win,ttk.Button,"Apply selected offer")
        assert apply.winfo_ismapped() and apply.winfo_rooty()<offer_grid.winfo_rooty()
        invoke(r,"Apply selected offer",offer_win)
        labels=[str(r.getvar(z.cget('textvariable'))) for z in walk(p) if type(z) is ttk.Label and z.cget('textvariable')]
        assert "Payable ₹2,250.00" in labels and "Discount ₹250.00" in labels
        assert len(grid.get_children())==1
        pay=get(p,ttk.Button,"Payment / Save")
        assert pay.winfo_ismapped() and pay.winfo_rooty()<grid.winfo_rooty()
        invoke(r,"Payment / Save",p)
        with patch.object(desktop.messagebox,'askyesno',return_value=True):invoke(r,"Save bill and payment")
        assert not errors,errors
        with closing(d.db()) as db:
            sale=pos.list_sales(db)[0]
            assert sale['net']==225000 and sale['paid']==225000
            assert pos.find_item(db,'K-1')['stock']==3
            assert db.execute("SELECT token FROM counter_bills WHERE ref=?",(sale['ref'],)).fetchone()[0]
        receipt_win=next(w for w in walk(r) if type(w) is tk.Toplevel and "Receipt" in w.title())
        receipt_win.destroy();r.update()
        for label in ("Bills","Items","Orders","Customers","QR / NFC","WhatsApp","Reports","Accounts","Offers","Receipt setup","Operations","Owner"):
            tab(label)
        receipt_page=tab("Receipt setup")
        invoke(r,"App theme…",receipt_page)
        win=next(x for x in walk(r) if type(x) is tk.Toplevel and x.title()=="App colour templates")
        cb=next(x for x in walk(win) if type(x) is ttk.Combobox)
        cb.set("Forest & Copper")
        invoke(r,"Apply and save",win)
        assert d.banner.cget('bg')=="#173E35"
        assert d.cfg("desktop_theme")=="Forest & Copper"
        last=get(r,ttk.Button,"Owner")
        assert last.winfo_viewable() and last.winfo_rooty()+last.winfo_height()<=r.winfo_rooty()+r.winfo_height()
        tab("New bill")
        import os,subprocess
        if os.environ.get("NSN_THEME_SCREENSHOT"):
            subprocess.run(["import","-window","root",os.environ["NSN_THEME_SCREENSHOT"]],check=True)
        assert not errors,errors
        print("PASS: native counter owner setup, barcode entry, paid sale, exact stock move, saved QR and receipt view; all desk tabs opened.")
    finally:d.close()
