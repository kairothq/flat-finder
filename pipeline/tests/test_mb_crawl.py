import mb_crawl

INDEX = [
    {"name": "Lake View Towers", "type_codes": ["10002"], "units": 400},
    {"name": "Palm Villas", "type_codes": ["10017"], "units": 60},
    {"name": "Small Residency", "units": 12},          # no portal type: treated as an apartment
    {"name": "Sai Nilayam"},                            # no unit count
    {"name": "Green Acres Plots", "type_codes": ["10000"], "units": 300},
    {"name": "Metro Business Hub", "type_codes": ["10007"]},
]


def names(ps):
    return [p["name"] for p in ps]


def test_select_keeps_everything_without_filters():
    assert mb_crawl.select(INDEX) == INDEX


def test_select_by_kind_drops_plots_and_commercial():
    homes = mb_crawl.select(INDEX, {"apartment", "villa", "builder floor"})
    assert names(homes) == ["Lake View Towers", "Palm Villas", "Small Residency", "Sai Nilayam"]


def test_select_by_min_units_skips_small_and_unknown():
    assert names(mb_crawl.select(INDEX, {"apartment", "villa"}, 50)) == ["Lake View Towers", "Palm Villas"]
