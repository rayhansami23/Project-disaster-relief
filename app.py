"""Local web interface for the A.T.L.A.S. SQLite database."""

import argparse
import json
import coordination
from functools import partial
from html import escape
import hmac
from http.cookies import CookieError, SimpleCookie
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import secrets
import sqlite3
from urllib.parse import parse_qs, urlencode, urlsplit

import store


PROJECT = Path(__file__).resolve().parent
SCENES = {
    "Allocation": "Divide available stock among delivery requests.",
    "Tracking": "Follow a receipt lot from the warehouse to its delivery partner.",
    "Logistics": "Coordinate warehouses, loads, and deliveries.",
    "Aid": "See which relief partners received assistance.",
    "Supplies": "Check which emergency food lots are available.",
}
STATIC_FILES = {
    "/static/ledger.css": "text/css; charset=utf-8",
    "/static/community.js": "text/javascript; charset=utf-8",
    "/static/status.js": "text/javascript; charset=utf-8",
    "/static/initials.js": "text/javascript; charset=utf-8",
    **{f"/static/scenes/{word.lower()}.webp": "image/webp" for word in SCENES},
}
PAGE_SIZE = 6
CONFIRMATION_COOKIE = "relief_allocation"
CONTENT_POLICY = (
    "default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self' https://overpass-api.de https://api.open-meteo.com https://api.weather.gov; img-src 'self' data:; "
    "form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
)
REPORT_NAV = {
    "stock": "Available lots",
    "warehouses": "Warehouse totals",
    "partners": "Partner donations",
    "manifest": "Delivery manifest",
    "trace": "Lot trace",
}
FILTER_LABELS = {
    "warehouses": "Warehouse",
    "partners": "Partner",
    "deliveries": "Delivery",
    "receipts": "Receipt lot",
}
REPORT_TOTALS = {
    "stock": ("Available lb", "Available weight"),
    "warehouses": ("Received lb", "Received weight"),
    "partners": ("Donated lb", "Donated weight"),
    "manifest": ("Loaded lb", "Delivery weight"),
    "trace": ("Donated lb", "Donated from lot"),
}


def h(value):
    return escape(str(value), quote=True)


