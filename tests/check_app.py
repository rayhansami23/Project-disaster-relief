"""Exercise the project through its public HTTP interface."""
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from http.cookiejar import CookieJar
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from planner import propose


def check(address):
    def get(path, data=None, *, opener=None, headers=None):
        encoded = None if data is None else urlencode(data).encode()
        try:
            open_request = opener.open if opener else urlopen
            with open_request(Request(address + path, encoded, headers or {}), timeout=5) as response:
                return response.status, response.read().decode()
        except HTTPError as error:
            return error.code, error.read().decode()

    for slug, title, weight in [
        ("stock", "Available receipt lots", "220"),
        ("warehouses", "Warehouse receipt totals", "2,495"),
        ("partners", "Partner donations", "2,275"),
        ("manifest", "Delivery manifest", "147"),
        ("trace", "Receipt lot trace", "160"),
    ]:
        code, text = get("/reports/" + slug)
        assert code == 200 and title in text and f"<strong>{weight}<small>" in text, slug
        assert ":filter_id" in text and 'id="results"' in text
        assert ('<summary>Database summary</summary>' in text) == (slug == "stock")
        if slug == "stock":
            summary = text.split('<summary>Database summary</summary>', 1)[1].split('</details>', 1)[0]
            counts = re.findall(r'<th scope="row">([^<]+)</th><td class="numeric">(\d+)</td>', summary)
            expected = dict(warehouses=10, supply_types=10, inventory_items=15, receipts=22,
                            partners=10, deliveries=16, allocations=36)
            assert [(key, int(n)) for key, n in counts] == list(expected.items())
            assert re.findall(r'<dt>([^<]+)</dt><dd>([\d,]+) lb</dd>', summary) == [
                ("Received", "2,495"), ("Allocated", "2,275"), ("Available", "220")]
            print("Passed live summary for all seven tables and three aggregate weights")
        print("Passed", title, weight)
    code, first = get("/reports/warehouses?filter_id=10")
    assert code == 200 and "Meadow Lane" in first and "<strong>0<small>" in first
    code, second = get("/reports/warehouses?page=2")
    assert code == 200 and "Rows 7–10 of 10" in second
    assert get("/reports/trace?filter_id=999")[0] == 400
    assert get("/reports/stock?filter_id=abc")[0] == 400
    assert get("/reports/stock?page=1&page=2")[0] == 400
    assert get("/reports/stock", headers={"Host": "unrecognized.invalid"})[0] == 400
    assert "Allocation recorded" not in get("/reports/manifest?filter_id=16&saved=1")[1]
    with urlopen(address + "/reports/stock", timeout=5) as response:
        assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
        assert response.headers["Cache-Control"] == "no-store"
    code, form = get("/allocations/new")
    token = unescape(re.search(r'name="token" value="([^"]+)"', form)[1])
    entry = {"token": token, "receipt_id": "22", "delivery_id": "16", "pounds": "10"}
    for invalid in [
        {"pounds": "0"}, {"pounds": "2.5"}, {"pounds": "100000"}, {"delivery_id": "1"},
        {"receipt_id": "50000"},
    ]:
        assert get("/allocations", entry | invalid)[0] == 422, invalid
    assert get("/allocations", entry | {"token": "old"})[0] == 403
    assert get("/allocations", entry, headers={"Origin": "http://unrecognized.invalid"})[0] == 403

    def submit(_):
        browser = build_opener(HTTPCookieProcessor(CookieJar()))
        code, body = get("/allocations", entry, opener=browser, headers={"Origin": address})
        if code == 200:
            refreshed = get("/reports/manifest?filter_id=16", opener=browser)[1]
            assert "Allocation recorded" not in refreshed
        return code, body

    with ThreadPoolExecutor(2) as runner:
        attempts = list(runner.map(submit, range(2)))
    assert sorted(row[0] for row in attempts) == [200, 422]
    success = next(body for code, body in attempts if code == 200)
    assert "Allocation recorded" in success and "<strong>10<small>" in success
    stock = get("/reports/stock")[1]
    assert "<strong>210<small>" in stock
    assert '<th scope="row">allocations</th><td class="numeric">37</td>' in stock
    assert "<dt>Allocated</dt><dd>2,285 lb</dd>" in stock
    assert "<dt>Available</dt><dd>210 lb</dd>" in stock
    trace = get("/reports/trace?filter_id=22")[1]
    assert "<td class=\"row-label\">D-016</td>" in trace and "Fairview Shelter" in trace
    print("Passed filtering, empty warehouse, pagination, validation, duplicate write, stock and manifest")

    fields = {"token": token, "supply": "8", "delivery1": "14", "demand1": "40", "floor1": "15",
              "delivery2": "16", "demand2": "30", "floor2": "15"}
    code, preview = get("/planner/preview", fields)
    assert code == 200 and "Proposed allocation" in preview and "<strong>50 lb</strong>" in preview
    assert '<td class="numeric">28</td>' in preview and '<td class="numeric">22</td>' in preview
    signature = re.search(r'name="signature" value="([0-9a-f]+)"', preview)[1]
    assert "<strong>210<small>" in get("/reports/stock")[1]
    assert get("/planner/preview", fields | {"floor1": "41"})[0] == 422
    assert get("/planner/preview", fields | {"delivery2": "14"})[0] == 422
    assert get("/planner/preview", fields | {"delivery1": "9", "delivery2": "14"})[0] == 422
    assert get("/allocations", entry | {"receipt_id": "18", "pounds": "5"})[0] == 200
    code, revised = get("/planner/save", fields | {"signature": signature})
    assert code == 409 and "<strong>20 lb</strong>" in revised
    assert "<strong>205<small>" in get("/reports/stock")[1]
    signature = re.search(r'name="signature" value="([0-9a-f]+)"', revised)[1]
    reviewed = fields | {"signature": signature}
    with ThreadPoolExecutor(2) as runner:
        saves = list(runner.map(lambda _: get("/planner/save", reviewed), range(2)))
    assert sorted(code for code, _ in saves) == [200, 409]
    assert "All lines were saved" in next(body for code, body in saves if code == 200)
    manifest = get("/reports/manifest?filter_id=14")[1]
    assert re.search(r'<td class="row-label">R-012</td>.*?<td class="numeric">10</td>', manifest)
    manifest = get("/reports/manifest?filter_id=16")[1]
    assert re.search(r'<td class="row-label">R-012</td>.*?<td class="numeric">10</td>', manifest)
    assert "<strong>185<small>" in get("/reports/stock")[1]
    print("Passed planner preview, stale proposal, concurrent save, and stock reconciliation")


