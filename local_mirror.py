"""Same-file offline sales mirror. No connection to Google or external origin."""
from pathlib import Path
from tempfile import NamedTemporaryFile
import csv,os
from datetime import datetime,timezone,timedelta
from collections import defaultdict
import app
import pos
IST=timezone(timedelta(hours=5,minutes=30))
def onedb(db,path):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with pos.transaction(db):
        paid={x['sale_ref']:x['n'] for x in db.execute("SELECT sale_ref,SUM(amount) n FROM pos_payments GROUP BY sale_ref")}
        returned={x['sale_ref']:(x['n'],x['r']) for x in db.execute("SELECT sale_ref,SUM(net) n,SUM(refund) r FROM pos_returns GROUP BY sale_ref")}
        rows=db.execute("SELECT ref,net,ts FROM pos_sales ORDER BY rowid").fetchall()
        items=defaultdict(list);modes=defaultdict(set)
        for x in db.execute("SELECT sale_ref,name,sku,size,color,qty,price,discount FROM pos_sale_lines ORDER BY sale_ref,line_no"):
            items[x['sale_ref']].append(x)
        for x in db.execute("SELECT sale_ref,mode FROM pos_payments"):
            modes[x['sale_ref']].add(x['mode'].upper())
    temp=None
    try:
        with NamedTemporaryFile(mode='w',encoding='utf-8-sig',newline='',dir=path.parent,delete=False) as f:
            temp=Path(f.name);w=csv.writer(f)
            w.writerow(('Sequence','Bill ID','Date IST','Time IST','Product names and variants','SKUs','Quantity',
                        'Gross before discount INR','Discount INR','Tax amount INR','Tax status','Original bill INR',
                        'Returns INR','Net INR','Payment modes','Paid less refunds INR','Balance INR'))
            for nrow,row in enumerate(rows,1):
                ref=row['ref'];n=row['net'];ret,refund=returned.get(ref,(0,0));collected=paid.get(ref,0)-refund
                d=datetime.fromtimestamp(row['ts'],IST)
                lines=items[ref]
                products="; ".join(" / ".join(str(k) for k in (x["name"],x["size"],x["color"]) if k)+f" x{x['qty']}" for x in lines)
                total_q=sum(x["qty"] for x in lines);gross=sum(x["qty"]*x["price"] for x in lines)
                discount=sum(x["discount"] for x in lines)
                fmt=lambda x:f"{x/100:.2f}"
                w.writerow((nrow,app.safe_csv(ref),d.strftime('%Y-%m-%d'),d.strftime('%H:%M:%S'),
                            app.safe_csv(products),app.safe_csv("; ".join(x["sku"] for x in lines)),total_q,
                            fmt(gross),fmt(discount),"","NOT CONFIGURED",fmt(n),fmt(ret),fmt(n-ret),
                            ", ".join(sorted(modes[ref])),fmt(collected),fmt(n-ret-collected)))
        os.replace(temp,path)
    finally:
        if temp is not None:temp.unlink(missing_ok=True)
