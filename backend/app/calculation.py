"""Standard RUB CDS, NCC specification effective 2026-12-07, §§1, 4, Annex 1."""
import os
import re
from calendar import isleap
from datetime import date, datetime, timedelta
from decimal import Decimal as D, ROUND_HALF_UP, localcontext

from .importer import ALIASES

ISSUERS = {
    "GAZP": ("Газпром", "7736050003"), "SIBN": ("Газпром нефть", "5504036333"),
    "X5": ("Корпоративный центр ИКС 5", "9722079341"), "MGNT": ("Магнит", "2309085638"),
    "MFON": ("МегаФон", "7812014560"), "MTSS": ("МТС", "7740000076"),
    "FEES": ("Россети", "4716016979"), "RTKM": ("Ростелеком", "7707049388"),
    "HYDR": ("РусГидро", "2460066195"), "SIBH": ("СИБУР Холдинг", "7727547261"),
}
DAY = timedelta(days=1)
RATE = D("0.01")
CENT = D("0.01")


def dates(name):
    return {date.fromisoformat(v.strip()) for v in os.getenv(name, "").split(",") if v.strip()}


CLOSED = dates("CLOSED_DAYS")
OPEN = dates("OPEN_DAYS")
if OPEN & CLOSED:
    raise RuntimeError("Дата одновременно в CLOSED_DAYS и OPEN_DAYS")


def following(d):
    while (d.weekday() >= 5 or d in CLOSED) and d not in OPEN:
        d += DAY
    return d


def quarter(d, offset):
    year, month = divmod(d.month - 1 + 3 * offset, 12)
    return date(d.year + year, month + 1, 20)


def money(value):
    rounded = value.quantize(CENT, rounding=ROUND_HALF_UP)
    return rounded or D("0.00")


def accrue(nominal, start, end):
    with localcontext() as ctx:
        ctx.prec = 42
        fraction = D(0)
        while start < end:
            stop = min(end, date(start.year + 1, 1, 1))
            fraction += D((stop - start).days) / (366 if isleap(start.year) else 365)
            start = stop
        return money(nominal * RATE * fraction)


def parse_date(value, name):
    value = re.sub(r"T00:00:00(?:\.0+)?$", "", value)
    for pattern in ("%Y-%m-%d", "%d.%m.%Y", "%Y%m%d"):
        try:
            result = datetime.strptime(value, pattern).date()
            if 2000 <= result.year < 2100:
                return result
        except ValueError:
            pass
    raise ValueError(f"Некорректная дата в поле «{label(name)}».")


def label(name):
    return ALIASES[name].split("|")[0]


