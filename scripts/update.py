#!/usr/bin/env python3
"""Pobiera nadchodzące wydarzenia we Wrocławiu i przypisuje je do dzielnic.

Źródła (bez płatnego API, tylko biblioteka standardowa Pythona 3):
  - PIK Wrocław – kalendarz kulturalny (REST + adresy z JSON-LD)
  - publiczne strony Songkick (JSON-LD MusicEvent) dla metra Wrocław
  - publiczne listy koncertów KupBilecik (JSON-LD MusicEvent)
  - e-teatr.pl – repertuar teatrów w woj. dolnośląskim, tylko Wrocław
  - repertuar Narodowego Forum Muzyki
  - repertuar Opery Wrocławskiej

Użycie (z katalogu repozytorium):

    python3 scripts/update.py

Zapisuje data/events.json, data/events.csv, data/venues.json i data/geocode.json.
Jeśli któreś źródło nie odpowie, zostają jego poprzednie (przyszłe) wydarzenia.
"""
from __future__ import annotations

import csv
import html
import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
JSON_PATH = DATA_DIR / "events.json"
CSV_PATH = DATA_DIR / "events.csv"
VENUES_PATH = DATA_DIR / "venues.json"
GEOCODE_PATH = DATA_DIR / "geocode.json"

TZ = ZoneInfo("Europe/Warsaw")
HORIZON_DAYS = 56
REQUEST_DELAY_SEC = 0.8
REQUEST_RETRIES = 2
NOMINATIM_DELAY_SEC = 1.05
KUPBILECIK_MAX_PAGES = 40
SONGKICK_METRO_ID = 53772
SONGKICK_METRO_SLUG = "poland-wroclaw"
KUPBILECIK_CITY_ID = 78
ETEATR_PROVINCE_ID = 9
ETEATR_PROVINCE_NAME = "Dolnośląskie"

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
NOMINATIM_UA = (
    "wydarzenia-wroclaw/1.0 "
    "(https://github.com/Woland-IT/wydarzenia-wroclaw; "
    "public GitHub Pages calendar)"
)

MONTH_SLUG = {
    1: "january", 2: "february", 3: "march", 4: "april",
    5: "may", 6: "june", 7: "july", 8: "august",
    9: "september", 10: "october", 11: "november", 12: "december",
}

DISTRICTS: list[dict[str, str]] = [
    {"id": "stare-miasto", "name": "Stare Miasto"},
    {"id": "srodmiescie", "name": "Śródmieście"},
    {"id": "krzyki", "name": "Krzyki"},
    {"id": "fabryczna", "name": "Fabryczna"},
    {"id": "psie-pole", "name": "Psie Pole"},
]
DISTRICT_IDS = {d["id"] for d in DISTRICTS}
DISTRICT_BY_ID = {d["id"]: d for d in DISTRICTS}
NIEUSTALONA = "nieustalona"

CATEGORIES: list[dict[str, str]] = [
    {"id": "koncert", "name": "Muzyka"},
    {"id": "teatr", "name": "Teatr"},
    {"id": "wystawa", "name": "Wystawy"},
    {"id": "festiwal", "name": "Festiwale"},
    {"id": "targi", "name": "Targi i jarmarki"},
    {"id": "sport", "name": "Sport i plener"},
    {"id": "spotkania", "name": "Spotkania i warsztaty"},
    {"id": "kino", "name": "Kino"},
    {"id": "inne", "name": "Inne"},
]

# Osiedle -> (oficjalna nazwa, id dzielnicy). 48 osiedli i 5 dawnych dzielnic.
OSIEDLE_MAP: list[tuple[str, str, str]] = [
    ("stare miasto", "Stare Miasto", "stare-miasto"),
    ("przedmiescie swidnickie", "Przedmieście Świdnickie", "stare-miasto"),
    ("szczepin", "Szczepin", "stare-miasto"),
    ("rynek", "Stare Miasto", "stare-miasto"),
    ("ostrow tumski", "Stare Miasto", "stare-miasto"),
    ("wyspa piaskowa", "Stare Miasto", "stare-miasto"),
    ("wyspa slodowa", "Stare Miasto", "stare-miasto"),
    ("biskupin sepolno dabie bartoszowice", "Biskupin-Sępolno-Dąbie-Bartoszowice", "srodmiescie"),
    ("biskupin", "Biskupin-Sępolno-Dąbie-Bartoszowice", "srodmiescie"),
    ("sepolno", "Biskupin-Sępolno-Dąbie-Bartoszowice", "srodmiescie"),
    ("dabie", "Biskupin-Sępolno-Dąbie-Bartoszowice", "srodmiescie"),
    ("bartoszowice", "Biskupin-Sępolno-Dąbie-Bartoszowice", "srodmiescie"),
    ("nadodrze", "Nadodrze", "srodmiescie"),
    ("olbin", "Ołbin", "srodmiescie"),
    ("plac grunwaldzki", "Plac Grunwaldzki", "srodmiescie"),
    ("zacisze zalesie szczytniki", "Zacisze-Zalesie-Szczytniki", "srodmiescie"),
    ("zacisze", "Zacisze-Zalesie-Szczytniki", "srodmiescie"),
    ("zalesie", "Zacisze-Zalesie-Szczytniki", "srodmiescie"),
    ("szczytniki", "Zacisze-Zalesie-Szczytniki", "srodmiescie"),
    ("bienkowice", "Bieńkowice", "krzyki"),
    ("borek", "Borek", "krzyki"),
    ("brochow", "Brochów", "krzyki"),
    ("gaj", "Gaj", "krzyki"),
    ("huby", "Huby", "krzyki"),
    ("glinianki", "Huby", "krzyki"),
    ("jagodno", "Jagodno", "krzyki"),
    ("klecina", "Klecina", "krzyki"),
    ("krzyki partynice", "Krzyki-Partynice", "krzyki"),
    ("partynice", "Krzyki-Partynice", "krzyki"),
    ("krzyki", "Krzyki-Partynice", "krzyki"),
    ("ksieze", "Księże", "krzyki"),
    ("ksieze male", "Księże", "krzyki"),
    ("ksieze wielkie", "Księże", "krzyki"),
    ("swiatniki", "Księże", "krzyki"),
    ("opatowice", "Księże", "krzyki"),
    ("bierdzany", "Księże", "krzyki"),
    ("oltaszyn", "Ołtaszyn", "krzyki"),
    ("powstancow slaskich", "Powstańców Śląskich", "krzyki"),
    ("poludnie", "Powstańców Śląskich", "krzyki"),
    ("dworek", "Powstańców Śląskich", "krzyki"),
    ("przedmiescie olawskie", "Przedmieście Oławskie", "krzyki"),
    ("tarnogaj", "Tarnogaj", "krzyki"),
    ("wojszyce", "Wojszyce", "krzyki"),
    ("gajowice", "Gajowice", "fabryczna"),
    ("gadow popowice poludniowe", "Gądów-Popowice Południowe", "fabryczna"),
    ("gadow maly", "Gądów-Popowice Południowe", "fabryczna"),
    ("gadow", "Gądów-Popowice Południowe", "fabryczna"),
    ("popowice poludniowe", "Gądów-Popowice Południowe", "fabryczna"),
    ("grabiszyn grabiszynek", "Grabiszyn-Grabiszynek", "fabryczna"),
    ("grabiszyn", "Grabiszyn-Grabiszynek", "fabryczna"),
    ("grabiszynek", "Grabiszyn-Grabiszynek", "fabryczna"),
    ("jerzmanowo jarnoltow strachowice osiniec", "Jerzmanowo-Jarnołtów-Strachowice-Osiniec", "fabryczna"),
    ("jerzmanowo", "Jerzmanowo-Jarnołtów-Strachowice-Osiniec", "fabryczna"),
    ("jarnoltow", "Jerzmanowo-Jarnołtów-Strachowice-Osiniec", "fabryczna"),
    ("strachowice", "Jerzmanowo-Jarnołtów-Strachowice-Osiniec", "fabryczna"),
    ("osiniec", "Jerzmanowo-Jarnołtów-Strachowice-Osiniec", "fabryczna"),
    ("kuzniki", "Kuźniki", "fabryczna"),
    ("lesnica", "Leśnica", "fabryczna"),
    ("stablowice", "Leśnica", "fabryczna"),
    ("zlotniki", "Leśnica", "fabryczna"),
    ("maslice", "Maślice", "fabryczna"),
    ("muchobor maly", "Muchobór Mały", "fabryczna"),
    ("muchobor wielki", "Muchobór Wielki", "fabryczna"),
    ("muchobor", "Muchobór Wielki", "fabryczna"),
    ("nowy dwor", "Nowy Dwór", "fabryczna"),
    ("oporow", "Oporów", "fabryczna"),
    ("pilczyce kozanow popowice polnocne", "Pilczyce-Kozanów-Popowice Północne", "fabryczna"),
    ("pilczyce", "Pilczyce-Kozanów-Popowice Północne", "fabryczna"),
    ("kozanow", "Pilczyce-Kozanów-Popowice Północne", "fabryczna"),
    ("popowice polnocne", "Pilczyce-Kozanów-Popowice Północne", "fabryczna"),
    ("popowice", "Gądów-Popowice Południowe", "fabryczna"),
    ("pracze odrzanskie", "Pracze Odrzańskie", "fabryczna"),
    ("zerniki", "Żerniki", "fabryczna"),
    ("karlowice rozanka", "Karłowice-Różanka", "psie-pole"),
    ("karlowice", "Karłowice-Różanka", "psie-pole"),
    ("rozanka", "Karłowice-Różanka", "psie-pole"),
    ("kleczkow", "Kleczków", "psie-pole"),
    ("kowale", "Kowale", "psie-pole"),
    ("lipa piotrowska", "Lipa Piotrowska", "psie-pole"),
    ("osobowice redzin", "Osobowice-Rędzin", "psie-pole"),
    ("osobowice", "Osobowice-Rędzin", "psie-pole"),
    ("redzin", "Osobowice-Rędzin", "psie-pole"),
    ("pawlowice", "Pawłowice", "psie-pole"),
    ("polanowice poswietne ligota", "Polanowice-Poświętne-Ligota", "psie-pole"),
    ("polanowice", "Polanowice-Poświętne-Ligota", "psie-pole"),
    ("poswietne", "Polanowice-Poświętne-Ligota", "psie-pole"),
    ("ligota", "Polanowice-Poświętne-Ligota", "psie-pole"),
    ("psie pole zawidawie", "Psie Pole-Zawidawie", "psie-pole"),
    ("zawidawie", "Psie Pole-Zawidawie", "psie-pole"),
    ("zakrzow", "Psie Pole-Zawidawie", "psie-pole"),
    ("zgorzelisko", "Psie Pole-Zawidawie", "psie-pole"),
    ("klokoczyce", "Psie Pole-Zawidawie", "psie-pole"),
    ("psie pole", "Psie Pole-Zawidawie", "psie-pole"),
    ("soltysowice", "Sołtysowice", "psie-pole"),
    ("strachocin swojczyce wojnow", "Swojczyce-Strachocin-Wojnów", "psie-pole"),
    ("swojczyce strachocin wojnow", "Swojczyce-Strachocin-Wojnów", "psie-pole"),
    ("swojczyce", "Swojczyce-Strachocin-Wojnów", "psie-pole"),
    ("strachocin", "Swojczyce-Strachocin-Wojnów", "psie-pole"),
    ("wojnow", "Swojczyce-Strachocin-Wojnów", "psie-pole"),
    ("swiniary", "Świniary", "psie-pole"),
    ("widawa", "Widawa", "psie-pole"),
]
OSIEDLE_MAP.sort(key=lambda row: len(row[0]), reverse=True)

