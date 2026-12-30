#!/usr/bin/env python3
"""Spark Orders: every order and delivery on one page, read from your own mailbox by your own computer.

    python3 server.py                       open http://localhost:8333 (demo inbox until you add config.json)
    python3 server.py --import ~/mails      read a folder of saved .eml files instead of a mailbox
    python3 server.py --lan                 also usable from other devices on your home network, with a key

The only thing it ever connects to is the mail server you name in config.json."""
import json
import sys
import threading
import time
from pathlib import Path

from spark_orders import demo, mailbox, web
from spark_orders.store import Book

ROOT = Path(__file__).resolve().parent


class Orders:
    def __init__(self, book, watcher=None, later=None):
        self.book, self.watcher, self.later, self.lock = book, watcher, later, threading.Lock()

    def view(self, _=None):
        w = self.watcher
        return {**self.book.view(), "demo": self.later is not None, "waiting": len(self.later or []), "unreadable": self.book.get("unreadable") or 0,
                "mailboxes": w.state if w else [], "checking": bool(w and w.busy.locked())}

    def check(self, _):
        if self.later is not None:
            with self.lock:
                if self.later:
                    mailbox.store(self.book, [mailbox.read(self.later.pop(0)(demo.NOW()))])
        elif self.watcher:
            self.watcher.wake.set()
            time.sleep(.2)                                      # long enough for the page to see "checking"
        return self.view()

    def mark(self, r):
        what, key = r.body.get("what"), r.body.get("key")
        if what not in ("hide", "delivered") or not isinstance(key, str):
            raise web.Error(400, "nothing to do")
        if not self.book.mark(key, what):
            raise web.Error(404, "that order is gone")
        return self.view()


def build(config=None, data=ROOT / "data", force_demo=False, imported=False):
    """No config.json and nothing imported: the demo inbox, kept in memory only."""
    if not force_demo and (config or imported):
        book = Book(Path(data) / "orders.db")
        try:
            watcher = mailbox.Watcher(book, config) if config else None
        except mailbox.MailError as e:
            raise SystemExit(str(e)) from None
        orders = Orders(book, watcher)
    else:
        book = Book(":memory:")
        there, later = demo.inbox()
        mailbox.store(book, [mailbox.read(m) for m in there])
        orders = Orders(book, later=later)
    app = web.App("Spark Orders", ROOT / "web")
    app.orders = orders
    app.route("GET", "/api/orders", orders.view)
    app.route("POST", "/api/check", orders.check)
    app.route("POST", "/api/mark", orders.mark)
    return app


def read_config(f):
    if not f.exists():
        return None
    try:
        return json.loads(f.read_text())
    except ValueError as e:
        raise SystemExit("config.json is not valid JSON: %s" % e) from None


def main():
    if sys.version_info < (3, 9):
        raise SystemExit("Spark Orders needs Python 3.9 or newer")
    p = web.add_arguments(web.argparse.ArgumentParser(description="Every order and delivery on one private page"), 8333)
    p.add_argument("--demo", action="store_true", help="show the demo inbox even if you have a config.json")
    p.add_argument("--import", dest="folder", metavar="FOLDER", help="read every .eml file in this folder into your order book")
    args = p.parse_args()
    data = ROOT / "data"
    if args.folder:
        if not Path(args.folder).expanduser().is_dir():
            raise SystemExit("there is no folder %s" % args.folder)
        book = Book(data / "orders.db")
        print("Read %d emails, %d about orders." % mailbox.import_folder(book, args.folder), flush=True)
        book.close()
    app = build(read_config(ROOT / "config.json"), data, args.demo, (data / "orders.db").exists())
    if app.orders.watcher:
        app.orders.watcher.start()
    elif app.orders.later is not None:
        print("Showing the demo inbox. Add config.json to use your own (see README).", flush=True)
    web.serve(web.start(app, args, data))


if __name__ == "__main__":
    main()
