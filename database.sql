-- Relief Resource Ledger • SQLite schema and fictional autumn 2026 demonstration data.
-- The application loads this export in a single transaction on first launch.
PRAGMA foreign_keys = ON;

CREATE TABLE warehouses (
    warehouse_id INTEGER PRIMARY KEY,
    warehouse_name TEXT NOT NULL UNIQUE CHECK (length(trim(warehouse_name)) > 0),
    neighborhood TEXT NOT NULL CHECK (length(trim(neighborhood)) > 0)
);

CREATE TABLE supply_types (
    supply_type_id INTEGER PRIMARY KEY,
    category TEXT NOT NULL CHECK (length(trim(category)) > 0),
    item_name TEXT NOT NULL CHECK (length(trim(item_name)) > 0),
    UNIQUE (category, item_name)
);

CREATE TABLE inventory_items (
    item_id INTEGER PRIMARY KEY,
    warehouse_id INTEGER NOT NULL REFERENCES warehouses (warehouse_id),
    supply_type_id INTEGER NOT NULL REFERENCES supply_types (supply_type_id),
    storage_bin TEXT NOT NULL CHECK (length(trim(storage_bin)) > 0),
    UNIQUE (warehouse_id, storage_bin)
);

CREATE TABLE receipts (
    receipt_id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES inventory_items (item_id),
    received_on TEXT NOT NULL CHECK (
        received_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
        AND date(received_on, '+0 days') IS received_on
    ),
    received_lb INTEGER NOT NULL CHECK (typeof(received_lb) = 'integer' AND received_lb > 0)
);

CREATE TABLE partners (
    partner_id INTEGER PRIMARY KEY,
    partner_name TEXT NOT NULL UNIQUE CHECK (length(trim(partner_name)) > 0),
    neighborhood TEXT NOT NULL CHECK (length(trim(neighborhood)) > 0)
);

CREATE TABLE deliveries (
    delivery_id INTEGER PRIMARY KEY,
    partner_id INTEGER NOT NULL REFERENCES partners (partner_id),
    delivered_on TEXT NOT NULL CHECK (
        delivered_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
        AND date(delivered_on, '+0 days') IS delivered_on
    )
);

CREATE TABLE allocations (
    receipt_id INTEGER NOT NULL REFERENCES receipts (receipt_id),
    delivery_id INTEGER NOT NULL REFERENCES deliveries (delivery_id),
    allocated_lb INTEGER NOT NULL CHECK (typeof(allocated_lb) = 'integer' AND allocated_lb > 0),
    PRIMARY KEY (receipt_id, delivery_id)
) WITHOUT ROWID;

CREATE INDEX receipts_by_inventory_item ON receipts (item_id);
CREATE INDEX deliveries_by_partner ON deliveries (partner_id);
CREATE INDEX allocations_by_delivery ON allocations (delivery_id);

-- A lot may be split, but its deliveries cannot collectively exceed its weight.
-- Subtract the sum from capacity before comparing to avoid addition overflow.
CREATE TRIGGER allocation_insert_guard
BEFORE INSERT ON allocations
BEGIN
    SELECT RAISE(ABORT, 'This lot already has an allocation on this delivery.')
    WHERE EXISTS (
        SELECT 1 FROM allocations
        WHERE receipt_id = NEW.receipt_id AND delivery_id = NEW.delivery_id
    );
    SELECT RAISE(ABORT, 'The delivery date is earlier than the receipt date.')
    WHERE (SELECT delivered_on FROM deliveries WHERE delivery_id = NEW.delivery_id)
        < (SELECT received_on FROM receipts WHERE receipt_id = NEW.receipt_id);
    SELECT RAISE(ABORT, 'This lot has too few pounds available.')
    WHERE NEW.allocated_lb > (SELECT received_lb FROM receipts WHERE receipt_id = NEW.receipt_id)
        - (SELECT COALESCE(SUM(allocated_lb), 0) FROM allocations WHERE receipt_id = NEW.receipt_id);
END;

CREATE TRIGGER allocation_update_guard
BEFORE UPDATE ON allocations
BEGIN
    SELECT RAISE(ABORT, 'The delivery date is earlier than the receipt date.')
    WHERE (SELECT delivered_on FROM deliveries WHERE delivery_id = NEW.delivery_id)
        < (SELECT received_on FROM receipts WHERE receipt_id = NEW.receipt_id);
    SELECT RAISE(ABORT, 'This lot has too few pounds available.')
    WHERE NEW.allocated_lb > (SELECT received_lb FROM receipts WHERE receipt_id = NEW.receipt_id)
        - (SELECT COALESCE(SUM(allocated_lb), 0) FROM allocations
           WHERE receipt_id = NEW.receipt_id
             AND NOT (receipt_id = OLD.receipt_id AND delivery_id = OLD.delivery_id));
END;

CREATE TRIGGER receipt_update_guard
BEFORE UPDATE OF received_on, received_lb ON receipts
BEGIN
    SELECT RAISE(ABORT, 'Receipt weight cannot be less than its allocated weight.')
    WHERE NEW.received_lb < (
        SELECT COALESCE(SUM(allocated_lb), 0) FROM allocations WHERE receipt_id = OLD.receipt_id
    );
    SELECT RAISE(ABORT, 'A recorded delivery predates the proposed receipt date.')
    WHERE EXISTS (
        SELECT 1 FROM allocations a JOIN deliveries d ON d.delivery_id = a.delivery_id
        WHERE a.receipt_id = OLD.receipt_id AND d.delivered_on < NEW.received_on
    );
END;

