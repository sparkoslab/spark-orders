import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from spark_orders import demo, mailbox
from spark_orders.store import Book, forward
from amazon_mail import amazon

NOW = datetime(2026, 3, 11, 13, 0)
LAMP = [(1, "Desk Lamp")]
A = "111-0000001-0000001"
UPS = "1ZDEMO000000000001"


def book(*mails):
    b = Book(":memory:")
    mailbox.store(b, [mailbox.read(m) for m in mails])
    return b


def ago(d, h=0):
    return NOW - timedelta(days=d, hours=h)


class Store(unittest.TestCase):
    def view(self, b, at=NOW):
        return b.view(at.timestamp())["orders"]

    def test_only_forward(self):
        self.assertEqual(forward("delivered", "shipped"), "delivered")
        self.assertEqual(forward("shipped", "confirmed"), "shipped")
        self.assertEqual(forward("shipped", "delayed"), "delayed")
        self.assertEqual(forward("delayed", "shipped"), "delayed")
        self.assertEqual(forward("delayed", "out_for_delivery"), "out_for_delivery")

    def test_amazon_life(self):
        mails = [amazon(ago(3), "ordered", A, LAMP, "Arriving Wednesday", total="$20.00"), amazon(ago(1), "shipped", A, LAMP, "Arriving tomorrow", "B1")]
        o, = self.view(book(*mails))
        self.assertEqual((o["status"], o["eta"], o["total"], len(o["boxes"])), ("shipped", "2026-03-11", "$20.00", 1))
        o, = self.view(book(*mails, amazon(ago(0), "delivered", A, LAMP, "Delivered today", "B1")))
        self.assertEqual((o["status"], [e["status"] for e in o["events"]]), ("delivered", ["confirmed", "shipped", "delivered"]))

    def test_two_boxes(self):
        two = [(1, "Desk Lamp"), (1, "Rug")]
        b = book(amazon(ago(3), "ordered", A, two, "Arriving Friday"), amazon(ago(2), "shipped", A, LAMP, "Arriving tomorrow", "B1"),
                 amazon(ago(1), "delivered", A, LAMP, "Delivered", "B1"), amazon(ago(0), "shipped", A, [(1, "Rug")], "Arriving Friday", "B2"))
        o, = self.view(b)
        self.assertEqual((o["status"], o["eta"], sorted(x["status"] for x in o["boxes"])), ("shipped", "2026-03-13", ["delivered", "shipped"]))

    def test_carrier_mail_finds_its_order(self):
        items = [("Coffee", "2 lb", 1, "$24.00")]
        shop = [demo.shop(ago(3), "Cedar", "cedar.example", "confirmed", "C100", items), demo.shop(ago(2), "Cedar", "cedar.example", "shipped", "C100", items, "", ("UPS", UPS))]
        ups = demo.mail(ago(0), '"UPS" <x@ups.com>', "Your package was delivered", ["Tracking Number: " + UPS])
        o, = self.view(book(*shop, ups))
        self.assertEqual((o["store"], o["status"]), ("Cedar", "delivered"))
        self.assertEqual([e["status"] for e in o["events"]], ["confirmed", "shipped", "delivered"])      # one email, one line
        o, = self.view(book(ups))                                          # nothing known about it: a package on its own
        self.assertEqual((o["order_id"], o["status"], o["boxes"][0]["carrier"]), ("", "delivered", "UPS"))

    def test_same_mail_twice_and_any_order(self):
        there, _ = demo.inbox(NOW)
        plain = self.view(book(*there))
        self.assertEqual(plain, self.view(book(*reversed(there), *there)))

    def test_silence(self):
        b = book(amazon(ago(0), "out", A, LAMP, "Arriving today", "B1"), demo.shop(ago(0), "Cedar", "cedar.example", "confirmed", "C100", []))
        later = {o["store"]: (o["status"], o["eta"]) for o in self.view(b, NOW + timedelta(days=20))}
        self.assertEqual(later, {"Amazon": ("probably_delivered", ""), "Cedar": ("quiet", "")})

    def test_mark(self):
        b = book(demo.shop(ago(1), "Cedar", "cedar.example", "shipped", "C100", [], "", ("UPS", UPS)))
        key = self.view(b)[0]["key"]
        self.assertTrue(b.mark(key, "delivered"))
        self.assertEqual(self.view(b)[0]["status"], "delivered")
        self.assertTrue(b.mark(key, "hide"))
        self.assertEqual(self.view(b), [])
        self.assertFalse(b.mark("nope", "delivered"))

    def test_file_is_private_and_lasts(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "data" / "orders.db"
            b = Book(f)
            mailbox.store(b, [mailbox.read(amazon(ago(1), "shipped", A, LAMP, "Arriving tomorrow", "B1"))])
            if os.name != "nt":                                      # Windows has no such bits: a file gets the rights of its folder
                self.assertEqual(f.stat().st_mode & 0o777, 0o600)
            b.close()
            b = Book(f)
            self.assertEqual(len(self.view(b)), 1)
            b.close()


class Demo(unittest.TestCase):
    def test_any_hour(self):
        """The demo has to look right whenever someone starts it."""
        for hour in range(24):
            now = NOW.replace(hour=hour, minute=7)
            there, later = demo.inbox(now)
            b = book(*there)
            v = {o["store"] + o["order_id"][-1:]: o for o in self.orders(b, now)}
            self.assertEqual(len(v), 10)
            self.assertEqual((v["Lampwick & Kettle1"]["status"], v["Lampwick & Kettle1"]["eta"]), ("out_for_delivery", "2026-03-11"), hour)
            self.assertEqual(v["Lampwick & Kettle1"]["window"], "by 8 PM" if hour < 19 else "by 10 PM" if hour < 21 else "", hour)
            self.assertEqual((v["Lampwick & Kettle6"]["status"], v["Lampwick & Kettle6"]["eta"]), ("shipped", "2026-03-12"), hour)
            self.assertEqual((v["Cedar & Pine Coffee1"]["eta"], v["Cedar & Pine Coffee1"]["window"]), ("2026-03-12", "2:15 PM \u2013 6:15 PM"), hour)
            self.assertEqual((v["Hushwood Audio8"]["status"], v["Hushwood Audio8"]["eta"]), ("delayed", "2026-03-13"), hour)
            for make in later:
                mailbox.store(b, [mailbox.read(make(now))])
            v = {o["store"] + o["order_id"][-1:]: o["status"] for o in self.orders(b, now)}
            self.assertEqual((v["Lampwick & Kettle1"], v["Juniper Garden Supply0"], v["Hushwood Audio8"]), ("delivered", "shipped", "out_for_delivery"))

    def orders(self, b, now):
        return b.view(now.timestamp())["orders"]


if __name__ == "__main__":
    unittest.main()
