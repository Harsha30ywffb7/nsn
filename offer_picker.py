"""Searchable, multi-select inventory choices for an item offer."""
from contextlib import closing
import tkinter as tk
from tkinter import ttk

PAGE=80

def get_page(db,needle,page=0):
    if not isinstance(needle,str) or type(page)!=int or page<0:raise ValueError("Invalid item search.")
    like='%'+needle.strip()[:120].replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%'
    rows=db.execute(r"""SELECT sku,name,size,color,barcode,stock FROM pos_items WHERE active=1 AND
        (name LIKE ? ESCAPE '\' OR sku LIKE ? ESCAPE '\' OR barcode LIKE ? ESCAPE '\'
        OR size LIKE ? ESCAPE '\' OR color LIKE ? ESCAPE '\')
        ORDER BY name COLLATE NOCASE,sku LIMIT ? OFFSET ?""",(like,like,like,like,like,PAGE+1,page*PAGE)).fetchall()
    return rows[:PAGE],len(rows)>PAGE

def checked_items(db,items):
    """Return active exact SKUs, not barcode lookups."""
    active=set()
    unavailable=[]
    for sku in sorted(set(items)):
        row=db.execute('SELECT sku FROM pos_items WHERE sku=? AND active=1',(sku,)).fetchone()
        if row:active.add(row[0])
        else:unavailable.append(sku)
    return active,unavailable

class Selection:
    def __init__(self,skus=()):
        self.keys=set(skus)
    def toggle(self,k):
        if k in self.keys:self.keys.remove(k)
        else:self.keys.add(k)
        return k in self.keys
    def as_list(self):return sorted(self.keys)

def choose(desk,parent,existing,apply):
    """Open the list without modifying the draft until Use selected items."""
    with closing(desk.db()) as db:
        valid,missing=checked_items(db,existing)
    selection=Selection(valid)
    w=tk.Toplevel(parent)
    w.title('Choose items for this offer');w.transient(parent)
    w.geometry('745x515')
    p=ttk.Frame(w,padding=12);p.pack(fill='both',expand=True)
    ttk.Label(p,text='Choose the exact item colours and sizes eligible for this offer.',wraplength=680).pack(anchor='w')
    q,inp=desk.entry(p,'Search by name, barcode, SKU, size or colour')
    filterbar=ttk.Frame(p);filterbar.pack(fill='x')
    only=tk.BooleanVar(w)
    v=tk.StringVar(w);num=tk.StringVar(w)
    ttk.Checkbutton(filterbar,text='Show selected only',variable=only).pack(side='left')
    ttk.Label(filterbar,textvariable=num).pack(side='right')
    ttk.Label(p,textvariable=v,wraplength=670).pack(anchor='w',pady=(3,0))
    t=desk.table(p,('Pick','Item','SKU','Size','Colour','Barcode','Stock'),(50,205,105,56,90,98,48))
    t.configure(selectmode='browse')
    bar=ttk.Frame(p);bar.pack(fill='x')
    nav=ttk.Frame(p);nav.pack(fill='x',pady=(4,0))
    idx=0
    has_more=False
    search_job=None
    page_text=tk.StringVar(w)
    def render():
        nonlocal has_more
        t.delete(*t.get_children())
        with closing(desk.db()) as db:
            if only.get():
                chosen=selection.as_list()
                subset=chosen[idx*PAGE:(idx+1)*PAGE]
                rows=[x for k in subset if (x:=db.execute('SELECT sku,name,size,color,barcode,stock FROM pos_items WHERE sku=? AND active=1',(k,)).fetchone())]
                has_more=len(chosen)>(idx+1)*PAGE
            else:
                rows,has_more=get_page(db,q.get(),idx)
        for item in rows:
            key=item['sku']
            t.insert('','end',iid=key,values=('☑' if key in selection.keys else '☐',item['name'],key,
                item['size'],item['color'],item['barcode'],item['stock']))
        num.set(f'{len(selection.keys)} selected')
        page_text.set(f'Page {idx+1}')
        back.configure(state='normal' if idx else 'disabled')
        advance.configure(state='normal' if has_more else 'disabled')
        use.configure(state='normal' if selection.keys else 'disabled')
        if not rows and not idx:
            v.set('No matching items.' if not only.get() else 'Nothing selected yet.')
        elif missing:
            v.set(f'{len(missing)} previously selected item(s) are now inactive. They are omitted here.')
        else:v.set('Click the first column, double-click a row, or select it and press Space.')
    def reset(*_):
        nonlocal idx,search_job
        idx=0
        if search_job:w.after_cancel(search_job)
        search_job=w.after(110,perform_search)
    def perform_search():
        nonlocal search_job
        search_job=None;render()
    def turn(n):
        nonlocal idx
        idx=max(0,idx+n);render()
    def toggle(k):
        if not k:return
        state=selection.toggle(k)
        if only.get() and not state:
            nonlocal idx
            idx=min(idx,max(0,(len(selection.keys)-1)//PAGE));render()
        else:
            t.set(k,'Pick','☑' if state else '☐')
            num.set(f'{len(selection.keys)} selected')
            use.configure(state='normal' if selection.keys else 'disabled')
    def click(event):
        if t.identify_column(event.x)=='#1' and t.identify_region(event.x,event.y)=='cell':
            k=t.identify_row(event.y)
            if k:
                t.selection_set(k);t.focus(k);toggle(k)
                return 'break'
    def dbl(event):
        if t.identify_column(event.x)!='#1':toggle(t.identify_row(event.y))
        return 'break'
    def hot(_):
        toggle(t.focus())
        return 'break'
    def finish(save=False):
        if save:
            with closing(desk.db()) as db:
                keys,unavailable=checked_items(db,selection.keys)
            if unavailable:raise ValueError('An item became inactive. Reopen the picker and reselect eligible items.')
            if not keys:raise ValueError('Choose at least one eligible item.')
            apply(sorted(keys))
        if search_job:w.after_cancel(search_job)
        w.destroy()
        if parent.winfo_exists():parent.grab_set()
    back=ttk.Button(nav,text='Previous',command=lambda:turn(-1));back.pack(side='left')
    ttk.Label(nav,textvariable=page_text).pack(side='left',padx=8)
    advance=ttk.Button(nav,text='Next',command=lambda:turn(1));advance.pack(side='left')
    use=ttk.Button(bar,text='Use selected items',command=lambda:finish(True));use.pack(side='left')
    ttk.Button(bar,text='Cancel',command=finish).pack(side='left',padx=5)
    t.bind('<Button-1>',click)
    t.bind('<Double-1>',dbl)
    t.bind('<space>',hot)
    only.trace_add('write',reset)
    q.trace_add('write',reset)
    w.protocol('WM_DELETE_WINDOW',finish)
    w.bind('<Escape>',lambda _:finish())
    w.grab_set()
    render();inp.focus_set()
