import json
import build_city
import geo


def area(name, center, r=150):
    return {"type": "Feature", "properties": {"osm": "way/" + name, "name": name},
            "geometry": {"type": "Polygon", "coordinates": [geo.circle(center, r)]}}


def test_match_area_inside_and_by_name():
    areas = [area("Heritage One", (77.0891, 28.4027)), area("Skyon", (77.0966, 28.3995))]
    g = build_city.Grid(areas, lambda a: geo.centroid(a["geometry"]["coordinates"][0]))
    p = {"name": "Conscient Heritage One", "lng": 77.0893, "lat": 28.4030}
    assert build_city.match_area(p, g)["properties"]["name"] == "Heritage One"
    near = {"name": "Ireo Skyon", "lng": 77.0966 + 0.0025, "lat": 28.3995}  # ~245 m east, outside
    assert build_city.match_area(near, g)["properties"]["name"] == "Skyon"
    far = {"name": "Random Homes", "lng": 77.2, "lat": 28.5}
    assert build_city.match_area(far, g) is None


def test_dedupe_merges_phases_close_by():
    a = {"name": "Heritage One", "lng": 77.0890, "lat": 28.4034, "url": "a"}
    b = {"name": "Heritage One", "lng": 77.0891, "lat": 28.4021, "url": "b"}
    c = {"name": "Heritage One", "lng": 77.2, "lat": 28.5, "url": "c"}
    out = build_city.dedupe([a, b, c])
    assert len(out) == 2 and out[0]["merged"] == ["b"]


def test_kind_of():
    assert build_city.kind_of({"config_text": "2, 3, 4 BHK Multistorey Apartments"}) == "apartment"
    assert build_city.kind_of({"config_text": "Residential Plot"}) == "plot"
    assert build_city.kind_of({"config_text": "4 BHK Villa"}) == "villa"


def test_neighbourhood_sized_area_is_not_a_society_site():
    big = area("DLF Phase 4", (77.08, 28.46), r=700)  # ~1.5 km2
    g = build_city.Grid([big], lambda a: geo.centroid(a["geometry"]["coordinates"][0]))
    p = {"name": "Some Apartments", "lng": 77.08, "lat": 28.46, "acres": 5}
    assert build_city.match_area(p, g) is None


def test_kind_from_unit_codes_when_text_missing():
    assert build_city.kind_of({"configs": {"units": [{"kind": "10000"}]}}) == "plot"
    assert build_city.kind_of({"configs": {"units": [{"kind": "10008"}, {"kind": "10002"}]}}) == "apartment"
    assert build_city.kind_of({}) == "apartment~"


def test_kind_from_card_type_codes():
    assert build_city.kind_of({"type_codes": ["10000"]}) == "plot"
    assert build_city.kind_of({"card_units": [{"kind": "10003", "bhk": 3, "sqft": 1900.0}]}) == "builder floor"


def test_infer_kind_from_name():
    assert build_city.kind_of({"name": "Sai Ram Apartment"}) == "apartment~"
    assert build_city.kind_of({"name": "Rzone Land Plot"}) == "plot~"
    assert build_city.kind_of({"name": "Emaar Business District 114"}) == "commercial~"
    assert build_city.kind_of({"name": "Ashiana Villas"}) == "villa~"


def test_match_verified_needs_whole_name_and_sector():
    ps = [{"mb_id": 1, "name": "M3M", "locality": "Sector 65"},
          {"mb_id": 2, "name": "M3M Heights", "locality": "Sector 65"},
          {"mb_id": 3, "name": "M3M St Andrews at SCDA", "locality": "Sector 113"},
          {"mb_id": 4, "name": "M3M St. Andrews", "locality": "Sector 65"}]
    assert build_city.match_verified({"match": ["M3M Heights"], "sector": "65"}, ps)["mb_id"] == 2
    assert build_city.match_verified({"match": ["M3M St Andrews"], "sector": "65"}, ps)["mb_id"] == 4
    assert build_city.match_verified({"match": ["M3M Heights"], "sector": "65"}, ps, taken={2}) is None


def test_write_split_keeps_a_small_city_in_one_file(tmp_path):
    p = tmp_path / "g.json"
    (tmp_path / "g-1.json").write_text("{}")  # left over from an earlier, bigger build
    assert build_city.write_split(p, {"city": 1, "societies": [1, 2], "events": []}, ["societies", "events"]) == 1
    assert json.loads(p.read_text()) == {"city": 1, "societies": [1, 2], "events": []}
    assert not (tmp_path / "g-1.json").exists()


def test_write_split_spills_lists_into_parts_in_order(tmp_path):
    p = tmp_path / "h.json"
    doc = {"city": {"id": "h"}, "societies": [{"id": i, "pad": "x" * 40} for i in range(10)], "events": ["e"] * 3}
    n = build_city.write_split(p, doc, ["societies", "events"], limit=300)
    parts = [json.loads(build_city.part_path(p, k).read_text()) for k in range(n)]
    assert n > 1 and parts[0]["parts"] == n and parts[0]["city"] == {"id": "h"}
    assert "parts" not in parts[1] and "city" not in parts[1]
    assert [s["id"] for part in parts for s in part["societies"]] == list(range(10))
    assert sum(len(part["events"]) for part in parts) == 3
    assert all(len(build_city.part_path(p, k).read_text()) <= 300 for k in range(1, n))


def test_details_buckets_by_society_number():
    details = {f"s{i}": {"description": "y" * 50} for i in range(100, 120)}
    assert len(build_city.details_buckets(details)) == 1
    buckets = build_city.details_buckets(details, limit=400)
    n = len(buckets)
    assert n > 1 and all(int(sid[1:]) % n == k for k, b in enumerate(buckets) for sid in b)
    assert sum(len(b) for b in buckets) == 20


def test_small_buildings_are_drawn_as_one_low_block():
    assert build_city.is_small({"units": 28})
    assert build_city.is_small({})  # nothing listed about size
    assert not build_city.is_small({"units": 400})
    assert not build_city.is_small({"acres": 5})
    assert not build_city.is_small({"units": 30, "towers": 3})
    s = {"id": "s1", "kind": "apartment", "lng": 78.4, "lat": 17.4, "units": 20}
    feats, shape = build_city.shapes_for(s, None, build_city.Grid([], lambda b: b["_c"]), 0)
    assert shape == "generated" and [f["properties"]["role"] for f in feats] == ["site", "bld"]
    assert feats[1]["properties"]["h"] == build_city.SMALL_H


def test_ambient_events_keeps_verified_first_and_caps_the_list():
    evs = [{"sid": f"s{i}", "step": "x"} for i in range(1000)] + [{"sid": "s9", "step": "v", "verified": True}]
    out = build_city.ambient_events(evs, n=50)
    assert len(out) == 50 and out[0]["verified"]


def test_compact_units_drops_the_repeated_project_link():
    s = {"url": "https://mb/p", "unit_types": [{"label": "2 BHK", "source": "https://mb/p", "page": None},
                                               {"label": "3 BHK", "source": "https://brochure.pdf", "page": "12"}]}
    build_city.compact_units(s)
    assert s["unit_types"] == [{"label": "2 BHK"}, {"label": "3 BHK", "source": "https://brochure.pdf", "page": "12"}]
