"""Seed ``data/orders.db`` with mock BrewNest customers, orders, items and refunds.

Dates are computed relative to the day the script runs so refund-window cases
stay valid. Re-running the script replaces previously seeded rows with the same
fixed IDs instead of inserting duplicates.
"""

from __future__ import annotations

import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from brewnest.db import DatabaseError, close_connection, get_db_path, init_db

TODAY = date.today()


def iso(days_ago: int) -> str:
    return (TODAY - timedelta(days=days_ago)).isoformat()


def iso_ts(days_ago: int, hour: int = 10) -> str:
    stamp = datetime.combine(TODAY - timedelta(days=days_ago), datetime.min.time())
    return stamp.replace(hour=hour).isoformat(timespec="seconds")


CUSTOMERS = [
    ("C001", "Asha Rao", "asha.rao@example.com", "9876500001", "Pune"),
    ("C002", "Rohan Mehta", "rohan.mehta@example.com", "9876500002", "Mumbai"),
    ("C003", "Priya Nair", "priya.nair@example.com", "9876500003", "Bengaluru"),
    ("C004", "Kabir Shah", "kabir.shah@example.com", "9876500004", "Ahmedabad"),
    ("C005", "Meera Iyer", "meera.iyer@example.com", "9876500005", "Chennai"),
    ("C006", "Arjun Kapoor", "arjun.kapoor@example.com", "9876500006", "Delhi"),
    ("C007", "Sana Qureshi", "sana.qureshi@example.com", "9876500007", "Hyderabad"),
    ("C008", "Vikram Singh", "vikram.singh@example.com", "9876500008", "Jaipur"),
    ("C009", "Ananya Das", "ananya.das@example.com", "9876500009", "Kolkata"),
    ("C010", "Nikhil Joshi", "nikhil.joshi@example.com", "9876500010", "Indore"),
    ("C011", "Leela Menon", "leela.menon@example.com", "9876500011", "Kochi"),
    ("C012", "Harsh Patel", "harsh.patel@example.com", "9876500012", "Surat"),
    ("C013", "Divya Reddy", "divya.reddy@example.com", "9876500013", "Visakhapatnam"),
    ("C014", "Omar Fernandes", "omar.fernandes@example.com", "9876500014", "Goa"),
    ("C015", "Tara Banerjee", "tara.banerjee@example.com", "9876500015", "Lucknow"),
    ("C016", "Ishaan Gill", "ishaan.gill@example.com", "9876500016", "Chandigarh"),
    ("C017", "Fatima Khan", "fatima.khan@example.com", "9876500017", "Bhopal"),
    ("C018", "Aditya Kulkarni", "aditya.kulkarni@example.com", "9876500018", "Nagpur"),
    ("C019", "Nisha Pillai", "nisha.pillai@example.com", "9876500019", "Thiruvananthapuram"),
    ("C020", "Yash Malhotra", "yash.malhotra@example.com", "9876500020", "Noida"),
]

ADDRESSES = {
    "C001": "12 Sample Street, Kothrud, Pune 411038",
    "C002": "44 Marine Drive, Churchgate, Mumbai 400020",
    "C003": "8 12th Main, Indiranagar, Bengaluru 560038",
    "C004": "21 CG Road, Navrangpura, Ahmedabad 380009",
    "C005": "5 Lattice Bridge Road, Adyar, Chennai 600020",
    "C006": "19 Hauz Khas Village, New Delhi 110016",
    "C007": "3 Jubilee Hills Road 36, Hyderabad 500033",
    "C008": "27 C-Scheme, Jaipur 302001",
    "C009": "14 Park Street, Kolkata 700016",
    "C010": "9 Race Course Road, Indore 452001",
    "C011": "6 Panampilly Nagar, Kochi 682036",
    "C012": "18 Ring Road, Surat 395002",
    "C013": "11 Beach Road, Visakhapatnam 530002",
    "C014": "2 Fontainhas, Panaji, Goa 403001",
    "C015": "7 Hazratganj, Lucknow 226001",
    "C016": "16 Sector 17, Chandigarh 160017",
    "C017": "4 MP Nagar Zone 1, Bhopal 462011",
    "C018": "23 Civil Lines, Nagpur 440001",
    "C019": "10 Kowdiar, Thiruvananthapuram 695003",
    "C020": "31 Sector 18, Noida 201301",
}

