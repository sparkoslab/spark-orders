"""Alerts: which emails are news, that nothing is told twice, and that they only go to a program of yours or an address at home."""
import http.client
import http.server
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

socket.getfqdn = lambda name="": name                       # Python's web server asks the network for this computer's name first, 35 seconds on GitHub's Macs

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import server
from spark_orders import alerts, demo, mailbox
from spark_orders.store import Book
from test_app import start
from amazon_mail import amazon

A, UPS, UPS2 = "111-0000001-0000001", "1ZDEMO000000000001", "1ZDEMO000000000002"
LAMP, COFFEE = [(1, "Desk Lamp")], [("Coffee", "2 lb", 1, "$24.00")]


def ago(h):
    return datetime.now() - timedelta(hours=h)


def cedar(h, status, *ship, oid="C100"):
    return demo.shop(ago(h), "Cedar", "cedar.example", status, oid, COFFEE, "", ship)


def ups(h, subject, number=UPS):
    return demo.mail(ago(h), '"UPS" <x@ups.com>', subject, ["Tracking Number: " + number])


def feed(book, *mails):
    """One by one, like they arrive."""
    for m in mails:
        mailbox.store(book, [mailbox.read(m)])


def moves(book):
    return [(a["from"], a["to"]) for a in reversed(book.alerts(99))]


