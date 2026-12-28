// vembudar.se e-postbevakning (api.vembudar.se).
//
//   POST /subscribe            {email, filter:{ort?,bransch?,myndighet?,q?,label?}, page}
//   GET/POST /confirm?t=       bekräfta (GET visar en knapp, så att länkskannrar inte bekräftar)
//   GET/POST /unsubscribe?t=   avsluta (POST utan knapp = one-click från mejlprogrammet)
//   cron                       ett sammandrag per aktiv bevakning med nya annonser sedan förra
//
// Nya annonser läses från SITE/data/nya.json, som scripts/build_pages.py skriver varje dag.
// Mejl går via Resend om RESEND_API_KEY finns, annars via Email Routing (bara verifierade adresser).
import { EmailMessage } from 'cloudflare:email';

const CPV = {"03":"Jordbruk, skogsbruk och fiske","09":"Bränsle, el och energi","14":"Gruvdrift och mineraler","15":"Livsmedel och drycker","16":"Jordbruksmaskiner","18":"Kläder, skor och arbetskläder","19":"Läder, textil och plast","22":"Trycksaker och böcker","24":"Kemikalier","30":"Kontorsmaskiner och datorer","31":"Elutrustning och belysning","32":"Radio, tv och telekomutrustning","33":"Medicinsk utrustning och läkemedel","34":"Fordon och transportutrustning","35":"Säkerhets- och räddningsutrustning","37":"Sport, lek och musikinstrument","38":"Laboratorie- och mätutrustning","39":"Möbler och inredning","41":"Vatten","42":"Industrimaskiner","43":"Gruv- och anläggningsmaskiner","44":"Byggmaterial","45":"Bygg och anläggning","48":"Programvara och system","50":"Reparation och underhåll","51":"Installation","55":"Hotell, restaurang och catering","60":"Transporttjänster","63":"Logistik och resetjänster","64":"Post och telekom","65":"El, gas och vatten (drift)","66":"Bank och försäkring","70":"Fastighetstjänster","71":"Arkitekt- och ingenjörstjänster","72":"IT-tjänster","73":"Forskning och utveckling","75":"Offentlig förvaltning","76":"Olje- och gastjänster","77":"Skog, trädgård och grönytor","79":"Konsult-, juridik- och företagstjänster","80":"Utbildning","85":"Vård och omsorg","90":"Avfall, städning och miljö","92":"Kultur, fritid och sport","98":"Övriga tjänster"};