def page(title, body, active):
    def link(label, address, key):
        current = ' aria-current="page"' if active == key else ""
        return f'<a href="{address}"{current}>{label}</a>'

    initials = "".join(
        f'<button type="button" data-scene="{word.lower()}" data-caption="{caption}" '
        f'aria-label="{word}" aria-expanded="false" aria-controls="scene-preview">{word[0]}.</button>'
        for word, caption in SCENES.items()
    )
    nav = (link("Reports", "/reports/stock", "reports")
           + link("Plan allocations", "/planner", "planner")
           + link("Record allocation", "/allocations/new", "allocate"))
    if active == "community":
        nav = link("Choose role", "/", "community")
    else:
        nav = link("Choose role", "/", "community") + nav
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{h(title)} · A.T.L.A.S.</title>
<link rel="icon" href="data:,"><link rel="stylesheet" href="/static/ledger.css"><script defer src="/static/initials.js"></script><script defer src="/static/status.js"></script></head>
<body><a class="skip" href="#main">Skip to content</a>
<header class="masthead"><div class="status-bar" hidden><div class="shell status-inner">
<span>Local time <time id="clock"></time></span>
<span class="weather-group"><span id="weather">Beaumont, TX · Loading weather…</span>
<button type="button" id="locate">Use my location</button>
<a href="https://open-meteo.com/" aria-label="Weather data by Open-Meteo">Open-Meteo</a></span>
<a id="hazard" href="https://www.weather.gov/">Checking NWS alerts…</a></div></div><div class="brand-row"><div class="shell header-inner">
<div class="brand"><a class="brand-radar" href="/" aria-label="A.T.L.A.S. home"></a>
<div class="initials" role="group" aria-label="Explore A.T.L.A.S.">{initials}
<div id="scene-preview" hidden><strong></strong><p></p></div></div>
<span class="brand-subtitle">Disaster relief logistics</span></div>
<nav class="primary-nav" aria-label="Main navigation">{nav}</nav>
</div></div></header>
{body}</body></html>"""


def select_options(items, selected=None, placeholder=None):
    options = []
    if placeholder is not None:
        chosen = ' selected' if selected is None else ''
        options.append(f'<option value=""{chosen}>{h(placeholder)}</option>')
    for value, label in items:
        chosen = ' selected' if str(value) == str(selected) else ''
        options.append(f'<option value="{h(value)}"{chosen}>{h(label)}</option>')
    return "".join(options)


def positive_id(text, label):
    if len(text) > 19 or not text.isascii() or not text.isdecimal():
        raise ValueError(f"Choose a valid {label}.")
    value = int(text)
    if not 0 < value <= 2**63 - 1:
        raise ValueError(f"Choose a valid {label}.")
    return value


def pager(slug, chosen, count, current_page, last_page):
    first_row = (current_page - 1) * PAGE_SIZE + 1
    last_row = min(current_page * PAGE_SIZE, count)
    summary = f"{count} {'row' if count == 1 else 'rows'}"
    if last_page > 1:
        summary = f"Rows {first_row}–{last_row} of {count}"
    links = []
    for label, number, rel in (
        ("Previous", current_page - 1, "prev"),
        ("Next", current_page + 1, "next"),
    ):
        if 1 <= number <= last_page:
            params = {"page": number}
            if chosen is not None:
                params["filter_id"] = chosen
            path = f"/reports/{slug}?{urlencode(params)}"
            links.append(f'<a href="{h(path)}" rel="{rel}">{label}</a>')
    return (f'<div class="table-foot"><span>{summary}</span>'
            f'<nav aria-label="Result pages">{"".join(links)}</nav></div>')


def result_table(columns, rows, *, table_id="results"):
    def heading(label):
        numeric = label.endswith(" lb") or label in {"Lots", "Deliveries"}
        cls = ' class="numeric"' if numeric else ''
        return f'<th scope="col"{cls}>{h(label)}</th>'

    def cell(value, index):
        if isinstance(value, int):
            return f'<td class="numeric">{value:,}</td>'
        cls = ' class="row-label"' if index == 0 else ''
        return f'<td{cls}>{h(value)}</td>'

    headers = "".join(heading(label) for label in columns)
    records = "".join(
        "<tr>" + "".join(cell(value, i) for i, value in enumerate(row)) + "</tr>"
        for row in rows
    )
    if not rows:
        records = (f'<tr><td class="empty" colspan="{len(columns)}">'
                   'No records match this selection.</td></tr>')
    return (f'<div class="table-scroll"><table id="{h(table_id)}" aria-label="Results">'
            f'<thead><tr>{headers}</tr></thead><tbody>{records}</tbody></table></div>')


def report_page(db_path, slug, query, *, allocation_saved=False):
    report = store.REPORTS[slug]
    filter_key = report["filter"]
    raw_filter = query.get("filter_id", [""])[0]
    chosen = positive_id(raw_filter, FILTER_LABELS[filter_key].lower()) if raw_filter else None
    requested = positive_id(query.get("page", ["1"])[0], "page number")
    with store.read_snapshot(db_path) as connection:
        items = store.selection_options(db_path, keys=(filter_key,), connection=connection)[filter_key]
        if chosen is None and report["required"] and items:
            chosen = items[0][0]
        if chosen is not None and all(value != chosen for value, _ in items):
            raise ValueError(f'This {FILTER_LABELS[filter_key].lower()} does not exist.')
        all_rows = store.run_report(db_path, slug, chosen, connection=connection)
    last_page = max(1, (len(all_rows) + PAGE_SIZE - 1) // PAGE_SIZE)
    page_number = min(requested, last_page)
    start = (page_number - 1) * PAGE_SIZE
    table = result_table(report["columns"], all_rows[start:start + PAGE_SIZE])
    weight_column, weight_label = REPORT_TOTALS[slug]
    measure_index = report["columns"].index(weight_column)
    weight = sum(row[measure_index] for row in all_rows)

    nav = []
    for key, label in REPORT_NAV.items():
        current = ' aria-current="page"' if slug == key else ""
        nav.append(f'<a href="/reports/{key}"{current}>{h(label)}</a>')
    placeholder = None if report["required"] else f"All {filter_key}"
    options = select_options(items, chosen, placeholder)
    notice = ""
    if allocation_saved:
        notice = '<p class="notice success" role="status">Allocation recorded in this delivery.</p>'
    content = f"""
