"""Owner-only daily dashboard. Currency amounts are signed integer paise."""
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import tkinter as tk
from tkinter import ttk, messagebox
import math
import ledger

IST = timezone(timedelta(hours=5, minutes=30))
IST_OFFSET = 19800
MAX_DAYS = 93
SALES = "#075dbe"
PROFIT = "#178546"
CHART_BG = "#ffffff"
CHART_TEXT = "#26354a"
GRID = "#d5dee8"
ZERO = "#61748c"


def _date(s):
    try:
        value = date.fromisoformat(s)
        if value.isoformat() != s:
            raise ValueError
        return value
    except (TypeError, ValueError) as e:
        raise ValueError("Use YYYY-MM-DD for both dates.") from e


def summarize(db, start, end):
    """Inclusive local calendar dates. No double-counted collections or GL COGS.

    POS net sales include credit bills, less recorded discounts and return value.
    Logged operating/other expenses are posted non-POS expense accounts except COGS.
    Zero historical cost is treated as unknown because POS has no free-stock flag.
    """
    first, last = _date(start), _date(end)
    count = (last - first).days + 1
    if not 1 <= count <= MAX_DAYS:
        raise ValueError(f"Choose a date range of 1 to {MAX_DAYS} days.")
    if not 1970 <= first.year <= last.year <= 9998:
        raise ValueError("Choose dates between the years 1970 and 9998.")
    t0 = int(datetime.combine(first, datetime.min.time(), IST).timestamp())
    t1 = int(datetime.combine(last + timedelta(days=1), datetime.min.time(), IST).timestamp())
    rows = {(first + timedelta(days=i)).isoformat(): dict(
        day=(first + timedelta(days=i)).isoformat(), sales_count=0, billed=0,
        returned=0, refunds=0, collected=0, tracked_cost=0, missing_cost_units=0,
        expenses=0
    ) for i in range(count)}

    result = db.execute("""WITH events(ts, bills, billed, returned, refunds, collected, cost, missing, expense) AS (
      SELECT s.ts,1,s.net,0,0,0,0,0,0 FROM pos_sales s WHERE s.ts>=:t0 AND s.ts<:t1
      UNION ALL
      SELECT s.ts,0,0,0,0,0,l.qty*l.cost,CASE WHEN l.cost<=0 THEN l.qty ELSE 0 END,0
        FROM pos_sales s JOIN pos_sale_lines l ON l.sale_ref=s.ref WHERE s.ts>=:t0 AND s.ts<:t1
      UNION ALL
      SELECT r.ts,0,0,r.net,r.refund,0,0,0,0 FROM pos_returns r WHERE r.ts>=:t0 AND r.ts<:t1
      UNION ALL
      SELECT r.ts,0,0,0,0,0,-l.qty*s.cost,CASE WHEN s.cost<=0 THEN l.qty ELSE 0 END,0
        FROM pos_returns r JOIN pos_return_lines l ON l.return_ref=r.ref
        JOIN pos_sale_lines s ON s.sale_ref=r.sale_ref AND s.line_no=l.line_no
        WHERE r.ts>=:t0 AND r.ts<:t1 AND l.restock=1
      UNION ALL
      SELECT p.ts,0,0,0,0,p.amount,0,0,0 FROM pos_payments p WHERE p.ts>=:t0 AND p.ts<:t1
      UNION ALL
      SELECT j.ts,0,0,0,0,0,0,0,l.debit-l.credit
        FROM gl_journals j JOIN gl_lines l ON l.journal=j.ref JOIN gl_accounts a ON a.code=l.code
        WHERE j.ts>=:t0 AND j.ts<:t1 AND a.kind='expense' AND l.code<>'5000' AND j.source NOT LIKE 'pos-%'
    )
    SELECT date(ts+:offset,'unixepoch'),SUM(bills),SUM(billed),SUM(returned),SUM(refunds),
      SUM(collected),SUM(cost),SUM(missing),SUM(expense) FROM events GROUP BY 1""",
      dict(t0=t0,t1=t1,offset=IST_OFFSET))
    keys = ('sales_count','billed','returned','refunds','collected','tracked_cost',
            'missing_cost_units','expenses')
    for event in result:
        rows[event[0]].update(zip(keys, event[1:]))
    for item in rows.values():
        item['net_sales'] = item['billed'] - item['returned']
        item['cashflow'] = item['collected'] - item['refunds']
        available = item['missing_cost_units'] == 0
        item['gross_profit'] = item['net_sales'] - item['tracked_cost'] if available else None
        item['profit'] = item['gross_profit'] - item['expenses'] if available else None
    return list(rows.values())


