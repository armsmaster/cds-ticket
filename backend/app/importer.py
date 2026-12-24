"""Read trade rows from XML records or Excel 2003 XML tables, never executing XSLT."""
import os
import re
from collections import defaultdict

from lxml import etree as ET

MAX_ROWS = 500
ALIASES = {
    "clearing": "Номер в клиринговой системе|Клиринговый номер|clearingNumber|clearingTradeId|clearingId|clearTradeNo|clearingDealId|tradeId|tradeNo|dealId|tradeNumber|ccpTradeId",
    "trading": "Номер в торговой системе|teTradeId|tradingNumber|tradingTradeId|tradingId|exchangeTradeId|tradingSystemTradeId|tradeIdTS|tsTradeId|tradeNoTS|externalTradeId|exchangeTradeNo",
    "date": "Дата регистрации|registrationDate|tradeDate|regDate|dealDate",
    "time": "Время регистрации|registrationTime|tradeTime|regTime|dealTime",
    "timestamp": "registeredAt|registrationDateTime|tradeDateTime|registrationTimestamp",
    "account": "Счет|accountName|accountId|tradeAccount|tradingAccount|accountCode",
    "owner": "Владелец|party_partyId__partyShortName|ownerName|partyName",
    "counterparty": "Контрагент|party_ccpId__partyShortName|counterpartyName",
    "order": "Ордер|Номер заявки|orderId|orderNumber|orderNo|orderNum",
    "product": "Продукт|productId|productType|productName",
    "instrument": "Инструмент|instrumentName|securityId|instrumentCode|shortName",
    "side": "Направление|sideId|direction|buySell|tradeDirection|buySellIndicator",
    "start": "Начало|date1|startDate|effectiveDate|valueDate|tradeStartDate",
    "maturity": "Окончание|date2|endDate|maturityDate|tradeEndDate|scheduledTerminationDate",
    "termination": "Дата прекращения|terminationDate|tradeTerminationDate",
    "first": "Начало первого периода|firstPeriodStart|firstPeriodStartDate|firstAccrualDate|firstPeriodDate|firstCouponPeriodStartDate",
    "currency": "Валюта 1|currency1Id|currency1|ccy1|ccy|notionalCurrency|amount1Currency",
    "notional": "Номинал|nominal|notionalAmount|principal|nominalAmount",
    "amount1": "Сумма 1|sum1",
    "price": "Цена",
    "puf": "Премия (PUF)|initialPoint|pointsUpfront|upfrontRate|premiumRate|cdsPuf",
    "spread": "Котируемый спред|quotedSpread|creditSpread|cdsSpread",
    "premium": "Сумма премии|upfrontPremium|premiumAmount|upfrontAmount|upfrontPaymentAmount|pufAmount",
    "rebate": "Сумма ребейта|rebateAmount|accrualRebate",
    "initial": "Первоначальный платеж|paymentAmount|initialPayment|initialPaymentAmount|initialAmount",
    "fee": "Комиссии|Комиссия|commission|commissions|fees|commissionAmount|feeAmount|totalFee",
    "entity_code": "Код КЛ|referenceEntity_referenceEntityCode__code|lei|inn|referenceEntityId|referenceEntityCode|referenceEntityLEI|refEntityCode|entityId",
    "ticker": "Название КЛ|symbol|referenceEntityName|referenceEntityTicker|refEntityName|entityName",
    "status": "Статус|tradeStatus|dealStatus",
    "event": "Кредитное событие наступило|creditEventMode|creditEventOccurred|isCreditEvent|hasCreditEvent",
    "coupon": "Фиксированная ставка|fixedRate|couponRate|standardSpread",
}


def key(value):
    return re.sub(r"[\W_]", "", value.rsplit("}", 1)[-1].casefold().replace("ё", "е"))


LOOKUP = {key(alias): name for name, options in ALIASES.items()
          for alias in [name, *options.split("|")]}


for item in os.getenv("XML_ALIASES", "").split(","):
    if not item.strip():
        continue
    source, _, target = item.partition("=")
    if not key(source) or target.strip() not in ALIASES:
        raise RuntimeError("Проверьте формат XML_ALIASES")
    LOOKUP[key(source)] = target.strip()


def fields(pairs):
    row = {}
    for label, value in pairs:
        name = LOOKUP.get(key(label))
        value = (value or "").replace("\u00a0", " ").strip()
        if name and value:
            if name in row and value != row[name]:
                row["_error"] = f"Разные значения поля «{ALIASES[name].split('|')[0]}»."
            row[name] = value
    return row


