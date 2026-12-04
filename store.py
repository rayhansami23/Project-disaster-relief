"""SQLite data access for Relief Resource Ledger. All weights are pounds."""

import re
import sqlite3
import json
import hmac
from contextlib import closing, contextmanager, nullcontext
from pathlib import Path

from planner import propose


EXPORT = Path(__file__).with_name("database.sql")
APPLICATION_ID = 1381189188
TABLES = ("warehouses", "supply_types", "inventory_items", "receipts", "partners", "deliveries", "allocations")


REPORTS = {
    "stock": {
        "title": "Available receipt lots",
        "description": "Find available emergency supply lots, oldest first.",
        "columns": ("Lot", "Warehouse", "Supply type", "Received", "Available lb"),
        "filter": "warehouses",
        "required": False,
        "sql": """
SELECT printf('R-%03d', h.receipt_id) AS lot,
       o.warehouse_name, v.item_name || ' ' || lower(v.category) AS supply_type,
       h.received_on, h.received_lb - COALESCE(SUM(a.allocated_lb), 0) AS available_lb
FROM receipts h
JOIN inventory_items p ON p.item_id = h.item_id
JOIN warehouses o ON o.warehouse_id = p.warehouse_id
JOIN supply_types v ON v.supply_type_id = p.supply_type_id
LEFT JOIN allocations a ON a.receipt_id = h.receipt_id
WHERE :filter_id IS NULL OR o.warehouse_id = :filter_id
GROUP BY h.receipt_id, o.warehouse_name, v.item_name, v.category, h.received_on, h.received_lb
HAVING h.received_lb - COALESCE(SUM(a.allocated_lb), 0) > 0
ORDER BY h.received_on, h.receipt_id""".strip(),
    },
    "warehouses": {
        "title": "Warehouse receipt totals",
        "description": "Compare supplies received, allocated and available at each warehouse.",
        "columns": ("Warehouse", "Lots", "Received lb", "Allocated lb", "Available lb"),
        "filter": "warehouses",
        "required": False,
        "sql": """
WITH lot_donations AS (
    SELECT receipt_id, SUM(allocated_lb) AS donated_lb
    FROM allocations GROUP BY receipt_id
)
SELECT o.warehouse_name, COUNT(h.receipt_id) AS lots,
       COALESCE(SUM(h.received_lb), 0) AS received_lb,
       COALESCE(SUM(ld.donated_lb), 0) AS allocated_lb,
       COALESCE(SUM(h.received_lb), 0) - COALESCE(SUM(ld.donated_lb), 0) AS available_lb
FROM warehouses o
LEFT JOIN inventory_items p ON p.warehouse_id = o.warehouse_id
LEFT JOIN receipts h ON h.item_id = p.item_id
LEFT JOIN lot_donations ld ON ld.receipt_id = h.receipt_id
WHERE :filter_id IS NULL OR o.warehouse_id = :filter_id
GROUP BY o.warehouse_id, o.warehouse_name
ORDER BY received_lb DESC, o.warehouse_name""".strip(),
    },
    "partners": {
        "title": "Partner donations",
        "description": "Compare resources allocated to relief partners across deliveries and source lots.",
        "columns": ("Partner", "Deliveries", "Lots", "Donated lb"),
        "filter": "partners",
        "required": False,
        "sql": """
SELECT p.partner_name, COUNT(DISTINCT a.delivery_id) AS deliveries,
       COUNT(DISTINCT a.receipt_id) AS lots, COALESCE(SUM(a.allocated_lb), 0) AS donated_lb
FROM partners p
LEFT JOIN deliveries d ON d.partner_id = p.partner_id
LEFT JOIN allocations a ON a.delivery_id = d.delivery_id
WHERE :filter_id IS NULL OR p.partner_id = :filter_id
GROUP BY p.partner_id, p.partner_name
ORDER BY donated_lb DESC, p.partner_name""".strip(),
    },
    "manifest": {
        "title": "Delivery manifest",
        "description": "Identify each source lot and its weight in one delivery.",
        "columns": ("Lot", "Received", "Warehouse", "Supply type", "Loaded lb"),
        "filter": "deliveries",
        "required": True,
        "sql": """
SELECT printf('R-%03d', h.receipt_id) AS lot, h.received_on, o.warehouse_name,
       v.item_name || ' ' || lower(v.category) AS supply_type, a.allocated_lb
FROM allocations a
JOIN receipts h ON h.receipt_id = a.receipt_id
JOIN inventory_items p ON p.item_id = h.item_id
JOIN warehouses o ON o.warehouse_id = p.warehouse_id
JOIN supply_types v ON v.supply_type_id = p.supply_type_id
WHERE a.delivery_id = :filter_id
ORDER BY h.received_on, h.receipt_id""".strip(),
    },
    "trace": {
        "title": "Receipt lot trace",
        "description": "Follow a single lot to the partners that received it.",
        "columns": ("Delivery", "Delivered", "Partner", "Donated lb"),
        "filter": "receipts",
        "required": True,
        "sql": """
SELECT printf('D-%03d', d.delivery_id) AS delivery, d.delivered_on,
       p.partner_name, a.allocated_lb
FROM allocations a
JOIN deliveries d ON d.delivery_id = a.delivery_id
JOIN partners p ON p.partner_id = d.partner_id
WHERE a.receipt_id = :filter_id
ORDER BY d.delivered_on, d.delivery_id""".strip(),
    },
}