class Hook(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        self.server.got.append((self.path, self.headers["Content-Type"], json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
        self.send_response(self.server.answer)
        self.send_header("Location", "http://example.com/")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *a):
        pass


def receiver(test, answer=200):
    s = http.server.HTTPServer(("127.0.0.1", 0), Hook)
    s.got, s.answer, s.url = [], answer, "http://localhost:%d/api/webhook/orders?x=1" % s.server_address[1]
    threading.Thread(target=s.serve_forever, daemon=True).start()
    test.addCleanup(s.server_close)
    test.addCleanup(s.shutdown)
    return s


class Detect(unittest.TestCase):
    def setUp(self):
        self.book = Book(":memory:")
        self.addCleanup(self.book.close)

    def test_whole_way(self):
        feed(self.book, amazon(ago(9), "ordered", A, LAMP, "Arriving today"), amazon(ago(7), "shipped", A, LAMP, "Arriving today", "B1"),
             amazon(ago(4), "out", A, LAMP, "Arriving today by 8 PM", "B1"), amazon(ago(1), "delivered", A, LAMP, "Delivered today", "B1"))
        self.assertEqual(moves(self.book), [("", "confirmed"), ("confirmed", "shipped"), ("shipped", "out_for_delivery"), ("out_for_delivery", "delivered")])
        last = self.book.alerts(1)[0]
        self.assertEqual(last["path"], ["confirmed", "shipped", "out_for_delivery", "delivered"])
        self.assertEqual(alerts.sentence(last), "Delivered: Desk Lamp (Amazon)")

    def test_same_mail_twice(self):
        m = cedar(3, "shipped", "UPS", UPS)
        feed(self.book, m, m)
        self.assertEqual(moves(self.book), [("", "shipped")])

    def test_shop_and_carrier_say_the_same(self):
        feed(self.book, cedar(9, "confirmed"), cedar(8, "shipped", "UPS", UPS), ups(7, "Your package is on the way"), ups(2, "Your package was delivered"), cedar(1, "delivered", "UPS", UPS))
        self.assertEqual(moves(self.book), [("", "confirmed"), ("confirmed", "shipped"), ("shipped", "delivered")])

    def test_carrier_writes_first(self):
        feed(self.book, ups(5, "Your package is on the way"), cedar(4, "shipped", "UPS", UPS), ups(1, "Your package was delivered"))
        self.assertEqual(moves(self.book), [("", "shipped"), ("shipped", "delivered")])
        self.assertEqual({a["key"] for a in self.book.alerts(99)}, {"cedar:C100"}, "the early alert moved to its order")

    def test_late_mail_is_not_news(self):
        feed(self.book, ups(1, "Your package was delivered"), ups(5, "Your package is on the way"))
        self.assertEqual(moves(self.book), [("", "delivered")])

    def test_delay_and_cancel(self):
        feed(self.book, cedar(9, "shipped", "UPS", UPS), ups(5, "Your package is delayed"), ups(4, "Your package is on the way"), ups(1, "Your package is out for delivery"))
        self.assertEqual(moves(self.book), [("", "shipped"), ("shipped", "delayed"), ("delayed", "out_for_delivery")])
        feed(self.book, cedar(3, "confirmed", oid="C200"), cedar(2, "cancelled", oid="C200"))
        self.assertIn(("confirmed", "cancelled"), moves(self.book))

    def test_every_box_counts(self):
        feed(self.book, cedar(9, "shipped", "UPS", UPS), cedar(8, "shipped", "UPS", UPS2), ups(3, "Your package was delivered"), ups(1, "Your package was delivered", UPS2))
        self.assertEqual([alerts.sentence(a) for a in reversed(self.book.alerts(99))],
                         ["On the way: Coffee (Cedar)", "On the way: Coffee (Cedar), 2 of 2 boxes", "Delivered: Coffee (Cedar), 1 of 2 boxes", "Delivered: Coffee (Cedar), 2 of 2 boxes"])

    def test_your_own_click_is_not_news(self):
        feed(self.book, cedar(3, "shipped", "UPS", UPS))
        self.book.mark("cedar:C100", "delivered")
        feed(self.book, ups(1, "Your package was delivered"))
        self.assertEqual(moves(self.book), [("", "shipped")])

    def test_hidden_order_is_silent(self):
        feed(self.book, cedar(3, "shipped", "UPS", UPS))
        self.book.mark("cedar:C100", "hide")
        feed(self.book, ups(1, "Your package was delivered"))
        self.assertEqual(self.book.alerts(99), [])

    def test_sentence_is_one_safe_line(self):
        feed(self.book, demo.shop(ago(1), "--rf $(id)", "x.example", "shipped", "X1000", [("`id`\t; \x07 Lamp", "", 1, "$1.00")]))
        s = alerts.sentence(self.book.alerts(1)[0])
        self.assertTrue(s.startswith("On the way: "), s)
        self.assertTrue(s.isprintable(), s)


class Send(unittest.TestCase):
    def setUp(self):
        self.book = Book(":memory:")
        self.addCleanup(self.book.close)

    def recorder(self, d, code=0):
        f = Path(d) / "tell me.py"
        f.write_text("import json, sys\nopen(%r, 'a').write(json.dumps([sys.argv[1:], json.load(sys.stdin)]) + '\\n')\nsys.exit(%d)\n" % (str(Path(d) / "out"), code))
        return '"%s" "%s" --title Orders' % (sys.executable, f)

    def read(self, d):
        f = Path(d) / "out"
        return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []

    def test_command(self):
        with tempfile.TemporaryDirectory() as d:
            n = alerts.Notifier(self.book, self.recorder(d))
            evil = '$(touch "%s/pwned"); `touch %s/pwned` Lamp' % (d, d)
            feed(self.book, demo.shop(ago(1), "Cedar", "cedar.example", "shipped", "C100", [(evil, "", 1, "$1.00")]))
            self.assertEqual((n.flush(), n.flush()), (1, 0), "told once")
            (argv, body), = self.read(d)
            self.assertEqual(argv, ["--title", "Orders", body["text"]])
            self.assertIn("$(touch", body["text"])
            self.assertEqual((body["from"], body["to"], body["store"], body["order_id"]), ("", "shipped", "Cedar", "C100"))
            self.assertFalse((Path(d) / "pwned").exists(), "words from an email never run")

    def test_webhook(self):
        hook = receiver(self)
        n = alerts.Notifier(self.book, None, hook.url)
        feed(self.book, cedar(9, "confirmed"), cedar(8, "shipped", "UPS", UPS), ups(3, "Your package is out for delivery"), ups(1, "Your package was delivered"))
        with mock.patch.dict(os.environ, {"http_proxy": "http://127.0.0.1:1", "HTTP_PROXY": "http://127.0.0.1:1"}):
            self.assertEqual((n.flush(), n.flush()), (3, 0), "a new order is in the feed only; the three moves are sent once")
        self.assertEqual([(p, t) for p, t, _ in hook.got], [("/api/webhook/orders?x=1", "application/json")] * 3)
        self.assertEqual([b["to"] for _, _, b in hook.got], ["shipped", "out_for_delivery", "delivered"])
        self.assertNotIn(UPS, json.dumps(hook.got), "tracking numbers stay in the app")

    def test_down_then_back(self):
        """One hook fails, the other still hears it once; the failed one gets it at the next check, also after a restart."""
        with tempfile.TemporaryDirectory() as d:
            hook, db = receiver(self, 500), Path(d) / "orders.db"
            book = Book(db)
            n = alerts.Notifier(book, self.recorder(d), hook.url)
            feed(book, cedar(2, "shipped", "UPS", UPS), ups(1, "Your package was delivered"))
            self.assertEqual(n.flush(), 2)
            self.assertEqual(len(hook.got), 1, "a hook that fails is not hammered")
            self.assertIn("500", n.state()["error"])
            self.assertNotIn("webhook/orders", n.state()["error"], "the address can be a secret")
            book.close()
            hook.answer, book = 204, Book(db)
            n = alerts.Notifier(book, self.recorder(d), hook.url)
            self.assertEqual((n.flush(), n.flush(), n.state()["error"]), (2, 0, ""))
            self.assertEqual([b["to"] for _, _, b in hook.got], ["shipped", "shipped", "delivered"])
            self.assertEqual(len(self.read(d)), 2)
            book.close()

    def test_old_news_is_not_sent(self):
        hook = receiver(self)
        n = alerts.Notifier(self.book, None, hook.url)
        feed(self.book, cedar(30, "shipped", "UPS", UPS))
        self.assertEqual((n.flush(), hook.got, len(self.book.waiting()), len(self.book.alerts(9))), (0, [], 0, 1))

    def test_command_problems(self):
        for bad in ("no-such-program-here", '"unclosed', 7):
            with self.assertRaises(alerts.AlertError):
                alerts.Notifier(self.book, bad)
        with tempfile.TemporaryDirectory() as d:
            n = alerts.Notifier(self.book, self.recorder(d, 3))
            feed(self.book, cedar(1, "shipped"))
            self.assertEqual((n.flush(), n.state()["error"]), (0, "the alert command ended with code 3"))
        n = alerts.Notifier(self.book, [sys.executable, "-c", "import time; time.sleep(20)"])
        t = time.time()
        with mock.patch.object(alerts, "CMD_SECONDS", .3):
            n.flush()
        self.assertLess(time.time() - t, 5)
        self.assertIn("longer", n.state()["error"])


class HomeOnly(unittest.TestCase):
    def test_addresses(self):
        for a in ("127.0.0.1", "::1", "192.168.1.50", "169.254.3.4", "fd00::5", "fe80::1%en0", "::ffff:127.0.0.1"):
            self.assertTrue(alerts.at_home(a), a)
        for a in ("8.8.8.8", "172.32.0.1", "192.169.0.1", "2606:4700::1111", "::ffff:8.8.8.8", "2001::1"):
            self.assertFalse(alerts.at_home(a), a)

    def test_refused_at_startup(self):
        for url in ("http://8.8.8.8/x", "https://[2606:4700::1111]/x", "ftp://localhost/x", "localhost:80", "http://me:pw@localhost/", "http://", 5):
            with self.assertRaises(alerts.AlertError, msg=url):
                alerts.Webhook(url)
        with self.assertRaises(SystemExit):
            server.build(None, force_demo=True, notify_webhook="http://8.8.8.8/x")

    def test_a_name_that_moves_outside(self):
        """Home at startup, on the internet later: checked at every send, before anything is connected."""
        w = alerts.Webhook("http://localhost:9/x")
        out = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 9))]
        for answer in (out, [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 9))] + out):
            with mock.patch.object(socket, "getaddrinfo", return_value=answer), mock.patch.object(socket, "create_connection") as c:
                with self.assertRaises(alerts.AlertError):
                    w.send({"text": "x"})
                c.assert_not_called()

    def test_redirects_are_not_followed(self):
        hook = receiver(self, 302)
        with self.assertRaises(alerts.AlertError) as e:
            alerts.Webhook(hook.url).send({"text": "x"})
        self.assertIn("302", str(e.exception))
        self.assertEqual(len(hook.got), 1)