def start(db):
    proc = subprocess.Popen([sys.executable, "-B", "app.py", "--port", "0", "--db", str(db)],
        cwd=Path(__file__).resolve().parents[1], stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, encoding="utf-8")
    line = proc.stdout.readline()
    if not line:
        raise RuntimeError(proc.stderr.read())
    return proc, re.search(r"http://127.0.0.1:\d+", line)[0]


assert propose([(2, 80, 30), (1, 60, 40)], [(9, 100)])[0] == [
    (1, 60, 40, 49), (2, 80, 30, 51)
]
assert propose([(1, 60, 40), (2, 80, 30)], [(9, 35)])[0] == [
    (1, 60, 40, 20), (2, 80, 30, 15)
]
assert propose([(1, 5, 0), (2, 5, 0)], []) == ([(1, 5, 0, 0), (2, 5, 0, 0)], [])
assert propose([(1, 5, 0), (2, 5, 0)], [(9, 2), (10, 20)])[1] == [
    (9, 1, 2), (10, 1, 3), (10, 2, 5)
]

with tempfile.TemporaryDirectory() as folder:
    db = Path(folder) / "test.sqlite"
    proc, address = start(db)
    try:
        check(address)
    finally:
        proc.terminate()
        proc.wait()
    proc, address = start(db)
    try:
        with urlopen(address + "/reports/stock") as reopened:
            assert "<strong>185<small>" in reopened.read().decode()
        print("Passed restart persistence")
    finally:
        proc.terminate()
        proc.wait()


