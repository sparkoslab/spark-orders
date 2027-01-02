import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from spark_orders import demo, parsers
from amazon_mail import amazon

WHEN = datetime(2026, 3, 11, 9, 30)      # a Wednesday
T = WHEN.timestamp()


def read(sender, subject, lines, **kw):
    return parsers.parse(demo.mail(WHEN, sender, subject, lines, **kw))


class Dates(unittest.TestCase):
    def test_words(self):
        for text, want in {
            "Arriving today by 8 PM": ("2026-03-11", "by 8 PM"),
            "Arriving tomorrow": ("2026-03-12", ""),
            "Now arriving Saturday": ("2026-03-14", ""),
            "Estimated delivery date: Monday, March 16": ("2026-03-16", ""),
            "Scheduled delivery: 03/13/2026\n2:15 PM - 6:15 PM": ("2026-03-13", "2:15 PM \u2013 6:15 PM"),
            "Scheduled for delivery tomorrow\nScheduled delivery: March 12\n1:00 PM - 5:00 PM": ("2026-03-12", "1:00 PM \u2013 5:00 PM"),
            "Expected delivery on Friday, March 13 between 9 a.m. and 1 p.m.": ("2026-03-13", "9 AM \u2013 1 PM"),
            "Our spring sale ends Friday": ("", ""),
            "Estimated delivery: February 30": ("", ""),
        }.items():
            self.assertEqual(parsers.eta_from(text, T), want, text)

    def test_new_year(self):
        self.assertEqual(parsers.eta_from("Arriving January 3", datetime(2026, 12, 30).timestamp())[0], "2027-01-03")


class Tracking(unittest.TestCase):
    def one(self, text):
        return [(t["carrier"], t["number"]) for t in parsers.find_tracking(text)]

    def test_shapes(self):
        self.assertEqual(self.one("Tracking: 1ZDEMO000000000001"), [("UPS", "1ZDEMO000000000001")])
        self.assertEqual(self.one("9400 1000 0000 0000 0000 11"), [("USPS", "9400100000000000000011")])
        self.assertEqual(self.one("420000009400100000000000000011"), [("USPS", "9400100000000000000011")])
        self.assertEqual(self.one("FedEx tracking number: 0000 0000 1234"), [("FedEx", "000000001234")])
        self.assertEqual(self.one("Call 555-0100 about order 100200300"), [])

    def test_links(self):
        self.assertIn("1Z", parsers.track_url("UPS", "1ZDEMO000000000001"))
        self.assertEqual(parsers.track_url("Pony Express", "1"), "")


class Mails(unittest.TestCase):
    def test_shop(self):
        f = read('"Cedar & Pine Coffee" <orders@cedarpine.example>', "Order #CP2041 confirmed", ["Order #CP2041", "Harvest Blend \u00d7 2", "2 lb", "$24.00", "Total", "$48.00"],
                 link=("https://cedarpine.example/o/1", "View your order"))
        self.assertEqual((f["store"], f["order_id"], f["status"], f["total"], f["order_url"]), ("Cedar & Pine Coffee", "CP2041", "confirmed", "$48.00", "https://cedarpine.example/o/1"))
        self.assertEqual(f["items"], [{"name": "Harvest Blend", "qty": 2, "variant": "2 lb", "price": "$24.00"}])

    def test_a_link_to_somewhere_else_is_dropped(self):
        f = read('"Cedar" <orders@cedarpine.example>', "Order #CP2041 confirmed", ["Order #CP2041"], link=("https://cedarpine.evil.example.net/x", "View your order"))
        self.assertEqual(f["order_url"], "")

    def test_amazon(self):
        f = parsers.parse(amazon(WHEN, "shipped", "111-0000001-0000001", [(1, "Desk Lamp"), (2, "USB-C Cable")], "Arriving tomorrow", "BOX1"))
        b = f["blocks"][0]
        self.assertEqual((f["status"], b["order_id"], b["box"], b["eta"]), ("shipped", "111-0000001-0000001", "BOX1", "2026-03-12"))
        self.assertEqual(b["items"], [{"name": "Desk Lamp", "qty": 1}, {"name": "USB-C Cable", "qty": 2}])

    def test_ebay(self):
        f = read('"eBay" <ebay@ebay.com>', "Shipped: Film Camera", ["On its way", "Order number: 10-00000-00001", "USPS tracking number: 9400100000000000000011"])
        self.assertEqual((f["store"], f["order_id"], f["status"], f["items"][0]["name"], f["tracking"][0]["carrier"]), ("eBay", "10-00000-00001", "shipped", "Film Camera", "USPS"))

    def test_carriers(self):
        for sender, name, number in (("a@ups.com", "UPS", "1ZDEMO000000000001"), ("a@usps.com", "USPS", "9400100000000000000011"), ("a@fedex.com", "FedEx", "000000001234")):
            f = read('"%s" <%s>' % (name, sender), "Your package is out for delivery", ["%s tracking number: %s" % (name, number), "From: BLUE HERON"])
            self.assertEqual((f["kind"], f["carrier"], f["status"], f["tracking"][0]["number"], f["shipper"]), ("carrier", name, "out_for_delivery", number, "BLUE HERON"))

    def test_not_orders(self):
        for subject in ("20% off your next order", "How did we do? Rate your order #1234", "You left something in your cart", "Lunch on Friday?", "Re: order #1234 shipped"):
            self.assertIsNone(read('"Shop" <hi@shop.example>', subject, ["Order #1234", "Total", "$10.00"]), subject)

    def test_broken_mail(self):
        for raw in (b"", b"\xff\xfe\x00", b"From: x\nSubject: order #1234 shipped\n\n", b"From: a@shop.example\nSubject: Order #1234 shipped\nContent-Type: text/html; charset=nope\n\n\xff<b>"):
            parsers.parse(raw)


if __name__ == "__main__":
    unittest.main()
