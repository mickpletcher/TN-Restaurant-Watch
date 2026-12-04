"""Build the public workbook from reviewed, normalized restaurant records."""
import csv
import json
from collections import defaultdict
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

HEADERS = ("Restaurant", "Address", "Latest recorded date", "Latest score",
           "Total recorded inspections", "Confirmed failures requiring reinspection",
           "Completed reinspections", "Unverified original outcomes", "Earliest recorded date")
DETAIL = ("Restaurant", "Address", "Inspection date", "Inspection type", "Score",
          "Violation count", "Violations", "Failed", "Follow-up required", "Source report")

def summarize(records):
    """Aggregate distinct inspections by stable permit; retain uncertainty."""
    sites = defaultdict(list)
    for row in records:
        sites[row["permit_id"]].append(row)
    for rows in sites.values():
        rows.sort(key=lambda r: r["date"])
        first, last = rows[0]["date"], rows[-1]["date"]
        latest = [r for r in rows if r["date"] == last]
        scores = {r.get("score") for r in latest}
        score = scores.pop() if len(scores) == 1 else None
        current = rows[-1]
        followups, failed, unknown = 0, 0, 0
        for row in rows:
            if row.get("completed_reinspection") is True:
                followups += 1
            elif row.get("completed_reinspection") is None:
                unknown += 1
            elif row.get("failed") is False or row.get("follow_up_required") is False:
                continue
            elif row.get("failed") is True and row.get("follow_up_required") is True and row.get("status_evidence_url"):
                failed += 1
            else:
                unknown += 1
        yield (current["restaurant"], current["address"], last, score,
               len(rows), failed, followups, unknown, first)

def csv_records(path, permits):
    """Load sample CSV and a verified source-URL to permit-ID mapping."""
    with path.open(encoding="utf-8", newline="") as stream:
        yield from (dict(row, permit_id=permits[row["source"]], score=int(row["score"]),
                         violation_count=int(row["violation_count"]),
                         completed_reinspection=True if row["type"].casefold() in {"follow-up", "reinspection"}
                         else False if row["type"].casefold() in {"routine", "complete", "complaint"} else None)
                    for row in csv.DictReader(stream))

def export(records, path: Path, *, scope: str, checked_windows=(), notes=(),
           monthly_start=None, monthly_stop=None):
    """Render reviewed records, optionally showing only the requested month in Details."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    unique = {}
    for r in records:
        identity = r["source"]
        if identity in unique and unique[identity] != r:
            raise ValueError(f"Conflicting records for {identity}")
        url = urlsplit(r["source"])
        if (url.scheme, url.hostname) != ("https", "inspections.myhealthdepartment.com"):
            raise ValueError("Unexpected source report host")
        unique[identity] = r
    all_rows = list(unique.values())
    if (monthly_start is None) != (monthly_stop is None) or (
            monthly_start is not None and monthly_start >= monthly_stop):
        raise ValueError("Supply both month endpoints in ascending order")
    details = ([r for r in all_rows if monthly_start <= r["date"] < monthly_stop]
               if monthly_start is not None else all_rows)
    book = Workbook()
    summary = book.active
    summary.title = "Restaurant Summary"
    history = book.create_sheet("Inspection Detail")
    coverage = book.create_sheet("Coverage")

    def append(sheet, values):
        sheet.append(tuple("" if v is None else v for v in values))
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"  # Treat inspector and restaurant text as literal.
    append(summary, HEADERS)
    for line in sorted(summarize(all_rows), key=lambda r: (r[0].casefold(), r[1])):
        append(summary, line)
    append(history, DETAIL)
    for r in sorted(details, key=lambda x: (x["date"], x["restaurant"], x["source"])):
        findings = json.loads(r["violations"]) if isinstance(r["violations"], str) else r["violations"]
        text = "\n".join(f'{v["code"]}: {v["description"]}' +
                          (f' ({v["inspector_note"]})' if v.get("inspector_note") else "") for v in findings)
        append(history, (r["restaurant"], r["address"], r["date"], r["type"], r["score"],
                         r["violation_count"], text,
                         {True:"Yes", False:"No"}.get(r.get("failed"),"Unverified"),
                         {True:"Yes", False:"No"}.get(r.get("follow_up_required"),"Unverified"), r["source"]))
        history.cell(history.max_row, 10).hyperlink = r["source"]
    append(coverage, ("Scope", scope))
    append(coverage, ("Historical records in summary", len(all_rows)))
    append(coverage, ("Records on inspection detail tab", len(details)))
    if monthly_start is not None:
        append(coverage, ("Detail period (end exclusive)", f"{monthly_start} to {monthly_stop}"))
    for start, stop, status in checked_windows:
        append(coverage, ("Checked window (end exclusive)", f"{start} to {stop}", status))
    for n in notes:
        append(coverage, ("Note", n))
    append(coverage, ("Counting rule", "Follow-ups are included in total inspections. A confirmed failure needs agency evidence for failure and a required reinspection."))
    for sheet in (summary, history, coverage):
        sheet.freeze_panes = "B2"
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        for col in sheet.columns:
            width = max((len(str(c.value or "")) for c in col), default=10)
            sheet.column_dimensions[col[0].column_letter].width = min(65, max(15, width + 2))
    summary.auto_filter.ref = summary.dimensions
    history.auto_filter.ref = history.dimensions
    with NamedTemporaryFile(dir=path.parent, suffix=".xlsx", delete=False) as f:
        temp = Path(f.name)
    try:
        book.save(temp)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