def totals(rows):
    accum = {key:sum(r[key] for r in rows) for key in (
        'sales_count','net_sales','returned','collected','refunds','cashflow',
        'tracked_cost','expenses','missing_cost_units')}
    for key in ('profit','gross_profit'):
        accum[key] = None if any(r[key] is None for r in rows) else sum(r[key] for r in rows)
    return accum


def money(amount):
    return '—' if amount is None else '₹'+ledger.rupees(amount)


def _axis(short_value):
    if abs(short_value) >= 1000000000:
        return f"{short_value / 100000000:.1f}cr"
    if abs(short_value) >= 10000000:
        return f"{short_value / 10000000:.1f}L"
    if abs(short_value) >= 100000:
        return f"{short_value / 100000:.1f}k"
    return ledger.rupees(int(short_value)).rstrip('0').rstrip('.') if short_value else '0'


def _ticks(low, high):
    if low == high:
        return -100, 100, 50
    want = (high-low)/4
    scale = 10**max(0, math.floor(math.log10(want)))
    step = int(next(b*scale for b in (1,2,5,10) if b*scale >= want))
    return math.floor(low/step)*step, math.ceil(high/step)*step, step


def plot(canvas, rows):
    canvas.delete("all")
    if not rows:
        return
    width, height = canvas.winfo_width(), canvas.winfo_height()
    if width < 250 or height < 110:
        return
    left, top, right, bottom = 74, 16, width-20, height-37
    span = right-left
    values = [0] + [r['net_sales'] for r in rows] + [r['profit'] for r in rows if r['profit'] is not None]
    low,high,step = _ticks(min(values),max(values))
    def y(n): return bottom-(n-low)/(high-low)*(bottom-top)
    def x(i): return left+span*(i+.5)/len(rows)
    for tick in range(low,high+1,step):
        py=y(tick)
        canvas.create_line(left,py,right,py,fill=ZERO if not tick else GRID,width=1)
        canvas.create_text(left-8,py,anchor='e',text=_axis(tick),fill=CHART_TEXT)
    canvas.create_text(left-8,top-10,anchor='e',text='₹',fill=CHART_TEXT)
    bar_width=max(1.1,min(23, .34*span/len(rows)))
    step_label=max(1,math.ceil(len(rows)/7))
    indexes=set(range(0,len(rows),step_label))
    if len(rows)-1-max(indexes) >= step_label/2:
        indexes.add(len(rows)-1)
    for i,item in enumerate(rows):
        center=x(i)
        for series,color,anchor in [('net_sales',SALES,center-bar_width*.51),('profit',PROFIT,center+bar_width*.51)]:
            value=item[series]
            if value is None:
                canvas.create_line(anchor-2,y(0)-3,anchor+2,y(0)+3,fill=PROFIT,dash=(2,1))
            elif value:
                canvas.create_rectangle(anchor-bar_width/2,min(y(0),y(value)),
                                        anchor+bar_width/2,max(y(0),y(value)),
                                        fill=color,outline='')
        if i in indexes:
            canvas.create_text(center,bottom+16,text=date.fromisoformat(item['day']).strftime('%d %b'),fill=CHART_TEXT)


