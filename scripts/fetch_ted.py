#!/usr/bin/env python3
import json, os, time
import requests

URL = "https://api.ted.europa.eu/v3/notices/search"

# Hela Sverige sedan 2026-12-20 (tidigare bara tio städer).
QUERY = 'buyer-country="SWE" AND PD>=today(-90)'

BODY = {
    "query": QUERY,
    "fields": [
    "ND","TI","PD","links","buyer-city",
    "total-value","total-value-cur",
    "result-value-notice","result-value-cur-notice",
    "estimated-value-glo","estimated-value-cur-glo",

    # --- DEADLINE-fält som faktiskt stöds (på lot-nivå) ---
    "deadline-receipt-tender-date-lot",
    "deadline-receipt-tender-time-lot",
    "deadline-date-lot",
        "organisation-name-buyer",
    "deadline-time-lot",
        "classification-cpv",
"main-classification-lot",
    "deadline-receipt-answers-date-lot",
    "deadline-receipt-answers-time-lot",
    "deadline-receipt-request-date-lot",
    "deadline-receipt-request-time-lot",
        "document-url-lot",
"submission-url-lot",
        # Typ av annons och tilldelning (vem vann). Organisationsnummer för leverantörer hämtas
        # med flit inte: för enskilda firmor är det ett personnummer.
        "notice-type", "winner-name", "winner-decision-date", "organisation-city-tenderer",
        "tender-value", "tender-value-cur",
        # Kopplar ihop annons och tilldelning, och avtalstid för "Avtal som löper ut".
        "procedure-identifier", "contract-duration-end-date-lot", "contract-duration-start-date-lot",
        "renewal-maximum-lot", "framework-agreement-lot", "contract-conclusion-date"
],
    "limit": 250,
    "page": 1,
    "scope": "ALL",
    "checkQuerySyntax": False,
    "paginationMode": "PAGE_NUMBER"
}
HEADERS = {"Accept": "application/json", "Content-Type": "application/json"}

def fetch_page(page: int, query: str = None):
    body = dict(BODY); body["page"] = page
    if query:
        body["query"] = query
    # Hela Sverige är ~27 sidor; TED svarar 429 om de hämtas för tätt. Vänta och försök igen.
    for attempt in range(6):
        r = requests.post(URL, headers=HEADERS, json=body, timeout=60)
        if r.status_code not in (429, 502, 503):
            break
        wait = int(r.headers.get("Retry-After") or 0) or 10 * (attempt + 1)
        print(f"Status {r.status_code} on page {page}, waiting {wait}s")
        time.sleep(wait)
    if not r.ok:
        print("Status:", r.status_code)
        print("Response text:", r.text)
    r.raise_for_status()
    return r.json()

def slim(n):
    """Behåll bara det sajten använder: titel på svenska/engelska, svenska länkar."""
    ti = n.get("TI") or {}
    n["TI"] = {k: v for k, v in ti.items() if k in ("swe", "eng")} or ti
    links = n.get("links") or {}
    keep = {}
    for kind in ("pdf", "htmlDirect", "html"):
        d = links.get(kind) or {}
        v = d.get("SWE") or d.get("ENG")
        if v:
            keep[kind] = {"SWE" if d.get("SWE") else "ENG": v}
    n["links"] = keep
    for k in list(n):
        v = n[k]
        if isinstance(v, dict) and k != "links" and len(v) > 1 and "swe" in v:
            n[k] = {"swe": v["swe"]}
    return n


def is_award(n):
    t = n.get("notice-type") or ""
    t = t[0] if isinstance(t, list) else t
    return t.startswith("can-") or t.startswith("veat")


def write(path, notices):
    out = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "query": QUERY,
        "count": len(notices),
        "notices": notices
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print(f"OK: saved {len(notices)} notices to {path}")


def fetch_all(query=None):
    out, page = [], 1
    while True:
        data = fetch_page(page, query)
        notices = data.get("notices") or []
        out.extend(slim(n) for n in notices)
        if len(notices) < BODY["limit"]:
            return out
        page += 1
        time.sleep(2)


def main():
    os.makedirs("data", exist_ok=True)
    all_notices = []
    page = 1
    while True:
        data = fetch_page(page)
        notices = data.get("notices") or []
        all_notices.extend(slim(n) for n in notices)
        if len(notices) < BODY["limit"]:
            break
        page += 1
        time.sleep(2)

    # Listan på startsidan är annonser man kan svara på; tilldelningar (vem vann) går till egen fil.
    write("data/ted.json", [n for n in all_notices if not is_award(n)])
    write("data/awards.json", [n for n in all_notices if is_award(n)])

if __name__ == "__main__":
    main()
