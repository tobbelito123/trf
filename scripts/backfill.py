#!/usr/bin/env python3
"""Engångshämtning av historik från TED till data/backfill/*.json, som build_pages.py lägger in i
data/history.json. Tilldelningar från eForms-starten (hösten 2023) behövs för "Avtal som löper ut";
annonser ett år bakåt ger sidor för upphandlingar som redan stängt.

  python scripts/backfill.py            # tilldelningar från 2023-10 och annonser senaste året
Kör sedan build_pages.py och ta bort data/backfill/ när historiken är inlagd.
"""
import json, os, sys, datetime, time
sys.path.insert(0, os.path.dirname(__file__))
import fetch_ted as ft

os.makedirs("data/backfill", exist_ok=True)
AWARD_TYPES = "notice-type IN (can-standard can-social veat can-desg can-modif)"

def month_windows(start, end):
    d = start
    while d < end:
        n = (d.replace(day=1) + datetime.timedelta(days=32)).replace(day=1)
        yield d, min(n, end)
        d = n

today = datetime.date.today()
jobs = [("awards", datetime.date(2023, 10, 1), AWARD_TYPES),
        ("notices", today - datetime.timedelta(days=365), "NOT (" + AWARD_TYPES + ")")]
for kind, start, extra in jobs:
    for a, b in month_windows(start, today):
        path = f"data/backfill/{kind}-{a:%Y-%m}.json"
        if os.path.exists(path):
            continue
        q = f'buyer-country="SWE" AND PD>={a:%Y%m%d} AND PD<{b:%Y%m%d} AND {extra}'
        notices = ft.fetch_all(q)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"notices": notices}, f, ensure_ascii=False, separators=(",", ":"))
        print(path, len(notices), flush=True)
        time.sleep(2)