class Wiring(unittest.TestCase):
    def test_first_mailbox_read_is_history(self):
        """The first read brings weeks of old mail: all in the feed, none sent. Mail after that is sent."""
        hook, book = receiver(self), Book(":memory:")
        self.addCleanup(book.close)
        n = alerts.Notifier(book, None, hook.url)
        c = {"mailboxes": [{"server": "imap.home.example", "user": "you@home.example", "password": "x"}]}
        w = mailbox.Watcher(book, c, n.flush)
        batches = [[cedar(3, "confirmed"), cedar(2, "shipped", "UPS", UPS)], [ups(1, "Your package was delivered")], []]
        w.boxes[0].fetch = lambda: ([mailbox.read(m) for m in batches.pop(0)], {"era": 1, "uid": 5})
        w.check()
        self.assertEqual((len(book.alerts(99)), hook.got), (2, []))
        w.check()
        w.check()
        self.assertEqual([b["text"] for _, _, b in hook.got], ["Delivered: Coffee (Cedar)"])

    def test_imported_folder_is_history(self):
        with tempfile.TemporaryDirectory() as d:
            book = Book(":memory:")
            self.addCleanup(book.close)
            book.hooks = ("webhook",)
            (Path(d) / "a.eml").write_bytes(cedar(1, "shipped"))
            mailbox.import_folder(book, d)
            self.assertEqual((len(book.alerts(9)), book.waiting()), (1, []))

    def test_config_and_demo(self):
        hook = receiver(self)
        c = {"mailboxes": [{"server": "imap.home.example", "user": "you@home.example", "password": "x"}], "notify_webhook": hook.url}
        with tempfile.TemporaryDirectory() as d:
            app = server.build(c, d)
            self.assertTrue(app.orders.notifier.state()["webhook"])
            app.orders.book.close()
            app = server.build(c, d, force_demo=True)
            self.assertFalse(app.orders.notifier.state()["webhook"], "made-up orders never reach your real webhook")
            app.orders.book.close()

    def test_feed_over_http(self):
        hook = receiver(self)
        app, port = start(self, notify_webhook=hook.url)

        def ask(path, **kw):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            c.request(kw.pop("method", "GET"), path, **kw)
            r = c.getresponse()
            return r.status, json.loads(r.read())
        code, f = ask("/api/alerts")
        self.assertEqual((code, len(f["alerts"]), f["hooks"]), (200, 21, {"command": False, "webhook": True, "error": ""}))
        self.assertEqual(hook.got, [], "the orders already there are not news")
        ask("/api/check", method="POST", body="{}", headers={"X-Spark": "1"})
        a = ask("/api/alerts?limit=1")[1]["alerts"]
        self.assertEqual([(x["title"], x["path"]) for x in a], [("Desk Lamp + 1 more", ["confirmed", "shipped", "out_for_delivery", "delivered"])])
        end = time.time() + 10
        while not hook.got and time.time() < end:
            time.sleep(.02)
        self.assertEqual([b["text"] for _, _, b in hook.got], ["Delivered: Desk Lamp + 1 more (Lampwick & Kettle)"])
        for bad in ("0", "-1", "x"):
            self.assertEqual(ask("/api/alerts?limit=" + bad)[0], 400)
        self.assertNotIn("webhook/orders", json.dumps(ask("/api/alerts")[1]))


if __name__ == "__main__":
    unittest.main()
