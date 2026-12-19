"""Owner-only native Accounting screen; no external accounts or messaging."""
from contextlib import closing
from datetime import date, datetime, timezone, timedelta
from pathlib import Path
from tkinter import Toplevel, StringVar, ttk, filedialog, messagebox
import time
import ledger

IST=timezone(timedelta(hours=5,minutes=30))
PAY_CODES=('1000','1010','2000')
WARNING='Accounting preview · check opening balances, GST / ITC and reports with your accountant before live use.'


def day():
    return datetime.now(IST).date().isoformat()


def stamp(value, last=False):
    try:
        d=date.fromisoformat(value)
        if d.isoformat()!=value: raise ValueError()
        return int(datetime(d.year,d.month,d.day,23 if last else 0,59 if last else 0,
                            59 if last else 0,tzinfo=IST).timestamp())
    except ValueError as e:
        raise ledger.Problem('Enter a date as YYYY-MM-DD.') from e


def display(ts):
    return datetime.fromtimestamp(ts,IST).strftime('%d %b %Y %H:%M')


def query(desk, sql, args=()):
    with closing(desk.db()) as db:
        return db.execute(sql,args).fetchall()


def submit(desk,title,entries,fn,refresh):
    w=Toplevel(desk.root)
    w.title(title); w.transient(desk.root); w.resizable(False,False)
    w.columnconfigure(1,weight=1)
    vars={}
    for index,(key,label,value,options) in enumerate(entries):
        ttk.Label(w,text=label).grid(row=index,column=0,sticky='w',padx=(16,4),pady=5)
        v=vars[key]=StringVar(w,value=value)
        box=(ttk.Combobox(w,textvariable=v,values=options,state='readonly',width=29)
             if options else ttk.Entry(w,textvariable=v,width=31))
        box.grid(row=index,column=1,sticky='ew',padx=(4,16),pady=5)
        if index==0: box.focus_set()
    def save():
        try:
            with closing(desk.db()) as db:
                fn(db,{k:v.get().strip() for k,v in vars.items()})
        except (ValueError,OSError) as e:
            messagebox.showwarning(title,str(e),parent=w)
            return
        w.destroy()
        refresh()
    buttons=ttk.Frame(w); buttons.grid(row=len(entries),columnspan=2,pady=12)
    ttk.Button(buttons,text='Save',command=save).pack(side='left',padx=4)
    ttk.Button(buttons,text='Cancel',command=w.destroy).pack(side='left',padx=4)
    w.bind('<Escape>',lambda _e:w.destroy())
    w.grab_set()
    return w


def right_buttons(bar,items):
    for title, fn in items:
        ttk.Button(bar,text=title,command=fn).pack(side='left',padx=(0,5),pady=2)


def clear_tree(tree):
    tree.delete(*tree.get_children())


def show(desk,pane):
    if getattr(desk,'role',None)!='owner':
        ttk.Label(pane,text='Owner access required.').pack(anchor='w')
        return
    desk.heading(pane,'Accounting',WARNING)
    tabs=ttk.Notebook(pane);tabs.pack(fill='both',expand=True)
    levels={}
    for title,screen in [('Journals',journals),('Expenses & assets',records),
                         ('Bank matching',bank),('Reports',reports)]:
        p=ttk.Frame(tabs,padding=8)
        tabs.add(p,text=title)
        levels[str(p)]=screen
    def rebuild(_event=None):
        current=tabs.select()
        if current:
            frame=tabs.nametowidget(current)
            for child in frame.winfo_children():child.destroy()
            levels[current](desk,frame)
    tabs.bind('<<NotebookTabChanged>>',rebuild)