CREATE TRIGGER delivery_update_guard
BEFORE UPDATE OF delivered_on ON deliveries
BEGIN
    SELECT RAISE(ABORT, 'The proposed delivery date is earlier than an allocated receipt.')
    WHERE EXISTS (
        SELECT 1 FROM allocations a JOIN receipts h ON h.receipt_id = a.receipt_id
        WHERE a.delivery_id = OLD.delivery_id AND h.received_on > NEW.delivered_on
    );
END;

INSERT INTO warehouses (warehouse_id, warehouse_name, neighborhood) VALUES
    (1, 'Cedar Gate', 'North End'),
    (2, 'Alder Street', 'Riverside'),
    (3, 'Canal Bend', 'Canal Ward'),
    (4, 'Station Hill', 'Old Station'),
    (5, 'Juniper Commons', 'West End'),
    (6, 'Mill Creek', 'Mill District'),
    (7, 'Beech Terrace', 'East Ridge'),
    (8, 'Schoolhouse Yard', 'South End'),
    (9, 'Stonebridge', 'Brookside'),
    (10, 'Meadow Lane', 'Fairview');

INSERT INTO supply_types (supply_type_id, category, item_name) VALUES
    (1, 'Grain', 'Rice'),
    (2, 'Staple', 'Beans'),
    (3, 'Canned', 'Soup'),
    (4, 'Grain', 'Flour'),
    (5, 'Staple', 'Oats'),
    (6, 'Grain', 'Pasta'),
    (7, 'Legumes', 'Lentils'),
    (8, 'Grain', 'Cornmeal'),
    (9, 'Legumes', 'Chickpeas'),
    (10, 'Grain', 'Barley');

INSERT INTO inventory_items (item_id, warehouse_id, supply_type_id, storage_bin) VALUES
    (1, 1, 1, 'A1'), (2, 2, 2, 'A1'), (3, 3, 3, 'W1'),
    (4, 1, 4, 'A2'), (5, 4, 5, 'H1'), (6, 5, 4, 'S1'),
    (7, 6, 6, 'M1'), (8, 7, 7, 'B1'), (9, 8, 8, 'Y1'),
    (10, 9, 9, 'E1'), (11, 2, 6, 'A2'), (12, 3, 10, 'W2'),
    (13, 4, 8, 'H2'), (14, 6, 7, 'M2'), (15, 10, 10, 'C1');

INSERT INTO receipts (receipt_id, item_id, received_on, received_lb) VALUES
    (1, 1, '2026-09-04', 160), (2, 2, '2026-09-05', 125),
    (3, 3, '2026-09-06', 90),  (4, 1, '2026-09-12', 135),
    (5, 4, '2026-09-15', 150), (6, 6, '2026-09-18', 115),
    (7, 5, '2026-09-22', 105), (8, 10, '2026-09-26', 85),
    (9, 4, '2026-10-02', 140), (10, 7, '2026-10-06', 165),
    (11, 11, '2026-10-09', 120), (12, 9, '2026-10-13', 100),
    (13, 12, '2026-10-17', 130), (14, 13, '2026-10-20', 95),
    (15, 7, '2026-10-23', 115), (16, 8, '2026-10-28', 80),
    (17, 14, '2026-11-02', 110), (18, 9, '2026-11-05', 95),
    (19, 8, '2026-11-09', 105), (20, 12, '2026-11-12', 100),
    (21, 14, '2026-11-17', 85), (22, 13, '2026-11-20', 90);

INSERT INTO partners (partner_id, partner_name, neighborhood) VALUES
    (1, 'North End Shelter', 'North End'),
    (2, 'Riverside Relief Center', 'Riverside'),
    (3, 'Canal Ward Relief Center', 'Canal Ward'),
    (4, 'Station Hill Shelter', 'Old Station'),
    (5, 'Juniper Shelter', 'West End'),
    (6, 'Mill District Relief Center', 'Mill District'),
    (7, 'East Ridge Shelter', 'East Ridge'),
    (8, 'South End Relief Center', 'South End'),
    (9, 'Brookside Shelter', 'Brookside'),
    (10, 'Fairview Shelter', 'Fairview');

INSERT INTO deliveries (delivery_id, partner_id, delivered_on) VALUES
    (1, 1, '2026-09-07'), (2, 2, '2026-09-10'),
    (3, 3, '2026-09-16'), (4, 1, '2026-09-20'),
    (5, 4, '2026-09-24'), (6, 5, '2026-09-29'),
    (7, 6, '2026-10-07'), (8, 7, '2026-10-12'),
    (9, 1, '2026-10-16'), (10, 8, '2026-10-22'),
    (11, 9, '2026-10-30'), (12, 2, '2026-11-06'),
    (13, 5, '2026-11-13'), (14, 1, '2026-11-18'),
    (15, 6, '2026-11-23'), (16, 10, '2026-11-24');

INSERT INTO allocations (receipt_id, delivery_id, allocated_lb) VALUES
    (1, 1, 72), (2, 1, 45), (3, 1, 30),
    (1, 2, 48), (2, 2, 80),
    (3, 3, 60), (4, 3, 75),
    (1, 4, 40), (4, 4, 60), (5, 4, 85),
    (5, 5, 65), (6, 5, 55),
    (6, 6, 60), (7, 6, 80),
    (8, 7, 85), (9, 7, 70),
    (9, 8, 70), (10, 8, 95),
    (10, 9, 70), (11, 9, 80),
    (11, 10, 40), (12, 10, 80), (13, 10, 65),
    (13, 11, 65), (14, 11, 95), (15, 11, 50),
    (15, 12, 65), (16, 12, 55), (17, 12, 75),
    (17, 13, 35), (18, 13, 65), (19, 13, 45),
    (19, 14, 60), (20, 14, 70),
    (21, 15, 40), (22, 15, 45);

-- Used at startup to recognize a previously initialized application database.
PRAGMA application_id = 1381189188;
PRAGMA user_version = 1;
