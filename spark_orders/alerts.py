"""Tells you when a delivery moves: runs a command of yours, or posts JSON to an address on this computer or your home network.
No push service in between. An address on the internet is refused, and that is checked again on every send."""
import http.client
import ipaddress
import json
import shlex
import shutil
import socket
import subprocess
import threading
import time
import urllib.parse

FRESH = 24 * 3600        # seconds. "Out for delivery" is about today: after a day it is history, so it stays in the feed and is no longer sent
CMD_SECONDS = 30         # a command that hangs must not hold up the alerts behind it
WEB_SECONDS = 10         # something in your own home answers in far less

HOME = [ipaddress.ip_network(n) for n in ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "::1/128", "fc00::/7", "fe80::/10")]
WORD = {"confirmed": "Ordered", "shipped": "On the way", "out_for_delivery": "Out for delivery", "delayed": "Delayed", "delivered": "Delivered", "cancelled": "Canceled"}


class AlertError(Exception):
    pass


def at_home(address):
    ip = ipaddress.ip_address(address.split("%")[0])
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return any(ip.version == n.version and ip in n for n in HOME)


def sentence(a):
    """Always starts with our own word, so text from an email can never look like an option to your command."""
    s = "%s: %s" % (WORD[a["to"]], a["title"])
    if a["store"] and a["store"] != a["title"]:
        s += " (%s)" % a["store"]
    if a["boxes"] > 1:
        s += ", %d of %d boxes" % (a["count"], a["boxes"])
    if a["to"] == "out_for_delivery" and a["window"]:
        s += ", " + a["window"]
    elif a["to"] in ("shipped", "delayed") and a["eta"]:
        t = time.strptime(a["eta"], "%Y-%m-%d")
        s += ", expected %s %d" % (time.strftime("%a, %b", t), t.tm_mday)
    return " ".join("".join(c if c.isprintable() else " " for c in s).split())


def message(a):
    return {"app": "spark-orders", "id": a["id"], "text": sentence(a), "status": a["to"], "from": a["from"], "to": a["to"], "title": a["title"], "store": a["store"],
            "order_id": a["order_id"], "count": a["count"], "boxes": a["boxes"], "eta": a["eta"], "window": a["window"], "time": a["ts"]}


class Command:
    """Your program gets the sentence as its last argument and the details as JSON on standard input. No shell reads either of them."""
    name = "command"

    def __init__(self, cmd):
        try:
            self.argv = shlex.split(cmd) if isinstance(cmd, str) else [str(c) for c in cmd]
        except (ValueError, TypeError) as e:
            raise AlertError("notify_cmd: %s" % e) from None
        if not self.argv or not shutil.which(self.argv[0]):
            raise AlertError("notify_cmd: there is no program called %s" % (self.argv[0] if self.argv else "''"))

    def send(self, m):
        try:
            r = subprocess.run(self.argv + [m["text"]], input=json.dumps(m).encode(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=CMD_SECONDS)
        except subprocess.TimeoutExpired:
            raise AlertError("the alert command took longer than %d seconds" % CMD_SECONDS) from None
        except OSError as e:
            raise AlertError("the alert command didn't start: %s" % e.strerror) from None
        if r.returncode:
            raise AlertError("the alert command ended with code %d" % r.returncode)


class Webhook:
    """Connects straight to the address it just checked, and follows neither redirects nor proxy settings: nothing can lead it outside."""
    name = "webhook"

    def __init__(self, url):
        try:
            u = urllib.parse.urlsplit(url)
            self.host, self.port = u.hostname, u.port or (443 if u.scheme == "https" else 80)
        except (ValueError, TypeError, AttributeError):
            raise AlertError("notify_webhook is not a web address") from None
        if u.scheme not in ("http", "https") or not self.host:
            raise AlertError("notify_webhook has to start with http:// or https://")
        if u.username is not None:
            raise AlertError("notify_webhook can't carry a user name or password")
        self.secure, self.path = u.scheme == "https", urllib.parse.quote(u.path or "/", safe="/%:@!$&'()*+,;=~") + ("?" + u.query if u.query else "")
        try:
            self.find()                                          # an internet address is refused at startup, not at the first alert
        except (socket.gaierror, UnicodeError):
            pass                                                 # that device may just be off right now

    def find(self):
        found = [i[4][0] for i in socket.getaddrinfo(self.host, self.port, type=socket.SOCK_STREAM)]
        if not all(at_home(a) for a in found):
            raise AlertError("notify_webhook: %s is not on this computer or your home network, so nothing is sent there" % self.host)
        return found

    def send(self, m):
        try:
            found = self.find()
            c = (http.client.HTTPSConnection if self.secure else http.client.HTTPConnection)(self.host, self.port, timeout=WEB_SECONDS)
            c._create_connection = lambda *a, **k: self.connect(found)
            try:
                c.request("POST", self.path, json.dumps(m).encode(), {"Content-Type": "application/json", "User-Agent": "spark-orders"})
                code = c.getresponse().status
            finally:
                c.close()
        except (OSError, http.client.HTTPException, ValueError) as e:
            raise AlertError("the alert webhook can't be reached (%s)" % type(e).__name__) from None
        if not 200 <= code < 300:
            raise AlertError("the alert webhook answered %d" % code)

    def connect(self, found):
        for n, address in enumerate(found):                      # "localhost" is often two addresses, with only one answering
            try:
                return socket.create_connection((address, self.port), WEB_SECONDS)
            except OSError:
                if n == len(found) - 1:
                    raise


class Notifier:
    """Sends what the order book has waiting. An alert that didn't get through stays waiting in the book, also across a restart."""

    def __init__(self, book, command=None, webhook=None):
        self.hooks = {h.name: h for h in ([Command(command)] if command else []) + ([Webhook(webhook)] if webhook else [])}
        self.book, self.lock, self.errors = book, threading.Lock(), {}
        book.hooks = tuple(self.hooks)

    def flush(self, now=None):
        """Oldest first. A hook that fails is left alone until the next mail check. Returns how many were sent."""
        sent, tried, down = 0, set(), {}
        with self.lock:
            for a in self.book.waiting():
                for name in a["todo"]:
                    hook = self.hooks.get(name)
                    if hook and (now or time.time()) - a["ts"] < FRESH:
                        if name in down:
                            continue
                        tried.add(name)
                        try:
                            hook.send(message(a))
                            sent += 1
                        except AlertError as e:
                            down[name] = str(e)
                            continue
                    self.book.done(a["id"], name)
            self.errors = {**{k: v for k, v in self.errors.items() if k not in tried}, **down}
        return sent

    def kick(self):
        if self.hooks:
            threading.Thread(target=self.flush, daemon=True).start()

    def state(self):
        return {"command": "command" in self.hooks, "webhook": "webhook" in self.hooks, "error": " ".join(self.errors.values())}
