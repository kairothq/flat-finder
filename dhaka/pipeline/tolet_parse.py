"""Parse The Tolet (thetolet.com) list pages into listing records.

Only property facts are kept: id, link, area, sub-area, category, kind, beds, baths, rent and
the month it is offered from. Owner names and phone numbers are behind a login on the site and
are never fetched or stored.
"""
import html as htmllib
import re

CARD = re.compile(r'<div class="card mb-3 card-link">(.*?)(?=<div class="card mb-3 card-link">|\Z)', re.S)
LINK = re.compile(r'href="(https://www\.thetolet\.com/bd/property-post/([a-z0-9-]+)/([a-z0-9-]+)/(\d+)/([a-z-]+))"')
TITLE = re.compile(r"<h3[^>]*>(.*?)</h3>", re.S)
SUBTITLE = re.compile(r"<h4[^>]*>(.*?)</h4>", re.S)
BEDS = re.compile(r"Bed:\s*(\d+)\s*,\s*Bath:\s*(\d+)")
RENT = re.compile(r"Rent\s*:\s*(.*?)</p>", re.S)
MONTH = re.compile(r'title="to-let from : ([A-Za-z]+)"')

# Card titles look like "Family Flat Rent", "Bachelor Seat Rent", "Sublet Room Rent".
KINDS = ("flat", "room", "seat", "house", "duplex", "office", "shop", "hostel", "garage", "plot")


def _text(s):
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def parse_rent(s):
    """'17000 BDT' -> 17000; 'Negotiable' or anything without digits -> None."""
    t = _text(s).replace(",", "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:BDT|Tk|৳)?", t, re.I)
    return int(float(m.group(1))) if m else None


def kind_of(title):
    t = (title or "").lower()
    for k in KINDS:
        if re.search(r"\b" + k + r"\b", t):
            return k
    return "other"


def parse_cards(html):
    out = []
    for block in CARD.findall(html or ""):
        m = LINK.search(block)
        if not m:
            continue
        url, division_slug, area_slug, pid, category = m.groups()
        title = _text(TITLE.search(block).group(1)) if TITLE.search(block) else ""
        sub = _text(SUBTITLE.search(block).group(1)) if SUBTITLE.search(block) else ""
        parts = [p.strip() for p in sub.split(",") if p.strip()]
        if len(parts) > 1 and parts[-1].lower() == division_slug.replace("-", " "):
            parts.pop()  # "Rampura, Dhaka": no sub-area given, only area and district
        area = parts[-1] if parts else ""
        sub_area = ", ".join(parts[:-1])
        bb = BEDS.search(block)
        rent = RENT.search(block)
        month = MONTH.search(block)
        out.append({
            "id": int(pid),
            "url": url,
            "area_slug": area_slug,
            "area": area.strip() or sub.strip(),
            "sub_area": sub_area.strip() or None,
            "category": category,
            "title": title,
            "kind": kind_of(title),
            "beds": int(bb.group(1)) if bb else None,
            "baths": int(bb.group(2)) if bb else None,
            "rent": parse_rent(rent.group(1)) if rent else None,
            "from_month": month.group(1) if month else None,
        })
    return out


def area_links(html, division="dhaka", district="dhaka"):
    """Area list pages linked from a district page, e.g. .../property-area/dhaka/dhaka/rampura."""
    pat = r"https://www\.thetolet\.com/bd/property-area/%s/%s/([a-z0-9-]+)" % (division, district)
    return sorted(set(re.findall(pat, html or "")))
