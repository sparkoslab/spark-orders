"""The browser demo: it builds from today's files, and its JavaScript gives the same answers as the real demo server, question for question.

The real server runs as it is, over HTTP. Only the clock is ours, so both sides are asked at the same moment. Needs Node; the page tests need Playwright."""
import argparse
import functools
import http.client
import http.server
import json
import os
import random
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

socket.getfqdn = lambda name="": name                       # Python's web server asks the network for this computer's name first, 35 seconds on GitHub's Macs

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tools/web_demo"), str(ROOT / "tests")]
import build
import server
from spark_orders import demo, store, web
from test_app import BIG

try:
    from playwright.sync_api import Error, sync_playwright
except ImportError:
    sync_playwright = None

NODE = shutil.which("node")
RUN = """
const fs = require("fs"), vm = require("vm"), [, app, asks, out] = process.argv, src = fs.readFileSync(app, "utf8"), all = [];
(async () => {
  for (const {begin, list} of JSON.parse(fs.readFileSync(asks))) {
    let now = begin; const got = [];
    class Clock extends Date { constructor(...a) { a.length ? super(...a) : super(now * 1000); } static now() { return now * 1000; } }
    const box = {Date: Clock, URLSearchParams};
    vm.runInNewContext(src.slice(0, src.indexOf("const $ = s =>")) + "\\nthis.DEMO = DEMO;", box);
    for (const [at, path, body] of list) { now = at; const r = await box.DEMO.ask(path, body); got.push([r.status, await r.json()]); }
    all.push(got);
  }
  fs.writeFileSync(out, JSON.stringify(all));
})();
"""
ORDERS, ALERTS, CHECK, MARK = "api/orders", "api/alerts", "api/check", "api/mark"
KEYS = ["lampwickkettle:LK-20481", "lampwickkettle:LK-20496", "lampwickkettle:LK-20377", "cedarpinecoffee:CP2041", "secondhandshutter:SS-7730", "hushwoodaudio:HA-3318", "junipergardensupply:JG-5520",
        "inkwellotterbooks:OB-3087", "mudpuddletrailshoes:MT-7719", "trk:KWDEMO00000018"]
ODD_KEYS = ["", "nope", "trk:KWDEMO00000011", "trk:KWDEMO00000019", "eta:lampwickkettle:LK-20481", "LK-20481", "constructor", "__proto__", "toString", "\u0000", "\U0001f4e6", "x" * 3000, None, 7, 1.5, True, [], ["trk:KWDEMO00000018"], {}]
ODD_MARKS = [{}, {"what": "hide"}, {"key": KEYS[0]}, {"what": "drop", "key": KEYS[0]}, {"what": "Hide", "key": KEYS[0]}, {"what": None, "key": KEYS[0]}, {"what": ["hide"], "key": KEYS[0]}, {"what": "", "key": KEYS[0]}, {"what": "toString", "key": KEYS[0]}]
ODD_PATHS = ["api/alerts?limit=" + x for x in ("1", "3", "0", "-1", "999999", "", "x", "1.5", "1e3", "+4", "%204%20", "1_0", "1__0", "_1", "0x5", "%00", "%ff", "4;5", "NaN", "Infinity", "9" * 40)] + [
    "api/alerts?", "api/alerts?limit", "api/alerts?limit=2&limit=5", "api/alerts?limit=&limit=2", "api/alerts?LIMIT=2", "api/alerts?x=1&limit=2", "api/%61lerts?limit=2", "api/orders?x=1", "api/orders/", "api/Orders", "api//orders", "api/order", "api", "api/",
    "api/check", "api/mark", "api/check?x", "api/%zz", "api/orders%00", "config.json", "../config.json", "data/orders.db", "constructor", "x" * 300]
ZONES = ["America/Los_Angeles", "UTC", "Asia/Kolkata", "Australia/Lord_Howe", "America/St_Johns"]


