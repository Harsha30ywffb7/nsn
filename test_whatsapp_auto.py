import io
import json
import sqlite3
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import pos
import store
import gold_ops as ops
import whatsapp_auto as wa

P="9000000001"
Q="9000000002"
T=2_000_000
SECRET="synthetic_token_only"
def active():return True

class Outbox(unittest.TestCase):
    def setUp(self):
        self.db=d=sqlite3.connect(":memory:",isolation_level=None)
        d.row_factory=sqlite3.Row
        store.init(d);pos.init(d);ops.init(d);wa.init(d)
        pos.upsert_item(d,"TEST","Dummy item",retail=250000)
        pos.stock_purchase(d,"OPEN",[{"sku":"TEST","qty":10}],"owner",T-1000)
        self.cfg=wa.configure("99999000","v27.0","en_US",dict(payment="test_bill",
                               service="test_service",reward_progress="test_progress",reward_gift="test_gift"))
        self.calls=[]
    def tearDown(self):self.db.close()
    def payment(self,phone,ref="SALE",due=T-10):
        pos.save_sale(self.db,ref,phone,[{"sku":"TEST","qty":1}],[{"mode":"cash","amount":50000}],"owner",T-100)
        ops.schedule_bill(self.db,ref,due,"A private shop note","owner",T-20)
    def transport(self,cfg,tok,body):
        self.calls.append(body)
        return "wamid.TEST_1"
    def send(self,at=T,**kw):
        return wa.dispatch_one(self.db,self.cfg,SECRET,at,active=active,transport=self.transport,**kw)
    def opt(self,p,purpose="payment",allowed=True):
        ops.record_consent(self.db,p,purpose,allowed,"owner",T-100)
    def test_disabled_mode_purpose_and_optout(self):
        d=self.db;self.payment(P)
        self.opt(P,"service")
        self.assertIsNone(wa.dispatch_one(d,self.cfg,SECRET,T,transport=self.transport))
        self.assertIsNone(self.send(test=True))
        self.assertEqual(wa.review(d,self.cfg,T)["payment"],0)
        self.opt(P)
        wa.enqueue(d,self.cfg,T)
        self.assertEqual(wa.list_outbox(d)[0]["state"],"pending")
        self.opt(P,allowed=False)
        self.assertIsNone(self.send())
        self.assertFalse(self.calls)
        self.assertEqual(wa.list_outbox(d)[0]["state"],"skipped")
    def test_accepted_dedup_and_privacy(self):
        d=self.db;self.payment(P);self.opt(P)
        self.assertEqual(self.send(),"accepted")
        self.assertIsNone(self.send(T+100))
        self.assertEqual(len(self.calls),1)
        msg=self.calls[0]
        self.assertEqual(msg["to"],"91"+P)
        self.assertEqual(msg["template"]["name"],"test_bill")
        self.assertEqual(msg["template"]["components"][0]["parameters"],
            [{"type":"text","text":"SALE"},{"type":"text","text":"INR 2,000.00"}])
        self.assertNotIn("private shop note",str(msg))
        rows=wa.list_outbox(d)
        self.assertEqual(rows[0]["provider_id"],"wamid.TEST_1")
        self.assertIn("delivery not verified",rows[0]["status"])
        self.assertNotIn(SECRET,str(rows))
    def test_payment_settled_and_service_daily_recipient_limit(self):
        self.payment(P);self.opt(P)
        wa.enqueue(self.db,self.cfg,T)
        pos.pay_sale(self.db,"SALE","PAID",200000,"cash","owner",T)
        self.assertIsNone(self.send())
        for p in (P,Q):
            self.opt(p,"service")
            ops.record_service(self.db,"Never send this note",p,T-4,"owner",T-5)
        ops.record_service(self.db,"Other",P,T-3,"owner",T-4)
        self.assertEqual(self.send(T+50),"accepted")
        self.assertIsNone(self.send(T+51))
        self.assertEqual(self.send(T+100),"accepted")
        self.assertIsNone(self.send(T+200))
        self.assertEqual([p["to"] for p in self.calls],["91"+P,"91"+Q])
        self.assertFalse(any("Never" in str(x) for x in self.calls))
    def test_ambiguous_send_no_retry_and_abandoned_attempt(self):
        d=self.db;self.payment(P);self.opt(P)
        def fail(*_):
            self.calls.append({"mock_attempt":1})
            raise TimeoutError("This raw error must not enter the outbox")
        self.assertEqual(wa.dispatch_one(d,self.cfg,SECRET,T,active=active,transport=fail),"uncertain")
        self.assertIsNone(self.send(T+500))
        self.assertNotIn("raw error",str(wa.list_outbox(d)))
        self.assertEqual(len(self.calls),1)
        self.payment(Q,"SALE-Q");self.opt(Q)
        wa.enqueue(d,self.cfg,T)
        d.execute("UPDATE wa_outbox SET state='sending',attempt_at=? WHERE ref='SALE-Q'",(T,))
        self.assertIsNone(self.send(T+500))
        self.assertEqual(len(self.calls),1)
        self.assertEqual(wa.list_outbox(d)[0]["state"],"uncertain")
    def test_local_reward_success_marks_manual_queue(self):
        d=self.db
        store.join(d,"Fictional",P,"568943",True,T-2*wa.DAY)
        store.verified(d,P,"owner",T-2*wa.DAY+1)
        for when,ref in ((T-wa.DAY-3,"R1"),(T-2,"R2")):
            token=store.issue(d,P,ref,240000,"owner",True,when)
            store.claim(d,P,token,when)
        self.assertEqual(wa.review(d,self.cfg,T)["reward_progress"],1)
        self.assertEqual(self.send(),"accepted")
        self.assertEqual(d.execute("SELECT sent FROM followups").fetchone()[0],T)
        self.assertEqual([x["text"] for x in self.calls[0]["template"]["components"][0]["parameters"]],["2","6","4"])
    def test_http_builder_only_mocked(self):
        body={"messaging_product":"whatsapp","type":"template"}
        class Resp(io.BytesIO):
            pass
        with patch.object(wa,"build_opener") as build:
            build.return_value.open.return_value=Resp(b'{"messages":[{"id":"wamid.TEST_1"}]}')
            self.assertEqual(wa.cloud_send(self.cfg,SECRET,body),"wamid.TEST_1")
            args,kw=build.return_value.open.call_args
            req=args[0]
            self.assertEqual(req.get_method(),"POST")
            self.assertEqual(req.full_url,"https://graph.facebook.com/v27.0/99999000/messages")
            self.assertEqual(req.get_header("Authorization"),"Bearer "+SECRET)
            self.assertEqual(json.loads(req.data),body)
            self.assertEqual(kw["timeout"],12)
            build.return_value.open.side_effect=HTTPError(req.full_url,429,"secret error",None,None)
            with self.assertRaises(wa.Rejected):wa.cloud_send(self.cfg,SECRET,body)
if __name__=="__main__":unittest.main()
