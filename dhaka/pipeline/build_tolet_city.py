"""Build a rent-only city (Dhaka) from The Tolet listings and Overture/OSM place names.

usage: python build_tolet_city.py <city>  -> web/public/data/<city>.json, -shapes.geojson, -societies.csv,
                                              -units.csv, -details.json, cities.json

The Tolet lists single flats, not housing projects, and keeps exact addresses behind a login. So
each map entry is a neighbourhood (The Tolet's "sub area"), placed on the Overture/OSM place of the
same name inside its thana, and carries the median monthly rent of family flats by bedroom count.
No sizes or room dimensions are listed, so room filters show these as "not checked yet".
"""
import csv
import difflib
import json
import math
import pathlib
import re
import statistics
import sys
import urllib.parse
from collections import defaultdict

ROOT = pathlib.Path(__file__).parent
WEB = ROOT.parent / "web" / "public" / "data"
CITIES = json.loads((ROOT.parent / "data" / "cities.json").read_text())
CITY = next((a for a in sys.argv[1:] if a in CITIES), "dhaka")
CFG = CITIES[CITY]
OUT = ROOT / "out" / CITY
BASE = "https://www.thetolet.com/bd"

RENT_MIN, RENT_MAX = 3000, 1_500_000  # BDT a month for a family flat; outside this is a typo or a sale
AREA_RADIUS_KM = 6.0                   # a sub-area must sit this close to its thana's place
SUB_ALIASES = {"niketon": "Niketan"}    # sub-area spellings key() cannot bridge (o/a vowel swaps)
OWN_ENTRY_MIN = 10                     # an unmapped sub-area with this many listings keeps its own entry
ALIASES = {  # The Tolet area slug -> place name where spelling differs beyond what key() absorbs
    "sherebanglanagar": "Agargaon", "tejgaon-i-a": "Tejgaon Industrial Area", "airport": "Kawla",
    "uttara-west": "Uttara", "new-market": "Nilkhet", "purbachal": "Purbachal", "others": None,
}


def key(name):
    """Spelling-tolerant key for romanised Bangla place names: Hazipara = Hajipara, Banasree = Banashri."""
    t = (name or "").lower()
    t = re.sub(r"\b(road|r/a|residential area|area|housing|block|sector|section|east|west|north|south|"
               r"purba|purbo|paschim|pashchim|uttar|dakshin|new|old|notun|puran)\b", " ", t)
    t = re.sub(r"[^a-z]", "", t)
    for a, b in (("sh", "s"), ("bh", "b"), ("dh", "d"), ("th", "t"), ("kh", "k"), ("gh", "g"), ("ch", "c"),
                 ("ph", "p"), ("jh", "j"), ("z", "j"), ("ee", "i"), ("oo", "u"), ("w", "o"), ("y", "i"), ("v", "b"),
                 ("q", "k")):
        t = t.replace(a, b)
    t = re.sub(r"(.)\1+", r"\1", t)
    t = re.sub(r"h", "", t)
    return t


def km(a, b):
    (la1, lo1), (la2, lo2) = a, b
    x = math.radians(lo2 - lo1) * math.cos(math.radians((la1 + la2) / 2))
    return 6371 * math.hypot(x, math.radians(la2 - la1))


class Gazetteer:
    def __init__(self, places):
        self.places = [p for p in places if p.get("name")]
        self.by_key = defaultdict(list)
        for p in self.places:
            self.by_key[key(p["name"])].append(p)

    def find(self, name, near=None, radius=AREA_RADIUS_KM):
        k = key(name)
        if not k:
            return None
        cands = list(self.by_key.get(k, []))
        if not cands and len(k) >= 5:  # one or two letters apart: "Mohammadpur" / "Muhammadpur"
            close = difflib.get_close_matches(k, self.by_key.keys(), n=3, cutoff=0.86)
            cands = [p for c in close for p in self.by_key[c]]
        if near:
            cands = [p for p in cands if km(near, (p["lat"], p["lng"])) <= radius]
            cands.sort(key=lambda p: km(near, (p["lat"], p["lng"])))
        else:  # prefer the bigger unit when a name repeats: macrohood > neighborhood > microhood
            rank = {"locality": 0, "macrohood": 1, "neighborhood": 2, "microhood": 3}
            cands.sort(key=lambda p: rank.get(p["subtype"], 4))
        return cands[0] if cands else None