DISTRICT_ALIASES: dict[str, str] = {
    "stare miasto": "stare-miasto",
    "srodmiescie": "srodmiescie",
    "śródmieście": "srodmiescie",
    "krzyki": "krzyki",
    "fabryczna": "fabryczna",
    "psie pole": "psie-pole",
}
for _alias, _name, _did in OSIEDLE_MAP:
    DISTRICT_ALIASES.setdefault(_alias, _did)

# Ręczne przypisania częstych sal (dzielnica, osiedle).
KNOWN_VENUES: dict[str, tuple[str, str]] = {
    "narodowe forum muzyki": ("stare-miasto", "Przedmieście Świdnickie"),
    "nfm": ("stare-miasto", "Przedmieście Świdnickie"),
    "nfm wroclaw": ("stare-miasto", "Przedmieście Świdnickie"),
    "opera wroclawska": ("stare-miasto", "Przedmieście Świdnickie"),
    "teatr muzyczny capitol": ("stare-miasto", "Przedmieście Świdnickie"),
    "capitol": ("stare-miasto", "Przedmieście Świdnickie"),
    "teatr polski": ("stare-miasto", "Przedmieście Świdnickie"),
    "teatr polski we wroclawiu": ("stare-miasto", "Przedmieście Świdnickie"),
    "teatr polski scena na swiebodzkim": ("stare-miasto", "Szczepin"),
    "scena na swiebodzkim": ("stare-miasto", "Szczepin"),
    "wroclawski teatr wspolczesny": ("stare-miasto", "Stare Miasto"),
    "impart": ("stare-miasto", "Szczepin"),
    "impart centrum": ("stare-miasto", "Szczepin"),
    "impart centrum wroclaw": ("stare-miasto", "Szczepin"),
    "stary ratusz": ("stare-miasto", "Stare Miasto"),
    "rynek we wroclawiu": ("stare-miasto", "Stare Miasto"),
    "rynek wroclaw": ("stare-miasto", "Stare Miasto"),
    "synagoga pod bialym bocianem": ("stare-miasto", "Stare Miasto"),
    "mww muzeum wspolczesne wroclaw": ("stare-miasto", "Szczepin"),
    "muzeum wspolczesne wroclaw": ("stare-miasto", "Szczepin"),
    "centrum historii zajezdnia": ("fabryczna", "Grabiszyn-Grabiszynek"),
    "zajezdnia": ("fabryczna", "Grabiszyn-Grabiszynek"),
    "firlej": ("fabryczna", "Grabiszyn-Grabiszynek"),
    "klub firlej": ("fabryczna", "Grabiszyn-Grabiszynek"),
    "stadion wroclaw": ("fabryczna", "Pilczyce-Kozanów-Popowice Północne"),
    "tarczyński arena": ("fabryczna", "Pilczyce-Kozanów-Popowice Północne"),
    "tarczyński arena wroclaw": ("fabryczna", "Pilczyce-Kozanów-Popowice Północne"),
    "hala orbita": ("fabryczna", "Pilczyce-Kozanów-Popowice Północne"),
    "orbita": ("fabryczna", "Pilczyce-Kozanów-Popowice Północne"),
    "hala stulecia": ("srodmiescie", "Zacisze-Zalesie-Szczytniki"),
    "hala stulecia wroclaw": ("srodmiescie", "Zacisze-Zalesie-Szczytniki"),
    "centennial hall": ("srodmiescie", "Zacisze-Zalesie-Szczytniki"),
    "pawilon czterech kopul": ("srodmiescie", "Zacisze-Zalesie-Szczytniki"),
    "wroclawskie zoo": ("srodmiescie", "Biskupin-Sępolno-Dąbie-Bartoszowice"),
    "zoo wroclaw": ("srodmiescie", "Biskupin-Sępolno-Dąbie-Bartoszowice"),
    "afrykarium": ("srodmiescie", "Biskupin-Sępolno-Dąbie-Bartoszowice"),
    "panorama raclawicka": ("stare-miasto", "Stare Miasto"),
    "muzeum narodowe we wroclawiu": ("krzyki", "Przedmieście Oławskie"),
    "muzeum narodowe": ("krzyki", "Przedmieście Oławskie"),
    "arsenal": ("stare-miasto", "Stare Miasto"),
    "muzeum architektury": ("stare-miasto", "Stare Miasto"),
    "palac krolewski": ("stare-miasto", "Stare Miasto"),
    "hydropolis": ("krzyki", "Przedmieście Oławskie"),
    "sky tower": ("krzyki", "Powstańców Śląskich"),
    "tor wyscigow konnych partynice": ("krzyki", "Krzyki-Partynice"),
    "wroclawski tor wyscigow konnych partynice": ("krzyki", "Krzyki-Partynice"),
    "partynice": ("krzyki", "Krzyki-Partynice"),
    "ck agora": ("psie-pole", "Karłowice-Różanka"),
    "centrum kultury agora": ("psie-pole", "Karłowice-Różanka"),
    "marina kleczkow": ("psie-pole", "Kleczków"),
    "sala koncertowa radia wroclaw": ("krzyki", "Borek"),
    "radio wroclaw": ("krzyki", "Borek"),
    "wroclawskie centrum kongresowe": ("srodmiescie", "Zacisze-Zalesie-Szczytniki"),
    "wroclawski teatr pantomimy": ("srodmiescie", "Nadodrze"),
    "wroclawski teatr pantomimy im henryka tomaszewskiego": ("srodmiescie", "Nadodrze"),
    "cal szczepin": ("stare-miasto", "Szczepin"),
    "browar mieszczanski": ("srodmiescie", "Nadodrze"),
    "plac nowy targ": ("stare-miasto", "Stare Miasto"),
    "akademia sztuk teatralnych im stanislawa wyspianskiego w krakowie filia we wroclawiu": ("stare-miasto", "Szczepin"),
    "filia we wroclawiu": ("stare-miasto", "Szczepin"),
    "piekarnia centrum sztuk performatywnych instytutu grotowskiego": ("stare-miasto", "Stare Miasto"),
    "piekarnia instytutu grotowskiego": ("stare-miasto", "Stare Miasto"),
    "instytut im jerzego grotowskiego": ("stare-miasto", "Stare Miasto"),
    "dawna pralnia": ("krzyki", "Przedmieście Oławskie"),
    "teatr dialogu": ("krzyki", "Przedmieście Oławskie"),
}


