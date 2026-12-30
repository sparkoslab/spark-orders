# Spark Orders

Every order and delivery on one page, read from your own mailbox by your own computer. No company scans your email for it.

![Spark Orders](docs/desktop.jpg)

## Try it in three commands

No mailbox needed. The demo inbox is full of made-up orders that go through the same reader as real ones. Press **Check mail** and a new one arrives.

```bash
git clone https://github.com/sparkoslab/spark-orders
cd spark-orders
python3 server.py
```

Open <http://localhost:8333>. Python 3.9 or newer is all it needs.

## What it does

- Reads order, shipping and delivery emails from Amazon, eBay, USPS, UPS, FedEx, DHL and independent shops
- Puts them on a timeline: today, tomorrow, later, not shipped yet
- Joins a carrier's email to the order it belongs to, by tracking number
- Shows items, total, boxes, tracking numbers and every update
- Shows today's letters if you get the USPS Informed Delivery email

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

## Privacy

- The mailbox is opened read-only. Nothing is marked as read, moved or deleted.
- It looks at the sender and subject of recent mail and downloads only the emails that look like orders.
- The only thing it connects to is your mail server. It never loads pictures from emails, which is how shops see that you opened one.
- Orders are kept in `data/orders.db` on this computer. Delete that file and they are gone.
- It only answers on this computer, unless you start it with `--lan`. Then every device needs the key it prints.

## What it can't do

- It only knows what the emails say. Amazon's emails often name the kind of thing ("1 Desk Lamp"), not the exact product, and sometimes no "delivered" email comes. An order with no news for two weeks moves out of the way as "No news lately".
- It doesn't ask the carriers. Use the tracking button for that.
- It reads US English emails and dollars.
- We checked it on several hundred real emails, mostly from Amazon, USPS, UPS and small shops. The eBay reader, and the one for emails sent by FedEx itself, were only tested with made-up examples. If an email is missed, open an issue and describe its layout, without your personal details.

```bash
python3 -m unittest discover tests
```

The browser tests also need `pip install playwright` and `playwright install chromium`; without them they are skipped. MIT.
