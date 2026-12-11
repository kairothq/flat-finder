"""Polite, cached, resumable crawler for The Tolet (thetolet.com) rental listings.

usage: python tolet_crawl.py <city>   # every area list -> out/<city>/tolet_listings.json
<city> is a key in data/cities.json with a "tolet" entry: {"division": "dhaka", "district": "dhaka", "min_id": 120000}.
Lists are newest first and ids rise with the posting date; paging an area stops at the first page
older than min_id (id 120000 was posted around 30 Dec 2025: a year of asking rents).

The site's robots.txt allows all crawling. One request per second, list pages only (each card
already carries beds, baths, rent and sub-area), and no login: contact details are never read.
"""
import gzip
import hashlib
import json
import pathlib
import sys
import time
import urllib.request

import tolet_parse

ROOT = pathlib.Path(__file__).parent
CACHE = ROOT / "cache" / "tolet"
CITIES = json.loads((ROOT.parent / "data" / "cities.json").read_text())
CITY = next((a for a in sys.argv[1:] if a in CITIES), "dhaka")
CFG = CITIES[CITY]["tolet"]
OUT = ROOT / "out" / CITY
BASE = "https://www.thetolet.com/bd"
UA = "flat-finder/0.1 (+https://github.com/kairothq/flat-finder)"
DELAY = 1.0
MAX_PAGES = 400  # per area; a guard, not a limit we expect to hit


def fetch(url, ajax=False):
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / (hashlib.sha1(url.encode()).hexdigest() + (".json.gz" if ajax else ".html.gz"))
    if f.exists():
        return gzip.decompress(f.read_bytes()).decode("utf-8", "ignore")
    headers = {"User-Agent": UA}
    if ajax:
        headers.update({"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"})
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers=headers)
            body = urllib.request.urlopen(req, timeout=40).read().decode("utf-8", "ignore")
            f.write_bytes(gzip.compress(body.encode("utf-8"), 9))
            time.sleep(DELAY)
            return body
        except Exception as e:  # network hiccup: back off and retry
            print("  retry", attempt + 1, url, e, flush=True)
            time.sleep(5 * (attempt + 1))
    return None


def area_pages(slug, kind="property-area"):
    """Yield the cards of every page of one area (or "area/sub-area" with kind="property-subarea"):
    page 1 is HTML, later pages are the site's JSON."""
    url = f"{BASE}/{kind}/{CFG['division']}/{CFG['district']}/{slug}"
    first = fetch(url)
    yield tolet_parse.parse_cards(first)
    for n in range(2, MAX_PAGES + 1):
        body = fetch(f"{url}?page={n}", ajax=True)
        try:
            html = json.loads(body)["html"] if body else ""
        except ValueError:
            html = ""
        cards = tolet_parse.parse_cards(html)
        if not cards:
            return
        yield cards
        if max(c["id"] for c in cards) < CFG.get("min_id", 0):
            return


def crawl():
    district = fetch(f"{BASE}/property-district/{CFG['division']}/{CFG['district']}")
    slugs = tolet_parse.area_links(district, CFG["division"], CFG["district"])
    if CFG.get("areas"):  # a chosen few thanas only, e.g. while trying the city out
        slugs = [s for s in slugs if s in CFG["areas"]]
    jobs = [(s, "property-area") for s in slugs] + [(s, "property-subarea") for s in CFG.get("subareas", [])]
    print(len(jobs), "areas and sub-areas", flush=True)
    listings = {}
    for i, (slug, kind) in enumerate(jobs, 1):
        before = len(listings)
        for cards in area_pages(slug, kind):
            for c in cards:
                listings[c["id"]] = c
        print(f"area {i}/{len(jobs)} {slug}: +{len(listings) - before} ({len(listings)} total)", flush=True)
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "tolet_listings.json").write_text(json.dumps(list(listings.values()), indent=0, ensure_ascii=False))
    print("collected", len(listings), "listings")


if __name__ == "__main__":
    crawl()
