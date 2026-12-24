"""Terminal record export. All trades are fictional and use the public demo file."""
import unittest
from pathlib import Path

from lxml import etree as ET

from app.calculation import calculate
from app.document import spread_bps
from app.importer import parse

DEMO = (Path(__file__).resolve().parents[1] / "frontend" / "example.xml").read_bytes()


class TerminalTest(unittest.TestCase):
    def test_captions_and_non_cds_are_skipped(self):
        root = ET.fromstring(DEMO)
        root[1].find("productId").text = "IRS"
        rows = parse(ET.tostring(root))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0], {
            "clearing": "DEMO-001", "trading": "T-001", "order": "O-001",
            "owner": "АО «Демо Банк»", "account": "DEMO.001", "counterparty": "НКО НКЦ (АО)",
            "date": "23.12.2026", "time": "10:20:30", "start": "24.12.2026",
            "first": "20.12.2026", "maturity": "20.12.2027", "termination": "03.01.2028",
            "side": "Sell", "product": "CDS", "instrument": "CDS FEES-20.12.27",
            "status": "Сделка активна", "event": "Нет", "currency": "RUB",
            "ticker": "FEES", "entity_code": "INN_4716016979", "notional": "10000000",
            "amount1": "10000000", "price": "0.0004", "puf": "0.0004", "spread": "0.0104",
            "premium": "4000", "rebate": "-821.92", "initial": "3178.08", "fee": "-1000",
        })

    def test_single_record_without_caption(self):
        record = ET.fromstring(DEMO)[1]
        trade = calculate(parse(ET.tostring(record))[0])
        self.assertEqual(trade["entity_code"], "9722079341")
        self.assertEqual(trade["ticker"], "X5")

    def test_code_validation(self):
        row = parse(DEMO)[1]
        with self.assertRaisesRegex(ValueError, "ИНН"):
            calculate(dict(row, entity_code="INN_0000000000"))
        # A checksum-valid fictional entity identifier.
        code = "00000000000000000098"
        self.assertEqual(calculate(dict(row, entity_code=code))["entity_code"], code)

    def test_terminal_amounts_are_distinct(self):
        root = ET.fromstring(DEMO)
        row = root[2]
        row.find("premiumAmount").text = "9000"
        row.find("price").text = "0.54"
        trade = calculate(parse(ET.tostring(root))[1])
        self.assertEqual(trade["premium"], "4000.00")
        self.assertEqual(trade["initial"], "3178.08")
        for tag, bad in [("upfrontPremium", "0"), ("paymentAmount", "0"),
                         ("creditEventMode", "Да"), ("party_ccpId__partyShortName", "OTHER")]:
            with self.subTest(tag=tag):
                modified = ET.fromstring(DEMO)[2]
                modified.find(tag).text = bad
                with self.assertRaises(ValueError):
                    calculate(parse(ET.tostring(modified))[0])

    def test_zero_puf_and_inexact_spread(self):
        root = ET.fromstring(DEMO)
        record = root[2]
        values = dict(date="17.12.2026", date1="18.12.2026", firstPeriodStartDate="20.09.2026",
                      initialPoint="0", upfrontPremium="0", price="0", quotedSpread="0.00999999998123456",
                      rebate="-24109.59", paymentAmount="-24109.59")
        for k, v in values.items():
            record.find(k).text = v
        t = calculate(parse(ET.tostring(record))[0])
        self.assertEqual(t["spread"], values["quotedSpread"])
        self.assertEqual(spread_bps(t["spread"]), "100,0000")
        self.assertEqual(spread_bps("0.01000000001234"), "100,0000")
        self.assertEqual(spread_bps("0.010123456"), "101,23456")
        self.assertEqual(t["initial"], "-24109.59")
        self.assertEqual(t["accrual"], "2026-09-21")
        self.assertEqual([f["days"] for f in t["flows"]], [91, 91, 91, 91, 92])

    def test_legacy_attribute_export(self):
        data = b'<Trade clearing="D1" trading="T1" product="CDS" premiumAmount="75" />'
        self.assertEqual(parse(data)[0]["premium"], "75")
