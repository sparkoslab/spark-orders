"""The demo inbox: made-up emails, dated around right now, that go through exactly the same reader as real ones.
Shops, people, order numbers and tracking numbers are all invented."""
import html
from datetime import datetime, timedelta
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


def amazon(when, status, oid, items, head, box="", total=""):
    word = {"ordered": "Ordered", "shipped": "Shipped", "out": "Out for delivery", "delivered": "Delivered"}[status]
    sender = {"ordered": "auto-confirm", "delivered": "order-update"}.get(status, "shipment-tracking")
    n = sum(q for q, _ in items)
    count = "%d item%s" % (n, "s" * (n > 1))
    lines = [word, "Ordered", "Shipped", "Out for delivery", "Delivered", head, count + ": " + ", ".join("%d %s" % i for i in items), "Sam - SPRINGFIELD", "Order # " + oid]
    link = ("https://www.amazon.com/progress-tracker/package?orderId=%s&shipmentId=%s" % (oid, box), "Track package") if box else ("", "")
    m = mail(when, '"Amazon.com" <%s@amazon.com>' % sender, "%s %s: %s" % (word, count, ", ".join(x for _, x in items)), lines + (["Grand Total:", total] if total else []))
    if box:                                                          # like the real ones: the box number is only in the plain-text link
        m = m.replace(("Order # " + oid).encode(), ("Order # %s\n\nTrack package\n%s" % (oid, link[0])).encode(), 1)
    return m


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


def inbox(now=None):
    """(emails already there, emails that arrive one by one when you press Check now)"""
    now = now or NOW()
    ago = lambda d, h=0: now - timedelta(days=d, hours=h)            # noqa: E731
    on = lambda d: now + timedelta(days=d)                           # noqa: E731
    morning = now - timedelta(minutes=95)
    lamp, tea = [(1, "Desk Lamp"), (2, "USB-C Cable")], [(1, "Electric Kettle")]
    coffee = [("Harvest Blend Coffee", "Whole bean / 2 lb", 2, "$24.00"), ("Pour-Over Filters", "100 pack", 1, "$8.50")]
    phones = [("Studio Headphones", "Graphite", 1, "$189.00")]
    seeds = [("Raised Bed Kit", "4 ft x 8 ft cedar", 1, "$129.00"), ("Tomato Seeds", "Heirloom mix", 3, "$4.25")]
    book = [("The Lighthouse Atlas", "Hardcover", 1, "$38.00")]
    shoes = [("Trail Running Shoes", "Size 10 / Blue", 1, "$118.00")]
    ups, usps, usps2, fedex, usps3 = "1ZDEMO000000000001", "9400100000000000000011", "9400100000000000000028", "000000001234", "9400100000000000000035"
    there = [
        amazon(ago(2, 3), "ordered", "111-0000001-0000001", lamp, "Arriving " + day(now), total="$61.47"),
        amazon(ago(1, 2), "shipped", "111-0000001-0000001", lamp, "Arriving tomorrow", "DEMOa1"),
        amazon(morning, "out", "111-0000001-0000001", lamp, "Arriving today by 8 PM", "DEMOa1"),
        amazon(ago(1, 5), "ordered", "111-0000002-0000002", tea, "Arriving " + day(on(1)), total="$39.99"),
        amazon(ago(0, 6), "shipped", "111-0000002-0000002", tea, "Arriving " + day(on(1)), "DEMOb1"),
        amazon(ago(6), "ordered", "111-0000003-0000003", [(1, "Dog Food")], "Arriving " + day(ago(4)), total="$54.98"),
        amazon(ago(4, 1), "delivered", "111-0000003-0000003", [(1, "Dog Food")], "Delivered " + (ago(4)).strftime("%A"), "DEMOc1"),
        shop(ago(3, 4), "Cedar & Pine Coffee", "cedarpine.example", "confirmed", "CP2041", coffee, "$56.50"),
        shop(ago(2, 1), "Cedar & Pine Coffee", "cedarpine.example", "shipped", "CP2041", coffee, "", ("UPS", ups), day(on(1))),
        mail(ago(0, 9), '"UPS" <mcinfo@ups.com>', "UPS Update: Package Scheduled for Delivery %s" % day(on(1)), ["Your package is on the way", "From CEDAR & PINE COFFEE",
             "Scheduled delivery: " + day(on(1)), "2:15 PM - 6:15 PM", "Tracking Number: " + ups]),
        mail(ago(3), '"eBay" <ebay@ebay.com>', "Order confirmed: Vintage 35mm Film Camera, Tested", ["Your order is confirmed", "Vintage 35mm Film Camera, Tested", "$84.00",
             "Order number: 10-00000-00001", "Total", "$91.20"]),
        mail(ago(2), '"eBay" <ebay@ebay.com>', "Shipped: Vintage 35mm Film Camera, Tested", ["Your order is on its way", "Order number: 10-00000-00001",
             "Estimated delivery: " + day(on(3)), "USPS tracking number: " + usps]),
        shop(ago(6, 2), "Northlight Audio", "northlight.example", "confirmed", "88213", phones, "$189.00"),
        shop(ago(5), "Northlight Audio", "northlight.example", "shipped", "88213", phones, "", ("FedEx", fedex), day(ago(1))),
        mail(ago(1), '"FedEx" <trackingupdates@fedex.com>', "Delivery exception for your FedEx package", ["Your shipment is delayed", "FedEx tracking number: " + fedex,
             "New expected delivery: " + day(on(2))]),
        shop(ago(0, 20), "Juniper Garden Supply", "junipergarden.example", "confirmed", "JG-5520", seeds, "$141.75"),
        shop(ago(5, 3), "Harbor Books", "harborbooks.example", "confirmed", "30871", book, "$42.10"),
        shop(ago(4, 2), "Harbor Books", "harborbooks.example", "shipped", "30871", book, "", ("USPS", usps2)),
        shop(ago(1, 1), "Harbor Books", "harborbooks.example", "delivered", "30871", book, "", ("USPS", usps2)),
        shop(ago(9), "Ridgeline Outfitters", "ridgeline.example", "confirmed", "R7719", shoes, "$118.00"),
        shop(ago(8), "Ridgeline Outfitters", "ridgeline.example", "cancelled", "R7719", shoes),
        mail(ago(1, 4), '"USPS" <auto-reply@usps.com>', "USPS Expected Delivery by %s" % day(on(4)), ["Your item is on its way", "From: BLUE HERON POTTERY",
             "Expected delivery: " + day(on(4)), "USPS tracking number: " + usps3]),
        mail(morning - timedelta(hours=1), '"USPS Informed Delivery" <digest@informeddelivery.usps.com>', "Your Daily Digest", ["You have 3 mailpiece(s) arriving soon", "MAIL",
             "FROM: Springfield Public Library", "FROM: Maple Credit Union", "FROM: Evergreen Dental", "PACKAGES", "Expected 1-2 Days", usps, "Awaiting from Sender", usps3]),
    ]
    later = [
        lambda t: amazon(t, "delivered", "111-0000001-0000001", lamp, "Delivered today", "DEMOa1"),
        lambda t: shop(t, "Juniper Garden Supply", "junipergarden.example", "shipped", "JG-5520", seeds, "", ("UPS", "1ZDEMO000000000002"), day(t + timedelta(days=4))),
        lambda t: mail(t, '"FedEx" <trackingupdates@fedex.com>', "Your FedEx package is out for delivery", ["Out for delivery", "FedEx tracking number: " + fedex, "Scheduled delivery: today by 7 PM"]),
    ]
    return there, later
