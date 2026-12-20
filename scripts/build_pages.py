#!/usr/bin/env python3
"""Bygger vembudar.se:s statiska datasidor ur TED-data. Körs av GitHub Action efter fetch_ted.py.

Indata:  data/ted.json och data/awards.json (senaste 90 dagarna, från fetch_ted.py) och, en gång,
         data/backfill/*.json (scripts/backfill.py).
Historik: data/history.json, en post per TED-annons (ND), sparas för alltid. Fältet `seen` är dagen
         annonsen först kom in, och styr vad e-postbevakningen räknar som nytt.

Sidor:
  /upphandling/<titel>-<nd>.html  en sida per upphandling (annons + tilldelning ihopkopplade via
                                  procedure-identifier), för allt publicerat senaste året
  /upphandlingar/<ort>.html       per ort         /bransch/<cpv>-<namn>.html   per CPV-huvudgrupp
  /myndighet/<namn>.html          per köpare      /leverantor/<namn>.html      per vinnande företag
  /vem-vann/  /avtal-som-loper-ut/  /upphandlingar/  /myndighet/              översikter
  /rss/...xml                     RSS per ort, bransch och köpare, plus /rss/alla.xml
Dessutom: sitemap-data.xml, data/nya.json (för bevakningen), data/pages.json (alla sidor som
någonsin byggts, så att ingen indexerad adress försvinner), bläddringsrutan i index.html och en
`vb`-länk per annons i data/ted.json som startsidan använder.

Leverantörers organisationsnummer används aldrig: för enskilda firmor är det ett personnummer.
"""
import json, os, re, html, datetime, collections, glob

ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), ".."))
SITE = "https://www.vembudar.se"
MIN_CITY, MIN_BUYER, MIN_WINS = 5, 3, 3

def P(*a):
    return os.path.join(ROOT, *a)

def load(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)

# ---------------------------------------------------------------- hjälpare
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

def slugify(s, n=70):
    s = s.lower()
    for a, b in (("å", "a"), ("ä", "a"), ("ö", "o"), ("é", "e"), ("ü", "u"), ("æ", "a"), ("ø", "o")):
        s = s.replace(a, b)
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:n].strip("-") or "x"

def nice_city(s):
    if not s:
        return None
    s = re.sub(r"\s+", " ", str(s)).strip()
    return re.sub(r"(^|[\s-])(\w)", lambda m: m.group(1) + m.group(2).upper(), s.lower()) if s.isupper() else s

def ymd(v):
    m = re.search(r"\d{4}-\d{2}-\d{2}", str(v if isinstance(v, str) else first(v) or ""))
    return m.group(0) if m else None

def all_dates(v):
    return sorted(set(re.findall(r"\d{4}-\d{2}-\d{2}", json.dumps(v)))) if v else []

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
COMPANY = re.compile(r"\b(ab|aktiebolag|hb|kb|handelsbolag|kommanditbolag|ek\.? ?för|ekonomisk förening|ltd|limited|oy|oyj|as|a/s|asa|aps|gmbh|bv|nv|sa|sas|srl|inc|llc|plc|kommun|region|stiftelse|förening)\b\.?", re.I)

def title_of(ti):
    ti = ti or {}
    t = ti.get("swe") or ti.get("eng") or next(iter(ti.values()), "") or "(saknar titel)"
    parts = t.split(" – ")
    if len(parts) >= 2 and parts[0].strip().lower() == "sverige":
        parts.pop(0)
    if len(parts) >= 2:
        parts.pop(0)
    return " – ".join(parts).strip() or t

def ted_url(n):
    L = n.get("links") or {}
    for kind in ("htmlDirect", "html", "pdf"):
        d = L.get(kind) or {}
        if d:
            return next(iter(d.values()))
    return f"https://ted.europa.eu/sv/notice/{n.get('ND')}/html"

# ---------------------------------------------------------------- historik
TED = load(P("data", "ted.json"), {"notices": []})
AW = load(P("data", "awards.json"), {"notices": []})
today = (TED.get("generated_at") or datetime.datetime.utcnow().isoformat())[:10]
D = datetime.date.fromisoformat(today)
def days_ago(n):
    return (D - datetime.timedelta(days=n)).isoformat()
def days_ahead(n):
    return (D + datetime.timedelta(days=n)).isoformat()

def valid_proc(p):
    # Några annonser har platshållaren 00000000-0000-4000-8000-000000000000, som skulle klumpa ihop
    # orelaterade upphandlingar.
    p = first(p) if not isinstance(p, str) else p
    return p if p and not re.match(r"^0{8}-0{4}-", p) else None

def record(n, seen):
    nt = first(n.get("notice-type")) or ""
    r = {
        "nt": nt, "t": title_of(n.get("TI")), "pd": ymd(n.get("PD")),
        "city": nice_city(first(n.get("buyer-city"))),
        "buyer": re.sub(r"\s+", " ", str(first(n.get("organisation-name-buyer")) or "")).strip(),
        "url": ted_url(n), "proc": valid_proc(n.get("procedure-identifier")), "seen": seen,
    }
    c = re.sub(r"\D", "", str(first(n.get("main-classification-lot")) or first(n.get("classification-cpv")) or ""))[:2]
    r["cpv"] = c if c in CPV else None
    if nt.startswith("can-") or nt.startswith("veat"):
        seen_w, ws = set(), []
        for w in all_of(n.get("winner-name")):
            w = re.sub(r"\s+", " ", str(w)).strip()
            if w and w.lower() not in seen_w:
                seen_w.add(w.lower()); ws.append(w)
        r["w"] = ws
        r["dec"] = ymd(n.get("winner-decision-date"))
        v = first(n.get("result-value-notice"))
        if not v:
            tv = [float(x) for x in all_of(n.get("tender-value")) if re.match(r"^[\d.]+$", str(x))]
            v = sum(tv) if tv else None
        r["v"] = money(v, first(n.get("result-value-cur-notice") or n.get("tender-value-cur")))
        ends = all_dates(n.get("contract-duration-end-date-lot"))
        r["end"] = ends[-1] if ends else None
        ren = [int(x) for x in all_of(n.get("renewal-maximum-lot")) if str(x).isdigit()]
        r["ren"] = max(ren) if ren else 0
        r["fa"] = any(x and x != "none" for x in all_of(n.get("framework-agreement-lot")))
    else:
        dl = None
        for k in ("deadline-receipt-tender-date-lot", "deadline-date-lot", "deadline-receipt-request-date-lot"):
            dl = ymd(n.get(k))
            if dl:
                break
        r["dl"] = dl
        r["v"] = money(first(n.get("estimated-value-glo") or n.get("total-value")),
                       first(n.get("estimated-value-cur-glo") or n.get("total-value-cur")))
        r["sub"] = first(n.get("submission-url-lot"))
        r["doc"] = first(n.get("document-url-lot"))
    return {k: v for k, v in r.items() if v not in (None, "", [], False, 0)}