# (order_id, customer_id, status, order_days_ago, delivered_days_ago or None,
#  payment_method, items[(product_name, qty, unit_price)])
ORDERS = [
    # Named scenario orders
    ("BN1005", "C001", "delivered", 10, 8, "UPI", [("BrewNest House Blend 250g", 1, 499)]),
    ("BN1023", "C002", "shipped", 4, None, "UPI", [("BrewNest Dark Roast Beans 250g", 2, 549), ("BrewNest Ceramic Mug", 1, 349)]),
    ("BN1031", "C003", "delivered", 6, 3, "card", [("BrewNest Filter Coffee Powder 200g", 1, 399), ("BrewNest Instant Coffee 100g", 1, 299), ("BrewNest Ceramic Mug", 1, 349)]),
    ("BN1032", "C004", "delivered", 5, 2, "card", [("BrewNest Gift Hamper", 1, 2499), ("BrewNest Pour Over Kit", 1, 1899)]),
    ("BN1033", "C005", "delivered", 16, 12, "UPI", [("BrewNest Filter Coffee Powder 200g", 1, 399), ("BrewNest House Blend 250g", 1, 499)]),
    ("BN1040", "C006", "packed", 1, None, "COD", [("BrewNest Instant Coffee 100g", 1, 299), ("BrewNest Ceramic Mug", 1, 349)]),
    ("BN1050", "C007", "delivered", 5, 3, "UPI", [("BrewNest House Blend 250g", 2, 499)]),
    ("BN1041", "C008", "delivered", 4, 2, "COD", [("BrewNest Dark Roast Beans 250g", 1, 549)]),
    # Remaining orders to reach 50, covering every status, window and amount band
    ("BN1001", "C001", "placed", 0, None, "UPI", [("BrewNest House Blend 250g", 1, 499)]),
    ("BN1002", "C002", "packed", 1, None, "card", [("BrewNest Pour Over Kit", 1, 1899)]),
    ("BN1003", "C003", "shipped", 3, None, "COD", [("BrewNest Filter Coffee Powder 200g", 2, 399)]),
    ("BN1004", "C004", "cancelled", 9, None, "UPI", [("BrewNest Gift Hamper", 1, 2499)]),
    ("BN1006", "C006", "delivered", 4, 1, "card", [("BrewNest Espresso Blend 1kg", 1, 1799)]),
    ("BN1007", "C007", "delivered", 7, 4, "UPI", [("BrewNest Subscription Box", 1, 1299)]),
    ("BN1008", "C008", "delivered", 8, 6, "COD", [("BrewNest Cold Brew Concentrate", 1, 449)]),
    ("BN1009", "C009", "delivered", 9, 7, "card", [("BrewNest Ceramic Mug", 2, 349)]),
    ("BN1010", "C010", "delivered", 14, 11, "UPI", [("BrewNest House Blend 250g", 3, 499)]),
    ("BN1011", "C011", "delivered", 18, 15, "card", [("BrewNest Gift Hamper", 1, 2499), ("BrewNest Ceramic Mug", 1, 349)]),
    ("BN1012", "C012", "delivered", 20, 16, "COD", [("BrewNest Instant Coffee 100g", 2, 299)]),
    ("BN1013", "C013", "placed", 0, None, "UPI", [("BrewNest Dark Roast Beans 250g", 1, 549)]),
    ("BN1014", "C014", "packed", 2, None, "card", [("BrewNest Pour Over Kit", 1, 1899), ("BrewNest House Blend 250g", 1, 499)]),
    ("BN1015", "C015", "shipped", 2, None, "UPI", [("BrewNest Filter Coffee Powder 200g", 1, 399)]),
    ("BN1016", "C016", "cancelled", 6, None, "COD", [("BrewNest Ceramic Mug", 1, 349)]),
    ("BN1017", "C017", "delivered", 3, 1, "card", [("BrewNest Espresso Blend 1kg", 2, 1799)]),
    ("BN1018", "C018", "delivered", 6, 5, "UPI", [("BrewNest Subscription Box", 2, 1299)]),
    ("BN1019", "C019", "delivered", 11, 9, "COD", [("BrewNest House Blend 250g", 1, 499)]),
    ("BN1020", "C020", "delivered", 13, 10, "card", [("BrewNest Cold Brew Concentrate", 3, 449)]),
    ("BN1021", "C001", "placed", 1, None, "UPI", [("BrewNest Instant Coffee 100g", 1, 299)]),
    ("BN1022", "C002", "packed", 1, None, "COD", [("BrewNest Dark Roast Beans 250g", 1, 549), ("BrewNest Filter Coffee Powder 200g", 1, 399)]),
    ("BN1024", "C004", "shipped", 5, None, "card", [("BrewNest Pour Over Kit", 1, 1899)]),
    ("BN1025", "C005", "cancelled", 12, None, "UPI", [("BrewNest Gift Hamper", 1, 2499)]),
    ("BN1026", "C006", "delivered", 4, 2, "UPI", [("BrewNest House Blend 250g", 1, 499), ("BrewNest Ceramic Mug", 1, 349)]),
    ("BN1027", "C007", "delivered", 8, 5, "card", [("BrewNest Espresso Blend 1kg", 1, 1799), ("BrewNest Instant Coffee 100g", 1, 299)]),
    ("BN1028", "C008", "delivered", 15, 13, "COD", [("BrewNest Filter Coffee Powder 200g", 1, 399)]),
    ("BN1029", "C009", "placed", 0, None, "card", [("BrewNest Subscription Box", 1, 1299)]),
    ("BN1030", "C010", "packed", 2, None, "UPI", [("BrewNest Cold Brew Concentrate", 2, 449)]),
    ("BN1034", "C011", "shipped", 3, None, "COD", [("BrewNest House Blend 250g", 2, 499)]),
    ("BN1035", "C012", "cancelled", 7, None, "card", [("BrewNest Pour Over Kit", 1, 1899)]),
    ("BN1036", "C013", "delivered", 5, 3, "UPI", [("BrewNest Gift Hamper", 1, 2499)]),
    ("BN1037", "C014", "delivered", 9, 6, "card", [("BrewNest Ceramic Mug", 1, 349), ("BrewNest Instant Coffee 100g", 1, 299)]),
    ("BN1038", "C015", "delivered", 17, 14, "COD", [("BrewNest Dark Roast Beans 250g", 4, 549)]),
    ("BN1039", "C016", "placed", 0, None, "UPI", [("BrewNest Filter Coffee Powder 200g", 3, 399)]),
    ("BN1042", "C017", "packed", 1, None, "card", [("BrewNest Espresso Blend 1kg", 1, 1799)]),
    ("BN1043", "C018", "shipped", 4, None, "UPI", [("BrewNest House Blend 250g", 1, 499)]),
    ("BN1044", "C019", "cancelled", 5, None, "COD", [("BrewNest Subscription Box", 1, 1299)]),
    ("BN1045", "C020", "delivered", 3, 2, "card", [("BrewNest Pour Over Kit", 1, 1899), ("BrewNest Ceramic Mug", 1, 349)]),
    ("BN1046", "C003", "delivered", 10, 8, "UPI", [("BrewNest Gift Hamper", 1, 2499), ("BrewNest House Blend 250g", 1, 499)]),
    ("BN1047", "C008", "shipped", 2, None, "card", [("BrewNest Cold Brew Concentrate", 1, 449)]),
    ("BN1048", "C012", "delivered", 4, 3, "COD", [("BrewNest House Blend 250g", 5, 499)]),
    ("BN1049", "C015", "delivered", 19, 12, "UPI", [("BrewNest Instant Coffee 100g", 1, 299)]),
]

