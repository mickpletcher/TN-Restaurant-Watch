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
