import hashlib
import hmac
import os
import re
from collections import Counter
from io import BytesIO
from zipfile import ZipFile

import psycopg
from flask import Flask, jsonify, request, send_file

from . import storage
from .calculation import calculate
from .importer import parse

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def read_report():
    upload = request.files.get("file")
    if not upload or not upload.filename.lower().endswith(".xml"):
        raise ValueError("Выберите отчёт с расширением .xml.")
    data = upload.read(20 * 1024 * 1024 + 1)
    if len(data) > 20 * 1024 * 1024:
        raise ValueError("Размер XML превышает 20 МБ.")
    rows = parse(data)
    counts = Counter(r.get("clearing") for r in rows)
    errors, valid = [], []
    for i, row in enumerate(rows, 1):
        try:
            t = calculate(row)
            if counts[t["clearing"]] > 1:
                raise ValueError("Номер клиринга повторяется в файле. Оставьте одну запись.")
            valid.append(t)
        except ValueError as exc:
            errors.append(dict(row=i, clearing=row.get("clearing", "")[:40], message=str(exc)))
    valid.sort(key=lambda t: (t["date"], t["time"], t["clearing"]))
    return valid, errors, hashlib.sha256(data).hexdigest()


def setting(name, label):
    value = request.form.get(name, "").strip()
    if not re.fullmatch(r"[\w./-]{1,20}", value):
        raise ValueError(f"{label} — укажите от 1 до 20 букв, цифр или знаков . / _ -")
    return value


def create_app():
    app = Flask(__name__)
    app.config.update(MAX_CONTENT_LENGTH=21 * 1024 * 1024, MAX_FORM_PARTS=510)
    storage.initialize()
    password = os.getenv("APP_PASSWORD", "")
    login = os.getenv("APP_USER", "cds")

    @app.before_request
    def authorize():
        if request.path == "/api/health":
            return
        if password:
            auth = request.authorization
            if not (auth and auth.type == "basic" and auth.username == login
                    and hmac.compare_digest((auth.password or "").encode(), password.encode())):
                return jsonify(error="Необходима авторизация."), 401, {"WWW-Authenticate": 'Basic realm="CDS"'}
        if request.method == "POST" and request.headers.get("X-CDS-Request") != "1":
            return jsonify(error="Запрос не разрешён."), 403

    @app.errorhandler(ValueError)
    def invalid(exc):
        return jsonify(error=str(exc)), 409 if isinstance(exc, storage.Conflict) else 422

    @app.errorhandler(413)
    def large(_):
        return jsonify(error="Допустимый размер XML — до 20 МБ."), 413

    @app.errorhandler(psycopg.Error)
    def unavailable(_):
        return jsonify(error="Нет соединения с архивом. Повторите запрос."), 503

    @app.get("/api/health")
    def health():
        with storage.connect() as conn:
            conn.execute("SELECT 1 FROM tickets LIMIT 1")
        return {"status": "ok"}

    @app.get("/api/config")
    def config():
        return dict(portfolio=os.getenv("PORTFOLIO", ""), dealer=os.getenv("DEALER", ""))

    @app.post("/api/preview")
    def preview():
        trades, errors, digest = read_report()
        with storage.connect() as conn:
            previous = storage.existing(conn, [t["clearing"] for t in trades])
        result = []
        for t in trades:
            old = previous.get(t["clearing"])
            item = dict(trade=t, status="new")
            if old:
                item.update(id=old["id"], number=old["number"],
                            status="existing" if old["trade"] == t else "conflict")
            result.append(item)
        return dict(items=result, errors=errors, sha256=digest)

    @app.post("/api/issue")
    def issue():
        trades, _, digest = read_report()
        if request.form.get("sha256") != digest:
            raise storage.Conflict("Файл изменился. Повторите проверку.")
        ids = set(request.form.getlist("clearing"))
        selected = [t for t in trades if t["clearing"] in ids]
        if not ids or len(selected) != len(ids):
            raise ValueError("Проверьте выбранные сделки.")
        result = storage.issue(selected, digest, setting("portfolio", "Портфель"), setting("dealer", "Дилер"))
        return dict(items=result)

    @app.get("/api/tickets")
    def tickets():
        offset = min(max(0, request.args.get("offset", 0, type=int)), 10000000)
        return storage.page(request.args.get("q", "").strip()[:100], offset)

    @app.get("/api/tickets/<int:ticket_id>/download")
    def download(ticket_id):
        if ticket_id >= 2**63:
            return jsonify(error="Тикет не найден."), 404
        with storage.connect() as conn:
            row = conn.execute("SELECT filename, document FROM tickets WHERE id=%s", (ticket_id,)).fetchone()
        if not row:
            return jsonify(error="Тикет не найден."), 404
        return send_file(BytesIO(row["document"]), download_name=row["filename"], as_attachment=True, mimetype=DOCX)

    @app.get("/api/tickets/zip")
    def bundle():
        raw = request.args.get("ids", "").split(",")
        if not 1 <= len(raw) <= 500 or any(not re.fullmatch(r"[0-9]{1,18}", i) for i in raw):
            raise ValueError("Выберите от 1 до 500 тикетов.")
        ids = list(set(map(int, raw)))
        output = BytesIO()
        with storage.connect() as conn, ZipFile(output, "w") as archive:
            result = conn.execute("SELECT filename, document FROM tickets WHERE id=ANY(%s)", (ids,))
            if result.rowcount != len(ids):
                return jsonify(error="Часть тикетов не найдена."), 404
            for row in result:
                archive.writestr(row["filename"], row["document"])
        output.seek(0)
        return send_file(output, download_name="CDS_tickets.zip", as_attachment=True, mimetype="application/zip")

    return app
