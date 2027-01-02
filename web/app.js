const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const ICON = {
  box: 'M12 3 20 7.5v9L12 21l-8-4.5v-9ZM4 7.5l8 4.5 8-4.5M12 12v9', shirt: 'M8 4 3 7l2 4 2-1v10h10V10l2 1 2-4-5-3c-1 2-7 2-8 0Z',
  shoe: 'M3 8c2 1 4 0 5-2l5 6c2 1.5 8 1 8 5v1H3ZM3 15h18M10 9l1.5-1M12 11.5l1.5-1', book: 'M5 4h11a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3ZM5 17a3 3 0 0 1 3-3h11M9 8h6',
  kettle: 'M8 9h8l2 11H6ZM8.5 9a3.5 3.5 0 0 1 7 0M17 12.5l3.5-2M12 5.5V4',
  cup: 'M4 9h12v6a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5ZM16 11h2a2.5 2.5 0 0 1 0 5h-2M8 3v3M12 3v3', phones: 'M4 15v-3a8 8 0 0 1 16 0v3M4 14h3v6H5a1 1 0 0 1-1-1ZM20 14h-3v6h2a1 1 0 0 0 1-1Z',
  leaf: 'M12 21v-9M12 14C6 14 4 10 4 6c5 0 8 2 8 8ZM12 12c0-5 3-8 8-8 0 5-3 8-8 8Z', camera: 'M4 7h4l1.5-2h5L16 7h4v12H4ZM12 16.5a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7Z',
  lamp: 'M8 4h8l3 8H5ZM12 12v8M8 20h8', plug: 'M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0ZM12 17v4', paw: 'M12 12c-3 0-5 3-5 5s2 3 5 2c3 1 5 0 5-2s-2-5-5-5ZM6 9.5v1M10 6v1M14 6v1M18 9.5v1',
  home: 'M4 11 12 4l8 7M6 10v10h12V10M10 20v-5h4v5', tool: 'M14 6a4 4 0 0 1 5-2l-2.5 2.5 1 1L20 5a4 4 0 0 1-5 5L8 18a2 2 0 0 1-3-3l8-7Z', letter: 'M3 6h18v12H3ZM3 7l9 7 9-7',
};
const KIND = [['shoe', /shoe|sneaker|boot|sandal/], ['shirt', /shirt|hoodie|jacket|sock|pants|jean|dress|hat|apparel|clothing/], ['book', /book|atlas|novel|paperback|hardcover/],
  ['kettle', /kettle/], ['cup', /coffee|tea\b|mug|cup|bottle|filter/], ['phones', /headphone|earbud|speaker|audio|microphone/], ['camera', /camera|lens|photo/], ['leaf', /seed|plant|garden|bed kit|soil/],
  ['lamp', /lamp|light|bulb/], ['plug', /cable|charger|usb|adapter|battery|electronic|computer|board|module/], ['paw', /\b(dog|cat|pet)\b/], ['tool', /tool|screw|drill|wrench|filament|nozzle/],
  ['home', /furniture|kitchen|home|chair|table|shelf|bedding/]];
