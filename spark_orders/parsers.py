"""One email in, order facts out. Plain rules, no AI and no lookups: a value is only used when it is written in the email.

parse(raw_bytes) returns None (not about an order) or a dict:
    kind "store"    a shop's order, shipping or delivery email
    kind "amazon"   Amazon; one email can hold several boxes ("blocks")
    kind "carrier"  UPS, USPS, FedEx or DHL about one package
    kind "digest"   USPS Informed Delivery: today's letters and expected packages
"""
import email
import html
import re
import time
from datetime import date, datetime, timedelta
from email import policy
from email.utils import parsedate_to_datetime
from urllib.parse import unquote, urlsplit

ORDERISH = re.compile(r"order|shipped|shipment|ship(ping)? (notice|confirmation)|on (its|the) way|deliver(ed|y)|tracking|package|purchase|"
                      r"in transit|label created|parcel", re.I)
NEWS = re.compile(r"order|shipped|shipment|deliver|tracking|on (its|the) way|package", re.I)
NOT_PROGRESS = re.compile(r"\b(review|rate|feedback|how did|survey|save \d|% off|sale|coupon|abandon|left (something|items)|complete your (order|purchase)|"
                          r"still (thinking|interested)|back in stock|reorder|refund|return (request|label|started)|invoice reminder)\b", re.I)
CARRIER_MAIL = {"ups.com": "UPS", "usps.com": "USPS", "fedex.com": "FedEx", "dhl.com": "DHL",
                "kitewing.example": "Kitewing Parcel"}      # the demo inbox's made-up courier. An address ending in .example can't exist

# ---------------- turning an email into lines of text ----------------
SPACE = re.compile("[ \\t\u00a0\u00ad\u034f\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]+")


def html_lines(h):
    h = re.sub(r"(?is)<!--.*?-->", " ", h)
    h = re.sub(r"(?is)<(style|script|head|title)[^>]*>.*?</\1>", " ", h)
    h = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|td|th|li|h\d|table)>", "\n", h)
    return text_lines(html.unescape(re.sub(r"<[^>]+>", " ", h)))


def text_lines(t):
    lines = (SPACE.sub(" ", x).strip() for x in t.splitlines())
    return [x for x in lines if x and not re.fullmatch(r"[-=_|>\u203a.*\u2022]+", x)]


def body(m, kind):
    part = m.get_body((kind,))
    if not part:
        return ""
    try:
        return part.get_content()
    except (LookupError, ValueError, KeyError):          # an unknown or broken character set
        return (part.get_payload(decode=True) or b"").decode("utf-8", "replace")


def site(host):
    """shop.example.co.uk -> example.co.uk, orders.amazon.com -> amazon.com"""
    p = (host or "").lower().split(".")
    return ".".join(p[-3:] if len(p) > 2 and len(p[-1]) == 2 and len(p[-2]) <= 3 else p[-2:])


def links(h, sender):
    """(address, words) for links that go to the sender's own site. Anything else could be a trap, so it's dropped."""
    out, home = [], site(sender.split("@")[-1])
    for href, words in re.findall(r'(?is)<a\b[^>]*?href\s*=\s*["\']([^"\']+)["\'][^>]*>(.*?)</a>', h or ""):
        href = html.unescape(href).strip()
        m = re.match(r"(?i)^https?://[^/]*awstrack\.me/L\d/(https?:[^/]+)/", href)      # a click counter wrapped around the real link
        href = unquote(m.group(1)) if m else href
        try:
            host = urlsplit(href).hostname
        except ValueError:
            continue
        if re.match(r"(?i)https?://", href) and host and (site(host) == home or site(host) in ("myshopify.com", "shop.app")):
            out.append((href, SPACE.sub(" ", html.unescape(re.sub(r"<[^>]+>", " ", words))).strip()))
    return out


# ---------------- carriers and tracking numbers ----------------
SHAPES = [("UPS", re.compile(r"\b(1Z[0-9A-Z]{16})\b")), ("Amazon", re.compile(r"\b(TBA\d{12})\b")),
          ("USPS", re.compile(r"\b((?:420\d{5}(?:\d{4})?)?9[1-5]\d{18,24})\b")), ("USPS", re.compile(r"\b([A-Z]{2}\d{9}US)\b"))]
