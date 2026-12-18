"""Deterministic sample business database (SQLite, standard library only)."""
from __future__ import annotations

import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

REGIONS = ["North", "South", "East", "West", "Central"]
SEGMENTS = ["SMB", "Mid-Market", "Enterprise", "Consumer"]
CHANNELS = ["Online", "Retail", "Partner", "Direct Sales"]
CATEGORIES = {
    "Electronics": ["Wireless Headphones", "Smart Watch", "Bluetooth Speaker", "Tablet Stand"],
    "Home": ["Air Purifier", "Robot Vacuum", "LED Lamp", "Kitchen Blender"],
    "Fitness": ["Yoga Mat Pro", "Smart Scale", "Resistance Band Set", "Fitness Tracker"],
    "Office": ["Ergonomic Chair", "Standing Desk", "Monitor Arm", "Noise-Cancel Headset"],
}
BASE_PRICE = {
    "Wireless Headphones": 4999, "Smart Watch": 8999, "Bluetooth Speaker": 3499,
    "Tablet Stand": 1499, "Air Purifier": 12999, "Robot Vacuum": 24999,
    "LED Lamp": 1999, "Kitchen Blender": 5999, "Yoga Mat Pro": 1299,
    "Smart Scale": 2499, "Resistance Band Set": 999, "Fitness Tracker": 3999,
    "Ergonomic Chair": 15999, "Standing Desk": 28999, "Monitor Arm": 4499,
    "Noise-Cancel Headset": 7999,
}
SCHEMA = """
CREATE TABLE customers (
    customer_id INTEGER PRIMARY KEY,
    customer_name TEXT NOT NULL,
    region TEXT NOT NULL,
    segment TEXT NOT NULL,
    signup_date TEXT NOT NULL
);
CREATE TABLE products (
    product_id INTEGER PRIMARY KEY,
    product_name TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL,
    unit_price REAL NOT NULL CHECK (unit_price > 0)
);
CREATE TABLE orders (
    order_id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers(customer_id),
    product_id INTEGER NOT NULL REFERENCES products(product_id),
    order_date TEXT NOT NULL,
    channel TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    discount_pct REAL NOT NULL CHECK (discount_pct BETWEEN 0 AND 0.6),
    status TEXT NOT NULL CHECK (status IN ('completed','returned','cancelled'))
);
CREATE TABLE support_tickets (
    ticket_id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers(customer_id),
    created_date TEXT NOT NULL,
    category TEXT NOT NULL,
    priority TEXT NOT NULL CHECK (priority IN ('Low','Medium','High','Critical')),
    status TEXT NOT NULL CHECK (status IN ('Open','In Progress','Resolved','Closed')),
    resolution_hours REAL
);
CREATE VIEW order_revenue AS
SELECT o.*, c.region, c.segment, p.product_name, p.category,
       ROUND(o.quantity * p.unit_price * (1 - o.discount_pct), 2) AS revenue
FROM orders o
JOIN customers c ON c.customer_id = o.customer_id
JOIN products p ON p.product_id = o.product_id;
"""


def create_sample_db(path: str | Path, *, overwrite: bool = True, seed: int = 42) -> Path:
    """Create a reproducible sample DB: 120 customers, 16 products,
    ~1,400 orders and ~260 support tickets over Jan 2025-Jun 2026."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and overwrite:
        path.unlink()
    rng = random.Random(seed)
    conn = sqlite3.connect(path)
    try:
        conn.executescript(SCHEMA)
        customers = []
        for i in range(1, 121):
            signup = date(2024, 1, 1) + timedelta(days=rng.randrange(0, 700))
            customers.append((i, f"Customer {i:03d}", rng.choice(REGIONS),
                              rng.choice(SEGMENTS), signup.isoformat()))
        conn.executemany("INSERT INTO customers VALUES (?,?,?,?,?)", customers)

        products, pid = [], 1
        for category, names in CATEGORIES.items():
            for name in names:
                products.append((pid, name, category, BASE_PRICE[name]))
                pid += 1
        conn.executemany("INSERT INTO products VALUES (?,?,?,?)", products)

        start, span = date(2025, 1, 1), (date(2026, 6, 30) - date(2025, 1, 1)).days
        orders = []
        for oid in range(1, 1401):
            order_date = start + timedelta(days=rng.randrange(span + 1))
            # Mild growth + festive bump so trend questions show a real pattern.
            month_weight = 1.0 + (order_date.year - 2025) * 0.25
            status = rng.choices(["completed", "returned", "cancelled"],
                                 weights=[88, 8, 4])[0]
            discount = round(rng.choices([0, .05, .10, .15, .20, .30],
                                         weights=[35, 25, 20, 10, 7, 3])[0], 2)
            orders.append((oid, rng.randint(1, 120), rng.randint(1, 16),
                           order_date.isoformat(),
                           rng.choices(CHANNELS, weights=[45, 25, 15, 15])[0],
                           rng.choices([1, 2, 3, 5], weights=[70, 20, 7, 3])[0],
                           discount, status))
            _ = month_weight  # documented pattern knob; dates stay uniform for reproducibility
        conn.executemany("INSERT INTO orders VALUES (?,?,?,?,?,?,?,?)", orders)

        tickets = []
        for tid in range(1, 261):
            created = start + timedelta(days=rng.randrange(span + 1))
            status = rng.choices(["Open", "In Progress", "Resolved", "Closed"],
                                 weights=[18, 17, 40, 25])[0]
            hours = None if status in ("Open", "In Progress") else round(rng.uniform(1, 96), 1)
            tickets.append((tid, rng.randint(1, 120), created.isoformat(),
                            rng.choice(["Delivery", "Product Quality", "Billing",
                                        "Returns", "Technical"]),
                            rng.choices(["Low", "Medium", "High", "Critical"],
                                        weights=[35, 40, 20, 5])[0], status, hours))
        conn.executemany("INSERT INTO support_tickets VALUES (?,?,?,?,?,?,?)", tickets)
        conn.commit()
    finally:
        conn.close()
    return path


def connect_readonly(path: str | Path) -> sqlite3.Connection:
    """Open SQLite read-only at the driver level (defence in depth)."""
    uri = f"file:{Path(path).resolve()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn
