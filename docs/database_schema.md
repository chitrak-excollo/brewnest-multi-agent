# BrewNest Support Desk: Database Schema

**Source of truth:** `desk-multi-agent-brief.md`
**Related:** [architecture.md](architecture.md) · [system_design.md](system_design.md) · [agent_workflow.md](agent_workflow.md) · [implementation_plan.md](implementation_plan.md)

> **What comes from the brief:** table names, column names, PK/FK markers, `email UNIQUE`, the two `NULL` columns and the order status values.
> **What is proposed here:** data types, `NOT NULL`, `CHECK` constraints, other unique constraints, indexes and sample data. Confirm these before building (**TBD-05**).

**TBD-nn** items are in the [register](implementation_plan.md#9-to-be-decided-register).

---

## 1. Three storage systems

| | SQLite | MongoDB | Chroma |
|---|---|---|---|
| Stores | Customers, orders, items, refunds | LangGraph conversation checkpoints | Policy chunks and embeddings |
| Question it answers | "What is true about this order?" | "Where is this conversation?" | "Which policy text is relevant?" |
| Used by | Order and Refund tools | LangGraph | Knowledge Agent |
| Schema owner | This project | The checkpointer library | Chroma |
| Runs as | Local file `data/orders.db` | Docker container | Local |

SQLite and MongoDB are the two persistence systems for business data and conversations. Chroma is a separate search index built from the policy file.

## 2. SQLite

### 2.1 Relationships

```mermaid
erDiagram
    customers ||--o{ orders : places
    orders ||--|{ order_items : contains
    orders ||--o| refunds : "has at most one"
    customers {
        text customer_id PK
        text name
        text email UK
        text phone
        text city
    }
    orders {
        text order_id PK
        text customer_id FK
        text status
        text order_date
        text delivered_date "nullable"
        integer total_amount
        text delivery_address
        text payment_method
    }
    order_items {
        integer id PK
        text order_id FK
        text product_name
        integer qty
        integer unit_price
    }
    refunds {
        text refund_id PK
        text order_id FK
        integer amount
        text reason
        text status
        text approved_by "nullable"
        text created_at
    }
```

### 2.2 Tables

#### `customers`: who buys
| Column | Type (proposed) | Key | Null |
|---|---|---|---|
| `customer_id` | TEXT | PK | No |
| `name` | TEXT | | No |
| `email` | TEXT | UNIQUE | No |
| `phone` | TEXT | | TBD |
| `city` | TEXT | | TBD |

#### `orders`: one row per order
| Column | Type (proposed) | Key | Null |
|---|---|---|---|
| `order_id` | TEXT (for example `BN1023`) | PK | No |
| `customer_id` | TEXT | FK → `customers` | No |
| `status` | TEXT: `placed`, `packed`, `shipped`, `delivered`, `cancelled` | | No |
| `order_date` | TEXT, ISO date | | No |
| `delivered_date` | TEXT, ISO date | | **Yes** |
| `total_amount` | INTEGER, rupees | | No |
| `delivery_address` | TEXT | | No |
| `payment_method` | TEXT (UPI, cards, COD) | | No |

Integer rupees match `PendingRefund.amount: int`.

#### `order_items`: products in an order
| Column | Type (proposed) | Key | Null |
|---|---|---|---|
| `id` | INTEGER | PK | No |
| `order_id` | TEXT | FK → `orders` | No |
| `product_name` | TEXT | | No |
| `qty` | INTEGER | | No |
| `unit_price` | INTEGER, rupees | | No |

#### `refunds`: issued or recorded refunds
| Column | Type (proposed) | Key | Null |
|---|---|---|---|
| `refund_id` | TEXT | PK | No |
| `order_id` | TEXT | FK → `orders`; UNIQUE proposed | No |
| `amount` | INTEGER, rupees | | No |
| `reason` | TEXT | | No |
| `status` | TEXT; values **TBD-06** | | No |
| `approved_by` | TEXT; value **TBD-07** | | **Yes** |
| `created_at` | TEXT, ISO timestamp | | No |

### 2.3 CREATE TABLE examples

```sql
PRAGMA foreign_keys = ON;   -- must be set on every SQLite connection

CREATE TABLE customers (
    customer_id TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    email       TEXT NOT NULL UNIQUE,
    phone       TEXT,
    city        TEXT
);

CREATE TABLE orders (
    order_id         TEXT PRIMARY KEY,
    customer_id      TEXT NOT NULL REFERENCES customers(customer_id),
    status           TEXT NOT NULL
        CHECK (status IN ('placed','packed','shipped','delivered','cancelled')),
    order_date       TEXT NOT NULL,
    delivered_date   TEXT NULL,
    total_amount     INTEGER NOT NULL CHECK (total_amount >= 0),
    delivery_address TEXT NOT NULL,
    payment_method   TEXT NOT NULL
);

CREATE TABLE order_items (
    id           INTEGER PRIMARY KEY,
    order_id     TEXT NOT NULL REFERENCES orders(order_id),
    product_name TEXT NOT NULL,
    qty          INTEGER NOT NULL CHECK (qty > 0),
    unit_price   INTEGER NOT NULL CHECK (unit_price >= 0)
);

CREATE TABLE refunds (
    refund_id   TEXT PRIMARY KEY,
    order_id    TEXT NOT NULL UNIQUE REFERENCES orders(order_id),
    amount      INTEGER NOT NULL CHECK (amount > 0),
    reason      TEXT NOT NULL,
    status      TEXT NOT NULL,
    approved_by TEXT NULL,
    created_at  TEXT NOT NULL
);
```

### 2.4 Indexes (proposed)

```sql
CREATE INDEX idx_orders_customer ON orders(customer_id);
CREATE INDEX idx_items_order     ON order_items(order_id);
```

Primary keys, `email` and `refunds.order_id` are already indexed through their constraints.

### 2.5 Sample records (illustrative)

Names and contacts are made up. Dates assume today is 2026-12-23; the seed script should compute dates relative to the day it runs.

| customer_id | name | email | phone | city |
|---|---|---|---|---|
| C001 | Asha Rao | asha@example.com | 9000000001 | Pune |

| order_id | status | order_date | delivered_date | total_amount | payment_method | Scenario |
|---|---|---|---|---|---|---|
| BN1023 | shipped | 2026-12-19 | NULL | 1200 | UPI | 1 |
| BN1040 | packed | 2026-12-22 | NULL | 650 | COD | 4 |
| BN1031 | delivered | 2026-12-17 | 2026-12-20 | 850 | card | 9 or 15 |
| BN1032 | delivered | 2026-12-18 | 2026-12-21 | 3400 | card | 10, 11 |
| BN1033 | delivered | 2026-12-07 | 2026-12-11 | 900 | UPI | 12 |

(All belong to C001; address is, for example, "12 Sample Street, Pune".) Only `BN1023`, `BN1040` and `BN1031` are IDs named in the brief.

| id | order_id | product_name | qty | unit_price |
|---|---|---|---|---|
| 1 | BN1032 | Sample coffee hamper | 1 | 3400 |

| refund_id | order_id | amount | reason | status | approved_by | created_at |
|---|---|---|---|---|---|---|
| R001 | BN1005 | 500 | damaged | TBD-06 | NULL | 2026-12-15T10:00:00 |

`BN1005` would also need its own row in `orders` (it is the already-refunded order for scenario 14).

### 2.6 Seed requirements
About 20 customers and 50 orders (`scripts/seed_db.py`), including:
- orders in every status;
- delivered orders inside and outside the 7-day window;
- orders under and over ₹2,000;
- at least one order that already has a refund.

Also seed a `shipped` order for scenario 5 and opened-coffee cases for scenario 13. Tests that change data (address updates, refunds) need a freshly seeded database.

## 3. MongoDB: conversation persistence

### Why
The graph needs saved progress so that a chat, including one paused for approval, continues after a restart. The project uses `langgraph-checkpoint-mongodb` with MongoDB in Docker.

### How it works
- **Checkpoint:** a saved snapshot of the graph state, written by LangGraph as the graph runs.
- **Thread ID:** identifies one conversation. Every call passes `{"configurable": {"thread_id": ...}}`. How IDs are created and how the chat page finds them again is **TBD-13**.
- **Saved data:** `messages`, `customer_id`, `active_agent`, `handoff_reason`, `hops_this_turn`, `pending_refund`, plus LangGraph's own execution information such as pending interrupts.

**No custom MongoDB schema is defined.** The checkpointer manages its own collections and document structure. Do not write to them or query them by hand. Database name and connection settings are **TBD-23**.

This is not long-term memory: state belongs to one thread and is not shared across conversations.

### Restore and resume

```mermaid
sequenceDiagram
    participant G as Graph
    participant M as MongoDB
    participant A as Admin page
    G->>M: save state at interrupt
    Note over G: application stops
    Note over G: application starts, graph rebuilt
    A->>G: list pending approvals
    G->>M: read paused checkpoints
    A->>G: Command resume on the same thread_id
    G->>M: load state
    G->>G: continue Refund Agent
    G->>M: save new state
```

How the admin page lists all paused threads is **TBD-14**. Verify the checkpointer's listing API. Keep the Docker volume persistent so data survives a container restart too.

## 4. Chroma: policy vector database

**Why:** it runs locally and finds text by meaning, not only by exact words.

| Step | Detail |
|---|---|
| Source | `data/brewnest_policy.md` (2 to 3 pages) |
| Chunking | Split into small passages; size and overlap **TBD-16** |
| Embeddings | Each chunk becomes a list of numbers that represents its meaning; model **TBD-15** |
| Storage | Vectors and text kept in local Chroma by `scripts/build_index.py` |
| Search | The query is embedded and compared by similarity |
| Result | **Top 4 chunks** through `search_policy(query)` |

The Knowledge Agent answers only from the returned chunks. Rebuild the index when the policy changes. Orders and conversations are not stored in Chroma.

The policy document explains rules to customers; `check_refund_eligibility` enforces them in code, and **code is the source of truth for actions**. Keep the two consistent.

## 5. Business rules: representation and enforcement

| Rule | Data used | Enforcement |
|---|---|---|
| Refund within 7 days of delivery | `orders.delivered_date` | `check_refund_eligibility`; boundary and timezone **TBD-04** |
| Damaged, wrong or unopened only | No column; comes from the conversation (**TBD-03**) | `check_refund_eligibility` |
| Opened coffee not refundable unless damaged or wrong | `order_items.product_name` identifies the product; no column for "opened" or product type (**TBD-03**) | `check_refund_eligibility` |
| One refund per order | `refunds.order_id` | Eligibility check, again at issue, plus proposed UNIQUE constraint (**TBD-06**) |
| Over ₹2,000 needs approval | `refunds.amount`, `approved_by`, `pending_refund` | `issue_refund` checks in code (**TBD-08**); exactly ₹2,000 needs no approval |
| Address change only when `placed` or `packed` | `orders.status` | `update_delivery_address` checks status in the update itself |
| No change once `shipped` or `delivered` | `orders.status` | Same check refuses |

```sql
-- Safe address update: changes nothing if the status is not allowed
UPDATE orders SET delivery_address = ?
WHERE order_id = ? AND status IN ('placed','packed');
```

## 6. Gaps that affect the schema

| Gap | Impact |
|---|---|
| No tracking column, though the Order Agent handles tracking | Scenario 1 expects "correct status and tracking" (**TBD-27**) |
| No opened/damaged/product-type data | Eligibility depends on customer claims (**TBD-03**) |
| No `admin_note` column | The note lives only in conversation state (**TBD-07**) |
| `refunds.status` values undefined | Affects rejected refunds and the one-refund rule (**TBD-06**) |

No columns are added for these; any change needs the project lead's agreement.