const svg = n => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="${ICON[n]}"/></svg>`;
const kind = o => { const t = o.items.map(i => i.name).join(' ').toLowerCase(); return (KIND.find(([, rx]) => rx.test(t)) || ['box'])[0]; };

const WORD = { confirmed: ['Ordered', 'plain'], shipped: ['On the way', ''], out_for_delivery: ['Out for delivery', 'live'], delivered: ['Delivered', 'ok'],
  probably_delivered: ['Probably delivered', 'ok'], delayed: ['Delayed', 'warn'], cancelled: ['Canceled', 'plain'], quiet: ['No news lately', 'plain'] };
const pill = s => `<span class="pill ${WORD[s][1]}">${WORD[s][0]}</span>`;
const DONE = ['delivered', 'probably_delivered', 'cancelled', 'quiet'];
const noon = iso => new Date(iso + 'T12:00');
const iso = ts => { const d = new Date(ts * 1000); return [d.getFullYear(), String(d.getMonth() + 1).padStart(2, '0'), String(d.getDate()).padStart(2, '0')].join('-'); };
const away = day => Math.round((noon(day) - noon(data.today)) / 864e5);
const fmt = (day, o) => noon(day).toLocaleDateString('en-US', o);
const dayName = day => { const n = away(day); return n === 0 ? 'Today' : n === 1 ? 'Tomorrow' : n === -1 ? 'Yesterday' : fmt(day, n > 1 && n < 7 ? { weekday: 'long' } : { weekday: 'short', month: 'short', day: 'numeric' }); };
const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
const count = o => o.items.reduce((n, i) => n + (i.qty || 1), 0);
const title = o => o.items.length ? o.items[0].name + (o.items.length > 1 ? ` + ${o.items.length - 1} more` : '') : o.order_id ? 'Order ' + o.order_id : 'Package';

let data, alerts, tab = 'coming', open = null;

async function ask(path, body) {
  const r = await fetch(path, body ? { method: 'POST', headers: { 'X-Spark': '1', 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {});
  const j = await r.json();
  if (!r.ok) throw new Error(j.error);
  return j;
}
let hush;
function toast(t) { $('#toast').textContent = t; $('#toast').classList.add('on'); clearTimeout(hush); hush = setTimeout(() => $('#toast').classList.remove('on'), 3200); }

function card(o) {
  const from = [o.items.length ? o.store : '', o.boxes.length > 1 ? plural(o.boxes.length, 'box').replace('boxs', 'boxes') : o.items.length === 1 && count(o) > 1 ? plural(count(o), 'item') : ''].filter(Boolean).join(' · ');
  const name = o.items.length ? title(o) : o.store;
  return `<button class="card ${o.status === 'cancelled' ? 'gone' : ''}" data-key="${esc(o.key)}" aria-current="${o.key === open}"><span class="pic">${svg(kind(o))}</span>
    <span class="words"><span class="t">${esc(name.replace(/ \+ (\d+) more$/, ' +\u00a0$1\u00a0more'))}</span><span class="sub"><span class="s">${esc(from || (o.boxes[0]?.carrier ? 'Package by ' + o.boxes[0].carrier : 'Order ' + o.order_id))}</span>
    <span class="side">${pill(o.status)}${o.window ? `<span class="when num">${esc(o.window)}</span>` : ''}</span></span></span></button>`;
}
const stop = (name, sub, list, cls = '') => `<section class="day ${cls}"><h2>${name}${sub ? `<span>${sub}</span>` : ''}</h2>${list.map(card).join('')}</section>`;

/* what came today stays under Today, so a delivery doesn't just vanish from the list */
const cameToday = o => o.status === 'delivered' && iso(o.last) === data.today;
function coming(list) {
  const days = {}, later = [], ordered = [];
  for (const o of list) o.eta ? (days[o.eta] ??= []).push(o) : (o.status === 'confirmed' ? ordered : later).push(o);
  const came = data.orders.filter(cameToday);
  if (came.length) (days[data.today] ??= []).push(...came);
  let h = Object.keys(days).sort().map(d => stop(dayName(d), fmt(d, { month: 'long', day: 'numeric' }), days[d], away(d) === 0 ? 'today' : '')).join('');
  if (later.length) h += stop('On the way', 'no date yet', later);
  if (ordered.length) h += stop('Ordered', 'not shipped yet', ordered);
  return h || `<div class="glass empty"><b>Nothing on the way</b>New orders show up here when their email arrives.</div>`;
}
function done(list) {
  const days = {};
  for (const o of list) (days[iso(o.last)] ??= []).push(o);
  return Object.keys(days).sort().reverse().map(d => stop(dayName(d), '', days[d])).join('') || `<div class="glass empty"><b>Nothing delivered yet</b></div>`;
}
function mail(d) {
  if (!d) return `<div class="glass empty"><b>No mail report</b>If you use USPS Informed Delivery, its morning email shows up here.</div>`;
  const known = {}; for (const o of data.orders) for (const b of o.boxes) if (b.tracking) known[b.tracking] = o;
  const pk = [['today', 'Expected today'], ['soon', 'In 1 to 2 days'], ['awaiting', 'Label made']].flatMap(([k, w]) => d.packages[k].map(n => [n, w]));
  return `<div class="glass digest"><div class="row"><span class="num">${d.letters}</span><div class="grow"><b>${d.letters === 1 ? 'letter' : 'letters'}</b><p class="dim">Post office report from ${dayName(iso(d.ts)).replace(/^(Today|Yesterday)$/, x => x.toLowerCase())}</p></div><span class="pic">${svg('letter')}</span></div>
    ${d.senders.length ? `<ul>${d.senders.map(s => `<li>${esc(s)}</li>`).join('')}</ul>` : ''}</div>
    ${pk.length ? `<div class="glass digest"><b>Packages the post office knows about</b><ul>${pk.map(([n, w]) => [n, DONE.includes(known[n]?.status) ? WORD[known[n].status][0] : w]).map(([n, w]) => `<li><div class="row"><span class="grow ell">${esc(known[n] ? (known[n].items.length ? title(known[n]) : known[n].store) : n)}</span><span class="dim">${w}</span></div></li>`).join('')}</ul></div>` : ''}`;
}

function news(a) {
  const newest = {}, days = {};
  for (const x of a.alerts) if (!newest[x.key]) { newest[x.key] = x; (days[iso(x.ts)] ??= []).push(x); }
  const row = x => `<button class="card news" data-key="${esc(x.key)}" aria-current="${x.key === open}"><span class="pic">${svg(kind({ store: x.store, items: [{ name: x.title }] }))}</span>
    <span class="words"><span class="t">${esc(x.title)}</span><span class="s">${esc([x.store !== x.title ? x.store : '', x.boxes > 1 ? `${x.count} of ${x.boxes} boxes` : ''].filter(Boolean).join(' · '))}</span>
    <span class="way">${x.path.map((s, i) => `<span class="${i === x.path.length - 1 ? 'now ' + WORD[s][1] : ''}">${WORD[s][0]}</span>`).join('<i>→</i>')}</span></span>
    <span class="side"><span class="when num">${new Date(x.ts * 1000).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' })}</span></span></button>`;
  const on = [a.hooks.command && 'your command', a.hooks.webhook && 'your webhook'].filter(Boolean).join(' and ');
  return `<p class="dim told">${on ? `New ones also go to ${on}.` : 'Shown on this page only. The app can also tell a program or device in your home: the README says how.'}</p>`
    + (Object.keys(days).sort().reverse().map(d => `<section class="day"><h2>${dayName(d)}</h2>${days[d].map(row).join('')}</section>`).join('') || `<div class="glass empty"><b>No changes yet</b>When a delivery moves, it shows up here.</div>`);
}

