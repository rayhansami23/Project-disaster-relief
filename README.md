# A.T.L.A.S.

**Allocation and Tracking for Logistics, Aid, and Supplies**

A.T.L.A.S. tracks emergency food supplies held at warehouses and allocated to relief partners during a fictional disaster response. The local web application includes five SQL reports and a form for assigning pounds from a receipt lot to a delivery. Its sample records are fictional.

![Available receipt lots report showing remaining emergency food stock by warehouse](docs/available-lots.png)

## Database design

The SQLite schema tracks supply types, warehouses, inventory items, receipts, relief partners, deliveries, and allocations. Each allocation connects one receipt lot to one delivery. The database prevents duplicate allocations, deliveries dated before receipt, and allocations above the lot’s available weight.

[Entity–relationship diagram](docs/conceptual-er.png) · [Relational schema](docs/relational-schema.png)

## Run the application

1. Clone the repository or extract the source archive, then open a terminal in the folder containing `app.py`.
2. Use Python 3.10 or later. The app uses SQLite through Python’s standard library.
3. On Windows, run `py -3 app.py`. On macOS or Linux, run `python3 app.py`.
4. Open the address printed in the terminal, normally `http://127.0.0.1:8000`. Leave the terminal open while using the app. Press Ctrl+C to stop.

On first launch the app creates `data/relief.sqlite` from `database.sql`. It reopens the same file on later launches, preserving saved allocations. To start a separate copy of the sample data, pass a new file path, for example `py -3 app.py --db data/demo.sqlite --port 8001`. Open the printed address for that instance.

## Explore the reports

| Report | Question |
| --- | --- |
| Available lots | Which receipt lots still have supplies available, and which were received first? |
| Warehouse totals | How many pounds were received, allocated and left at each warehouse? |
| Partner donations | How many loaded deliveries, distinct lots and pounds did each partner receive? |
| Delivery manifest | Which warehouse lots contributed to a particular delivery? |
| Lot trace | Which partners received supplies from one receipt lot? |

Choose a selection and click **Apply**. The weight above the results is the total for the entire selected result. Use **Next** or **Previous** to move through long results. Expand **View SQL query** to see the SELECT statement the application executed.

Under **Available lots**, expand **Database summary** below **View SQL query** to check the live row count for each of the seven tables and the received, allocated and available weights across all warehouses.

## Try one allocation

Using a fresh database, open **Record allocation**. Select receipt lot **R-022**, delivery **D-016**, and enter **10** pounds. Click **Save allocation**. The app opens the updated delivery manifest for Fairview Shelter. Reopen **Lot trace** and select R-022 to follow the same 10 pounds from the receipt side. The available weight falls from 220 lb to 210 lb across all warehouses.

The database checks the receipt date, remaining pounds and lot–delivery pair on each save. A second attempt to add the same pair displays the reason on the form. Changes and reports are handled through the browser interface.

## Test the app

Run `python tests/check_app.py` from the project folder. The test starts the app on an available loopback port, exercises the reports and allocation form, and verifies persistence using a temporary database.

## Plan a shortage allocation

1. Open **Plan allocations** and choose **Cornmeal (Grain)** on a fresh database.
2. Choose **D-014** and **D-016**. Request **40 lb** and **30 lb** respectively, with a **15 lb minimum** for each.
3. Select **Preview split**. The common stock pool has **50 lb**. The proposed split is **28 lb** and **22 lb**, with **20 lb** unmet in total. The preview also shows the source receipts.
4. Adjust requests and preview again, or select **Save reviewed plan**. Follow the resulting links to view each delivery manifest.

The planner covers minimums first and distributes remaining pounds in proportion to unmet requests. If the minimums themselves exceed stock, the planner splits stock proportionally across minimums. It assigns whole pounds and breaks rounding ties by delivery ID. It pulls from the oldest eligible lots first.

The common stock pool includes lots received by the earliest selected delivery date and excludes lots already assigned to any selected delivery. This gives every selected partner access to the same pool. Saving recalculates the proposal in a SQLite write transaction. If the split or its source rows have changed since preview, the app returns the new proposal for review. The same transaction saves all confirmed lines.

[Allocation planner design and implementation plan](docs/allocation-planner.md)

## Deployment scope

This course prototype runs on `127.0.0.1` and uses fictional records. The bundled server is designed for local demonstrations. Public hosting would need a production web server, authentication, and authorization for changing allocations. The seeded SQL file is tracked in Git. Runtime database files are ignored.

## Source files

| File | Purpose |
| --- | --- |
| `app.py` | Local HTTP server, forms, routing, pagination and HTML rendering |
| `store.py` | Database initialization, parameterized report queries and allocation transaction |
| `planner.py` | Whole-pound shortage allocation and source lot assignment |
| `database.sql` | SQLite schema, constraints, indexes, triggers and initial data |
| `static/ledger.css` | Responsive layout and styling |

[Photograph credits and public-domain source records](docs/photo-credits.md).