def cells(row):
    values = {}
    index = 0
    for cell in row:
        if key(cell.tag) not in {"cell", "td", "th"}:
            continue
        pos = next((v for k, v in cell.items() if key(k) == "index"), "")
        if pos:
            if not re.fullmatch(r"[0-9]{1,5}", pos):
                raise ValueError("Неверный индекс ячейки XML.")
            index = int(pos) - 1
        values[index] = "".join(cell.itertext()).strip()
        index += 1
    return values


def table_rows(table):
    # The terminal can show trades either as rows or transposed columns.
    rows = [cells(r) for r in table if key(r.tag) in {"row", "tr"}]
    columns = defaultdict(list)
    headers = {}
    for row in rows:
        if not row:
            continue
        labels = {i: label for i, label in row.items() if key(label) in LOOKUP}
        if len(labels) >= 3:
            headers = labels
            continue
        first = min(row)
        if first in labels:
            for i, value in row.items():
                if i != first and value:
                    columns[i].append((labels[first], value))
        elif headers:
            yield fields((headers[i], value) for i, value in row.items() if i in headers)
    for pairs in columns.values():
        yield fields(pairs)


def records(root):
    tables = root.xpath("//*[local-name()='Table' or local-name()='table']")
    if any(any(key(r.tag) in {"row", "tr"} and len(r) and key(r[0].tag) in {"cell","td","th"}
               for r in t) for t in tables):
        for table in tables:
            yield from table_rows(table)
        return

    # Fold small nested groups (e.g. <details><cds .../></details>) into
    # their parent. Completed records are never merged with adjacent trades.
    def visit(node, level=0):
        if level > 48:
            raise ValueError("Слишком много уровней вложенности XML.")
        pairs = list(node.items())
        for child in node:
            attrs = {key(k): v for k, v in child.items()}
            label = attrs.get("name") or attrs.get("key") or attrs.get("label")
            if key(child.tag) in {"field", "param", "parameter", "property", "column"} and label:
                pairs.append((label, attrs.get("value", child.text)))
            elif not len(child):
                pairs.append((child.tag, attrs.get("value", child.text)))
                if child.attrib:
                    pairs.extend((yield from visit(child, level + 1)))
            else:
                pairs.extend((yield from visit(child, level + 1)))
        tag = key(node.tag)
        if tag == "record":
            # In terminal exports premiumAmount is an extra payment, independent
            # of the CDS upfrontPremium. Keep the legacy alias for other formats.
            tags = {key(k) for k, _ in pairs}
            if tags & {"tetradeid", "initialpoint", "upfrontpremium", "productid"}:
                pairs = [(k, v) for k, v in pairs if key(k) != "premiumamount"]
        row = fields(pairs)
        if "clearing" in row or (tag in {"record", "trade", "position", "deal", "row", "cdstrade"}
                                 and ("product" in row or len(row) >= 3)):
            yield row
            return []
        return [(k, v) for k, v in pairs if key(k) in LOOKUP]

    yield from visit(root)


def parse(data):
    try:
        parser = ET.XMLParser(no_network=True, load_dtd=False, resolve_entities=False,
                              remove_comments=True, remove_pis=True, huge_tree=False)
        root = ET.fromstring(data, parser)
    except (ET.XMLSyntaxError, LookupError, ValueError) as exc:
        raise ValueError("Не удалось прочитать XML. Проверьте кодировку и структуру файла.") from exc
    if root.getroottree().docinfo.doctype:
        raise ValueError("Объявления DTD и внешние сущности запрещены.")
    if sum(1 for _ in root.iter()) > 180_000:
        raise ValueError("В отчёте слишком много элементов. Разделите файл.")
    result = []
    for row in records(root):
        # A terminal export can include a record of column captions.
        if (key(row.get("clearing", "")) == "номервклиринговойсистеме"
                and key(row.get("trading", "")) == "номервторговойсистеме"):
            continue
        if row.get("product", "").upper() not in {"", "CDS", "CREDITDEFAULTSWAP"}:
            continue
        if not ("product" in row or row.get("instrument", "").upper().startswith("CDS")
                or "puf" in row or "spread" in row or "ticker" in row):
            continue
        if len(result) >= MAX_ROWS:
            raise ValueError(f"Можно проверить до {MAX_ROWS} сделок CDS за раз.")
        result.append(row)
    if not result:
        raise ValueError("Сделки CDS не найдены. Проверьте названия полей по примеру XML.")
    return result
