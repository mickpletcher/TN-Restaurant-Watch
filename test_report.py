import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from report import main, parse

ROOT = Path(__file__).resolve().parent
REPEATED = ROOT / "fixtures/repeated.html"
PERFECT = ROOT / "fixtures/clean.html"

class Reports(unittest.TestCase):
    def test_findings(self):
        _, _, r = parse(REPEATED.read_text())
        self.assertEqual((r["score"], r["violation_count"]), (94, 4))
        self.assertEqual([v["code"] for v in json.loads(r["violations"])], [20, 20, 41, 41])
        _, _, r = parse(PERFECT.read_text())
        self.assertEqual((r["score"], r["violation_count"]), (100, 1))
        self.assertEqual(json.loads(r["violations"])[0]["code"], 57)

    def test_csv_and_failure(self):
        with TemporaryDirectory() as d:
            output = Path(d) / "out.csv"
            permits = Path(d) / "permits.txt"
            permits.write_text("\n".join(parse(p.read_text())[0] for p in (REPEATED, PERFECT)) + "\n")
            args = ["--permits", str(permits), "--output", str(output)]
            self.assertEqual(main([*args, str(REPEATED), str(PERFECT), str(REPEATED)]), 0)
            with output.open() as stream:
                self.assertEqual(len(list(csv.DictReader(stream))), 2)
            original = output.read_bytes()
            permits.write_text(parse(REPEATED.read_text())[0] + "\n")
            self.assertEqual(main([*args, str(PERFECT)]), 1)
            bad = Path(d) / "bad.html"
            bad.write_text("<html>unavailable</html>")
            self.assertEqual(main([*args, str(bad)]), 1)
            self.assertEqual(output.read_bytes(), original)

if __name__ == "__main__":
    unittest.main()
