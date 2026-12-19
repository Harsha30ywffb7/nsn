"""Accessible counter palettes; these never alter the printed PDF."""
import re
import tkinter as tk
from tkinter import ttk, colorchooser
from contextlib import closing
PALETTES = {
    "Navy & Sand":   ("#142941","#F4ECDC","#FFF7E9","#C88A4C","#1A2836"),
    "Forest & Copper": ("#173E35","#E8EFE1","#F4F1DF","#D99C69","#192F27"),
    "Wine & Rose": ("#48283D","#F1E3DF","#F8EEE4","#B96D7C","#372633"),
    "Dark Slate": ("#131E2C","#263445","#303E50","#8DC0E7","#F2F5FA"),
}
DEFAULTS={"desktop_theme":"Navy & Sand","desktop_side":"#142941","desktop_surface":"#F4ECDC","desktop_accent":"#C88A4C"}
def valid(value):
    return bool(re.fullmatch(r"#[a-fA-F0-9]{6}",str(value)))
def contrast_ink(color):
    if not valid(color):raise ValueError("Use a colour code like #142941.")
    n=[int(color[i:i+2],16)/255 for i in (1,3,5)]
    x=[z/12.92 if z<=.04045 else ((z+.055)/1.055)**2.4 for z in n]
    l=sum(x*y for x,y in zip(x,(.2126,.7152,.0722)))
    return "#171717" if l>.205 else "#FFFFFF"
def mix(a,b,fraction=.15):
    return "#"+''.join(f"{round(int(a[i:i+2],16)*(1-fraction)+int(b[i:i+2],16)*fraction):02x}" for i in (1,3,5))
def palette(settings):
    name=settings.get("desktop_theme")
    if name in PALETTES:return PALETTES[name]
    if name=="Custom":
        side,surface,accent=(settings.get(k) for k in ("desktop_side","desktop_surface","desktop_accent"))
        if all(valid(k) for k in (side,surface,accent)):
            ink=contrast_ink(surface)
            panel=mix(surface,"#FFFFFF" if ink=="#171717" else "#000000",.16)
            return side,surface,panel,accent,ink
    return PALETTES["Navy & Sand"]

def paint(desk,p):
    from tkinter import ttk
    side,surface,panel,accent,ink=p
    st=desk.style;st.theme_use("clam")
    badge=contrast_ink(side);action_ink=contrast_ink(accent)
    line=mix(surface,ink,.29);hover=mix(side,badge,.15)
    desk.root.configure(background=surface)
    st.configure(".",background=surface,foreground=ink,bordercolor=line,lightcolor=panel,darkcolor=line,fieldbackground=panel)
    for name in ("TFrame","TLabelframe","TLabelframe.Label","TLabel","Title.TLabel","Head.TLabel","TCheckbutton","TRadiobutton","TNotebook","TNotebook.Tab"):
        st.configure(name,background=surface,foreground=ink,bordercolor=line)
    st.configure("Side.TFrame",background=side)
    st.configure("SideTitle.TLabel",background=side,foreground=badge,font=("Segoe UI",9,"bold"))
    st.configure("TEntry",fieldbackground=panel,foreground=ink,insertcolor=ink)
    st.configure("TCombobox",fieldbackground=panel,background=panel,foreground=ink,arrowcolor=ink)
    st.map("TCombobox",fieldbackground=[("readonly",panel)],foreground=[("readonly",ink)])
    st.configure("TButton",background=panel,foreground=ink,bordercolor=line,padding=(8,5))
    st.map("TButton",background=[("pressed",line),("active",mix(panel,ink,.12))])
    st.configure("Nav.TButton",background=side,foreground=badge,bordercolor=side,lightcolor=side,darkcolor=side,anchor='w',padding=(10,3))
    st.map("Nav.TButton",background=[("active",hover),("pressed",hover)])
    st.configure("NavSelected.TButton",background=accent,foreground=action_ink,bordercolor=accent,lightcolor=accent,darkcolor=accent,anchor='w',padding=(10,3))
    st.map("NavSelected.TButton",background=[("active",accent),("pressed",accent)])
    st.configure("Primary.TButton",background=accent,foreground=action_ink,bordercolor=accent,padding=(13,7))
    st.map("Primary.TButton",background=[("active",mix(accent,action_ink,.09)),("pressed",accent)])
    st.configure("Treeview",background=panel,fieldbackground=panel,foreground=ink,rowheight=26)
    st.configure("Treeview.Heading",background=side,foreground=badge,relief="flat")
    st.map("Treeview",background=[("selected",accent)],foreground=[("selected",action_ink)])
    st.map("Treeview.Heading",background=[("active",hover)],foreground=[("active",badge)])
    st.layout("Sidebar.TNotebook.Tab",[])
    st.configure("Sidebar.TNotebook",background=surface,borderwidth=0,padding=0)
    if getattr(desk,"banner",None) and desk.banner.winfo_exists():
        desk.banner.configure(bg=side)
        for w in desk.banner.winfo_children():w.configure(bg=side,fg=badge)