HIST_PATH = P("data", "history.json")
hist = load(HIST_PATH, {})
for path in sorted(glob.glob(P("data", "backfill", "*.json"))):
    for n in load(path)["notices"]:
        nd = n.get("ND")
        if nd and nd not in hist:
            hist[nd] = record(n, ymd(n.get("PD")))  # historik räknas aldrig som ny
for n in TED["notices"] + AW["notices"]:
    nd = n.get("ND")
    if not nd:
        continue
    seen = hist.get(nd, {}).get("seen") or today
    hist[nd] = record(n, seen)

with open(HIST_PATH, "w", encoding="utf-8") as f:
    f.write("{\n" + ",\n".join(json.dumps(k) + ":" + json.dumps(hist[k], ensure_ascii=False, separators=(",", ":"))
                               for k in sorted(hist)) + "\n}\n")

def is_award(r):
    return r["nt"].startswith("can-") or r["nt"].startswith("veat")

for nd, r in hist.items():
    r["nd"] = nd
    if r.get("proc") and not valid_proc(r["proc"]):
        del r["proc"]
notices = [r for r in hist.values() if not is_award(r)]
awards = [r for r in hist.values() if is_award(r)]
YEAR_AGO = days_ago(365)
awards_12 = [a for a in awards if (a.get("pd") or "") >= YEAR_AGO]
recent_cn = [r for r in notices if (r.get("pd") or "") >= days_ago(90)]
open_cn = sorted([r for r in notices if (r.get("dl") or "") >= today and r["nt"].startswith("cn-")], key=lambda r: r["dl"])

def by(xs, key):
    return sorted(xs, key=lambda x: x.get(key) or x.get("pd") or "", reverse=True)

def pkey(r):
    return r.get("proc") or "nd:" + r["nd"]

procs = collections.defaultdict(list)
for r in hist.values():
    procs[pkey(r)].append(r)
for k, rs in procs.items():
    rs.sort(key=lambda r: (r.get("pd") or "", r["nd"]))

# ---------------------------------------------------------------- register
reg = load(P("data", "pages.json"), {})
for k in ("ort", "bransch", "myndighet", "leverantor", "upphandling"):
    reg.setdefault(k, {})

def register(kind, key, name, ok, slug=None):
    e = reg[kind].get(key)
    if e:
        e["name"] = name
        return e["slug"]
    if not ok:
        return None
    s = slug or slugify(name)
    if kind != "upphandling":
        taken = {v["slug"] for v in reg[kind].values()}
        base, i = s, 2
        while s in taken:
            s = f"{base}-{i}"; i += 1
    reg[kind][key] = {"slug": s, "name": name}
    return s

win_names = collections.defaultdict(collections.Counter)
for a in awards:
    for w in a.get("w", []):
        win_names[w.lower()][w] += 1
def wname(k):
    return win_names[k].most_common(1)[0][0] if k in win_names else k

city_name, buyer_name = {}, {}
for r in sorted(hist.values(), key=lambda r: r.get("pd") or ""):
    if r.get("city"):
        city_name[r["city"].lower()] = r["city"]
    if r.get("buyer"):
        buyer_name[r["buyer"].lower()] = r["buyer"]
city_c = collections.Counter(r["city"].lower() for r in recent_cn + awards_12 if r.get("city"))
buyer_c = collections.Counter(r["buyer"].lower() for r in recent_cn + awards_12 if r.get("buyer"))
win_c12 = collections.Counter(w.lower() for a in awards_12 for w in a.get("w", []))

for k, c in city_c.items():
    register("ort", k, city_name[k], c >= MIN_CITY)
for k, c in buyer_c.items():
    register("myndighet", k, buyer_name[k], c >= MIN_BUYER)
for k, c in win_c12.items():
    register("leverantor", k, wname(k), c >= MIN_WINS and bool(COMPANY.search(wname(k))))
for c in CPV:
    reg["bransch"].setdefault(c, {"slug": f"{c}-{slugify(CPV[c])}", "name": CPV[c]})

def proc_title(rs):
    cn = [r for r in rs if not is_award(r)]
    return (cn[-1] if cn else rs[-1])["t"]
for k, rs in procs.items():
    latest = max(r.get("pd") or "" for r in rs)
    register("upphandling", k, proc_title(rs), latest >= YEAR_AGO, f"{slugify(proc_title(rs), 60)}-{rs[0]['nd']}")

FOLDER = {"ort": "upphandlingar", "bransch": "bransch", "myndighet": "myndighet", "leverantor": "leverantor", "upphandling": "upphandling"}
def ekey(kind, key):
    return key if kind in ("bransch", "upphandling") else (key or "").lower()
def href(kind, key):
    e = reg[kind].get(ekey(kind, key))
    return f"/{FOLDER[kind]}/{e['slug']}.html" if e else None

def link(kind, key, text=None):
    e = reg[kind].get(ekey(kind, key))
    text = E(text if text is not None else (e["name"] if e else key))
    h = href(kind, key)
    return f'<a href="{h}">{text}</a>' if h else text

def rec_link(r):
    h = href("upphandling", pkey(r))
    if h:
        return f'<a href="{h}">{E(r["t"])}</a>'
    return f'<a href="{E(r["url"])}" rel="nofollow noopener" target="_blank">{E(r["t"])}</a>'

def winners_html(a):
    return ", ".join(link("leverantor", w, w) for w in a.get("w", [])) or "ingen vinnare angiven i annonsen"