def show(desk,pane):
    if getattr(desk,'role',None) != 'owner':
        ttk.Label(pane,text='Owner access required.').pack(anchor='w')
        return
    desk.heading(pane,'Sales & profit dashboard','Daily trends on local bills and recorded costs. Dates use IST.')
    controls=ttk.Frame(pane);controls.pack(fill='x')
    today=datetime.now(IST).date()
    start=tk.StringVar(pane,value=(today-timedelta(days=6)).isoformat())
    end=tk.StringVar(pane,value=today.isoformat())
    for label,var in (('From',start),('To',end)):
        ttk.Label(controls,text=label).pack(side='left',padx=(0,4))
        ttk.Entry(controls,textvariable=var,width=12).pack(side='left',padx=(0,9))
    cards=ttk.Frame(pane);cards.pack(fill='x',pady=(7,5))
    amounts={}
    for col,(key,label) in enumerate((('net_sales','Net sales'),('profit','Tracked profit'),
                ('cashflow','Payments less refunds'),('expenses','Expenses recorded'))):
        cards.columnconfigure(col,weight=1,uniform='dashboard')
        panel=ttk.LabelFrame(cards,text=label,padding=(8,4));panel.grid(row=0,column=col,padx=(0,6),sticky='ew')
        amounts[key]=tk.StringVar(pane)
        ttk.Label(panel,textvariable=amounts[key],style='Head.TLabel').pack(anchor='w')
    legend=ttk.Frame(pane);legend.pack(fill='x')
    for color,label in ((SALES,'Net sales'),(PROFIT,'Profit after logged expenses')):
        key=tk.Label(legend,text=' ■ ',foreground=color,background=CHART_BG)
        key.pack(side='left',padx=(0,2))
        ttk.Label(legend,text=label).pack(side='left',padx=(0,12))
    chart=tk.Canvas(pane,background=CHART_BG,height=165,highlightthickness=1,highlightbackground=GRID)
    chart.pack(fill='x',pady=(4,2))
    status=tk.StringVar(pane)
    ttk.Label(pane,textvariable=status,wraplength=860).pack(anchor='w',pady=(2,0))
    table=desk.table(pane,('Date','Bills','Net sales','Gross profit','Expenses','After expenses','Refunds'),
                    (110,50,110,110,100,110,95))
    table.configure(height=4)
    daily=[]
    chart.bind('<Configure>',lambda _:plot(chart,daily))
    def refresh():
        try:
            with closing(desk.db()) as db:
                updated=summarize(db,start.get().strip(),end.get().strip())
        except ValueError as e:
            messagebox.showwarning('Dashboard',str(e),parent=desk.root)
            return
        daily[:]=updated
        sums=totals(daily)
        for k,var in amounts.items():
            var.set(money(sums[k]) if sums[k] is not None else 'Cost missing')
        explanation='Sales: after discounts & returns. Profit: less item cost and logged expenses.'
        if sums['missing_cost_units']:
            explanation+=f" Profit hidden on affected days: {sums['missing_cost_units']} sale/return units have no cost recorded."
        if not any(r['sales_count'] or r['returned'] or r['collected'] or r['expenses'] for r in daily):
            explanation='No activity in this date range.'
        status.set(explanation)
        table.delete(*table.get_children())
        for r in reversed(daily):
            table.insert('','end',values=(r['day'],r['sales_count'],money(r['net_sales']),money(r['gross_profit']),
                          money(r['expenses']),money(r['profit']),money(r['refunds'])))
        plot(chart,daily)
    def preset(n):
        now=datetime.now(IST).date()
        start.set((now-timedelta(days=n-1)).isoformat());end.set(now.isoformat());refresh()
    for label,cmd in (('Apply',refresh),('Today',lambda:preset(1)),
                      ('7 days',lambda:preset(7)),('30 days',lambda:preset(30))):
        ttk.Button(controls,text=label,command=cmd).pack(side='left',padx=(0,4))
    refresh()
