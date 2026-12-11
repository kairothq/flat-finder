"""Nearby places and building outlines for a city from Overture Maps, by HTTP range reads.

usage: python overture_fetch.py pois <city>       -> out/<city>/pois.json       (parks, schools, hospitals, rail, shopping)
       python overture_fetch.py buildings <city>  -> out/<city>/buildings.json  (footprints near the map's entries)

Overture data is open (places: CDLA Permissive 2.0, buildings: ODbL, much of both from OpenStreetMap).
Only a file's footer and the row groups whose bbox statistics overlap the city are read. Contact
fields (phones, emails, websites) are never requested.
"""
import json
import pathlib
import re
import sys
import urllib.parse
import urllib.request

from overture_places import BUCKET, CITIES, RELEASE, ROOT, RangeFile

CITY = next((a for a in sys.argv[2:] if a in CITIES), "dhaka")
OUT = ROOT / "out" / CITY

# Overture basic_category -> the "nearby" kinds the site filters on
POI_KINDS = {
    "park": "park", "playground": "park", "garden": "park", "nature_reserve": "park",
    "school": "school", "primary_school": "school", "secondary_school": "school", "high_school": "school",
    "elementary_school": "school", "middle_school": "school", "preschool": "school",
    "hospital": "hospital", "medical_center": "hospital",
    "train_station": "rail", "railway_station": "rail", "metro_station": "metro", "light_rail_station": "metro",
    "subway_station": "metro", "shopping_mall": "shopping", "shopping_center": "shopping", "supermarket": "shopping",
    "grocery_store": "shopping", "department_store": "shopping",
}


def keys(theme):
    out, token = [], ""
    while True:
        url = f"{BUCKET}/?list-type=2&prefix=release/{RELEASE}/{theme}/" + (f"&continuation-token={urllib.parse.quote(token)}" if token else "")
        xml = urllib.request.urlopen(url, timeout=60).read().decode()
        out += re.findall(r"<Key>([^<]+\.parquet)</Key>", xml)
        m = re.search(r"<NextContinuationToken>([^<]+)</NextContinuationToken>", xml)
        if not m:
            return out
        token = m.group(1)


CACHE = ROOT / "cache" / "overture"


def index(theme, bbox):
    """{file key: [row groups overlapping bbox]}, from file footers; cached, since a theme can be 512 files."""
    import pyarrow.parquet as pq

    s, w, n, e = bbox
    f_idx = CACHE / f"{RELEASE}-{theme.replace('/', '_').replace('=', '-')}-{CITY}.json"
    if f_idx.exists():
        return json.loads(f_idx.read_text())
    out = {}
    for i, key in enumerate(keys(theme), 1):
        md = pq.ParquetFile(RangeFile(f"{BUCKET}/{key}")).metadata
        col = {md.schema.column(j).path: j for j in range(md.num_columns)}
        hits = []
        for rg in range(md.num_row_groups):
            r = md.row_group(rg)
            st = lambda c: r.column(col[c]).statistics  # noqa: E731
            if not (st("bbox.xmax").min > e or st("bbox.xmin").max < w or st("bbox.ymax").min > n or st("bbox.ymin").max < s):
                hits.append(rg)
        if hits:
            out[key] = hits
        if i % 50 == 0:
            print(f"{theme}: footers {i}, {len(out)} files overlap", flush=True)
    CACHE.mkdir(parents=True, exist_ok=True)
    f_idx.write_text(json.dumps(out))
    return out


def scan(theme, bbox, columns, keep, index_bbox=None):
    """Yield kept rows from every row group overlapping bbox (south, west, north, east)."""
    import pyarrow.parquet as pq

    s, w, n, e = bbox
    for i, (key, groups) in enumerate(index(theme, index_bbox or bbox).items(), 1):
        f = RangeFile(f"{BUCKET}/{key}")
        pf = pq.ParquetFile(f)
        hits = len(groups)
        for rg in groups:
            for x in pf.read_row_group(rg, columns=columns).to_pylist():
                b = x["bbox"]
                if b["xmin"] >= w and b["xmax"] <= e and b["ymin"] >= s and b["ymax"] <= n:
                    row = keep(x)
                    if row:
                        yield row
        print(f"{theme} file {i}: {hits} row groups, {f.fetched // 1_000_000} MB", flush=True)