# ---------------------------------------------------------------- mall
kunskap = open(P("kunskap.html"), encoding="utf-8").read()
STYLE = kunskap[kunskap.index("<style>") + 7:kunskap.index("</style>")]
EXTRA_CSS = """
  .data-main{ max-width:980px; margin:0 auto; padding:8px 16px 48px; }
  .data-main h1{ font-size:clamp(1.6rem,3.4vw,2.2rem); line-height:1.2; margin:.6rem 0 .3rem; overflow-wrap:anywhere; }
  .data-main h2{ font-size:1.25rem; margin:2rem 0 .6rem; }
  .data-main a{ color:var(--link); }
  .crumbs{ font-size:.85rem; color:var(--muted); margin-top:14px; }
  .crumbs a{ color:var(--muted) !important; }
  .stats{ display:flex; flex-wrap:wrap; gap:10px; margin:14px 0 6px; }
  .stat{ background:var(--card); border:1px solid var(--ring); border-radius:12px; padding:10px 14px; }
  .stat b{ display:block; font-size:1.3rem; }
  .stat span{ font-size:.85rem; color:var(--muted); }
  .rows{ list-style:none; padding:0; margin:0; border-top:1px solid var(--ring); }
  .rows li{ padding:12px 0; border-bottom:1px solid var(--ring); }
  .rows .t{ font-weight:600; overflow-wrap:anywhere; }
  .rows .t a{ color:var(--fg); }
  .rows .m{ font-size:.88rem; color:var(--muted); margin-top:3px; }
  .rows .m a{ color:var(--muted); }
  .rows .w{ font-size:.92rem; margin-top:4px; }
  .cols{ columns:2 220px; column-gap:28px; padding-left:18px; }
  .cols li{ margin:0 0 6px; break-inside:avoid; }
  .note{ font-size:.88rem; color:var(--muted); background:var(--card); border-radius:10px; padding:12px 14px; margin:20px 0; }
  .facts{ display:grid; grid-template-columns:180px 1fr; border:1px solid var(--ring); border-radius:12px; overflow:hidden; margin:16px 0; }
  .facts dt,.facts dd{ margin:0; padding:10px 14px; border-bottom:1px solid var(--ring); }
  .facts dt{ font-size:.85rem; color:var(--muted); background:var(--card); }
  @media (max-width:560px){ .facts{ grid-template-columns:1fr; } .facts dt{ border-bottom:0; padding-bottom:2px; } }
  .status{ display:inline-block; font-weight:600; padding:.35rem .7rem; border-radius:999px; background:var(--chip); color:var(--chip-fg); margin:4px 0 8px; }
  .btns{ display:flex; flex-wrap:wrap; gap:8px; margin:14px 0; }
  .btns a{ display:inline-block; padding:.55rem .9rem; border-radius:9px; border:1px solid var(--ring); text-decoration:none; font-weight:600; color:var(--fg) !important; }
  .btns a.primary{ background:var(--key-highlight); border-color:var(--key-highlight); color:#fff !important; }
  .watch{ display:none; background:color-mix(in srgb, var(--key-highlight) 9%, transparent); border:2px solid var(--key-highlight); border-radius:14px; padding:16px 18px; margin:20px 0 6px; }
  .watch.on{ display:block; }
  .watch h2{ margin:0 0 6px !important; font-size:1.1rem !important; }
  .watch p{ margin:0 0 10px; font-size:.92rem; }
  .watch form{ display:flex; flex-wrap:wrap; gap:8px; }
  .watch input[type=email]{ flex:1 1 220px; font:inherit; padding:.55rem .7rem; border:1px solid var(--ring); border-radius:9px; background:var(--bg); color:var(--fg); }
  .watch button{ font:inherit; font-weight:600; padding:.55rem .9rem; border:0; border-radius:9px; background:var(--key-highlight); color:#fff; cursor:pointer; }
  .watch .msg{ font-size:.9rem; margin-top:8px; }
  .rss{ font-size:.85rem; color:var(--muted); }
"""
css = STYLE + EXTRA_CSS
css_path = P("assets", "data.css")
if not os.path.exists(css_path) or open(css_path, encoding="utf-8").read() != css:
    open(css_path, "w", encoding="utf-8").write(css)

HEADER = kunskap[kunskap.index("<header>"):kunskap.index("</header>") + len("</header>")].replace(' aria-current="page"', "")
FOOTER = kunskap[kunskap.index("<footer>"):kunskap.index("</footer>") + len("</footer>")]
MENU_JS = kunskap[kunskap.index("<script>\n  function setupMobileMenu"):]
MENU_JS = MENU_JS[:MENU_JS.index("</script>") + len("</script>")]
_menu = MENU_JS[len("<script>"):-len("</script>")].strip() + "\n"
if not os.path.exists(P("assets", "menu.js")) or open(P("assets", "menu.js"), encoding="utf-8").read() != _menu:
    open(P("assets", "menu.js"), "w", encoding="utf-8").write(_menu)
MENU_JS = '<script src="/assets/menu.js" defer></script>'

SITEMAP = []
HOME = ("Start", SITE + "/")

