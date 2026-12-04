from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from openpyxl import load_workbook
from workbook import export, summarize

def record(n, kind="Routine", score=90, **kw):
    return dict(permit_id="permit-1", date=f"2026-11-{n:02}", restaurant="=fictional",
                address="10 Main Street", type=kind, score=score, violation_count=0, violations=[],
                completed_reinspection=(kind=="Follow-Up"),
                source=f"https://inspections.myhealthdepartment.com/tennessee/inspection/?inspectionID={n}", **kw)

class Workbooks(TestCase):
    def test_summary_and_literal_text(self):
        a = record(1, failed=True, follow_up_required=True, status_evidence_url="official")
        b = record(2, "Follow-Up", score=98)
        c = record(3)
        self.assertEqual(next(summarize([a,b,c]))[4:8], (3,1,1,1))
        with TemporaryDirectory() as d:
            p = Path(d) / "report.xlsx"
            export([a,b,c,b], p, scope="Synthetic pilot")
            book = load_workbook(p)
            self.assertEqual(book["Restaurant Summary"]["A2"].data_type, "s")
            self.assertEqual(book["Inspection Detail"].max_row, 4)
            self.assertEqual(book["Restaurant Summary"]["F2"].value, 1)
            self.assertEqual(book["Inspection Detail"]["J2"].hyperlink.target, a["source"])
            book.close()
    def test_same_day_scores_do_not_imply_order(self):
        a, b = record(1, score=80), record(2, score=95)
        b["date"] = a["date"]
        self.assertIsNone(next(summarize([a,b]))[3])
