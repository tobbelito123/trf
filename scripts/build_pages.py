#!/usr/bin/env python3
"""Bygger statiska sidor ur data/ted.json och data/awards.json så att sökmotorer ser innehållet
(startsidans lista ritas med JavaScript och syns inte för Google).

  /upphandlingar/            ort- och branschöversikt
  /upphandlingar/<ort>.html  upphandlingar och tilldelningar per ort
  /bransch/<cpv>-<namn>.html per CPV-huvudgrupp
  /myndighet/<namn>.html     per upphandlande organisation, med vilka som vunnit
  /leverantor/<namn>.html    per leverantör som vunnit minst MIN_WINS gånger
  /vem-vann/                 senaste tilldelningarna i hela Sverige

Körs av GitHub Action efter fetch_ted.py. En sida som en gång har byggts byggs alltid igen
(data/pages.json), också när den saknar aktuella annonser, så att inga indexerade adresser
försvinner. Skriver sitemap-data.xml och fyller i startsidans bläddringsruta.
"""
import json, os, re, html, datetime, collections

ROOT = os.path.join(os.path.dirname(__file__), "..")
SITE = "https://www.vembudar.se"
MIN_CITY, MIN_BUYER, MIN_WINS = 5, 3, 3

def load(name):
    with open(os.path.join(ROOT, "data", name), encoding="utf-8") as f:
        return json.load(f)

def first(v):
    if isinstance(v, dict):
        v = v.get("swe") or v.get("mul") or v.get("eng") or next(iter(v.values()), None)
    if isinstance(v, list):
        v = v[0] if v else None
    return v

def all_of(v):
    if isinstance(v, dict):
        v = v.get("swe") or v.get("mul") or v.get("eng") or next(iter(v.values()), [])
    if v is None:
        return []
    return v if isinstance(v, list) else [v]

def slugify(s):
    s = s.lower().replace("å", "a").replace("ä", "a").replace("ö", "o").replace("é", "e").replace("ü", "u")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:70].strip("-") or "x"

def nice_city(s):
    if not s:
        return None
    s = s.strip()
    return re.sub(r"(^|[\s-])(\w)", lambda m: m.group(1) + m.group(2).upper(), s.lower()) if s.isupper() else s

def ymd(v):
    m = re.search(r"\d{4}-\d{2}-\d{2}", str(first(v) or ""))
    return m.group(0) if m else None

MONTHS = ["jan.", "feb.", "mars", "apr.", "maj", "juni", "juli", "aug.", "sep.", "okt.", "nov.", "dec."]
MONTHS_LONG = ["januari", "februari", "mars", "april", "maj", "juni", "juli", "augusti", "september", "oktober", "november", "december"]
def sv_date(d, long=False):
    if not d:
        return ""
    y, m, dd = d.split("-")
    return f"{int(dd)} {(MONTHS_LONG if long else MONTHS)[int(m) - 1]} {y}"

def money(v, cur):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return ""
    if x <= 0:
        return ""
    s = f"{round(x):,}".replace(",", " ")
    return f"{s} kr" if (cur or "SEK") == "SEK" else f"{s} {cur}"

E = lambda s: html.escape(str(s or ""), quote=True)