NAMES = {"ups": "UPS", "usps": "USPS", "fedex": "FedEx", "dhl": "DHL", "dhl express": "DHL", "ontrac": "OnTrac", "lasership": "LaserShip", "amazon": "Amazon",
         "united parcel service": "UPS", "u.s. postal service": "USPS", "federal express": "FedEx", "sf express": "SF Express", "kitewing parcel": "Kitewing Parcel"}
WORDS = "|".join(sorted(map(re.escape, NAMES), key=len, reverse=True))
NUMBER = r"([A-Z0-9]*\d[A-Z0-9]{7,33})"
TRACK_PAGE = {"UPS": "https://www.ups.com/track?tracknum=%s", "USPS": "https://tools.usps.com/go/TrackConfirmAction?tLabels=%s",
              "FedEx": "https://www.fedex.com/fedextrack/?trknbr=%s", "DHL": "https://www.dhl.com/us-en/home/tracking.html?tracking-id=%s",
              "OnTrac": "https://www.ontrac.com/tracking/?number=%s"}


def track_url(carrier, number):
    return TRACK_PAGE[carrier] % number if carrier in TRACK_PAGE and number else ""


def find_tracking(text):
    found = {}

    def add(carrier, number):
        n = number.upper()
        if n.startswith("420") and len(n) > 28:          # USPS puts the ZIP code in front of the real number
            n = n[8:] if n[8:10] in ("91", "92", "93", "94", "95") else n[12:]
        found.setdefault(n, carrier)
    joined = re.sub(r"(?<=\d{4}) (?=\d{2}(?:\d\d)?\b)", "", text)   # "9400 1000 0000 0000 0000 00" and "1234 5678 9012"
    for t in (text, joined):
        for carrier, shape in SHAPES:
            for n in shape.findall(t):
                add(carrier, n)
        for m in re.finditer(r"(?i)\b(%s)\b[^\n]{0,40}?(?:tracking )?(?:number|no\.?|#|id)\s*[:#]?\s*%s\b" % (WORDS, NUMBER), t):
            add(NAMES[m.group(1).lower()], m.group(2))
        for m in re.finditer(r"(?i)\b(?:carrier|shipped (?:via|with|by)|courier)\s*:?\s*\n?\s*(%s)\b[^\n]{0,30}\n?[^\n]{0,30}?track[^\n:]*:?\s*\n?\s*%s\b" % (WORDS, NUMBER), t):
            add(NAMES[m.group(1).lower()], m.group(2))
    if not found:
        m = re.search(r"(?i)tracking (?:number|no\.?|#|id)\s*:?\s*\n?\s*%s\b" % NUMBER, joined)
        if m:
            near = re.search(r"(?i)\b(%s)\b" % WORDS, joined)
            add(NAMES[near.group(1).lower()] if near else "", m.group(1))
    return [{"carrier": c, "number": n} for n, c in found.items()]


# ---------------- status and dates ----------------
STATUS = [
    ("delayed", r"delivery (exception|attempt)|attempted delivery|unable to deliver|could not be delivered|\bdelayed\b|running late|held at|return(ed|ing)? to sender|undeliverable|address issue"),
    ("cancelled", r"(order|purchase)\b.{0,40}\b(was|has been|is) cancell?ed|^cancell?ed\b|cancellation confirm"),
    ("delivered", r"(was|been|is) (successfully )?delivered|^(order )?delivered\b|\bdelivered(:| today| on| at)|(package|item|parcel|shipment|order) (was )?delivered"),
    ("out_for_delivery", r"out for delivery|arriving today|driver is (arriving|on)|delivery today|delivered today by"),
    ("shipped", r"shipped|on (its|the) way|shipping (notice|confirmation|update)|in transit|has left|scheduled for delivery|expected delivery|get ready for your package|label created|shipment"),
    ("confirmed", r"confirm|thank(s| you) for (your|the) (order|purchase)|order (received|placed)|(have |'ve )?received your order|receipt|your order"),
]


def status_from(text):
    t = text.lower()
    return next((s for s, rx in STATUS if re.search(rx, t, re.M)), "")


MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
DAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
DAY_RX = r"(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?|sun)(?:day)?"
DATE_RX = (r"(?:%s,?\s+)?(?P<mon>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(?P<year>20\d\d))?"
           r"|(?:%s,?\s+)?(?P<m2>\d{1,2})/(?P<d2>\d{1,2})(?:/(?P<y2>20\d\d|\d\d))?|(?P<rel>today|tomorrow|overnight)|(?P<wd>%s)\b") % (DAY_RX, DAY_RX, "|".join(DAYS))
