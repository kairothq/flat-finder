"""Fetch residential areas and building footprints for a city bbox from Overpass, once.

usage: python osm_fetch.py <city>  -> out/<city>/osm_areas.geojson, out/<city>/osm_buildings.geojson
"""
import json
import math
import pathlib

import geo
import sys
import time
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).parent
CACHE = ROOT / "cache" / "osm"
OUT = ROOT / "out"
CITIES = json.loads((ROOT.parent / "data" / "cities.json").read_text())
CITY = next((a for a in sys.argv[1:] if a in CITIES), "gurgaon")
BBOX = tuple(CITIES[CITY]["bbox"])  # south, west, north, east
OUT = OUT / CITY
CACHE = CACHE / CITY
MIRRORS = [
    "https://overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]


class OverpassFailed(SystemExit):
    pass


def overpass(query, name, rounds=2):
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"{name}.json"
    if f.exists():
        return json.loads(f.read_text())
    body = urllib.parse.urlencode({"data": query}).encode()
    for url in MIRRORS * rounds:
        try:
            req = urllib.request.Request(url, data=body, headers={"User-Agent": "flat-finder/0.1"})
            raw = urllib.request.urlopen(req, timeout=300).read()
            data = json.loads(raw)
            f.write_bytes(raw)
            return data
        except Exception as e:
            print("mirror failed", url, e, flush=True)
            time.sleep(10)
    raise OverpassFailed("all Overpass mirrors failed")


def _pts(geom):
    return [(round(p["lon"], 6), round(p["lat"], 6)) for p in geom]


def ring_from_relation(el):
    """Join a multipolygon relation's outer member ways into closed rings."""
    segs = [_pts(m["geometry"]) for m in el.get("members", []) if m.get("role") == "outer" and m.get("geometry")]
    rings = []
    while segs:
        ring = segs.pop(0)
        changed = True
        while ring[0] != ring[-1] and changed:
            changed = False
            for i, s in enumerate(segs):
                if s[0] == ring[-1]:
                    ring += s[1:]
                elif s[-1] == ring[-1]:
                    ring += s[::-1][1:]
                elif s[-1] == ring[0]:
                    ring = s[:-1] + ring
                elif s[0] == ring[0]:
                    ring = s[::-1][:-1] + ring
                else:
                    continue
                segs.pop(i)
                changed = True
                break
        if ring[0] != ring[-1]:
            ring.append(ring[0])
        if len(ring) >= 4:
            rings.append(ring)
    return rings


def height_of(tags):
    try:
        if tags.get("height"):
            return float(str(tags["height"]).split()[0])
        if tags.get("building:levels"):
            return float(tags["building:levels"]) * 3.2
    except ValueError:
        pass
    return None


TILE = 0.1  # degrees; big cities are fetched in tiles so each Overpass answer stays small


SKIPPED = []  # tiles no public server could answer; societies there get drawn ("approximate shape") towers


def in_areas(rings):
    """Test: is a point inside one of the named residential areas? Rings are bucketed by 0.01 degree cells."""
    cells = {}
    for r in rings:
        x0, y0 = min(p[0] for p in r), min(p[1] for p in r)
        x1, y1 = max(p[0] for p in r), max(p[1] for p in r)
        for cx in range(int(x0 * 100), int(x1 * 100) + 1):
            for cy in range(int(y0 * 100), int(y1 * 100) + 1):
                cells.setdefault((cx, cy), []).append(r)

    def test(pt):
        return any(geo.point_in_ring(pt, r) for r in cells.get((int(pt[0] * 100), int(pt[1] * 100)), []))
    return test


def building_elements(s, w, n, e, inside=None):
    """Building footprints. A small city comes in one query; a big one (Bengaluru has well over a million
    mapped buildings) comes tile by tile, and only buildings inside named residential areas, the only ones
    build_city.py ever draws."""
    if (n - s) * (e - w) <= 0.07:
        yield from overpass(f'[out:json][timeout:280];way["building"]({s},{w},{n},{e});out geom;', "buildings")["elements"]
        return
    rows, cols = math.ceil((n - s) / TILE), math.ceil((e - w) / TILE)
    for i in range(rows):
        for j in range(cols):
            ts, tw = s + i * TILE, w + j * TILE
            els = list(tile_buildings(ts, tw, min(n, ts + TILE), min(e, tw + TILE), f"buildings_{i}_{j}", inside))
            print(f"buildings tile {i * cols + j + 1}/{rows * cols}: {len(els)}", flush=True)
            yield from els


def tile_buildings(s, w, n, e, name, inside, depth=0):
    """One tile's buildings. First ask the server for buildings inside residential areas (map_to_area). If a huge
    named area overlaps the tile that query times out on the public servers, so fall back to plain bounding-box
    queries on quarter tiles (cheap for Overpass) and keep only buildings inside our areas here, in Python."""
    bb = f"({s:.4f},{w:.4f},{n:.4f},{e:.4f})"
    if depth == 0:
        q = (f'[out:json][timeout:280];(way["landuse"="residential"]["name"]{bb};relation["landuse"="residential"]["name"]{bb};);'
             f'map_to_area->.r;way["building"](area.r);out geom;')
    else:
        q = f'[out:json][timeout:280];way["building"]{bb};out geom;'
    try:
        els = overpass(q, name if depth == 0 else f"{name}_plain", rounds=1 if depth < 2 else 2)["elements"]
        if depth == 0:
            yield from els
        else:
            yield from (el for el in els if el.get("geometry") and inside(geo.centroid(_pts(el["geometry"]))))
    except OverpassFailed:
        if depth >= 2:
            print(f"  {name} skipped: no server answered", flush=True)
            SKIPPED.append([round(s, 4), round(w, 4), round(n, 4), round(e, 4)])
            return
        print(f"  {name} too heavy, splitting into four plain queries", flush=True)
        ms, mw = (s + n) / 2, (w + e) / 2
        for k, (a, b, c, d) in enumerate([(s, w, ms, mw), (s, mw, ms, e), (ms, w, n, mw), (ms, mw, n, e)]):
            yield from tile_buildings(a, b, c, d, f"{name}_{k}", inside, depth + 1)


def main():
    s, w, n, e = BBOX
    bb = f"({s},{w},{n},{e})"
    areas = overpass(f'[out:json][timeout:280];(way["landuse"="residential"]["name"]{bb};relation["landuse"="residential"]["name"]{bb};);out geom;', "areas")
    feats = []
    for el in areas["elements"]:
        rings = ring_from_relation(el) if el["type"] == "relation" else [_pts(el["geometry"])]
        for r in rings:
            feats.append({"type": "Feature", "properties": {"osm": f"{el['type']}/{el['id']}", "name": el["tags"]["name"]},
                          "geometry": {"type": "Polygon", "coordinates": [r]}})
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "osm_areas.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    print("areas", len(feats))

    bf, seen = [], set()
    inside = in_areas([f["geometry"]["coordinates"][0] for f in feats])
    for el in building_elements(s, w, n, e, inside):
        if "geometry" not in el or el["id"] in seen:
            continue
        seen.add(el["id"])
        r = _pts(el["geometry"])
        if r[0] != r[-1]:
            r.append(r[0])
        bf.append({"type": "Feature", "properties": {"osm": el["id"], "h": height_of(el.get("tags", {}))},
                   "geometry": {"type": "Polygon", "coordinates": [r]}})
    (OUT / "osm_buildings.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": bf}))
    print("buildings", len(bf))
    if SKIPPED:
        (OUT / "osm_skipped_tiles.json").write_text(json.dumps(SKIPPED))
        print("tiles skipped (rerun later to fill them in):", len(SKIPPED), SKIPPED)


