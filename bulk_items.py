"""Owner-only bulk CSV catalog editing. It cannot post stock movements or costs."""
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from decimal import Decimal
from io import StringIO
import csv
import re
import sqlite3
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import pos

Problem = pos.Problem
MAX_BYTES=1024*1024
MAX_ROWS=1000
# Prices are entered in rupees; into the POS they go as integer paise.
COLUMNS=("sku","name","barcode","size","color","unit","retail_inr","wholesale_inr","low_stock","batch","serial")
EDITABLE=("name","barcode","size","color","unit","retail","wholesale","low_stock","batch","serial","custom")
DEFAULTS={"barcode":"","size":"","color":"","unit":"pcs","retail":0,"wholesale":0,
          "low_stock":0,"batch":"","serial":"","custom":{}}

@dataclass(frozen=True)
class Change:
    sku:str
    line:int
    before:dict|None
    edit:dict

class _PreviewRollback(Exception):
    pass

def write_template(path):
    """UTF-8 Excel-friendly header-only file; no demonstration item to import by mistake."""
    with Path(path).open("w",encoding="utf-8-sig",newline="") as f:
        csv.writer(f).writerow(COLUMNS)

def _file_rows(path):
    with Path(path).open("rb") as f:
        raw=f.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES: raise Problem("Use a CSV under 1 MB.")
    try:data=raw.decode("utf-8-sig")
    except UnicodeError:raise Problem("Save the file as CSV UTF-8 and retry.") from None
    if "\x00" in data:raise Problem("Use a CSV UTF-8 text file.")
    reader=csv.reader(StringIO(data,newline=""),strict=True)
    try:
        header=[s.strip().lower() for s in next(reader,[])]
        if not header or "sku" not in header:
            raise Problem("The CSV needs a sku column. Start with the template.")
        if len(header)>len(COLUMNS)+30 or len(set(header))!=len(header):
            raise Problem("Duplicate headers or too many custom fields.")
        for c in header:
            if c not in COLUMNS:
                if not c.startswith("custom:"):raise Problem(f"Unsupported column: {c}. Use the template; no stock or cost fields.")
                pos._txt(c[7:],40,"custom field name",True)
        for vals in reader:
            if not vals or all(not x.strip() for x in vals):continue
            if len(vals)!=len(header):raise Problem(f"Line {reader.line_num}: column count does not match the header.")
            yield reader.line_num,dict(zip(header,(s.strip() for s in vals)))
    except csv.Error as e:
        raise Problem(f"Line {reader.line_num}: invalid CSV ({e}).") from None

def _decimal_paise(value):
    if not re.fullmatch(r"[0-9]{1,11}(?:\.[0-9]{1,2})?",value):
        raise Problem("Use rupee prices without currency symbols or separators (for example 850.50).")
    return pos._num(int(Decimal(value)*100),"price")

def _snapshot(db,sku):
    row=db.execute("SELECT 1 FROM pos_items WHERE sku=?",(sku,)).fetchone()
    if row is None:return None
    item=pos._item_by_sku(db,sku)
    # Stock movements and moving-average cost do not stale a metadata preview.
    return {key:item[key] for key in EDITABLE}

def _parse(db,path):
    seen=set(); out=[]
    for n,raw in _file_rows(path):
        if len(out)>=MAX_ROWS:raise Problem(f"Split the file into batches of {MAX_ROWS} rows or fewer.")
        try:
            sku=pos._ref(raw.pop("sku"),"item SKU")
            if sku in seen:raise Problem(f"SKU {sku} appears more than once.")
            seen.add(sku)
            before=_snapshot(db,sku)
            edit={}
            custom={}
            for key,val in raw.items():
                if not val:continue
                if key in ("retail_inr","wholesale_inr"):
                    edit[key[:-4]]=_decimal_paise(val)
                elif key=="low_stock":
                    if not re.fullmatch(r"[0-9]{1,12}",val):raise Problem("Low stock needs a whole number.")
                    edit[key]=pos._num(int(val),"low-stock threshold")
                elif key.startswith("custom:"):
                    k=key[7:]
                    custom[k]=pos._txt(val,120,"custom field value")
                else:edit[key]=val
            if before is None and not edit.get("name"):raise Problem(f"New SKU {sku} needs an item name.")
            if custom:
                prior=(before or {}).get("custom",{})
                prior_keys={k.lower():k for k in prior}
                edit["custom"]=dict(prior,**{prior_keys.get(k,k):v for k,v in custom.items()})
            out.append(Change(sku,n,before,edit))
        except Problem as e:
            raise Problem(f"Line {n}: {e}") from None
    if not out:raise Problem("The CSV has no item rows.")
    return tuple(out)

