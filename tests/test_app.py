"""The server's locks, and the real page in a hidden browser (that part needs `pip install playwright` and `playwright install chromium`)."""
import argparse
import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import server
from spark_orders import web

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


def start(test, lan=False, **alerts):
    tmp = tempfile.TemporaryDirectory()
    test.addCleanup(tmp.cleanup)
    app = server.build(None, tmp.name, **alerts)
    srv = web.start(app, argparse.Namespace(port=0, lan=lan, host_name=[]), tmp.name)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    test.addCleanup(srv.server_close)
    test.addCleanup(srv.shutdown)
    return app, srv.server_address[1]


class Locks(unittest.TestCase):
    def ask(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request(method, path, json.dumps(body) if body is not None else None, {k.replace("_", "-"): v for k, v in headers.items()})
        r = c.getresponse()
        return r.status, r.read()

    def test_locks(self):
        app, self.port = start(self)
        self.assertEqual(self.ask("GET", "/api/orders")[0], 200)
        self.assertEqual(self.ask("GET", "/api/orders", Host="evil.example")[0], 403)
        self.assertEqual(self.ask("GET", "/api/alerts", Host="evil.example")[0], 403)
        self.assertEqual(self.ask("POST", "/api/check", {})[0], 403)
        self.assertEqual(self.ask("POST", "/api/mark", {"key": "x", "what": "delivered"}, X_Spark="1")[0], 404)
        self.assertEqual(self.ask("POST", "/api/mark", {"key": [], "what": "drop"}, X_Spark="1")[0], 400)
        for p in ("/../server.py", "/%2e%2e/config.json", "/data/orders.db"):
            self.assertEqual(self.ask("GET", p)[0], 404)

    def test_busy_port(self):
        app, self.port = start(self)
        with self.assertRaisesRegex(SystemExit, "Can't use port %d .*--port 8333" % self.port):
            web.start(app, argparse.Namespace(port=self.port, lan=False, host_name=[]), "")
        with self.assertRaisesRegex(SystemExit, "Can't use port 99999 .*65535.*--port"):
            web.start(app, argparse.Namespace(port=99999, lan=False, host_name=[]), "")

    def test_key(self):
        app, self.port = start(self, lan=True)
        self.assertEqual(self.ask("GET", "/api/orders")[0], 401)
        self.assertEqual(self.ask("GET", "/api/alerts")[0], 401)
        self.assertEqual(self.ask("GET", "/api/orders", Cookie="key=" + app.key)[0], 200)


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(args=["--mute-audio"])

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, **kw):
        self.app, port = start(self)
        self.url = "http://localhost:%d" % port
        ctx = self.browser.new_context(**{"viewport": {"width": 1280, "height": 860}, **kw})
        self.addCleanup(ctx.close)
        page, self.bad, self.away = ctx.new_page(), [], []
        page.on("pageerror", lambda e: self.bad.append(str(e)))
        page.on("console", lambda m: self.bad.append(m.text) if m.type == "error" else None)
        page.on("request", lambda r: self.away.append(r.url) if r.url.startswith("http") and not r.url.startswith(self.url) else None)
        page.goto(self.url)
        page.wait_for_selector(".card")
        return page

    def test_desktop(self):
        p = self.open()
        self.assertIn("1 arriving today", p.inner_text("#sum"))
        self.assertEqual(p.locator(".card").count(), 7)
        self.assertIn("Arriving today", p.inner_text("#detail"))
        p.click("#check")
        p.wait_for_selector("text=A new email came in")
        self.assertIn("Nothing due today", p.inner_text("#sum"))
        p.click(".card >> nth=0")
        p.click("[data-do=delivered]")
        p.click("[data-tab=done]")
        self.assertEqual(p.locator(".card").count(), 5)
        p.click(".card >> nth=0")
        p.click("[data-do=hide]")
        p.wait_for_selector("text=Hidden")
        self.assertEqual(p.locator(".card").count(), 4)
        p.click("[data-tab=mail]")
        self.assertIn("Springfield Public Library", p.inner_text("#list"))
        p.click("[data-tab=alerts]")
        way = p.locator(".card", has_text="Desk Lamp").locator(".way")
        self.assertEqual(" ".join(way.inner_text().split()), "Ordered \u2192 On the way \u2192 Out for delivery \u2192 Delivered")
        self.assertEqual((self.bad, self.away), ([], []))

    def test_phone(self):
        p = self.open(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        self.assertFalse(p.is_visible("#detail"))
        p.click(".card >> nth=2")
        self.assertIn("Cedar & Pine Coffee", p.inner_text("#detail"))
        p.click("[data-do=close]")
        self.assertFalse(p.is_visible("#detail"))
        p.click("[data-tab=alerts]")
        p.wait_for_selector(".way")
        self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), 390)
        self.assertEqual((self.bad, self.away), ([], []))

    def test_words_in_a_mail_are_only_words(self):
        """HTML hidden in an email's text must show as text and never run."""
        from spark_orders import demo, mailbox
        p = self.open()
        evil = '<img src=x onerror=alert(1)>'
        mailbox.store(self.app.orders.book, [mailbox.read(demo.shop(demo.NOW(), evil, "evil.example", "shipped", "E1000", [(evil + " Lamp", evil, 1, "$1.00")]))])
        p.reload()
        p.wait_for_selector("text=onerror")
        p.click("text=onerror >> nth=0")
        self.assertEqual(p.locator("img").count(), 0)
        self.assertEqual((self.bad, self.away), ([], []))


if __name__ == "__main__":
    unittest.main()
