"""HTTP integration test. Only run against an isolated Compose project."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
from pathlib import Path
import sys
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen
from uuid import uuid4
from zipfile import ZipFile


def call(path, xml=None, params=(), status=200):
    request = Request(base + path)
    if xml is not None:
        boundary = uuid4().hex
        body = b""
        for name, value in params:
            body += (f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
                     f'{value}\r\n').encode()
        request.data = (body + (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
                                'filename="demo.xml"\r\nContent-Type: application/xml\r\n\r\n').encode()
                        + xml + f"\r\n--{boundary}--\r\n".encode())
        request.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
        request.add_header("X-CDS-Request", "1")
    try:
        response = urlopen(request, timeout=15)
    except HTTPError as exc:
        response = exc
    with response:
        result = response.read()
        assert response.status == status, (response.status, result[:500])
        return json.loads(result) if "json" in response.headers["Content-Type"] else result


if __name__ == "__main__":
    base = sys.argv[1].rstrip("/") + "/api/"
    assert base.startswith("http://127.0.0.1:"), "Use a disposable local test stack"
    prefix = uuid4().hex[:10]
    xml = (Path(__file__).parents[1] / "frontend/example.xml").read_bytes().replace(b"DEMO-", prefix.encode())
    rows = call("preview", xml)
    assert [t["trade"]["side"] for t in rows["items"]] == ["Sell", "Buy"]
    params = [("dealer", "TEST"), ("portfolio", "TEST"), ("sha256", rows["sha256"])]
    params.extend(("clearing", t["trade"]["clearing"]) for t in rows["items"])
    assert call("tickets?q=" + prefix)["count"] == 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: call("issue", xml, params)["items"], range(4)))
    assert all(r == results[0] for r in results)
    first, second = results[0]
    assert int(second["number"].split("/")[1]) == int(first["number"].split("/")[1]) + 1
    assert call("tickets?q=" + prefix)["count"] == 2
    assert call("tickets?q=" + quote(first["number"]))["items"]
    assert all(t["status"] == "existing" for t in call("preview", xml)["items"])
    changed = xml.replace(b"-1200", b"-900")
    change = call("preview", changed)
    assert change["items"][1]["status"] == "conflict"
    call("issue", changed, params, 409)
    params[2] = ("sha256", change["sha256"])
    call("issue", changed, params, 409)
    call("preview", b"<!DOCTYPE t><t/>", status=422)
    word = call(f"tickets/{first['id']}/download")
    with ZipFile(BytesIO(call(f"tickets/zip?ids={first['id']},{second['id']}"))) as bundle:
        assert len(bundle.namelist()) == 2
        assert bundle.read(first["filename"]) == word
    with ZipFile(BytesIO(word)) as doc:
        assert doc.testzip() is None and first["clearing"].encode() in doc.read("word/document.xml")
    print("OK: preview, concurrent issue, numbering, duplicates, search, conflict, DOCX, ZIP")