function detail(o) {
  const step = { confirmed: 1, shipped: 2, delayed: 2, quiet: o.boxes.length ? 2 : 1, out_for_delivery: 3, probably_delivered: 4, delivered: 4, cancelled: 0 }[o.status];
  const head = o.status === 'cancelled' ? 'Canceled' : o.status === 'delivered' ? 'Delivered ' + dayName(iso(o.last)).replace(/^(Today|Yesterday)$/, x => x.toLowerCase()) : o.status === 'probably_delivered' ? 'Probably delivered'
    : o.status === 'delayed' ? 'Delayed' : o.eta ? 'Arriving ' + dayName(o.eta).replace(/^(Today|Tomorrow)$/, x => x.toLowerCase()) : o.status === 'confirmed' ? 'Not shipped yet' : o.status === 'quiet' ? 'No news lately' : 'No date yet';
  const note = o.status === 'delayed' ? (o.eta ? `Newest date in the emails: ${dayName(o.eta)}, ${fmt(o.eta, { month: 'long', day: 'numeric' })}` : 'The emails give no new date.') : o.window || { probably_delivered: 'It was out for delivery and the last scan never came.', quiet: 'No email about this order for two weeks.' }[o.status] || (o.eta ? fmt(o.eta, { month: 'long', day: 'numeric' }) : '');
  const boxes = o.boxes.filter(b => b.carrier || b.tracking);
  return `<div class="top"><span class="pic">${svg(kind(o))}</span><div class="grow"><h3>${esc(o.store)}</h3><p class="dim">${o.order_id ? 'Order ' + esc(o.order_id) : 'Tracked package'}</p></div>
      <button class="round" data-do="close" aria-label="Close"><svg class="i" viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg></button></div>
    <p class="big">${head}</p><p class="dim">${esc(note)}</p>
    ${step ? `<div class="steps ${o.status === 'delayed' ? 'late' : ''}">${['Ordered', o.status === 'delayed' && !o.events.some(e => e.status === 'shipped') ? 'Delayed' : 'Shipped', 'Out', 'Delivered'].map((w, i) => `<span class="${i < step ? 'on' : ''}">${w}</span>`).join('')}</div>` : ''}
    ${o.items.length ? `<h4 class="h">Items</h4>${o.items.map(i => `<div class="line"><span class="grow">${esc(i.name)}${i.variant ? `<small>${esc(i.variant)}</small>` : ''}</span><span class="num">${i.qty > 1 ? `<span class="dim">${i.qty} × </span>` : ''}${esc(i.price || '')}</span></div>`).join('')}` : ''}
    ${o.total ? `<div class="line"><b class="grow">Total</b><b class="num">${esc(o.total)}</b></div>` : ''}
    ${boxes.length ? `<h4 class="h">${boxes.length > 1 ? 'Packages' : 'Package'}</h4>${boxes.map(b => `<div class="box"><div class="row" style="margin:0"><b class="grow">${esc(b.carrier || 'Package')}</b>${boxes.length > 1 ? pill(b.status) : ''}</div>
      ${b.tracking ? `<p class="n num">${esc(b.tracking)}</p>` : ''}${boxes.length > 1 && b.items.length ? `<p class="n">${b.items.map(i => esc(i.name)).join(', ')}</p>` : ''}
      ${b.tracking || b.url ? `<div class="row">${b.tracking ? `<button data-copy="${esc(b.tracking)}">Copy number</button>` : ''}${/^https:/.test(b.url) ? `<a class="btn" target="_blank" rel="noopener noreferrer" href="${esc(b.url)}">Open tracking</a>` : ''}</div>` : ''}</div>`).join('')}` : ''}
    <h4 class="h">Updates</h4>${[...o.events].reverse().map(e => `<div class="ev"><span class="dim num">${new Date(e.ts * 1000).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}</span><span>${WORD[e.status]?.[0] || e.status}<small>${esc(e.note)}</small></span></div>`).join('') || '<p class="dim">None yet.</p>'}
    <div class="acts">${['delivered', 'cancelled'].includes(o.status) ? '' : '<button data-do="delivered">Mark delivered</button>'}${o.order_id ? '<button data-do="hide">Hide</button>' : ''}</div>`;
}