CHOICES = {
    "supplies": "SELECT supply_type_id, item_name || ' (' || category || ')' "
                "FROM supply_types ORDER BY item_name, category, supply_type_id",
    "warehouses": "SELECT warehouse_id, warehouse_name FROM warehouses ORDER BY warehouse_name",
    "partners": "SELECT partner_id, partner_name FROM partners ORDER BY partner_name",
    "deliveries": """
        SELECT d.delivery_id, printf('D-%03d', d.delivery_id) || ' · ' ||
               d.delivered_on || ' · ' || p.partner_name
        FROM deliveries d JOIN partners p ON p.partner_id = d.partner_id
        ORDER BY d.delivery_id""",
    "receipts": """
        SELECT h.receipt_id, printf('R-%03d', h.receipt_id) || ' · ' || h.received_on ||
               ' · ' || o.warehouse_name || ' · ' || v.item_name ||
               printf(' (%d lb available)', h.received_lb - COALESCE(SUM(a.allocated_lb), 0))
        FROM receipts h
        JOIN inventory_items p ON p.item_id = h.item_id
        JOIN warehouses o ON o.warehouse_id = p.warehouse_id
        JOIN supply_types v ON v.supply_type_id = p.supply_type_id
        LEFT JOIN allocations a ON a.receipt_id = h.receipt_id
        GROUP BY h.receipt_id, h.received_on, o.warehouse_name, v.item_name, h.received_lb
        ORDER BY h.receipt_id""",
}


def _connect(path):
    db = sqlite3.connect(path, timeout=10)
    db.execute("PRAGMA foreign_keys = ON")
    return db