# refund_id, order_id, amount, reason, status, approved_by, created_days_ago
REFUNDS = [
    ("R001", "BN1005", 499, "damaged", "issued", None, 7),
    ("R002", "BN1011", 2848, "wrong item", "issued", "admin", 12),
]


def order_total(items: list[tuple[str, int, int]]) -> int:
    return sum(qty * unit_price for _, qty, unit_price in items)


def seed_customers(conn: sqlite3.Connection) -> None:
    conn.executemany(
        """
        INSERT INTO customers (customer_id, name, email, phone, city)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(customer_id) DO UPDATE SET
            name = excluded.name,
            email = excluded.email,
            phone = excluded.phone,
            city = excluded.city
        """,
        CUSTOMERS,
    )


def seed_orders_and_items(conn: sqlite3.Connection) -> None:
    order_ids = [row[0] for row in ORDERS]
    placeholders = ",".join("?" for _ in order_ids)

    # Replace child rows so a re-run cannot leave stale items or refunds.
    conn.execute(f"DELETE FROM refunds WHERE order_id IN ({placeholders})", order_ids)
    conn.execute(f"DELETE FROM order_items WHERE order_id IN ({placeholders})", order_ids)

    for order_id, customer_id, status, order_days, delivered_days, payment, items in ORDERS:
        delivered_date = iso(delivered_days) if delivered_days is not None else None
        conn.execute(
            """
            INSERT INTO orders (
                order_id, customer_id, status, order_date, delivered_date,
                total_amount, delivery_address, payment_method
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(order_id) DO UPDATE SET
                customer_id = excluded.customer_id,
                status = excluded.status,
                order_date = excluded.order_date,
                delivered_date = excluded.delivered_date,
                total_amount = excluded.total_amount,
                delivery_address = excluded.delivery_address,
                payment_method = excluded.payment_method
            """,
            (
                order_id,
                customer_id,
                status,
                iso(order_days),
                delivered_date,
                order_total(items),
                ADDRESSES[customer_id],
                payment,
            ),
        )
        conn.executemany(
            """
            INSERT INTO order_items (order_id, product_name, qty, unit_price)
            VALUES (?, ?, ?, ?)
            """,
            [(order_id, name, qty, price) for name, qty, price in items],
        )


