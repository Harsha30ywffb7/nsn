"""Local, owner-only editor for the customer-facing loyalty card."""
import base64
from contextlib import closing
from pathlib import Path
import tempfile
import time
import tkinter as tk
from tkinter import ttk, filedialog, colorchooser, messagebox
import webbrowser

import reward_design as rd
import reward_rules as rr
import brand_logo
import store as st

def start(desk):
 if desk.role!='owner':
  raise st.Problem('Owner access is required.')
 existing={**rr.DEFAULT,**dict(desk.rows('SELECT key,value FROM settings'))}
 for k in ('reward_min','reward_gift_cap'):existing[k]=str(int(existing.get(k,'200000'))/100).removesuffix('.0')
 logo=existing['logo']
 cache=[logo]
 w=tk.Toplevel(desk.root);w.title('Customer stamp card designer');w.geometry('772x650')
 w.transient(desk.root)
 top=ttk.Frame(w,padding=12);top.pack(fill='both',expand=True)
 ttk.Label(top,text='Customer stamp card',font=('Segoe UI',19,'bold')).pack(anchor='w')
 ttk.Label(top,text='Choose a preset, edit it, and preview the phone card. Saved changes apply to new cards, not cards already in use.').pack(anchor='w',pady=(3,9))
 tabs=ttk.Notebook(top);tabs.pack(fill='both',expand=True)
 look=ttk.Frame(tabs,padding=12);words=ttk.Frame(tabs,padding=12);rules=ttk.Frame(tabs,padding=12);extras=ttk.Frame(tabs,padding=12)
 for pane,label in ((look,'Theme & logo'),(words,'Card text'),(rules,'Stamp rules'),(extras,'Reference colours & ink')):tabs.add(pane,text=label)
 keys=tuple(dict.fromkeys(('reward_theme','brand','reward_goal','reward_welcome','reward_layout','reward_first','reward_min','reward_gift_cap','card_pattern','stamp_art','stamp_logo_size','card_layout','stamp_logo_tone',*rd.REF_COLORS,*rd.PALETTE,*rd.COPY)))
 v={k:tk.StringVar(master=w,value=existing.get(k,rd.DEFAULT.get(k,''))) for k in keys}
 for pane in (look,words,rules,extras):pane.columnconfigure(1,weight=1)
 def field(p,row,key,label,choices=()):
  ttk.Label(p,text=label).grid(row=row,column=0,sticky='w',padx=(0,10),pady=1 if p is look else 3)
  f=ttk.Combobox(p,textvariable=v[key],values=choices,state='readonly') if choices else ttk.Entry(p,textvariable=v[key])
  f.grid(row=row,column=1,sticky='ew',pady=1 if p is look else 3)
  return f
 def preset(*_):
  name=v['reward_theme'].get()
  if name in rd.REFERENCES:
   for k,value in rd.ref_preset(name).items():v[k].set(value)
   if not v['card_company_details'].get().strip():v['card_company_details'].set('Chodavaram, Anakapalle')
  else:
   for k,value in zip(rd.PALETTE,rd.THEMES[name]):v[k].set(value)
   v['card_layout'].set(rd.LAYOUTS[name]);v['card_pattern'].set(rd.PATTERNS[name])
   v['stamp_art'].set('logo');v['stamp_logo_size'].set('full');v['stamp_logo_tone'].set('original')
 f=field(look,0,'reward_theme','Theme preset',tuple(rd.REFERENCES)+tuple(rd.THEMES))
 f.bind('<<ComboboxSelected>>',preset)
 ttk.Button(look,text='Reset styling to preset',command=preset).grid(row=0,column=2,padx=5)
 field(look,1,'brand','Brand name')
 def pick_colour(k):
  c=colorchooser.askcolor(parent=w)[1]
  if c:v[k].set(c)
 for r,(key,title) in enumerate(zip(rd.COLORS,('Filled stamp','Card background','Card text','Stamp panel','Border')),2):
  field(look,r,key,title)
  ttk.Button(look,text='Pick…',command=lambda k=key:pick_colour(k)).grid(row=r,column=2,padx=5)
 for r,(key,title) in enumerate(zip(rd.REF_COLORS,('Front of card','Front lettering','Empty stamp slots'))):
  field(extras,r,key,title)
  ttk.Button(extras,text='Pick…',command=lambda k=key:pick_colour(k)).grid(row=r,column=2,padx=5)
 field(extras,3,'stamp_logo_tone','Fox stamp colour',rd.TONES)
 ttk.Label(extras,text='Theme ink uses just the transparent fox silhouette. Original keeps the full-colour fox.',wraplength=575).grid(row=4,column=0,columnspan=3,sticky='w',pady=10)
 for r,(key,title) in enumerate(zip(rd.CHOICES,('Filled stamp artwork','Logo size inside stamp','Card layout','Surface artwork','Stamp shape','Border style','Header placement','Title typeface')),7):
  field(look,r,key,title,rd.CHOICES[key])
 field(look,15,'mark','Filled stamp symbol')
 def guarded(fn):
  def wrapped():
   try:fn()
   except (ValueError,OSError) as exc:messagebox.showerror('Check this',str(exc),parent=w)
  return wrapped
 logo_name=tk.StringVar(value='Custom shop logo' if logo else 'Built-in NSN fox')
 def pick_logo():
  path=filedialog.askopenfilename(parent=w,filetypes=[('PNG logo','*.png')])
  if not path:return
  p=Path(path)
  if p.stat().st_size>1500000:raise ValueError('Use a PNG or JPEG under 1.5 MB.')
  raw=p.read_bytes()
  brand_logo.png(raw)
  encoded=base64.b64encode(raw).decode()
  try:tk.PhotoImage(master=w,data=encoded,format='png')
  except tk.TclError as ex:raise ValueError('This PNG could not be opened.') from ex
  cache[0]='data:image/png;base64,'+encoded
  logo_name.set(p.name)
 def reset():
  cache[0]='';logo_name.set('Built-in NSN fox')
 logo_row=ttk.Frame(look);logo_row.grid(row=16,column=0,columnspan=3,sticky='w',pady=5)
 ttk.Button(logo_row,text='Choose shop logo…',command=guarded(pick_logo)).pack(side='left')
 ttk.Button(logo_row,text='Use NSN fox',command=reset).pack(side='left',padx=6)
 ttk.Label(logo_row,textvariable=logo_name,width=32).pack(side='left')
 wordgroups=ttk.Notebook(words);wordgroups.grid(row=0,column=0,columnspan=2,sticky='ew')
 a=ttk.Frame(wordgroups,padding=8);b=ttk.Frame(wordgroups,padding=8)
 for frame,title in ((a,'Card & reward'),(b,'History & status')):
  wordgroups.add(frame,text=title);frame.columnconfigure(1,weight=1)
 for i,(key,(name,value)) in enumerate(rd.COPY.items()):
  field(a if i<10 else b,i if i<10 else i-10,key,name)
 ttk.Label(words,text='Placeholders: {brand}, {name}, {goal}, {gifts}, {gift_cap}, {visits}. Leave optional wording blank to hide it.').grid(row=1,column=0,columnspan=2,sticky='w',pady=12)
 field(rules,0,'reward_layout','Card type',rr.MODES)
 field(rules,1,'reward_goal','Total stamps (1–24)')
 field(rules,2,'reward_first','First eligible bill stamps (one-card mode)')
 field(rules,3,'reward_welcome','Welcome stamps (separate mode only)')
 field(rules,4,'reward_min','Minimum paid bill after discount (₹)')
 field(rules,5,'reward_gift_cap','Maximum gift retail value (₹)')
 ttk.Label(rules,text='Existing cards already earning stamps keep their rules and unlocked gifts. The minimum bill is used for new checkouts.',wraplength=610,justify='left').grid(row=6,column=0,columnspan=2,sticky='w',pady=4)
 scenario=ttk.Frame(rules);scenario.grid(row=7,column=0,columnspan=2,sticky='ew',pady=5);scenario.columnconfigure(1,weight=1)
 sample_keys=('typical','stock','gift','other')
 for i,(k,t,n) in enumerate(zip(sample_keys,('Average paid bill (₹)','Cost of goods per visit (₹)','Shop cost of gift (₹)','Other costs for this card (₹)'),('2500','1500','1500','1000'))):
  v[k]=tk.StringVar(master=w,value=n)
  field(scenario,i,k,t)
 result=tk.StringVar(master=w,value='Sample assumptions only. Nothing here changes the shop until you apply the rules.')
 ttk.Label(rules,textvariable=result,wraplength=610,justify='left').grid(row=9,column=0,columnspan=2,sticky='w',pady=5)
 def values():
  return {k:v[k].get().strip() for k in keys}
 def rule_data():
  d=values()
  goal,welcome=rd.rules(d['reward_goal'],d['reward_welcome'])
  mode=d['reward_layout']
  raw_first=d['reward_first']
  if not raw_first.isascii() or not raw_first.isdecimal() or not 1<=int(raw_first)<=24:
   raise ValueError('Enter a first-bill stamp count from 1 to 24.')
  first=int(raw_first)
  floor=rr.rupees(d['reward_min']);cap=rr.rupees(d['reward_gift_cap'])
  if floor<1:raise ValueError('Minimum bill must be greater than zero.')
  plan=rr.rule_config(mode,int(goal),first if mode!=rr.LEGACY else 1,cap)
  return dict(reward_goal=goal,reward_welcome=welcome,reward_layout=mode,reward_first=str(first),reward_min=str(floor),reward_gift_cap=str(cap)),plan
 def examples():
  v['reward_layout'].set(rr.FIRST);v['reward_goal'].set('8');v['reward_first'].set('2');v['stamp_art'].set('logo');v['stamp_logo_size'].set('full')
  calc()
 def calc():
  d,plan=rule_data()
  avg,stock,gift,other=[rr.rupees(v[k].get()) for k in sample_keys]
  floor=int(d['reward_min'])
  def text(net):
   sales,p=rr.margin(plan,net,stock,gift,other)
   return f'₹{sales/100:,.0f} sales, ₹{p/100:,.0f} remaining'
  later=rr.rule_config(d['reward_layout'],int(d['reward_goal']),int(d['reward_first']) if d['reward_layout']!=rr.LEGACY else 1,int(d['reward_gift_cap']),False)
  visit_note=f'{later.visits} on later cards.' if later.visits!=plan.visits else ''
  average=text(avg) if avg>=floor else 'below the qualifying bill amount'
  result.set(f'{plan.visits} qualifying paid visits to first gift. {visit_note}\n'
             f'At minimum bill: {text(floor)}. At average bill: {average}.')
 def apply_rules():
  d,_=rule_data()
  if not messagebox.askyesno('Apply reward rules','Apply these settings to new cards and new bills in this business file? Already-started stamp targets and earned rewards are not changed.',parent=w):return
  with closing(desk.db()) as db,st.tx(db):
   db.executemany('INSERT OR REPLACE INTO settings VALUES(?,?)',d.items())
   st.audit(db,int(time.time()),desk.user,'updated reward rules',note=d['reward_layout'])
  messagebox.showinfo('Rules saved','Your settings are now active in this business file.',parent=w)
 actions=ttk.Frame(rules);actions.grid(row=8,column=0,columnspan=2,sticky='w',pady=4)
 ttk.Button(actions,text='Try 8-stamp example',command=guarded(examples)).pack(side='left')
 ttk.Button(actions,text='Preview margin',command=guarded(calc)).pack(side='left',padx=6)
 ttk.Button(actions,text='Apply reward rules',command=guarded(apply_rules)).pack(side='left')
 def data():
  d=values()
  d=rd.validated({k:d[k] for k in ('brand','reward_theme','card_pattern','stamp_art','stamp_logo_size','card_layout','stamp_logo_tone',*rd.REF_COLORS,*rd.PALETTE,*rd.COPY)})
  d['logo']=cache[0]
  return d
 def preview():
  d=data()
  src=d['logo'] or 'data:image/png;base64,'+base64.b64encode(Path(__file__).with_name('fox.png').read_bytes()).decode()
  rules_sample,plan=rule_data();welcome=int(rules_sample['reward_welcome'])
  proposed=rules_sample['reward_layout']==rr.LEGACY
  if proposed:plan=rr.rule_config(rr.FIRST,8,2,plan.cap);welcome=0
  opts=dict(logo=src,unified=plan.unified,visits=plan.visits,cap=plan.cap)
  empty=rd.render(d,'Sample customer',0,0,plan.slots,**opts)
  sample=rd.render(d,'Sample customer',welcome,plan.filled(1),plan.slots,**opts)
  gift=rd.render(d,'Sample customer',welcome,plan.slots,plan.slots,1,**opts)
  gap='<div style="max-width:590px;margin:18px auto;color:#172d25"><strong>Reward ready preview</strong></div>'
  file=Path(tempfile.gettempdir())/'NSN-rewards-card-sample.html'
  file.write_text('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>NSN owner preview</title><style>*{box-sizing:border-box}body{padding:15px;background:#f6f3eb;font:16px/1.45 system-ui}h1,h3,p{margin:0 0 8px}'+rd.CSS+'</style><p style="max-width:590px;margin:auto">Owner preview · Sample customer only · Not published</p>'+('<p style="max-width:590px;margin:auto">8-stamp example only. Your saved rules still use separate sections.</p>' if proposed else '')+empty+'<p style="max-width:590px;margin:18px auto"><b>After the first qualifying purchase</b></p>'+sample+gap+gift+'</html>',encoding='utf-8')
  if not webbrowser.open(file.as_uri()):raise ValueError('Windows did not open the preview in your browser.')
 def save():
  d=data()
  with closing(desk.db()) as db,st.tx(db):
   db.executemany('INSERT OR REPLACE INTO settings VALUES(?,?)',d.items())
   st.audit(db,int(time.time()),desk.user,'published stamp card design',note=d['reward_theme'])
  if hasattr(desk,'refresh_brand'):desk.refresh_brand()
  messagebox.showinfo('Customer card saved','New cards will use this design. Existing cards keep their current design until filled.',parent=w)
 foot=ttk.Frame(top);foot.pack(fill='x',pady=(10,0))
 ttk.Button(foot,text='Preview customer card',command=guarded(preview)).pack(side='left')
 ttk.Button(foot,text='Save for customers',command=guarded(save)).pack(side='left',padx=8)
 ttk.Button(foot,text='Close',command=w.destroy).pack(side='right')
 return w
