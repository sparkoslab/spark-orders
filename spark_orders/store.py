"""The order book: a small SQLite file with orders, their boxes, and what happened when. Feed it parsed emails, oldest first."""
import json
import re
import sqlite3
import threading
import time
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from .parsers import track_url

RANK = {"": 0, "confirmed": 1, "shipped": 2, "out_for_delivery": 3, "delivered": 4}
OVER = ("delivered", "cancelled")
NEWS = ("cancelled", "delivered", "out_for_delivery", "delayed", "shipped", "confirmed")      # if one email changes several things, the first of these is the news
STALE_DAYS = 14          # no news for two weeks: stop calling it "on the way"

SCHEMA = """
pragma journal_mode=wal;
create table if not exists orders(key text primary key, store text, order_id text, placed real, total text default '', url text default '',
    items text default '[]', status text default '', status_ts real default 0, hidden integer default 0,
    ordered integer default 0);
create table if not exists boxes(key text primary key, order_key text, carrier text default '', tracking text default '', status text default '',
    status_ts real default 0, eta text default '', window text default '', url text default '', items text default '[]', shipper text default '');
create table if not exists events(id integer primary key, order_key text, box_key text, ts real, status text, note text);
create table if not exists alerts(id integer primary key autoincrement, key text, ts real, was text, now text, title text, store text, order_id text,
    count integer, boxes integer, eta text, window text, todo text default '[]');
create table if not exists seen(id text primary key);
create table if not exists kv(k text primary key, v text);
create index if not exists box_order on boxes(order_key);
create index if not exists box_tracking on boxes(tracking);
"""


def slug(s):
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())[:40]


def forward(old, new):
    """Emails arrive late and out of order, so a status only moves forward. A delay is always news; only real progress clears it."""
    if not new:
        return old
    if old in OVER:
        return old
    if new in ("cancelled", "delayed"):
        return new
    if old == "delayed":
        return new if RANK[new] >= 3 else old
    return new if RANK[new] > RANK.get(old, 0) else old


def merge(old, new):
    """The fullest item list wins; details seen later fill the gaps."""
    if not old:
        return new
    by = {slug(i["name"]): i for i in old}
    for n in new:
        o = by.get(slug(n["name"]))
        if o:
            for k in ("price", "variant"):
                if n.get(k) and not o.get(k):
                    o[k] = n[k]
    return old


