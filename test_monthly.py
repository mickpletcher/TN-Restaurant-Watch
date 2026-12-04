import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from unittest import TestCase

from openpyxl import load_workbook
from monthly import main
from report import parse

class Monthly(TestCase):
    def test_offline_workbook_and_fail_closed(self):
        with TemporaryDirectory() as tmp:
            d = Path(tmp)
            p = d / "input.html"
            copyfile(Path(__file__).resolve().parent / "fixtures/repeated.html", p)
            permit, iid, row = parse(p.read_text())
            month = row["date"][:7]
            entry = {"permit_id": permit, "inspection_id": iid, "html": p.name}
            manifest = {"county":"Davidson","restaurant_permits":{permit:"verified_restaurant"},
                        "windows":[{"month":month,"complete":True,"records":[entry,entry]}]}
            mj, out = d / "manifest.json", d / "report.xlsx"
            mj.write_text(json.dumps(manifest))
            args = ["--manifest", str(mj), "--month", month, "--output", str(out), "--offline"]
            self.assertEqual(main(args),0)
            orig = out.read_bytes()
            wb = load_workbook(out)
            self.assertEqual(wb["Restaurant Summary"]["E2"].value,1)
            self.assertEqual(wb["Restaurant Summary"]["H2"].value,1)
            self.assertEqual(wb["Inspection Detail"]["F2"].value,4)
            wb.close()
            manifest["windows"][0]["complete"] = False
            mj.write_text(json.dumps(manifest))
            self.assertEqual(main(args),1)
            self.assertEqual(out.read_bytes(),orig)
