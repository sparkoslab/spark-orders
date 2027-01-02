"""The demo inbox: made-up emails, dated around right now, that go through exactly the same reader as real ones.
The shops, the courier, the order numbers and the tracking numbers are all invented, and the numbers fit no real carrier."""
import html
from datetime import datetime, time as dt_time, timedelta
from email.message import EmailMessage
from email.utils import format_datetime

NOW = datetime.now


def mail(when, sender, subject, lines, link=("", "")):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Date"] = sender, "you@home.example", subject, format_datetime(when.astimezone())
    m["Message-ID"] = "<%s.%d@demo.example>" % ("".join(c for c in subject.lower() if c.isalnum())[:40], when.timestamp())
    m.set_content("\n".join(lines) + ("\n%s\n%s\n" % (link[1], link[0]) if link[0] else "\n"))
    rows = "".join("<tr><td>%s</td></tr>" % html.escape(x) for x in lines)
    m.add_alternative("<html><body><table>%s</table>%s</body></html>" % (rows, '<a href="%s">%s</a>' % (html.escape(link[0]), link[1]) if link[0] else ""), subtype="html")
    return m.as_bytes()


def shop(when, name, host, status, oid, items, total="", ship=(), eta=""):
    subject = {"confirmed": "Order #%s confirmed", "shipped": "A shipment from order #%s is on the way", "out": "A shipment from order #%s is out for delivery",
               "delivered": "A shipment from order #%s has been delivered", "cancelled": "Order #%s has been canceled"}[status] % oid
    lines = [name, "Order #" + oid]
    lines += ["Thank you for your purchase!"] if status == "confirmed" else []
    lines += ["Estimated delivery date: " + eta] if eta else []
    lines += ["%s tracking number: %s" % ship] if ship else []
    for title, variant, qty, price in items:
        lines += ["%s \u00d7 %d" % (title, qty), variant, price]
    return mail(when, '"%s" <orders@%s>' % (name, host), subject, lines + (["Total", total] if total else []), ("https://%s/orders/%s" % (host, oid), "View your order"))


def day(t):
    return "%s, %s %d" % (t.strftime("%A"), t.strftime("%B"), t.day)


BY = ((19, "by 8 PM"), (21, "by 10 PM"))               # what a shop still promises for today, until this hour


def today(t):
    return " ".join([day(t)] + [words for hour, words in BY if t.hour < hour][:1])