LEAD = (r"(?:now )?(?:arriving|arrives|expected|scheduled|estimated|deliver(?:y|ed)?)(?: (?:delivery|to arrive|arrival|for delivery|your package))*"
        r"(?: date)?(?: (?:on|by|for|between|is))*\s*:?\s*")


def eta_from(text, sent):
    """'Arriving tomorrow by 8 PM' in an email from Dec 30 -> ('2026-12-31', 'by 8 PM'). ('', '') when no date is given."""
    today, first = date.fromtimestamp(sent) if sent else date.today(), None
    for m in re.finditer(r"(?i)\b%s(?:%s)" % (LEAD, DATE_RX), text):
        g = m.groupdict()
        try:
            if g["rel"]:
                d = today + timedelta(days=0 if g["rel"].lower() == "today" else 1)
            elif g["wd"]:
                d = today + timedelta(days=(DAYS.index(g["wd"].lower()) - today.weekday()) % 7)
            else:
                mon, day, year = (MONTHS[g["mon"].lower()], int(g["day"]), g["year"]) if g["mon"] else (int(g["m2"]), int(g["d2"]), g["y2"])
                d = date(int(year) + (2000 if len(year) == 2 else 0) if year else today.year, mon, day)
                if not year and d < today - timedelta(days=60):         # "January 3" in a December email
                    d = d.replace(year=d.year + 1)
        except (ValueError, KeyError):
            continue
        if not today - timedelta(days=3) <= d <= today + timedelta(days=150):
            continue
        t = r"\d{1,2}(?::\d\d)?\s*[ap]\.?m\.?"
        after = re.match(r"[^\n]*(?:\n\s*(?=%s)[^\n]*)?" % t, text[m.end():m.end() + 60], re.I).group(0)      # the hours can be on the next line
        w = re.search(r"(?i)\b(by|before|between)?\s*(%s)(?:\s*(?:-|\u2013|and|to)\s*(%s))?" % (t, t), after)
        when = ""
        if w:
            a, b = (re.sub(r"\s*([ap])\.?m\.?", lambda x: " " + x.group(1).upper() + "M", x, flags=re.I) if x else "" for x in w.group(2, 3))
            when = "%s \u2013 %s" % (a, b) if b else "by " + a
        first = first or d
        if when and d == first:                                          # the subject gives the day, a line further down also gives the hours
            return d.isoformat(), when
    return (first.isoformat(), "") if first else ("", "")


# ---------------- order number, items, total, shop name ----------------
MONEY = r"(?:US)?\s?\$\s?[\d,]+\.\d\d(?: USD)?"
PRICE = re.compile(r"^(?:Price:\s*)?%s$" % MONEY)


def find_order_id(subject, lines):
    rules = [r"\(#\s*([A-Z0-9-]{3,})\)", r"order\s+(?:confirmation\s+)?(?:no\.?|number|id)?\s*:?\s*#?\s*([A-Z]{0,4}[-_]?\d[\w-]{3,})",
             r"confirmation\s+(?:no\.?|number)?\s*:?\s*#?\s*([A-Z]{0,3}\d[\w-]{3,})", r"#\s?([A-Z]{0,4}\d{3,})"]
    for n, line in enumerate([subject] + lines[:60]):
        for k, rx in enumerate(rules):
            if n and k == 3 and not re.search(r"(?i)order", line):       # a bare "#1234" only counts next to the word order
                continue
            m = re.search(rx, line, re.I)
            if m and not re.fullmatch(r"20\d\d", m.group(1)):
                n = m.group(1).strip("-")
                return n.split("-")[0] if re.fullmatch(r"\d{6,}-\d{6,}", n) else n    # "3700001-1200000001": the order, then a payment number
    for a, b in zip(lines[:60], lines[1:61]):                            # "Order number" on one line, the number on the next
        if re.fullmatch(r"(?i)order\s*(?:no\.?|number|#|id)\s*:?", a) and re.fullmatch(r"#?[A-Z]{0,4}[-_]?\d[\w-]{3,}", b, re.I):
            return b.lstrip("#")
    return ""


def clean(name):
    return re.sub(r"\s+", " ", name).strip(" -\u2013|\u2022:*")[:160]


