import unittest
from datetime import date
from decimal import Decimal as D
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from lxml import etree as ET

from app.calculation import calculate
from app.importer import parse
from app.document import render

SAMPLE = (Path(__file__).resolve().parents[1] / "frontend" / "example.xml").read_bytes()


class ImportTest(unittest.TestCase):
    def test_example(self):
        rows = parse(SAMPLE)
        self.assertEqual(len(rows), 2)
        buy, sell = map(calculate, rows)
        self.assertEqual(buy["initial"], "-5013.70")
        self.assertEqual(sell["initial"], "3178.08")
        self.assertEqual(sell["ticker"], "FEES")
        self.assertEqual([f["days"] for f in sell["flows"]], [91, 91, 91, 92])
        self.assertEqual([f["due"] for f in sell["flows"]][:2], ["2027-03-22", "2027-06-21"])
        self.assertEqual(sum(f["days"] for f in buy["flows"]), 456)
        self.assertEqual(buy["flows"][-1]["premium"], "-30174.71")

    def test_cp1251_and_namespaces(self):
        xml = """<?xml version="1.0" encoding="windows-1251"?>
        <a:Report xmlns:a="urn:test">
          <a:Trade><a:clearingId>100</a:clearingId><product>CDS</product>
            <Field name="Название КЛ" value="X5"/><data><nominal>500</nominal></data>
          </a:Trade><a:Trade clearing="101" product="IRS"/></a:Report>"""
        self.assertEqual(parse(xml.encode("cp1251")), [
            dict(clearing="100", product="CDS", ticker="X5", notional="500")])

    def test_spreadsheet_both_directions(self):
        def xml(rows):
            cells = "".join("<Row>" + "".join(f"<Cell><Data>{v}</Data></Cell>" for v in values)
                            + "</Row>" for values in rows)
            return f'<Workbook xmlns="urn:excel"><Table>{cells}</Table></Workbook>'.encode()
        rows = [["Номер в клиринговой системе", "Продукт", "Название КЛ"],
                ["1", "CDS", "X5"], ["2", "CDS", "FEES"]]
        horizontal = parse(xml(rows))
        self.assertEqual(horizontal, parse(xml(zip(*rows))))
        self.assertEqual(horizontal[1]["ticker"], "FEES")

    def test_bad_xml(self):
        for sample in [b"broken", b"<report/>", b'<!DOCTYPE x [<!ENTITY y "abc">]><x>&y;</x>']:
            with self.assertRaises(ValueError):
                parse(sample)

    def test_invalid_data(self):
        row = parse(SAMPLE)[1]
        for field, value in [("rebate","0"), ("initial","0"), ("premium","1"), ("notional","NaN"),
                             ("event","yes"), ("ticker","MTSS"), ("side","unknown"), ("currency","USD"),
                             ("termination","2026-12-23"), ("entity_code","FAKE"), ("fee","0.009")]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                calculate(dict(row, **{field:value}))

    def test_calendar(self):
        row = parse(SAMPLE)[1]
        with patch("app.calculation.CLOSED", {date(2027, 3, 22)}):
            self.assertEqual(calculate(row)["flows"][0]["due"], "2027-03-23")

    def test_zero_and_negative(self):
        row = parse(SAMPLE)[1]
        row.update(puf="0", premium="0", initial="-821,92")
        t = calculate(row)
        self.assertEqual(D(t["aggregate"]), D(t["total"]) - D("821.92"))
        row.update(start="2026-12-21", date="2026-12-18", initial="0", rebate="0")
        self.assertEqual(D(calculate(row)["initial"]), 0)

    def test_document(self):
        for row in parse(SAMPLE):
            trade = calculate(row)
            data = render(trade, "20261223/1", "AB", "DEMO")
            with ZipFile(BytesIO(data)) as doc:
                self.assertIsNone(doc.testzip())
                for path in doc.namelist():
                    if path.endswith(".xml"):
                        self.assertNotIn(b"{{", doc.read(path))
                root = ET.fromstring(doc.read("word/document.xml"))
                tables = root.findall(".//{*}tbl")
                self.assertEqual(len(tables), 2)
                self.assertEqual(len(tables[1].findall("{*}tr")), len(trade["flows"]) + 3)
                self.assertIn(trade["clearing"], doc.read("word/footer1.xml").decode())


if __name__ == "__main__":
    unittest.main()
