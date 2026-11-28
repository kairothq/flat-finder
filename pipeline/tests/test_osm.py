import osm_fetch


def g(*pts):
    return [{"lon": x, "lat": y} for x, y in pts]


def test_ring_from_relation_joins_reversed_segments():
    el = {"members": [
        {"role": "outer", "geometry": g((0, 0), (1, 0), (1, 1))},
        {"role": "outer", "geometry": g((0, 0), (0, 1), (1, 1))},  # reversed direction
        {"role": "inner", "geometry": g((0.2, 0.2), (0.3, 0.2))},
    ]}
    rings = osm_fetch.ring_from_relation(el)
    assert len(rings) == 1
    assert rings[0][0] == rings[0][-1] and len(rings[0]) == 5


def test_height_of():
    assert osm_fetch.height_of({"height": "60 m"}) == 60
    assert osm_fetch.height_of({"building:levels": "10"}) == 32
    assert osm_fetch.height_of({}) is None


def test_building_tiles_one_query_for_a_small_city_and_a_grid_for_a_big_one():
    assert osm_fetch.building_tiles(28.33, 76.88, 28.55, 77.16) == [("buildings", "(28.33,76.88,28.55,77.16)")]
    tiles = osm_fetch.building_tiles(17.20, 78.20, 17.62, 78.68)
    assert [n for n, _ in tiles] == ["buildings_0_0", "buildings_0_1", "buildings_1_0", "buildings_1_1"]
    assert tiles[0][1] == "(17.20000,78.20000,17.41000,78.44000)" and tiles[3][1] == "(17.41000,78.44000,17.62000,78.68000)"


def test_add_buildings_keeps_a_building_on_a_tile_edge_once():
    way = {"id": 7, "geometry": g((0, 0), (1, 0), (1, 1))}
    bf, seen = [], set()
    osm_fetch._add_buildings({"elements": [way, {"id": 8}]}, bf, seen)
    osm_fetch._add_buildings({"elements": [way]}, bf, seen)
    assert [f["properties"]["osm"] for f in bf] == [7]
    assert bf[0]["geometry"]["coordinates"][0][0] == bf[0]["geometry"]["coordinates"][0][-1]
