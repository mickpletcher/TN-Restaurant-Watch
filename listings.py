"""Read rendered inspection listings and validate monotonic Load More results."""
from dataclasses import dataclass
from datetime import date, datetime
from urllib.parse import parse_qs, urljoin, urlsplit
from uuid import UUID
from report import Tree, clean, get

LISTING = "https://inspections.myhealthdepartment.com/tennessee/"

@dataclass(frozen=True)
class Listing:
    id: str
    permit_id: str
    date: date
    url: str
    inspection_type: str
    name: str

def link_id(node, path, selector):
    url = urljoin(LISTING, node.attrs.get("href", ""))
    parts = urlsplit(url)
    if (parts.scheme, parts.netloc, parts.path) != (
            "https", "inspections.myhealthdepartment.com", "/tennessee/" + path + "/"):
        raise ValueError(f"Unexpected source link: {url}")
    values = parse_qs(parts.query).get(selector, ())
    if len(values) != 1:
        raise ValueError(f"Missing or duplicate source link ID: {selector}")
    return str(UUID(values[0])), url

def parse_listing(html):
    root = Tree(html).root
    panel = get(root.nodes("section---establishment-list"), "inspection listing")
    rows = []
    for card in panel.nodes("flex-row"):
        links = list(card.nodes("view-inspections-button", "a"))
        if not links:
            continue
        iid, url = link_id(get(links,"inspection link"), "inspection", "inspectionID")
        name = get(card.nodes("establishment-list-name"), "establishment title")
        permit, _ = link_id(get(name.nodes(tag="a"), "permit link"), "permit", "permitID")
        timestamp = get(card.nodes("recent-estabishment-inspection-date"), "inspection date")
        raw_date = clean(timestamp.text()).partition("|")[0].strip()
        day = datetime.strptime(raw_date, "%B %d, %Y").date()
        label = clean(get(card.nodes("recent-establishment-inspection"), "inspection label").text())
        rows.append(Listing(iid, permit, day, url, label, clean(name.text())))
    if not rows and clean(panel.text()).casefold() != "no results found":
        raise ValueError("The source did not report a valid empty result")
    unique = {}
    for row in rows:
        if row.id in unique and unique[row.id] != row:
            raise ValueError("Conflicting data for a repeated inspection ID")
        unique[row.id] = row
    return list(unique.values())

def check_page(rows, prior, window, *, terminal=False):
    """Ready only when accumulated pagination adds genuinely new rows."""
    start, stop = window
    if any(not start <= r.date < stop for r in rows):
        raise ValueError("Source returned reports outside the requested date window")
    if prior and (list(rows[:len(prior)]) != list(prior) or (len(rows) == len(prior) and not terminal)):
        raise ValueError("Load More did not append a distinct, consistent page")
    return list(rows)