<main class="shell" id="main"><div id="report-view">
<nav class="report-nav" aria-label="Reports">{''.join(nav)}</nav>{notice}
<section class="report-card" id="report-card" aria-labelledby="report-title">
<div class="report-heading"><div><h1 id="report-title">{h(report["title"])}</h1>
<p class="description">{h(report["description"])}</p></div>
<div class="measure"><span>{h(weight_label)}</span><strong>{weight:,}<small> lb</small></strong></div></div>
<form id="report-filters" class="filters {'wide-select' if report['required'] else ''}" action="/reports/{slug}" method="get">
<label for="filter">{h(FILTER_LABELS[filter_key])}</label>
<select id="filter" name="filter_id">{options}</select>
<button type="submit" class="apply">Apply</button></form>
{table}{pager(slug, chosen, len(all_rows), page_number, last_page)}
</section></div></main>"""
    return page(report["title"], content, "reports")


def allocation_page(db_path, form_token, fields=None, message=None):
    fields = fields or {}
    lists = store.selection_options(db_path, keys=("receipts", "deliveries"))
    receipts = select_options(lists["receipts"], fields.get("receipt_id"), "Choose a lot")
    deliveries = select_options(lists["deliveries"], fields.get("delivery_id"), "Choose a delivery")
    error = f'<p class="notice error" role="alert">{h(message)}</p>' if message else ""
    content = f"""
<main class="shell allocation-page" id="main">
<section class="report-card form-card"><div class="report-heading"><div>
<h1>Record an allocation</h1><p class="description">Assign pounds from one receipt lot to an existing delivery.</p>
</div></div><form method="post" action="/allocations" class="allocation-form">
<input type="hidden" name="token" value="{h(form_token)}">{error}
<div class="field"><label for="receipt">Receipt lot</label>
<select id="receipt" name="receipt_id" required>{receipts}</select></div>
<div class="field"><label for="delivery">Delivery</label>
<select id="delivery" name="delivery_id" required>{deliveries}</select></div>
<div class="field"><label for="pounds">Allocation weight</label>
<div class="weight-input"><input id="pounds" name="pounds" type="number" min="1" step="1"
value="{h(fields.get("pounds",""))}" required aria-describedby="units"><span id="units">lb</span></div></div>
<div class="form-actions"><button class="save" type="submit">Save allocation</button>
<a href="/reports/stock">Cancel</a></div></form></section></main>"""
    return page("Record an allocation", content, "allocate")


def planner_page(db_path, token, fields=None, *, plan=None, signature="", error="", saved=False):
    fields = fields or {}
    choices = store.planner_choices(db_path)
    supplies = select_options(choices["supplies"], fields.get("supply"), "Choose a supply")
    notice = f'<p class="notice error" role="alert">{h(error)}</p>' if error else ""
    inputs = []
    for index in range(1, 4):
        options = select_options(choices["deliveries"], fields.get(f"delivery{index}"),
                                 "Choose a delivery")
        inputs.append(f"""<fieldset class="plan-target"><legend>Delivery {index}</legend>