def tales(seed, many=26, long=80):
    """Where each story begins, and [moment, question, what is sent along]. Times are in eighths of a second, which both languages write the same way."""
    rnd, out = random.Random(seed), []
    spring, autumn = datetime(2027, 3, 14, 9, 50).timestamp(), datetime(2027, 11, 7, 8, 50).timestamp()
    eighth = lambda t: round(t * 8) / 8                                                       # noqa: E731
    for n in range(many):
        at = eighth(1798790400 + (rnd.uniform(0, 365 * 86400) if n % 4 else 86400 * n + n * 3607) if n % 13 else rnd.choice([spring, autumn]) + rnd.uniform(-9e4, 9e4))
        begin, asks = at, [(at, ORDERS, None), (at, ALERTS, None)]
        pace = rnd.choice([30, 600, 7200, 40000, 200000])                                     # an impatient visitor, and a page left open for weeks
        for _ in range(long):
            at = eighth(at + rnd.uniform(0, pace) * (-1 if rnd.random() < .03 else 1))
            r = rnd.random()
            if r < .12:
                asks.append((at, CHECK, {}))
            elif r < .32:
                asks.append((at, MARK, {"what": rnd.choice(["hide", "delivered", "delivered"]), "key": rnd.choice(KEYS)}))
            elif r < .37:
                asks.append((at, MARK, {"what": rnd.choice(["hide", "delivered"]), "key": rnd.choice(ODD_KEYS)}))
            elif r < .40:
                asks.append((at, MARK, rnd.choice(ODD_MARKS)))
            elif r < .47:
                asks.append((at, rnd.choice(ODD_PATHS), None))
            elif r < .49:
                asks.append((at, rnd.choice([ORDERS, ALERTS, "api/nope", ""]), {"x": 1}))
            asks += [(at, ORDERS, None), (at, ALERTS, None)]
        out.append((begin, asks))
    begin = out[0][0]
    return out + [(begin, [(begin, p, None) for p in ODD_PATHS] + [(begin, MARK, {"what": w, "key": k}) for w in ("hide", "delivered") for k in ODD_KEYS] + [(begin, MARK, m) for m in ODD_MARKS] + [(begin, ORDERS, None)])]


class Real:
    """The real demo server, started at one moment, with a clock in our hands."""

    def __init__(self, begin):
        self.now = begin
        self.patches = [mock.patch.object(store, "time", types.SimpleNamespace(time=lambda: self.now)), mock.patch.object(demo, "NOW", lambda: datetime.fromtimestamp(self.now)), mock.patch("builtins.print"),
                        mock.patch.object(http.server.BaseHTTPRequestHandler, "disable_nagle_algorithm", True)]      # or every answer waits 40 ms
        for p in self.patches:
            p.start()
        self.srv = web.start(server.build(None, "", force_demo=True), argparse.Namespace(port=0, lan=False, host_name=[]), "")
        threading.Thread(target=self.srv.serve_forever, args=(.01,), daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()
        for p in self.patches:
            p.stop()

    def answers(self, asks):
        line, got = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=20), []
        for self.now, path, body in asks:
            line.request("POST" if body is not None else "GET", "/" + path, None if body is None else json.dumps(body), {"X-Spark": "1"})
            r = line.getresponse()
            got.append([r.status, json.loads(r.read()) if r.headers["Content-Type"].startswith("application/json") else "the page"])
            if r.will_close or r.status != 200:            # the server hangs up after an error
                line.close()
        return got