def _commit_rows(db,plan):
    new=updated=unchanged=0
    for c in plan:
        try:
            current=_snapshot(db,c.sku)
            if current!=c.before:raise Problem(f"{c.sku} changed after preview. Preview the CSV again.")
            if current is not None and all(current[k]==v for k,v in c.edit.items()):
                unchanged+=1;continue
            fields=dict(DEFAULTS if current is None else current)
            fields.update(c.edit)
            # Keep current cost (which may have legitimately changed since preview).
            if current is not None:fields["cost"]=pos._item_by_sku(db,c.sku)["cost"]
            name=fields.pop("name")
            pos.upsert_item(db,c.sku,name,**fields)
            if current is None:new+=1
            else:updated+=1
        except (Problem,sqlite3.IntegrityError) as e:
            raise Problem(f"Line {c.line}, {c.sku}: {e}") from None
    return {"new":new,"updated":updated,"unchanged":unchanged}

def preview(db,path):
    """Replay exactly the database validation, but roll back the whole batch."""
    try:
        with pos.transaction(db):
            plan=_parse(db,path)
            result=_commit_rows(db,plan)
            raise _PreviewRollback
    except _PreviewRollback:
        return plan,result

def apply(db,plan,actor,ts):
    actor=pos._actor(actor);ts=pos._num(ts,"time")
    if not plan or len(plan)>MAX_ROWS:raise Problem("Preview a nonempty CSV first.")
    with pos.transaction(db):
        result=_commit_rows(db,plan)
        pos._audit(db,"bulk item CSV","ITEMS",actor,ts,
                   f"{result['new']} added · {result['updated']} updated · {result['unchanged']} unchanged")
    return result

def show(self,pane):
    if self.role!="owner":raise Problem("Owner access is required.")
    self.heading(pane,"Bulk Items CSV","Preview and save product data in one batch. Stock and stock cost are not changed.")
    bar=ttk.Frame(pane);bar.pack(fill="x",pady=6)
    info=tk.StringVar(value="Start with the template. Blank cells leave existing values alone.")
    ttk.Label(pane,textvariable=info,wraplength=620).pack(anchor="w",pady=4)
    ttk.Label(pane,text="Enter prices in INR. Keep barcode columns set to Text to preserve leading zeros. "
                       "Custom field columns may start with custom: (for example custom:fabric).",
              wraplength=620).pack(anchor="w",pady=4)
    table=self.table(pane,("CSV line","SKU","Action","Name","Fields"),(65,100,85,170,225))
    staged=None
    def template():
        path=filedialog.asksaveasfilename(parent=self.root,defaultextension=".csv",initialfile="NSN-Items-template.csv")
        if path:write_template(path);messagebox.showinfo("Template saved","Add one row per SKU, then select Preview CSV.",parent=self.root)
    def load():
        nonlocal staged
        path=filedialog.askopenfilename(parent=self.root,filetypes=[("CSV UTF-8","*.csv")])
        if not path:return
        staged=None
        save.state(["disabled"]);table.delete(*table.get_children());info.set("Validating CSV…")
        try:
            with closing(self.db()) as db:staged,count=preview(db,path)
        except (Problem,OSError) as e:
            info.set("No changes made.")
            messagebox.showerror("CSV validation failed",str(e),parent=self.root);return
        for c in staged:
            action="New" if c.before is None else ("Update" if any(c.before[k]!=v for k,v in c.edit.items()) else "Unchanged")
            table.insert("","end",values=(c.line,c.sku,action,c.edit.get("name") or c.before["name"],", ".join(c.edit)))
        info.set(f"Preview only: {count['new']} new, {count['updated']} updates, {count['unchanged']} unchanged. Nothing saved.")
        save.state(["!disabled"])
    def commit():
        nonlocal staged
        if staged is None:raise Problem("Preview a CSV first.")
        if not messagebox.askyesno("Apply item changes",f"Apply all {len(staged)} previewed rows?",parent=self.root):return
        try:
            with closing(self.db()) as db:count=apply(db,staged,self.user,int(time.time()))
        except (Problem,OSError) as e:
            messagebox.showerror("CSV not saved",str(e),parent=self.root);return
        staged=None;save.state(["disabled"])
        info.set(f"Saved: {count['new']} new items, {count['updated']} updated, {count['unchanged']} unchanged.")
        messagebox.showinfo("Bulk items saved","No stock quantities or costs were altered.",parent=self.root)
    ttk.Button(bar,text="Export CSV template",command=template).pack(side="left",padx=3)
    ttk.Button(bar,text="Preview CSV…",command=load).pack(side="left",padx=3)
    save=ttk.Button(bar,text="Save previewed items",command=commit);save.pack(side="left",padx=3)
    save.state(["disabled"])