# CPV-huvudgrupper (två första siffrorna) med korta svenska namn.
CPV = {
    "03": "Jordbruk, skogsbruk och fiske", "09": "Bränsle, el och energi", "14": "Gruvdrift och mineraler",
    "15": "Livsmedel och drycker", "16": "Jordbruksmaskiner", "18": "Kläder, skor och arbetskläder",
    "19": "Läder, textil och plast", "22": "Trycksaker och böcker", "24": "Kemikalier",
    "30": "Kontorsmaskiner och datorer", "31": "Elutrustning och belysning", "32": "Radio, tv och telekomutrustning",
    "33": "Medicinsk utrustning och läkemedel", "34": "Fordon och transportutrustning",
    "35": "Säkerhets- och räddningsutrustning", "37": "Sport, lek och musikinstrument",
    "38": "Laboratorie- och mätutrustning", "39": "Möbler och inredning", "41": "Vatten",
    "42": "Industrimaskiner", "43": "Gruv- och anläggningsmaskiner", "44": "Byggmaterial",
    "45": "Bygg och anläggning", "48": "Programvara och system", "50": "Reparation och underhåll",
    "51": "Installation", "55": "Hotell, restaurang och catering", "60": "Transporttjänster",
    "63": "Logistik och resetjänster", "64": "Post och telekom", "65": "El, gas och vatten (drift)",
    "66": "Bank och försäkring", "70": "Fastighetstjänster", "71": "Arkitekt- och ingenjörstjänster",
    "72": "IT-tjänster", "73": "Forskning och utveckling", "75": "Offentlig förvaltning",
    "76": "Olje- och gastjänster", "77": "Skog, trädgård och grönytor",
    "79": "Konsult-, juridik- och företagstjänster", "80": "Utbildning",
    "85": "Vård och omsorg", "90": "Avfall, städning och miljö", "92": "Kultur, fritid och sport",
    "98": "Övriga tjänster",
}
def cpv2(n):
    c = str(first(n.get("main-classification-lot")) or first(n.get("classification-cpv")) or "")
    c = re.sub(r"\D", "", c)[:2]
    return c if c in CPV else None

def title_of(n):
    ti = n.get("TI") or {}
    t = ti.get("swe") or ti.get("eng") or next(iter(ti.values()), "") or "(saknar titel)"
    parts = t.split(" – ")
    if len(parts) >= 2 and parts[0].strip().lower() == "sverige":
        parts.pop(0)
    if len(parts) >= 2:
        parts.pop(0)
    return " – ".join(parts).strip()

def notice_url(n):
    L = n.get("links") or {}
    for kind in ("htmlDirect", "html", "pdf"):
        d = L.get(kind) or {}
        if d:
            return next(iter(d.values()))
    return f"https://ted.europa.eu/sv/notice/{n.get('ND')}/html"

def deadline(n):
    for k in ("deadline-receipt-tender-date-lot", "deadline-date-lot", "deadline-receipt-request-date-lot"):
        d = ymd(n.get(k))
        if d:
            return d
    return None

COMPANY = re.compile(r"\b(ab|aktiebolag|hb|kb|handelsbolag|kommanditbolag|ek\.? ?för|ekonomisk förening|ltd|limited|oy|as|a/s|asa|gmbh|bv|nv|sa|sas|inc|llc|plc|kommun|region|stiftelse|förening)\b\.?", re.I)

# ---------------------------------------------------------------- data
T = load("ted.json")
A = load("awards.json")
generated = (T.get("generated_at") or datetime.datetime.utcnow().isoformat())[:10]
today = generated

def base(n):
    return {
        "nd": n.get("ND"), "title": title_of(n), "pd": ymd(n.get("PD")),
        "city": nice_city(first(n.get("buyer-city"))), "buyer": (first(n.get("organisation-name-buyer")) or "").strip(),
        "cpv": cpv2(n), "url": notice_url(n),
    }

open_items = []
for n in T["notices"]:
    b = base(n)
    b["deadline"] = deadline(n)
    v = n.get("estimated-value-glo") or n.get("total-value")
    b["value"] = money(first(v), first(n.get("estimated-value-cur-glo") or n.get("total-value-cur")))
    b["submit"] = first(n.get("submission-url-lot"))
    open_items.append(b)

awards = []
for n in A["notices"]:
    b = base(n)
    seen, winners = set(), []
    for w in all_of(n.get("winner-name")):
        w = re.sub(r"\s+", " ", str(w)).strip()
        if w and w.lower() not in seen:
            seen.add(w.lower()); winners.append(w)
    b["winners"] = winners
    b["decided"] = ymd(n.get("winner-decision-date")) or b["pd"]
    b["has_decision"] = bool(ymd(n.get("winner-decision-date")))
    v = n.get("result-value-notice")
    cur = first(n.get("result-value-cur-notice") or n.get("tender-value-cur"))
    if not v:
        tv = [float(x) for x in all_of(n.get("tender-value")) if re.match(r"^[\d.]+$", str(x))]
        v = sum(tv) if tv else None
    b["value"] = money(first(v) if not isinstance(v, float) else v, cur)
    awards.append(b)