@unittest.skipUnless(NODE, "needs Node")
class Demo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.out = build.build(Path(cls.tmp.name) / "orders")
        cls.app = (cls.out / "app.js").read_text(encoding="utf-8")

    def page(self, stories, zone):
        """The same questions, put to the browser demo."""
        asks, out = Path(self.tmp.name) / "asks.json", Path(self.tmp.name) / "answers.json"
        asks.write_text(json.dumps([{"begin": b, "list": a} for b, a in stories]))
        subprocess.run([NODE, "-e", RUN, self.out / "app.js", asks, out], check=True, timeout=120, env={**os.environ, "TZ": zone})
        return json.loads(out.read_text())

    @unittest.skipUnless(hasattr(time, "tzset"), "this system can't change its time zone")
    def test_same_answers_as_the_server(self):
        was, total, bad, kinds, words = os.environ.get("TZ"), 0, [], {}, set()
        self.addCleanup(lambda: (os.environ.pop("TZ", None) if was is None else os.environ.update(TZ=was), time.tzset()))
        for n, zone in enumerate(ZONES):
            os.environ["TZ"] = zone
            time.tzset()
            stories = tales(529 + n)
            for (begin, asks), page in zip(stories, self.page(stories, zone)):
                real = Real(begin)
                try:
                    want = real.answers(asks)
                finally:
                    real.close()
                self.assertEqual(len(want), len(page))
                for ask, a, b in zip(asks, want, page):
                    total += 1
                    kinds[a[0]] = kinds.get(a[0], 0) + 1
                    words |= {o["status"] for o in a[1].get("orders", [])} if isinstance(a[1], dict) else set()
                    if a != b:
                        bad.append((zone, begin, ask, a, b))
        print("%d answers compared, %d the same, in %d time zones. By code: %s. Order states seen: %s" % (total, total - len(bad), len(ZONES), kinds, sorted(words)), flush=True)
        self.assertEqual([self.where(*x) for x in bad[:3]], [], "%d of %d answers differ" % (len(bad), total))
        self.assertGreater(total, 20000)
        self.assertEqual(set(kinds), {200, 400, 404})
        self.assertEqual(words, {"confirmed", "shipped", "out_for_delivery", "delivered", "probably_delivered", "delayed", "cancelled", "quiet"})

    def where(self, zone, begin, ask, a, b, path=""):
        """The first spot at which two answers differ."""
        if type(a) is type(b) and isinstance(a, (dict, list)) and len(a) == len(b):
            for k in a if isinstance(a, dict) else range(len(a)):
                if isinstance(a, list) or k in b:
                    if a[k] != b[k]:
                        return self.where(zone, begin, ask, a[k], b[k], "%s/%s" % (path, k))
        return zone, begin, ask, path, a, b

    def test_promises(self):
        page = (self.out / "index.html").read_text(encoding="utf-8")
        self.assertEqual(page.count(build.SAY), 1)
        for words in ("connect-src 'none'", "never asks for one", "Not Outlook.com or Hotmail", "stores nothing and sends nothing", "no live carrier tracking, no phone notifications", "Free for personal use"):
            self.assertIn(words, page)
        for words in ("<input", "<form", 'type="password"', "open source"):
            self.assertNotIn(words, page + self.app)
        for url in re.findall(r'(?:src|href)="([^"]+)"', page):
            self.assertRegex(url, r"^(app\.js|style\.css|icon\.svg|LICENSE\.txt|/|/licensing/|https://sparkoslab\.github\.io/demo/orders/|https://github\.com/sparkoslab/spark-orders\S*)$")
        self.assertEqual(re.findall(r"url\(", (self.out / "style.css").read_text(encoding="utf-8")), [])
        self.assertLessEqual(len(build.TITLE), 60)
        self.assertLessEqual(len(build.ABOUT), 155)
        self.assertLess(sum(f.stat().st_size for f in self.out.iterdir() if f.name != "card.jpg"), 90_000)
        for tag in (b"Exif", b"http://ns.adobe", b"ICC_PROFILE"):
            self.assertNotIn(tag, (self.out / "card.jpg").read_bytes()[:4000])

    def test_no_number_fits_a_real_carrier(self):
        """A made-up tracking number must never lead to somebody's real package."""
        there, later = build.facts(datetime(2027, 1, 5, 14, 0))
        numbers = {t["number"] for f in there + later for t in f.get("tracking", [])} | {n for f in there for g in f.get("packages", {}).values() for n in g}
        self.assertEqual(len(numbers), 9)
        for n in numbers:
            self.assertRegex(n, r"^KWDEMO\d{8}$")                                             # UPS 1Z + 16, USPS 20 to 22 digits or XX123456789US, FedEx 12 to 22 digits, DHL 10 digits, Amazon TBA + 12 digits: none begins like this
        for o in {f["order_id"] for f in there if "order_id" in f}:
            self.assertNotRegex(o, r"^\d{3}-\d{7}-\d{7}$|^\d{2}-\d{5}-\d{5}$")                # Amazon's and eBay's


