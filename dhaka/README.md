# Flat Finder: Dhaka

A Dhaka-only copy of Flat Finder. Every Dhaka neighbourhood on one night map, with the median rent of family flats by bedroom count, what is nearby, and the buildings around it. Every number links to where it came from. The Gurugram site in the repository root is untouched.

## How it differs from Gurugram

No Bangladeshi portal publishes housing projects with floor plans the way Magicbricks does for Gurugram. So Dhaka is built from what is open:

| | Gurugram | Dhaka |
|---|---|---|
| One map entry is | a housing society | a neighbourhood (The Tolet's "sub area") |
| Rent per bedroom count | Magicbricks listings | [The Tolet](https://www.thetolet.com/bd) family-flat listings from the last year |
| Buy prices | yes | no: The Tolet is rent-only |
| Bedroom sizes, home sizes | floor plans, brochures, HRERA | not published, so never shown as a match |
| Amenities, ratings, reviews | Magicbricks | not published |
| Nearby park, school, hospital, rail, metro, shops | OpenStreetMap | Overture Maps places (open data, partly from OpenStreetMap) |
| Building shapes | OpenStreetMap | Overture Maps buildings within 250 m of the neighbourhood's point |
| Currency | ₹ | ৳ |

A neighbourhood sits on its place point from Overture Maps divisions (built from OpenStreetMap). One that is not on the map yet sits on a small ring around its thana's point, says "approximate" on its card, and gets no distances or buildings. Rents outside ৳3,000 to ৳15 lakh a month are treated as typos and left out, and the card says how many.

The Tolet's robots.txt allows crawling. The crawler reads list pages only, one request a second, never logs in, and keeps no owner names or phone numbers.

## Run it

```bash
cd dhaka/pipeline
python3 tolet_crawl.py dhaka                                         # list pages, cached and resumable
uv run --with pyarrow python overture_places.py dhaka                 # neighbourhood names: a few MB of range reads
uv run --with pyarrow python overture_fetch.py pois dhaka             # parks, schools, hospitals, rail, metro, shops
python3 build_tolet_city.py dhaka                                    # -> dhaka/web/public/data/
uv run --with pyarrow --with shapely python overture_fetch.py buildings dhaka   # footprints near each entry
python3 build_tolet_city.py dhaka                                    # again, to draw them

cd ../web && npm install && npm run dev                              # http://localhost:5173
```

`min_id` in `dhaka/data/cities.json` is the oldest listing id used. The Tolet's ids rise with the posting date; id 120000 was posted around 30 Dec 2025. Move it forward to keep the rents to the last year.

Tests: `cd dhaka/pipeline && python3 -m pytest -q` and `cd dhaka/web && npx vitest run src`.

## Downloads, connector, terminal

- `/data/dhaka-societies.csv`: one row per neighbourhood with its median rent for 1 to 6 bedrooms.
- `/data/dhaka-units.csv`: one row per neighbourhood and bedroom count, with listing count and range.
- The MCP connector is at `/mcp` once deployed (Cloudflare Pages project `flat-finder-dhaka`). Rents are in taka.
- `node dhaka/cli/flatfinder.mjs --bhk 2,3 --max-rent 25k` searches from a terminal (rent only).

## Sources

The Tolet (rental listings), Overture Maps Foundation (divisions, places and buildings; OpenStreetMap contributors, ODbL; CDLA Permissive 2.0), OpenFreeMap and Esri World Imagery (basemap).
