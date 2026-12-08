"""Gmail IMAP sync and MoveOn import-status email parser."""

from __future__ import annotations

import email
import html
import imaplib
import os
import re
from email.header import decode_header
from email.message import Message
from pathlib import Path
from typing import Any

from .db import get_conn, update_preorder, utc_now_iso

ORDER_ID_PATTERNS = [
    re.compile(r"(?:moveon\s*)?order\s*(?:id|no|number|#)?\s*[:#\-]\s*([A-Z0-9][A-Z0-9\-]{3,24})", re.IGNORECASE),
    re.compile(r"#(MO[A-Z0-9\-]{3,22})\b", re.IGNORECASE),
    re.compile(r"\b(MO[\-_]?\d{4,16})\b", re.IGNORECASE),
]

TRACKING_PATTERNS = [
    re.compile(
        r"(?:tracking|waybill|awb|air\s*waybill|parcel\s*(?:id|no)|cn\s*no)\s*(?:id|no|number|#)?\s*[:#\-]\s*([A-Z0-9][A-Z0-9\-]{4,28})",
        re.IGNORECASE,
    ),
]

STATUS_RULES: list[tuple[str, list[str]]] = [
    ("Cancelled", ["cancelled", "canceled", "order closed", "refunded", "refund processed"]),
    ("Delivered", ["successfully delivered", "parcel delivered", "delivered to customer", "has been delivered"]),
    ("Ready for Delivery", ["ready for delivery", "ready for pickup", "out for delivery", "local courier", "ready to ship locally"]),
    ("Arrived in BD", ["arrived in bangladesh", "arrived at bd", "bd customs", "customs cleared", "dhaka warehouse", "dhaka hub", "reached bangladesh", "arrived in dhaka"]),
    ("Air Freight to BD", ["air freight", "flight departed", "in transit to bangladesh", "shipped to bd", "international transit", "boarded flight", "departed china", "airway"]),
    ("China Warehouse", ["china warehouse", "received at china", "guangzhou", "shenzhen", "domestic transit", "seller shipped", "shipped from supplier", "arrived at warehouse"]),
    ("Ordered on MoveOn", ["order confirmed", "order placed", "payment confirmed", "purchased on moveon", "processing your order", "thank you for your order"]),
]


def _decode_mime_header(value: str | None) -> str:
    if not value:
        return ""
    parts = decode_header(value)
    decoded: list[str] = []
    for chunk, charset in parts:
        if isinstance(chunk, bytes):
            decoded.append(chunk.decode(charset or "utf-8", errors="replace"))
        else:
            decoded.append(chunk)
    return "".join(decoded).strip()