def items_from(lines):
    items = []
    for i, line in enumerate(lines):                                     # "Name × 2" (Shopify), price a few lines down
        m = re.match(r"^(.{3,}?)\s+[\u00d7x]\s*(\d{1,3})$", line)
        if m and not re.search(r"(?i)\blbs?\b|\d\s*[\u00d7x]\s*\d", line):
            it = {"name": clean(m.group(1)), "qty": int(m.group(2))}
            for nxt in lines[i + 1:i + 6]:
                if PRICE.match(nxt):
                    it["price"] = re.search(MONEY, nxt).group(0).strip()
                    break
                if re.search(r"[\u00d7x]\s*\d{1,3}$", nxt) or re.match(r"(?i)subtotal|total|shipping|need help|if you have", nxt):
                    break
                if not re.search(r"-\s?\$[\d,.]+$", nxt):
                    it.setdefault("variant", nxt[:80])
            items.append(it)
    if items:
        return items[:40]
    for line in lines:                                                   # "2 x Name = $29.90" or "2 x Name $29.90"
        m = re.match(r"^(\d{1,3})\s*[x\u00d7]\s+(.{3,}?)(?:\s*[=\u2013-]?\s*(%s))?$" % MONEY, line)
        if m:
            items.append({"name": clean(m.group(2)), "qty": int(m.group(1)), **({"price": m.group(3).strip()} if m.group(3) else {})})
    if items:
        return items[:40]
    for i, line in enumerate(lines):                                     # Name / SKU / Price: / Qty: 2
        m = re.match(r"(?i)^(?:qty|quantity)\s*:\s*(\d+)$", line)
        if m:
            j = i - 1
            while j > 0 and (PRICE.match(lines[j]) or ":" in lines[j][:20]):
                j -= 1
            it = {"name": clean(lines[j]), "qty": int(m.group(1))}
            price = next((re.search(MONEY, x).group(0).strip() for x in lines[j:i + 3] if PRICE.match(x)), "")
            items.append({**it, **({"price": price} if price else {})})
    if items:
        return items[:40]
    for i, line in enumerate(lines):                                     # a table: Qty / Price headings, then rows
        if line.lower() in ("qty", "quantity"):
            k = i + 1
            while k < len(lines) and lines[k].lower() in ("price", "item price", "item total", "total", "description", "item #", "amount"):
                k += 1
            while k + 1 < len(lines) and len(items) < 40:
                name, rest = lines[k], lines[k + 1:k + 4]
                qty = next((x for x in rest if re.fullmatch(r"\d{1,3}", x)), None)
                if not qty or len(name) < 4 or re.match(r"(?i)subtotal|total|shipping|tax", name) or PRICE.match(name):
                    break
                price = next((x for x in rest if PRICE.match(x)), "")
                items.append({"name": clean(name), "qty": int(qty), **({"price": price} if price else {})})
                k += 1 + max(rest.index(qty), rest.index(price) if price else 0) + 1
                while k < len(lines) and PRICE.match(lines[k]):
                    k += 1
            break
    return items


def total_from(lines):
    for i, line in enumerate(lines):
        if re.match(r"(?i)^(grand total|total|estimated total|order total|total (paid|charged)|amount paid)\b", line):
            for x in lines[i:i + 2]:
                m = re.search(r"\$\s?[\d,]+\.\d\d", x)
                if m:
                    return m.group(0).replace(" ", "")
    return ""


def shop_name(display, address):
    n = re.sub(r"\s*\(.*?\)", "", display or "").strip(' "\'')
    n = re.sub(r"(?i)\s*\b(sales|support|customer (care|service)|team|orders?|store|notifications?|no-?reply|via shopify)\s*$", "", n).strip(" -|,")
    if n and "@" not in n:
        return n[:50]
    return site(address.split("@")[-1]).split(".")[0].title()


# ---------------- Amazon ----------------
AMAZON_ID = re.compile(r"\b(\d{3}-\d{7}-\d{7})\b")
AMAZON_HEAD = re.compile(r"(?i)^(arriving|delivered|now (?:expected|arriving)|out for delivery|expected|delivery attempted|running late)\b")
AMAZON_SUBJECT = [("confirmed", r"ordered\b|your amazon\.com order (?:of|#)"), ("out_for_delivery", r"out for delivery|(?:now )?arriving today"), ("delivered", r"delivered\b"),
                  ("shipped", r"shipped\b|your amazon\.com order .*has shipped"), ("delayed", r"delivery estimate update|delay in shipping|problem during shipping|delivery attempted"),
                  ("update", r"delivery update\b"), ("cancelled", r".*order .*(?:has been|was) cancell?ed")]


