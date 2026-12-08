"""SQLite persistence for CoverStore Preorder Tracker."""

from __future__ import annotations

import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "preorder_tracker.db"

IMPORT_STAGES = [
    "Pending Order",
    "Ordered on MoveOn",
    "China Warehouse",
    "Air Freight to BD",
    "Arrived in BD",
    "Ready for Delivery",
    "Delivered",
    "Cancelled",
]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def get_db_path() -> Path:
    env_path = os.environ.get("PREORDER_DB_PATH")
    return Path(env_path) if env_path else DEFAULT_DB_PATH


@contextmanager
def get_conn(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    path = db_path or get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db(db_path: Path | None = None) -> None:
    with get_conn(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS preorders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_code TEXT NOT NULL UNIQUE,
                customer_name TEXT NOT NULL DEFAULT '',
                customer_phone TEXT NOT NULL DEFAULT '',
                customer_address TEXT NOT NULL DEFAULT '',
                raw_order_copy TEXT NOT NULL,
                product_sku TEXT NOT NULL DEFAULT '',
                product_name TEXT NOT NULL DEFAULT '',
                phone_model TEXT NOT NULL DEFAULT '',
                material TEXT NOT NULL DEFAULT '',
                color TEXT NOT NULL DEFAULT '',
                quantity INTEGER NOT NULL DEFAULT 1,
                unit_price REAL NOT NULL DEFAULT 0.0,
                advance_paid REAL NOT NULL DEFAULT 0.0,
                delivery_charge REAL NOT NULL DEFAULT 0.0,
                moveon_order_id TEXT NOT NULL DEFAULT '',
                moveon_tracking_no TEXT NOT NULL DEFAULT '',
                import_status TEXT NOT NULL DEFAULT 'Pending Order',
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS status_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                preorder_id INTEGER NOT NULL,
                status TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'manual',
                note TEXT NOT NULL DEFAULT '',
                email_uid TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (preorder_id) REFERENCES preorders(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS moveon_emails (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email_uid TEXT NOT NULL UNIQUE,
                message_id TEXT NOT NULL DEFAULT '',
                sender TEXT NOT NULL DEFAULT '',
                subject TEXT NOT NULL DEFAULT '',
                received_at TEXT NOT NULL DEFAULT '',
                parsed_order_id TEXT NOT NULL DEFAULT '',
                parsed_tracking_no TEXT NOT NULL DEFAULT '',
                detected_status TEXT NOT NULL DEFAULT '',
                body_snippet TEXT NOT NULL DEFAULT '',
                linked_preorder_id INTEGER,
                synced_at TEXT NOT NULL,
                FOREIGN KEY (linked_preorder_id) REFERENCES preorders(id) ON DELETE SET NULL
            );

            CREATE INDEX IF NOT EXISTS idx_preorders_code ON preorders(order_code);
            CREATE INDEX IF NOT EXISTS idx_preorders_phone ON preorders(customer_phone);
            CREATE INDEX IF NOT EXISTS idx_preorders_moveon_id ON preorders(moveon_order_id);
            CREATE INDEX IF NOT EXISTS idx_preorders_tracking ON preorders(moveon_tracking_no);
            """
        )


def _generate_order_code(conn: sqlite3.Connection) -> str:
    date_part = datetime.now().strftime("%y%m%d")
    for _ in range(10):
        suffix = secrets.token_hex(2).upper()
        code = f"CS-{date_part}-{suffix}"
        row = conn.execute("SELECT 1 FROM preorders WHERE order_code = ?", (code,)).fetchone()
        if not row:
            return code
    return f"CS-{date_part}-{secrets.token_hex(3).upper()}"


def create_preorder(data: dict[str, Any], db_path: Path | None = None) -> dict[str, Any]:
    now = utc_now_iso()
    raw_copy = data.get("raw_order_copy")
    if raw_copy is None:
        raw_copy = ""

    status = data.get("import_status") or "Pending Order"
    if status not in IMPORT_STAGES:
        status = "Pending Order"

    with get_conn(db_path) as conn:
        order_code = (data.get("order_code") or "").strip() or _generate_order_code(conn)
        cur = conn.execute(
            """
            INSERT INTO preorders (
                order_code, customer_name, customer_phone, customer_address,
                raw_order_copy, product_sku, product_name, phone_model,
                material, color, quantity, unit_price, advance_paid,
                delivery_charge, moveon_order_id, moveon_tracking_no,
                import_status, notes, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                order_code,
                (data.get("customer_name") or "").strip(),
                (data.get("customer_phone") or "").strip(),
                (data.get("customer_address") or "").strip(),
                str(raw_copy),  # Preserve exact verbatim copy without stripping!
                (data.get("product_sku") or "").strip(),
                (data.get("product_name") or "").strip(),
                (data.get("phone_model") or "").strip(),
                (data.get("material") or "").strip(),
                (data.get("color") or "").strip(),
                max(1, int(data.get("quantity") or 1)),
                float(data.get("unit_price") or 0.0),
                float(data.get("advance_paid") or 0.0),
                float(data.get("delivery_charge") or 0.0),
                (data.get("moveon_order_id") or "").strip(),
                (data.get("moveon_tracking_no") or "").strip(),
                status,
                (data.get("notes") or "").strip(),
                now,
                now,
            ),
        )
        preorder_id = cur.lastrowid
        conn.execute(
            """
            INSERT INTO status_history (preorder_id, status, source, note, created_at)
            VALUES (?, ?, 'manual', ?, ?)
            """,
            (preorder_id, status, "Preorder created", now),
        )
    return get_preorder(preorder_id, db_path=db_path)  # type: ignore[return-value]


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    qty = int(d.get("quantity") or 1)
    unit_price = float(d.get("unit_price") or 0.0)
    advance = float(d.get("advance_paid") or 0.0)
    delivery = float(d.get("delivery_charge") or 0.0)
    total = round(qty * unit_price + delivery, 2)
    d["total_amount"] = total
    d["due_amount"] = round(max(0.0, total - advance), 2)
    return d


def list_preorders(
    search: str = "",
    status: str = "",
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    query = "SELECT * FROM preorders WHERE 1=1"
    params: list[Any] = []
    if status and status != "All":
        query += " AND import_status = ?"
        params.append(status)
    if search:
        like = f"%{search.strip()}%"
        query += (
            " AND (order_code LIKE ? OR customer_name LIKE ? OR customer_phone LIKE ?"
            " OR product_sku LIKE ? OR product_name LIKE ? OR phone_model LIKE ?"
            " OR moveon_order_id LIKE ? OR moveon_tracking_no LIKE ? OR raw_order_copy LIKE ?)"
        )
        params.extend([like] * 9)
    query += " ORDER BY id DESC"

    with get_conn(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
        return [_row_to_dict(r) for r in rows]


def get_preorder(preorder_id: int, db_path: Path | None = None) -> dict[str, Any] | None:
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT * FROM preorders WHERE id = ?", (preorder_id,)).fetchone()
        if not row:
            return None
        item = _row_to_dict(row)
        hist = conn.execute(
            "SELECT * FROM status_history WHERE preorder_id = ? ORDER BY id DESC",
            (preorder_id,),
        ).fetchall()
        item["history"] = [dict(h) for h in hist]
        return item


def get_preorder_by_lookup(code_or_phone: str, db_path: Path | None = None) -> list[dict[str, Any]]:
    needle = code_or_phone.strip()
    if not needle:
        return []
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM preorders
            WHERE LOWER(order_code) = LOWER(?)
               OR customer_phone = ?
               OR LOWER(moveon_order_id) = LOWER(?)
               OR LOWER(moveon_tracking_no) = LOWER(?)
            ORDER BY id DESC
            """,
            (needle, needle, needle, needle),
        ).fetchall()
        results = []
        for row in rows:
            item = _row_to_dict(row)
            hist = conn.execute(
                "SELECT status, source, note, created_at FROM status_history WHERE preorder_id = ? ORDER BY id DESC",
                (row["id"],),
            ).fetchall()
            item["history"] = [dict(h) for h in hist]
            results.append(item)
        return results


def update_preorder(
    preorder_id: int,
    updates: dict[str, Any],
    source: str = "manual",
    status_note: str = "",
    email_uid: str = "",
    db_path: Path | None = None,
) -> dict[str, Any] | None:
    allowed_fields = {
        "customer_name",
        "customer_phone",
        "customer_address",
        "raw_order_copy",
        "product_sku",
        "product_name",
        "phone_model",
        "material",
        "color",
        "quantity",
        "unit_price",
        "advance_paid",
        "delivery_charge",
        "moveon_order_id",
        "moveon_tracking_no",
        "import_status",
        "notes",
    }
    now = utc_now_iso()

    with get_conn(db_path) as conn:
        existing = conn.execute("SELECT * FROM preorders WHERE id = ?", (preorder_id,)).fetchone()
        if not existing:
            return None

        set_clauses: list[str] = []
        values: list[Any] = []
        new_status = updates.get("import_status")

        for k, v in updates.items():
            if k not in allowed_fields:
                continue
            if k == "raw_order_copy":
                # Never strip raw_order_copy; preserve verbatim text
                val = "" if v is None else str(v)
            elif k == "quantity":
                val = max(1, int(v or 1))
            elif k in {"unit_price", "advance_paid", "delivery_charge"}:
                val = float(v or 0.0)
            elif k == "import_status":
                val = v if v in IMPORT_STAGES else existing["import_status"]
                new_status = val
            else:
                val = "" if v is None else str(v).strip()
            set_clauses.append(f"{k} = ?")
            values.append(val)

        if set_clauses:
            set_clauses.append("updated_at = ?")
            values.append(now)
            values.append(preorder_id)
            conn.execute(
                f"UPDATE preorders SET {', '.join(set_clauses)} WHERE id = ?",
                values,
            )

        if new_status and (new_status != existing["import_status"] or status_note):
            conn.execute(
                """
                INSERT INTO status_history (preorder_id, status, source, note, email_uid, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    preorder_id,
                    new_status,
                    source,
                    status_note or f"Status updated to {new_status}",
                    email_uid,
                    now,
                ),
            )

    return get_preorder(preorder_id, db_path=db_path)


def delete_preorder(preorder_id: int, db_path: Path | None = None) -> bool:
    with get_conn(db_path) as conn:
        cur = conn.execute("DELETE FROM preorders WHERE id = ?", (preorder_id,))
        return cur.rowcount > 0
