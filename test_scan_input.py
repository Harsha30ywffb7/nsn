import unittest
from scan_input import ScannerBurst, add_to_cart, normalize_scan

class ScanInputTests(unittest.TestCase):
    def test_fast_burst_and_exact_cart_merge(self):
        got=[]; b=ScannerBurst(got.append)
        value="980000000001"
        for i in range(1,len(value)+1): b.character(value[:i],i*50)
        b.idle(value); self.assertEqual(got,[value])
        item={"sku":"S","name":"Shirt","size":"M","color":"Blue","stock":2}
        cart={}; add_to_cart(cart,item,123,1); add_to_cart(cart,item,123,1)
        self.assertEqual(cart["S"]["qty"],2)
        with self.assertRaises(ValueError): add_to_cart(cart,item,123,1)
    def test_manual_and_other_formats_do_not_auto_submit(self):
        got=[]; b=ScannerBurst(got.append)
        for i in range(12): b.character("123456789012"[:i+1],i*100)
        b.idle("123456789012"); self.assertEqual(got,[])
        self.assertEqual(normalize_scan("  SKU-1  "),"SKU-1")

if __name__ == "__main__": unittest.main()
