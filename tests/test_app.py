"""The server's locks, and the real page in a hidden browser (that part needs `pip install playwright` and `playwright install chromium`)."""
import argparse
import http.client
import json
import sys
import tempfile
import threading
import time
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


def until(p, js, arg=None):
    """Waits for something on the page. Playwright's own wait_for_function uses eval, which the page's security rules forbid."""
    end = time.time() + 15
    while not p.evaluate(js, arg):
        assert time.time() < end, "still waiting for " + js
        p.wait_for_timeout(50)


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


# every font size times n, then: what sticks out of the window or out of its own box, and which neighbors overlap
BIG = """n => { const all = [...document.querySelectorAll('body *')].filter(e => !e.closest('script, svg, #toast'));
  for (const [e, px] of all.map(e => [e, parseFloat(getComputedStyle(e).fontSize)])) e.style.fontSize = px * n + 'px';
  const r = e => e.getBoundingClientRect(), on = all.filter(e => r(e).width && r(e).height && !e.closest('[inert]')), bad = [];
  for (const e of on) if (r(e).right > innerWidth + 1 || r(e).left < -1) bad.push(['off the side', e.outerHTML.slice(0, 90)]);
  for (const e of on) if (e.matches('button, .pill, .t, .s, .box, .line, .n, h1, h2, h3') && (e.scrollWidth > e.clientWidth + 1 || e.scrollHeight > e.clientHeight + 3) && getComputedStyle(e).display !== 'inline') bad.push(['cut', e.outerHTML.slice(0, 90)]);
  for (const c of document.querySelectorAll('.card, header, .ev, .line, .digest .row')) { const k = [...c.children].filter(e => r(e).width);
    k.forEach((a, i) => k.slice(i + 1).forEach(b => { const x = r(a), y = r(b); if (Math.min(x.right, y.right) - Math.max(x.left, y.left) > 1 && Math.min(x.bottom, y.bottom) - Math.max(x.top, y.top) > 1) bad.push(['overlap', a.outerHTML.slice(0, 60)]); })); }
  for (const e of all) e.style.fontSize = ''; return bad.slice(0, 6); }"""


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
        p.wait_for_selector("#toast:has-text('Desk Lamp + 1 more: delivered')")
        self.assertIn("1 arrived today", p.inner_text("#sum"))
        self.assertIn("Delivered", p.locator("#list .day.today .card", has_text="Desk Lamp").inner_text())
        p.click(".card >> nth=1")
        p.click("[data-do=delivered]")
        p.click("[data-tab=done]")
        self.assertEqual(p.locator(".card").count(), 5)
        p.click(".card >> nth=0")
        p.click("[data-do=hide]")
        p.wait_for_selector("text=Hidden")
        self.assertEqual(p.locator(".card").count(), 4)
        p.click("[data-tab=mail]")
        self.assertIn("Public Library", p.inner_text("#list"))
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
        self.assertIn("Post office report from", p.inner_text("#list") if p.click("[data-tab=mail]") is None else "")
        self.assertEqual((self.bad, self.away), ([], []))

    def test_keyboard(self):
        """An order that opens takes the keyboard along, and gives it back to the same line. The list written anew in between doesn't lose it."""
        for size in ({"width": 390, "height": 844}, {"width": 1280, "height": 860}):
            p = self.open(viewport=size)
            at = lambda: p.evaluate("[document.activeElement.id || document.activeElement.className, document.activeElement.dataset.key ?? '']")                     # noqa: E731
            p.focus("#list .card >> nth=3")
            key = at()[1]
            p.keyboard.press("Enter")
            until(p, "document.activeElement.id === 'detail'")
            for _ in range(30 if size["width"] < 800 else 1):                       # on a phone the keyboard can't leave the open order
                p.keyboard.press("Tab")
                self.assertTrue(p.evaluate("document.activeElement === document.body || !!document.activeElement.closest('#detail')"))
            p.keyboard.press("Escape")
            until(p, "document.querySelector('#detail').hidden")
            self.assertEqual(at()[1], key)
            self.app.orders.check(None)
            p.evaluate("load()") if p.evaluate("typeof load === 'function'") else p.evaluate("dispatchEvent(new PopStateEvent('popstate'))")
            self.assertEqual(at()[1], key)
            self.assertEqual(self.bad, [])

    def test_big_text(self):
        """Text at 200%: nothing runs off the side or over its neighbor, on the smallest common phone width too."""
        for width in (320, 390, 1280):
            p = self.open(viewport={"width": width, "height": 844})
            for tab in ("coming", "done", "mail", "alerts"):
                p.click("[data-tab=%s]" % tab)
                for opened in (False, True) if tab == "coming" else (False,):
                    if opened:
                        p.click(".card >> nth=2")
                    for zoom in (1, 2):
                        self.assertEqual(p.evaluate(BIG, zoom), [], (width, tab, opened, zoom))
                    if opened:
                        p.click("[data-do=close]")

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