def title(slug):
    return " ".join(w.capitalize() for w in slug.split("-"))


def area_point(slug, rows, gaz):
    alias = ALIASES.get(slug, title(slug))
    if alias is None:
        return None, None
    p = gaz.find(alias)
    if p:
        return (p["lat"], p["lng"]), p
    # no place for the thana itself: the middle of its sub-areas that matched without a constraint
    pts = [(q["lat"], q["lng"]) for q in (gaz.find(r["sub_area"]) for r in rows if r["sub_area"]) if q]
    if len(pts) >= 3:
        return (statistics.median(x for x, _ in pts), statistics.median(y for _, y in pts)), None
    return None, None


def rent_stats(vals):
    vals = sorted(vals)
    return {"median": int(statistics.median(vals)), "min": vals[0], "max": vals[-1], "n": len(vals)}


def circle(lat, lng, r_m=230, n=20):
    dlat = r_m / 111_320
    dlng = dlat / math.cos(math.radians(lat))
    ring = [[round(lng + dlng * math.cos(2 * math.pi * i / n), 6), round(lat + dlat * math.sin(2 * math.pi * i / n), 6)] for i in range(n)]
    return [ring + [ring[0]]]


def nearby(lat, lng, pois):
    """Closest place of each kind, and how many sit within 1 km: the same shape Gurugram's cards use."""
    out = {}
    for kind, pts in pois.items():
        best, n = None, 0
        for p in pts:
            if abs(p["lat"] - lat) > 0.05 or abs(p["lng"] - lng) > 0.05:
                continue
            d = km((lat, lng), (p["lat"], p["lng"])) * 1000
            n += d <= 1000
            if best is None or d < best[0]:
                best = (d, p["name"])
        if best:
            out[kind] = {"m": round(best[0], -1), "name": best[1], "n": n}
    return out


BUILDING_RADIUS_M = 250
BUILDING_H = 18.0  # visual height (m) when Overture has none: shapes are not data


def building_features(entries):
    """Overture/OSM footprints around each neighbourhood placed on a real map point (none for approximate ones)."""
    f = OUT / "buildings.json"
    if not f.exists():
        return []
    placed = [s for s in entries if s["shape"] == "place"]
    cell = 0.003
    grid = defaultdict(list)
    for s in placed:
        grid[(round(s["lat"] / cell), round(s["lng"] / cell))].append(s)
    feats = []
    for b in json.loads(f.read_text())["buildings"]:
        ring = b["ring"]
        lng = sum(p[0] for p in ring) / len(ring)
        lat = sum(p[1] for p in ring) / len(ring)
        cy, cx = round(lat / cell), round(lng / cell)
        best = None
        for i in (-2, -1, 0, 1, 2):
            for j in (-2, -1, 0, 1, 2):
                for s in grid.get((cy + i, cx + j), []):
                    d = km((lat, lng), (s["lat"], s["lng"])) * 1000
                    if d <= BUILDING_RADIUS_M and (best is None or d < best[0]):
                        best = (d, s["id"])
        if best:
            feats.append({"type": "Feature", "properties": {"sid": best[1], "role": "bld", "h": b["h"] or BUILDING_H, "shape": "osm"},
                          "geometry": {"type": "Polygon", "coordinates": [ring]}})
    return feats


def is_family_flat(r):
    return r["category"] == "family" and r["kind"] in ("flat", "duplex", "house")


