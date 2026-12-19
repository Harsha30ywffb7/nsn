from decimal import Decimal
import json
import sqlite3
import unittest
import gst_bridge as g
import pos


def party(state='37'):
    root=state+'ABCDE1234F1Z'
    return dict(gstin=root+g.gstin_check_digit(root),legal_name='Fictional GST party',
                address='Sample address',city='Sample city',pincode='531036',state=state)


def standard(state='37',total='2100.00'):
    r=g.template()
    r.update(confirmed_standard_goods=True,invoice_number='NSN/001',
             invoice_date='2024-12-18',seller=party(),buyer=party(state),
             place_of_supply=state,reviewed_invoice_total=total,
             items=[dict(description='Test garment',hsn='6109',uqc='PCS',
                         quantity='2',unit_price='1050',discount='100',gst_rate='5')],
             transport=dict(distance_km='55',vehicle_number='AP01AB1234',
                            transporter_id='',transporter_name='',document_date='',document_number=''))
    root=state+'ABCDE4321F1Z'
    r['buyer']['gstin']=root+g.gstin_check_digit(root)
    return r


class GSTDraftTests(unittest.TestCase):
    def test_checksum_known(self):
        self.assertEqual(g.gstin_check_digit('27AAPFU0939F1Z'),'V')
        self.assertEqual(g._gstin('27AAPFU0939F1ZV','seller'),'27AAPFU0939F1ZV')
        with self.assertRaises(ValueError):
            g._gstin('27AAPFU0939F1ZA','buyer')

    def test_intrastate_exact_totals_and_wire_numbers(self):
        x=g.prepare_invoice(standard())
        v=x['ValDtls']
        self.assertEqual(v,dict(AssVal=Decimal('2000'),CgstVal=Decimal('50'),SgstVal=Decimal('50'),
                                IgstVal=Decimal('0'),TotInvVal=Decimal('2100')))
        self.assertEqual(x['BuyerDtls']['Pos'],'37')
        self.assertEqual(x['DocDtls']['Dt'],'18/12/2024')
        self.assertEqual(x['ItemList'][0]['TotAmt'],Decimal('2100'))
        self.assertNotIn('Irn',x)
        self.assertNotIn('AckNo',x)
        msg=g.dumps(x)
        self.assertIn('"TotInvVal": 2100.00',msg)
        self.assertEqual(json.loads(msg)['ValDtls']['TotInvVal'],2100)

    def test_interstate_eway_and_urp(self):
        data=standard('36')
        v=g.prepare_invoice(data)
        self.assertEqual(v['ValDtls']['IgstVal'],Decimal('100.00'))
        self.assertEqual(v['ValDtls']['SgstVal'],0)
        e=g.prepare_eway(data)
        self.assertEqual(e['actFromStateCode'],37)
        self.assertEqual(e['actToStateCode'],36)
        self.assertEqual(e['transMode'],'1')
        self.assertEqual(e['itemList'][0]['igstRate'],Decimal(5))
        self.assertEqual(e['totalValue'],Decimal(2000))
        self.assertNotIn('ewayBillNo',e)
        data['buyer']['gstin']='URP'
        self.assertEqual(g.prepare_eway(data)['toGstin'],'URP')
        with self.assertRaisesRegex(g.Problem,'GSTIN'):g.prepare_invoice(data)

    def test_missing_rates_mismatched_total_and_unsupported(self):
        f=standard()
        f['items'][0]['gst_rate']=''
        with self.assertRaisesRegex(g.Problem,'GST percentage'):g.prepare_invoice(f)
        f=standard(total='2099.99')
        with self.assertRaisesRegex(g.Problem,'does not match'):g.prepare_invoice(f)
        f=standard()
        f['confirmed_standard_goods']=False
        with self.assertRaisesRegex(g.Problem,'accountant'):g.prepare_invoice(f)
        f=standard()
        f['place_of_supply']='36'
        with self.assertRaisesRegex(g.Problem,'place of supply'):g.prepare_eway(f)

    def test_decimal_rounding(self):
        f=standard('36','21.02')
        f['items']=[dict(description='Test cloth',hsn='5208',uqc='MTR',quantity='2.001',
                         unit_price='10.005',discount='0.00',gst_rate='5')]
        v=g.prepare_invoice(f)['ValDtls']
        self.assertEqual(v['AssVal'],Decimal('20.02'))
        self.assertEqual(v['IgstVal'],Decimal('1.00'))

    def test_transport_fields(self):
        f=standard()
        f['transport']['vehicle_number']='SHORT'
        with self.assertRaisesRegex(g.Problem,'vehicle'):g.prepare_eway(f)
        f=standard()
        f['transport']['distance_km']='4.5'
        with self.assertRaisesRegex(g.Problem,'whole'):g.prepare_eway(f)
        f=standard()
        f['transport']['document_number']='DOC1'
        with self.assertRaisesRegex(g.Problem,'both'):g.prepare_eway(f)

    def test_pos_read_only_reference_never_becomes_tax_invoice(self):
        db=sqlite3.connect(':memory:',isolation_level=None)
        try:
            db.row_factory=sqlite3.Row
            pos.init(db)
            pos.upsert_item(db,'K1','Test item',retail=210000,cost=100000)
            pos.stock_purchase(db,'P1',[dict(sku='K1',qty=1,cost=100000)],'owner',1703000000)
            pos.save_sale(db,'S1',None,[dict(sku='K1',qty=1)],
                          [dict(amount=210000,mode='cash')],'owner',1703000001)
            before=db.total_changes
            worksheet=g.from_sale(db,'S1')
            self.assertEqual(db.total_changes,before)
            self.assertEqual(worksheet['review_only_pos_net_inr'],'2100.00')
            self.assertEqual(worksheet['items'][0]['review_only_pos_unit_price'],'2100.00')
            for key in ('hsn','gst_rate','uqc','unit_price'):
                self.assertEqual(worksheet['items'][0][key],'')
            with self.assertRaises(g.Problem):g.prepare_invoice(worksheet)
        finally:db.close()

    def test_json_duplicates_disallowed(self):
        with self.assertRaisesRegex(g.Problem,'duplicate'):g.loads('{"x":1,"x":2}')
        with self.assertRaisesRegex(g.Problem,'NaN'):g.loads('{"x":NaN}')


if __name__=='__main__':unittest.main()