CSV_FIELDS = [
    "date", "date_to", "time", "title", "category", "venue", "address", "osiedle",
    "district", "url", "source", "free", "kids", "festival",
]

_last_request_at = 0.0
_last_nominatim_at = 0.0


def log(*args: Any) -> None:
    print(*args, file=sys.stderr, flush=True)


def fold(value: str) -> str:
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower().replace("ł", "l")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


KNOWN_VENUES_FOLD = {fold(key): value for key, value in KNOWN_VENUES.items()}


def today() -> date:
    return datetime.now(TZ).date()


def add_months(year: int, month: int, delta: int) -> tuple[int, int]:
    total = year * 12 + (month - 1) + delta
    return total // 12, total % 12 + 1


def months_to_fetch(start: date, end: date) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        out.append((y, m))
        y, m = add_months(y, m, 1)
    return out


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log(f"Ostrzeżenie: nie udało się odczytać {path} ({exc})")
        return default


def fetch_url(
    url: str,
    timeout: int = 40,
    headers: dict[str, str] | None = None,
    data: dict[str, Any] | bytes | None = None,
) -> str:
    global _last_request_at
    last_error: Exception | None = None
    req_headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "pl-PL,pl;q=0.9,en;q=0.8",
    }
    if headers:
        req_headers.update(headers)
    body: bytes | None
    if isinstance(data, dict):
        body = urllib.parse.urlencode(data).encode()
    else:
        body = data
    for attempt in range(1, REQUEST_RETRIES + 1):
        wait = REQUEST_DELAY_SEC - (time.monotonic() - _last_request_at)
        if wait > 0:
            time.sleep(wait)
        req = urllib.request.Request(url, data=body, headers=req_headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                _last_request_at = time.monotonic()
                raw = resp.read()
                charset = resp.headers.get_content_charset() or "utf-8"
                return raw.decode(charset, errors="replace")
        except (urllib.error.URLError, TimeoutError, OSError, urllib.error.HTTPError) as exc:
            _last_request_at = time.monotonic()
            last_error = exc
            log(f"Ostrzeżenie: {url} próba {attempt}/{REQUEST_RETRIES} nieudana ({exc})")
            if attempt < REQUEST_RETRIES:
                time.sleep(1.5 * attempt)
    assert last_error is not None
    raise last_error


def fetch_json(url: str, timeout: int = 40) -> Any:
    raw = fetch_url(
        url,
        timeout=timeout,
        headers={"Accept": "application/json, text/plain;q=0.8"},
    )
    return json.loads(raw)

def lookup_osiedle(value: str | None) -> tuple[str | None, str | None]:
    if not value:
        return None, None
    key = fold(value)
    if not key:
        return None, None
    for alias, name, district_id in OSIEDLE_MAP:
        if key == alias:
            return name, district_id
    tokens = f" {key} "
    for alias, name, district_id in OSIEDLE_MAP:
        if f" {alias} " in tokens:
            return name, district_id
    return None, None


def normalize_district(value: str | None) -> str | None:
    if not value:
        return None
    key = re.sub(r"\s+", " ", value).strip().lower()
    key = re.sub(r"^dzielnica\s+", "", key)
    if key in DISTRICT_ALIASES:
        return DISTRICT_ALIASES[key]
    folded = fold(key)
    if folded in DISTRICT_ALIASES:
        return DISTRICT_ALIASES[folded]
    _osiedle, district = lookup_osiedle(value)
    return district


def empty_store() -> dict[str, Any]:
    return {"venues": {}, "addresses": {}, "postcodes": {}, "eteatr": {}}


def load_store() -> dict[str, Any]:
    store = load_json(VENUES_PATH, empty_store())
    if not isinstance(store, dict):
        return empty_store()
    for key in ("venues", "addresses", "postcodes", "eteatr"):
        store.setdefault(key, {})
    return store


def remember(store: dict[str, Any], kind: str, key: str, district: str, **extra: Any) -> None:
    if not key or district not in DISTRICT_IDS:
        return
    entry = {"district": district}
    entry.update({k: v for k, v in extra.items() if v})
    store[kind][key] = entry


def remember_venue(store: dict[str, Any], name: str, district: str, address: str = "", osiedle: str = "") -> None:
    key = fold(name)
    if len(key) < 3:
        return
    remember(store, "venues", key, district, name=name, address=address, osiedle=osiedle)
    short = re.sub(r"^(klub|hala|teatr|centrum|dom kultury|ck|osir|osrodek|opera)\s+", "", key)
    if short != key and len(short) >= 3:
        store["venues"].setdefault(short, {"district": district, "name": name, "osiedle": osiedle})


def remember_address(store: dict[str, Any], address: str, district: str, postcode: str = "", osiedle: str = "") -> None:
    key = fold(re.sub(r"\b\d{2}\s*[-–]\s*\d{3}\b", "", address or ""))
    key = re.sub(r"\b(wroclaw|breslau|poland|polska)\b", "", key).strip()
    if len(key) < 5:
        return
    remember(store, "addresses", key, district, address=address, postcode=postcode, osiedle=osiedle)
    if postcode:
        remember(store, "postcodes", postcode, district, osiedle=osiedle)


def extract_postcode(text: str) -> str:
    m = re.search(r"\b(\d{2})\s*[-–]\s*(\d{3})\b", text or "")
    return f"{m.group(1)}-{m.group(2)}" if m else ""


def known_venue_match(venue: str) -> tuple[str, str] | None:
    venue_key = fold(venue)
    if venue_key in KNOWN_VENUES_FOLD:
        return KNOWN_VENUES_FOLD[venue_key]
    for key, value in KNOWN_VENUES_FOLD.items():
        if len(key) >= 5 and (key in venue_key or (len(venue_key) >= 8 and venue_key in key)):
            return value
    return None


def district_from_store(store: dict[str, Any], venue: str, address: str) -> tuple[str | None, str]:
    venue_key = fold(venue)
    if venue_key in store["venues"]:
        entry = store["venues"][venue_key]
        d = entry.get("district")
        if d in DISTRICT_IDS:
            return d, entry.get("osiedle") or ""
    known = known_venue_match(venue)
    if known:
        return known
    for key, entry in store["venues"].items():
        if len(key) >= 10 and key in venue_key:
            d = entry.get("district")
            if d in DISTRICT_IDS:
                return d, entry.get("osiedle") or ""
    addr_key = fold(re.sub(r"\b\d{2}\s*[-–]\s*\d{3}\b", "", address or ""))
    addr_key = re.sub(r"\b(wroclaw|breslau|poland|polska)\b", "", addr_key).strip()
    if addr_key in store["addresses"]:
        entry = store["addresses"][addr_key]
        d = entry.get("district")
        if d in DISTRICT_IDS:
            return d, entry.get("osiedle") or ""
    postcode = extract_postcode(address)
    if postcode and postcode in store["postcodes"]:
        entry = store["postcodes"][postcode]
        d = entry.get("district")
        if d in DISTRICT_IDS:
            return d, entry.get("osiedle") or ""
    blob = f"{venue} {address}"
    osiedle, district = lookup_osiedle(blob)
    if district:
        return district, osiedle or ""
    for alias, district_id in DISTRICT_ALIASES.items():
        if re.search(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", blob, flags=re.I):
            if alias in {"krzyki", "gaj", "ligota", "rynek", "poludnie", "dworek"}:
                continue
            osiedle_name, _mapped = lookup_osiedle(alias)
            return district_id, osiedle_name or ""
    return None, ""


def nominatim_place(query: str, cache: dict[str, Any]) -> tuple[str | None, str]:
    global _last_nominatim_at
    key = fold(query)
    if not key or len(key) < 8:
        return None, ""
    cached = cache.get(key)
    if isinstance(cached, dict) and cached.get("district") in DISTRICT_IDS:
        return cached["district"], cached.get("osiedle") or ""
    if isinstance(cached, dict) and cached.get("display"):
        return None, ""
    wait = NOMINATIM_DELAY_SEC - (time.monotonic() - _last_nominatim_at)
    if wait > 0:
        time.sleep(wait)
    params = {
        "q": query,
        "format": "jsonv2",
        "addressdetails": "1",
        "countrycodes": "pl",
        "limit": "1",
    }
    url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": NOMINATIM_UA, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            _last_nominatim_at = time.monotonic()
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception as exc:  # noqa: BLE001
        _last_nominatim_at = time.monotonic()
        log(f"Nominatim: błąd dla {query!r} ({exc})")
        cache[key] = {"district": None, "error": str(exc), "fetched_at": today().isoformat()}
        return None, ""
    district = None
    osiedle = ""
    display = ""
    if payload:
        item = payload[0]
        display = item.get("display_name") or ""
        addr = item.get("address") or {}
        for field in ("suburb", "city_district", "borough", "quarter", "neighbourhood", "city", "town"):
            osiedle_name, mapped = lookup_osiedle(addr.get(field) or "")
            if mapped:
                district = mapped
                osiedle = osiedle_name or osiedle
                break
            mapped = normalize_district(addr.get(field) or "")
            if mapped:
                district = mapped
                if field != "city":
                    osiedle = osiedle or (addr.get(field) or "")
                break
        if not district:
            osiedle_name, mapped = lookup_osiedle(display)
            if mapped:
                district = mapped
                osiedle = osiedle_name or osiedle
            else:
                district = normalize_district(display)
    cache[key] = {
        "district": district,
        "osiedle": osiedle,
        "display": display,
        "fetched_at": today().isoformat(),
        "query": query,
    }
    return district, osiedle



def geocode_query(address: str, venue: str) -> str:
    """Upraszcza adres, żeby Nominatim częściej trafiał w konkretną ulicę."""
    street = re.sub(r"\s+", " ", address or "").strip().strip(",")
    street = re.sub(r"\s*\([^)]*\)", " ", street)
    street = re.sub(r"\b[Uu]l\.?\s+", "", street)
    street = re.sub(r"\s+", " ", street).strip(" ,")
    seen: set[str] = set()

    def keep_first_postcode(match: re.Match[str]) -> str:
        pc = match.group(0)
        if pc in seen:
            return ""
        seen.add(pc)
        return pc

    if len(re.findall(r"\b\d{2}-\d{3}\b", street)) >= 2:
        street = re.sub(r"\b\d{2}-\d{3}\b", keep_first_postcode, street)
        street = re.sub(r"\s*,", ",", street)
        street = re.sub(r",\s*,+", ",", street)
        street = re.sub(r"\s+", " ", street).strip(" ,")
    extracted = re.search(
        r"(?:ul\.?\s*)?([A-ZĄĆĘŁŃÓŚŹŻa-ząćęłńóśźż][\wąćęłńóśźż.\-]*(?:\s+[A-ZĄĆĘŁŃÓŚŹŻa-ząćęłńóśźż][\wąćęłńóśźż.\-]*){0,5})\s+(\d+[a-zA-Z]?(?:/\d+)?)\s*,?\s*(\d{2}-\d{3})\s*,?\s*(Wrocław)?",
        street,
        flags=re.I,
    )
    if extracted:
        street = f"{extracted.group(1)} {extracted.group(2)}, {extracted.group(3)} Wrocław"
    if street:
        if not re.search(r"wroclaw|wrocław", street, re.I):
            street += ", Wrocław, Polska"
        return street
    if venue and fold(venue) not in {"wroclaw", "wrocław", "breslau"}:
        return venue + ", Wrocław, Polska"
    return ""


def assign_place(
    store: dict[str, Any],
    cache: dict[str, Any],
    venue: str,
    address: str,
    hinted: str | None = None,
    allow_geocode: bool = True,
) -> tuple[str, str]:
    osiedle = ""
    d = normalize_district(hinted) if hinted else None
    if hinted:
        name, mapped = lookup_osiedle(hinted)
        if mapped:
            d = mapped
            osiedle = name or ""
    if not d:
        d, osiedle = district_from_store(store, venue, address)
    if not d and allow_geocode:
        query = geocode_query(address, venue)
        if query:
            d, geo_osiedle = nominatim_place(query, cache)
            osiedle = osiedle or geo_osiedle
    if d:
        if venue:
            remember_venue(store, venue, d, address, osiedle)
        if address:
            remember_address(store, address, d, extract_postcode(address), osiedle)
        return d, osiedle
    return NIEUSTALONA, osiedle


def make_event(
    *,
    event_date: str,
    title: str,
    category: str,
    venue: str,
    source: str,
    time_: str = "",
    date_to: str = "",
    address: str = "",
    district: str = NIEUSTALONA,
    osiedle: str = "",
    url: str = "",
    free: bool = False,
    kids: bool = False,
    festival: str = "",
) -> dict[str, Any]:
    return {
        "date": event_date,
        "date_to": date_to or "",
        "time": time_ or "",
        "title": title,
        "category": category,
        "venue": venue or "",
        "address": address or "",
        "osiedle": osiedle or "",
        "district": district if district in DISTRICT_IDS else NIEUSTALONA,
        "url": url or "",
        "source": source,
        "free": bool(free),
        "kids": bool(kids),
        "festival": festival or "",
    }


TARGI_RE = re.compile(r"\b(targi|jarmark|kiermasz|gielda|giełda|targowisk|christmas market|pchli targ)\b", re.I)
SPORT_RE = re.compile(
    r"\b(mecz|turniej|bieg|maraton|polmaraton|półmaraton|sportow|lig[ai]|puchar|"
    r"koszykowk|koszykówk|pilk[ai]|piłk[ai]|siatkowk|siatkówk|lodowisk|"
    r"joga|pilates|nordic walking)\b",
    re.I,
)
FEST_RE = re.compile(r"\b(festiwal|fest\.|festival)\b", re.I)
KIDS_RE = re.compile(
    r"\b(dla dzieci|dzieciom|dzieciec|dziecięc|rodzinny|rodzinne|rodzinna|"
    r"maluch|przedszkol|bajk|fabu[łl]ki|warsztat.*dzieci|kl\.\s*i–iii)\b",
    re.I,
)


def looks_like_kids(*parts: str) -> bool:
    return bool(KIDS_RE.search(" ".join(p for p in parts if p)))


def classify_blob(title: str, categories: list[str] | None = None) -> str:
    cats = [c.lower() for c in (categories or [])]
    blob = f"{title} {' '.join(cats)}"
    if TARGI_RE.search(blob) or "jarmark" in cats or "targi" in cats:
        return "targi"
    if "wystawa" in cats or "wernisaz" in cats or "wernisaż" in cats:
        return "wystawa"
    if "festiwal" in cats or (FEST_RE.search(title) and not any(c in cats for c in ("koncert", "muzyka", "teatr", "spektakl"))):
        return "festiwal"
    if any(c in cats for c in ("teatr", "spektakl", "opera", "stand-up", "standup", "balet")):
        return "teatr"
    if any(c in cats for c in ("koncert", "muzyka", "clubbing")):
        return "koncert"
    if "kino" in cats or "film" in cats:
        return "kino"
    if "sport" in cats or SPORT_RE.search(blob):
        return "sport"
    if any(c in cats for c in ("warsztaty", "spotkanie", "edukacja")):
        return "spotkania"
    if FEST_RE.search(title):
        return "festiwal"
    if re.search(r"\b(koncert|recital|symphony|filharmon)\b", title, re.I):
        return "koncert"
    if re.search(r"\b(spektakl|teatr|opera|balet|stand[\s-]?up)\b", title, re.I):
        return "teatr"
    if re.search(r"\b(wystawa|wernisaz|wernisaż)\b", title, re.I):
        return "wystawa"
    if re.search(r"\b(warsztat|spotkanie|wyklad|wykład|spacer|oprowadzanie)\b", title, re.I):
        return "spotkania"
    return "inne"

def parse_json_ld_blocks(page_html: str) -> list[Any]:
    blocks = re.findall(
        r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        page_html,
        flags=re.I | re.S,
    )
    out: list[Any] = []
    for block in blocks:
        try:
            out.append(json.loads(block))
        except json.JSONDecodeError:
            continue
    return out


def _as_types(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value]
    if value is None:
        return []
    return [str(value)]


def walk_jsonld(obj: Any, typ: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    seen: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, dict):
            return
        types = _as_types(node.get("@type"))
        if typ in types:
            key = str(node.get("@id") or node.get("url") or id(node))
            if key not in seen:
                seen.add(key)
                found.append(node)
        for value in node.values():
            if isinstance(value, (dict, list)):
                walk(value)

    walk(obj)
    return found


def extract_typed_events(page_html: str, typ: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for data in parse_json_ld_blocks(page_html):
        events.extend(walk_jsonld(data, typ))
    return events


def extract_music_events(page_html: str) -> list[dict[str, Any]]:
    return extract_typed_events(page_html, "MusicEvent")


def pagination_last_page(page_html: str) -> int:
    pages = [int(num) for num in re.findall(r"[?&]page=(\d+)", page_html)]
    return max(pages) if pages else 1


def parse_start(start: str | None) -> tuple[date | None, str]:
    if not start:
        return None, ""
    start = start.strip()
    try:
        if "T" in start:
            dt = datetime.fromisoformat(start)
            return dt.date(), dt.strftime("%H:%M")
        return date.fromisoformat(start[:10]), ""
    except ValueError:
        try:
            return date.fromisoformat(start[:10]), ""
        except ValueError:
            return None, ""


def jsonld_location(raw: dict[str, Any]) -> tuple[str, str, str]:
    location = raw.get("location") if isinstance(raw.get("location"), dict) else {}
    name = (location.get("name") or "").strip()
    address = location.get("address") or {}
    street = city = postcode = ""
    if isinstance(address, dict):
        street = (address.get("streetAddress") or "").strip()
        city = (address.get("addressLocality") or "").strip()
        postcode = (address.get("postalCode") or "").strip()
    elif isinstance(address, str):
        street = address.strip()
    parts = [p for p in (street, postcode, city) if p]
    full = ", ".join(parts)
    if fold(name) in {"wroclaw", "wrocław", "breslau", fold(city)}:
        name = ""
    return name, full, city


def jsonld_title(raw: dict[str, Any]) -> str:
    raw_name = (raw.get("name") or "").strip()
    title = raw_name.rsplit(" @ ", 1)[0].strip() if " @ " in raw_name else raw_name
    performers: list[str] = []
    seen: set[str] = set()
    perf = raw.get("performer") or []
    if isinstance(perf, dict):
        perf = [perf]
    if isinstance(perf, list):
        for item in perf:
            if not isinstance(item, dict):
                continue
            name = (item.get("name") or "").strip()
            key = name.lower()
            if not name or key in {"winiary bookings", "galicja productions"} or key in seen:
                continue
            seen.add(key)
            performers.append(name)
    if title and re.search(r"festival|\bfest\b|\d{4}", title, flags=re.I):
        return title
    if performers:
        return ", ".join(performers)
    return title or "Koncert"


def is_wroclaw_city(city: str) -> bool:
    return fold(city) in {"", "wroclaw", "wrocław", "breslau"}


def is_comedy(title: str, venue: str) -> bool:
    blob = f"{title} {venue}".lower()
    if re.search(r"\bstand[\s-]?up\b|\bkabaret\b", blob):
        return True
    if "comedy" in blob and "red mic" in blob:
        return True
    return False


def concert_from_jsonld(raw: dict[str, Any], source: str, start: date, end: date) -> dict[str, Any] | None:
    venue, address, city = jsonld_location(raw)
    if city and not is_wroclaw_city(city):
        return None
    event_date, event_time = parse_start(raw.get("startDate"))
    if event_date is None or event_date < start or event_date > end:
        return None
    url = (raw.get("url") or "").strip()
    if url.startswith("http://"):
        url = "https://" + url[7:]
    url = url.split("?", 1)[0]
    title = jsonld_title(raw)
    if is_comedy(title, venue) or not title:
        return None
    category = "festiwal" if FEST_RE.search(title) else "koncert"
    return make_event(
        event_date=event_date.isoformat(),
        time_=event_time,
        title=title,
        category=category,
        venue=venue,
        address=address,
        district=NIEUSTALONA,
        url=url,
        source=source,
    )


def source_songkick(start: date, end: date) -> list[dict[str, Any]]:
    base = f"https://www.songkick.com/metro-areas/{SONGKICK_METRO_ID}-{SONGKICK_METRO_SLUG}"
    collected: list[dict[str, Any]] = []
    failures = 0
    months = months_to_fetch(start, end)
    for year, month in months:
        url = f"{base}/{MONTH_SLUG[month]}-{year}"
        try:
            page = fetch_url(url)
            raw_events = extract_music_events(page)
            log(f"Songkick {MONTH_SLUG[month]}-{year}: {len(raw_events)} wydarzeń w JSON-LD")
            for raw in raw_events:
                ev = concert_from_jsonld(raw, "Songkick", start, end)
                if ev:
                    collected.append(ev)
        except Exception as exc:  # noqa: BLE001
            failures += 1
            log(f"Songkick {MONTH_SLUG[month]}-{year}: błąd ({exc})")
    if failures == len(months) and not collected:
        raise RuntimeError("Songkick: nie udało się pobrać żadnego miesiąca")
    by_url = {ev["url"] or json.dumps(ev, ensure_ascii=False): ev for ev in collected}
    log(f"Songkick: {len(by_url)} koncertów w oknie")
    return list(by_url.values())


def kupbilecik_url(page: int, start: date, end: date) -> str:
    query = {
        "qc": str(KUPBILECIK_CITY_ID),
        "qcd": "1",
        "qds": start.isoformat(),
        "qde": end.isoformat(),
    }
    if page > 1:
        query["page"] = str(page)
    return "https://www.kupbilecik.pl/pl/concerts?" + urllib.parse.urlencode(query)


def source_kupbilecik(start: date, end: date) -> list[dict[str, Any]]:
    collected: list[dict[str, Any]] = []
    first_url = kupbilecik_url(1, start, end)
    first_page = fetch_url(first_url)
    last_page = min(pagination_last_page(first_page), KUPBILECIK_MAX_PAGES)
    raw_first = extract_music_events(first_page)
    log(f"KupBilecik: {len(raw_first)} wydarzeń na stronie 1/{last_page}")
    collected.extend(raw_first)
    failures = 0
    for page_no in range(2, last_page + 1):
        url = kupbilecik_url(page_no, start, end)
        try:
            page = fetch_url(url)
        except Exception as exc:  # noqa: BLE001
            failures += 1
            log(f"KupBilecik strona {page_no}: błąd ({exc})")
            continue
        raw_events = extract_music_events(page)
        if not raw_events:
            log(f"KupBilecik strona {page_no}: brak wydarzeń, przerywam")
            break
        collected.extend(raw_events)
    if failures and not collected:
        raise RuntimeError("KupBilecik: nie udało się pobrać listy koncertów")
    events: list[dict[str, Any]] = []
    by_url: dict[str, dict[str, Any]] = {}
    for raw in collected:
        ev = concert_from_jsonld(raw, "KupBilecik", start, end)
        if ev and ev["url"]:
            by_url[ev["url"]] = ev
        elif ev:
            events.append(ev)
    events.extend(by_url.values())
    log(f"KupBilecik: {len(events)} koncertów w oknie")
    return events

def clean_pik_title(title: str) -> str:
    text = re.sub(r"\s*[|].*we Wrocławiu.*$", "", title or "", flags=re.I).strip()
    text = re.sub(r"\s*[–-]\s*Bilety\s*$", "", text, flags=re.I).strip()
    text = re.sub(r"\s*[|–-]\s*wystawa stała\s*$", "", text, flags=re.I).strip()
    return text or (title or "").strip()


def is_regular_cinema(title: str, categories: list[str]) -> bool:
    cats = {c.lower() for c in categories}
    if not (cats & {"kino", "film", "seans"}):
        return False
    if cats & {"festiwal"} or FEST_RE.search(title or ""):
        return False
    if re.search(r"\b(pokaz specjalny|przedpremier|kino plener|klub film)\b", title or "", re.I):
        return False
    return True


def should_collapse(dates: list[date], categories: list[str], title: str) -> bool:
    if len(dates) < 4:
        return False
    cats = {c.lower() for c in categories}
    if cats & {"wystawa", "jarmark", "targi", "miejsce"}:
        return True
    if re.search(r"wystawa stała|lodowisk|jarmark|zoo |afrykarium", title or "", re.I):
        return True
    span = (dates[-1] - dates[0]).days + 1
    return len(dates) / max(span, 1) >= 0.5 and len(dates) >= 5


def extract_pik_address(page_html: str) -> tuple[str, str]:
    for raw in extract_typed_events(page_html, "Event"):
        venue, address, _city = jsonld_location(raw)
        if address or venue:
            return venue, address
    return "", ""


def source_pik(start: date, end: date, store: dict[str, Any], cache: dict[str, Any]) -> list[dict[str, Any]]:
    api = (
        "https://pik.wroclaw.pl/wp-json/pik-kalendarz/v1/events?"
        + urllib.parse.urlencode({"from": start.isoformat(), "to": end.isoformat()})
    )
    data = fetch_json(api)
    days = data.get("days") if isinstance(data, dict) else None
    if not isinstance(days, dict):
        raise RuntimeError("PIK: nieoczekiwany kształt danych")
    grouped: dict[int, dict[str, Any]] = {}
    skipped_seans = 0
    for day, items in days.items():
        try:
            when = date.fromisoformat(day)
        except ValueError:
            continue
        if when < start or when > end or not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            eid = item.get("id")
            title = clean_pik_title(item.get("tytul") or "")
            if not title or eid is None:
                continue
            categories = [str(c) for c in (item.get("kategorie") or []) if c]
            if is_regular_cinema(title, categories):
                skipped_seans += 1
                continue
            rec = grouped.setdefault(int(eid), {
                "title": title,
                "url": (item.get("url") or "").strip(),
                "venue": (item.get("miejsce") or "").strip(),
                "categories": categories,
                "wolny": bool(item.get("wolny")),
                "times": {},
            })
            rec["times"][when] = (item.get("godzina") or "").strip()
            rec["wolny"] = rec["wolny"] or bool(item.get("wolny"))
            if not rec["categories"] and categories:
                rec["categories"] = categories

    venue_pages: dict[str, str] = {}
    for rec in grouped.values():
        venue_pages.setdefault(fold(rec["venue"]) or rec["url"], rec["url"])
    fetched = 0
    for key, url in venue_pages.items():
        if not url:
            continue
        if key and key in store["venues"] and store["venues"][key].get("address"):
            # uzupełnij adres w rekordach z pamięci
            cached_addr = store["venues"][key].get("address") or ""
            for rec in grouped.values():
                if (fold(rec["venue"]) or rec["url"]) == key:
                    rec.setdefault("address", cached_addr)
            continue
        try:
            page = fetch_url(url)
            _venue_name, address = extract_pik_address(page)
            if address:
                for rec in grouped.values():
                    if (fold(rec["venue"]) or rec["url"]) == key and not rec.get("address"):
                        rec["address"] = address
                fetched += 1
        except Exception as exc:  # noqa: BLE001
            log(f"PIK: nie udało się pobrać adresu {url} ({exc})")
    log(f"PIK: pobrano adresy z {fetched} stron wydarzeń")

    events: list[dict[str, Any]] = []
    for rec in grouped.values():
        dates = sorted(rec["times"])
        if not dates:
            continue
        address = rec.get("address") or ""
        venue = rec["venue"]
        district, osiedle = assign_place(store, cache, venue, address, allow_geocode=bool(address or venue))
        cats = rec["categories"]
        category = classify_blob(rec["title"], cats)
        kids = "dzieci" in {c.lower() for c in cats} or looks_like_kids(rec["title"])
        if should_collapse(dates, cats, rec["title"]):
            events.append(make_event(
                event_date=dates[0].isoformat(),
                date_to=dates[-1].isoformat(),
                time_=rec["times"].get(dates[0]) or "",
                title=rec["title"],
                category=category,
                venue=venue,
                address=address,
                district=district,
                osiedle=osiedle,
                url=rec["url"],
                source="PIK Wrocław",
                free=rec["wolny"],
                kids=kids,
            ))
        else:
            for when in dates:
                events.append(make_event(
                    event_date=when.isoformat(),
                    time_=rec["times"].get(when) or "",
                    title=rec["title"],
                    category=category,
                    venue=venue,
                    address=address,
                    district=district,
                    osiedle=osiedle,
                    url=rec["url"],
                    source="PIK Wrocław",
                    free=rec["wolny"],
                    kids=kids,
                ))
    log(f"PIK: {len(events)} wydarzeń w oknie z {len(grouped)} pozycji (pominięto {skipped_seans} seansów)")
    if not events:
        raise RuntimeError("PIK: brak wydarzeń w wybranym okresie")
    return events


def clean_html_text(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", value or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def eteatr_month(year: int, month: int) -> list[dict[str, str]]:
    prev_y, prev_m = (year, month - 1) if month > 1 else (year - 1, 12)
    raw = fetch_url(
        "https://e-teatr.pl/eteatr/seans/show-repertoires",
        data={
            "current_month": prev_m,
            "current_year": prev_y,
            "show_type": 1,
            "province_id": ETEATR_PROVINCE_ID,
            "province_name": ETEATR_PROVINCE_NAME,
        },
        headers={
            "X-Requested-With": "XMLHttpRequest",
            "Referer": "https://e-teatr.pl/",
            "Accept": "application/json, text/javascript;q=0.9",
        },
    )
    page = json.loads(raw).get("show_repertoires", "")
    rows: list[dict[str, str]] = []
    for li in re.findall(r"<li>(.*?)</li>", page, re.S):
        d = re.search(
            r'calendar-date">\s*<strong>(\d\d)\.(\d\d)\.(\d{4})</strong>\s*(?:<small>(\d\d:\d\d)</small>)?',
            li,
        )
        a = re.search(r'<a href="([^"]+)"><strong>(.*?)</strong></a>', li, re.S)
        loc = re.search(r'calendar-location">(.*?)</div>', li, re.S)
        if not (d and a and loc):
            continue
        rows.append({
            "date": f"{d.group(3)}-{d.group(2)}-{d.group(1)}",
            "time": d.group(4) or "",
            "title": clean_html_text(a.group(2)),
            "url": urllib.parse.urljoin("https://e-teatr.pl/", a.group(1)),
            "venue": clean_html_text(loc.group(1)),
        })
    return rows


def eteatr_city_and_address(show_url: str) -> tuple[str, str]:
    page = fetch_url(show_url)
    adr = re.search(r"<address[^>]*>(.*?)</address>", page, re.S)
    if not adr:
        return "", ""
    txt = clean_html_text(adr.group(1))
    m = re.search(
        r"\d{2}\s*[-–]\s*\d{3}\s+([A-ZĄĆĘŁŃÓŚŹŻ][\wąćęłńóśźżĄĆĘŁŃÓŚŹŻ\-]*"
        r"(?: [A-ZĄĆĘŁŃÓŚŹŻ][\wąćęłńóśźżĄĆĘŁŃÓŚŹŻ\-]*)?)",
        txt,
    )
    city = m.group(1).strip() if m else ""
    return city, txt


def source_eteatr(start: date, end: date, store: dict[str, Any], cache: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, str]] = []
    for year, month in months_to_fetch(start, end):
        month_rows = eteatr_month(year, month)
        log(f"e-teatr {year}-{month:02d}: {len(month_rows)} pozycji w województwie")
        rows.extend(month_rows)
    if not rows:
        raise RuntimeError("e-teatr: brak pozycji")
    first_url: dict[str, str] = {}
    for row in rows:
        first_url.setdefault(row["venue"], row["url"])
    eteatr = store.setdefault("eteatr", {})
    for venue, url in first_url.items():
        entry = eteatr.get(venue) or {}
        if entry.get("city"):
            continue
        try:
            city, address = eteatr_city_and_address(url)
        except Exception as exc:  # noqa: BLE001
            log(f"  adres nieustalony: {venue} ({exc})")
            city, address = "", ""
        eteatr[venue] = {"city": city, "address": address, "checked": today().isoformat(), "sample": url}
        log(f"  {venue} -> {city or '?'}")
    events: list[dict[str, Any]] = []
    skipped_city = 0
    for row in rows:
        try:
            when = date.fromisoformat(row["date"])
        except ValueError:
            continue
        if when < start or when > end:
            continue
        meta = eteatr.get(row["venue"]) or {}
        city = meta.get("city") or ""
        if fold(city) not in {"wroclaw", "wrocław"}:
            skipped_city += 1
            continue
        address = meta.get("address") or ""
        district, osiedle = assign_place(store, cache, row["venue"], address, allow_geocode=True)
        events.append(make_event(
            event_date=when.isoformat(),
            time_=row["time"],
            title=row["title"],
            category="teatr",
            venue=row["venue"],
            address=address,
            district=district,
            osiedle=osiedle,
            url=row["url"],
            source="e-teatr.pl",
            kids=looks_like_kids(row["title"]),
        ))
    log(f"e-teatr: {len(events)} spektakli we Wrocławiu (pominięto {skipped_city} spoza miasta)")
    if not events:
        raise RuntimeError("e-teatr: brak spektakli we Wrocławiu w wybranym okresie")
    return events

def infer_date(day: int, month: int, start: date, end: date) -> date | None:
    for year in (start.year, start.year + 1, end.year):
        try:
            when = date(year, month, day)
        except ValueError:
            continue
        if start <= when <= end:
            return when
    return None


def source_nfm(start: date, end: date, store: dict[str, Any], cache: dict[str, Any]) -> list[dict[str, Any]]:
    page = fetch_url("https://www.nfm.wroclaw.pl/repertuar")
    parts = re.split(r'<div class="row nfmELItem[^"]*">', page)[1:]
    events: list[dict[str, Any]] = []
    default_address = "pl. Wolności 1, 50-071 Wrocław"
    for part in parts:
        d = re.search(r'nfmEDDate nfmComEvDate">\s*(\d{1,2})\.(\d{1,2})\s*<', part)
        t = re.search(r'nfmEDTime nfmComEvTime">\s*(\d{1,2}:\d{2})\s*<', part)
        title_m = re.search(r'<a class="nfmEDTitle"[^>]*href="([^"]+)"[^>]*>\s*(.*?)\s*</a>', part, re.S)
        loc = re.search(r'nfmEDLoc">\s*(.*?)\s*</div>', part, re.S)
        sub = re.search(r'nfmEDSubTitle">\s*(.*?)\s*</div>', part, re.S)
        if not (d and title_m):
            continue
        when = infer_date(int(d.group(1)), int(d.group(2)), start, end)
        if when is None:
            continue
        title = clean_html_text(title_m.group(2))
        if not title:
            continue
        href = title_m.group(1).strip()
        url = urllib.parse.urljoin("https://www.nfm.wroclaw.pl/", href.lstrip("/"))
        venue = clean_html_text(loc.group(1) if loc else "") or "Narodowe Forum Muzyki"
        subtitle = clean_html_text(sub.group(1) if sub else "")
        address = default_address
        if venue and not re.search(r"\bnfm\b", fold(venue)) and "wolnosci" not in fold(venue):
            address = ""
        district, osiedle = assign_place(
            store, cache, venue or "Narodowe Forum Muzyki", address, allow_geocode=True,
        )
        events.append(make_event(
            event_date=when.isoformat(),
            time_=(t.group(1) if t else ""),
            title=title,
            category="koncert",
            venue=venue,
            address=address,
            district=district,
            osiedle=osiedle,
            url=url,
            source="NFM",
            kids=looks_like_kids(title, subtitle),
            festival=subtitle if FEST_RE.search(subtitle) else "",
        ))
    uniq: dict[str, dict[str, Any]] = {}
    for ev in events:
        uniq[f"{ev['date']}|{ev['url'] or ev['title']}"] = ev
    events = list(uniq.values())
    log(f"NFM: {len(events)} koncertów w oknie (z {len(parts)} pozycji na stronie)")
    if not events:
        raise RuntimeError("NFM: brak pozycji w wybranym okresie")
    return events


def source_opera(start: date, end: date, store: dict[str, Any], cache: dict[str, Any]) -> list[dict[str, Any]]:
    page = fetch_url("https://www.opera.wroclaw.pl/pl/repertuar")
    events: list[dict[str, Any]] = []
    address = "ul. Świdnicka 35, 50-066 Wrocław"
    for item in page.split('class="performance-item"')[1:]:
        a = re.search(
            r'performance-item__title[^>]*>\s*<a href="([^"]+\?date=(\d{4}-\d\d-\d\d)T(\d\d:\d\d))"[^>]*>(.*?)</a>',
            item,
            re.S,
        )
        lab = re.search(r'performance-item__label">(.*?)</div>', item, re.S)
        if not a:
            continue
        when = date.fromisoformat(a.group(2))
        if when < start or when > end:
            continue
        title = clean_html_text(a.group(4))
        if not title:
            continue
        district, osiedle = assign_place(store, cache, "Opera Wrocławska", address, allow_geocode=False)
        events.append(make_event(
            event_date=when.isoformat(),
            time_=a.group(3),
            title=title,
            category="teatr",
            venue="Opera Wrocławska",
            address=address,
            district=district,
            osiedle=osiedle or "Przedmieście Świdnickie",
            url=html.unescape(a.group(1)),
            source="Opera Wrocławska",
            kids=looks_like_kids(title, clean_html_text(lab.group(1) if lab else "")),
        ))
    log(f"Opera Wrocławska: {len(events)} spektakli w oknie")
    if not events:
        raise RuntimeError("Opera Wrocławska: brak pozycji w wybranym okresie")
    return events


def similar(left: str, right: str) -> bool:
    a, b = fold(left), fold(right)
    if not a or not b:
        return False
    if a == b:
        return True
    if a in b or b in a:
        return min(len(a), len(b)) >= 8
    sa, sb = set(a.split()), set(b.split())
    if not sa or not sb:
        return False
    inter = len(sa & sb)
    return inter >= 2 and inter / len(sa | sb) >= 0.7


def is_duplicate(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if a["date"] != b["date"]:
        return False
    if not similar(a["title"], b["title"]):
        return False
    if a["venue"] and b["venue"] and not similar(a["venue"], b["venue"]):
        if a["address"] and b["address"] and similar(a["address"], b["address"]):
            return True
        return False
    return True


SOURCE_RANK = {
    "NFM": 5,
    "Opera Wrocławska": 5,
    "PIK Wrocław": 4,
    "e-teatr.pl": 3,
    "KupBilecik": 1,
    "Songkick": 1,
}


def better(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    ra, rb = SOURCE_RANK.get(a["source"], 0), SOURCE_RANK.get(b["source"], 0)
    primary, secondary = (a, b) if ra >= rb else (b, a)
    out = dict(primary)
    for key in ("url", "address", "time", "venue", "festival", "osiedle"):
        if not out.get(key) and secondary.get(key):
            out[key] = secondary[key]
    if out["district"] == NIEUSTALONA and secondary["district"] != NIEUSTALONA:
        out["district"] = secondary["district"]
        if not out.get("osiedle") and secondary.get("osiedle"):
            out["osiedle"] = secondary["osiedle"]
    out["free"] = bool(primary.get("free") or secondary.get("free"))
    out["kids"] = bool(primary.get("kids") or secondary.get("kids"))
    return out


def merge_events(groups: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    for group in groups:
        for ev in group:
            found = None
            for i, existing in enumerate(merged):
                if is_duplicate(existing, ev):
                    found = i
                    break
            if found is None:
                merged.append(ev)
            else:
                merged[found] = better(merged[found], ev)
    merged.sort(key=lambda e: (e["date"], e["time"] or "99:99", fold(e["title"])))
    return merged


def previous_by_source(payload: Any) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    if not isinstance(payload, dict):
        return out
    for ev in payload.get("events") or []:
        if not isinstance(ev, dict) or not ev.get("source"):
            continue
        out.setdefault(ev["source"], []).append(ev)
    return out


def keep_future(events: list[dict[str, Any]], start: date, end: date) -> list[dict[str, Any]]:
    kept = []
    for ev in events:
        try:
            when = date.fromisoformat(ev.get("date") or "")
        except ValueError:
            continue
        date_to = ev.get("date_to") or ""
        try:
            until = date.fromisoformat(date_to) if date_to else when
        except ValueError:
            until = when
        if until < start or when > end:
            continue
        if when < start and until >= start:
            ev = dict(ev)
            ev["date"] = start.isoformat()
        kept.append(ev)
    return kept


def fetch_or_previous(name, fetcher, previous, start, end, failed, used):
    try:
        events = fetcher()
        used.append(name)
        return events
    except Exception as exc:  # noqa: BLE001
        log(f"Źródło {name} nieudane: {exc}")
        failed.append(name)
        kept = keep_future(previous, start, end)
        if kept:
            log(f"  zostawiam {len(kept)} wcześniejszych wydarzeń z {name}")
            used.append(name + " (poprzednie dane)")
        return kept


def write_csv(events: list[dict[str, Any]]) -> None:
    with CSV_PATH.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for ev in events:
            row = dict(ev)
            row["free"] = "tak" if ev.get("free") else ""
            row["kids"] = "tak" if ev.get("kids") else ""
            writer.writerow(row)


def apply_places(events: list[dict[str, Any]], store: dict[str, Any], cache: dict[str, Any]) -> None:
    for ev in events:
        district, osiedle = assign_place(
            store,
            cache,
            ev.get("venue") or "",
            ev.get("address") or "",
            hinted=ev.get("district") if ev.get("district") != NIEUSTALONA else (ev.get("osiedle") or None),
            allow_geocode=True,
        )
        ev["district"] = district
        if osiedle:
            ev["osiedle"] = osiedle


def main() -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    start = today()
    end = start + timedelta(days=HORIZON_DAYS)
    store = load_store()
    geocode = load_json(GEOCODE_PATH, {})
    if not isinstance(geocode, dict):
        geocode = {}
    previous = previous_by_source(load_json(JSON_PATH, {}))
    failed: list[str] = []
    used: list[str] = []

    pik = fetch_or_previous("PIK Wrocław", lambda: source_pik(start, end, store, geocode), previous.get("PIK Wrocław") or [], start, end, failed, used)
    songkick = fetch_or_previous("Songkick", lambda: source_songkick(start, end), previous.get("Songkick") or [], start, end, failed, used)
    kupbilecik = fetch_or_previous("KupBilecik", lambda: source_kupbilecik(start, end), previous.get("KupBilecik") or [], start, end, failed, used)
    eteatr = fetch_or_previous("e-teatr.pl", lambda: source_eteatr(start, end, store, geocode), previous.get("e-teatr.pl") or [], start, end, failed, used)
    nfm = fetch_or_previous("NFM", lambda: source_nfm(start, end, store, geocode), previous.get("NFM") or [], start, end, failed, used)
    opera = fetch_or_previous("Opera Wrocławska", lambda: source_opera(start, end, store, geocode), previous.get("Opera Wrocławska") or [], start, end, failed, used)

    apply_places(list(songkick) + list(kupbilecik) + list(pik) + list(eteatr) + list(nfm) + list(opera), store, geocode)
    events = merge_events([pik, eteatr, opera, nfm, songkick, kupbilecik])

    counts: dict[str, int] = {d["id"]: 0 for d in DISTRICTS}
    counts[NIEUSTALONA] = 0
    for ev in events:
        counts[ev["district"]] = counts.get(ev["district"], 0) + 1
    source_counts: dict[str, int] = {}
    for ev in events:
        source_counts[ev["source"]] = source_counts.get(ev["source"], 0) + 1

    payload = {
        "updated_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "date_from": start.isoformat(),
        "date_to": end.isoformat(),
        "count": len(events),
        "districts": DISTRICTS,
        "categories": CATEGORIES,
        "sources_used": used,
        "sources_failed": failed,
        "source_counts": source_counts,
        "district_counts": counts,
        "events": events,
    }
    JSON_PATH.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    write_csv(events)
    VENUES_PATH.write_text(json.dumps(store, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    GEOCODE_PATH.write_text(json.dumps(geocode, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    log(f"Zapisano {len(events)} wydarzeń ({start.isoformat()} – {end.isoformat()})")
    log("Źródła:", ", ".join(used) or "brak")
    if failed:
        log("Nieudane:", ", ".join(failed))
    log("Według źródła:", source_counts)
    named = [f"{DISTRICT_BY_ID[d]['name']} {n}" for d, n in counts.items() if d in DISTRICT_BY_ID and n]
    log("Dzielnice:", ", ".join(named))
    log(f"Nieustalona: {counts.get(NIEUSTALONA, 0)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
