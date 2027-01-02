# Spark Orders

[![CI](https://github.com/sparkoslab/spark-orders/actions/workflows/ci.yml/badge.svg)](https://github.com/sparkoslab/spark-orders/actions/workflows/ci.yml) [![License: free for personal use](https://img.shields.io/badge/license-PolyForm_Noncommercial_1.0.0-blue)](LICENSE) [![Commercial use: paid license](https://img.shields.io/badge/commercial_use-paid_license-orange)](COMMERCIAL_LICENSE.md)

Every order and delivery on one page, read from your own mailbox by your own computer. No company scans your email for it.

**[Try it in your browser](https://sparkoslab.github.io/demo/orders/)**, nothing to install: made-up orders, and no mailbox asked for.

![Spark Orders, showing its demo inbox](docs/desktop.jpg)

## Run it in three commands

No mailbox needed. The demo inbox is full of made-up orders, from invented shops, that go through the same reader as real ones. Press **Check mail** and a new one arrives.

```bash
git clone https://github.com/sparkoslab/spark-orders
cd spark-orders
python3 server.py
```

Open <http://localhost:8333>. Python 3.9 or newer and git are all it needs. On Windows, type `py` where it says `python3`. If that port is taken, add `--port 18333`.

> **Tested on Windows and Linux by GitHub's machines** on January 2, 2027, with Python 3.9 and 3.15 ([the run](https://github.com/sparkoslab/spark-orders/actions/runs/53331546963)): the commands above word for word, the page, Ctrl-C and the app's own tests, except those that need a browser, an extra package or another system. It happens again after every change. On macOS so far only on our own Mac, with Python 3.9 and 3.14.
>
> **Tried:** the demo, on a Mac (Python 3.9) and in a bare Linux container (Python 3.14), clicked through in Chromium and in WebKit, the engine Safari uses. The browser demo was clicked through in those two and in Firefox, at phone and desktop size. **Not proven yet:** the eBay and FedEx readers on real emails, a real desktop pop-up, a real phone, a person at a real Windows computer.

## What it does

- Reads order, shipping and delivery emails from Amazon, eBay, USPS, UPS, FedEx, DHL and independent shops
- Puts them on a timeline: today, tomorrow, later, not shipped yet
- Joins a carrier's email to the order it belongs to, by tracking number
- Shows items, total, boxes, tracking numbers and every update
- Shows today's letters if you get the USPS Informed Delivery email
- Keeps a feed of every change (On the way → Out for delivery → Delivered) and can tell a program or device in your home

It uses plain rules, no AI. If a date isn't written in an email, it says so and doesn't guess.

## Use your own mailbox

1. Make an **app password** at your email service. Your normal password won't work with most of them.
2. Copy `config.example.json` to `config.json` and fill it in. You can list several mailboxes.
3. Start `python3 server.py` again.

| Service | Server | Password |
|---|---|---|
| Gmail | `imap.gmail.com` | App password (needs 2-Step Verification) |
| Yahoo | `imap.mail.yahoo.com` | App password |
| iCloud | `imap.mail.me.com` | App-specific password |
| Fastmail | `imap.fastmail.com` | App password |
| Outlook.com, Hotmail | not supported | Microsoft no longer takes passwords here |

Any other IMAP mailbox works too. No IMAP? Save the emails as `.eml` files and run `python3 server.py --import FOLDER`.

If you'd rather not keep the password in a file, use `"password_env": "NAME"` and put it in that environment variable.

## Get told when something moves

The **Alerts** tab lists every change. To hear about them too, pick one or both:

```bash
python3 server.py --notify-cmd 'notify-send "Spark Orders"'                          # Linux desktop
python3 server.py --notify-webhook http://192.168.1.50:8123/api/webhook/my-orders    # e.g. Home Assistant
```

Or put `"notify_cmd"` and `"notify_webhook"` in `config.json`. On a Mac, use the list form there:

```json
"notify_cmd": ["osascript", "-e", "on run a", "-e", "display notification (item 1 of a) with title \"Spark Orders\"", "-e", "end run"]
```

- **When:** shipped, out for delivery, delayed, delivered, canceled. Once each, even if the shop and the carrier both write. New orders show in the feed only.
- **Command:** gets one sentence as its last argument (`Out for delivery: Desk Lamp (Amazon), by 8 PM`) and the details as JSON on standard input. No shell is involved, so words in an email can't run anything.
- **Webhook:** the same JSON as a POST. Only addresses on this computer or your home network are accepted, checked again on every send. Redirects and proxies are ignored.
- **If it fails:** the page says so, and it tries again at the next mail check. News older than a day stays in the feed and is not sent. In rare cases (a crash in the middle) one can arrive twice; the `id` tells you.
- **First run:** the weeks of old mail it reads fill the feed without sending anything.
- **Your own scripts:** `GET /api/alerts` returns the feed, newest first (`?limit=20`).

It is as quick as your mail: an alert comes after the shop or carrier emails you and the next check runs (`check_minutes`, 10 by default). There is no push to your phone. We tested this with a test program and a test receiver on the same computer, not yet with a real Home Assistant or a real desktop pop-up.

Try it with the demo: add `--demo` and press **Check mail**.

![The alert feed](docs/alerts.jpg)

## Privacy

- The mailbox is opened read-only. Nothing is marked as read, moved or deleted.
- It looks at the sender and subject of recent mail and downloads only the emails that look like orders.
- It connects to your mail server and, only if you set one, to your webhook at home. Nothing goes through a push service. It never loads pictures from emails, which is how shops see that you opened one.
- Orders are kept in `data/orders.db` on this computer. Delete that file and they are gone.
- It only answers on this computer, unless you start it with `--lan`. Then every device needs the key it prints.

## What it can't do

- It only knows what the emails say. Amazon's emails often name the kind of thing ("1 Desk Lamp"), not the exact product, and sometimes no "delivered" email comes. An order with no news for two weeks moves out of the way as "No news lately".
- It doesn't ask the carriers or read their websites. Use the tracking button for that.
- Outlook.com and Hotmail mailboxes don't work yet.
- It reads US English emails and dollars.
- We checked it on several hundred real emails, mostly from Amazon, USPS, UPS and small shops. The eBay reader, and the one for emails sent by FedEx itself, were only tested with made-up examples. If an email is missed, open an issue and describe its layout, without your personal details.

```bash
python3 -m unittest discover tests
```

The browser tests also need `pip install playwright` and `playwright install chromium`; without them they are skipped.

`python3 tools/web_demo/build.py out/orders` rebuilds the browser demo from the app's own page. `tests/test_web_demo.py` asks it and the real demo server the same 26,000 questions and compares every answer (needs Node).

## Part of Spark OS

It works alone, and with the other [Spark OS Lab](https://sparkoslab.github.io) apps: `spark-os install orders`.

| | |
|---|---|
| **Start here** | [Spark OS](https://github.com/sparkoslab/spark-os): one command and one page for everything below |
| **Home** | [Home](https://github.com/sparkoslab/spark-home) lights, plugs, climate · [Cams](https://github.com/sparkoslab/spark-security-cams) every camera on one page · [Eye](https://github.com/sparkoslab/sparks-eye) weather, earthquakes and aircraft on one map · [VPN](https://github.com/sparkoslab/spark-vpn) a private way into your home |
| **AI** | [Voice](https://github.com/sparkoslab/spark-voice) talk to your own model · [Cortex](https://github.com/sparkoslab/spark-cortex) one memory for every model · [Room](https://github.com/sparkoslab/spark-room) agents that settle objections before they act · [Switch](https://github.com/sparkoslab/spark-switch) one address for all your models |
| **Every day** | [Orders](https://github.com/sparkoslab/spark-orders) deliveries from your own mailbox · [GPS](https://github.com/sparkoslab/spark-gps) maps and directions that work offline · [Auto](https://github.com/sparkoslab/spark-auto) your car in 3D · [Stream](https://github.com/sparkoslab/spark-stream) your own films and music · [Remote](https://github.com/sparkoslab/spark-remote) your phone as a trackpad |
| **3D printing** | [Printer](https://github.com/sparkoslab/spark-printer) watch and steer a Bambu Lab printer · [Glow](https://github.com/sparkoslab/spark-gridfinity-glow) drawers that light up · [Labels](https://github.com/sparkoslab/spark-labels) two-color drawer labels · [AMS Stacker](https://github.com/sparkoslab/spark-ams-stacker) two AMS units over a P2S |
| **Build it** | [Glass Orb V1](https://github.com/sparkoslab/spark-orb-v1) a glass orb for your desk · [Dual Rack](https://github.com/sparkoslab/spark-dual-rack) a tower for two small AI computers |

Found it useful? A star helps other people find it. Something broken? [Open an issue](https://github.com/sparkoslab/spark-orders/issues), and leave your keys and addresses out of it.

**Running your own private homelab tools?** See the [Spark Glass UI & Homelab Ops Starter Kit](https://sparkoslab.github.io/kits/#glass-ops) and all [Spark OS Lab Field Guides & Kits](https://sparkoslab.github.io/kits/).

## License

**Free for personal use**: your home, your home lab, learning and hobby projects, under the [PolyForm Noncommercial License 1.0.0](LICENSE). **If you use it to make money, you need a paid license**: [what counts, and how to get one](COMMERCIAL_LICENSE.md) ([sparkoslab.github.io/licensing](https://sparkoslab.github.io/licensing/)).

Everything up to commit [`309ff4f`](https://github.com/sparkoslab/spark-orders/tree/309ff4f) came out under MIT, and those copies stay MIT.
