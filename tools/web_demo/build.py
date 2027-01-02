#!/usr/bin/env python3
"""Builds the demo that runs in a browser with no server: https://sparkoslab.github.io/demo/orders/

  python3 tools/web_demo/build.py OUT_FOLDER

It is never edited by hand. The page is this repo's own web/ folder with the changes listed in PATCH below, its orders come from the made-up emails in
spark_orders/demo.py, read by the app's own reader, and demo.js stands in for the server. If the app changes so much that a patch no longer fits, the
build stops and says so.
"""
import html
import json
import re
import shutil
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from spark_orders import demo, mailbox, parsers  # noqa: E402

REPO, SITE, URL = "https://github.com/sparkoslab/spark-orders", "https://sparkoslab.github.io/", "https://sparkoslab.github.io/demo/orders/"
SAY, MORE = "Made-up orders. The real app reads your own mailbox, on your own computer.", "How?"
TITLE = "Package Tracker Demo: All Your Orders on One Page"
ABOUT = "See what arrives today and what is late, on one page, with made-up orders. The real app reads your own mailbox on your own computer."
DAYS, MONTHS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"], [date(2027, m, 1).strftime("%B") for m in range(1, 13)]
CLOCK = datetime(2027, 6, 16, 12, 0, 30)


# ---------- the made-up emails, with every date counted from "now" ----------
def read(raw):
    f = mailbox.read(raw)[1]
    return {k: v for k, v in f.items() if k not in ("subject", "sender")}


def facts(now):
    there, later = demo.inbox(now)
    return [read(m) for m in there], [read(make(now)) for make in later]


def loosen(f, now):
    """2027-06-18 becomes 2, "Friday, June 18" becomes {2}, and a time becomes the days and the seconds since midnight."""
    t = datetime.fromtimestamp(f["ts"])
    f = {**f, "ts": [(t.date() - now.date()).days, t.hour * 3600 + t.minute * 60 + t.second]}
    if f["kind"] != "digest":
        days = {demo.day(now + timedelta(days=n)): "{%d}" % n for n in range(-15, 16)}
        f["note"] = re.sub("|".join(map(re.escape, days)), lambda m: days[m.group(0)], f["note"])
        f["eta"] = (date.fromisoformat(f["eta"]) - now.date()).days if f["eta"] else ""
        f["window"] = "{by}" if f["window"] in dict(demo.BY).values() else f["window"]
    return f


def fasten(f, now):
    """What demo.js does with it. Here only to check that nothing got lost."""
    t = now
    if f["ts"] != "now":
        days, seconds, back = f["ts"]
        t = datetime.combine(now.date() + timedelta(days=days), datetime.min.time()) + timedelta(seconds=seconds)
        t = t if t < now else now - timedelta(seconds=back)
    f = {**f, "ts": float(int(t.astimezone().timestamp()))}
    if f["kind"] != "digest":
        f["note"] = re.sub(r"\{(-?\d+)\}", lambda m: demo.day(now + timedelta(days=int(m.group(1)))), f["note"])
        f["eta"] = (now.date() + timedelta(days=f["eta"])).isoformat() if f["eta"] != "" else ""
        f["window"] = next((w for hour, w in demo.BY if now.hour < hour), "") if f["window"] == "{by}" else f["window"]
    return f