def build():
    listings = json.loads((OUT / "tolet_listings.json").read_text())
    places = json.loads((OUT / "places.json").read_text())
    gaz = Gazetteer(places["places"])
    pois = defaultdict(list)
    poi_file = OUT / "pois.json"
    poi_src = None
    if poi_file.exists():
        pj = json.loads(poi_file.read_text())
        poi_src = pj["source"]
        for p in pj["pois"]:
            pois[p["kind"]].append(p)
    cutoff = CFG.get("tolet", {}).get("min_id")  # listings older than this id are left out (stale rents)
    fresh = [r for r in listings if not cutoff or r["id"] >= cutoff]

    by_area = defaultdict(list)
    for r in fresh:
        by_area[r["area_slug"]].append(r)

    entries, events, unit_rows = [], [], []
    stats = defaultdict(int)
    for slug, rows in sorted(by_area.items()):
        apt, aplace = area_point(slug, rows, gaz)
        groups = defaultdict(list)
        unmapped = defaultdict(list)
        for r in rows:
            sub = (r.get("sub_area") or "").strip()
            p = gaz.find(SUB_ALIASES.get(sub.lower(), sub), near=apt) if sub and apt else None
            if p:
                groups[(p["id"], p["name"], (p["lat"], p["lng"]), "place")].append(r)
            elif apt:
                unmapped[sub].append(r)
            else:
                stats["not_located"] += 1
        # Sub-areas not on the map: big ones keep their own entry on a small ring around the thana's
        # point (marked approximate); the rest, and listings naming only the thana, share one entry.
        big = sorted((s for s, rs in unmapped.items() if s and len(rs) >= OWN_ENTRY_MIN), key=lambda s: -len(unmapped[s]))
        for i, sub in enumerate(big):
            ang = 2 * math.pi * i / max(len(big), 1)
            pt = (apt[0] + 0.006 * math.sin(ang), apt[1] + 0.006 * math.cos(ang) / math.cos(math.radians(apt[0])))
            groups[(f"{slug}-{sub}", sub, pt, "area")] = unmapped.pop(sub)
        rest = [r for rs in unmapped.values() for r in rs]
        if rest:
            groups[(slug, f"{title(slug)} (rest of thana)", apt, "area")] = rest
        for (pid, pname, (lat, lng), located), rs in groups.items():
            flats = [r for r in rs if is_family_flat(r)]
            prices, units, flagged = {}, [], 0
            by_beds = defaultdict(list)
            for r in flats:
                if r["beds"]:
                    by_beds[min(r["beds"], 6)].append(r)
            for b, rb in sorted(by_beds.items()):
                ok = [r["rent"] for r in rb if r["rent"] and RENT_MIN <= r["rent"] <= RENT_MAX]
                flagged += sum(1 for r in rb if r["rent"] and not (RENT_MIN <= r["rent"] <= RENT_MAX))
                if ok:
                    prices[str(b)] = {"rent": rent_stats(ok)}
                units.append({"label": f"{b} bed flat", "bhk": b, "size_sqft": None, "bedrooms": [], "rooms_complete": False,
                              "confidence": "listing", "source": rb[0]["url"], "page": None, "listings": len(rb)})
            if not flats:
                stats["no_family_flats"] += 1
                continue
            sid = "d" + re.sub(r"[^a-z0-9]+", "-", f"{slug}-{pname}".lower()).strip("-")
            subs = sorted({r["sub_area"] for r in rs if r.get("sub_area")})
            name = pname
            area_name = title(slug)
            entry = {
                "id": sid, "name": name, "developer": None, "locality": area_name, "lat": lat, "lng": lng,
                "status": None, "possession": None, "rera_id": None, "units": None, "towers": None, "acres": None,
                "price_min": None, "price_max": None, "kind": "apartment", "kind_inferred": False,
                "config_text": "Family flats for rent", "amenities": [], "amen_facts": {}, "unit_types": units,
                "url": f"{BASE}/property-area/{CFG['tolet']['division']}/{CFG['tolet']['district']}/{slug}",
                "source_name": "The Tolet", "brochure_url": None, "plan_links": {}, "verified": False,
                "note": None if located == "place" else (
                    f"Not on OpenStreetMap yet, so it is placed near the {area_name} thana centre, not at its real spot." if pid != slug else
                    f"Listings that name only the thana{', or a small area not on the map: ' + ', '.join(subs[:12]) + ('…' if len(subs) > 12 else '') if subs else ''}. Placed at the {area_name} thana centre."),
                "rating": None, "rating_count": None, "review_count": None, "locality_rating": None,
                "sale_count": 0, "rent_count": len(flats), "psf_now": None,
                "gmaps": "https://www.google.com/maps/search/?api=1&query=" + urllib.parse.quote(f"{name}, {area_name}, Dhaka"),
                "prices": prices, "ai_read": False,
                "nearby": nearby(lat, lng, pois) if located == "place" else {}, "score": None, "score_parts": {},
                "shape": "place" if located == "place" else "area", "flagged_rents": flagged,
                "listing_links": [r["url"] for r in sorted(flats, key=lambda r: -r["id"])[:8]],
            }
            entries.append(entry)
            stats["listings_used"] += len(flats)
            med = prices.get("2", next(iter(prices.values()), {})).get("rent", {}).get("median") if prices else None
            events.append({"sid": sid, "step": "Located on map",
                           "finding": f"{'OSM place ' + pname if located == 'place' else 'near the thana centre: not on OSM yet'} · {lat:.4f}, {lng:.4f}",
                           "url": f"https://www.openstreetmap.org/?mlat={lat}&mlon={lng}#map=15/{lat}/{lng}"})
            events.append({"sid": sid, "step": "Listings read",
                           "finding": f"{len(flats)} family flats for rent" + (f" · 2 bed median ৳{med:,}/mo" if med and '2' in prices else ""),
                           "url": entry["url"]})
            for u in units:
                p = prices.get(str(u["bhk"]), {}).get("rent")
                unit_rows.append([sid, name, area_name, u["bhk"], u["listings"], p and p["median"], p and p["min"], p and p["max"]])

    entries.sort(key=lambda s: -s["rent_count"])
    family = [r for r in fresh if is_family_flat(r)]
    counts = {"listed": len(entries) + stats["not_located"], "on_map": len(entries), "not_located": stats["not_located"],
              "ai_read": 0, "for_sale": 0, "for_rent": len(family), "listings_used": stats["listings_used"],
              "listings_crawled": len(listings), "listings_fresh": len(fresh), "verified": 0,
              "approx_located": sum(1 for s in entries if s["shape"] == "area")}
    data = {
        "city": {"id": CITY, "name": CFG["name"], "center": CFG["center"], "zoom": CFG.get("zoom", 11.5),
                 "currency": CFG.get("currency", "INR"), "modes": ["rent"], "unit": "neighbourhood",
                 "source": "The Tolet", "source_url": "https://www.thetolet.com/bd"},
        "price_model": {}, "room_model": {}, "counts": counts,
        "sources": ["The Tolet rental listings (thetolet.com)", places["source"]] + ([poi_src] if poi_src else []),
        "societies": entries, "events": events,
    }
    WEB.mkdir(parents=True, exist_ok=True)
    (WEB / f"{CITY}.json").write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False))
    shapes = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"sid": s["id"], "role": "site"},
         "geometry": {"type": "Polygon", "coordinates": circle(s["lat"], s["lng"], 230 if s["shape"] == "place" else 450)}}
        for s in entries]}
    shapes["features"] += building_features(entries)
    (WEB / f"{CITY}-shapes.geojson").write_text(json.dumps(shapes, separators=(",", ":")))
    (WEB / f"{CITY}-details.json").write_text("{}")
    with open(WEB / f"{CITY}-societies.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "neighbourhood", "thana", "lat", "lng", "located_by", "family_flats_for_rent"]
                   + [f"rent_{b}bed_median_bdt" for b in range(1, 7)] + ["source"])
        for s in entries:
            w.writerow([s["id"], s["name"], s["locality"], s["lat"], s["lng"], "osm place" if s["shape"] == "place" else "thana centre",
                        s["rent_count"]] + [s["prices"].get(str(b), {}).get("rent", {}).get("median", "") for b in range(1, 7)] + [s["url"]])
    with open(WEB / f"{CITY}-units.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "neighbourhood", "thana", "bedrooms", "listings", "rent_median_bdt", "rent_min_bdt", "rent_max_bdt"])
        w.writerows(unit_rows)
    web_cities = json.loads((WEB / "cities.json").read_text()) if (WEB / "cities.json").exists() else {}
    web_cities[CITY] = {"name": CFG["name"]}
    (WEB / "cities.json").write_text(json.dumps(web_cities))
    print(json.dumps(counts, indent=1))
    return data


if __name__ == "__main__":
    build()