def _strip_html(raw_html: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", raw_html)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _extract_body(msg: Message) -> str:
    plain_parts: list[str] = []
    html_parts: list[str] = []

    if msg.is_multipart():
        for part in msg.walk():
            ctype = (part.get_content_type() or "").lower()
            disp = (part.get("Content-Disposition") or "").lower()
            if "attachment" in disp:
                continue
            payload = part.get_payload(decode=True)
            if payload is None:
                continue
            charset = part.get_content_charset() or "utf-8"
            text = payload.decode(charset, errors="replace")
            if ctype == "text/plain":
                plain_parts.append(text)
            elif ctype == "text/html":
                html_parts.append(_strip_html(text))
    else:
        payload = msg.get_payload(decode=True)
        if payload is not None:
            charset = msg.get_content_charset() or "utf-8"
            text = payload.decode(charset, errors="replace")
            if (msg.get_content_type() or "").lower() == "text/html":
                html_parts.append(_strip_html(text))
            else:
                plain_parts.append(text)

    combined = "\n".join(plain_parts).strip() or "\n".join(html_parts).strip()
    return combined


def parse_moveon_email(
    subject: str,
    body: str,
    sender: str = "",
    received_at: str = "",
    email_uid: str = "",
    message_id: str = "",
) -> dict[str, Any]:
    """Extract MoveOn order ID, tracking number, and import status from email text."""
    text = f"{subject}\n{body}"

    parsed_order_id = ""
    for pattern in ORDER_ID_PATTERNS:
        m = pattern.search(text)
        if m:
            candidate = m.group(1).strip().rstrip(".,;:")
            if candidate.lower() not in {"id", "no", "number", "status", "confirmed"}:
                parsed_order_id = candidate
                break

    parsed_tracking_no = ""
    for pattern in TRACKING_PATTERNS:
        m = pattern.search(text)
        if m:
            candidate = m.group(1).strip().rstrip(".,;:")
            if candidate.lower() not in {"id", "no", "number"}:
                parsed_tracking_no = candidate
                break

    lowered = text.lower()
    detected_status = ""
    for stage, keywords in STATUS_RULES:
        if any(kw in lowered for kw in keywords):
            detected_status = stage
            break

    snippet = re.sub(r"\s+", " ", body).strip()[:500]
    uid = email_uid or message_id or f"manual-{abs(hash((subject, received_at, snippet)))}"

    return {
        "email_uid": uid,
        "message_id": message_id,
        "sender": sender,
        "subject": subject,
        "received_at": received_at,
        "parsed_order_id": parsed_order_id,
        "parsed_tracking_no": parsed_tracking_no,
        "detected_status": detected_status,
        "body_snippet": snippet,
    }


def process_and_store_email(
    parsed: dict[str, Any],
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Store parsed email (deduplicated) and auto-update matching preorder if found."""
    now = utc_now_iso()
    email_uid = parsed["email_uid"]

    with get_conn(db_path) as conn:
        existing = conn.execute(
            "SELECT * FROM moveon_emails WHERE email_uid = ?",
            (email_uid,),
        ).fetchone()
        if existing:
            return {"stored": False, "updated_preorder_id": None, "email": dict(existing)}

        linked_id: int | None = None
        order_id = parsed.get("parsed_order_id") or ""
        tracking_no = parsed.get("parsed_tracking_no") or ""

        if order_id:
            row = conn.execute(
                "SELECT id FROM preorders WHERE LOWER(moveon_order_id) = LOWER(?)",
                (order_id,),
            ).fetchone()
            if row:
                linked_id = int(row["id"])

        if linked_id is None and tracking_no:
            row = conn.execute(
                "SELECT id FROM preorders WHERE LOWER(moveon_tracking_no) = LOWER(?)",
                (tracking_no,),
            ).fetchone()
            if row:
                linked_id = int(row["id"])

        conn.execute(
            """
            INSERT INTO moveon_emails (
                email_uid, message_id, sender, subject, received_at,
                parsed_order_id, parsed_tracking_no, detected_status,
                body_snippet, linked_preorder_id, synced_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                email_uid,
                parsed.get("message_id", ""),
                parsed.get("sender", ""),
                parsed.get("subject", ""),
                parsed.get("received_at", ""),
                order_id,
                tracking_no,
                parsed.get("detected_status", ""),
                parsed.get("body_snippet", ""),
                linked_id,
                now,
            ),
        )
        stored_row = conn.execute(
            "SELECT * FROM moveon_emails WHERE email_uid = ?",
            (email_uid,),
        ).fetchone()

    updated_preorder_id: int | None = None
    if linked_id is not None:
        updates: dict[str, Any] = {}
        if parsed.get("detected_status"):
            updates["import_status"] = parsed["detected_status"]
        if tracking_no:
            updates["moveon_tracking_no"] = tracking_no
        if order_id:
            updates["moveon_order_id"] = order_id
        if updates:
            note = f"Gmail MoveOn Mail: {parsed.get('subject') or 'Status update'}"
            update_preorder(
                linked_id,
                updates,
                source="gmail_moveon",
                status_note=note,
                email_uid=email_uid,
                db_path=db_path,
            )
            updated_preorder_id = linked_id

    return {
        "stored": True,
        "updated_preorder_id": updated_preorder_id,
        "email": dict(stored_row) if stored_row else parsed,
    }


def link_email_to_preorder(
    email_id: int,
    preorder_id: int,
    db_path: Path | None = None,
) -> dict[str, Any] | None:
    """Manually link a stored MoveOn email to a preorder and apply its status."""
    with get_conn(db_path) as conn:
        email_row = conn.execute("SELECT * FROM moveon_emails WHERE id = ?", (email_id,)).fetchone()
        preorder_row = conn.execute("SELECT * FROM preorders WHERE id = ?", (preorder_id,)).fetchone()
        if not email_row or not preorder_row:
            return None
        conn.execute(
            "UPDATE moveon_emails SET linked_preorder_id = ? WHERE id = ?",
            (preorder_id, email_id),
        )

    updates: dict[str, Any] = {}
    if email_row["parsed_order_id"]:
        updates["moveon_order_id"] = email_row["parsed_order_id"]
    if email_row["parsed_tracking_no"]:
        updates["moveon_tracking_no"] = email_row["parsed_tracking_no"]
    if email_row["detected_status"]:
        updates["import_status"] = email_row["detected_status"]

    return update_preorder(
        preorder_id,
        updates,
        source="gmail_moveon",
        status_note=f"Linked Gmail MoveOn Mail: {email_row['subject']}",
        email_uid=email_row["email_uid"],
        db_path=db_path,
    )


def list_moveon_emails(db_path: Path | None = None) -> list[dict[str, Any]]:
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT e.*, p.order_code AS linked_order_code, p.customer_name AS linked_customer_name
            FROM moveon_emails e
            LEFT JOIN preorders p ON p.id = e.linked_preorder_id
            ORDER BY e.id DESC
            """
        ).fetchall()
        return [dict(r) for r in rows]


def get_gmail_config_status() -> dict[str, Any]:
    gmail_email = os.environ.get("GMAIL_EMAIL", "").strip()
    gmail_pw = os.environ.get("GMAIL_APP_PASSWORD", "").strip()
    query = os.environ.get("MOVEON_EMAIL_QUERY", "moveon").strip() or "moveon"
    host = os.environ.get("GMAIL_IMAP_HOST", "imap.gmail.com").strip() or "imap.gmail.com"
    return {
        "configured": bool(gmail_email and gmail_pw),
        "gmail_email": gmail_email,
        "imap_host": host,
        "search_query": query,
    }


def sync_gmail_moveon_emails(
    gmail_email: str = "",
    gmail_app_password: str = "",
    search_query: str = "",
    limit: int = 40,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Connect to Gmail via IMAP SSL, fetch MoveOn emails, and update preorders."""
    user = (gmail_email or os.environ.get("GMAIL_EMAIL", "")).strip()
    password = (gmail_app_password or os.environ.get("GMAIL_APP_PASSWORD", "")).strip()
    query = (search_query or os.environ.get("MOVEON_EMAIL_QUERY", "moveon")).strip() or "moveon"
    host = os.environ.get("GMAIL_IMAP_HOST", "imap.gmail.com").strip() or "imap.gmail.com"

    if not user or not password:
        return {
            "status": "not_configured",
            "error": "GMAIL_EMAIL and GMAIL_APP_PASSWORD are required in .env or Sync Settings.",
            "fetched": 0,
            "new_emails": 0,
            "updated_preorders": 0,
        }

    fetched = 0
    new_emails = 0
    updated_ids: set[int] = set()
    client: imaplib.IMAP4_SSL | None = None

    try:
        client = imaplib.IMAP4_SSL(host, 993)
        client.login(user, password)
        client.select("INBOX")

        typ, data = client.uid("search", None, "OR", f'(FROM "{query}")', f'(SUBJECT "{query}")')
        if typ != "OK" or not data or not data[0]:
            typ, data = client.uid("search", None, "TEXT", f'"{query}"')

        uids = data[0].split() if (typ == "OK" and data and data[0]) else []
        recent_uids = uids[-limit:]

        for uid_bytes in reversed(recent_uids):
            uid_str = uid_bytes.decode("ascii", errors="ignore")
            ftyp, msg_data = client.uid("fetch", uid_bytes, "(RFC822)")
            if ftyp != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                continue

            raw_bytes = msg_data[0][1]
            msg = email.message_from_bytes(raw_bytes)
            subject = _decode_mime_header(msg.get("Subject"))
            sender = _decode_mime_header(msg.get("From"))
            received_at = _decode_mime_header(msg.get("Date"))
            message_id = _decode_mime_header(msg.get("Message-ID"))
            body = _extract_body(msg)

            parsed = parse_moveon_email(
                subject=subject,
                body=body,
                sender=sender,
                received_at=received_at,
                email_uid=f"imap:{uid_str}",
                message_id=message_id,
            )
            res = process_and_store_email(parsed, db_path=db_path)
            fetched += 1
            if res["stored"]:
                new_emails += 1
            if res["updated_preorder_id"] is not None:
                updated_ids.add(res["updated_preorder_id"])

        return {
            "status": "success",
            "fetched": fetched,
            "new_emails": new_emails,
            "updated_preorders": len(updated_ids),
        }
    except Exception as exc:
        return {
            "status": "error",
            "error": str(exc),
            "fetched": fetched,
            "new_emails": new_emails,
            "updated_preorders": len(updated_ids),
        }
    finally:
        if client is not None:
            try:
                client.logout()
            except Exception:
                pass