def initialize(path):
    """Create and seed an empty database exactly once, even across two first launches."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with closing(_connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        database_id = db.execute("PRAGMA application_id").fetchone()[0]
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if database_id == APPLICATION_ID and version == 1:
            return
        if database_id or version or db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
            raise ValueError("This file already contains another database or an unsupported version.")

        # executescript commits a pending transaction. Execute complete statements instead
        # so that startup holds its write lock until both the schema and data are durable.
        statement = ""
        for line in EXPORT.read_text(encoding="utf-8").splitlines(keepends=True):
            statement += line
            if sqlite3.complete_statement(statement):
                db.execute(statement)
                statement = ""
        if statement.strip():
            raise ValueError("The database export ends with an incomplete statement.")


@contextmanager
def read_snapshot(path):
    """Keep the report and its totals on the same SQLite snapshot."""
    with closing(_connect(path)) as db:
        db.execute("BEGIN")
        yield db


def stats(path, *, connection=None):
    """Report overall received, donated and remaining pounds, plus distinct recipients."""
    with (nullcontext(connection) if connection is not None else closing(_connect(path))) as db:
        received, allocated, served = db.execute("""
            SELECT (SELECT COALESCE(SUM(received_lb), 0) FROM receipts),
                   COALESCE(SUM(a.allocated_lb), 0), COUNT(DISTINCT d.partner_id)
            FROM allocations a JOIN deliveries d ON d.delivery_id = a.delivery_id
        """).fetchone()
    return {
        "received_lb": received,
        "allocated_lb": allocated,
        "available_lb": received - allocated,
        "partners_served": served,
    }


def table_counts(path, *, connection=None):
    """Count every application table using a fixed list of schema identifiers."""
    with (nullcontext(connection) if connection is not None else closing(_connect(path))) as db:
        return {name: db.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] for name in TABLES}


def selection_options(path, *, keys=CHOICES, connection=None):
    with (nullcontext(connection) if connection is not None else closing(_connect(path))) as db:
        return {key: db.execute(CHOICES[key]).fetchall() for key in keys}


def _positive_integer(value, field):
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError(f"{field} must be a positive whole number.")
    digits = str(value).strip()
    if not re.fullmatch(r"[0-9]{1,19}", digits) or not (0 < int(digits) <= 2**63 - 1):
        raise ValueError(f"{field} must be a positive whole number within the supported range.")
    return int(digits)


def run_report(path, slug, filter_id=None, *, connection=None):
    if slug not in REPORTS:
        raise ValueError("Choose one of the five reports.")
    report = REPORTS[slug]
    with (nullcontext(connection) if connection is not None else closing(_connect(path))) as db:
        if filter_id is None and report["required"]:
            first = db.execute(CHOICES[report["filter"]]).fetchone()
            if first is None:
                return []
            filter_id = first[0]
        if filter_id is not None:
            filter_id = _positive_integer(filter_id, "Selection")
        return db.execute(report["sql"], {"filter_id": filter_id}).fetchall()


def record_allocation(path, receipt_id, delivery_id, pounds):
    """Atomically add one lot to an existing delivery. Never silently replace an allocation."""
    receipt_id = _positive_integer(receipt_id, "Receipt lot")
    delivery_id = _positive_integer(delivery_id, "Delivery")
    pounds = _positive_integer(pounds, "Weight")
    try:
        with closing(_connect(path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM receipts WHERE receipt_id = ?", (receipt_id,)).fetchone():
                raise ValueError("Choose an existing receipt lot.")
            if not db.execute("SELECT 1 FROM deliveries WHERE delivery_id = ?", (delivery_id,)).fetchone():
                raise ValueError("Choose an existing delivery.")
            db.execute(
                "INSERT INTO allocations (receipt_id, delivery_id, allocated_lb) VALUES (?, ?, ?)",
                (receipt_id, delivery_id, pounds),
            )
    except sqlite3.IntegrityError as error:
        raise ValueError(str(error)) from error


def planner_choices(path):
    return selection_options(path, keys=("supplies", "deliveries"))


def _build_plan(db, fields):
    supply = _positive_integer(fields.get("supply", ""), "Supply type")
    if not db.execute("SELECT 1 FROM supply_types WHERE supply_type_id = ?", (supply,)).fetchone():
        raise ValueError("Choose an existing supply type.")
    requests = []
    for index in range(1, 4):
        delivery, demand, floor = (fields.get(f"{name}{index}", "")
                                   for name in ("delivery", "demand", "floor"))
        if not any((delivery, demand, floor)):
            continue
        delivery = _positive_integer(delivery, f"Delivery in row {index}")
        demand = _positive_integer(demand, f"Requested pounds in row {index}")
        floor = 0 if floor in ("", "0") else _positive_integer(floor, f"Minimum in row {index}")
        if floor > demand:
            raise ValueError(f"The minimum in row {index} cannot exceed the request.")
        requests.append((delivery, demand, floor))
    ids = sorted(delivery for delivery, _, _ in requests)
    if not ids or len(set(ids)) != len(ids):
        raise ValueError("Choose one to three different deliveries.")
    placeholders = ", ".join("?" for _ in ids)
    deliveries = db.execute(f"""
        SELECT partner_id, delivered_on FROM deliveries
        WHERE delivery_id IN ({placeholders})
    """, ids).fetchall()
    if len(deliveries) != len(ids) or len({partner for partner, _ in deliveries}) != len(ids):
        raise ValueError("Choose existing deliveries for different relief partners.")
    cutoff = min(date for _, date in deliveries)
    lots = db.execute(f"""
        SELECT r.receipt_id, r.received_lb - COALESCE(SUM(a.allocated_lb), 0) AS available
        FROM receipts r
        JOIN inventory_items i ON i.item_id = r.item_id
        LEFT JOIN allocations a ON a.receipt_id = r.receipt_id
        WHERE i.supply_type_id = ? AND r.received_on <= ?
          AND NOT EXISTS (
              SELECT 1 FROM allocations existing
              WHERE existing.receipt_id = r.receipt_id AND existing.delivery_id IN ({placeholders})
          )
        GROUP BY r.receipt_id
        HAVING available > 0
        ORDER BY r.received_on, r.receipt_id
    """, (supply, cutoff, *ids)).fetchall()
    rows, lines = propose(requests, lots)
    return {"supply": supply, "rows": rows, "lines": lines, "cutoff": cutoff,
            "available": sum(weight for _, weight in lots)}


def _signed_plan(plan, secret):
    payload = json.dumps(plan, sort_keys=True, separators=(",", ":"))
    return hmac.digest(secret.encode(), ("relief-plan:" + payload).encode(), "sha256").hex()


def preview_plan(path, fields, secret):
    with read_snapshot(path) as db:
        plan = _build_plan(db, fields)
    return plan, _signed_plan(plan, secret)


def save_plan(path, fields, secret):
    """Recompute under the write lock and save precisely the reviewed allocation."""
    with closing(_connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        plan = _build_plan(db, fields)
        signature = _signed_plan(plan, secret)
        if not hmac.compare_digest(fields.get("signature", "").encode(), signature.encode()):
            return plan, signature, False
        if not plan["lines"]:
            raise ValueError("There are no proposed pounds to save.")
        db.executemany(
            "INSERT INTO allocations (receipt_id, delivery_id, allocated_lb) VALUES (?, ?, ?)",
            plan["lines"],
        )
        return plan, signature, True
