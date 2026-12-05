"""Integration regression in GitHub Actions, using a disposable MySQL 8 database."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from openpyxl import load_workbook
from monthly import main
from report import parse

@skipUnless(os.getenv("TN_RW_MYSQL_TEST") == "1", "Disposable MySQL integration only")
class MySQLIntegration(TestCase):
    def setUp(self):
        import mysql.connector
        self.assertEqual(os.environ["MYSQL_DATABASE"], "restaurantwatch_test")
        self.conn = mysql.connector.connect(
            host=os.environ["MYSQL_HOST"],user=os.environ["MYSQL_USER"],
            password=os.environ["MYSQL_PASSWORD"],database=os.environ["MYSQL_DATABASE"]
        )
        cursor = self.conn.cursor()
        for stmt in Path(__file__).with_name("schema.sql").read_text().split(";"):
            if stmt.strip():
                cursor.execute(stmt)
        self.conn.commit()
        cursor.close()
        self.addCleanup(self.conn.close)
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        d = Path(self.temp.name)
        self.pdf = d / "report.html"
        self.manifest = d / "manifest.json"
        self.out = d / "workbook.xlsx"
        self.original = Path(__file__).with_name("fixtures").joinpath("repeated.html").read_text()
        self.pid,self.iid,_ = parse(self.original)

    def import_rows(self, html=None, classification=None):
        item = []
        if html is not None:
            self.pdf.write_text(html)
            item = [{"permit_id":self.pid,"inspection_id":self.iid,"html":self.pdf.name}]
        self.manifest.write_text(json.dumps({"county":"Davidson",
                "restaurant_permits":{} if classification is None else {self.pid:classification},
                "windows":[{"month":"2026-11","complete":True,"records":item}]}))
        self.assertEqual(main(["--manifest",str(self.manifest),"--month","2026-11","--output",str(self.out)]),0)
        b=load_workbook(self.out)
        try:
            return list(b["Restaurant Summary"].values),list(b["Inspection Detail"].values)
        finally:
            b.close()

    def test_history_correction_retry_and_explicit_exclusion(self):
        summary, rows = self.import_rows(self.original,"verified_restaurant")
        self.assertEqual(summary[1][4],1)
        self.assertEqual(rows[1][5],4)
        original_url = rows[1][9]
        c = self.conn.cursor()
        c.execute("UPDATE inspections SET failed=1,follow_up_required=1,status_evidence_url=%s "
                  "WHERE inspection_id=%s",(original_url,self.iid))
        self.conn.commit()
        summary, rows = self.import_rows(self.original,"verified_restaurant")
        self.assertEqual(summary[1][5],1)
        revised = self.original.replace("Fictional finding A","Revised finding A",1)
        summary, rows = self.import_rows(revised,"verified_restaurant")
        self.assertEqual(summary[1][4:8],(1,0,0,1))
        self.assertIn("Revised finding A",rows[1][6])
        self.assertEqual(self.import_rows(revised,"verified_restaurant"),(summary,rows))
        self.assertEqual(self.import_rows(),(summary,rows))
        summary, rows = self.import_rows(classification="excluded")
        self.assertEqual(len(summary),1)
        self.assertEqual(len(rows),1)
        c.execute("SELECT COUNT(*) FROM inspections WHERE inspection_id=%s",(self.iid,))
        self.assertEqual(c.fetchone()[0],1)
        c.close()


import importlib.util
import unittest

from monthly import history, read_manifest, upsert
from workbook import export

ROOT = Path(__file__).resolve().parent
STAGING = ROOT
spec = importlib.util.spec_from_file_location("fixture_generator", STAGING / "fixtures/generate.py")
gen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen)

CASES = [
    ("2016-11-18", "November 18, 2016", "Routine", 97, False, False),
    ("2019-11-08", "November 8, 2019", "Routine", 68, True, True),
    ("2019-11-15", "November 15, 2019", "Follow-up", 94, None, None),
    ("2023-11-04", "November 4, 2023", "Routine", 67, True, None),
    ("2023-11-10", "November 10, 2023", "Follow-up", 95, None, None),
    ("2026-11-18", "November 18, 2026", "Routine", 98, False, False),
]
EXPECTED = ("2026-11-18", 98, 6, 1, 2, 1, "2016-11-18")
def batch(directory):
    permits, windows, flags = {}, {}, {}
    for i, (date, title, kind, score, failed, required) in enumerate(CASES, 60):
        data = gen.fake("Fictional Cedar Table", 26, i, score, [
            (20, "OUT", "Proper cold holding temperatures", "Synthetic testing note")
        ] if score < 90 else []).replace("November 18, 2026", title).replace("Inspection | Routine", f"Inspection | {kind}")
        pid, iid, raw = parse(data)
        assert (raw["date"],raw["type"],raw["score"]) == (date,kind,score)
        permits[pid] = "verified_restaurant"
        name = f"fictional-{date}.html"
        (directory / name).write_text(data, encoding="utf-8")
        windows.setdefault(date[:7],[]).append(dict(permit_id=pid,inspection_id=iid,html=name))
        flags[iid] = (failed,required,raw["source"] if failed is not None and required is not None else None)
    windows["2019-11"].append(dict(windows["2019-11"][0]))
    manifest = directory / "fictional-manifest.json"
    manifest.write_text(json.dumps(dict(county="Davidson", restaurant_permits=permits, windows=[
        dict(month=m,complete=True,records=r) for m,r in sorted(windows.items())
    ]),indent=2),encoding="utf-8")
    rows, *_ = read_manifest(manifest,"Davidson")
    return rows, flags

class LongHistory(unittest.TestCase):
    def check_workbook(self, rows, directory):
        self.assertEqual(len({r["permit_id"] for r in rows}),1)
        self.assertEqual(len({r["inspection_id"] for r in rows}),6)
        out = directory / "fictional-ten-year-preview.xlsx"
        export([*rows, rows[1]], out, scope="Fictional ten-year test; not actual coverage",
            checked_windows=(),notes=("Complete windows in the manifest are simulated only.",))
        with out.open("rb") as f:
            book = load_workbook(f)
            self.assertEqual(book["Restaurant Summary"].max_row,2)
            self.assertEqual(tuple(list(book["Restaurant Summary"].values)[1][2:]),EXPECTED)
            self.assertEqual(book["Inspection Detail"].max_row,7)
            book.close()

    def test_import_and_workbook(self):
        directory = Path(os.environ["TN_RW_FIXTURE_OUTPUT"]) if os.getenv("TN_RW_FIXTURE_OUTPUT") else None
        if directory:
            self.run_offline(directory)
        else:
            with TemporaryDirectory() as tmp:
                self.run_offline(Path(tmp))

    def run_offline(self, directory):
        rows, flags = batch(directory)
        for row in rows:
            row["failed"],row["follow_up_required"],row["status_evidence_url"] = flags[row["inspection_id"]]
        self.check_workbook(rows,directory)

    @unittest.skipUnless(os.environ.get("TN_RW_MYSQL_TEST") == "1", "Disposable MySQL test not configured")
    def test_mysql_write_retry_and_readback(self):
        import mysql.connector
        self.assertEqual(os.environ["MYSQL_DATABASE"],"restaurantwatch_test")
        conn = mysql.connector.connect(host=os.environ["MYSQL_HOST"],user=os.environ["MYSQL_USER"],
            password=os.environ["MYSQL_PASSWORD"],database=os.environ["MYSQL_DATABASE"])
        self.addCleanup(conn.close)
        cursor = conn.cursor()
        self.addCleanup(cursor.close)
        for stmt in (STAGING/"schema.sql").read_text().split(";"):
            if stmt.strip():
                cursor.execute(stmt)
        conn.commit()
        conn.start_transaction()
        self.addCleanup(conn.rollback)
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            rows, flags = batch(directory)
            permit = rows[0]["permit_id"]
            cursor.execute("SELECT COUNT(*) FROM establishments WHERE permit_id=%s",(permit,))
            self.assertEqual(cursor.fetchone()[0],0,"Test permit must not already exist")
            upsert(cursor,rows,"Davidson")
            for iid, values in flags.items():
                cursor.execute("UPDATE inspections SET failed=%s,follow_up_required=%s,status_evidence_url=%s WHERE inspection_id=%s",(*values,iid))
            upsert(cursor,rows,"Davidson")
            saved = [r for r in history(cursor,"Davidson","2026-12-01") if r["permit_id"] == permit]
            for row in saved:
                self.assertEqual((row["failed"],row["follow_up_required"],row["status_evidence_url"]),flags[row["inspection_id"]])
            self.check_workbook(saved,directory)
