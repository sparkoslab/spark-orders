"""The mailbox reader against a small pretend mail server (real TLS, real IMAP commands)."""
import re
import shutil
import socketserver
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from spark_orders import demo, mailbox
from spark_orders.store import Book


class Imap(socketserver.StreamRequestHandler):
    def handle(self):
        s = self.server
        self.wfile.write(b"* OK ready\r\n")
        for line in self.rfile:
            tag, _, cmd = line.decode().strip().partition(" ")
            s.log.append(cmd if not cmd.startswith("LOGIN") else "LOGIN")
            up = cmd.upper()
            if up.startswith("CAPABILITY"):
                self.wfile.write(b"* CAPABILITY IMAP4rev1\r\n")
            elif up.startswith("LOGIN") and '"right"' not in cmd:
                self.wfile.write(("%s NO bad password\r\n" % tag).encode())
                continue
            elif up.startswith("EXAMINE"):
                self.wfile.write(("* %d EXISTS\r\n* OK [UIDVALIDITY %d] ok\r\n" % (len(s.mails), s.era)).encode())
            elif up.startswith("UID SEARCH"):
                m = re.search(r"UID (\d+):\*", cmd)
                a = int(m.group(1)) if m else 1
                uids = [u for u in s.mails if u >= a] or ([max(s.mails)] if m and s.mails else [])      # real servers answer "N:*" with the last one
                self.wfile.write(("* SEARCH %s\r\n" % " ".join(map(str, uids))).encode())
            elif up.startswith("UID FETCH"):
                uids = [int(u) for u in cmd.split()[2].split(",")]
                for u in uids:
                    raw = s.mails[u]
                    part = raw.split(b"\n\n", 1)[0] + b"\n\n" if "HEADER" in up else raw
                    if "HEADER" not in up:
                        s.opened.append(u)
                    self.wfile.write(b"* %d FETCH (UID %d BODY[] {%d}\r\n" % (u, u, len(part)) + part + b")\r\n")
            elif up.startswith("LOGOUT"):
                self.wfile.write(("* BYE\r\n%s OK bye\r\n" % tag).encode())
                return
            self.wfile.write(("%s OK done\r\n" % tag).encode())


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = daemon_threads = True

    def handle_error(self, *a):
        pass


@unittest.skipUnless(shutil.which("openssl"), "needs openssl to make a test certificate")
class Mail(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.pem = str(Path(cls.dir.name) / "cert.pem")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
                        "-keyout", cls.pem + ".key", "-out", cls.pem], check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def setUp(self):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(self.pem, self.pem + ".key")
        self.srv = Server(("127.0.0.1", 0), Imap)
        self.srv.socket = ctx.wrap_socket(self.srv.socket, server_side=True)
        self.srv.log, self.srv.opened, self.srv.era = [], [], 7
        now = datetime.now()
        self.srv.mails = {
            10: demo.shop(now - timedelta(days=2), "Cedar", "cedar.example", "confirmed", "C100", [("Coffee", "2 lb", 1, "$24.00")], "$24.00"),
            11: demo.mail(now, '"A friend" <friend@home.example>', "Dinner on Sunday?", ["Come over!"]),
            12: demo.mail(now, '"Cedar" <orders@cedar.example>', "20% off your next order", ["Sale"]),
        }
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.book = Book(":memory:")

    def watcher(self, **kw):
        c = {"name": "Test", "server": "localhost", "port": self.srv.server_address[1], "user": "you@home.example", "password": "right", "ca_file": self.pem, **kw}
        return mailbox.Watcher(self.book, {"mailboxes": [c]})

    def test_reads_only_what_it_needs(self):
        w = self.watcher()
        self.assertEqual(w.check(), 1)
        self.assertEqual(w.state[0]["error"], "")
        self.assertEqual(self.srv.opened, [10], "private mail and ads are never downloaded")
        used = " ".join(self.srv.log).upper()
        self.assertIn("EXAMINE", used)
        for word in ("SELECT", "STORE", "EXPUNGE", "COPY", "MOVE", "DELETE", "APPEND", "RFC822"):
            self.assertNotIn(word, used)
        self.assertEqual(used.count("BODY["), 0, "only BODY.PEEK, which leaves mail unread")

    def test_next_time_only_new_mail(self):
        w = self.watcher()
        w.check()
        self.assertEqual(w.check(), 0)
        self.srv.mails[13] = demo.shop(datetime.now(), "Cedar", "cedar.example", "shipped", "C100", [], "", ("UPS", "1ZDEMO000000000001"))
        self.srv.opened.clear()
        self.assertEqual(w.check(), 1)
        self.assertEqual(self.srv.opened, [13])
        self.assertEqual(self.book.view()["orders"][0]["status"], "shipped")
        self.srv.era = 8                                     # the server renumbered everything: read again, nothing doubles
        self.assertEqual(w.check(), 0)
        self.assertEqual(len(self.book.view()["orders"]), 1)

    def test_problems_are_said_out_loud(self):
        w = self.watcher(password="wrong")
        w.check()
        self.assertIn("password", w.state[0]["error"])
        w = self.watcher(ca_file=None)
        w.check()
        self.assertIn("can't reach", w.state[0]["error"], "a certificate nobody vouches for is refused")
        with self.assertRaises(mailbox.MailError):
            mailbox.Watcher(self.book, {"mailboxes": [{"server": "x", "user": "y"}]})

    def test_folder_of_mails(self):
        with tempfile.TemporaryDirectory() as d:
            for u, raw in self.srv.mails.items():
                (Path(d) / ("%d.eml" % u)).write_bytes(raw)
            self.assertEqual(mailbox.import_folder(self.book, d), (3, 1))


if __name__ == "__main__":
    unittest.main()