class Book:
    def __init__(self, path):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.lock = threading.RLock()
        self.hooks = ()                                         # who wants to hear about news: set by alerts.Notifier
        if str(path) != ":memory:":
            Path(path).chmod(0o600)

    def close(self):
        with self.lock:
            self.db.close()

    def get(self, k, default=None):
        with self.lock:
            r = self.db.execute("select v from kv where k=?", (k,)).fetchone()
        return json.loads(r[0]) if r else default

    def put(self, k, v):
        with self.lock, self.db:
            self.db.execute("insert or replace into kv values(?,?)", (k, json.dumps(v)))

    def is_seen(self, mid):
        with self.lock:
            return self.db.execute("select 1 from seen where id=?", (mid,)).fetchone() is not None

    # ---- writing ----
    def add(self, mid, fact, history=False):
        """One parsed email (or None). Returns True when it was new. History goes in the feed, but nobody is told."""
        with self.lock, self.db:
            if self.db.execute("insert or ignore into seen values(?)", (mid,)).rowcount == 0:
                return False
            if fact:
                before = self._stand()
                {"store": self._store, "amazon": self._amazon, "carrier": self._carrier, "digest": self._digest}[fact["kind"]](fact)
                self._news(before, self._stand(), fact["ts"], () if history else self.hooks)
            return True

    def _stand(self):
        """Where every box and order stands: ({box: (order, status)}, {order: status})."""
        return ({r["key"]: (r["order_key"], r["status"] or "confirmed") for r in self.db.execute("select key, order_key, status from boxes")},
                {r["key"]: r["status"] for r in self.db.execute("select key, status from orders where hidden=0")})

    def _news(self, before, after, ts, hooks):
        """Compares before and after one email, so the same news from the shop and the carrier counts once. One alert per order at most."""
        moved = {k for k in after[0] if after[0][k] != before[0].get(k)}
        keys = {after[0][k][0] or k for k in moved} | {k for k in after[1] if after[1][k] != before[1].get(k)}
        for key in sorted(keys):
            mine = [k for k, (order, _) in after[0].items() if (order or k) == key]
            if key not in after[1] and mine != [key]:
                continue                                        # a hidden order
            if key not in mine:
                self.db.execute("update alerts set key=? where key in (%s)" % ",".join("?" * len(mine)), (key, *mine))      # a loose package found its order
            was = self._tally([s for k, (order, s) in before[0].items() if order == key or k in mine and not order], before[1].get(key))
            now = self._tally([after[0][k][1] for k in mine], after[1].get(key))
            to = next((s for s in NEWS if now[s] > was[s]), None)
            if not to:
                continue
            gone = next((s for s in reversed(NEWS) if was[s] > now[s]), "")
            hit = [k for k in mine if after[0][k][1] == to and before[0].get(k, ("", ""))[1] != to] or mine
            self._alert(key, ts, gone, to, hit, now, hooks if to != "confirmed" else ())      # you know that you just ordered something

    @staticmethod
    def _tally(boxes, order):
        if order in OVER:
            boxes = [order] * max(1, len(boxes))
        elif order is not None and not boxes:
            boxes = [order or "confirmed"]
        return Counter(boxes)

    def _alert(self, key, ts, was, now, hit, tally, hooks):
        o = self.db.execute("select * from orders where key=?", (key,)).fetchone()
        bs = [self.db.execute("select * from boxes where key=?", (k,)).fetchone() for k in hit]
        items = [i["name"] for b in bs for i in json.loads(b["items"])] or [i["name"] for i in json.loads(o["items"] if o else "[]")]
        store = o["store"] if o else bs[0]["shipper"].title() or bs[0]["carrier"] or "Package"
        title = items[0] + (" + %d more" % (len(items) - 1) if len(items) > 1 else "") if items else store
        day = date.fromtimestamp(ts).isoformat()
        eta, window = min(((b["eta"], b["window"]) for b in bs if b["eta"] >= day), default=("", "")) if now not in OVER else ("", "")
        self.db.execute("insert into alerts(key, ts, was, now, title, store, order_id, count, boxes, eta, window, todo) values(?,?,?,?,?,?,?,?,?,?,?,?)",
                        (key, ts, was, now, title, store, o["order_id"] if o else "", tally[now], sum(tally.values()) - (tally["cancelled"] if now != "cancelled" else 0),
                         eta, window, json.dumps(list(hooks))))

    @staticmethod
    def _told(r):
        d = {k: r[k] for k in ("id", "key", "ts", "title", "store", "order_id", "count", "boxes", "eta", "window")}
        return {**d, "from": r["was"], "to": r["now"], "todo": json.loads(r["todo"])}

    def waiting(self):
        with self.lock:
            return [self._told(r) for r in self.db.execute("select * from alerts where todo!='[]' order by ts, id")]

    def done(self, n, hook):
        with self.lock, self.db:
            r = self.db.execute("select todo from alerts where id=?", (n,)).fetchone()
            self.db.execute("update alerts set todo=? where id=?", (json.dumps([h for h in json.loads(r["todo"]) if h != hook]), n))

    def alerts(self, limit):
        """Newest first, each with the way its order has come so far. Hidden orders stay out."""
        with self.lock:
            rows = [self._told(r) for r in self.db.execute("select * from alerts where key not in (select key from orders where hidden=1) order by ts, id")]
        path = {}
        for a in rows:
            a.pop("todo")
            steps = path.setdefault(a["key"], [])
            if not steps or steps[-1] != a["to"]:
                steps.append(a["to"])
            a["path"] = list(steps)
        return rows[::-1][:limit]

    def _event(self, order, box, ts, status, note):
        self.db.execute("insert into events(order_key, box_key, ts, status, note) values(?,?,?,?,?)", (order, box, ts, status, (note or "")[:200]))

    def _order(self, store, oid, ts, items=(), total="", url="", status="", note=""):
        key = slug(store) + ":" + re.sub(r"^0+(?=\w)", "", oid.lstrip("#").upper())
        r = self.db.execute("select * from orders where key=?", (key,)).fetchone()
        if not r:
            self.db.execute("insert into orders(key, store, order_id, placed) values(?,?,?,?)", (key, store, oid, ts))
            r = self.db.execute("select * from orders where key=?", (key,)).fetchone()
        new = forward(r["status"], status)
        self.db.execute("update orders set placed=min(placed,?), total=coalesce(nullif(total,''),?), url=coalesce(nullif(url,''),?), items=?, status=?, status_ts=max(status_ts,?) where key=?",
                        (ts, total, url, json.dumps(merge(json.loads(r["items"]), list(items))), new, ts, key))
        if new != r["status"]:
            self._event(key, None, ts, new, note)
        return key

    def _box(self, key, order=None, carrier="", tracking="", ts=0, status="", eta="", window="", url="", items=(), shipper="", note=""):
        r = self.db.execute("select * from boxes where key=?", (key,)).fetchone()
        if not r and tracking:
            r = self.db.execute("select * from boxes where tracking=? order by order_key is null limit 1", (tracking,)).fetchone()
        if not r:
            self.db.execute("insert into boxes(key, order_key) values(?,?)", (key, order))
            r = self.db.execute("select * from boxes where key=?", (key,)).fetchone()
        key, new = r["key"], forward(r["status"], status)
        if order and not r["order_key"]:                        # the carrier wrote first; now we know whose box it is
            self.db.execute("update boxes set order_key=? where key=?", (order, key))
            self.db.execute("update events set order_key=? where box_key=?", (order, key))
        newest = ts >= r["status_ts"]
        self.db.execute("update boxes set carrier=coalesce(nullif(carrier,''),?), tracking=coalesce(nullif(tracking,''),?), url=coalesce(nullif(url,''),?),"
                        " shipper=coalesce(nullif(shipper,''),?), items=?, status=?, status_ts=max(status_ts,?), eta=?, window=? where key=?",
                        (carrier, tracking, url, shipper, json.dumps(merge(json.loads(r["items"]), list(items))), new, ts,
                         eta if eta and newest else r["eta"], window if eta and newest else r["window"], key))
        if new != r["status"] and new != "confirmed":
            self._event(order or r["order_key"], key, ts, new, note)
        return key

    def _store(self, f):
        key = self._order(f["store"], f["order_id"], f["ts"], f["items"], f["total"], f["order_url"], f["status"], f["note"])
        moving = f["status"] if f["status"] != "confirmed" else ""
        for t in f["tracking"]:
            self._box("trk:" + t["number"], key, t["carrier"], t["number"], f["ts"], moving or "shipped", f["eta"], f["window"],
                      track_url(t["carrier"], t["number"]), (), "", f["note"])
        if not f["tracking"]:
            boxes = self.db.execute("select key from boxes where order_key=?", (key,)).fetchall()
            if boxes and moving in ("delivered", "cancelled") or len(boxes) == 1 and moving:
                for b in boxes:
                    self._box(b["key"], ts=f["ts"], status=moving, eta=f["eta"], window=f["window"], note=f["note"])
            elif f["eta"] and not boxes:
                self._box("eta:" + key, key, ts=f["ts"], status=f["status"], eta=f["eta"], window=f["window"], note=f["note"])
        elif self.db.execute("select 1 from boxes where key=?", ("eta:" + key,)).fetchone():
            self.db.execute("delete from boxes where key=?", ("eta:" + key,))      # the real tracking number replaces the stand-in

    def _amazon(self, f):
        """Amazon only gives a box its number when it ships. Until then a box is a stand-in ("amz?") that the real one takes over."""
        orders = {}
        for n, b in enumerate(f["blocks"]):
            order = self._order("Amazon", b["order_id"], f["ts"], (), b["total"], b["order_url"], "", b["note"])
            orders.setdefault(order, []).append(b)
            known = {r["key"]: r["status"] for r in self.db.execute("select key, status from boxes where order_key=?", (order,))}
            names = {k: {slug(i["name"]) for i in self._items(k)} for k in known}
            want = {slug(i["name"]) for i in b["items"]}
            if b["box"]:
                key = "amz:%s:%s" % (b["order_id"], b["box"])            # one box can carry two orders
                if key not in known:
                    waiting = [k for k in known if k.startswith("amz?")]
                    # Amazon also gives a box a new number when it is packed again: same things, and the old one never arrived
                    redone = [k for k in known if k.startswith("amz:") and known[k] in ("shipped", "delayed") and names[k] == want] if f["status"] == "delivered" else []
                    match = next((k for k in waiting if want & names[k]), waiting[0] if len(waiting) == 1 else redone[0] if redone else None)
                    if match:
                        self.db.execute("update boxes set key=?, url='', items='[]' where key=?", (key, match))
                        self.db.execute("update events set box_key=? where box_key=?", (key, match))
            else:
                key = next((k for k in known if want and want == names[k]), None) or "amz?%s:%d" % (order, len(orders[order]))
            self._box(key, order, "Amazon", "", f["ts"], f["status"], b["eta"], b["window"], b["track_url"], b["items"], "", b["note"])
            if f["status"] == "confirmed" and not self.db.execute("select 1 from events where order_key=? and status='confirmed'", (order,)).fetchone():
                self._event(order, None, f["ts"], "confirmed", f["subject"])
        for order, blocks in orders.items():
            if f["status"] == "confirmed":
                self.db.execute("update orders set ordered=max(ordered,?) where key=?", (sum(self._count(b["items"]) for b in blocks), order))
            want = self.db.execute("select ordered from orders where key=?", (order,)).fetchone()["ordered"]
            real = [r["key"] for r in self.db.execute("select key from boxes where order_key=? and key like 'amz:%'", (order,))]
            if want and sum(self._count(self._items(k)) for k in real) >= want:      # everything ordered is in a real box now
                self.db.execute("delete from boxes where order_key=? and key like 'amz?%'", (order,))

    @staticmethod
    def _count(items):
        return max(1, sum(i.get("qty", 1) for i in items))

    def _items(self, box):
        r = self.db.execute("select items from boxes where key=?", (box,)).fetchone()
        return json.loads(r["items"]) if r else []

    def _carrier(self, f):
        t = f["tracking"][0]
        carrier = t["carrier"] or f["carrier"]
        self._box("trk:" + t["number"], None, carrier, t["number"], f["ts"], f["status"] or "shipped", f["eta"], f["window"], track_url(carrier, t["number"]), (), f["shipper"], f["note"])

    def _digest(self, f):
        old = self.get("digest") or {"ts": 0}
        if f["ts"] >= old["ts"]:
            self.db.execute("insert or replace into kv values('digest',?)", (json.dumps({k: f[k] for k in ("ts", "letters", "senders", "packages")}),))
        day = date.fromtimestamp(f["ts"]).isoformat()
        for n in f["packages"]["today"]:
            for r in self.db.execute("select key from boxes where tracking=?", (n,)).fetchall():
                self._box(r["key"], ts=f["ts"], status="shipped", eta=day, note="USPS expects it today")

    def mark(self, key, what):
        with self.lock, self.db:
            if what == "hide":
                return self.db.execute("update orders set hidden=1 where key=?", (key,)).rowcount
            now = time.time()
            r = self.db.execute("select 1 from orders where key=?", (key,)).fetchone()
            if r:
                self.db.execute("update orders set status='delivered', status_ts=? where key=?", (now, key))
                self.db.execute("update boxes set status='delivered', status_ts=? where order_key=? and status not in ('delivered','cancelled')", (now, key))
                self._event(key, None, now, "delivered", "Marked by you")
                return 1
            n = self.db.execute("update boxes set status='delivered', status_ts=? where key=? and order_key is null", (now, key)).rowcount
            if n:
                self._event(None, key, now, "delivered", "Marked by you")
            return n

    # ---- reading ----
    def view(self, now=None):
        now = now or time.time()
        with self.lock:
            orders = [dict(r) for r in self.db.execute("select * from orders where hidden=0")]
            boxes = [dict(r) for r in self.db.execute("select * from boxes")]
            events = [dict(r) for r in self.db.execute("select * from events order by ts, id")]
        today = date.fromtimestamp(now).isoformat()
        by_order, loose = {}, []
        for b in boxes:
            b["items"] = json.loads(b["items"])
            late = b["status"] == "out_for_delivery" and now - b["status_ts"] > 36 * 3600
            b["status"] = "probably_delivered" if late else b["status"] or "confirmed"      # the carrier never sent the last scan
            if b["eta"] < today and b["status"] not in ("delivered", "probably_delivered"):
                b["eta"] = b["window"] = ""                                                  # that day has passed: don't promise it
            if b["status"] == "out_for_delivery" and not b["eta"]:
                b["eta"] = today
            (by_order.setdefault(b["order_key"], []) if b["order_key"] else loose).append(b)
        out = []
        for o in orders:
            bs = by_order.get(o["key"], [])
            out.append(self._shape(o["key"], o["store"], o["order_id"], o["placed"], o["total"], o["url"], json.loads(o["items"]), bs, o["status"], o["status_ts"],
                                   [e for e in events if e["order_key"] == o["key"]], now))
        hidden = {r[0] for r in self.db.execute("select key from orders where hidden=1")}
        for b in loose:
            if b["order_key"] not in hidden:
                out.append(self._shape(b["key"], b["shipper"].title() or b["carrier"] or "Package", "", b["status_ts"], "", "", b["items"], [b], b["status"], b["status_ts"],
                                       [e for e in events if e["box_key"] == b["key"]], now))
        out.sort(key=lambda o: -o["placed"])
        return {"now": now, "today": today, "orders": out, "digest": self.get("digest")}

    @staticmethod
    def _once(events):
        """A shop's email moves the order and its box. That is one line in the story, not two."""
        out = []
        for e in events:
            if not out or (e["ts"], e["status"], e["note"]) != (out[-1]["ts"], out[-1]["status"], out[-1]["note"]):
                out.append({k: e[k] for k in ("ts", "status", "note")})
        return out

    @staticmethod
    def _shape(key, store, oid, placed, total, url, items, boxes, status, ts, events, now):
        st = [b["status"] for b in boxes if b["status"] != "cancelled"]
        if status == "cancelled" or boxes and not st:
            word = "cancelled"
        elif not st:
            word = status or "confirmed"
        elif all(s == "delivered" for s in st) or status == "delivered":
            word = "delivered"
        elif all(s in ("delivered", "probably_delivered") for s in st):
            word = "probably_delivered"
        else:
            going = [s for s in st if s not in ("delivered", "probably_delivered")]
            word = "delayed" if "delayed" in going else max(going, key=lambda s: RANK.get(s, 0))
            if word == "confirmed" and len(going) < len(st):
                word = "shipped"
        last = max([ts] + [b["status_ts"] for b in boxes])
        etas = sorted(b["eta"] for b in boxes if b["eta"] and b["status"] not in ("delivered", "probably_delivered", "cancelled"))
        if word in ("confirmed", "shipped", "delayed") and now - last > STALE_DAYS * 86400 and not etas:
            word = "quiet"
        first = next((b for b in boxes if etas and b["eta"] == etas[0]), None)
        return {"key": key, "store": store, "order_id": oid, "placed": placed, "total": total, "url": url, "items": items or [i for b in boxes for i in b["items"]],
                "boxes": [{k: b[k] for k in ("key", "carrier", "tracking", "status", "status_ts", "eta", "window", "url", "items")} for b in boxes],
                "status": word, "last": last, "eta": etas[0] if etas else "", "window": first["window"] if first else "",
                "events": Book._once(events)}


def day_after(iso, n):
    return (date.fromisoformat(iso) + timedelta(days=n)).isoformat()
