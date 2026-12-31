"""Reads your mailbox over IMAP and changes nothing in it: folders are opened read-only and emails are fetched with PEEK, so they stay
unread. Only emails that look like orders (judged by From and Subject) are downloaded; the rest are never opened."""
import email
import hashlib
import imaplib
import os
import re
import ssl
import threading
import time
from datetime import date, timedelta
from email import policy
from pathlib import Path

from . import parsers

HEADERS = "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT MESSAGE-ID)])"
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()        # IMAP dates are English whatever this computer speaks


class MailError(Exception):
    pass


def imap_date(d):
    return "%02d-%s-%d" % (d.day, MONTHS[d.month - 1], d.year)


def mail_id(raw):
    """The same email in two mailboxes counts once."""
    m = re.search(rb"(?im)^message-id:\s*(\S+)", raw[:65536])
    return hashlib.sha256(m.group(1) if m else raw).hexdigest()[:32]


def who_and_what(head):
    m = email.message_from_bytes(head, policy=policy.default)
    try:
        sender = m["from"].addresses[0].addr_spec
    except (AttributeError, IndexError, ValueError):
        sender = ""
    return sender, str(m["subject"] or "")


def check_config(c):
    boxes = c.get("mailboxes")
    if not isinstance(boxes, list) or not boxes:
        raise MailError('config.json needs a "mailboxes" list: see config.example.json')
    for b in boxes:
        for k in ("server", "user"):
            if not isinstance(b, dict) or not b.get(k):
                raise MailError('config.json: every mailbox needs "%s"' % k)
        if not (b.get("password") or os.environ.get(b.get("password_env") or "")):
            raise MailError("config.json: no password for %s" % b.get("name", b["user"]))
    return boxes


class Mailbox:
    def __init__(self, c, book, days=60):
        self.server, self.port = c["server"], int(c.get("port", 993))
        self.user, self.folder = c["user"], c.get("folder", "INBOX")
        self.password = c.get("password") or os.environ[c["password_env"]]
        self.name = c.get("name") or c["user"].split("@")[-1]
        self.ca = c.get("ca_file")                              # only for a mail server with its own certificate
        self.book, self.days = book, days
        self.place = "uid:" + hashlib.sha256(("%s|%s|%s" % (self.server, self.user, self.folder)).encode()).hexdigest()[:16]

    def fetch(self):
        """New order emails as [(id, facts)], and the bookmark to save once they are in the book."""
        try:
            box = imaplib.IMAP4_SSL(self.server, self.port, ssl_context=ssl.create_default_context(cafile=self.ca), timeout=45)
        except (OSError, ssl.SSLError) as e:
            raise MailError("can't reach %s: %s" % (self.server, e)) from None
        try:
            try:
                box.login(self.user, self.password)
            except imaplib.IMAP4.error:
                raise MailError("%s didn't accept the password. Most services need an app password here." % self.server) from None
            if box.select('"%s"' % self.folder.replace('"', ""), readonly=True)[0] != "OK":
                raise MailError("there is no folder called %s" % self.folder)
            era = int((box.response("UIDVALIDITY")[1] or [b"0"])[0] or 0)
            mark = self.book.get(self.place) or {}
            last = mark.get("uid", 0) if mark.get("era") == era else 0
            since = imap_date(date.today() - timedelta(days=self.days))
            query = ("UID", "%d:*" % (last + 1), "SINCE", since) if last else ("SINCE", since)
            ok, data = box.uid("SEARCH", *query)
            if ok != "OK":
                raise MailError("the mailbox refused the search")
            uids = [u for u in map(int, (data[0] or b"").split()) if u > last]
            facts = []
            for at in range(0, len(uids), 200):
                keep = [u for u, head in self.get(box, uids[at:at + 200], HEADERS) if parsers.wanted(*who_and_what(head))]
                for n in range(0, len(keep), 10):
                    for _, raw in self.get(box, keep[n:n + 10], "(BODY.PEEK[])"):
                        facts.append(read(raw))
            return facts, {"era": era, "uid": max(uids, default=last)}
        except (imaplib.IMAP4.error, OSError) as e:
            raise MailError("the connection to %s broke: %s" % (self.server, e)) from None
        finally:
            try:
                box.logout()
            except (imaplib.IMAP4.error, OSError):
                pass

    @staticmethod
    def get(box, uids, what):
        if not uids:
            return []
        ok, data = box.uid("FETCH", ",".join(map(str, uids)), what)
        if ok != "OK":
            raise MailError("the mailbox refused to hand over an email")
        out = []
        for i, d in enumerate(data):
            if isinstance(d, tuple):
                after = data[i + 1] if i + 1 < len(data) and isinstance(data[i + 1], bytes) else b""
                m = re.search(rb"UID (\d+)", d[0]) or re.search(rb"UID (\d+)", after)
                if m:
                    out.append((int(m.group(1)), d[1]))
        return out


def read(raw):
    """(id, facts). One strange email must not stop the rest."""
    try:
        return mail_id(raw), parsers.parse(raw)
    except Exception as e:
        return mail_id(raw), {"kind": "unreadable", "why": "%s: %s" % (type(e).__name__, e), "ts": 0}


def store(book, facts, history=()):
    """Oldest first, across all mailboxes. Returns how many were new orders or updates. No alerts are sent for the ids in history."""
    n = 0
    for mid, f in sorted(facts, key=lambda x: x[1]["ts"] if x[1] else 0):
        if f and f["kind"] == "unreadable":
            book.put("unreadable", (book.get("unreadable") or 0) + 1)
            f = None
        n += bool(book.add(mid, f, mid in history) and f)
    return n


def import_folder(book, folder):
    """Every .eml under a folder. Returns (emails read, order emails)."""
    files = sorted(Path(folder).expanduser().rglob("*.eml"))
    facts = [read(p.read_bytes()) for p in files]
    return len(files), store(book, facts, {mid for mid, _ in facts})


class Watcher:
    """Checks every mailbox now and then in the background."""

    def __init__(self, book, config, after=None):
        self.book, self.after = book, after                     # after: called when a check is done
        self.boxes = [Mailbox(c, book, int(config.get("days", 60))) for c in check_config(config)]
        self.every = max(1, float(config.get("check_minutes", 10))) * 60
        self.state = [{"name": b.name, "ok": None, "error": "", "checked": 0} for b in self.boxes]
        self.busy, self.wake = threading.Lock(), threading.Event()

    def check(self):
        with self.busy:
            facts, marks, history = [], [], set()
            for b, s in zip(self.boxes, self.state):
                first = self.book.get(b.place) is None             # weeks of old mail: fill the page, send no alerts
                try:
                    got, mark = b.fetch()
                    facts += got
                    history.update(mid for mid, _ in got if first)
                    marks.append((b.place, mark))
                    s.update(ok=True, error="", checked=time.time())
                except MailError as e:
                    s.update(ok=False, error=str(e))
            n = store(self.book, facts, history)
            for place, mark in marks:                              # saved last: a crash halfway means reading again, not missing one
                self.book.put(place, mark)
        if self.after:
            self.after()
        return n

    def run(self):
        while True:
            try:
                self.check()
            except Exception as e:
                print("mail check failed: %r" % e, flush=True)
            self.wake.wait(self.every)
            self.wake.clear()

    def start(self):
        threading.Thread(target=self.run, daemon=True).start()
