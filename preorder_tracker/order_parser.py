"""Smart parser for raw customer preorder text.

Extracts structured fields (name, phone, address, model, color, quantity,
advance paid) while preserving the exact verbatim raw_order_copy.
"""

from __future__ import annotations

import re
from typing import Any

BD_PHONE_RE = re.compile(r"(?:\+?88)?(01[3-9]\d{8})\b")
QTY_RE = re.compile(r"(?:qty|quantity|pcs|pieces|পরিমাণ)\s*[:=\-]?\s*(\d+)", re.IGNORECASE)
ADVANCE_RE = re.compile(
    r"(?:advance|adv|bkash|nagad|rocket|paid|অগ্রিম)\s*[:=\-]?\s*(?:bdt|tk|৳)?\s*(\d+(?:\.\d+)?)",
    re.IGNORECASE,
)

LABEL_PATTERNS = {
    "customer_name": re.compile(r"^(?:name|customer|নাম)\s*[:=\-]\s*(.+)$", re.IGNORECASE),
    "customer_phone": re.compile(r"^(?:phone|mobile|cell|contact|number|ফোন|মোবাইল)\s*[:=\-]\s*(.+)$", re.IGNORECASE),
    "customer_address": re.compile(r"^(?:address|addr|location|delivery\s*address|ঠিকানা)\s*[:=\-]\s*(.+)$", re.IGNORECASE),
    "phone_model": re.compile(r"^(?:model|phone\s*model|device|মডেল)\s*[:=\-]\s*(.+)$", re.IGNORECASE),
    "color": re.compile(r"^(?:color|colour|variant|রঙ|কালার)\s*[:=\-]\s*(.+)$", re.IGNORECASE),
    "product_sku": re.compile(r"^(?:sku|code|product\s*code)\s*[:=\-]\s*(.+)$", re.IGNORECASE),
    "product_name": re.compile(r"^(?:product|item|cover|case|প্রোডাক্ট)\s*[:=\-]\s*(.+)$", re.IGNORECASE),
    "notes": re.compile(r"^(?:note|notes|remark|remarks|নোট)\s*[:=\-]\s*(.+)$", re.IGNORECASE),
}


def parse_customer_order_copy(raw_text: str) -> dict[str, Any]:
    """Parse structured hints from raw customer message without mutating raw_text."""
    result: dict[str, Any] = {
        "raw_order_copy": raw_text,
        "customer_name": "",
        "customer_phone": "",
        "customer_address": "",
        "phone_model": "",
        "color": "",
        "product_sku": "",
        "product_name": "",
        "quantity": 1,
        "advance_paid": 0.0,
        "notes": "",
    }

    if not raw_text:
        return result

    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    unmatched_lines: list[str] = []

    for line in lines:
        matched_label = False
        for field, pattern in LABEL_PATTERNS.items():
            m = pattern.match(line)
            if m:
                val = m.group(1).strip()
                if field == "customer_phone":
                    phone_m = BD_PHONE_RE.search(val.replace("-", "").replace(" ", ""))
                    result[field] = phone_m.group(1) if phone_m else val
                elif not result[field]:
                    result[field] = val
                matched_label = True
                break
        if not matched_label:
            unmatched_lines.append(line)

    # Fallback BD phone detection anywhere in text
    if not result["customer_phone"]:
        compact = raw_text.replace("-", "").replace(" ", "")
        phone_m = BD_PHONE_RE.search(compact)
        if phone_m:
            result["customer_phone"] = phone_m.group(1)

    qty_m = QTY_RE.search(raw_text)
    if qty_m:
        result["quantity"] = max(1, int(qty_m.group(1)))

    adv_m = ADVANCE_RE.search(raw_text)
    if adv_m:
        try:
            result["advance_paid"] = float(adv_m.group(1))
        except ValueError:
            pass

    # If name/address still missing, infer lightly from unlabeled lines
    if not result["customer_name"] and unmatched_lines:
        for candidate in unmatched_lines:
            if not BD_PHONE_RE.search(candidate.replace("-", "").replace(" ", "")) and len(candidate) <= 50:
                result["customer_name"] = candidate
                break

    if not result["customer_address"] and len(unmatched_lines) > 1:
        for candidate in unmatched_lines:
            if candidate != result["customer_name"] and not BD_PHONE_RE.search(candidate.replace("-", "").replace(" ", "")):
                if len(candidate) > 8:
                    result["customer_address"] = candidate
                    break

    return result
