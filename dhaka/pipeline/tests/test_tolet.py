import pathlib

import build_tolet_city as b
import tolet_parse

FX = pathlib.Path(__file__).parent / "fixtures"


def read(name):
    return (FX / name).read_text(encoding="utf-8", errors="ignore")


def test_list_cards():
    cards = tolet_parse.parse_cards(read("tolet_list.html"))
    assert len(cards) == 12
    c = cards[0]
    assert c["id"] == 203412 and c["category"] == "bachelor" and c["kind"] == "seat"
    assert c["area"] == "Rampura" and c["sub_area"] == "Modhubag"
    assert c["beds"] == 1 and c["baths"] == 1 and c["rent"] == 4000
    assert c["url"] == "https://www.thetolet.com/bd/property-post/dhaka/rampura/203412/bachelor"


def test_first_page_and_missing_sub_area():
    cards = tolet_parse.parse_cards(read("tolet_area_page1.html"))
    assert len(cards) == 12
    flat = next(c for c in cards if c["id"] == 204044)
    assert (flat["kind"], flat["beds"], flat["rent"], flat["sub_area"]) == ("flat", 2, 17000, "East Rampura")
    bare = next(c for c in cards if c["id"] == 203473)  # subtitle "Rampura, Dhaka": no sub-area
    assert bare["area"] == "Rampura" and bare["sub_area"] is None


def test_no_contact_details_kept():
    for c in tolet_parse.parse_cards(read("tolet_area_page1.html")):
        assert set(c) == {"id", "url", "area_slug", "area", "sub_area", "category", "title", "kind", "beds", "baths", "rent", "from_month"}


def test_rent_parsing():
    assert tolet_parse.parse_rent("17,000 BDT") == 17000
    assert tolet_parse.parse_rent("Negotiable") is None


def test_area_links():
    html = '<a href="https://www.thetolet.com/bd/property-area/dhaka/dhaka/uttara-west">x</a>' * 2
    assert tolet_parse.area_links(html) == ["uttara-west"]


def test_spelling_tolerant_key():
    assert b.key("Hazipara") == b.key("Hajipara")
    assert b.key("Banasree") == b.key("Banashri")
    assert b.key("Hazaribag") == b.key("Hazaribagh")
    assert b.key("Bashundhara R/A") == b.key("Basundhara")
    assert b.key("Mirpur") != b.key("Mohammadpur")


def test_gazetteer_prefers_nearby_place():
    gaz = b.Gazetteer([
        {"id": "a", "subtype": "neighborhood", "name": "Paikpara", "lat": 23.79, "lng": 90.36},  # Mirpur
        {"id": "b", "subtype": "neighborhood", "name": "Paikpara", "lat": 23.62, "lng": 90.50},  # Narayanganj
    ])
    assert gaz.find("Paikpara", near=(23.80, 90.36))["id"] == "a"
    assert gaz.find("Paikpara", near=(23.63, 90.50))["id"] == "b"
    assert gaz.find("Paikpara", near=(23.95, 90.20)) is None  # nothing within the thana radius


def test_nearby_closest_and_count():
    pois = {"park": [{"name": "Near", "lat": 23.7800, "lng": 90.3600}, {"name": "Far", "lat": 23.7900, "lng": 90.3600}],
            "metro": [{"name": "Agargaon", "lat": 23.7780, "lng": 90.3799}]}
    n = b.nearby(23.7790, 90.3600, pois)
    assert n["park"]["name"] == "Near" and n["park"]["n"] == 1  # "Far" is 1.2 km away and n["park"]["m"] == 110
    assert n["metro"]["name"] == "Agargaon" and n["metro"]["n"] == 0


def test_metro_station_names():
    import overture_fetch as o
    row = lambda name, cat: {"names": {"primary": name}, "basic_category": cat, "confidence": 0.9,  # noqa: E731
                             "bbox": {"xmin": 90.35, "xmax": 90.35, "ymin": 23.76, "ymax": 23.76}}
    assert o.poi(row("Farmgate Metro Rail Station - ফার্মগেট মেট্রোরেল স্টেশন", "b2b_transportation_and_storage_service")) == \
        {"kind": "metro", "name": "Farmgate Metro Rail Station", "lat": 23.76, "lng": 90.35}
    assert o.poi(row("Cafe Metro", "restaurant")) is None
    assert o.poi(row("Kamalapur Railway Station", "train_station"))["kind"] == "rail"
