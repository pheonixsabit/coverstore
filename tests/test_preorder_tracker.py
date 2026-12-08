"""Tests for CoverStore Preorder Tracker."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from preorder_tracker.app import app
from preorder_tracker.db import init_db
from preorder_tracker.gmail_sync import parse_moveon_email
from preorder_tracker.order_parser import parse_customer_order_copy


class PreorderTrackerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test_preorders.db"
        os.environ["PREORDER_DB_PATH"] = str(self.db_path)
        init_db(self.db_path)
        self.client = TestClient(app)

    def tearDown(self) -> None:
        os.environ.pop("PREORDER_DB_PATH", None)
        self._tmp.cleanup()

    def test_preserve_verbatim_customer_order_copy(self) -> None:
        raw_copy = "  Name: Tanvir Ahmed\nPhone: +8801712345678\nAddress: Mirpur 10, Dhaka  \nModel: Realme Neo8\nQty: 2\nAdvance: 300 Tk (bKash) 📱  "
        parse_res = self.client.post("/api/parse-order", json={"raw_order_copy": raw_copy})
        self.assertEqual(parse_res.status_code, 200)
        parsed = parse_res.json()
        self.assertEqual(parsed["customer_name"], "Tanvir Ahmed")
        self.assertEqual(parsed["customer_phone"], "01712345678")
        self.assertEqual(parsed["quantity"], 2)
        self.assertEqual(parsed["advance_paid"], 300.0)
        self.assertEqual(parsed["raw_order_copy"], raw_copy)

        create_res = self.client.post(
            "/api/preorders",
            json={
                "raw_order_copy": raw_copy,
                "customer_name": parsed["customer_name"],
                "customer_phone": parsed["customer_phone"],
                "customer_address": parsed["customer_address"],
                "phone_model": parsed["phone_model"],
                "quantity": parsed["quantity"],
                "unit_price": 450.0,
                "advance_paid": parsed["advance_paid"],
                "moveon_order_id": "MO-20261208-777",
            },
        )
        self.assertEqual(create_res.status_code, 201)
        created = create_res.json()
        # Exact whitespace, emojis, and line breaks preserved
        self.assertEqual(created["raw_order_copy"], raw_copy)
        self.assertEqual(created["total_amount"], 900.0)
        self.assertEqual(created["due_amount"], 600.0)

        # Updating status must not alter raw_order_copy
        patch_res = self.client.patch(
            f"/api/preorders/{created['id']}",
            json={"import_status": "China Warehouse", "status_note": "Reached Guangzhou"},
        )
        self.assertEqual(patch_res.status_code, 200)
        self.assertEqual(patch_res.json()["raw_order_copy"], raw_copy)
        self.assertEqual(patch_res.json()["import_status"], "China Warehouse")

    def test_moveon_email_parser_and_auto_update(self) -> None:
        # Create preorder with MoveOn Order ID
        res = self.client.post(
            "/api/preorders",
            json={
                "raw_order_copy": "Customer: Nusrat\n01811223344",
                "customer_name": "Nusrat",
                "customer_phone": "01811223344",
                "moveon_order_id": "MO-998811",
                "unit_price": 500,
            },
        )
        self.assertEqual(res.status_code, 201)
        order = res.json()

        # Simulate receiving MoveOn air freight email
        email_res = self.client.post(
            "/api/gmail/parse-manual",
            json={
                "subject": "MoveOn Shipping Update - Order ID: MO-998811",
                "body": "Hello, Order ID: MO-998811 has boarded flight. Tracking No: AWB55443322. In transit to Bangladesh via air freight.",
            },
        )
        self.assertEqual(email_res.status_code, 200)
        payload = email_res.json()
        self.assertTrue(payload["stored"])
        self.assertEqual(payload["updated_preorder_id"], order["id"])

        # Verify preorder status & tracking updated
        fetched = self.client.get(f"/api/preorders/{order['id']}").json()
        self.assertEqual(fetched["import_status"], "Air Freight to BD")
        self.assertEqual(fetched["moveon_tracking_no"], "AWB55443322")
        self.assertGreaterEqual(len(fetched["history"]), 2)

        # Verify public tracking lookup
        track_res = self.client.get(f"/api/track/{order['order_code']}")
        self.assertEqual(track_res.status_code, 200)
        self.assertEqual(track_res.json()["count"], 1)
        self.assertEqual(track_res.json()["matches"][0]["import_status"], "Air Freight to BD")

    def test_parse_moveon_email_stages(self) -> None:
        p1 = parse_moveon_email(
            subject="Order Confirmed #MO123456",
            body="Thank you for your order on MoveOn.",
        )
        self.assertEqual(p1["parsed_order_id"], "MO123456")
        self.assertEqual(p1["detected_status"], "Ordered on MoveOn")

        p2 = parse_moveon_email(
            subject="Parcel Arrived in Bangladesh",
            body="Order No: MO-554433 Waybill: CN77889900 has arrived at Dhaka Warehouse and customs cleared.",
        )
        self.assertEqual(p2["parsed_order_id"], "MO-554433")
        self.assertEqual(p2["parsed_tracking_no"], "CN77889900")
        self.assertEqual(p2["detected_status"], "Arrived in BD")

    def test_inventory_and_ui_serve(self) -> None:
        inv_res = self.client.get("/api/inventory")
        self.assertEqual(inv_res.status_code, 200)
        self.assertGreater(inv_res.json()["count"], 0)

        root_res = self.client.get("/")
        self.assertEqual(root_res.status_code, 200)
        self.assertIn("CoverStore Preorder Tracker", root_res.text)


if __name__ == "__main__":
    unittest.main()