/* writes a part of the page anew only if it changed, and leaves the keyboard on the button it was on */
const same = b => b && (b.dataset.key ?? b.dataset.do ?? b.dataset.copy);
function write(el, html) {
  if (el.now === html) return;
  const at = el.contains(document.activeElement) ? same(document.activeElement) : null;
  el.innerHTML = el.now = html;
  if (at) ([...el.querySelectorAll('button')].find(b => same(b) === at) ?? el).focus({ preventScroll: true });
}
function draw() {
  const on = data.orders.filter(o => !DONE.includes(o.status)), off = data.orders.filter(o => DONE.includes(o.status));
  const today = on.filter(o => o.eta === data.today).length, late = on.filter(o => o.status === 'delayed').length, came = off.filter(cameToday).length;
  $('#sum').innerHTML = on.length || came ? [today ? `<b>${today} arriving today</b>` : came ? `<b>${came} arrived today</b>` : 'Nothing due today', late ? `<b class="late">${late} delayed</b>` : ''].filter(Boolean).join('<span class="dot"> · </span>') : 'Nothing on the way';
  const n = { coming: on.length, done: off.length, mail: data.digest?.letters || '', alerts: '' };
  for (const b of document.querySelectorAll('#tabs button')) { b.setAttribute('aria-selected', b.dataset.tab === tab); b.querySelector('b').textContent = n[b.dataset.tab]; }
  const o = data.orders.find(x => x.key === open);
  if (!o) open = null;
  write($('#list'), tab === 'coming' ? coming(on) : tab === 'done' ? done(off) : tab === 'mail' ? mail(data.digest) : news(alerts));
  $('#detail').hidden = !o; $('main').classList.toggle('open', !!o); document.body.classList.toggle('open', !!o);
  write($('#detail'), o ? detail(o) : '');
  const over = !!o && !wide();                                                                                  // on a phone the order lies over the page, so the keyboard stays in it
  for (const e of document.querySelectorAll('body > :not(main, #toast, script), #list')) e.inert = over;
  over ? $('#detail').setAttribute('role', 'dialog') : $('#detail').removeAttribute('role');
  const boxes = data.mailboxes, bad = boxes.filter(b => b.error);
  const last = Math.max(0, ...boxes.map(b => b.checked));
  $('#source').hidden = !(data.demo || last || data.checking);
  $('#source').textContent = data.demo ? 'Demo inbox' : data.checking ? 'Reading mail…' : 'Checked ' + new Date(last * 1000).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' });
  const trouble = [...bad.map(b => `${b.name}: ${b.error}`), data.alert_error].filter(Boolean).join(' ');
  $('#trouble').hidden = !trouble;
  $('#trouble').textContent = trouble;
  $('#check').hidden = !data.demo && !boxes.length;
}
async function load(path = 'api/orders', body) { data = await ask(path, body); alerts = await ask('api/alerts'); draw(); return data; }
const wide = () => matchMedia('(min-width: 861px)').matches;