POI_QUERY = """[out:json][timeout:280];(
  way["leisure"="park"]{bb};relation["leisure"="park"]{bb};node["leisure"="park"]{bb};
  node["railway"="station"]{bb};node["station"="subway"]{bb};node["railway"="halt"]{bb};
  node["amenity"="school"]{bb};way["amenity"="school"]{bb};
  node["amenity"="hospital"]{bb};way["amenity"="hospital"]{bb};
  node["shop"="mall"]{bb};way["shop"="mall"]{bb};way["shop"="supermarket"]{bb};node["shop"="supermarket"]{bb};
);out center tags;"""


def poi_kind(t):
    if t.get("leisure") == "park":
        return "park"
    if t.get("station") == "subway" or "metro" in (t.get("name") or "").lower() or t.get("subway") == "yes":
        return "metro"
    if t.get("railway") in ("station", "halt"):
        return "rail"
    if t.get("amenity") in ("school", "hospital"):
        return t["amenity"]
    if t.get("shop") in ("mall", "supermarket"):
        return "shopping"
    return None


def fetch_pois():
    s, w, n, e = BBOX
    data = overpass(POI_QUERY.replace("{bb}", f"({s},{w},{n},{e})"), "pois")
    out = []
    for el in data["elements"]:
        c = el.get("center") or ({"lat": el["lat"], "lon": el["lon"]} if "lat" in el else None)
        k = poi_kind(el.get("tags", {}))
        if c and k:
            out.append({"k": k, "name": el.get("tags", {}).get("name"), "lng": round(c["lon"], 5), "lat": round(c["lat"], 5)})
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "osm_pois.json").write_text(json.dumps(out))
    from collections import Counter
    print("pois", Counter(p["k"] for p in out))


if __name__ == "__main__":
    if "pois" in sys.argv:
        fetch_pois()
    else:
        main()
        fetch_pois()
