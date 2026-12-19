from io import StringIO
from unittest import TestCase, main
import csv
import sqlite3
import ledger as gl


class TestLedger(TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:',isolation_level=None)
        self.db.row_factory=sqlite3.Row
        self.db.execute('PRAGMA foreign_keys=ON')
        gl.init(self.db)

    def tearDown(self):
        self.db.close()

    def test_double_entry_and_atomicity(self):
        with self.assertRaises(gl.Problem):
            gl.post(self.db,'bad','Bad amount',[('1000',500,0),('4000',0,499)],10)
        with self.assertRaises(gl.Problem):
            gl.post(self.db,'missing','Bad account',[('9999',500,0),('4000',0,500)],10)
        self.db.execute('BEGIN IMMEDIATE')
        gl.post(self.db,'pending','Part of checkout',[('1000',500,0),('4000',0,500)],10)
        self.assertTrue(self.db.in_transaction)
        self.db.rollback()
        self.assertEqual(self.db.execute('SELECT count(*) FROM gl_journals').fetchone()[0],0)

    def test_balances_expenses_assets_and_date(self):
        gl.opening(self.db,'opening',[('1000',1000000,0),('3000',0,1000000)],100)
        gl.acquire_asset(self.db,'POS','POS terminal','POS-001',250000,'1000',300)
        gl.expense(self.db,'utility','Power',10000,1000,'1000',400)
        entry=[('1000',500000,0),('4000',0,500000)]
        gl.post(self.db,'invoice','Sale',entry,500,source='pos')
        gl.post(self.db,'invoice','Sale',list(reversed(entry)),501,source='pos')
        with self.assertRaises(gl.Problem):
            gl.post(self.db,'invoice','Wrong',entry,501,source='pos')
        before=gl.balance_sheet(self.db,499)
        self.assertEqual(before['profit'],-9000)
        after=gl.balance_sheet(self.db,500)
        self.assertEqual(after['profit'],491000)
        self.assertEqual(after['assets'],1491000)
        self.assertEqual(after['assets'],after['liabilities']+after['equity'])
        self.assertEqual(self.db.execute("SELECT cost FROM gl_assets WHERE asset_id='POS'").fetchone()[0],250000)
        self.assertIn(('asset','1300','Input Tax Credit',1000),after['lines'])
        self.assertEqual(gl.profit_loss(self.db,500,500),[('income','4000','Sales',500000)])

    def test_reversal(self):
        gl.post(self.db,'inv','Cash sale',[('1000',500,0),('4000',0,500)],10)
        with self.assertRaises(gl.Problem):
            gl.reverse(self.db,'inv','bad',9)
        gl.reverse(self.db,'inv','reversal-1',20)
        gl.reverse(self.db,'inv','reversal-1',21)
        with self.assertRaises(gl.Problem):
            gl.reverse(self.db,'inv','reversal-2',21)
        self.assertEqual(gl.balance_sheet(self.db)['profit'],0)
        self.assertEqual(gl.balance_sheet(self.db,15)['profit'],500)

    def test_bank_import_match_and_no_double_reconciliation(self):
        gl.post(self.db,'upi','UPI invoice',[('1010',123450,0),('4000',0,123450)],10)
        gl.expense(self.db,'bill','Electricity',10000,0,'1010',20)
        file='date,amount,reference,description\n2026-12-18,1234.50,UTR-1,UPI\n2026-12-18,-100,UTR-2,Power\n'
        self.assertEqual(gl.import_statement(self.db,StringIO(file)),2)
        self.assertEqual(gl.import_statement(self.db,StringIO(file)),0)
        with self.assertRaises(gl.Problem):
            gl.import_statement(self.db,StringIO(file.replace('1234.50','1230.50')))
        rows=self.db.execute('SELECT id FROM gl_statement ORDER BY id').fetchall()
        a,b=[r[0] for r in rows]
        ar=gl.candidates(self.db,a)[0][0]
        br=gl.candidates(self.db,b)[0][0]
        with self.assertRaises(gl.Problem):
            gl.reconcile(self.db,b,ar,40)
        gl.reconcile(self.db,a,ar,40,user='owner')
        gl.reconcile(self.db,b,br,40,user='owner')
        self.assertEqual(self.db.execute('SELECT count(*) FROM gl_statement WHERE line_id IS NOT NULL').fetchone()[0],2)
        self.assertFalse(gl.candidates(self.db,a))
        gl.import_statement(self.db,StringIO('date,amount,reference\n2026-12-18,1234.50,UTR-duplicate-value\n'))
        with self.assertRaises(gl.Problem):
            gl.reconcile(self.db,3,ar,42)

    def test_export_escapes_formula_and_preserves_paise(self):
        gl.post(self.db,'=1+1','@memo',[('1000',102,0),('4000',0,102)],10)
        f=StringIO();gl.export(self.db,f)
        lines=list(csv.reader(StringIO(f.getvalue())))
        self.assertEqual(lines[1][0],"'=1+1")
        self.assertEqual(lines[1][4],"'@memo")
        self.assertEqual(lines[1][-2:],['1.02','0.00'])


if __name__=='__main__':
    main()