/* every tab and every order has its own address, #done or #coming/cedarpinecoffee:CP2041, so Back, a refresh and a link keep your place */
function here() {
  const [, t, key] = /^#(\w+)(?:\/(.+))?$/.exec(location.hash) ?? [];
  const known = [...$('#tabs').children].some(b => b.dataset.tab === t);
  try { return { tab: known ? t : 'coming', key: known && key ? decodeURIComponent(key) : null }; } catch { history.replaceState(null, '', '#' + (known ? t : 'coming')); return { tab: known ? t : 'coming', key: null }; }
}
function go() {
  const was = open, at = here(); tab = at.tab; open = at.key;
  if (!data) return;
  if (open && !data.orders.some(o => o.key === open)) { history.replaceState(null, '', '#' + tab); toast('That order is not here'); }
  draw(); if (open !== was) moved(was);
}
/* the keyboard goes along: into an order that opens, back to its line in the list when it closes */
function moved(was) {
  $('#detail').scrollTop = 0;
  if (open) $('#detail').focus({ preventScroll: true });
  else if (was) [...document.querySelectorAll('.card')].find(b => b.dataset.key === was)?.focus({ preventScroll: true });
}
function show(key) {
  const to = `#${tab}/${encodeURIComponent(key)}`, was = open;
  if (here().key) history.replaceState(history.state, '', to); else history.pushState({ inside: true }, '', to);      // Back always leads to the list
  open = key; draw(); moved(was);
}
function close() {
  if (history.state?.inside) return history.back();
  const was = open; if (here().key) history.replaceState(null, '', '#' + tab);
  open = null; draw(); moved(was);
}
$('#tabs').onclick = e => { const b = e.target.closest('button'); if (!b || b.dataset.tab === tab && !here().key) return; history.pushState(null, '', '#' + b.dataset.tab); go(); };
addEventListener('popstate', go); tab = here().tab;
$('#list').onclick = e => { const b = e.target.closest('.card'); if (b) open === b.dataset.key && wide() ? close() : show(b.dataset.key); };
$('#check').onclick = async () => {
  const had = data.waiting, last = alerts.alerts[0]?.id;
  try {
    await load('api/check', {});
    const a = alerts.alerts[0];
    if (data.demo) toast(!had ? 'No new mail' : a && a.id !== last ? `${a.title}: ${WORD[a.to][0].toLowerCase()}` : 'A new email came in');
    for (let i = 0; data.checking && i < 300; i++) { await new Promise(r => setTimeout(r, 1000)); await load(); }
  } catch (x) { toast(x.message); }
};
$('#detail').onclick = async e => {
  const b = e.target.closest('button'); if (!b) return;
  if (b.dataset.copy) {
    try { await navigator.clipboard.writeText(b.dataset.copy); toast('Tracking number copied'); } catch { toast('Copying needs localhost or https'); }
  } else if (b.dataset.do === 'close') close();
  else if (b.dataset.do) try { await load('api/mark', { key: open, what: b.dataset.do }); if (!open) { close(); ($('.card') ?? $('#check')).focus({ preventScroll: true }); } toast(b.dataset.do === 'hide' ? 'Hidden' : 'Marked delivered'); } catch (x) { toast(x.message); }
};
document.addEventListener('keydown', e => { if (e.key === 'Escape' && open) close(); });
document.addEventListener('click', e => { if (e.target === document.body && open && !wide()) close(); });
matchMedia('(min-width: 861px)').addEventListener('change', () => { if (data) draw(); });

load().then(() => { if (here().key) go(); else if (wide() && tab === 'coming') { open = data.orders.filter(o => !DONE.includes(o.status)).sort((a, b) => (a.eta || '9').localeCompare(b.eta || '9'))[0]?.key || null; draw(); } }).catch(x => toast(x.message));
setInterval(() => { if (!document.hidden) load().catch(() => {}); }, 60000);