class Files(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


# the page's clock, moved to an hour of today (HOUR, or -1 for the real time), and a note of everything a page could do behind your back
BEFORE = """(() => {
  const Real = Date, d = new Real(), by = HOUR < 0 ? 0 : new Real(d.getFullYear(), d.getMonth(), d.getDate(), Math.trunc(HOUR), HOUR % 1 * 60) - d;
  window.ahead = 0;
  window.Date = class extends Real { constructor(...a) { a.length ? super(...a) : super(Real.now() + by + ahead); } static now() { return Real.now() + by + ahead; } };
  window.asked = []; const no = name => () => { asked.push(name); return Promise.reject(new Error('no')); };
  for (const k of ['fetch', 'XMLHttpRequest', 'WebSocket', 'EventSource', 'Worker', 'SharedWorker', 'RTCPeerConnection']) if (window[k]) window[k] = no(k);
  navigator.sendBeacon = no('sendBeacon'); if (window.Notification) Notification.requestPermission = no('Notification');
  if (navigator.geolocation) navigator.geolocation.getCurrentPosition = no('geolocation');
})()"""


class Page:
    """The page itself, in every browser Playwright has here, as a phone and as a desktop. WEB_DEMO=https://sparkoslab.github.io tests the live one."""
    kind, wide = "", 0

    @classmethod
    def setUpClass(cls):
        cls.live, cls.tmp = os.environ.get("WEB_DEMO"), tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        if not cls.live:
            (Path(cls.tmp.name) / "demo").mkdir()
            build.build(Path(cls.tmp.name) / "demo/orders")
            srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Files, directory=cls.tmp.name))
            srv.daemon_threads = True
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            cls.addClassCleanup(srv.server_close)
            cls.addClassCleanup(srv.shutdown)
        cls.site = cls.live or "http://127.0.0.1:%d" % srv.server_address[1]
        cls.url = cls.site + "/demo/orders/"
        cls.pw = sync_playwright().start()
        cls.addClassCleanup(cls.pw.stop)
        try:
            cls.browser = getattr(cls.pw, cls.kind).launch(**({"executable_path": os.environ["WEBKIT"]} if cls.kind == "webkit" and "WEBKIT" in os.environ else {}))
        except Error as e:
            raise unittest.SkipTest("%s is not installed: %s" % (cls.kind, str(e)[:80])) from None
        cls.addClassCleanup(cls.browser.close)

    def open(self, hour=14, at="", **more):
        size = {"viewport": {"width": self.wide, "height": 844 if self.wide < 800 else 800}}
        if self.wide < 800 and self.kind != "firefox":
            size.update(is_mobile=True, has_touch=True)
        c = self.browser.new_context(**size, **more)
        self.addCleanup(c.close)
        c.add_init_script(BEFORE.replace("HOUR", str(hour)))
        p, self.bad, self.sent = c.new_page(), [], []
        p.set_default_timeout(12000)
        p.on("pageerror", lambda e: self.bad.append(str(e)))
        p.on("console", lambda m: self.bad.append(m.text) if m.type in ("error", "warning") else None)
        c.on("request", lambda r: self.sent.append((r.method, r.url, r.post_data)))
        p.goto(self.url + at)
        p.wait_for_selector("#list .card, #list .glass")
        return p

    def until(self, p, js, secs=12):
        end = time.time() + secs
        while not p.evaluate("() => { try { return !!(%s) } catch { return false } }" % js):
            self.assertLess(time.time(), end, "waited too long for: " + js)
            p.wait_for_timeout(40)

    def toast(self, p, text):
        self.until(p, "document.querySelector('#toast.on')?.textContent === %s" % json.dumps(text))

    def sum(self, p):
        return " ".join(p.inner_text("#sum").split())

    def story(self, p, shop, head):
        """An order is open, and it is this one."""
        self.until(p, "!document.querySelector('#detail').hidden && document.querySelector('#detail h3').textContent === %s && document.querySelector('#detail .big').textContent === %s" % (json.dumps(shop), json.dumps(head)))

    def shut(self, p):
        self.until(p, "document.querySelector('#detail').hidden && !location.hash.includes('/')")

    def refresh(self, p):
        with p.expect_navigation():
            p.evaluate("location.reload()")                  # the page's own refresh: Playwright's adds a step in Firefox

    def fits(self, p):
        """Nothing sticks out, every button is big enough for a finger, and the notice can be read, on top, all the time."""
        q = p.evaluate("""() => { const r = e => e.getBoundingClientRect(), all = s => [...document.querySelectorAll(s)].filter(e => r(e).width), bar = document.querySelector('.demobar');
          return { wide: document.documentElement.scrollWidth, bar: [r(bar).top, r(bar).bottom, bar.innerText, document.elementFromPoint(innerWidth / 2, r(bar).top + 8) === bar],
            small: all('button, .btn').map(e => [e.ariaLabel || e.innerText, r(e).width, r(e).height]).filter(x => Math.min(x[1], x[2]) < 43.9) }; }""")
        self.assertEqual(q["small"], [])
        self.assertLessEqual(q["wide"], self.wide)
        self.assertTrue(-1 < q["bar"][0] < 2 and q["bar"][1] < 62 and q["bar"][3], q["bar"])
        self.assertEqual(" ".join(q["bar"][2].split()), build.SAY + " " + build.MORE)
        self.assertEqual(p.evaluate(BIG, 1), [])

    def test_orders(self):
        """What a visitor does: looks, opens an order, checks the mail three times, marks one, hides one."""
        p = self.open()
        self.assertEqual(self.sum(p), "1 arriving today · 1 delayed")
        self.assertEqual(p.inner_text("#list .day >> nth=0").split("\n")[0][:5], "Today")
        self.assertEqual(p.locator("#list .card").count(), 7)
        self.fits(p)
        card = p.locator("#list .card", has_text="Desk Lamp")
        self.assertLess(card.bounding_box()["y"] + card.bounding_box()["height"], 420)        # what comes today is on the first screen, and so is what is late
        late = p.locator("#list .card", has_text="Delayed")
        self.assertLess(late.bounding_box()["y"] + late.bounding_box()["height"], 800)
        if self.wide < 800:
            self.assertTrue(p.evaluate("document.querySelector('#detail').hidden"))
            card.click()
        self.story(p, "Lampwick & Kettle", "Arriving today")
        p.wait_for_timeout(500)
        self.fits(p)
        for words in ("Desk Lamp", "$61.47", "Kitewing Parcel", "by 8 PM", "Out for delivery"):
            self.assertIn(words, p.inner_text("#detail"))
        self.assertEqual(p.locator("#detail .ev").count(), 3)
        p.click("#detail [data-do=close]")
        self.shut(p)
        p.click(".demobar")
        self.until(p, "document.querySelector('.after .btn').getBoundingClientRect().bottom < innerHeight || document.querySelector('.after').getBoundingClientRect().top < 100")
        self.until(p, "location.hash === '#how'")
        p.go_back()                                          # Back is the way up again, not the way out
        self.until(p, "location.href === %s && scrollY < 5" % json.dumps(self.url))
        for news in ("Desk Lamp + 1 more: delivered", "Raised Bed Kit + 1 more: on the way", "Studio Headphones: out for delivery", "No more demo mail. Refresh the page to start again."):
            p.click("#check")
            self.toast(p, news)
            self.assertIn("Delivered", p.locator("#list .day.today .card", has_text="Desk Lamp").inner_text())      # it arrived, and it is still there to see
        self.assertEqual(self.sum(p), "1 arriving today")
        p.locator("#list .card", has_text="Electric Kettle").click()
        self.story(p, "Lampwick & Kettle", "Arriving tomorrow")
        p.click("[data-do=delivered]")
        self.story(p, "Lampwick & Kettle", "Delivered today")
        p.click("[data-do=hide]")
        self.toast(p, "Hidden")
        self.shut(p)
        for tab, words in (("done", "The Lighthouse Atlas"), ("mail", "Public Library"), ("alerts", "Out for delivery")):
            p.click("[data-tab=%s]" % tab)
            self.assertIn(words, p.inner_text("#list"))
            self.assertNotIn("Electric Kettle", p.inner_text("#list") if tab != "mail" else "")
            self.fits(p)
        self.assertEqual(self.bad, [])

    def test_any_hour(self):
        for hour, window in ((.1, "by 8 PM"), (9, "by 8 PM"), (19.5, "by 10 PM"), (23.9, "")):
            p = self.open(hour)
            self.assertEqual(self.sum(p), "1 arriving today · 1 delayed", hour)
            self.assertEqual(p.locator("#list .day.today .when").all_inner_texts(), [window] if window else [], hour)
            self.assertEqual(self.bad, [])
        p = self.open()                                      # a tab that wakes up two days later starts again
        then = p.evaluate("Date.now()")
        p.click("#check")
        p.evaluate("ahead = 2 * 864e5")
        with p.expect_navigation():
            p.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        p.wait_for_selector("#list .card")
        self.assertEqual(self.sum(p), "1 arriving today · 1 delayed")
        self.assertLess(abs(p.evaluate("Date.now()") - then), 60000)

    def test_places(self):
        coffee = "#coming/cedarpinecoffee%3ACP2041"
        p = self.open(at=coffee)
        self.story(p, "Cedar & Pine Coffee", "Arriving tomorrow")
        self.refresh(p)
        self.story(p, "Cedar & Pine Coffee", "Arriving tomorrow")
        p.click("#detail [data-do=close]")
        self.shut(p)
        p.click("[data-tab=alerts]")
        p.locator("#list .card", has_text="Studio Headphones").click()
        self.story(p, "Hushwood Audio", "Delayed"); self.assertIn("Newest date in the emails: " + p.evaluate("new Date(Date.now() + 2 * 864e5).toLocaleDateString('en-US', { weekday: 'long' })"), p.inner_text("#detail"))
        here = p.url
        self.refresh(p)
        self.until(p, "!document.querySelector('#detail').hidden && document.querySelector('#tabs [aria-selected=true]').dataset.tab === 'alerts'")
        self.assertEqual(p.url, here)
        p.go_back()
        self.shut(p)
        self.assertEqual(p.url, self.url + "#alerts")
        p.go_forward()
        self.until(p, "document.querySelector('#detail h3').textContent === 'Hushwood Audio'")
        p.go_back()
        p.go_back()
        self.until(p, "document.querySelector('#tabs [aria-selected=true]').dataset.tab === 'coming'")
        for bad in ("#coming/nope", "#done/%zz", "#mail/%00", "#nope", "#nope/x", "#coming/", "#%", "#coming/constructor", "#coming/" + "x" * 3000):
            p.goto("about:blank")
            p.goto(self.url + bad)
            p.wait_for_selector("#list .card, #list .glass")
            self.assertEqual(self.sum(p), "1 arriving today · 1 delayed")
            if "nope" in bad and "coming" in bad:
                self.toast(p, "That order is not here")
                self.assertEqual(p.url, self.url + "#coming")
        self.assertEqual(self.bad, [])

    def test_keeps_to_itself(self):
        """Nothing asked for, nothing sent, nothing stored, and it goes on working without internet."""
        p = self.open()
        before = len(self.sent)
        p.context.set_offline(True)
        p.click("#check")
        self.toast(p, "Desk Lamp + 1 more: delivered")
        p.click("[data-tab=done]")
        p.locator("#list .card", has_text="Desk Lamp").click()
        self.story(p, "Lampwick & Kettle", "Delivered today")
        self.assertEqual(self.sent[before:], [])
        self.assertEqual(p.evaluate("asked"), [])
        self.assertEqual(p.evaluate("""async () => [localStorage.length, sessionStorage.length, document.cookie, (await indexedDB.databases?.() ?? []).length, 'caches' in window ? (await caches.keys()).length : 0, (await navigator.serviceWorker?.getRegistrations() ?? []).length]"""), [0, 0, "", 0, 0, 0])
        self.assertEqual(p.context.cookies(), [])
        self.assertEqual([r for r in self.sent if r[0] != "GET" or r[2] or not r[1].startswith((self.url, self.site + "/favicon.ico")) or "?" in r[1]], [])
        self.assertEqual([a for a in p.evaluate("[...document.querySelectorAll('#detail a, #list a')].map(a => a.href)")], [])
        self.assertEqual(self.bad, [])

    def test_keys_calm_and_words(self):
        p = self.open(reduced_motion="reduce")
        self.assertEqual(p.evaluate("document.getAnimations().filter(a => a.playState === 'running' && a.effect.getTiming().duration > 1).length"), 0)
        names, key = [], "Alt+Tab" if self.kind == "webkit" and sys.platform == "darwin" else "Tab"
        for _ in range(30):
            p.keyboard.press(key)
            p.evaluate("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")                # the ring is there one picture later
            tag, name, ring = p.evaluate("(() => { const e = document.activeElement, q = getComputedStyle(e); return [e.tagName, e.ariaLabel || e.getAttribute('aria-label') || e.innerText, e.matches(':focus-visible') && q.outlineStyle !== 'none' && parseFloat(q.outlineWidth) > 0]; })()")
            if tag == "BODY":
                break
            names.append(" ".join(name.split("\n")[:2 if p.evaluate("!!document.activeElement.closest('#tabs')") else 1]).strip())
            self.assertTrue(ring, name)
        want = [build.SAY + " " + build.MORE, "Check mail", "Coming 7", "Delivered 3", "Mail 3", "Alerts", "Desk Lamp +\u00a01\u00a0more", "Electric Kettle"]
        self.assertEqual([n for n in names if n in want], want)
        if self.kind != "webkit":                                                            # Safari's Tab skips links unless you ask for them
            self.assertIn("How to install it", names)
        p.focus("#list .card >> nth=3")
        p.keyboard.press("Enter")
        self.until(p, "document.activeElement.id === 'detail' && document.querySelector('#detail h3').textContent === 'Hushwood Audio'")
        p.keyboard.press("Escape")
        self.until(p, "document.querySelector('#detail').hidden && document.activeElement.dataset.key === 'hushwoodaudio:HA-3318'")
        for tab in ("coming", "done", "mail", "alerts"):
            p.click("[data-tab=%s]" % tab)
            self.assertEqual(p.evaluate(BIG, 2), [], tab)
        self.assertEqual(self.bad, [])
        c = self.browser.new_context(java_script_enabled=False)
        self.addCleanup(c.close)
        q = c.new_page()
        q.goto(self.url)
        for words in ("The demo needs JavaScript", "Made-up orders", "no live carrier tracking", "How to install it"):
            self.assertIn(words, q.inner_text("body"))


if sync_playwright:
    for kind in ("chromium", "firefox", "webkit"):
        for wide in (390, 1280):
            name = "%s%d" % (kind.title(), wide)
            globals()[name] = type(name, (Page, unittest.TestCase), {"kind": kind, "wide": wide, "__module__": __name__})


if __name__ == "__main__":
    unittest.main()
