from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .document import bank_forms, render

SUMMARY = """
    SELECT t.id, t.clearing, t.portfolio, t.dealer, t.filename,
           to_char(t.trade_date, 'YYYYMMDD') || '/' || t.serial AS number,
           d.details AS trade
    FROM tickets t JOIN trades d USING (clearing)
"""


def connect():
    return psycopg.connect(row_factory=dict_row, connect_timeout=4)


def lock(conn):
    # Serialize short issuance batches, including first use of a date.
    conn.execute("SELECT pg_advisory_xact_lock(284640105)")


def initialize():
    with connect() as conn:
        lock(conn)
        conn.execute(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))


def existing(conn, ids):
    return {row["clearing"]: row for row in
            conn.execute(SUMMARY + " WHERE t.clearing = ANY(%s)", (ids,))}


def issue(trades, digest, portfolio, dealer):
    with connect() as conn:
        lock(conn)
        previous = existing(conn, [t["clearing"] for t in trades])
        result = []
        for t in trades:
            clearing, day = t["clearing"], t["date"]
            old = previous.get(clearing)
            if old:
                if old["trade"] != t or old["dealer"] != dealer or old["portfolio"] != portfolio:
                    raise Conflict(f"Клиринг {clearing} уже зарегистрирован с другими данными. Проверьте архив.")
                result.append(old)
                continue
            serial = conn.execute("""
                SELECT coalesce(max(serial), 0) + 1 AS serial FROM tickets WHERE trade_date = %s
            """, (day,)).fetchone()["serial"]
            number = f"{day.replace('-', '')}/{serial}"
            document = render(t, number, portfolio, dealer)
            bank = bank_forms(t["owner"])[3]
            filename = f"Ticket_CDS_{t['ticker']}_{bank}_{day}_{serial}.docx"
            conn.execute("""
                INSERT INTO trades(clearing, trade_date, details, source_sha256)
                VALUES (%s, %s, %s, %s)
            """, (clearing, day, Jsonb(t), digest))
            ticket = conn.execute("""
                INSERT INTO tickets(clearing, trade_date, serial, portfolio, dealer, filename, document)
                VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id
            """, (clearing, day, serial, portfolio, dealer, filename, document)).fetchone()
            result.append(dict(id=ticket["id"], clearing=clearing, number=number, filename=filename,
                               portfolio=portfolio, dealer=dealer, trade=t))
        return result


class Conflict(ValueError):
    pass


def page(q, offset, size=25):
    condition = """
        WHERE strpos(lower(concat_ws(' ', t.clearing, d.details->>'ticker', d.details->>'issuer',
                 d.details->>'trading', d.details->>'order', t.dealer, t.portfolio,
                 to_char(t.trade_date, 'DD.MM.YYYY'), to_char(t.trade_date, 'YYYYMMDD') || '/' || t.serial)),
                 lower(%s)) > 0
    """
    with connect() as conn:
        count = conn.execute("SELECT count(*) AS n FROM tickets t JOIN trades d USING (clearing)"
                             + condition, (q,)).fetchone()["n"]
        rows = conn.execute(SUMMARY + condition + " ORDER BY t.trade_date DESC, t.serial DESC LIMIT %s OFFSET %s",
                            (q, size, offset)).fetchall()
    return dict(items=rows, count=count, limit=size)
