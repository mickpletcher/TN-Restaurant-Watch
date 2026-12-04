"""Import a reviewed set of Tennessee restaurant inspection HTML captures to CSV."""
import argparse, csv, json, re, sys
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

PORTAL = "https://inspections.myhealthdepartment.com/tennessee/inspection/?inspectionID="
FIELDS = ("restaurant", "address", "date", "type", "score", "violation_count",
          "violations", "source")
VOID = set("area base br col embed hr img input link meta param source track wbr".split())

@dataclass
class Node:
    tag: str
    attrs: dict = field(default_factory=dict)
    parts: list = field(default_factory=list)

    def nodes(self, cls=None, tag=None):
        for node in self.parts:
            if isinstance(node, Node):
                if ((cls is None or cls in node.attrs.get("class", "").split())
                        and (tag is None or tag == node.tag)):
                    yield node
                yield from node.nodes(cls, tag)

    def text(self):
        if self.tag == "br":
            return "\n"
        return "".join(p.text() if isinstance(p, Node) else p for p in self.parts)

class Tree(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.root = Node("")
        self.stack = [self.root]
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.stack[-1].parts.append(node := Node(tag, dict(attrs)))
        if tag not in VOID:
            self.stack.append(node)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        self.stack[-1].parts.append(data)

def get(nodes, description):
    values = list(nodes)
    if len(values) != 1:
        raise ValueError(f"Expected exactly one {description}; found {len(values)}")
    return values[0]

def clean(text):
    return " ".join(text.split())

def parse(html):
    root = Tree(html).root
    profile = get(root.nodes("establishment-main-header-section"), "establishment header")
    entity = get(profile.nodes(tag="h1"), "establishment name")
    name = clean(entity.text())
    permit = get(entity.nodes(tag="a"), "permit link")
    permit_id = str(UUID(parse_qs(urlsplit(permit.attrs["href"]).query)["permitID"][0]))
    address = next((clean(n.text()) for n in profile.nodes(tag="div")
                    if not list(n.nodes()) and clean(n.text())), "")
    ins = get(root.nodes("section---inspection-area"), "inspection header")
    kind = clean(get(ins.nodes(tag="h1"), "inspection type").text())
    prefix, _, purpose = kind.partition(" | ")
    if prefix != "Food Service Establishment Inspection":
        raise ValueError(f"Unsupported report type: {kind}")
    score_text = clean(get(ins.nodes("inspection-score-v2"), "score").text())
    score_match = re.search(r"Score & Grade: (\d{1,3})\b", score_text)
    if not score_match or not 0 <= int(score_match[1]) <= 100:
        raise ValueError("Missing or invalid inspection score")
    date_match = re.search(r"\b[A-Za-z]+ \d{1,2}, \d{4}\b", clean(ins.text()))
    if not date_match or not name or not address:
        raise ValueError("Missing inspection date, location or establishment name")
    date = datetime.strptime(date_match[0], "%B %d, %Y").date().isoformat()
    pdf = get((n for n in ins.nodes(tag="a") if clean(n.text()) == "View Original Inspection PDF"), "source PDF link")
    inspection_id = str(UUID(parse_qs(urlsplit(pdf.attrs["href"]).query)["pKey"][0].split(",")[0]))
    rows = list(root.nodes("inspection-line-item-detail"))
    if not rows:
        raise ValueError("No inspection checklist rows found")
    notes = defaultdict(deque)
    note_section = get((n for n in root.nodes("section") if any(
        clean(h.text()) == "Observations & Corrective Actions" for h in n.nodes("observations-header")
    )), "corrective action section")
    for line in get(note_section.nodes("observations-text"), "corrective action text").text().splitlines():
        match = re.fullmatch(r"\s*(\d+):\s*(.*?)\s*", line)
        if match and match[2]:
            notes[int(match[1])].append(clean(match[2]))
    violations = []
    for row in rows:
        is_out = bool(list(row.nodes("out-label", "span")))
        is_in = bool(list(row.nodes("in-label", "span"))) and bool(list(row.nodes("compliant", "span")))
        if is_out == is_in:
            raise ValueError("Missing or contradictory checklist status")
        if is_in:
            continue
        desc = clean(get(row.nodes("text-block-11"), "OUT item description").text())
        match = re.fullmatch(r"(\d+)\s+(.+)", desc)
        if not match:
            raise ValueError(f"Unrecognized OUT item: {desc}")
        queue = notes[int(match[1])]
        violations.append({"code": int(match[1]), "description": match[2],
                           "inspector_note": queue.popleft() if queue else None})
    return permit_id, inspection_id, dict(zip(FIELDS, (name, address, date, purpose,
        int(score_match[1]), len(violations), json.dumps(violations, ensure_ascii=False),
        PORTAL + inspection_id.upper())))

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--permits", required=True, type=Path, help="Text file, one reviewed restaurant permit UUID per line.")
    ap.add_argument("--output", required=True, type=Path)
    ap.add_argument("html", nargs="+", type=Path)
    args = ap.parse_args(argv)
    temp = None
    try:
        allowed = {str(UUID(line.strip())) for line in args.permits.read_text().splitlines() if line.strip()}
        if not allowed:
            raise ValueError("Permit allowlist is empty")
        records = {}
        for path in args.html:
            permit, inspection, record = parse(path.read_text(encoding="utf-8"))
            if permit not in allowed:
                raise ValueError(f"{path.name}: permit is not verified as a public restaurant")
            if inspection in records and records[inspection] != record:
                raise ValueError(f"{path.name}: conflicting capture for inspection {inspection}")
            records[inspection] = record
        with NamedTemporaryFile("w", dir=args.output.parent, delete=False, newline="", encoding="utf-8") as out:
            temp = Path(out.name)
            writer = csv.DictWriter(out, FIELDS)
            writer.writeheader()
            writer.writerows(sorted(records.values(), key=lambda r: (r["date"], r["restaurant"], r["source"])))
        temp.replace(args.output)
    except (OSError, ValueError, KeyError, IndexError) as err:
        if temp:
            temp.unlink(missing_ok=True)
        print(f"Report incomplete: {err}", file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