def write(path, doc):
    full = P(path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    old = open(full, encoding="utf-8").read() if os.path.exists(full) else None
    if old != doc:
        with open(full, "w", encoding="utf-8") as f:
            f.write(doc)

def page(path, title, desc, h1, crumbs, body, modified, rss=None):
    url = f"{SITE}/{path}".replace("/index.html", "/")
    bc = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": n, "item": u} for i, (n, u) in enumerate(crumbs + [(h1, url)])]}
    wp = {"@context": "https://schema.org", "@type": "CollectionPage", "name": h1, "description": desc, "url": url,
          "dateModified": modified, "isPartOf": {"@type": "WebSite", "name": "vembudar.se", "url": SITE + "/"}}
    crumb_html = " › ".join(f'<a href="{u.replace(SITE, "") or "/"}">{E(n)}</a>' for n, u in crumbs) + f" › {E(h1)}"
    rss_tag = f'\n  <link rel="alternate" type="application/rss+xml" title="{E(h1)}" href="{rss}">' if rss else ""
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
  <link rel="stylesheet" href="/assets/data.css">{rss_tag}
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
    <p class="note">Uppgifterna kommer från TED, EU:s databas för upphandlingsannonser. Upphandlingar som bara annonseras i svenska databaser eller direktupphandlas finns inte med. Kontrollera alltid detaljerna i själva annonsen innan du lämnar anbud.</p>
  </main>
  {FOOTER}
{MENU_JS}
<script src="/assets/watch.js?v=4" defer></script>
</body>
</html>
"""
    write(path, doc)
    SITEMAP.append((url, modified))

def watch_box(kind, key, label, what):
    """Bevakningsruta. Dold tills assets/watch.js slår på den."""
    e = reg[kind].get(ekey(kind, key))
    rss = f"/rss/{kind}/{e['slug']}.xml" if e else "/rss/alla.xml"
    return f"""
<section class="watch" data-kind="{kind}" data-key="{E(ekey(kind, key))}" data-label="{E(label)}">
  <h2>Få nya upphandlingar {E(what)} på mejl</h2>
  <p>Välj orter och branscher du är intresserad av. Du får ett mejl när något nytt publiceras, högst ett om dagen, bekräftar via en länk och avslutar med ett klick. Adressen används bara till bevakningen.</p>
  <form><input type="email" name="email" required placeholder="din@epost.se" aria-label="E-postadress"><button type="submit">Bevaka</button></form>
  <div class="msg" aria-live="polite"></div>
</section>
<p class="rss">Hellre RSS? <a href="{rss}">Prenumerera på flödet</a>.</p>"""

def stats(*pairs):
    return '<div class="stats">' + "".join(f'<div class="stat"><b>{v}</b><span>{E(k)}</span></div>' for k, v in pairs) + "</div>"

def open_rows(xs, show_city=True, show_buyer=True, limit=60):
    if not xs:
        return '<p>Inga öppna upphandlingar just nu. Nya annonser kommer ofta, så titta in igen eller <a href="/">sök bland alla upphandlingar</a>.</p>'
    out = ['<ul class="rows">']
    for x in xs[:limit]:
        meta = [f"Sista svarsdag {sv_date(x['dl'])}"]
        if show_buyer and x.get("buyer"):
            meta.append(link("myndighet", x["buyer"], x["buyer"]))
        if show_city and x.get("city"):
            meta.append(link("ort", x["city"], x["city"]))
        if x.get("v"):
            meta.append(f"Uppskattat värde {x['v']}")
        out.append(f'<li><div class="t">{rec_link(x)}</div><div class="m">{" · ".join(meta)}</div></li>')
    out.append("</ul>")
    if len(xs) > limit:
        out.append(f'<p>Och {len(xs) - limit} till. <a href="/">Sök och filtrera bland alla</a>.</p>')
    return "\n".join(out)

def award_rows(xs, show_buyer=True, show_city=False, limit=40):
    if not xs:
        return "<p>Inga tilldelningar publicerade det senaste året.</p>"
    out = ['<ul class="rows">']
    for a in xs[:limit]:
        meta = [f"Beslut {sv_date(a['dec'])}" if a.get("dec") else f"Publicerad {sv_date(a.get('pd'))}"]
        if show_buyer and a.get("buyer"):
            meta.append(link("myndighet", a["buyer"], a["buyer"]))
        if show_city and a.get("city"):
            meta.append(link("ort", a["city"], a["city"]))
        if a.get("v"):
            meta.append(f"Värde {a['v']}")
        out.append(f'<li><div class="t">{rec_link(a)}</div><div class="w">Vann: {winners_html(a)}</div><div class="m">{" · ".join(meta)}</div></li>')
    out.append("</ul>")
    if len(xs) > limit:
        out.append(f"<p>Visar de {limit} senaste av {len(xs)}.</p>")
    return "\n".join(out)

def expiring(xs):
    """Tilldelningar vars avtal går ut inom ett år, en per upphandling, snarast först."""
    best = {}
    for a in xs:
        if a.get("end") and today <= a["end"] <= days_ahead(365):
            k = pkey(a)
            if k not in best or (a.get("pd") or "") > (best[k].get("pd") or ""):
                best[k] = a
    return sorted(best.values(), key=lambda a: a["end"])

def expiring_rows(xs, show_buyer=True, show_city=False, limit=30, more=True):
    if not xs:
        return "<p>Inga kända avtal som går ut det närmaste året. Alla tilldelningar anger inte avtalstid.</p>"
    out = ['<ul class="rows">']
    for a in xs[:limit]:
        meta = [f"Går ut {sv_date(a['end'])}"]
        if a.get("ren"):
            meta.append("kan förlängas")
        if show_buyer and a.get("buyer"):
            meta.append(link("myndighet", a["buyer"], a["buyer"]))
        if show_city and a.get("city"):
            meta.append(link("ort", a["city"], a["city"]))
        if a.get("v"):
            meta.append(f"Värde {a['v']}")
        out.append(f'<li><div class="t">{rec_link(a)}</div><div class="w">Har avtalet: {winners_html(a)}</div><div class="m">{" · ".join(meta)}</div></li>')
    out.append("</ul>")
    if len(xs) > limit:
        out.append(f'<p>Och {len(xs) - limit} till.' + (' Fler finns under <a href="/avtal-som-loper-ut/">Avtal som löper ut</a>.' if more else "") + "</p>")
    return "\n".join(out)

EXP_NOTE = "<p>Slutdatumet är avtalets ursprungliga period enligt tilldelningen. Många avtal kan förlängas, och en ny upphandling annonseras ofta flera månader innan det gamla avtalet tar slut. Det är där du har chansen att förbereda dig.</p>"

def top_list(counter, kind, n=12, unit="annonser"):
    items = [(k, c) for k, c in counter.most_common() if k][:n]
    if not items:
        return ""
    def name(k):
        if kind == "bransch":
            return CPV.get(k)
        e = reg[kind].get(k)
        return e["name"] if e else (wname(k) if kind == "leverantor" else buyer_name.get(k, city_name.get(k, k)))
    return '<ul class="cols">' + "".join(f"<li>{link(kind, k, name(k))} ({c} {unit})</li>" for k, c in items) + "</ul>"

def last_mod(xs):
    return max([x["pd"] for x in xs if x.get("pd")] or [today])

def low(x, f):
    return (x.get(f) or "").lower()

# ---------------------------------------------------------------- ort, bransch, myndighet
def entity_page(kind, key, name, match, h1, title, desc, intro, crumbs, what):
    o90 = [x for x in recent_cn if match(x)]
    op = [x for x in open_cn if match(x)]
    a12 = by([x for x in awards_12 if match(x)], "dec")
    ex = expiring([x for x in awards if match(x)])
    body = stats(("öppna för anbud", len(op)), ("annonser senaste 90 dagarna", len(o90)),
                 ("tilldelningar senaste året", len(a12)), ("avtal som går ut inom ett år", len(ex)))
    body += watch_box(kind, key, name, what)
    body += "\n" + intro
    body += "\n<h2>Öppna upphandlingar</h2>\n" + open_rows(op, show_city=kind != "ort", show_buyer=kind != "myndighet")
    body += '\n<h2 id="avtal">Avtal som löper ut</h2>\n' + EXP_NOTE + expiring_rows(ex, show_buyer=kind != "myndighet", show_city=kind == "bransch", limit=20)
    body += "\n<h2>Vem har vunnit?</h2>\n" + award_rows(a12, show_buyer=kind != "myndighet", show_city=kind == "bransch")
    wc = collections.Counter(w.lower() for x in a12 for w in x.get("w", []))
    if len(wc) > 1:
        body += "\n<h2>Leverantörer med flest kontrakt</h2>\n" + top_list(wc, "leverantor", 12, "kontrakt")
    if kind != "myndighet":
        bc = collections.Counter(low(x, "buyer") for x in o90 + a12 if x.get("buyer"))
        if bc:
            body += "\n<h2>Köpare med flest annonser</h2>\n" + top_list(bc, "myndighet", 10)
    if kind != "bransch":
        cc = collections.Counter(x["cpv"] for x in o90 + a12 if x.get("cpv"))
        if cc:
            body += "\n<h2>Vanligaste branscherna</h2>\n" + top_list(cc, "bransch", 10)
    if kind == "bransch":
        cc = collections.Counter(low(x, "city") for x in o90 if x.get("city"))
        if cc:
            body += "\n<h2>Orter med flest annonser</h2>\n" + top_list(cc, "ort", 12)
    slug = reg[kind][ekey(kind, key)]["slug"]
    page(f"{FOLDER[kind]}/{slug}.html", title(len(op)), desc(len(op)), h1, crumbs, body, last_mod(o90 + a12),
         rss=f"/rss/{kind}/{slug}.xml")

HUB = ("Upphandlingar per ort och bransch", SITE + "/upphandlingar/")
for key, e in reg["ort"].items():
    nm = e["name"]
    entity_page("ort", key, nm, lambda x, k=key: low(x, "city") == k,
                f"Offentliga upphandlingar i {nm}",
                lambda n, nm=nm: f"Upphandlingar i {nm}: {n} öppna just nu | vembudar.se",
                lambda n, nm=nm: f"Offentliga upphandlingar i {nm} från TED: {n} öppna för anbud, avtal som snart löper ut och vilka företag som vunnit.",
                f"<p>Här är de offentliga upphandlingar som myndigheter, kommuner och bolag med adress i {E(nm)} har annonserat i TED. Listan börjar med den som stänger först. Längre ner ser du vilka avtal som går ut det närmaste året och vilka företag som vunnit, vilket ger en bra bild av vem du konkurrerar med.</p>",
                [HOME, HUB], f"i {nm}")
for key in reg["bransch"]:
    nm = CPV[key]
    entity_page("bransch", key, nm, lambda x, k=key: x.get("cpv") == k,
                f"Upphandlingar inom {nm.lower()}",
                lambda n, nm=nm, key=key: f"Upphandlingar {nm.lower()} (CPV {key}): {n} öppna | vembudar.se",
                lambda n, nm=nm, key=key: f"Aktuella offentliga upphandlingar inom {nm.lower()} (CPV {key}) i hela Sverige, avtal som snart går ut och vilka som vunnit.",
                f"<p>Upphandlingar där huvudsaklig CPV-kod börjar på {key}, alltså {E(nm.lower())}. En upphandling kan ha flera CPV-koder, så sök gärna även på fritext på <a href=\"/\">startsidan</a> och läs mer om hur koderna fungerar i <a href=\"/cpv-koder.html\">guiden om CPV-koder</a>.</p>",
                [HOME, HUB], f"inom {nm.lower()}")
for key, e in reg["myndighet"].items():
    nm = e["name"]
    city = next((x["city"] for x in recent_cn + awards_12 if low(x, "buyer") == key and x.get("city")), None)
    entity_page("myndighet", key, nm, lambda x, k=key: low(x, "buyer") == k,
                f"Upphandlingar från {nm}",
                lambda n, nm=nm: f"{nm}: upphandlingar och vem som vunnit | vembudar.se",
                lambda n, nm=nm: f"Aktuella upphandlingar från {nm}, avtal som snart går ut och vilka leverantörer som vunnit. Data från TED.",
                f"<p>Allt {E(nm)}{' i ' + link('ort', city, city) if city else ''} har annonserat i TED: vad som går att lämna anbud på nu, vilka avtal som snart ska upphandlas igen och vilka leverantörer som fått kontrakt.</p>",
                [HOME, ("Upphandlande organisationer", SITE + "/myndighet/")], f"från {nm}")

# ---------------------------------------------------------------- leverantör
for key, e in reg["leverantor"].items():
    nm = e["name"]
    wins = by([x for x in awards if key in (w.lower() for w in x.get("w", []))], "dec")
    w12 = [x for x in wins if (x.get("pd") or "") >= YEAR_AGO]
    ex = expiring(wins)
    body = stats(("vunna upphandlingar senaste året", len(w12)), ("totalt sedan hösten 2023", len(wins)), ("avtal som går ut inom ett år", len(ex)))
    body += f"\n<p>Upphandlingar där {E(nm)} står som vinnare i tilldelningsmeddelanden publicerade i TED. Värdet gäller hela upphandlingen. Har flera leverantörer fått kontrakt, till exempel i ett ramavtal, delas värdet mellan dem.</p>"
    if ex:
        body += "\n<h2>Avtal som går ut</h2>\n" + EXP_NOTE + expiring_rows(ex, show_city=True, limit=20)
    body += "\n<h2>Vunna upphandlingar</h2>\n" + award_rows(wins, show_city=True, limit=80)
    bc = collections.Counter(low(x, "buyer") for x in wins if x.get("buyer"))
    if bc:
        body += "\n<h2>Köpare</h2>\n" + top_list(bc, "myndighet", 12, "kontrakt")
    page(f"leverantor/{e['slug']}.html", f"{nm}: vunna offentliga upphandlingar | vembudar.se",
         f"Offentliga upphandlingar som {nm} har vunnit enligt TED, med köpare, värde och när avtalen går ut.",
         f"Upphandlingar som {nm} har vunnit", [HOME, ("Vem vann?", SITE + "/vem-vann/")], body, last_mod(wins))

# ---------------------------------------------------------------- en sida per upphandling
awards_by_buyer_cpv = collections.defaultdict(list)
for a in awards:
    if a.get("w") and a.get("buyer") and a.get("cpv"):
        awards_by_buyer_cpv[(a["buyer"].lower(), a["cpv"])].append(a)
open_by_buyer = collections.defaultdict(list)
for x in open_cn:
    if x.get("buyer"):
        open_by_buyer[x["buyer"].lower()].append(x)

for key, e in reg["upphandling"].items():
    rs = procs.get(key)
    if not rs:
        continue
    cn = [r for r in rs if not is_award(r)]
    cans = [r for r in rs if is_award(r)]
    main = cn[-1] if cn else rs[-1]
    t = main["t"]
    buyer, city, cpv = main.get("buyer"), main.get("city"), main.get("cpv")
    winners = []
    for a in cans:
        for w in a.get("w", []):
            if w.lower() not in (x.lower() for x in winners):
                winners.append(w)
    dl = max((r.get("dl") for r in cn if r.get("dl")), default=None)
    is_open_now = bool(dl and dl >= today and any(r["nt"].startswith("cn-") for r in cn))
    end = max((a["end"] for a in cans if a.get("end")), default=None)
    if cans and winners:
        status = f"Avgjord: {', '.join(winners[:3])}{' m.fl.' if len(winners) > 3 else ''} vann"
    elif cans:
        status = "Avslutad, ingen vinnare angiven"
    elif is_open_now:
        status = f"Öppen för anbud till {sv_date(dl)}"
    elif dl:
        status = f"Svarstiden gick ut {sv_date(dl)}"
    elif any(r["nt"].startswith("pin") for r in cn):
        status = "Förhandsannons: planerad upphandling"
    else:
        status = "Annonserad"
    facts = []
    if buyer:
        facts.append(("Köpare", link("myndighet", buyer, buyer)))
    if city:
        facts.append(("Ort", link("ort", city, city)))
    if cpv:
        facts.append(("Bransch", f"{link('bransch', cpv)} (CPV {cpv})"))
    if rs[0].get("pd"):
        facts.append(("Publicerad", sv_date(rs[0]["pd"])))
    if dl:
        facts.append(("Sista svarsdag", sv_date(dl)))
    est = next((r.get("v") for r in reversed(cn) if r.get("v")), None)
    if est:
        facts.append(("Uppskattat värde", est))
    if winners:
        facts.append(("Vinnare", ", ".join(link("leverantor", w, w) for w in winners)))
    dec = max((a["dec"] for a in cans if a.get("dec")), default=None)
    if dec:
        facts.append(("Tilldelningsbeslut", sv_date(dec)))
    aval = next((a.get("v") for a in reversed(cans) if a.get("v")), None)
    if aval:
        facts.append(("Tilldelat värde", aval))
    if end:
        facts.append(("Avtalet går ut", sv_date(end) + (" (kan förlängas)" if any(a.get("ren") for a in cans) else "")))
    if any(a.get("fa") for a in cans):
        facts.append(("Avtalsform", "Ramavtal"))
    body = f'<p class="status">{E(status)}</p>\n<dl class="facts">' + "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in facts) + "</dl>"
    btns = []
    sub = next((r.get("sub") for r in reversed(cn) if r.get("sub")), None)
    doc = next((r.get("doc") for r in reversed(cn) if r.get("doc")), None)
    if is_open_now and sub:
        btns.append(f'<a class="primary" href="{E(sub)}" rel="nofollow noopener" target="_blank">Lämna anbud</a>')
    if doc:
        btns.append(f'<a href="{E(doc)}" rel="nofollow noopener" target="_blank">Upphandlingsdokument</a>')
    for r in rs[-4:]:
        lbl = "Tilldelningen på TED" if is_award(r) else "Annonsen på TED"
        btns.append(f'<a href="{E(r["url"])}" rel="nofollow noopener" target="_blank">{lbl}</a>')
    body += '\n<div class="btns">' + "".join(btns) + "</div>"
    if cpv:
        body += watch_box("bransch", cpv, CPV[cpv], f"inom {CPV[cpv].lower()}")
    if is_open_now:
        body += '\n<p>Läs förfrågningsunderlaget noga innan du bestämmer dig, särskilt skall-kraven och hur anbuden utvärderas. Vår <a href="/checklista-infor-anbudsinlamning.html">checklista inför anbudsinlämning</a> går igenom vad som brukar fälla anbud.</p>'
    elif not cans and dl:
        body += "\n<p>Svarstiden har gått ut men tilldelningen är inte publicerad i TED ännu. Den här sidan uppdateras när den kommer.</p>"
    if buyer and cpv:
        prev = by([a for a in awards_by_buyer_cpv.get((buyer.lower(), cpv), []) if pkey(a) != key], "dec")[:4]
        if prev:
            body += f"\n<h2>Tidigare vinnare hos {E(buyer)} inom {E(CPV[cpv].lower())}</h2>\n" + award_rows(prev, show_buyer=False, limit=4)
    if buyer and href("myndighet", buyer):
        body += f'\n<p>Se <a href="{href("myndighet", buyer)}">alla öppna upphandlingar från {E(buyer)}</a> och vilka avtal de har som snart går ut.</p>'
    desc = (f"Upphandling från {buyer}" if buyer else "Offentlig upphandling") + (f" i {city}" if city else "") + ". "
    if winners:
        desc += f"Vann: {', '.join(winners[:3])}."
    elif dl:
        desc += f"Sista svarsdag {sv_date(dl)}."
    if est and not winners:
        desc += f" Uppskattat värde {est}."
    desc += " Länkar till annons och underlag."
    bh = href("myndighet", buyer) if buyer else None
    crumbs = [HOME] + ([(buyer, SITE + bh)] if bh else [])
    page(f"upphandling/{e['slug']}.html", f"{t[:80]}{' – ' + buyer if buyer and len(t) < 60 else ''} | vembudar.se",
         desc[:300], t, crumbs, body, max(r.get("pd") or "" for r in rs) or today)

# Sidor vars nyckel har ändrats (t.ex. en annons som fått sitt procedure-id i efterhand) blir
# omdirigeringar till den nya sidan, så att ingen länk dör och inget dubbelinnehåll uppstår.
nd_to_key = {r["nd"]: pkey(r) for r in hist.values()}
live_slugs = {e["slug"] for k, e in reg["upphandling"].items() if k in procs}
for key in list(reg["upphandling"]):
    if key in procs:
        continue
    old = reg["upphandling"][key]
    target = None
    if key.startswith("nd:"):
        target = href("upphandling", nd_to_key.get(key[3:]))
    else:
        nd = old["slug"].rsplit("-", 2)
        nd = f"{nd[-2]}-{nd[-1]}" if len(nd) >= 3 else None
        target = href("upphandling", nd_to_key.get(nd)) if nd else None
    path = f"upphandling/{old['slug']}.html"
    if target and target != f"/{path}" and old["slug"] not in live_slugs:
        write(path, f'<!doctype html><html lang="sv"><head><meta charset="utf-8"><title>{E(old["name"])}</title>'
                    f'<link rel="canonical" href="{SITE}{target}"><meta name="robots" content="noindex">'
                    f'<meta http-equiv="refresh" content="0; url={target}"></head><body><a href="{target}">{E(old["name"])}</a></body></html>\n')
        old["moved"] = target
    else:
        if old["slug"] not in live_slugs and os.path.exists(P(path)):
            os.remove(P(path))
        del reg["upphandling"][key]

# ---------------------------------------------------------------- översikter
city_open = collections.Counter(low(x, "city") for x in open_cn if x.get("city"))
cpv_open = collections.Counter(x["cpv"] for x in open_cn if x.get("cpv"))
exp_all = expiring(awards)

body = stats(("öppna för anbud i hela Sverige", len(open_cn)), ("orter", len(reg["ort"])), ("tilldelningar senaste året", len(awards_12)))
body += "\n<p>Välj en ort eller bransch för att se vad som går att lämna anbud på just nu, med sista svarsdag och länk till annonsen. Vill du hellre filtrera själv finns <a href=\"/\">sökningen på startsidan</a>. Vilka företag som vinner ser du under <a href=\"/vem-vann/\">Vem vann?</a>, och vilka avtal som snart ska upphandlas igen under <a href=\"/avtal-som-loper-ut/\">Avtal som löper ut</a>.</p>"
body += "\n<h2>Branscher</h2>\n<ul class=\"cols\">" + "".join(f"<li>{link('bransch', k)} ({cpv_open.get(k, 0)} öppna)</li>" for k in sorted(CPV, key=lambda k: CPV[k])) + "</ul>"
body += "\n<h2>Orter</h2>\n<ul class=\"cols\">" + "".join(f"<li>{link('ort', k)} ({city_open.get(k, 0)} öppna)</li>" for k, _ in sorted(reg["ort"].items(), key=lambda kv: kv[1]["name"])) + "</ul>"
page("upphandlingar/index.html", "Offentliga upphandlingar per ort och bransch | vembudar.se",
     f"{len(open_cn)} öppna offentliga upphandlingar i Sverige just nu, sorterade per ort och bransch. Uppdateras varje dag från TED.",
     "Upphandlingar per ort och bransch", [HOME], body, today, rss="/rss/alla.xml")

body = f"\n<p>Kommuner, regioner, myndigheter och kommunala bolag som har annonserat minst {MIN_BUYER} gånger i TED. Varje sida visar öppna upphandlingar, avtal som snart går ut och vilka leverantörer som vunnit.</p>"
groups = collections.OrderedDict()
for k, e in sorted(reg["myndighet"].items(), key=lambda kv: kv[1]["name"].lower()):
    ch = e["name"][:1].upper()
    groups.setdefault(ch if ch.isalpha() else "#", []).append(k)
for ch, ks in groups.items():
    body += f"\n<h2>{E(ch)}</h2>\n<ul class=\"cols\">" + "".join(f"<li>{link('myndighet', k)}</li>" for k in ks) + "</ul>"
page("myndighet/index.html", "Upphandlande organisationer A–Ö | vembudar.se",
     "Kommuner, regioner och myndigheter som annonserar upphandlingar i TED, med öppna annonser, avtal som snart går ut och vem som vunnit.",
     "Upphandlande organisationer", [HOME], body, today)

top_w = [(k, c) for k, c in win_c12.most_common() if k in reg["leverantor"]][:40]
body = stats(("tilldelningar senaste året", len(awards_12)), ("vinnande leverantörer", len(win_c12)))
body += """
<p>När en upphandling är avgjord publicerar köparen ett tilldelningsmeddelande som visar vem som fick kontraktet och ofta till vilket värde. Det är bra underlag när du ska bedöma om en upphandling är värd att svara på: vem brukar vinna, hur stora är kontrakten och hur ofta byter köparen leverantör. Har du själv förlorat finns mer om nästa steg i guiden om <a href="/overprovning-nar-du-forlorar.html">överprövning</a>.</p>
<p>Klicka på en upphandling för detaljer, på en köpare för att se allt de har upphandlat, eller på en leverantör för att se vad de har vunnit.</p>"""
body += "\n<h2>Senaste tilldelningarna</h2>\n" + award_rows(by(awards_12, "dec"), show_city=True, limit=100)
if top_w:
    body += "\n<h2>Leverantörer som vunnit flest upphandlingar det senaste året</h2>\n<ul class=\"cols\">" + "".join(f"<li>{link('leverantor', k)} ({c})</li>" for k, c in top_w) + "</ul>"
page("vem-vann/index.html", "Vem vann upphandlingen? Senaste tilldelningarna | vembudar.se",
     "Se vilka företag som vunnit offentliga upphandlingar i Sverige, med köpare, värde och beslutsdatum. Uppdateras dagligen från TED.",
     "Vem vann upphandlingen?", [HOME], body, last_mod(awards_12))

body = stats(("avtal som går ut inom ett år", len(exp_all)), ("inom tre månader", sum(1 for a in exp_all if a["end"] <= days_ahead(91))))
body += """
<p>Ett avtal som går ut ska oftast upphandlas igen. Annonsen kommer ofta flera månader innan, och då är det sent att börja lära känna köparen. Den här listan bygger på avtalstiden i tilldelningsmeddelanden i TED sedan hösten 2023, så du kan se i förväg vilka kontrakt som snart är öppna för konkurrens och vem som har dem i dag.</p>
<p>Två förbehåll. Slutdatumet är avtalets ursprungliga period, och många avtal kan förlängas. Och långt ifrån alla tilldelningar anger avtalstid, så listan är inte komplett. Se den som en signal att höra av dig till köparen eller hålla utkik efter annonsen, inte som ett facit.</p>"""
bc = collections.Counter(a["cpv"] for a in exp_all if a.get("cpv"))
body += "\n<h2>Per bransch</h2>\n<ul class=\"cols\">" + "".join(f'<li><a href="{href("bransch", k)}#avtal">{E(CPV[k])}</a> ({c})</li>' for k, c in bc.most_common()) + "</ul>"
months = collections.OrderedDict()
for a in exp_all:
    months.setdefault(a["end"][:7], []).append(a)
for m, xs in months.items():
    y, mm = m.split("-")
    body += f"\n<h2>{MONTHS_LONG[int(mm) - 1].capitalize()} {y} ({len(xs)})</h2>\n" + expiring_rows(xs, show_city=True, limit=50, more=False)
page("avtal-som-loper-ut/index.html", "Avtal som löper ut: offentliga upphandlingar på väg | vembudar.se",
     "Offentliga avtal i Sverige som går ut det närmaste året, med köpare, nuvarande leverantör och värde. Förbered anbudet innan upphandlingen annonseras.",
     "Avtal som löper ut", [HOME], body, today)

# ---------------------------------------------------------------- RSS
def rss(path, title, link_path, items):
    def item(x):
        u = SITE + (href("upphandling", pkey(x)) or "/")
        d = datetime.datetime.fromisoformat(x["pd"] + "T06:00:00+00:00").strftime("%a, %d %b %Y %H:%M:%S +0000")
        desc = " · ".join(b for b in [x.get("buyer"), x.get("city"), f"Sista svarsdag {sv_date(x['dl'])}" if x.get("dl") else "", x.get("v")] if b)
        return f"<item><title>{E(x['t'])}</title><link>{u}</link><guid isPermaLink=\"false\">ted-{x['nd']}</guid><pubDate>{d}</pubDate><description>{E(desc)}</description></item>"
    write(path, f'<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel><title>{E(title)}</title><link>{SITE}{link_path}</link>'
                f"<description>Nya offentliga upphandlingar från TED, via vembudar.se</description><language>sv</language>\n"
                + "\n".join(item(x) for x in items) + "\n</channel></rss>\n")

fresh = sorted([x for x in notices if (x.get("pd") or "") >= days_ago(30)], key=lambda x: (x["pd"], x["nd"]), reverse=True)
rss("rss/alla.xml", "Nya upphandlingar i Sverige | vembudar.se", "/upphandlingar/", fresh[:100])
fresh_by = {"ort": collections.defaultdict(list), "bransch": collections.defaultdict(list), "myndighet": collections.defaultdict(list)}
for x in fresh:
    fresh_by["ort"][low(x, "city")].append(x)
    fresh_by["bransch"][x.get("cpv")].append(x)
    fresh_by["myndighet"][low(x, "buyer")].append(x)
for kind in fresh_by:
    for key, e in reg[kind].items():
        rss(f"rss/{kind}/{e['slug']}.xml", f"Upphandlingar {e['name'] if kind != 'bransch' else CPV[key].lower()} | vembudar.se",
            f"/{FOLDER[kind]}/{e['slug']}.html", fresh_by[kind].get(key, [])[:50])

# ---------------------------------------------------------------- data till bevakningen och startsidan
nya = [{"nd": x["nd"], "t": x["t"], "b": x.get("buyer"), "c": x.get("city"), "cpv": x.get("cpv"), "dl": x.get("dl"),
        "v": x.get("v"), "seen": x["seen"], "u": href("upphandling", pkey(x))}
       for x in notices if (x.get("seen") or "") >= days_ago(7)]
with open(P("data", "nya.json"), "w", encoding="utf-8") as f:
    json.dump({"generated": today, "notices": nya}, f, ensure_ascii=False, separators=(",", ":"))
# Väljarna i bevakningsrutan (assets/watch.js)
with open(P("data", "watch-options.json"), "w", encoding="utf-8") as f:
    json.dump({"orter": sorted(([k, e["name"]] for k, e in reg["ort"].items()), key=lambda x: x[1].lower()),
               "branscher": sorted(([k, v] for k, v in CPV.items()), key=lambda x: x[1].lower())},
              f, ensure_ascii=False, separators=(",", ":"))

for n in TED["notices"]:
    r = hist.get(n.get("ND"))
    if r:
        h = href("upphandling", pkey(r))
        if h:
            n["vb"] = h
with open(P("data", "ted.json"), "w", encoding="utf-8") as f:
    json.dump(TED, f, ensure_ascii=False, separators=(",", ":"))

with open(P("data", "places.json"), "w", encoding="utf-8") as f:
    json.dump({"orter": sorted(e["name"] for e in reg["ort"].values()), "cpv": CPV}, f, ensure_ascii=False, separators=(",", ":"))

with open(P("sitemap-data.xml"), "w", encoding="utf-8") as f:
    f.write('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n')
    for u, m in SITEMAP:
        f.write(f"  <url><loc>{u}</loc><lastmod>{m}</lastmod></url>\n")
    f.write("</urlset>\n")

with open(P("data", "pages.json"), "w", encoding="utf-8") as f:
    json.dump(reg, f, ensure_ascii=False, indent=0, sort_keys=True)

idx_path = P("index.html")
idx = open(idx_path, encoding="utf-8").read()
top_cities = [k for k, _ in city_open.most_common(14) if k in reg["ort"]]
top_cpv = [k for k, _ in cpv_open.most_common(10)]
browse = (
    '<!-- BROWSE:START (genereras av scripts/build_pages.py) -->\n'
    '    <section class="browse" aria-label="Bläddra bland upphandlingar">\n'
    '      <h2>Bläddra</h2>\n'
    '      <p><a href="/vem-vann/">Vem vann? Senaste tilldelningarna</a> · <a href="/avtal-som-loper-ut/">Avtal som löper ut</a> · <a href="/upphandlingar/">Alla orter och branscher</a> · <a href="/myndighet/">Upphandlande organisationer A–Ö</a></p>\n'
    '      <p><strong>Orter:</strong> ' + " · ".join(link("ort", k) for k in top_cities) + '</p>\n'
    '      <p><strong>Branscher:</strong> ' + " · ".join(link("bransch", k) for k in top_cpv) + '</p>\n'
    '    </section>\n'
    '    <!-- BROWSE:END -->'
)
if "<!-- BROWSE:START" in idx:
    new = re.sub(r"<!-- BROWSE:START.*?<!-- BROWSE:END -->", lambda m: browse, idx, flags=re.S)
    if new != idx:
        open(idx_path, "w", encoding="utf-8").write(new)

print(f"Historik {len(hist)} annonser. Byggde {len(SITEMAP)} sidor: {len(reg['upphandling'])} upphandlingar, {len(reg['ort'])} orter, "
      f"{len(reg['bransch'])} branscher, {len(reg['myndighet'])} köpare, {len(reg['leverantor'])} leverantörer. "
      f"Öppna {len(open_cn)}, avtal som går ut {len(exp_all)}, nya för bevakning {len(nya)}.")