def journals(desk,p):
    bar=ttk.Frame(p);bar.pack(fill='x')
    t=desk.table(p,('Ref','Date (IST)','Description','Source','Staff'),(125,120,280,100,100))
    def refresh():
        clear_tree(t)
        for r in query(desk,'SELECT ref,memo,ts,actor,source FROM gl_journals ORDER BY ts DESC,rowid DESC LIMIT 300'):
            t.insert('','end',iid=r[0],values=(r[0],display(r[2]),r[1],r[4].split(':',1)[0],r[3]))
    def add(opening=False):
        w=Toplevel(desk.root);w.title('Post opening balances' if opening else 'Post manual journal')
        w.transient(desk.root);w.resizable(False,False);w.grab_set()
        ref=StringVar(w); memo=StringVar(w); dt=StringVar(w,value=day())
        for i,(label,var) in enumerate([('Unique reference',ref),('Memo',memo),('Date YYYY-MM-DD',dt)]):
            ttk.Label(w,text=label).grid(row=i,column=0,sticky='w',padx=10,pady=4)
            ttk.Entry(w,textvariable=var).grid(row=i,column=1,columnspan=2,sticky='ew',padx=8,pady=4)
        filter=" WHERE kind IN ('asset','liability','equity')" if opening else ''
        options=tuple(f'{r[0]} · {r[1]}' for r in query(desk,'SELECT code,name FROM gl_accounts'+filter+' ORDER BY code'))
        for col,label in enumerate(('Account','Debit ₹','Credit ₹')):
            ttk.Label(w,text=label).grid(row=3,column=col,sticky='w',padx=10)
        lines=[]
        def add_line():
            if len(lines)>=12: return
            vars=tuple(StringVar(w) for _ in range(3))
            row=4+len(lines)
            ttk.Combobox(w,values=options,textvariable=vars[0],state='readonly',width=34).grid(row=row,column=0,padx=8,pady=3)
            for i,v in enumerate(vars[1:],start=1):
                ttk.Entry(w,textvariable=v,width=14).grid(row=row,column=i,padx=8,pady=3)
            lines.append(vars)
        for _ in range(3):add_line()
        def save():
            try:
                parts=[]
                for account,dr,cr in lines:
                    if account.get():
                        parts.append((account.get().split(' ',1)[0],ledger.paise(dr.get() or '0'),ledger.paise(cr.get() or '0')))
                    elif dr.get() or cr.get():
                        raise ledger.Problem('Choose an account for every amount.')
                with closing(desk.db()) as db:
                    if opening:ledger.opening(db,ref.get(),parts,stamp(dt.get()),user=desk.user)
                    else:ledger.post(db,ref.get(),memo.get(),parts,stamp(dt.get()),user=desk.user)
            except ValueError as e:
                messagebox.showwarning('Journal',str(e),parent=w);return
            w.destroy();refresh()
        buttons=ttk.Frame(w);buttons.grid(row=20,columnspan=3,padx=8,pady=10,sticky='w')
        right_buttons(buttons,(('Add line',add_line),('Post balanced entry',save),('Cancel',w.destroy)))
    def account():
        submit(desk,'Add account',[('code','Code','',()),('name','Name','',()),('kind','Type','expense',ledger.KINDS)],
               lambda db,f:ledger.add_account(db,f['code'],f['name'],f['kind']),refresh)
    def detail():
        sel=t.selection()
        if not sel:return
        w=Toplevel(desk.root);w.title('Journal '+sel[0]);w.transient(desk.root)
        columns=('Account','Debit ₹','Credit ₹')
        d=desk.table(w,columns,(225,110,110))
        for row in query(desk,'SELECT l.code,a.name,l.debit,l.credit FROM gl_lines l JOIN gl_accounts a ON a.code=l.code WHERE l.journal=? ORDER BY l.id',(sel[0],)):
            d.insert('','end',values=(row[0]+' · '+row[1],ledger.rupees(row[2]),ledger.rupees(row[3])))
        ttk.Button(w,text='Close',command=w.destroy).pack(pady=8)
    def save_csv():
        name=filedialog.asksaveasfilename(parent=desk.root,defaultextension='.csv',initialfile='NSN-General-Ledger.csv')
        if name:
            with closing(desk.db()) as db,open(name,'w',encoding='utf-8-sig',newline='') as f:
                ledger.export(db,f)
    t.bind('<Double-1>',lambda _e:detail())
    right_buttons(bar,(('Manual journal',add),('Opening balances',lambda:add(True)),
                       ('Add account',account),('View journal',detail),('Export ledger CSV',save_csv)))
    refresh()


def records(desk,p):
    bar=ttk.Frame(p);bar.pack(fill='x')
    t=desk.table(p,('Date (IST)','Type','Ref / asset ID','Description','Amount ₹'),(128,90,120,280,90))
    def refresh():
        clear_tree(t)
        for r in query(desk,"""SELECT ts,'Expense',ref,memo,
              (SELECT SUM(debit) FROM gl_lines WHERE journal=ref) FROM gl_journals WHERE source='expense'
              UNION ALL SELECT acquired,'Asset',asset_id,description,cost FROM gl_assets ORDER BY 1 DESC LIMIT 250"""):
            t.insert('','end',values=(display(r[0]),r[1],r[2],r[3],ledger.rupees(r[4])))
    def exp():
        codes=tuple(r[0] for r in query(desk,"SELECT code FROM gl_accounts WHERE kind='expense' ORDER BY code"))
        submit(desk,'Record expense',[
            ('ref','Unique payment/expense reference','',()),('memo','Expense description','',()),
            ('gross','Gross amount ₹','',()),('itc','Eligible ITC ₹ (optional)','0',()),
            ('expense','Expense account','6000',codes),('pay','Cash 1000 / Bank 1010 / Due 2000','1000',PAY_CODES),
            ('date','Date (YYYY-MM-DD)',day(),())],
            lambda db,f:ledger.expense(db,f['ref'],f['memo'],ledger.paise(f['gross']),ledger.paise(f['itc'] or '0'),f['pay'],
                                       stamp(f['date']),expense_code=f['expense'],user=desk.user),refresh)
    def asset():
        submit(desk,'Add fixed asset',[
            ('id','Unique asset ID','',()),('memo','Asset description','',()),('serial','Serial number (optional)','',()),
            ('cost','Acquisition cost ₹','',()),('pay','Cash 1000 / Bank 1010 / Due 2000','1000',PAY_CODES),
            ('date','Acquisition date (YYYY-MM-DD)',day(),())],
            lambda db,f:ledger.acquire_asset(db,f['id'],f['memo'],f['serial'],ledger.paise(f['cost']),f['pay'],
                                             stamp(f['date']),user=desk.user),refresh)
    right_buttons(bar,(('Record expense',exp),('Add fixed asset',asset)))
    refresh()