def dialog(desk):
    w=tk.Toplevel(desk.root);w.title("App colour templates");w.transient(desk.root);w.grab_set()
    frame=ttk.Frame(w,padding=18);frame.pack(fill="both",expand=True)
    ttk.Label(frame,text="App colour templates",style="Title.TLabel").pack(anchor="w")
    ttk.Label(frame,text="Changes the Windows screen only. Thermal receipts stay black and white.").pack(anchor="w",pady=(1,8))
    starting={k:desk.cfg(k) for k in DEFAULTS}
    var=tk.StringVar(value=starting["desktop_theme"])
    pick=ttk.Combobox(frame,state="readonly",values=tuple(PALETTES)+("Custom",),textvariable=var,width=24)
    pick.pack(fill="x")
    f=ttk.Frame(frame);f.pack(fill='x')
    edits={}
    def choose(key):
        current=edits[key].get()
        c=colorchooser.askcolor(color=current if valid(current) else "#142941",parent=w)[1]
        if c:edits[key].set(c);var.set("Custom")
    for key,label in (("desktop_side","Sidebar"),("desktop_surface","Workspace"),("desktop_accent","Accent / buttons")):
        row=ttk.Frame(f);row.pack(fill="x",pady=4)
        ttk.Label(row,text=label,width=18).pack(side='left')
        v=tk.StringVar(value=starting[key]);edits[key]=v
        ttk.Entry(row,textvariable=v,width=9).pack(side='left')
        ttk.Button(row,text="Pick…",command=lambda a=key:choose(a)).pack(side='left',padx=5)
    canvas=tk.Canvas(frame,width=380,height=115,highlightthickness=0);canvas.pack(fill='x',pady=8)
    def draw(*_):
        canvas.delete('all')
        p=palette({"desktop_theme":var.get(),**{k:v.get() for k,v in edits.items()}})
        side,surface,panel,accent,ink=p
        canvas.create_rectangle(0,0,390,113,fill=surface,outline="")
        canvas.create_rectangle(0,0,110,113,fill=side,outline="")
        canvas.create_text(14,18,anchor='w',text="NSN  /  MENU",fill=contrast_ink(side),font=("Segoe UI",9,"bold"))
        canvas.create_rectangle(8,36,102,60,fill=accent,outline="")
        canvas.create_text(17,48,anchor='w',text="New bill",fill=contrast_ink(accent))
        canvas.create_text(122,20,anchor='w',text="Billing workspace",fill=ink,font=("Segoe UI",11,"bold"))
        canvas.create_rectangle(123,41,363,87,fill=panel,outline=accent)
        canvas.create_text(135,64,anchor='w',text="Item     Qty      Amount",fill=ink)
    var.trace_add('write',draw)
    for v in edits.values():
        def edited(*_):var.set("Custom");draw()
        v.trace_add('write',edited)
    def save():
        data={k:v.get().strip() for k,v in edits.items()}
        data['desktop_theme']=var.get()
        if data['desktop_theme']=="Custom" and not all(valid(data[k]) for k in edits):raise ValueError("Enter three valid #RRGGBB colours.")
        if data['desktop_theme']!="Custom":
            for k in edits:data[k]=data[k] if valid(data[k]) else DEFAULTS[k]
        with closing(desk.db()) as db:db.executemany("UPDATE settings SET value=? WHERE key=?",[(v,k) for k,v in data.items()])
        desk.apply_font();w.destroy()
    draw()
    row=ttk.Frame(frame);row.pack(fill='x')
    ttk.Button(row,text="Apply and save",style="Primary.TButton",command=save).pack(side='left')
    ttk.Button(row,text="Cancel",command=w.destroy).pack(side='left',padx=6)