def inbox(now=None):
    """(emails already there, emails that arrive one by one when you press Check mail)"""
    now = now or NOW()
    on = lambda d: day(now + timedelta(days=d))                      # noqa: E731

    def at(days, clock, back=0):
        """So many days ago at this time. This morning's emails, seen before they are due: `back` minutes ago."""
        t = datetime.combine(now.date() - timedelta(days=days), dt_time(*map(int, clock.split(":"))))
        return t if t < now else now - timedelta(minutes=back)
    number = "KWDEMO000000%02d".__mod__
    parcel = lambda n: ("Kitewing Parcel", number(n))                # noqa: E731
    courier = lambda when, subject, n, *lines: mail(when, '"Kitewing Parcel" <updates@kitewing.example>', subject, [*lines, "Tracking number: " + number(n)])      # noqa: E731
    home, coffee_shop, audio = ("Lampwick & Kettle", "lampwick.example"), ("Cedar & Pine Coffee", "cedarpine.example"), ("Hushwood Audio", "hushwood.example")
    camera_shop, garden = ("Secondhand Shutter", "shutter.example"), ("Juniper Garden Supply", "junipergarden.example")
    books, trail = ("Inkwell Otter Books", "inkwellotter.example"), ("Mudpuddle Trail Shoes", "mudpuddle.example")
    lamp, kettle = [("Desk Lamp", "Brass", 1, "$39.49"), ("USB-C Cable", "6 ft", 2, "$10.99")], [("Electric Kettle", "1.7 quarts", 1, "$39.99")]
    dog, camera = [("Dog Food", "Chicken and rice / 30 lb", 1, "$54.98")], [("Vintage 35mm Film Camera", "Tested", 1, "$84.00")]
    coffee = [("Harvest Blend Coffee", "Whole bean / 2 lb", 2, "$24.00"), ("Pour-Over Filters", "100 pack", 1, "$8.50")]
    phones = [("Studio Headphones", "Graphite", 1, "$189.00")]
    seeds = [("Raised Bed Kit", "4 ft x 8 ft cedar", 1, "$129.00"), ("Tomato Seeds", "Heirloom mix", 3, "$4.25")]
    book = [("The Lighthouse Atlas", "Hardcover", 1, "$38.00")]
    shoes = [("Trail Running Shoes", "Size 10 / Blue", 1, "$118.00")]
    there = [
        shop(at(2, "19:42"), *home, "confirmed", "LK-20481", lamp, "$61.47", eta=on(0)),
        shop(at(1, "10:15"), *home, "shipped", "LK-20481", lamp, ship=parcel(11), eta=on(0)),
        shop(at(0, "7:12", 95), *home, "out", "LK-20481", lamp, ship=parcel(11), eta=today(now)),
        shop(at(1, "8:31"), *home, "confirmed", "LK-20496", kettle, "$39.99", eta=on(1)),
        shop(at(1, "17:20"), *home, "shipped", "LK-20496", kettle, ship=parcel(12), eta=on(1)),
        shop(at(6, "20:04"), *home, "confirmed", "LK-20377", dog, "$54.98", eta=on(-4)),
        shop(at(4, "15:37"), *home, "delivered", "LK-20377", dog, ship=parcel(13)),
        shop(at(3, "9:26"), *coffee_shop, "confirmed", "CP2041", coffee, "$56.50"),
        shop(at(2, "16:08"), *coffee_shop, "shipped", "CP2041", coffee, ship=parcel(14), eta=on(1)),
        courier(at(1, "20:45"), "Your package is scheduled for delivery " + on(1), 14, "Your package is on the way", "From CEDAR & PINE COFFEE",
                "Scheduled delivery: " + on(1), "2:15 PM - 6:15 PM"),
        shop(at(3, "21:13"), *camera_shop, "confirmed", "SS-7730", camera, "$91.20"),
        shop(at(2, "11:50"), *camera_shop, "shipped", "SS-7730", camera, ship=parcel(15), eta=on(3)),
        shop(at(6, "12:22"), *audio, "confirmed", "HA-3318", phones, "$189.00"),
        shop(at(5, "9:41"), *audio, "shipped", "HA-3318", phones, ship=parcel(16), eta=on(-1)),
        courier(at(1, "14:06"), "Your package is delayed", 16, "Your package is delayed", "New expected delivery: " + on(2)),
        shop(at(1, "18:33"), *garden, "confirmed", "JG-5520", seeds, "$141.75"),
        shop(at(5, "19:17"), *books, "confirmed", "OB-3087", book, "$42.10"),
        shop(at(4, "10:48"), *books, "shipped", "OB-3087", book, ship=parcel(17)),
        shop(at(1, "13:29"), *books, "delivered", "OB-3087", book, ship=parcel(17)),
        shop(at(9, "18:55"), *trail, "confirmed", "MT-7719", shoes, "$118.00"),
        shop(at(8, "11:02"), *trail, "cancelled", "MT-7719", shoes),
        courier(at(1, "9:55"), "Your package is on its way", 18, "From: WOBBLEPOT POTTERY", "Expected delivery: " + on(4)),
        mail(at(0, "6:30", 155), '"Morning mail" <informeddelivery@kitewing.example>', "Your Daily Digest", ["You have 3 mailpiece(s) arriving soon", "MAIL",
             "FROM: Public Library", "FROM: Credit Union", "FROM: Dentist", "PACKAGES", "Expected 1-2 Days", "%s number: %s" % parcel(12), "%s number: %s" % parcel(14)]),
    ]
    later = [
        lambda t: shop(t, *home, "delivered", "LK-20481", lamp, ship=parcel(11)),
        lambda t: shop(t, *garden, "shipped", "JG-5520", seeds, ship=parcel(19), eta=day(t + timedelta(days=4))),
        lambda t: courier(t, "Your package is out for delivery", 16, "Out for delivery", "Scheduled delivery: " + today(t)),
    ]
    return there, later
