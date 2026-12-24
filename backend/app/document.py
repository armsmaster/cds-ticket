import os
import re
from copy import deepcopy
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
with ZipFile(Path(__file__).with_name("template.docx")) as archive:
    TEMPLATE = {p: archive.read(p) for p in archive.namelist()}


def rub(value):
    return f"{Decimal(value) or Decimal(0):,.2f}".replace(",", " ").replace(".", ",").replace("-", "−")


def fraction(value, scale, digits):
    v = Decimal(value) * scale
    places = max(digits, -v.normalize().as_tuple().exponent)
    return f"{v:.{places}f}".replace(".", ",").replace("-", "−")


def spread_bps(value):
    # Round only the printed figure. Preserve the source quote in the archive.
    bps = (Decimal(value) * 10000).quantize(Decimal("0.00001"), rounding=ROUND_HALF_UP)
    return fraction(bps, 1, 4)


def days(count):
    suffix = "дней"
    if not 11 <= count % 100 <= 14:
        if count % 10 == 1:
            suffix = "день"
        elif 2 <= count % 10 <= 4:
            suffix = "дня"
    return f"{count} {suffix}"


def ds(iso):
    return date.fromisoformat(iso).strftime("%d.%m.%Y")


def bank_forms(owner):
    """Nominative, genitive, dative, filename prefix for the configured owner."""
    def normalize(name):
        return re.sub(r'[\s"«»]', "", name).casefold()
    forms = os.getenv("BANK_FORMS", "").split("|")
    configured = os.getenv("BANK_NAME", "")
    if (configured and normalize(owner) == normalize(configured) and len(forms) == 4
            and all(forms) and re.fullmatch("[A-Za-z0-9_-]+", forms[3])):
        return forms
    return ("Участник", "участника", "участнику", "Bank")


def context(t, number, portfolio, dealer):
    sell = t["side"] == "Sell"
    ticker = t["ticker"]
    issuer = t["issuer"]
    title = "X5" if ticker == "X5" else f"«{issuer}» ({ticker})"
    entity_type = "LEI" if len(t["entity_code"]) == 20 else "ИНН"
    start = date.fromisoformat(t["start"])
    maturity = date.fromisoformat(t["maturity"])
    accrual = date.fromisoformat(t["accrual"])
    initial = Decimal(t["initial"])
    owner = t["owner"]
    payer, genitive, receiver, _ = bank_forms(owner)
    if initial == 0:
        payment = "Нет платежа, "
    elif initial < 0:
        payment = f"{payer} платит НКЦ "
    else:
        payment = f"НКЦ платит {receiver} "
    rebate = rub(t["rebate"]) + " руб."
    if start > accrual:
        rebate += f" за {days((start-accrual).days)} с {ds(t['accrual'])} по {start-timedelta(days=1):%d.%m.%Y}."
    note = f"Начало первого периода — {ds(t['first'])}. "
    if t["first"] != t["accrual"]:
        note += f"После переноса начисление начинается {ds(t['accrual'])}. "
    note += (f"Последний период включает {ds(t['maturity'])}. Каждый платёж округлён до копеек. "
             "График предполагает отсутствие кредитного события и досрочного прекращения. "
             "Плановые даты требуют сверки с календарём расчётов НКЦ.")
    return dict(
        title=f"Тикет сделки CDS на {title}", number=number, portfolio=portfolio, dealer=dealer,
        owner=owner.replace('"', '«', 1).replace('"', '»', 1),
        market=f"Рынок СПФИ Московской биржи, {ds(t['date'])}",
        bank_terms=f"Условия со стороны {genitive}",
        position=("Продажа" if sell else "Покупка") + f" кредитной защиты ({t['side']})",
        instrument=f" по CDS {ticker}-{maturity:%d.%m.%y}.",
        counterparty="НКО НКЦ (АО) — центральный контрагент.",
        entity=f"ПАО «{issuer}», {entity_type} {t['entity_code']}",
        registration=f"{ds(t['date'])} в {t['time']}. Заявка № {t['order']}.",
        ids=f"Клиринг — {t['clearing']}, торговая система — {t['trading']}.",
        account=t["account"], term=f"{ds(t['start'])}–{ds(t['maturity'])} ({days((maturity-start).days)})",
        termination=f"{ds(t['termination'])} по данным клиринга",
        nominal=f"{rub(t['notional'])} руб.", currency=" (RUB)",
        premium_label="Премия к получению" if sell else "Премия к уплате",
        fixed=f"{fraction(t['coupon'],100,2)}% годовых ({fraction(t['coupon'],10000,0)} б.п.)",
        spread=f"{spread_bps(t['spread'])} б.п.",
        puf=f"{fraction(t['puf'],100,2)}% от номинала ({rub(t['premium'])} руб.)",
        rebate=rebate, initial_text=f"{ds(t['start'])} {payment}", initial_amount=f"{rub(abs(initial))} руб.",
        fee=f"{rub(t['fee'])} руб.", heading="Плановые поступления премии от НКЦ" if sell else "Плановые платежи премии в НКЦ",
        total_days=str(sum(f["days"] for f in t["flows"])), total=rub(t["total"]),
        aggregate_label=("За вычетом" if initial < 0 and sell else "С учётом") + " первоначального платежа, без комиссии",
        aggregate=rub(t["aggregate"]), note=note, calendar_link="календарь расчётных дней НКЦ",
        footer=f"Кредитно-дефолтный своп на {title.split(' (')[0]}, клиринговый № {t['clearing']}",
        description=f"CDS {ticker}, № {t['clearing']}, тикет {number}",
    )


def fill(root, values):
    for node in root.iter():
        if node.text and node.text.startswith("{{") and node.text.endswith("}}"):
            node.text = values[node.text[2:-2]]


def render(trade, number, portfolio, dealer):
    values = context(trade, number, portfolio, dealer)
    out = BytesIO()
    with ZipFile(out, "w", ZIP_DEFLATED) as doc:
        for path, data in TEMPLATE.items():
            if path in {"word/document.xml", "word/header1.xml", "word/footer1.xml", "docProps/core.xml"}:
                root = ET.fromstring(data)
                if path == "word/document.xml":
                    table = root.find(W+"body").findall(W+"tbl")[1]
                    odd, even, total = table.findall(W+"tr")[1:4]
                    table.remove(odd)
                    table.remove(even)
                    fill(root, values)
                    for i, f in enumerate(trade["flows"]):
                        row = deepcopy(even if i % 2 else odd)
                        fill(row, dict(raw=ds(f["raw"]), due=ds(f["due"]),
                                       days=str(f["days"]), premium=rub(f["premium"])))
                        total.addprevious(row)
                else:
                    fill(root, values)
                data = ET.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)
            doc.writestr(path, data)
    return out.getvalue()