def by_date(xs, key="pd"):
    return sorted(xs, key=lambda x: x.get(key) or "", reverse=True)

def is_open(x):
    return x["deadline"] and x["deadline"] >= today

# Leverantörer grupperas på namnet utan skiftläge ("SWECO" = "Sweco"); den vanligaste stavningen visas.
win_names = collections.defaultdict(collections.Counter)
for a in awards:
    for w in a["winners"]:
        win_names[w.lower()][w] += 1
def winner_display(key):
    return win_names[key].most_common(1)[0][0]

# ---------------------------------------------------------------- registry
REG_PATH = os.path.join(ROOT, "data", "pages.json")
reg = json.load(open(REG_PATH, encoding="utf-8")) if os.path.exists(REG_PATH) else {}
for k in ("ort", "bransch", "myndighet", "leverantor"):
    reg.setdefault(k, {})

def register(kind, key, name, count, threshold):
    if key in reg[kind] or count >= threshold:
        if key not in reg[kind]:
            # Undvik krockar mellan olika namn som ger samma slug.
            s, i = slugify(name), 2
            taken = {v["slug"] for v in reg[kind].values()}
            while s in taken:
                s = f"{slugify(name)}-{i}"; i += 1
            reg[kind][key] = {"slug": s, "name": name}
        else:
            reg[kind][key]["name"] = name
        return reg[kind][key]["slug"]
    return None

city_c = collections.Counter(x["city"] for x in open_items + awards if x["city"])
buyer_c = collections.Counter(x["buyer"].lower() for x in open_items + awards if x["buyer"])
buyer_name = {}
for x in open_items + awards:
    if x["buyer"]:
        buyer_name.setdefault(x["buyer"].lower(), x["buyer"])
win_c = collections.Counter(w.lower() for a in awards for w in a["winners"])

for c, n in city_c.items():
    register("ort", c.lower(), c, n, MIN_CITY)
for k, n in buyer_c.items():
    register("myndighet", k, buyer_name[k], n, MIN_BUYER)
for k, n in win_c.items():
    if COMPANY.search(winner_display(k)):
        register("leverantor", k, winner_display(k), n, MIN_WINS)
for c in CPV:
    reg["bransch"].setdefault(c, {"slug": f"{c}-{slugify(CPV[c])}", "name": CPV[c]})

def link(kind, key, text=None):
    e = reg[kind].get((key or "").lower() if kind != "bransch" else key)
    text = E(text if text is not None else (e["name"] if e else key))
    if not e:
        return text
    folder = {"ort": "upphandlingar", "bransch": "bransch", "myndighet": "myndighet", "leverantor": "leverantor"}[kind]
    return f'<a href="/{folder}/{e["slug"]}.html">{text}</a>'

def winners_html(a):
    return ", ".join(link("leverantor", w, w) for w in a["winners"]) or "ingen vinnare angiven i annonsen"

# ---------------------------------------------------------------- template
kunskap = open(os.path.join(ROOT, "kunskap.html"), encoding="utf-8").read()
STYLE = kunskap[kunskap.index("<style>"):kunskap.index("</style>") + len("</style>")]
EXTRA_CSS = """<style>
  .data-main{ max-width:980px; margin:0 auto; padding:8px 16px 48px; }
  .data-main h1{ font-size:clamp(1.6rem,3.4vw,2.2rem); line-height:1.2; margin:.6rem 0 .3rem; }
  .data-main h2{ font-size:1.25rem; margin:2rem 0 .6rem; }
  .crumbs{ font-size:.85rem; color:var(--muted); margin-top:14px; }
  .crumbs a{ color:var(--muted); }
  .stats{ display:flex; flex-wrap:wrap; gap:10px; margin:14px 0 6px; }
  .stat{ background:var(--card); border:1px solid var(--ring); border-radius:12px; padding:10px 14px; }
  .stat b{ display:block; font-size:1.3rem; }
  .stat span{ font-size:.85rem; color:var(--muted); }
  .rows{ list-style:none; padding:0; margin:0; border-top:1px solid var(--ring); }
  .rows li{ padding:12px 0; border-bottom:1px solid var(--ring); }
  .rows .t{ font-weight:600; }
  .rows .t a{ color:var(--fg); }
  .rows .m{ font-size:.88rem; color:var(--muted); margin-top:3px; }
  .rows .m a{ color:var(--muted); }
  .rows .w{ font-size:.92rem; margin-top:4px; }
  .cols{ columns:2 220px; column-gap:28px; padding-left:18px; }
  .cols li{ margin:0 0 6px; break-inside:avoid; }
  .note{ font-size:.88rem; color:var(--muted); background:var(--card); border-radius:10px; padding:12px 14px; margin:20px 0; }
  .data-main a{ color:var(--link); }
  .cta-row{ margin:18px 0; }
  .cta-row a{ display:inline-block; background:var(--key-highlight); color:#fff; padding:.55rem .9rem; border-radius:9px; text-decoration:none; font-weight:600; }
</style>"""

