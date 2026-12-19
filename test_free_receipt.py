import unittest
import receipt
def item(name,qty,price,discount=0):
    return dict(name=name,qty=qty,price=price,discount=discount,net=qty*price-discount,color='Navy',size='M')

class FreeReceiptTest(unittest.TestCase):
    def test_full_bogo_free_piece_moved_below_paid_items_on_both_sizes(self):
        sale=dict(ref='TEST-1',lines=[item('Paid dress',1,120000),item('Free dress',1,90000,90000)],
                  net=120000,paid=120000,balance=0,offer_label='Festive (Buy/Get) · PRIVATE10')
        paid,free=receipt.receipt_items(sale)
        self.assertEqual([x['name'] for x in paid],['Paid dress'])
        self.assertEqual([x['name'] for x in free],['Free dress'])
        preview=[x[0] for x in receipt.lines_for(sale,'NSN','Thanks',('color',))]
        self.assertIn('1 x Free dress   -INR 900.00',preview)
        self.assertLess(preview.index('Free dress'),preview.index('BUY/GET DISCOUNT'))
        self.assertIn('ITEMS SUBTOTAL INR 2,100.00',preview)
        for width in (58,80):
            pdf=receipt.render(sale,'NSN','Thanks',('discount','size','color'),width_mm=width)
            self.assertLess(pdf.index(b'(Paid dress)'),pdf.index(b'(BUY/GET DISCOUNT)'))
            self.assertLess(pdf.index(b'(BUY/GET DISCOUNT)'),pdf.index(b'(1 x Free dress)'))
            self.assertIn(b'(-900.00)',pdf)
            self.assertIn(b'(2,100.00)',pdf)
            self.assertIn(b'(1,200.00)',pdf)
            self.assertNotIn(b'PRIVATE10',pdf)
    def test_mixed_line_keeps_paid_quantity_and_free_quantity_separate(self):
        mixed=item('Same design',3,90000,90000)
        sale=dict(offer_label='Buy/Get (Buy/Get)',lines=[mixed])
        paid,free=receipt.receipt_items(sale)
        self.assertEqual(paid[0]['qty'],2);self.assertEqual(free[0]['qty'],1)
        self.assertEqual(paid[0]['net'],180000);self.assertEqual(free[0]['net'],0)
        shown,_=receipt.receipt_pricing(sale)
        self.assertEqual((shown[0]['qty'],shown[0]['net'],shown[0]['discount']),(3,270000,0))
        self.assertEqual(mixed['qty'],3) # Source invoice / stock rows unchanged.
    def test_regular_coupon_does_not_create_free_piece(self):
        x=item('Discounted dress',1,100000,100000)
        self.assertEqual(receipt.receipt_items(dict(offer_label='Regular coupon',lines=[x])),([x],[]))