const EMAIL_RE = /^[^\s@<>"]+@[^\s@<>"]+\.[^\s@<>"]{2,}$/;
const now = () => new Date().toISOString();
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const token = () => [...crypto.getRandomValues(new Uint8Array(24))].map((b) => b.toString(16).padStart(2, '0')).join('');

function cors(req) {
  const o = req.headers.get('Origin') || '';
  const ok = /^https:\/\/(www\.)?vembudar\.se$/.test(o) || /^http:\/\/localhost(:\d+)?$/.test(o);
  return ok ? { 'Access-Control-Allow-Origin': o, 'Access-Control-Allow-Methods': 'POST, OPTIONS', 'Access-Control-Allow-Headers': 'Content-Type', Vary: 'Origin' } : {};
}
const json = (req, body, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json; charset=utf-8', ...cors(req) } });

function cleanFilter(f) {
  f = f && typeof f === 'object' ? f : {};
  const out = {};
  const arr = (v) => (Array.isArray(v) ? v : typeof v === 'string' ? [v] : []).filter((x) => typeof x === 'string' && x.trim());
  const orter = [...new Set(arr(f.ort).map((x) => x.trim().toLowerCase().slice(0, 80)))].sort().slice(0, 30);
  const br = [...new Set(arr(f.bransch).filter((x) => CPV[x]))].sort();
  if (orter.length) out.ort = orter;
  if (br.length) out.bransch = br;
  if (typeof f.myndighet === 'string' && f.myndighet.trim()) out.myndighet = f.myndighet.trim().toLowerCase().slice(0, 200);
  if (typeof f.q === 'string' && f.q.trim()) out.q = f.q.trim().toLowerCase().slice(0, 80);
  return out;
}
function describe(f, label) {
  if (label) return String(label).slice(0, 200);
  const p = [];
  if (f.myndighet) p.push(`från ${f.myndighet}`);
  if (f.ort) p.push(`i ${[].concat(f.ort).join(', ')}`);
  if (f.bransch) p.push(`inom ${[].concat(f.bransch).map((c) => CPV[c].toLowerCase()).join(', ')}`);
  if (f.q) p.push(`med "${f.q}" i rubriken`);
  return p.length ? p.join(', ') : 'i hela Sverige';
}
const matches = (f, n) =>
  (!f.ort || [].concat(f.ort).includes((n.c || '').toLowerCase())) &&
  (!f.bransch || [].concat(f.bransch).includes(n.cpv)) &&
  (!f.myndighet || (n.b || '').toLowerCase() === f.myndighet) &&
  (!f.q || (n.t || '').toLowerCase().includes(f.q));

// Lagring i KV (SUBS): sub:<id> = bevakningen, tok:<token> = id, em:<email> = [id, ...].
// Varje händelse loggas också som en JSON-rad i Workers Logs.
function log(env, type, id, detail) {
  console.log(JSON.stringify({ event: type, id: id || null, detail: detail ? String(detail).slice(0, 300) : null }));
}
const getSub = async (env, id) => (id ? env.SUBS.get(`sub:${id}`, 'json') : null);
const putSub = (env, sub) => env.SUBS.put(`sub:${sub.id}`, JSON.stringify(sub));
async function allSubs(env) {
  const out = [];
  let cursor;
  do {
    const l = await env.SUBS.list({ prefix: 'sub:', cursor });
    for (const k of l.keys) { const s = await env.SUBS.get(k.name, 'json'); if (s) out.push(s); }
    cursor = l.list_complete ? null : l.cursor;
  } while (cursor);
  return out;
}

// ------------------------------------------------------------------ mejl
const b64 = (s) => { const b = new TextEncoder().encode(s); let x = ''; for (const c of b) x += String.fromCharCode(c); return btoa(x); };
const hdr = (s) => `=?UTF-8?B?${b64(s)}?=`;
const wrap = (s) => b64(s).replace(/.{76}/g, '$&\r\n');

async function sendMail(env, { to, subject, text, html, unsub, viaRouting }) {
  if (env.RESEND_API_KEY && !viaRouting) {
    const headers = unsub ? { 'List-Unsubscribe': `<${unsub}>`, 'List-Unsubscribe-Post': 'List-Unsubscribe=One-Click' } : {};
    const r = await fetch('https://api.resend.com/emails', {
      method: 'POST',
      headers: { Authorization: `Bearer ${env.RESEND_API_KEY}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({ from: `vembudar.se <${env.FROM}>`, to: [to], reply_to: env.REPLY_TO, subject, text, html, headers }),
    });
    if (!r.ok) throw new Error(`resend ${r.status} ${(await r.text()).slice(0, 200)}`);
    return;
  }
  const boundary = 'vb' + token().slice(0, 16);
  const lines = [
    `From: ${hdr('vembudar.se')} <${env.FROM}>`, `To: ${to}`, `Reply-To: ${env.REPLY_TO}`, `Subject: ${hdr(subject)}`,
    `Date: ${new Date().toUTCString()}`, `Message-ID: <${crypto.randomUUID()}@vembudar.se>`, 'MIME-Version: 1.0',
  ];
  if (unsub) lines.push(`List-Unsubscribe: <${unsub}>`, 'List-Unsubscribe-Post: List-Unsubscribe=One-Click');
  lines.push(`Content-Type: multipart/alternative; boundary="${boundary}"`, '',
    `--${boundary}`, 'Content-Type: text/plain; charset=UTF-8', 'Content-Transfer-Encoding: base64', '', wrap(text),
    `--${boundary}`, 'Content-Type: text/html; charset=UTF-8', 'Content-Transfer-Encoding: base64', '', wrap(html),
    `--${boundary}--`, '');
  await env.MAILER.send(new EmailMessage(env.FROM, to, lines.join('\r\n')));
}

const mailHtml = (inner, unsub) => `<!doctype html><html lang="sv"><body style="margin:0;background:#f4f6fb;font-family:system-ui,-apple-system,'Segoe UI',Roboto,Arial,sans-serif;color:#0b1320">
<div style="max-width:600px;margin:0 auto;padding:24px 16px"><div style="background:#fff;border-radius:14px;padding:24px">
<p style="margin:0 0 16px;font-weight:700;font-size:18px">vembudar.se</p>${inner}</div>
<p style="font-size:12px;color:#657189;margin:16px 4px">Du får det här mejlet för att du har bevakning på vembudar.se. Data från TED, EU:s databas för upphandlingsannonser.${unsub ? ` <a href="${unsub}" style="color:#657189">Avsluta bevakningen</a>.` : ''}</p></div></body></html>`;

async function sendConfirm(env, sub) {
  const url = `${env.API}/confirm?t=${sub.token}`;
  const what = sub.label;
  await sendMail(env, {
    to: sub.email,
    subject: `Bekräfta bevakning: upphandlingar ${what}`.slice(0, 140),
    text: `Hej!\n\nNågon, förhoppningsvis du, vill få mejl om nya offentliga upphandlingar ${what}.\n\nBekräfta här: ${url}\n\nVi skickar högst ett mejl om dagen, och bara när det finns något nytt. Var det inte du kan du strunta i det här mejlet, då händer inget mer.\n\nvembudar.se`,
    html: mailHtml(`<p>Hej!</p><p>Någon, förhoppningsvis du, vill få mejl om nya offentliga upphandlingar <strong>${esc(what)}</strong>.</p>
<p><a href="${url}" style="display:inline-block;background:#1d4fd8;color:#fff;text-decoration:none;font-weight:600;padding:12px 18px;border-radius:9px">Bekräfta bevakningen</a></p>
<p style="color:#4b5563">Vi skickar högst ett mejl om dagen, och bara när det finns något nytt. Var det inte du kan du strunta i det här mejlet, då händer inget mer.</p>`),
  });
}

// ------------------------------------------------------------------ sidor
const page = (title, inner, status = 200) => new Response(`<!doctype html><html lang="sv"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>${esc(title)} | vembudar.se</title>
<style>body{margin:0;font:16px/1.55 system-ui,-apple-system,'Segoe UI',Roboto,Arial,sans-serif;background:#f4f6fb;color:#0b1320}main{max-width:560px;margin:10vh auto;padding:28px;background:#fff;border-radius:14px}button{font:inherit;font-weight:600;padding:.65rem 1rem;border:0;border-radius:9px;background:#1d4fd8;color:#fff;cursor:pointer}a{color:#1d4fd8}@media(prefers-color-scheme:dark){body{background:#0b0f17;color:#e8ecf7}main{background:#121828}a{color:#8fb2ff}}</style></head>
<body><main><p><a href="https://www.vembudar.se/" style="font-weight:700;text-decoration:none">vembudar.se</a></p><h1 style="font-size:1.4rem">${esc(title)}</h1>${inner}</main></body></html>`, { status, headers: { 'Content-Type': 'text/html; charset=utf-8' } });

// Väntande bevakningar vars bekräftelse inte gick att skicka får ett nytt försök (max 14 dagar gamla).
async function retryConfirms(env) {
  const cutoff = new Date(Date.now() - 14 * 864e5).toISOString();
  for (const s of (await allSubs(env)).filter((x) => x.status === 'pending' && x.last_error && x.created_at > cutoff)) {
    try {
      await sendConfirm(env, s);
      s.last_error = null;
      log(env, 'confirm_retry', s.id, 'ok');
    } catch (e) {
      s.last_error = `${now()} ${e.message}`.slice(0, 300);
    }
    await putSub(env, s);
  }
}

async function byToken(env, t) {
  if (!t || !/^[0-9a-f]{48}$/.test(t)) return null;
  return getSub(env, await env.SUBS.get(`tok:${t}`));
}

async function subscribe(req, env) {
  let body;
  try { body = await req.json(); } catch { return json(req, { ok: false, message: 'Ogiltig förfrågan.' }, 400); }
  const email = String(body.email || '').trim().toLowerCase();
  if (!EMAIL_RE.test(email) || email.length > 200) return json(req, { ok: false, message: 'Kontrollera e-postadressen.' }, 400);
  const filter = cleanFilter(body.filter);
  const label = describe(filter, body.filter && body.filter.label && (filter.ort || filter.bransch || filter.myndighet || filter.q) ? body.filter.label : null);
  const fjson = JSON.stringify(filter);

  const ids = (await env.SUBS.get(`em:${email}`, 'json')) || [];
  const mine = (await Promise.all(ids.map((id) => getSub(env, id)))).filter(Boolean);
  if (mine.filter((s) => s.created_at > new Date(Date.now() - 3600e3).toISOString()).length >= 5)
    return json(req, { ok: false, message: 'För många försök med den adressen. Vänta en stund.' }, 429);
  if (mine.length >= 30) return json(req, { ok: false, message: 'Du har redan många bevakningar. Avsluta någon först.' }, 429);

  const existing = mine.find((s) => s.filter === fjson && s.status !== 'unsubscribed');
  if (existing && existing.status === 'active') return json(req, { ok: true, message: 'Du bevakar redan det här. Nya upphandlingar kommer till din inkorg.' });

  const sub = existing || { id: crypto.randomUUID(), email, filter: fjson, label, token: token(), status: 'pending',
    page: String(body.page || '').slice(0, 200), country: req.cf?.country || null, created_at: now(), sends: 0 };
  if (!existing) {
    await putSub(env, sub);
    await env.SUBS.put(`tok:${sub.token}`, sub.id);
    await env.SUBS.put(`em:${email}`, JSON.stringify([...ids, sub.id]));
  }
  log(env, 'subscribe', sub.id, label);
  // Notis till ägaren om nya anmälningar (secret NOTIFY_TO, en verifierad Email Routing-adress).
  if (!existing && env.NOTIFY_TO && email !== env.NOTIFY_TO) {
    try {
      const all = (await allSubs(env)).filter((x) => x.status !== 'unsubscribed').length;
      const text = `${email} vill bevaka upphandlingar ${label}.\nSida: ${sub.page || '-'}, land: ${sub.country || '-'}\nBevakningar totalt: ${all}\n` +
        (env.RESEND_API_KEY ? '' : '\nResend är inte inlagt än, så bekräftelsemejlet har inte gått fram.\n');
      await sendMail(env, { to: env.NOTIFY_TO, subject: `Ny bevakning på vembudar.se: ${email}`, text,
        html: `<pre style="font:14px/1.5 system-ui,sans-serif;white-space:pre-wrap">${esc(text)}</pre>`, viaRouting: true });
    } catch (e) { log(env, 'notify_error', sub.id, e.message); }
  }
  try {
    await sendConfirm(env, sub);
  } catch (e) {
    log(env, 'mail_error', sub.id, e.message);
    sub.last_error = `${now()} ${e.message}`.slice(0, 300);
    await putSub(env, sub);
    // Sparas som väntande; scheduled() försöker skicka bekräftelsen igen varje morgon i två veckor.
    return json(req, { ok: true, message: 'Tack! Bevakningen är sparad. Bekräftelsemejlet kan dröja upp till ett dygn.' });
  }
  return json(req, { ok: true, message: `Klart. Vi har skickat ett mejl till ${email}. Klicka på länken i det för att starta bevakningen.` });
}

async function confirm(req, env, url) {
  const sub = await byToken(env, url.searchParams.get('t'));
  if (!sub) return page('Länken fungerar inte', '<p>Länken är ogiltig eller för gammal. <a href="https://www.vembudar.se/">Starta en ny bevakning</a>.</p>', 404);
  if (req.method === 'GET' && sub.status === 'pending') {
    return page('Bekräfta bevakningen', `<p>Du får mejl om nya upphandlingar <strong>${esc(sub.label)}</strong> till ${esc(sub.email)}.</p><form method="post"><button type="submit">Starta bevakningen</button></form>`);
  }
  if (sub.status === 'pending' || (req.method === 'POST' && sub.status === 'unsubscribed')) {
    const first = sub.status === 'pending';
    const yesterday = new Date(Date.now() - 86400e3).toISOString().slice(0, 10);
    Object.assign(sub, { status: 'active', confirmed_at: sub.confirmed_at || now(), unsubscribed_at: null, last_seen: sub.last_seen || yesterday });
    await putSub(env, sub);
    log(env, 'confirm', sub.id);
    // Notis till ägaren när någon bekräftar för första gången (inte vid Ångra efter avslut).
    if (first && env.NOTIFY_TO && sub.email !== env.NOTIFY_TO) {
      try {
        const active = (await allSubs(env)).filter((x) => x.status === 'active').length;
        const text = `${sub.email} har bekräftat sin bevakning: upphandlingar ${sub.label}.\nAktiva bevakningar totalt: ${active}\n`;
        await sendMail(env, { to: env.NOTIFY_TO, subject: `Bekräftad bevakning på vembudar.se: ${sub.email}`, text,
          html: `<pre style="font:14px/1.5 system-ui,sans-serif;white-space:pre-wrap">${esc(text)}</pre>`, viaRouting: true });
      } catch (e) { log(env, 'notify_error', sub.id, e.message); }
    }
  }
  return page('Bevakningen är igång', `<p>Du får ett mejl när nya upphandlingar <strong>${esc(sub.label)}</strong> publiceras, högst ett om dagen.</p><p>Varje mejl har en länk för att avsluta.</p><p>Känner du fler som lägger anbud på offentliga upphandlingar? Tipsa dem om <a href="https://www.vembudar.se/">vembudar.se</a>, där kan de sätta upp en egen bevakning.</p><p><a href="https://www.vembudar.se/">Tillbaka till vembudar.se</a></p>`);
}

async function unsubscribe(req, env, url) {
  const sub = await byToken(env, url.searchParams.get('t'));
  if (!sub) return page('Länken fungerar inte', '<p>Länken är ogiltig. Hör av dig till info@vembudar.se så hjälper vi dig.</p>', 404);
  if (req.method === 'GET' && sub.status !== 'unsubscribed') {
    return page('Avsluta bevakningen', `<p>Sluta skicka mejl om upphandlingar <strong>${esc(sub.label)}</strong> till ${esc(sub.email)}?</p><form method="post"><button type="submit">Avsluta</button></form>`);
  }
  if (sub.status !== 'unsubscribed') {
    Object.assign(sub, { status: 'unsubscribed', unsubscribed_at: now() });
    await putSub(env, sub);
    log(env, 'unsubscribe', sub.id);
  }
  return page('Bevakningen är avslutad', `<p>Du får inga fler mejl om upphandlingar ${esc(sub.label)}.</p><form method="post" action="/confirm?t=${sub.token}"><button type="submit">Ångra, fortsätt bevaka</button></form>`);
}

// ------------------------------------------------------------------ dagligt utskick
function fmtDate(d) {
  if (!d) return '';
  const m = ['jan.', 'feb.', 'mars', 'apr.', 'maj', 'juni', 'juli', 'aug.', 'sep.', 'okt.', 'nov.', 'dec.'];
  const [y, mm, dd] = d.split('-');
  return `${+dd} ${m[+mm - 1]} ${y}`;
}

async function digest(env, only) {
  const r = await fetch(`${env.SITE}/data/nya.json?ts=${Date.now()}`, { cf: { cacheTtl: 0 } });
  if (!r.ok) throw new Error(`nya.json ${r.status}`);
  const { notices } = await r.json();
  const subs = only ? [only] : (await allSubs(env)).filter((s) => s.status === 'active');
  let sent = 0;
  for (const s of subs) {
    const f = JSON.parse(s.filter || '{}');
    const items = notices.filter((n) => n.seen > (s.last_seen || '') && matches(f, n)).sort((a, b) => (a.dl || '9').localeCompare(b.dl || '9'));
    if (!items.length) continue;
    const maxSeen = items.reduce((m, n) => (n.seen > m ? n.seen : m), s.last_seen || '');
    const unsub = `${env.API}/unsubscribe?t=${s.token}`;
    const shown = items.slice(0, 40);
    const link = (n) => `${env.SITE}${n.u || '/'}`;
    const meta = (n) => [n.b, n.c, n.dl ? `sista svarsdag ${fmtDate(n.dl)}` : '', n.v].filter(Boolean).join(' · ');
    const subject = `${items.length} ${items.length === 1 ? 'ny upphandling' : 'nya upphandlingar'} ${s.label}`.slice(0, 140);
    const more = items.length > shown.length ? `\nOch ${items.length - shown.length} till på ${env.SITE}/` : '';
    try {
      await sendMail(env, {
        to: s.email, subject, unsub,
        text: `Nya upphandlingar ${s.label}:\n\n` + shown.map((n) => `${n.t}\n${meta(n)}\n${link(n)}\n`).join('\n') + more + `\n\nKänner du fler som lägger anbud? Skicka gärna det här mejlet vidare, eller tipsa om ${env.SITE}/\n\nAvsluta bevakningen: ${unsub}\n`,
        html: mailHtml(`<p>Nya upphandlingar <strong>${esc(s.label)}</strong>:</p>` + shown.map((n) =>
          `<div style="padding:12px 0;border-top:1px solid #e3e8f2"><a href="${esc(link(n))}" style="color:#0b1320;font-weight:600;text-decoration:none">${esc(n.t)}</a><div style="font-size:13px;color:#657189;margin-top:3px">${esc(meta(n))}</div></div>`).join('') +
          (items.length > shown.length ? `<p style="margin-top:12px">Och ${items.length - shown.length} till. <a href="${env.SITE}/">Se alla på vembudar.se</a>.</p>` : '') +
          `<p style="margin-top:16px;padding-top:12px;border-top:1px solid #e3e8f2">Känner du fler som lägger anbud? Skicka gärna det här mejlet vidare, eller tipsa om <a href="${env.SITE}/">vembudar.se</a>.</p>`, unsub),
      });
      Object.assign(s, { last_seen: maxSeen, sends: (s.sends || 0) + 1, last_sent_at: now(), last_error: null });
      await putSub(env, s);
      log(env, 'digest', s.id, `${items.length}`);
      sent++;
    } catch (e) {
      log(env, 'mail_error', s.id, e.message);
      s.last_error = `${now()} ${e.message}`.slice(0, 300);
      await putSub(env, s);
    }
  }
  return sent;
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    if (req.method === 'OPTIONS') return new Response(null, { headers: cors(req) });
    if (url.pathname === '/subscribe' && req.method === 'POST') return subscribe(req, env);
    if (url.pathname === '/confirm') return confirm(req, env, url);
    if (url.pathname === '/unsubscribe') return unsubscribe(req, env, url);
    // Skicka dagens sammandrag direkt till en bevakning (för test): POST /digest?t=<token>
    if (url.pathname === '/digest' && req.method === 'POST') {
      const sub = await byToken(env, url.searchParams.get('t'));
      if (!sub || sub.status !== 'active') return json(req, { ok: false }, 404);
      sub.last_seen = url.searchParams.get('since') || sub.last_seen;
      return json(req, { ok: true, sent: await digest(env, sub) });
    }
    // Skicka om bekräftelsen till en väntande bevakning direkt, utan att vänta på morgonkörningen: POST /resend-confirm?t=<token>
    if (url.pathname === '/resend-confirm' && req.method === 'POST') {
      const sub = await byToken(env, url.searchParams.get('t'));
      if (!sub || sub.status !== 'pending') return json(req, { ok: false }, 404);
      try {
        await sendConfirm(env, sub);
        sub.last_error = null;
        log(env, 'confirm_retry', sub.id, 'manual');
      } catch (e) {
        sub.last_error = `${now()} ${e.message}`.slice(0, 300);
      }
      await putSub(env, sub);
      return json(req, { ok: !sub.last_error, error: sub.last_error });
    }
    if (url.pathname === '/') return Response.redirect(env.SITE + '/', 302);
    return new Response('Not found', { status: 404 });
  },
  async scheduled(event, env, ctx) {
    ctx.waitUntil(retryConfirms(env).catch((e) => console.error('retry failed', e.message)));
    ctx.waitUntil(digest(env).then((n) => console.log(JSON.stringify({ event: 'digest_run', sent: n }))).catch((e) => console.error('digest failed', e.message)));
  },
};