def parse_amazon(subject, h, plain, base):
    subject = SPACE.sub(" ", subject).strip()
    status = next((s for s, rx in AMAZON_SUBJECT if re.match("(?i)" + rx, subject)), "")
    if not status:
        return None                                                      # refunds, returns, account mail, ads
    lines = html_lines(h) if h else text_lines(plain)
    if status == "update":
        if not re.search(r"(?i)\bdelayed\b|running late|later than expected", "\n".join(lines)):
            return None
        status = "delayed"
    boxes, head, total, pending = [], "", {}, 0
    for i, line in enumerate(lines):
        m = AMAZON_ID.search(line)
        if m:
            what = next((x for x in reversed(lines[pending:i]) if re.match(r"(?i)^\d+ (items?: )?[a-z]", x) and len(x) < 160), "")
            date_iso, window = eta_from(head, base["ts"]) if status not in ("delivered", "cancelled") else ("", "")
            boxes.append({"order_id": m.group(1), "items": amazon_items(what), "eta": date_iso, "window": window, "note": head or subject[:120]})
            head, pending = "", i + 1
        elif AMAZON_HEAD.match(line):
            if line.lower() not in ("delivered", "out for delivery"):    # those two alone are the progress bar's labels
                head = line
        elif re.match(r"(?i)^(grand )?total:?$", line) and boxes and i + 1 < len(lines):
            t = re.match(r"^\$[\d,]+\.\d\d", lines[i + 1])
            if t:
                total[boxes[-1]["order_id"]] = t.group(0)
    if not boxes:
        return None
    # the box number (shipmentId) is only in the links; the plain-text half keeps them readable, one per box, in order
    where = re.findall(r"(?s)(\d{3}-\d{7}-\d{7})\s+[^\n]*\s+(https://\S+)", SPACE.sub(" ", plain or ""))
    same = [w[0] for w in where] == [b["order_id"] for b in boxes]
    for n, b in enumerate(boxes):
        sid = re.search(r"[?&]shipmentId=([\w-]+)", where[n][1]) if same else None
        b["box"] = sid.group(1) if sid else ""
        b["track_url"] = "https://www.amazon.com/progress-tracker/package?orderId=%s&shipmentId=%s" % (b["order_id"], b["box"]) if sid else ""
        b["order_url"] = "https://www.amazon.com/your-orders/order-details?orderID=" + b["order_id"]
        b["total"] = total.get(b["order_id"], "")
    return dict(base, kind="amazon", status=status, blocks=boxes)


def amazon_items(line):
    """'3 items: 1 Desk Lamps, and 2 others', '2 Furniture items' or '2 Electronics' -> items. Amazon's emails name the kind of
    thing, not the product."""
    m = re.match(r"(?i)^(\d+) items?:\s*(.+)$", line)
    if not m:
        m = re.match(r"(?i)^(\d+) (.+?)(?: items?)?$", line)
        return [{"name": clean(m.group(2)), "qty": int(m.group(1))}] if m else []
    out = []
    for part in re.split(r",\s*(?:and\s+)?|\s+and\s+(?=\d)", m.group(2)):
        q = re.match(r"^(\d+)\s+(.+)$", part)
        name = clean(q.group(2) if q else part)
        out.append({"name": "Other items" if name in ("other", "others") else name, "qty": int(q.group(1)) if q else 1})
    if len(out) == 1:
        out[0]["qty"] = int(m.group(1))
    return out


# ---------------- eBay ----------------
def parse_ebay(subject, h, plain, base):
    lines = html_lines(h) if h else text_lines(plain)
    text = "\n".join(lines)
    m = re.search(r"\b(\d{2}-\d{5}-\d{5})\b", subject + "\n" + text)
    status = status_from(subject) or status_from("\n".join(lines[:8]))
    if not m or not status:
        return None
    title = re.search(r"(?i)(?:confirmed|shipped|delivered|delivery|on its way|on the way|update)\s*[:!-]\s*(.{4,})$", subject)
    items = items_from(lines)
    if not items and title:
        price = next((x for x in lines if PRICE.match(x)), "")
        items = [{"name": clean(re.sub(r"(\.\.\.|\u2026)$", "", title.group(1))), "qty": 1, **({"price": price} if price else {})}]
    day, window = eta_from(text, base["ts"])
    return dict(base, kind="store", store="eBay", order_id=m.group(1), status=status, items=items, total=total_from(lines), tracking=find_tracking(text),
                eta=day, window=window, order_url="https://www.ebay.com/mye/myebay/purchase", note=subject)