def bank(desk,p):
    ttk.Label(p,text='Import a local bank CSV; columns: date, amount, reference, description (optional). Deposits +; withdrawals −.',
              wraplength=780).pack(anchor='w')
    bar=ttk.Frame(p);bar.pack(fill='x')
    t=desk.table(p,('Bank date','Bank reference','Amount ₹','Description','Matched journal'),(95,135,80,250,125))
    def refresh():
        clear_tree(t)
        for r in query(desk,"""SELECT s.id,s.book_date,s.reference,s.amount,s.description,l.journal
            FROM gl_statement s LEFT JOIN gl_lines l ON l.id=s.line_id ORDER BY s.book_date DESC,s.id DESC LIMIT 500"""):
            t.insert('','end',iid=str(r[0]),values=(r[1],r[2],ledger.rupees(r[3]),r[4],r[5] or 'Unmatched'))
    def load_file():
        name=filedialog.askopenfilename(parent=desk.root,filetypes=(('Bank CSV','*.csv'),))
        if not name:return
        if Path(name).stat().st_size>10_000_000:
            raise ledger.Problem('Choose a bank CSV under 10 MB.')
        with closing(desk.db()) as db,open(name,encoding='utf-8-sig',newline='') as f:
            n=ledger.import_statement(db,f)
        refresh();messagebox.showinfo('Bank statement',f'Imported {n} new bank rows.',parent=desk.root)
    def match():
        sel=t.selection()
        if not sel:return
        stmt=int(sel[0])
        with closing(desk.db()) as db:
            candidates=ledger.candidates(db,stmt)
        if not candidates:
            messagebox.showinfo('Bank matching','No unmatched journal line with the same signed amount.',parent=desk.root);return
        w=Toplevel(desk.root);w.title('Choose matching ledger entry');w.transient(desk.root)
        pick=desk.table(w,('Ref','Date (IST)','Memo','Amount ₹'),(125,115,240,100))
        for r in candidates:
            pick.insert('','end',iid=str(r[0]),values=(r[1],display(r[3]),r[2],ledger.rupees(r[4])))
        def apply():
            result=pick.selection()
            if not result:return
            with closing(desk.db()) as db:ledger.reconcile(db,stmt,int(result[0]),int(time.time()),user=desk.user)
            w.destroy();refresh()
        bar2=ttk.Frame(w);bar2.pack(pady=8)
        right_buttons(bar2,(('Confirm match',apply),('Cancel',w.destroy)))
        w.grab_set()
    right_buttons(bar,(('Import CSV',load_file),('Match selected row',match)))
    refresh()


def reports(desk,p):
    bar=ttk.Frame(p);bar.pack(fill='x')
    mode=StringVar(p,value='Balance sheet');until=StringVar(p,value=day())
    ttk.Combobox(bar,textvariable=mode,values=('Balance sheet','Trial balance','Profit and loss'),state='readonly',width=15).pack(side='left',padx=4)
    ttk.Label(bar,text='As of').pack(side='left')
    ttk.Entry(bar,textvariable=until,width=12).pack(side='left',padx=4)
    t=desk.table(p,('Type','Account code','Name','Amount ₹'),(100,100,280,105))
    total=StringVar(p);ttk.Label(p,textvariable=total).pack(anchor='w')
    def refresh():
        clear_tree(t)
        end=stamp(until.get(),True)
        with closing(desk.db()) as db:
            if mode.get()=='Balance sheet':
                b=ledger.balance_sheet(db,end); lines=b['lines']
                total.set('Assets ₹'+ledger.rupees(b['assets'])+' · Liabilities ₹'+ledger.rupees(b['liabilities'])+
                          ' · Equity ₹'+ledger.rupees(b['equity']))
            elif mode.get()=='Profit and loss':
                lines=ledger.profit_loss(db,end=end)
                total.set('Cumulative profit / (loss) ₹'+ledger.rupees(sum(x[3] if x[0]=='income' else -x[3] for x in lines)))
            else:
                b=ledger.trial_balance(db,end)
                lines=[(r['kind'],r['code'],r['name'],r['net']) for r in b]
                total.set('Debits ₹'+ledger.rupees(sum(r['debit'] for r in b))+' · Credits ₹'+ledger.rupees(sum(r['credit'] for r in b))+' · Net = debit less credit')
        for kind,code,name,amount in lines:t.insert('','end',values=(kind.title(),code,name,ledger.rupees(amount)))
    ttk.Button(bar,text='Refresh',command=refresh).pack(side='left',padx=4)
    refresh()