<div class="field"><label for="delivery{index}">Relief delivery</label>
<select id="delivery{index}" name="delivery{index}">{options}</select></div>
<div class="field"><label for="demand{index}">Requested lb</label>
<input id="demand{index}" name="demand{index}" type="number" min="1" step="1"
value="{h(fields.get(f'demand{index}', ''))}"></div>
<div class="field"><label for="floor{index}">Minimum lb</label>
<input id="floor{index}" name="floor{index}" type="number" min="0" step="1"
value="{h(fields.get(f'floor{index}', ''))}"></div></fieldset>""")
    preview = planner_results(plan, saved) if plan is not None else ""
    confirm = ""
    if plan is not None and plan["lines"] and not saved:
        confirm = ('<div class="form-actions"><button type="submit" class="save" '
                   'form="planner-form" formaction="/planner/save">Save reviewed plan</button></div>')
    content = f"""<main class="shell allocation-page" id="main">
<section class="report-card" aria-labelledby="planner-title">
<div class="report-heading"><div><h1 id="planner-title">Allocation planner</h1>
<p class="description">Split one supply type across up to three deliveries to different relief partners.</p></div></div>
<form id="planner-form" class="allocation-form" method="post" action="/planner/preview">
<input type="hidden" name="token" value="{h(token)}">
<input type="hidden" name="signature" value="{h(signature)}">{notice}
<div class="field"><label for="supply">Supply type</label>
<select id="supply" name="supply" required>{supplies}</select></div>
<p>Enter each delivery’s additional need. Leave unused rows and optional minimums blank.</p>
{''.join(inputs)}
<div class="form-actions"><button class="save" type="submit">Preview split</button></div>
</form>{preview}{confirm}</section></main>"""
    return page("Allocation planner", content, "planner")


def planner_results(plan, saved):
    rows = [(f"D-{delivery:03d}", requested, minimum, proposed, requested - proposed,
             max(0, minimum - proposed))
            for delivery, requested, minimum, proposed in plan["rows"]]
    lines = [(f"R-{lot:03d}", f"D-{delivery:03d}", weight)
             for lot, delivery, weight in plan["lines"]]
    title = "Saved allocation" if saved else "Proposed allocation"
    note = ('<p class="notice success" role="status">All lines were saved.</p>' if saved else
            "<p>Minimum needs are covered first. If stock falls short of the minimums, "
            "pounds are split in proportion to those minimums. Any remaining pounds are "
            "split in proportion to unmet requests. Ties go to the lower delivery ID.</p>")
    manifests = ""
    if saved:
        ids = sorted({delivery for _, delivery, _ in plan["lines"]})
        manifests = "<p>" + " · ".join(
            f'<a href="/reports/manifest?filter_id={delivery}">Manifest D-{delivery:03d}</a>'
            for delivery in ids
        ) + "</p>"
    return f"""<section class="plan-results"><h2>{title}</h2>{note}
<p>Eligible stock at preview: <strong>{plan['available']:,} lb</strong>.
Lots must arrive by {h(plan['cutoff'])} and have no allocation on any selected delivery.</p>
{result_table(("Delivery", "Requested lb", "Minimum lb", "Allocated lb" if saved else "Proposed lb",
               "Unmet lb", "Below minimum lb"), rows)}
