"""Emails laid out like Amazon's, for the tests. The demo inbox has invented shops only."""
from spark_orders.demo import mail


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
