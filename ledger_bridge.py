"""Accounting counterparts of local POS operations. No payment or tax filing occurs."""
import ledger
import pos


_SETTLEMENT_ACCOUNTS = {
    'cash': '1000', 'upi': '1010', 'bank': '1010',
    'card': '1020', 'other': '1090',
}


def init(db):
    ledger.init(db)
    db.executemany('INSERT OR IGNORE INTO gl_accounts VALUES(?,?,?)', (
        ('1020', 'Card settlement receivable', 'asset'),
        ('1090', 'Other payment clearing', 'asset'),
    ))


def _account(mode):
    try:
        return _SETTLEMENT_ACCOUNTS[mode.strip().lower()]
    except (AttributeError, KeyError) as e:
        raise ledger.Problem("Choose Cash, UPI, Bank, Card or Other.") from e


def _post(db, kind, ref, memo, entries, ts, actor):
    # Zero-value purchases/sales still move quantities but do not create money.
    nz=[line for line in entries if line[1] or line[2]]
    if nz:
        ledger.post(db,f'POS:{kind}:{ref}',memo,nz,ts,user=actor,source=f'pos-{kind.lower()}')


def _sale_journal(db, sale):
    ref=sale['ref']
    amount=sale['original_net']
    cogs=sum(x['qty']*x['cost'] for x in sale['lines'])
    _post(db,'SALE',ref,'Sale '+ref,
          [('1100',amount,0),('4000',0,amount),('5000',cogs,0),('1200',0,cogs)],
          sale['ts'],sale['actor'])
    for payment in sale['payments']:
        pay=payment['amount']
        _post(db,'PAY',payment['ref'],'Payment for '+ref,
              [(_account(payment['mode']),pay,0),('1100',0,pay)],
              payment['ts'],payment['actor'])


def save_sale(db,ref,phone,lines,payments,actor,ts,*,tier='retail'):
    with pos.transaction(db):
        sale=pos.save_sale(db,ref,phone,lines,payments,actor,ts,tier=tier)
        _sale_journal(db,sale)
    return sale


def pay_sale(db,ref,payment_ref,amount,mode,actor,ts):
    with pos.transaction(db):
        sale=pos.pay_sale(db,ref,payment_ref,amount,mode,actor,ts)
        _sale_journal(db,sale)
    return sale


def stock_purchase(db,ref,lines,actor,ts,*,supplier='',paid_mode=None):
    """Default is supplier payable; only select a paid mode after verifying it."""
    account='2000' if paid_mode is None else _account(paid_mode)
    with pos.transaction(db):
        row=pos.stock_purchase(db,ref,lines,actor,ts,supplier=supplier)
        value=row['total']
        _post(db,'BUY',row['ref'],'Stock purchase '+row['ref'],
              [('1200',value,0),(account,0,value)],row['ts'],row['actor'])
    return row


def return_sale(db,ref,return_ref,lines,actor,ts,*,mode='cash'):
    with pos.transaction(db):
        row=pos.return_sale(db,ref,return_ref,lines,actor,ts,mode=mode)
        _sale_journal(db,pos.get_sale(db,row['sale_ref']))
        adjustment=row['net']
        refund=row['refund']
        recovered=sum(x['qty']*x['cost'] for x in row['lines'] if x['restock'])
        # Start with the exact returned sale value. Use it to reduce unpaid debt,
        # then reflect only the portion genuinely returned via the recorded mode.
        _post(db,'RET',row['ref'],'Return from '+row['sale_ref'],
              [('4900',adjustment,0),('1100',0,adjustment-refund),
               (_account(row['mode']),0,refund),('1200',recovered,0),('5000',0,recovered)],
              row['ts'],row['actor'])
    return row


def combine_source_docs(db,doc_refs,sale_ref,payments,actor,ts):
    with pos.transaction(db):
        sale=pos.combine_source_docs(db,doc_refs,sale_ref,payments,actor,ts)
        _sale_journal(db,sale)
    return sale