def num(value, name):
    raw = re.sub(r"[\s\u00a0]", "", value).replace(",", ".").replace("−", "-")
    if not re.fullmatch(r"[+-]?[0-9]{1,16}(?:\.[0-9]{1,18})?%?", raw):
        raise ValueError(f"Некорректное число в поле «{label(name)}».")
    if raw.endswith("%"):
        if name not in ("puf", "price", "spread", "coupon"):
            raise ValueError(f"В поле «{label(name)}» ожидается сумма.")
        return D(raw[:-1]) / 100
    return D(raw)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def calculate(row):
    r = dict(row)
    if "_error" in r:
        raise ValueError(r["_error"])
    if "timestamp" in r:
        r.setdefault("date", r["timestamp"][:10])
        r.setdefault("time", r["timestamp"][11:])
    if "date" in r and "T" in r["date"]:
        r["date"], stamp = r["date"].split("T", 1)
        r.setdefault("time", stamp)
    if "time" in r:
        r["time"] = re.sub(r"^\d{4}-\d\d-\d\dT", "", r["time"])
        r["time"] = re.sub(r"\.0+(?=\+03:00|$)", "", r["time"])
    if "notional" not in r and "amount1" in r:
        r["notional"] = r["amount1"]
    if "puf" not in r and "price" in r:
        r["puf"] = r["price"]
    if "owner" not in r and os.getenv("BANK_NAME"):
        r["owner"] = os.environ["BANK_NAME"]
    instrument = r.get("instrument", "").upper()
    match = re.fullmatch(r"(?:CDS\s+)?([A-Z0-9]+)-(\d\d\.\d\d\.\d{2,4})", instrument)
    if match:
        r.setdefault("ticker", match[1])
    required = "clearing trading date time account owner order side start maturity termination currency notional ticker puf spread fee"
    missing = [label(k) for k in required.split() if not r.get(k)]
    require(not missing, "Не заполнены поля — " + ", ".join(missing) + ".")
    for k in required.split():
        require(len(r[k]) <= 100 and r[k].isprintable(), f"Проверьте поле «{label(k)}».")
    for k in ("clearing", "trading", "order"):
        require(re.fullmatch(r"[\w./-]{1,40}", r[k]), f"Проверьте поле «{label(k)}».")
    require(r.get("status", "active").lower() in {"active", "активна", "активная", "сделка активна"},
            "Тикеты доступны только для активных сделок.")
    require(r.get("event", "no").lower() in {"нет", "no", "false", "0", "n"},
            "Проверьте кредитное событие. Стандартный график неприменим.")
    require(r["currency"].upper() in {"RUB", "RUR"}, "Поддерживаются только сделки в рублях.")
    require("НКЦ" in r.get("counterparty", "НКЦ").upper()
            or r.get("counterparty", "").upper() in {"NCC", "NCC (JSC)"}, "Контрагент отличается от НКЦ.")
    side = {"sell": "Sell", "продажа": "Sell", "s": "Sell",
            "buy": "Buy", "покупка": "Buy", "b": "Buy"}.get(r["side"].lower())
    require(side, "Укажите направление Buy или Sell.")
    sign = 1 if side == "Sell" else -1
    ticker = r["ticker"].upper()
    require(ticker in ISSUERS, "Нет ставки для этого контрольного лица в справочнике НКЦ.")
    company, inn = ISSUERS[ticker]
    code = r.get("entity_code", inn).upper()
    if code.startswith("INN_"):
        require(code[4:] == inn, "ИНН не совпадает с тикером контрольного лица.")
        code = inn
    if len(code) == 20:
        require(re.fullmatch(r"[0-9A-Z]{18}[0-9]{2}", code) and
                int("".join(str(int(c, 36)) for c in code)) % 97 == 1, "Некорректный LEI.")
    else:
        require(code == inn, "Код КЛ не совпадает с ИНН. Проверьте тикер и код.")
    trade, start, end, term = [parse_date(r[k], k) for k in ("date", "start", "maturity", "termination")]
    require(trade < start < end <= term, "Проверьте даты регистрации, начала, окончания и прекращения.")
    require(end.month % 3 == 0 and end.day == 20 and (end - start).days <= 1830,
            "Ожидается окончание 20-го числа в конце квартала и срок до 5 лет.")
    if match:
        require(ticker == match[1] and match[2] in {end.strftime("%d.%m.%y"), end.strftime("%d.%m.%Y")},
                "Инструмент не совпадает с тикером или датой окончания.")
    require(re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?(?:\+03:00)?", r["time"]),
            "Укажите московское время регистрации в формате ЧЧ:ММ:СС.")
    first = end
    while following(first) > start:
        first = quarter(first, -1)
    accrual = following(first)
    if "first" in r:
        require(parse_date(r["first"], "first") in {first, accrual},
                "Начало первого периода не совпадает с графиком. Проверьте календарь.")
    notional, puf, spread, fee = [num(r[k], k) for k in ("notional", "puf", "spread", "fee")]
    require(0 < notional == money(notional) and fee == money(fee), "Проверьте номинал и комиссию в рублях.")
    require(abs(puf) <= 1 and 0 <= spread <= 10, "Проверьте размерность PUF и спреда.")
    if "amount1" in r:
        require(num(r["amount1"], "amount1") == notional, "Номинал не совпадает с суммой 1.")
    if "coupon" in r:
        require(num(r["coupon"], "coupon") == RATE, "Ставка не совпадает со справочником НКЦ.")
    upfront = money(notional * puf)
    rebate = -accrue(notional, accrual, start)
    initial = upfront + rebate
    for k, value in [("premium", upfront), ("rebate", rebate), ("initial", initial)]:
        if k in r:
            provided = num(r[k], k)
            require(provided == value, f"{label(k)} — в XML {provided}, расчёт {value:.2f} руб.")
    flows = []
    raw = first
    previous = accrual
    while raw < end:
        raw = quarter(raw, 1)
        due = following(raw)
        stop = end + DAY if raw == end else due
        require(previous < stop, "Проверьте исключения расчётного календаря.")
        flows.append(dict(raw=raw.isoformat(), due=due.isoformat(), days=(stop - previous).days,
                          premium=str(sign * accrue(notional, previous, stop))))
        previous = stop
    total = sum(D(f["premium"]) for f in flows)
    return dict(
        clearing=r["clearing"], trading=r["trading"], order=r["order"], owner=r["owner"],
        account=r["account"], date=trade.isoformat(), time=r["time"].removesuffix("+03:00"),
        start=start.isoformat(), maturity=end.isoformat(), termination=term.isoformat(),
        first=first.isoformat(), accrual=accrual.isoformat(), ticker=ticker, issuer=company,
        entity_code=code, side=side, currency="RUB", notional=str(money(notional)),
        coupon=str(RATE), spread=format(spread.normalize(), "f"), puf=format(puf.normalize(), "f"),
        premium=str(sign * upfront), rebate=str(sign * rebate), initial=str(sign * initial),
        fee=str(money(fee)), flows=flows, total=str(total), aggregate=str(total + sign * initial),
    )
