import hashlib
import hmac
import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid4

from fastapi import HTTPException

from gateway.products import router as products_router


class FakeConn:
    def __init__(self, slots=3, used=0, slot_order_exists=True, status="photos_needed", has_model=False, has_project=False):
        self.slots = slots
        self.used = used
        self.slot_order_exists = slot_order_exists
        self.status = status
        self.has_model = has_model
        self.has_project = has_project
        self.queries = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql, params=()):
        self.queries.append((sql, params))
        cur = MagicMock()
        if "SELECT product_slots FROM voxora_v2.users" in sql:
            cur.fetchone.return_value = (self.slots,)
        elif "SELECT count(*) FROM voxora_v2.products" in sql:
            cur.fetchone.return_value = (self.used,)
        elif "SELECT id, name, description, status, confirmed FROM voxora_v2.products" in sql:
            cur.fetchone.return_value = (uuid4(), "Ring", "", self.status, self.status == "confirmed")
        elif "SELECT 1 FROM voxora_v2.product_models" in sql:
            cur.fetchone.return_value = (1,) if self.has_model else None
        elif "SELECT 1 FROM voxora_v2.projects" in sql:
            cur.fetchone.return_value = (1,) if self.has_project else None
        elif "INSERT INTO voxora_v2.products" in sql:
            self.used += 1
        elif "UPDATE voxora_v2.product_slot_orders" in sql:
            if self.slot_order_exists:
                self.slot_order_exists = False
                cur.fetchone.return_value = (uuid4(),)
            else:
                cur.fetchone.return_value = None
        elif "UPDATE voxora_v2.users SET product_slots = product_slots + 1" in sql:
            self.slots += 1
        return cur


class ProductSlotTests(unittest.TestCase):
    def test_three_products_free_fourth_requires_slot(self):
        uid = uuid4()
        conn = FakeConn(slots=3, used=0)
        with patch.object(products_router, "db", return_value=conn):
            for i in range(3):
                res = products_router.create_product(
                    products_router.ProductIn(name=f"Ring {i+1}"), uid=uid
                )
                self.assertEqual(res["status"], "photos_needed")
            with self.assertRaises(HTTPException) as ctx:
                products_router.create_product(
                    products_router.ProductIn(name="Ring 4"), uid=uid
                )
            self.assertEqual(ctx.exception.status_code, 402)

    def test_cannot_delete_product_after_model_or_project(self):
        uid = uuid4()
        pid = uuid4()
        with patch.object(products_router, "db", return_value=FakeConn(status="model_ready", has_model=True)):
            with self.assertRaises(HTTPException) as ctx:
                products_router.delete_product(pid=pid, uid=uid)
            self.assertEqual(ctx.exception.status_code, 409)
        with patch.object(products_router, "db", return_value=FakeConn(status="photos_needed", has_project=True)):
            with self.assertRaises(HTTPException) as ctx:
                products_router.delete_product(pid=pid, uid=uid)
            self.assertEqual(ctx.exception.status_code, 409)
        with patch.object(products_router, "db", return_value=FakeConn(status="photos_needed")):
            self.assertEqual(products_router.delete_product(pid=pid, uid=uid), {"ok": True})

    def test_test_pay_unlocks_one_slot(self):
        uid = uuid4()
        conn = FakeConn(slots=3, used=3)
        with (
            patch.object(products_router, "db", return_value=conn),
            patch.object(products_router, "test_mode", return_value=True),
        ):
            summary = products_router.test_pay_product_slot(uid=uid)
            self.assertEqual(summary["product_slots"], 4)
            self.assertEqual(summary["available_slots"], 1)
            res = products_router.create_product(
                products_router.ProductIn(name="Ring 4"), uid=uid
            )
            self.assertEqual(res["status"], "photos_needed")

    def test_verify_payment_unlocks_once_and_blocks_replay(self):
        uid = uuid4()
        conn = FakeConn(slots=3, used=3, slot_order_exists=True)
        order_id = "order_test_123"
        pay_id = "pay_test_456"
        secret = "rzp_secret_xyz"
        sig = hmac.new(
            secret.encode(), f"{order_id}|{pay_id}".encode(), hashlib.sha256
        ).hexdigest()
        proof = products_router.SlotPaymentProof(
            razorpay_order_id=order_id,
            razorpay_payment_id=pay_id,
            razorpay_signature=sig,
        )
        fake_resp = MagicMock()
        fake_resp.json.return_value = {
            "status": "captured",
            "order_id": order_id,
            "amount": 5000,
            "currency": "INR",
        }
        fake_client = MagicMock()
        fake_client.__enter__.return_value = fake_client
        fake_client.get.return_value = fake_resp

        with (
            patch.object(products_router, "db", return_value=conn),
            patch.object(products_router, "test_mode", return_value=False),
            patch.object(
                products_router,
                "setting",
                side_effect=lambda k, d="": "rzp_key" if k == "RAZORPAY_KEY_ID" else secret,
            ),
            patch.object(products_router.httpx, "Client", return_value=fake_client),
        ):
            summary = products_router.verify_product_slot_payment(proof, uid=uid)
            self.assertEqual(summary["product_slots"], 4)
            with self.assertRaises(HTTPException) as ctx:
                products_router.verify_product_slot_payment(proof, uid=uid)
            self.assertEqual(ctx.exception.status_code, 409)


if __name__ == "__main__":
    unittest.main()
