// Listar bevakningarna i KV. Kör: node worker/signups.mjs  (kräver CLOUDFLARE_API_TOKEN i miljön)
// Skriver en rad per bevakning och en summering. E-postadresser visas förkortade om inte --full anges.
const A = 'https://api.cloudflare.com/client/v4/accounts/67ef928ed6fc5aca2d946014ee8451b7/storage/kv/namespaces/04c4a420285d4b33ac14295136016b12';
const H = { Authorization: `Bearer ${process.env.CLOUDFLARE_API_TOKEN}` };
const full = process.argv.includes('--full');
const names = [];
let cursor = '';
do {
  const r = await (await fetch(`${A}/keys?prefix=sub:${cursor ? `&cursor=${cursor}` : ''}`, { headers: H })).json();
  names.push(...r.result.map((k) => k.name));
  cursor = r.result_info?.cursor || '';
} while (cursor);
const subs = await Promise.all(names.map(async (n) => (await fetch(`${A}/values/${encodeURIComponent(n)}`, { headers: H })).json()));
subs.sort((a, b) => a.created_at.localeCompare(b.created_at));
const mask = (e) => (full ? e : e.replace(/^(.{2}).*(@.*)$/, '$1…$2'));
for (const s of subs) {
  console.log([s.created_at.slice(0, 16).replace('T', ' '), s.status.padEnd(12), mask(s.email).padEnd(28), s.label, `från ${s.page || '?'}`, s.country || '', `utskick ${s.sends || 0}`, s.last_error ? `FEL: ${s.last_error}` : ''].join('  '));
}
const c = (st) => subs.filter((s) => s.status === st).length;
console.log(`\n${subs.length} bevakningar: ${c('active')} aktiva, ${c('pending')} obekräftade, ${c('unsubscribed')} avslutade, ${new Set(subs.map((s) => s.email)).size} unika adresser`);