HEADER = kunskap[kunskap.index("<header>"):kunskap.index("</header>") + len("</header>")].replace(' aria-current="page"', "")
FOOTER = kunskap[kunskap.index("<footer>"):kunskap.index("</footer>") + len("</footer>")]
MENU_JS = kunskap[kunskap.index("<script>\n  function setupMobileMenu"):]
MENU_JS = MENU_JS[:MENU_JS.index("</script>") + len("</script>")]

def page(path, title, desc, h1, crumbs, body, modified):
    url = f"{SITE}/{path}".replace("/index.html", "/")
    bc = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": n, "item": u} for i, (n, u) in enumerate(crumbs + [(h1, url)])]}
    wp = {"@context": "https://schema.org", "@type": "CollectionPage", "name": h1, "description": desc, "url": url,
          "dateModified": modified, "isPartOf": {"@type": "WebSite", "name": "vembudar.se", "url": SITE + "/"}}
    crumb_html = " › ".join(f'<a href="{u.replace(SITE, "") or "/"}">{E(n)}</a>' for n, u in crumbs) + f" › {E(h1)}"
    doc = f"""<!doctype html>
<html lang="sv">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>{E(title)}</title>
  <meta name="description" content="{E(desc)}" />
  <link rel="canonical" href="{url}">
  <meta name="robots" content="index,follow,max-snippet:-1">
  <meta name="color-scheme" content="light dark">
  <meta property="og:type" content="website">
  <meta property="og:site_name" content="vembudar.se">
  <meta property="og:title" content="{E(h1)}">
  <meta property="og:description" content="{E(desc)}">
  <meta property="og:url" content="{url}">
  <meta property="og:image" content="{SITE}/assets/og-default.jpg">
  {STYLE}
  {EXTRA_CSS}
  <script type="application/ld+json">{json.dumps(wp, ensure_ascii=False)}</script>
  <script type="application/ld+json">{json.dumps(bc, ensure_ascii=False)}</script>
</head>
<body>
  {HEADER}
  <main class="data-main">
    <p class="crumbs">{crumb_html}</p>
    <h1>{E(h1)}</h1>
    <p class="page-updated" style="color:var(--muted);font-size:.9rem;margin:.25rem 0 1rem">Uppdaterad <time datetime="{modified}">{sv_date(modified, True)}</time> med data från TED</p>
{body}
    <p class="note">Uppgifterna kommer från TED, EU:s databas för upphandlingsannonser, och täcker annonser publicerade de senaste 90 dagarna. Upphandlingar som bara annonseras i svenska databaser eller direktupphandlas finns inte med. Kontrollera alltid detaljerna i själva annonsen innan du lämnar anbud.</p>
  </main>
  {FOOTER}
{MENU_JS}
</body>
</html>
"""
    full = os.path.join(ROOT, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    old = open(full, encoding="utf-8").read() if os.path.exists(full) else None
    if old != doc:
        with open(full, "w", encoding="utf-8") as f:
            f.write(doc)
    SITEMAP.append((url, modified))

SITEMAP = []
HOME = ("Start", SITE + "/")
HUB = ("Upphandlingar per ort och bransch", SITE + "/upphandlingar/")

def open_rows(xs, show_city=True, show_buyer=True, limit=60):
    if not xs:
        return '<p>Inga öppna upphandlingar just nu. Nya annonser kommer ofta, så titta in igen eller <a href="/">sök bland alla upphandlingar</a>.</p>'
    out = ['<ul class="rows">']
    for x in xs[:limit]:
        meta = [f"Sista svarsdag {sv_date(x['deadline'])}"]
        if show_buyer and x["buyer"]:
            meta.append(link("myndighet", x["buyer"], x["buyer"]))
        if show_city and x["city"]:
            meta.append(link("ort", x["city"], x["city"]))
        if x["value"]:
            meta.append(f"Uppskattat värde {x['value']}")
        out.append(f'<li><div class="t"><a href="{E(x["url"])}" rel="nofollow noopener" target="_blank">{E(x["title"])}</a></div><div class="m">{" · ".join(meta)}</div></li>')
    out.append("</ul>")
    if len(xs) > limit:
        out.append(f'<p>Och {len(xs) - limit} till. <a href="/">Sök och filtrera bland alla</a>.</p>')
    return "\n".join(out)

def award_rows(xs, show_buyer=True, show_city=False, limit=40):
    if not xs:
        return "<p>Inga tilldelningar publicerade de senaste 90 dagarna.</p>"
    out = ['<ul class="rows">']
    for a in xs[:limit]:
        meta = [f"{'Beslut' if a['has_decision'] else 'Publicerad'} {sv_date(a['decided'])}"]
        if show_buyer and a["buyer"]:
            meta.append(link("myndighet", a["buyer"], a["buyer"]))
        if show_city and a["city"]:
            meta.append(link("ort", a["city"], a["city"]))
        if a["value"]:
            meta.append(f"Värde {a['value']}")
        out.append(f'<li><div class="t"><a href="{E(a["url"])}" rel="nofollow noopener" target="_blank">{E(a["title"])}</a></div><div class="w">Vann: {winners_html(a)}</div><div class="m">{" · ".join(meta)}</div></li>')
    out.append("</ul>")
    return "\n".join(out)

def stats(*pairs):
    return '<div class="stats">' + "".join(f'<div class="stat"><b>{v}</b><span>{E(k)}</span></div>' for k, v in pairs) + "</div>"

def top_list(counter, kind, n=12, unit="annonser"):
    items = [(k, c) for k, c in counter.most_common() if k][:n]
    if not items:
        return ""
    return '<ul class="cols">' + "".join(f"<li>{link(kind, k, reg[kind].get(k, {}).get('name') if kind != 'bransch' else CPV.get(k))} ({c} {unit})</li>" for k, c in items) + "</ul>"

def last_mod(xs):
    return max([x["pd"] for x in xs if x.get("pd")] or [today])

def sorted_open(xs):
    return sorted([x for x in xs if is_open(x)], key=lambda x: x["deadline"])

# ---------------------------------------------------------------- ort
for key, e in reg["ort"].items():
    name = e["name"]
    o = [x for x in open_items if (x["city"] or "").lower() == key]
    a = by_date([x for x in awards if (x["city"] or "").lower() == key], "decided")
    op = sorted_open(o)
    body = stats(("öppna för anbud", len(op)), ("annonser senaste 90 dagarna", len(o)), ("tilldelningar", len(a)))
    body += f"\n<p>Här är de offentliga upphandlingar som myndigheter, kommuner och bolag med adress i {E(name)} har annonserat i TED. Listan börjar med den som stänger först. Längre ner ser du vilka företag som vunnit de senaste upphandlingarna, vilket ger en bra bild av vilka du konkurrerar med.</p>"
    body += f'\n<h2>Öppna upphandlingar i {E(name)}</h2>\n' + open_rows(op, show_city=False)
    body += f'\n<h2>Vem vann upphandlingar i {E(name)}?</h2>\n' + award_rows(a)
    bc = collections.Counter(x["buyer"].lower() for x in o + a if x["buyer"])
    if bc:
        body += f'\n<h2>Flest annonser i {E(name)}</h2>\n' + top_list(bc, "myndighet", 10)
    cc = collections.Counter(x["cpv"] for x in o if x["cpv"])
    if cc:
        body += f'\n<h2>Vanligaste branscherna</h2>\n' + top_list(cc, "bransch", 10)
    page(f"upphandlingar/{e['slug']}.html",
         f"Upphandlingar i {name}: {len(op)} öppna just nu | vembudar.se",
         f"Offentliga upphandlingar i {name} från TED: {len(op)} öppna för anbud, sista svarsdag och värde, plus vilka företag som vunnit nyligen.",
         f"Offentliga upphandlingar i {name}", [HOME, HUB], body, last_mod(o + a))

# ---------------------------------------------------------------- bransch
for key, e in reg["bransch"].items():
    name = CPV[key]
    o = [x for x in open_items if x["cpv"] == key]
    a = by_date([x for x in awards if x["cpv"] == key], "decided")
    op = sorted_open(o)
    body = stats(("öppna för anbud", len(op)), ("annonser senaste 90 dagarna", len(o)), ("tilldelningar", len(a)))
    body += f"\n<p>Upphandlingar där huvudsaklig CPV-kod börjar på {key}, alltså {E(name.lower())}. En upphandling kan ha flera CPV-koder, så sök gärna även på fritext på <a href=\"/\">startsidan</a> och läs mer om hur koderna fungerar i <a href=\"/cpv-koder.html\">guiden om CPV-koder</a>.</p>"
    body += f"\n<h2>Öppna upphandlingar: {E(name.lower())}</h2>\n" + open_rows(op)
    body += "\n<h2>Senaste tilldelningarna</h2>\n" + award_rows(a, show_city=True, limit=30)
    wc = collections.Counter(w.lower() for x in a for w in x["winners"])
    if wc:
        body += "\n<h2>Leverantörer som vunnit flest</h2>\n" + "<ul class=\"cols\">" + "".join(f"<li>{link('leverantor', k, winner_display(k))} ({c})</li>" for k, c in wc.most_common(12)) + "</ul>"
    cc = collections.Counter((x["city"] or "").lower() for x in o if x["city"])
    if cc:
        body += "\n<h2>Orter med flest annonser</h2>\n" + top_list(cc, "ort", 12)
    page(f"bransch/{e['slug']}.html",
         f"Upphandlingar {name.lower()} (CPV {key}): {len(op)} öppna | vembudar.se",
         f"Aktuella offentliga upphandlingar inom {name.lower()} (CPV {key}) i hela Sverige, med sista svarsdag och vilka som vunnit nyligen.",
         f"Upphandlingar inom {name.lower()}", [HOME, HUB], body, last_mod(o + a))

# ---------------------------------------------------------------- myndighet
for key, e in reg["myndighet"].items():
    name = e["name"]
    o = [x for x in open_items if x["buyer"].lower() == key]
    a = by_date([x for x in awards if x["buyer"].lower() == key], "decided")
    op = sorted_open(o)
    city = next((x["city"] for x in o + a if x["city"]), None)
    body = stats(("öppna för anbud", len(op)), ("annonser senaste 90 dagarna", len(o)), ("tilldelningar", len(a)))
    body += f"\n<p>{E(name)}{' i ' + link('ort', city, city) if city else ''} har publicerat {len(o) + len(a)} annonser i TED de senaste 90 dagarna. Nedan ser du vad som går att lämna anbud på nu och vilka leverantörer som har fått kontrakt.</p>"
    body += "\n<h2>Öppna upphandlingar</h2>\n" + open_rows(op, show_buyer=False)
    body += f"\n<h2>Vem har vunnit upphandlingar hos {E(name)}?</h2>\n" + award_rows(a, show_buyer=False)
    wc = collections.Counter(w.lower() for x in a for w in x["winners"])
    if len(wc) > 1:
        body += "\n<h2>Leverantörer med flest kontrakt</h2>\n" + "<ul class=\"cols\">" + "".join(f"<li>{link('leverantor', k, winner_display(k))} ({c})</li>" for k, c in wc.most_common(10)) + "</ul>"
    cc = collections.Counter(x["cpv"] for x in o + a if x["cpv"])
    if cc:
        body += "\n<h2>Vad de köper</h2>\n" + top_list(cc, "bransch", 8)
    page(f"myndighet/{e['slug']}.html",
         f"{name}: upphandlingar och vem som vunnit | vembudar.se",
         f"Aktuella upphandlingar från {name} med sista svarsdag, och vilka leverantörer som vunnit deras senaste upphandlingar. Data från TED.",
         f"Upphandlingar från {name}", [HOME, ("Upphandlande organisationer", SITE + "/myndighet/")], body, last_mod(o + a))

# ---------------------------------------------------------------- leverantör
for key, e in reg["leverantor"].items():
    name = e["name"]
    a = by_date([x for x in awards if key in (w.lower() for w in x["winners"])], "decided")
    body = stats(("vunna upphandlingar senaste 90 dagarna", len(a)))
    body += f"\n<p>Upphandlingar där {E(name)} står som vinnare i tilldelningsmeddelanden publicerade i TED. Värdet gäller hela upphandlingen. Har flera leverantörer fått kontrakt, till exempel i ett ramavtal, delas värdet mellan dem.</p>"
    body += "\n<h2>Vunna upphandlingar</h2>\n" + award_rows(a, show_city=True, limit=60)
    bc = collections.Counter(x["buyer"].lower() for x in a if x["buyer"])
    if bc:
        body += "\n<h2>Köpare</h2>\n" + top_list(bc, "myndighet", 12, "kontrakt")
    page(f"leverantor/{e['slug']}.html",
         f"{name}: vunna offentliga upphandlingar | vembudar.se",
         f"Offentliga upphandlingar som {name} har vunnit enligt TED, med köpare, beslutsdatum och värde.",
         f"Upphandlingar som {name} har vunnit", [HOME, ("Vem vann?", SITE + "/vem-vann/")], body, last_mod(a))

# ---------------------------------------------------------------- hubbar
op_all = sorted_open(open_items)
cities_sorted = sorted(reg["ort"].items(), key=lambda kv: kv[1]["name"])
city_counts = collections.Counter((x["city"] or "").lower() for x in op_all if x["city"])
cpv_counts = collections.Counter(x["cpv"] for x in op_all if x["cpv"])
body = stats(("öppna för anbud i hela Sverige", len(op_all)), ("orter", len(reg["ort"])), ("tilldelningar senaste 90 dagarna", len(awards)))
body += "\n<p>Välj en ort eller bransch för att se vad som går att lämna anbud på just nu, med sista svarsdag och länk till annonsen. Vill du hellre filtrera själv finns <a href=\"/\">sökningen på startsidan</a>. Vill du se vilka företag som vinner, gå till <a href=\"/vem-vann/\">Vem vann?</a>.</p>"
body += "\n<h2>Branscher</h2>\n<ul class=\"cols\">" + "".join(f"<li>{link('bransch', k)} ({cpv_counts.get(k, 0)} öppna)</li>" for k in sorted(CPV, key=lambda k: CPV[k])) + "</ul>"
body += "\n<h2>Orter</h2>\n<ul class=\"cols\">" + "".join(f"<li>{link('ort', k)} ({city_counts.get(k, 0)} öppna)</li>" for k, _ in cities_sorted) + "</ul>"
page("upphandlingar/index.html", "Offentliga upphandlingar per ort och bransch | vembudar.se",
     f"{len(op_all)} öppna offentliga upphandlingar i Sverige just nu, sorterade per ort och bransch. Uppdateras varje dag från TED.",
     "Upphandlingar per ort och bransch", [HOME], body, today)

buyers_sorted = sorted(reg["myndighet"].items(), key=lambda kv: kv[1]["name"].lower())
body = f"\n<p>Kommuner, regioner, myndigheter och kommunala bolag som har annonserat minst {MIN_BUYER} gånger i TED. Varje sida visar öppna upphandlingar och vilka leverantörer som vunnit.</p>"
groups = collections.OrderedDict()
for k, e in buyers_sorted:
    ch = e["name"][:1].upper()
    groups.setdefault(ch if ch.isalpha() else "#", []).append(k)
for ch, ks in groups.items():
    body += f"\n<h2>{E(ch)}</h2>\n<ul class=\"cols\">" + "".join(f"<li>{link('myndighet', k)}</li>" for k in ks) + "</ul>"
page("myndighet/index.html", "Upphandlande organisationer A–Ö | vembudar.se",
     "Alla kommuner, regioner och myndigheter som annonserat upphandlingar i TED de senaste 90 dagarna, med öppna annonser och vem som vunnit.",
     "Upphandlande organisationer", [HOME], body, today)

recent = by_date(awards, "decided")
top_w = [(k, c) for k, c in win_c.most_common() if k in reg["leverantor"]][:40]
body = stats(("tilldelningar senaste 90 dagarna", len(awards)), ("vinnande leverantörer", len(win_c)))
body += """
<p>När en upphandling är avgjord publicerar köparen ett tilldelningsmeddelande som visar vem som fick kontraktet och ofta till vilket värde. Det är bra underlag när du ska bedöma om en upphandling är värd att svara på: vem brukar vinna, hur stora är kontrakten och hur ofta byter köparen leverantör. Har du själv förlorat finns mer om nästa steg i guiden om <a href="/overprovning-nar-du-forlorar.html">överprövning</a>.</p>
<p>Klicka på en köpare för att se allt de har upphandlat, eller på en leverantör för att se vad de har vunnit.</p>"""
body += "\n<h2>Senaste tilldelningarna</h2>\n" + award_rows(recent, show_city=True, limit=80)
if top_w:
    body += "\n<h2>Leverantörer som vunnit flest upphandlingar</h2>\n<ul class=\"cols\">" + "".join(f"<li>{link('leverantor', k)} ({c})</li>" for k, c in top_w) + "</ul>"
page("vem-vann/index.html", "Vem vann upphandlingen? Senaste tilldelningarna | vembudar.se",
     "Se vilka företag som vunnit offentliga upphandlingar i Sverige de senaste 90 dagarna, med köpare, värde och beslutsdatum. Uppdateras dagligen från TED.",
     "Vem vann upphandlingen?", [HOME], body, last_mod(awards))

# ---------------------------------------------------------------- sitemap, registry, startsidan
with open(os.path.join(ROOT, "sitemap-data.xml"), "w", encoding="utf-8") as f:
    f.write('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n')
    for u, m in SITEMAP:
        f.write(f"  <url><loc>{u}</loc><lastmod>{m}</lastmod></url>\n")
    f.write("</urlset>\n")

with open(REG_PATH, "w", encoding="utf-8") as f:
    json.dump(reg, f, ensure_ascii=False, indent=0, sort_keys=True)

idx_path = os.path.join(ROOT, "index.html")
idx = open(idx_path, encoding="utf-8").read()
top_cities = [k for k, _ in city_counts.most_common(14) if k in reg["ort"]]
top_cpv = [k for k, _ in cpv_counts.most_common(10)]
browse = (
    '<!-- BROWSE:START (genereras av scripts/build_pages.py) -->\n'
    '    <section class="browse" aria-label="Bläddra bland upphandlingar">\n'
    '      <h2>Bläddra</h2>\n'
    f'      <p><a href="/vem-vann/">Vem vann? Senaste tilldelningarna</a> · <a href="/upphandlingar/">Alla orter och branscher</a> · <a href="/myndighet/">Upphandlande organisationer A–Ö</a></p>\n'
    '      <p><strong>Orter:</strong> ' + " · ".join(link("ort", k) for k in top_cities) + '</p>\n'
    '      <p><strong>Branscher:</strong> ' + " · ".join(link("bransch", k) for k in top_cpv) + '</p>\n'
    '    </section>\n'
    '    <!-- BROWSE:END -->'
)
if "<!-- BROWSE:START" in idx:
    idx = re.sub(r"<!-- BROWSE:START.*?<!-- BROWSE:END -->", lambda m: browse, idx, flags=re.S)
    open(idx_path, "w", encoding="utf-8").write(idx)

print(f"Byggde {len(SITEMAP)} sidor: {len(reg['ort'])} orter, {len(reg['bransch'])} branscher, "
      f"{len(reg['myndighet'])} organisationer, {len(reg['leverantor'])} leverantörer.")
