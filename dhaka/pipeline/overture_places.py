"""Named places (neighbourhoods, localities) inside a city bbox from Overture Maps divisions.

usage: python overture_places.py <city> [release]  -> out/<city>/places.json

Overture's divisions are built largely from OpenStreetMap (ODbL). The file is one large
parquet on S3; this reads only its footer and the row groups whose bbox statistics overlap the
city, with HTTP range requests (a few MB), so no Overpass server and no extra libraries but pyarrow.
"""
import io
import json
import pathlib
import re
import sys
import urllib.request

ROOT = pathlib.Path(__file__).parent
CITIES = json.loads((ROOT.parent / "data" / "cities.json").read_text())
CITY = next((a for a in sys.argv[1:] if a in CITIES), "dhaka")
RELEASE = next((a for a in sys.argv[1:] if re.match(r"\d{4}-\d{2}-\d{2}\.\d+$", a)), "2026-11-18.0")
BUCKET = "https://overturemaps-us-west-2.s3.us-west-2.amazonaws.com"
PREFIX = f"release/{RELEASE}/theme=divisions/type=division/"
KEEP = {"neighborhood", "microhood", "macrohood", "locality", "localadmin", "borough"}


class RangeFile(io.RawIOBase):
    """A seekable read-only file over HTTP range requests."""

    def __init__(self, url):
        self.url, self.pos, self.fetched = url, 0, 0
        head = urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=60)
        self.size = int(head.headers["Content-Length"])

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, whence=0):
        self.pos = off if whence == 0 else self.pos + off if whence == 1 else self.size + off
        return self.pos

    def read(self, n=-1):
        if n is None or n < 0:
            n = self.size - self.pos
        if n == 0 or self.pos >= self.size:
            return b""
        end = min(self.size, self.pos + n) - 1
        req = urllib.request.Request(self.url, headers={"Range": f"bytes={self.pos}-{end}"})
        data = urllib.request.urlopen(req, timeout=300).read()
        self.pos += len(data)
        self.fetched += len(data)
        return data

    def readinto(self, b):
        d = self.read(len(b))
        b[: len(d)] = d
        return len(d)


def parquet_keys():
    xml = urllib.request.urlopen(f"{BUCKET}/?list-type=2&prefix={PREFIX}", timeout=60).read().decode()
    return re.findall(r"<Key>([^<]+\.parquet)</Key>", xml)


def places(bbox):
    import pyarrow.parquet as pq  # only this step needs it: uv run --with pyarrow python overture_places.py

    s, w, n, e = bbox
    out = []
    for key in parquet_keys():
        f = RangeFile(f"{BUCKET}/{key}")
        pf = pq.ParquetFile(f)
        md = pf.metadata
        col = {md.schema.column(i).path: i for i in range(md.num_columns)}
        for rg in range(md.num_row_groups):
            r = md.row_group(rg)
            st = lambda c: r.column(col[c]).statistics  # noqa: E731
            if st("bbox.xmax").min > e or st("bbox.xmin").max < w or st("bbox.ymax").min > n or st("bbox.ymin").max < s:
                continue
            for x in pf.read_row_group(rg, columns=["id", "subtype", "class", "names", "bbox"]).to_pylist():
                b = x["bbox"]
                if x["subtype"] not in KEEP or not (b["xmin"] >= w and b["xmax"] <= e and b["ymin"] >= s and b["ymax"] <= n):
                    continue
                names = x["names"] or {}
                common = dict(names.get("common") or [])
                out.append({"id": x["id"], "subtype": x["subtype"], "name": common.get("en") or names.get("primary"),
                            "name_local": names.get("primary"), "lat": round((b["ymin"] + b["ymax"]) / 2, 6),
                            "lng": round((b["xmin"] + b["xmax"]) / 2, 6)})
        print(key.rsplit("/", 1)[-1], "read", f.fetched // 1_000_000, "MB", flush=True)
    return out


if __name__ == "__main__":
    s, w, n, e = CITIES[CITY]["bbox"]
    pad = 0.08  # take a margin: listings on the city's edge still need a place to sit on
    rows = places((s - pad, w - pad, n + pad, e + pad))
    dest = ROOT / "out" / CITY / "places.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps({"source": f"Overture Maps divisions {RELEASE} (OpenStreetMap contributors, ODbL)",
                                "places": rows}, indent=0, ensure_ascii=False))
    print(len(rows), "places ->", dest)
