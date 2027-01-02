/* Stands in for the server, so the same page runs with none. build.py puts the data above this file and the app's own script below it.
   It is spark_orders/store.py and the matching parts of server.py and web.py, function for function, on a list in memory instead of SQLite.
   The made-up emails of spark_orders/demo.py come in as build.py read them, with their dates counted from now. Nothing is stored and nothing is sent.
   tests/test_web_demo.py asks this and the real demo server the same questions at the same moments and compares every answer. */
const DEMO = (() => {
  const D = DEMO_DATA, now = () => Date.now() / 1000, two = n => String(n).padStart(2, '0');

  /* ---- demo.py and parsers.py: the facts in an email. Dates are so many days from `t`; times are a day and a time on its clock ---- */
  const shifted = (t, seconds) => new Date(t.getFullYear(), t.getMonth(), t.getDate(), t.getHours(), t.getMinutes(), t.getSeconds() + seconds, t.getMilliseconds());
  const date = t => `${t.getFullYear()}-${two(t.getMonth() + 1)}-${two(t.getDate())}`;
  function fact(f, t) {
    const day = n => new Date(t.getFullYear(), t.getMonth(), t.getDate() + n, 12);
    const words = s => s.replace(/\{(-?\d+)\}/, (_, n) => `${D.DAYS[day(+n).getDay()]}, ${D.MONTHS[day(+n).getMonth()]} ${day(+n).getDate()}`);
    const due = f.ts === 'now' ? t : new Date(t.getFullYear(), t.getMonth(), t.getDate() + f.ts[0], 0, 0, f.ts[1]), came = f.ts === 'now' || due < t ? due : shifted(t, -f.ts[2]);
    const by = D.BY.find(([hour]) => t.getHours() < hour)?.[1] ?? '';
    return { ...f, ts: Math.floor(came / 1000), ...(f.kind === 'digest' ? {} : { note: words(f.note), eta: f.eta === '' ? '' : date(day(f.eta)), window: f.window === '{by}' ? by : f.window }) };
  }

  /* ---- store.py ---- */
  const RANK = { '': 0, confirmed: 1, shipped: 2, out_for_delivery: 3, delivered: 4 }, OVER = ['delivered', 'cancelled'];
  const NEWS = ['cancelled', 'delivered', 'out_for_delivery', 'delayed', 'shipped', 'confirmed'], STALE_DAYS = 14;
  const slug = s => s.toLowerCase().replace(/[^a-z0-9]+/g, '').slice(0, 40), copy = x => JSON.parse(JSON.stringify(x));
  const name = s => s.toLowerCase().replace(/[a-z]+/g, w => w[0].toUpperCase() + w.slice(1)), today = ts => date(new Date(ts * 1000));
  const first = (a, b) => a < b ? -1 : a > b ? 1 : 0;
  function forward(old, next) {
    if (!next || OVER.includes(old)) return old;
    if (next === 'cancelled' || next === 'delayed') return next;
    if (old === 'delayed') return RANK[next] >= 3 ? next : old;
    return RANK[next] > (RANK[old] ?? 0) ? next : old;
  }
  function merge(old, more) {
    if (!old.length) return copy(more);
    for (const n of more) { const o = old.find(i => slug(i.name) === slug(n.name)); if (o) for (const k of ['price', 'variant']) if (n[k] && !o[k]) o[k] = n[k]; }
    return old;
  }

  class Book {
    orders = new Map(); boxes = new Map(); events = []; told = []; digest = null;

    add(f) {
      const before = this.stand();
      this[f.kind === 'digest' ? 'digestMail' : f.kind](f);
      this.news(before, this.stand(), f.ts);
    }
    stand() {
      return [new Map([...this.boxes.values()].map(b => [b.key, [b.order_key, b.status || 'confirmed']])), new Map([...this.orders.values()].filter(o => !o.hidden).map(o => [o.key, o.status]))];
    }
    news(before, after, ts) {
      const moved = [...after[0]].filter(([k, x]) => String(x) !== String(before[0].get(k))).map(([k, x]) => x[0] || k);
      const keys = new Set([...moved, ...[...after[1]].filter(([k, s]) => s !== before[1].get(k)).map(([k]) => k)]);
      for (const key of [...keys].sort(first)) {
        const mine = [...after[0]].filter(([k, [order]]) => (order || k) === key).map(([k]) => k);
        if (!after[1].has(key) && String(mine) !== key) continue;                        // a hidden order
        const was = this.tally([...before[0]].filter(([k, [order]]) => order === key || mine.includes(k) && !order).map(([, x]) => x[1]), before[1].get(key));
        const is = this.tally(mine.map(k => after[0].get(k)[1]), after[1].get(key)), n = (t, s) => t[s] ?? 0;
        const to = NEWS.find(s => n(is, s) > n(was, s));
        if (!to) continue;
        const gone = [...NEWS].reverse().find(s => n(was, s) > n(is, s)) ?? '';
        const hit = mine.filter(k => after[0].get(k)[1] === to && before[0].get(k)?.[1] !== to);
        this.alert(key, ts, gone, to, hit.length ? hit : mine, is);
      }
    }
    tally(boxes, order) {
      if (OVER.includes(order)) boxes = Array(Math.max(1, boxes.length)).fill(order);
      else if (order !== undefined && !boxes.length) boxes = [order || 'confirmed'];
      const t = {}; for (const s of boxes) t[s] = (t[s] ?? 0) + 1; return t;
    }
    alert(key, ts, was, to, hit, tally) {
      const o = this.orders.get(key), bs = hit.map(k => this.boxes.get(k)), day = today(ts);
      let items = bs.flatMap(b => b.items.map(i => i.name)); if (!items.length) items = (o?.items ?? []).map(i => i.name);
      const store = o ? o.store : name(bs[0].shipper) || bs[0].carrier || 'Package';
      const title = items.length ? items[0] + (items.length > 1 ? ` + ${items.length - 1} more` : '') : store;
      const next = OVER.includes(to) ? [] : bs.filter(b => b.eta >= day).sort((a, b) => first(a.eta, b.eta) || first(a.window, b.window));
      this.told.push({ id: this.told.length + 1, key, ts, title, store, order_id: o ? o.order_id : '', count: tally[to] ?? 0,
        boxes: Object.values(tally).reduce((a, b) => a + b, 0) - (to !== 'cancelled' ? tally.cancelled ?? 0 : 0), eta: next[0]?.eta ?? '', window: next[0]?.window ?? '', from: was, to });
    }
    alerts(limit) {
      const path = {}, rows = this.told.filter(a => !this.orders.get(a.key)?.hidden).sort((a, b) => a.ts - b.ts || a.id - b.id);
      return rows.map(a => { const steps = path[a.key] ??= []; if (steps.at(-1) !== a.to) steps.push(a.to); return { ...a, path: [...steps] }; }).reverse().slice(0, limit);
    }
    event(order_key, box_key, ts, status, note) { this.events.push({ id: this.events.length, order_key, box_key, ts, status, note }); }

    order(f) {
      const key = slug(f.store) + ':' + f.order_id.toUpperCase();
      if (!this.orders.has(key)) this.orders.set(key, { key, store: f.store, order_id: f.order_id, placed: f.ts, total: '', url: '', items: [], status: '', status_ts: 0, hidden: false });
      const r = this.orders.get(key), next = forward(r.status, f.status);
      if (next !== r.status) this.event(key, null, f.ts, next, f.note);
      Object.assign(r, { placed: Math.min(r.placed, f.ts), total: r.total || f.total, url: r.url || f.order_url, items: merge(r.items, f.items), status: next, status_ts: Math.max(r.status_ts, f.ts) });
      return key;
    }
    box(key, f, { order = null, carrier = '', tracking = '', status = f.status, eta = f.eta, shipper = '' } = {}) {
      if (!this.boxes.has(key)) this.boxes.set(key, { key, order_key: order, carrier: '', tracking: '', status: '', status_ts: 0, eta: '', window: '', url: '', items: [], shipper: '' });
      const r = this.boxes.get(key), next = forward(r.status, status), newest = f.ts >= r.status_ts;
      if (next !== r.status && next !== 'confirmed') this.event(order || r.order_key, key, f.ts, next, f.note);
      Object.assign(r, { carrier: r.carrier || carrier, tracking: r.tracking || tracking, shipper: r.shipper || shipper, status: next, status_ts: Math.max(r.status_ts, f.ts) }, eta && newest ? { eta, window: f.window } : {});
    }
    store(f) {
      const key = this.order(f), moving = f.status !== 'confirmed' ? f.status : '', mine = [...this.boxes.values()].filter(b => b.order_key === key);
      for (const t of f.tracking) this.box('trk:' + t.number, f, { order: key, carrier: t.carrier, tracking: t.number, status: moving || 'shipped' });
      if (f.tracking.length) this.boxes.delete('eta:' + key);                            // the real tracking number replaces the stand-in
      else if (f.eta && !mine.length) this.box('eta:' + key, f, { order: key });
    }
    carrier(f) { const t = f.tracking[0]; this.box('trk:' + t.number, f, { carrier: t.carrier || f.carrier, tracking: t.number, status: f.status || 'shipped', shipper: f.shipper }); }
    digestMail(f) {
      this.digest = { ts: f.ts, letters: f.letters, senders: f.senders, packages: f.packages };
    }
    mark(key, what) {
      const o = this.orders.get(key), b = this.boxes.get(key), at = now(), done = x => Object.assign(x, { status: 'delivered', status_ts: at });
      if (what === 'hide') { if (o) o.hidden = true; return !!o; }
      if (o) { done(o); for (const x of this.boxes.values()) if (x.order_key === key && !OVER.includes(x.status)) done(x); this.event(key, null, at, 'delivered', 'Marked by you'); return true; }
      if (!b || b.order_key) return false;
      done(b); this.event(null, key, at, 'delivered', 'Marked by you'); return true;
    }

    view() {
      const at = now(), day = today(at), events = [...this.events].sort((a, b) => a.ts - b.ts || a.id - b.id), by = {}, loose = [], out = [];
      for (const x of this.boxes.values()) {
        const b = { ...x, items: copy(x.items) };
        b.status = b.status === 'out_for_delivery' && at - b.status_ts > 36 * 3600 ? 'probably_delivered' : b.status || 'confirmed';
        if (b.eta < day && !['delivered', 'probably_delivered'].includes(b.status)) b.eta = b.window = '';
        if (b.status === 'out_for_delivery' && !b.eta) b.eta = day;
        b.order_key ? (by[b.order_key] ??= []).push(b) : loose.push(b);
      }
      for (const o of this.orders.values()) if (!o.hidden) out.push(this.shape(o, copy(o.items), by[o.key] ?? [], events.filter(e => e.order_key === o.key), at));
      for (const b of loose) out.push(this.shape({ key: b.key, store: name(b.shipper) || b.carrier || 'Package', order_id: '', placed: b.status_ts, total: '', url: '', status: b.status, status_ts: b.status_ts },
        b.items, [b], events.filter(e => e.box_key === b.key), at));
      return { now: at, today: day, orders: out.sort((a, b) => b.placed - a.placed), digest: this.digest };
    }
    shape(o, items, boxes, events, at) {
      const st = boxes.map(b => b.status).filter(s => s !== 'cancelled'), got = s => s === 'delivered' || s === 'probably_delivered'; let word;
      if (o.status === 'cancelled' || boxes.length && !st.length) word = 'cancelled';
      else if (!st.length) word = o.status || 'confirmed';
      else if (st.every(s => s === 'delivered') || o.status === 'delivered') word = 'delivered';
      else if (st.every(got)) word = 'probably_delivered';
      else {
        const going = st.filter(s => !got(s));
        word = going.includes('delayed') ? 'delayed' : going.reduce((a, b) => RANK[b] > RANK[a] ? b : a);
        if (word === 'confirmed' && going.length < st.length) word = 'shipped';
      }
      const last = Math.max(o.status_ts, ...boxes.map(b => b.status_ts)), etas = boxes.filter(b => b.eta && !got(b.status) && b.status !== 'cancelled').map(b => b.eta).sort();
      if (['confirmed', 'shipped', 'delayed'].includes(word) && at - last > STALE_DAYS * 86400 && !etas.length) word = 'quiet';
      const lead = etas.length ? boxes.find(b => b.eta === etas[0]) : null, once = [];
      for (const { ts, status, note } of events) { const x = once.at(-1); if (!x || x.ts !== ts || x.status !== status || x.note !== note) once.push({ ts, status, note }); }
      return { key: o.key, store: o.store, order_id: o.order_id, placed: o.placed, total: o.total, url: o.url, items: items.length ? items : boxes.flatMap(b => b.items),
        boxes: boxes.map(({ key, carrier, tracking, status, status_ts, eta, window, url, items }) => ({ key, carrier, tracking, status, status_ts, eta, window, url, items })),
        status: word, last, eta: etas[0] ?? '', window: lead ? lead.window : '', events: once };
    }
  }

  /* ---- server.py and web.py ---- */
  const born = new Date(), book = new Book(), later = [...D.LATER];
  for (const f of D.THERE.map(f => fact(f, born)).sort((a, b) => a.ts - b.ts)) book.add(f);
  const view = () => ({ ...book.view(), demo: true, waiting: later.length, unreadable: 0, mailboxes: [], checking: false, alert_error: '' });
  const routes = {
    'GET /api/orders': view,
    'GET /api/alerts': arg => {
      const n = arg('limit') ?? '100', limit = /^\s*[+-]?\d+(_\d+)*\s*$/.test(n) ? Number(n.replaceAll('_', '')) : 0;
      if (limit < 1) throw [400, 'limit has to be a number above 0'];
      return { alerts: book.alerts(limit), hooks: { command: false, webhook: false, error: '' } };
    },
    'POST /api/check': () => { if (later.length) book.add(fact(later.shift(), new Date())); return view(); },
    'POST /api/mark': (_, { what, key }) => {
      if (!['hide', 'delivered'].includes(what) || typeof key !== 'string') throw [400, 'nothing to do'];
      if (!book.mark(key, what)) throw [404, 'that order is gone'];
      return view();
    },
  };
  async function ask(what, body) {
    const [, where, query = ''] = /^([^?#]*)(?:\?([^#]*))?/.exec(what), q = new URLSearchParams(query);
    let path; try { path = decodeURIComponent('/' + where); } catch { path = ''; }
    const answer = (status, data) => ({ status, ok: status === 200, json: async () => data }), route = (body ? 'POST ' : 'GET ') + path;
    if (!Object.hasOwn(routes, route)) return answer(404, { error: 'not found' });
    try { return answer(200, copy(routes[route](k => q.getAll(k).find(v => v !== ''), body))); } catch (e) { if (!Array.isArray(e)) throw e; return answer(e[0], { error: e[1] }); }      // an empty one doesn't count, as in Python
  }

  /* a tab that comes back on another day starts again, so "today" is always today */
  const fresh = () => { if (date(new Date()) !== date(born)) location.reload(); };
  return { ask, fresh };
})();