<h3>Source lots, oldest first</h3>
{result_table(("Receipt lot", "Delivery", "Weight lb"), lines, table_id="source-lots")}
{manifests}</section>"""


class LedgerHandler(BaseHTTPRequestHandler):
    """Serve only the application's fixed routes and stylesheet."""

    timeout = 10
    server_version = "ReliefResourceLedger"
    sys_version = ""

    def __init__(self, *args, db_path, form_token, **kwargs):
        self.db_path = db_path
        self.form_token = form_token
        super().__init__(*args, **kwargs)

    def send_security_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", CONTENT_POLICY)
        self.send_header("Referrer-Policy", "same-origin")

    def send_body(self, body, content_type="text/html; charset=utf-8", status=200,
                  *, consume_confirmation=False):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_security_headers()
        if consume_confirmation:
            self.set_confirmation("", max_age=0)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def redirect(self, target, *, confirmation=None):
        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header("Location", target)
        self.send_header("Content-Length", "0")
        self.send_security_headers()
        if confirmation is not None:
            self.set_confirmation(confirmation, max_age=60)
        self.end_headers()

    def set_confirmation(self, value, *, max_age):
        self.send_header("Set-Cookie", (
            f"{CONFIRMATION_COOKIE}={value}; Path=/reports/manifest; "
            f"Max-Age={max_age}; HttpOnly; SameSite=Strict"
        ))

    def confirmation(self, delivery_id):
        message = f"allocation saved:{delivery_id}".encode()
        return hmac.digest(self.form_token.encode(), message, "sha256").hex()

    def has_confirmation(self, delivery_id):
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except CookieError:
            return False
        cookie = cookies.get(CONFIRMATION_COOKIE)
        return cookie is not None and secrets.compare_digest(
            cookie.value.encode(), self.confirmation(delivery_id).encode()
        )

    def trusted_request(self):
        port = self.server.server_port
        allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if port == 80:
            allowed.update(("127.0.0.1", "localhost"))
        hosts = self.headers.get_all("Host", [])
        if len(hosts) != 1 or hosts[0].lower() not in allowed:
            self.issue("Invalid host", "Open the local address printed by the application.", 400)
            return False
        if self.command == "POST":
            origins = self.headers.get_all("Origin", [])
            if origins and origins != [f"http://{hosts[0].lower()}"]:
                self.issue("Invalid origin", "Open the allocation form in this application.", 403)
                return False
        return True

    def issue(self, title, detail, status):
        body = (f'<main class="shell problem" id="main"><h1>{h(title)}</h1>'
                f'<p>{h(detail)}</p><a href="/reports/stock">Return to reports</a></main>')
        self.send_body(page(title, body, ""), status=status)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self.trusted_request():
            return
        try:
            address = urlsplit(self.path)
            if address.path in {"/", "/community/volunteer", "/community/donate", "/community/resources", "/community/rescue"}:
                content = ('<main class="shell allocation-page" id="main"><section class="community report-card" id="community">'
                           '<noscript>Enable JavaScript to choose a role.</noscript></section></main>'
                           '<script defer src="/static/community.js"></script>')
                self.send_body(page("Community relief", content, "community"))
            elif address.path in STATIC_FILES:
                self.send_body((PROJECT / address.path[1:]).read_bytes(), STATIC_FILES[address.path])
            elif address.path == "/allocations/new":
                self.send_body(allocation_page(self.db_path, self.form_token))
            elif address.path == "/planner":
                self.send_body(planner_page(self.db_path, self.form_token))
            elif address.path.startswith("/reports/") and address.path[9:] in REPORT_NAV:
                query = parse_qs(address.query, keep_blank_values=True, max_num_fields=12)
                if any(len(values) != 1 for values in query.values()):
                    raise ValueError("A report parameter was supplied more than once.")
                slug = address.path[9:]
                selected = query.get("filter_id", [""])[0]
                saved = (self.command == "GET" and slug == "manifest" and bool(selected)
                         and self.has_confirmation(selected))
                self.send_body(report_page(self.db_path, slug, query, allocation_saved=saved),
                               consume_confirmation=saved)
            else:
                self.issue("Page unavailable", "Choose a report to continue.", 404)
        except ValueError as exc:
            self.issue("Invalid report selection", str(exc), 400)
        except sqlite3.Error as exc:
            self.log_error("Database error: %s", exc)
            self.issue("Database unavailable", "Reload the report and try again.", 503)

    def do_POST(self):
        if not self.trusted_request():
            return
        if self.path == "/community/api":
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if self.headers.get_content_type() != "application/json" or not 0 < size <= 2048:
                    raise ValueError("Invalid request.")
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict):
                    raise ValueError("Invalid request.")
                result = coordination.coordinate(data)
                self.send_body(json.dumps(result), "application/json")
            except (ValueError, KeyError, TypeError) as exc:
                self.send_body(str(exc), "text/plain", status=400)
            return
        if self.path not in {"/allocations", "/planner/preview", "/planner/save"}:
            self.issue("Page unavailable", "Choose a report to continue.", 404)
            return
        if self.headers.get_content_type() != "application/x-www-form-urlencoded":
            self.issue("Unsupported form", "Use the allocation form to save a record.", 415)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 8192:
                raise ValueError("Invalid form size.")
            values = parse_qs(self.rfile.read(size).decode("utf-8"), keep_blank_values=True,
                              strict_parsing=True, max_num_fields=12)
            if any(len(v) != 1 for v in values.values()):
                raise ValueError("A form field was submitted more than once.")
            fields = {k: v[0] for k, v in values.items()}
        except (UnicodeError, ValueError):
            self.issue("Invalid form", "Open the allocation form and submit it again.", 400)
            return
        if not secrets.compare_digest(fields.get("token", "").encode(), self.form_token.encode()):
            self.issue("Form expired", "Reopen the form and try again.", 403)
            return
        if self.path.startswith("/planner/"):
            self.submit_plan(fields)
            return
        try:
            delivery = fields.get("delivery_id", "")
            store.record_allocation(self.db_path, fields.get("receipt_id", ""), delivery,
                                    fields.get("pounds", ""))
        except ValueError as exc:
            self.send_body(allocation_page(self.db_path, self.form_token, fields, str(exc)),
                           status=422)
            return
        except sqlite3.Error as exc:
            self.log_error("Database error: %s", exc)
            self.issue("Database unavailable", "Reload the form and try again.", 503)
            return
        delivery_id = str(int(delivery))
        self.redirect(f"/reports/manifest?filter_id={delivery_id}",
                      confirmation=self.confirmation(delivery_id))

    def submit_plan(self, fields):
        try:
            if self.path == "/planner/preview":
                plan, signature = store.preview_plan(self.db_path, fields, self.form_token)
                self.send_body(planner_page(self.db_path, self.form_token, fields,
                                            plan=plan, signature=signature))
                return
            plan, signature, saved = store.save_plan(self.db_path, fields, self.form_token)
            warning = "" if saved else "The proposal changed. Review the new split before saving."
            self.send_body(planner_page(self.db_path, self.form_token, fields, plan=plan,
                                        signature=signature, saved=saved, error=warning),
                           status=200 if saved else 409)
        except ValueError as exc:
            self.send_body(planner_page(self.db_path, self.form_token, fields, error=str(exc)),
                           status=422)
        except sqlite3.Error as exc:
            self.log_error("Allocation planner database error: %s", exc)
            self.issue("Plan unavailable", "Open the planner and calculate a fresh proposal.", 503)


def main():
    parser = argparse.ArgumentParser(description="Start the A.T.L.A.S. local web app.")
    parser.add_argument("--db", type=Path, default=PROJECT / "data" / "relief.sqlite",
                        help="Database file to create from database.sql or reopen.")
    parser.add_argument("--port", default=8000, type=int, help="Local HTTP port (default 8000).")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("Use a port from 0 to 65535.")
    try:
        args.db.parent.mkdir(parents=True, exist_ok=True)
        store.initialize(args.db)
        handler = partial(LedgerHandler, db_path=args.db, form_token=secrets.token_urlsafe(32))
        server = ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.exit(1, f"Could not start A.T.L.A.S.: {exc}\n")
    with server:
        print(f"Open http://127.0.0.1:{server.server_port} in your browser.", flush=True)
        print("Press Ctrl+C to stop.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