# Dhaka's MRT stations are filed as train stations (one as freight); their names say what they are
METRO_NAME = re.compile(r"metro ?rail station|মেট্রো ?রেল স্টেশন|\bmrt\b.*station", re.I)


def poi(x):
    names = x.get("names") or {}
    if METRO_NAME.search(names.get("primary") or "") and (x.get("confidence") or 0) >= 0.5:
        b = x["bbox"]
        name = re.split(r"\s+[-–]\s+|\s+(?=[\u0980-\u09ff])", names["primary"])[0].strip()
        return {"kind": "metro", "name": name, "lat": round((b["ymin"] + b["ymax"]) / 2, 6), "lng": round((b["xmin"] + b["xmax"]) / 2, 6)}
    kind = POI_KINDS.get(x.get("basic_category") or "") or POI_KINDS.get((x.get("taxonomy") or {}).get("primary") or "")
    if not kind or (x.get("confidence") or 0) < 0.5:
        return None
    b, names = x["bbox"], x.get("names") or {}
    common = dict(names.get("common") or [])
    return {"kind": kind, "name": common.get("en") or names.get("primary"),
            "lat": round((b["ymin"] + b["ymax"]) / 2, 6), "lng": round((b["xmin"] + b["xmax"]) / 2, 6)}


def fetch_pois():
    s, w, n, e = CITIES[CITY]["bbox"]
    rows = list(scan("theme=places/type=place", (s - 0.03, w - 0.03, n + 0.03, e + 0.03),
                     ["names", "basic_category", "taxonomy", "confidence", "bbox"], poi))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "pois.json").write_text(json.dumps({"source": f"Overture Maps places {RELEASE} (CDLA Permissive 2.0)", "pois": rows},
                                              ensure_ascii=False, separators=(",", ":")))
    from collections import Counter
    print(len(rows), "places", Counter(r["kind"] for r in rows))


def fetch_buildings():
    """Footprints within 300 m of each map entry (run build_tolet_city.py first, then again after)."""
    import shapely  # uv run --with pyarrow --with shapely python overture_fetch.py buildings dhaka

    entries = json.loads((ROOT.parent / "web" / "public" / "data" / f"{CITY}.json").read_text())["societies"]
    pts = [(s["lat"], s["lng"]) for s in entries]
    lat0 = sum(p[0] for p in pts) / len(pts)
    dy, dx = 300 / 111_320, 300 / (111_320 * 0.92)
    cells = {(round(la / dy), round(lo / dx)) for la, lo in pts}

    def near(b):
        la, lo = (b["ymin"] + b["ymax"]) / 2, (b["xmin"] + b["xmax"]) / 2
        cy, cx = round(la / dy), round(lo / dx)
        return any((cy + i, cx + j) in cells for i in (-1, 0, 1) for j in (-1, 0, 1))

    def keep(x):
        if not near(x["bbox"]):
            return None
        g = shapely.from_wkb(x["geometry"])
        if g.geom_type == "MultiPolygon":
            g = max(g.geoms, key=lambda p: p.area)
        if g.geom_type != "Polygon":
            return None
        h = x.get("height") or (x.get("num_floors") or 0) * 3.2 or None
        return {"ring": [[round(a, 6), round(b, 6)] for a, b in g.exterior.coords], "h": round(h, 1) if h else None}

    la = [p[0] for p in pts]
    lo = [p[1] for p in pts]
    pad = 0.004
    rows = list(scan("theme=buildings/type=building", (min(la) - pad, min(lo) - pad, max(la) + pad, max(lo) + pad),
                     ["geometry", "height", "num_floors", "bbox"], keep, index_bbox=tuple(CITIES[CITY]["bbox"])))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "buildings.json").write_text(json.dumps({"source": f"Overture Maps buildings {RELEASE} (ODbL)", "buildings": rows},
                                                   separators=(",", ":")))
    print(len(rows), "buildings", "lat0", round(lat0, 3))


if __name__ == "__main__":
    {"pois": fetch_pois, "buildings": fetch_buildings,
     "index-buildings": lambda: print(len(index("theme=buildings/type=building", tuple(CITIES[CITY]["bbox"]))), "files")}[sys.argv[1]]()
