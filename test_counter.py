import sqlite3
import unittest
import counter as c
import store as s

N=9000000001
class CounterFlow(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:',isolation_level=None)
        self.db.row_factory=sqlite3.Row
        c.init(self.db)
    def tearDown(self):
        self.db.close()
    def test_first_bill_lookup_on_next_visit(self):
        db=self.db
        n=str(N)
        self.assertIsNone(c.customer_for_bill(db,n)['name'])
        t=c.record_payment(db,'B-01',n,250000,'counter',True,100)
        self.assertEqual(c.join_from_bill(db,t,'Fictional Shopper','+91 '+n,'492386',False,105),n)
        self.assertEqual(s.count(db,n),0)
        self.assertEqual(c.customer_for_bill(db,'+91 '+n)['name'],'Fictional Shopper')
        s.verified(db,n,'counter',110)
        self.assertEqual(c.claim_for_signed_in_member(db,t,n,111),1)
        with self.assertRaises(s.Problem):
            c.claim_for_signed_in_member(db,t,n,112)
    def test_mismatch_and_ineligible(self):
        db=self.db
        t=c.record_payment(db,'B-02',str(N),250000,'counter',True,100)
        with self.assertRaises(s.Problem):
            c.join_from_bill(db,t,'Different Shopper',str(N+1),'492386',False,105)
        self.assertIsNone(c.customer_for_bill(db,str(N))['name'])
        self.assertIsNone(c.record_payment(db,'B-03',str(N),199999,'counter',True,110))
        self.assertIsNone(c.record_payment(db,'B-04','',250000,'counter',True,110))
    def test_no_overwrite_or_double_payment(self):
        db=self.db;n=str(N)
        t=c.record_payment(db,'B-05',n,250000,'counter',True,100)
        self.assertEqual(c.record_payment(db,'B-05',n,250000,'counter',True,101),t)
        with self.assertRaises(s.Problem):
            c.record_payment(db,'B-05',n,300000,'counter',True,101)
        c.join_from_bill(db,t,'Test Person',n,'492386',False,105)
        with self.assertRaises(s.Problem):
            c.join_from_bill(db,t,'Not the same name',n,'978492',True,106)
        self.assertEqual(c.customer_for_bill(db,n)['name'],'Test Person')
if __name__=='__main__': unittest.main()