def data():
    there, later = ([loosen(f, CLOCK) for f in part] for part in facts(CLOCK))
    night = CLOCK.replace(hour=3)                                                             # before this morning's emails are due, they are so many seconds old
    for f, g in zip(there, facts(night)[0]):
        f["ts"].append(round((night - datetime.fromtimestamp(g["ts"])).total_seconds()) if f["ts"][0] == 0 else 0)
    for f in later:
        f["ts"] = "now"                                                                       # these come in when somebody presses Check mail
    for n in range(96):                                                                       # any hour, four times a year, over the clock changes too
        now = datetime(2027, 1, 30, n % 24, 7, 41) + timedelta(days=43 * (n // 24) + n)
        assert ([fasten(f, now) for f in there], [fasten(f, now) for f in later]) == tuple(facts(now)), "demo.py has dates that loosen() doesn't know: %s" % now
    assert not any(f["packages"]["today"] for f in there if f["kind"] == "digest"), "demo.js leaves out what store.py does with a package the post office expects today"
    text = json.dumps([there, later])
    assert not [u for u in re.findall(r"https?://([^/\"]+)", text) if not u.endswith(".example")], "the demo links to a real address"
    for name in (*parsers.TRACK_PAGE, "Amazon", "eBay"):
        assert name not in text, "the browser demo has invented shops and couriers only, not " + name
    return {"DAYS": DAYS, "MONTHS": MONTHS, "BY": demo.BY, "THERE": there, "LATER": later}


# ---------- what is different from the app ----------
PATCH = {   # file -> (old text, new text); every old text must be there exactly once
    "app.js": [
        ("  const r = await fetch(path, body ? { method: 'POST', headers: { 'X-Spark': '1', 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {});\n", "  const r = await DEMO.ask(path, body);\n"),
        ("body > :not(main, #toast, script)", "body > :not(main, #toast, script, .demobar)"),
        ("toast(!had ? 'No new mail' :", "toast(!had ? 'No more demo mail. Refresh the page to start again.' :"),
        ("setInterval(() => { if (!document.hidden) load().catch(() => {}); }, 60000);", "setInterval(() => { if (!document.hidden) load().catch(() => {}); }, 60000);\nfor (const e of ['visibilitychange', 'pageshow']) addEventListener(e, () => { if (!document.hidden) DEMO.fresh(); }, true);\nconst how = () => $('.after').scrollIntoView();\n$('.demobar').onclick = () => { if (open && !wide()) close(); setTimeout(() => { if (location.hash !== '#how') history.pushState(null, '', '#how'); how(); }, 150); };      // Back returns to the orders\naddEventListener('load', () => { if (location.hash === '#how') setTimeout(how, 300); });"),
        ("The app can also tell a program or device in your home: the README says how.", "The real app can also tell a program or device in your home. It sends nothing to your phone.")],
    "index.html": [
        ("<body>\n", '<body>\n<button class="demobar">%s <u>%s</u></button>\nNOSCRIPT' % (SAY, MORE)),
        ('  <span class="pill plain" id="source" hidden></span>\n', '  <span id="source" hidden></span>\n'),      # the bar above says it
        ("</main>\n", "</main>\nAFTER")],
    "orders.css": [],
}
AFTER = f"""<footer class="after">
  <section><h2>What the real one reads</h2><p><b>Mailboxes:</b> Gmail, Yahoo, iCloud, Fastmail and others that allow an app password. Not Outlook.com or Hotmail.</p><p><b>Emails from:</b> Amazon, eBay, USPS, UPS, FedEx, DHL and independent shops.</p><p>It only looks. Nothing is marked read, moved or deleted.</p></section>
  <section><h2>What it can't do</h2><p>It only knows what the emails say: no live carrier tracking, no phone notifications.</p><p>US English emails only. eBay's and FedEx's have only been tried with made-up ones so far.</p></section>
  <section><h2>Use it with your own mailbox</h2><p>Free for personal use. You need a computer that stays on, Python 3.9 or newer, and an app password. This page never asks for one.</p><a class="btn primary" href="{REPO}#use-your-own-mailbox" target="_blank" rel="noopener">How to install it</a></section>
  <p class="small">The shops and the courier are invented. This page stores nothing and sends nothing, so a refresh starts again. Not made by or connected with the shops and carriers named above. <a href="/">Spark OS Lab</a> · <a href="LICENSE.txt">Free for personal use</a> · <a href="/licensing/">Use it for work</a></p>
</footer>
"""
NOSCRIPT = '<noscript><p class="glass">The demo needs JavaScript. <a href="%s">The app\'s page on GitHub</a> has pictures of it.</p></noscript>\n' % REPO


def patched(name):
    s = (ROOT / "web" / name).read_text(encoding="utf-8")
    for a, b in PATCH[name]:
        assert s.count(a) == 1, "%s has changed. Expected once: %s" % (name, a[:90])
        s = s.replace(a, b)
    return s


def head():
    org, site = {"@type": "Organization", "@id": SITE + "#org", "name": "Spark OS Lab", "url": SITE}, {"@type": "WebSite", "@id": SITE + "#website", "name": "Spark OS Lab", "url": SITE, "publisher": {"@id": SITE + "#org"}}
    app = {"@type": "WebApplication", "@id": URL + "#app", "url": URL, "name": "Spark Orders browser demo", "description": ABOUT, "image": URL + "card.jpg", "applicationCategory": "UtilitiesApplication", "operatingSystem": "Any",
           "browserRequirements": "Needs JavaScript.", "isAccessibleForFree": True, "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"}, "sameAs": REPO, "publisher": {"@id": SITE + "#org"}, "isPartOf": {"@id": SITE + "#website"}}
    m = lambda kind, rows: "\n".join('<meta %s="%s" content="%s">' % (kind, k, html.escape(v)) for k, v in rows.items())                    # noqa: E731
    alt = "Spark Orders in a browser: a list of made-up orders by the day they arrive"
    return "\n".join(["<head>", '<meta charset="utf-8">', '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">',
                      # the browser itself holds the page to its promise: pictures, style and script from its own address, and no connection to anything
                      '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'self\'; style-src \'self\' \'unsafe-inline\'; img-src \'self\' data:; connect-src \'none\'; base-uri \'none\'; form-action \'none\'">',
                      "<title>%s</title>" % TITLE, m("name", {"description": ABOUT, "theme-color": "#171203", "referrer": "no-referrer"}), '<link rel="canonical" href="%s">' % URL,
                      m("property", {"og:type": "website", "og:site_name": "Spark OS Lab", "og:url": URL, "og:title": TITLE, "og:description": ABOUT, "og:image": URL + "card.jpg", "og:image:type": "image/jpeg", "og:image:width": "1200", "og:image:height": "630", "og:image:alt": alt}),
                      m("name", {"twitter:card": "summary_large_image", "twitter:site": "@sparkoslab", "twitter:title": TITLE, "twitter:description": ABOUT, "twitter:image": URL + "card.jpg", "twitter:image:alt": alt}),
                      '<link rel="icon" href="icon.svg">', '<link rel="stylesheet" href="style.css">', '<script type="module" src="app.js"></script>',
                      '<script type="application/ld+json">\n%s\n</script>' % json.dumps({"@context": "https://schema.org", "@graph": [org, site, app]}, ensure_ascii=False, indent=1), ""])


def build(out):
    out = Path(out)
    if out.exists():
        assert not any(out.iterdir()) or "Spark Orders browser demo" in (out / "index.html").read_text(encoding="utf-8"), "%s has other files in it" % out
        shutil.rmtree(out)
    out.mkdir(parents=True)
    shutil.copyfile(ROOT / "web/icon.svg", out / "icon.svg")
    shutil.copyfile(ROOT / "LICENSE", out / "LICENSE.txt")                                # .txt, or a browser downloads it instead of showing it
    shutil.copyfile(HERE / "card.jpg", out / "card.jpg")
    note = "/* Made by tools/web_demo/build.py in %s. Don't edit this copy. Free for personal use: PolyForm Noncommercial 1.0.0, see LICENSE.txt. */\n" % REPO
    app = "const DEMO_DATA = %s;\n%s%s" % (json.dumps(data(), ensure_ascii=False, separators=(",", ":")), (HERE / "demo.js").read_text(encoding="utf-8"), patched("app.js"))
    for word in ("localStorage", "sessionStorage", "indexedDB", "document.cookie", "sendBeacon", "XMLHttpRequest", "WebSocket", "EventSource", "fetch(", "http://", "import"):
        assert word not in app, "the demo must not contain " + word
    (out / "app.js").write_text(note + app, encoding="utf-8")
    (out / "style.css").write_text(note + "".join(f.read_text(encoding="utf-8") for f in (ROOT / "web/glass.css", ROOT / "web/orders.css", HERE / "demo.css")), encoding="utf-8")
    page, script = patched("index.html"), '<script type="module" src="app.js"></script>\n'
    i, j = page.index("<head>\n"), page.index("</head>")
    assert page.count(script) == 1, "index.html has changed: where is the script?"
    page = (page[:i] + head() + page[j:].replace(script, "")).replace("NOSCRIPT", NOSCRIPT, 1).replace("AFTER", AFTER, 1)
    (out / "index.html").write_text(page, encoding="utf-8")
    return out


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    o = build(sys.argv[1])
    print("built %s: %d files, %d KB" % (o, sum(f.is_file() for f in o.rglob("*")), sum(f.stat().st_size for f in o.rglob("*") if f.is_file()) // 1024))