# ---------------- USPS Informed Delivery ----------------
def parse_digest(lines, base):
    text = "\n".join(lines)
    groups, section = {"today": [], "soon": [], "awaiting": []}, None
    start = next((i for i, x in enumerate(lines) if x.upper() == "PACKAGES"), len(lines))
    for x in lines[start:]:
        low = x.lower()
        for word, name in (("expected today", "today"), ("expected 1-2 days", "soon"), ("awaiting from sender", "awaiting"), ("outbound", None)):
            if low.startswith(word):
                section = name
        for t in find_tracking(x):
            if section and t["number"] not in groups[section]:
                groups[section].append(t["number"])
    letters = re.search(r"You have (\d+) mailpiece", text)
    senders = [x.split(":", 1)[1].strip() for x in lines[:start] if x.upper().startswith("FROM:")]
    return dict(base, kind="digest", letters=int(letters.group(1)) if letters else 0, senders=[s for s in senders if s], packages=groups)


# ---------------- the front door ----------------
def wanted(sender, subject):
    """Worth downloading the whole email? Decided from the From and Subject lines alone."""
    home = site(sender.split("@")[-1])
    if re.match(r"(?i)^\s*(re|fwd?|aw)\s*:", subject):
        return False
    if home in CARRIER_MAIL or home in ("amazon.com", "ebay.com"):
        return True
    return bool(ORDERISH.search(subject)) and not NOT_PROGRESS.search(subject)


def parse(raw):
    m = email.message_from_bytes(raw, policy=policy.default)
    subject = SPACE.sub(" ", str(m["subject"] or "")).strip()
    try:
        who = m["from"].addresses[0]
        sender, display = who.addr_spec.lower(), who.display_name
    except (AttributeError, IndexError, ValueError):
        return None
    try:
        ts = parsedate_to_datetime(m["date"]).timestamp()
    except (TypeError, ValueError, OverflowError):
        ts = time.time()
    if not wanted(sender, subject):
        return None
    base = {"ts": ts, "subject": subject, "sender": sender}
    h, plain = body(m, "html"), body(m, "plain")
    home = site(sender.split("@")[-1])
    if home == "amazon.com":
        return parse_amazon(subject, h, plain, base)
    if home == "ebay.com":
        return None if NOT_PROGRESS.search(subject) else parse_ebay(subject, h, plain, base)
    lines = html_lines(h) if h else text_lines(plain)
    text = "\n".join(lines)
    if "informeddelivery" in sender:
        return parse_digest(lines, base)
    if (m["List-Unsubscribe"] or str(m["Precedence"] or "").lower() == "bulk") and not NEWS.search(subject):
        return None
    tracking = find_tracking(text + "\n" + plain)
    day, window = eta_from(subject + "\n" + text, ts)
    if home in CARRIER_MAIL:
        if not tracking:
            return None
        frm = re.search(r"(?im)^(?:from|shipper|package shipped from|sender)\s*:?\s+(.{2,60})$", text)
        return dict(base, kind="carrier", carrier=CARRIER_MAIL[home], status=status_from(subject) or status_from("\n".join(lines[:6])), tracking=tracking[:1],
                    eta=day, window=window, shipper=frm.group(1).strip() if frm else "", note=subject)
    order_id = find_order_id(subject, lines)
    status = status_from(subject) or status_from("\n".join(lines[:15]))
    if not order_id or not status:
        return None
    where = next((a for a, w in links(h, sender) if re.search(r"(?i)view (your )?order|order (status|details)|track (your )?(order|package)", w)), "")
    return dict(base, kind="store", store=shop_name(display, sender), order_id=order_id, status=status, items=items_from(lines), total=total_from(lines),
                tracking=tracking, eta=day, window=window, order_url=where, note=subject)


__all__ = ["parse", "wanted", "track_url", "datetime"]
