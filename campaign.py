"""Store promotions with optional public codes; private issued coupons stay separate."""
import json,re
import coupon,pos,store

def init(db):
    keys={x[1] for x in db.execute("PRAGMA table_info(shop_item_offers)")}
    if 'code' not in keys:db.execute("ALTER TABLE shop_item_offers ADD COLUMN code TEXT NOT NULL DEFAULT ''")
    if 'min_bill' not in keys:db.execute("ALTER TABLE shop_item_offers ADD COLUMN min_bill INTEGER NOT NULL DEFAULT 0")
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS campaign_code_unique ON shop_item_offers(code) WHERE code<>''")

def normalize(value):
    code=value.strip().upper()
    if code and (not re.fullmatch(r'[A-Z0-9][A-Z0-9-]{2,23}',code) or code.startswith('NSN-')):
        raise store.Problem("Use 3–24 letters or digits for the offer code, no NSN- prefix.")
    return code

def discount(rule,lines,now):
    if not rule or not rule['active'] or rule['expires']<=now:
        raise store.Problem("This offer is not active.")
    keys=set(json.loads(rule['skus']))
    if any(x.get('discount',0) for x in lines):
        raise store.Problem("Remove other discounts to use this offer.")
    if sum(x['qty']*x['price'] for x in lines)<rule['min_bill']:
        raise store.Problem("The cart does not meet this offer's minimum bill amount.")
    qty=sum(x['qty'] for x in lines if x['sku'] in keys)
    if qty<rule['min_qty']:
        raise store.Problem("This offer does not match the selected item quantity.")
    result=(coupon.percent_discounts(lines,rule['value'],keys) if rule['kind']=='percent' else
            coupon.buy_get_discounts(lines,rule['min_qty'],rule['value'],keys))
    if not any(result):raise store.Problem("No items qualify for this offer.")
    return result

def by_code(db,value):
    if not value:return None
    return db.execute("SELECT * FROM shop_item_offers WHERE code<>'' AND code=?",(value.strip().upper(),)).fetchone()

def matches(db,lines,now):
    if not lines:return []
    out=[]
    for row in db.execute("SELECT * FROM shop_item_offers WHERE active=1 AND expires>? ORDER BY name",(now,)):
        try:amount=sum(discount(row,lines,now))
        except (store.Problem,pos.Problem):continue
        out.append((row['name'],row['code'],amount))
    return out

def apply(rule,lines,now):
    d=discount(rule,lines,now)
    label=rule["name"]+" ("+("Buy/Get" if rule["kind"]=="buy-get" else f"{rule['value']}% off")+")"
    if rule["code"]:label+=" · "+rule["code"]
    return [dict(x,discount=v) for x,v in zip(lines,d)],label