def seed_refunds(conn: sqlite3.Connection) -> None:
    conn.executemany(
        """
        INSERT INTO refunds (
            refund_id, order_id, amount, reason, status, approved_by, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(refund_id) DO UPDATE SET
            order_id = excluded.order_id,
            amount = excluded.amount,
            reason = excluded.reason,
            status = excluded.status,
            approved_by = excluded.approved_by,
            created_at = excluded.created_at
        """,
        [
            (refund_id, order_id, amount, reason, status, approved_by, iso_ts(days_ago))
            for refund_id, order_id, amount, reason, status, approved_by, days_ago in REFUNDS
        ],
    )


def print_summary(conn: sqlite3.Connection) -> None:
    customer_count = conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
    order_count = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    item_count = conn.execute("SELECT COUNT(*) FROM order_items").fetchone()[0]
    refund_count = conn.execute("SELECT COUNT(*) FROM refunds").fetchone()[0]
    statuses = conn.execute(
        "SELECT status, COUNT(*) FROM orders GROUP BY status ORDER BY status"
    ).fetchall()

    print(f"Database: {get_db_path()}")
    print(f"Customers: {customer_count}")
    print(f"Orders: {order_count}")
    print(f"Order items: {item_count}")
    print(f"Refunds: {refund_count}")
    print("Order statuses:")
    for status, count in statuses:
        print(f"  {status}: {count}")


def seed() -> None:
    if len(CUSTOMERS) != 20:
        raise SystemExit(f"Expected 20 customers, defined {len(CUSTOMERS)}")
    if len(ORDERS) != 50:
        raise SystemExit(f"Expected 50 orders, defined {len(ORDERS)}")
    if len({row[0] for row in ORDERS}) != 50:
        raise SystemExit("Order IDs must be unique")
    if len({row[2] for row in CUSTOMERS}) != 20:
        raise SystemExit("Customer emails must be unique")

    conn = None
    try:
        conn = init_db()
        seed_customers(conn)
        seed_orders_and_items(conn)
        seed_refunds(conn)
        conn.commit()
        print_summary(conn)
    except (sqlite3.Error, DatabaseError) as exc:
        if conn is not None:
            conn.rollback()
        raise SystemExit(f"Seeding failed: {exc}") from exc
    finally:
        close_connection(conn)


if __name__ == "__main__":
    seed()
