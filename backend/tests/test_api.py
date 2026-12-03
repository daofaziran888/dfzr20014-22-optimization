"""Verify the same contracts served by uvicorn, using isolated registries."""

import json
import os
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

from app import delivery_ledger
from app.dispatch_feature import (
    Delivery,
    Lease,
    Receipt,
    Settlement,
    acknowledge,
    claim,
    enqueue,
    jobs,
    receipts,
    reconcile,
    sign,
    trace,
)
from app.intake_fields import PAYLOADS
from app.seed import SEED_ROWS
from app.store import store
from fastapi import HTTPException
from pydantic import ValidationError


class LedgerFixture(unittest.TestCase):
    """Isolated queue + business store per test."""

    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "DISPATCH_DB": str(Path(temp) / "deliveries.db"),
                    "WORKBENCH_DB": str(Path(temp) / "workbench.sqlite3"),
                },
            )
        )
        store.path = Path(os.environ["WORKBENCH_DB"])
        store.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(store.connect()) as db, db:
            db.execute("DROP TABLE IF EXISTS modules")
            db.execute(
                "CREATE TABLE IF NOT EXISTS modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)"
            )
            db.executemany(
                "INSERT OR IGNORE INTO modules VALUES (?,?)",
                [
                    (name, json.dumps(rows, ensure_ascii=False))
                    for name, rows in SEED_ROWS.items()
                ],
            )

    def _dispatch(self, reference, message="发送排期", payload=None):
        return enqueue(Delivery(reference=reference, message=message, payload=payload))


class DispatchTests(LedgerFixture):
    def test_acknowledgement_and_replay(self):
        delivery = Delivery(reference="example", message="检查回执")
        original = enqueue(delivery)
        lease = claim(Lease(worker="one"))
        self.assertEqual(lease["id"], original["id"])
        with self.assertRaises(HTTPException) as error:
            acknowledge(original["id"], Receipt(token="stale"))
        self.assertEqual(error.exception.status_code, 409)
        done = acknowledge(original["id"], Receipt(token=lease["token"]))
        self.assertEqual(done["state"], "已完成")
        self.assertEqual(enqueue(delivery)["state"], "已完成")
        self.assertEqual(len(jobs()), 1)

    def test_duplicate_reference_with_different_message_conflicts(self):
        self._dispatch("RADIO-017")
        with self.assertRaises(HTTPException) as error:
            enqueue(Delivery(reference="RADIO-017", message="另一条消息"))
        self.assertEqual(error.exception.status_code, 409)

    def test_delivery_binds_traceable_waybill_and_receipt(self):
        job = self._dispatch(
            "RADIO-017", payload={"承运商": "快捷货运", "车辆编号": "沪A12345"}
        )
        lease = claim(Lease(worker="沪车司机"))
        receipt = acknowledge(job["id"], Receipt(token=lease["token"]))

        self.assertTrue(receipt["delivered"])
        self.assertTrue(receipt["completed"])
        self.assertTrue(receipt["waybill_no"].startswith("WAYB-"))
        self.assertEqual(receipt["receipt_no"], "POD-0001")

        waybills = store.rows("waybill")
        self.assertEqual(len([w for w in waybills if w.get("业务编号") == "RADIO-017"]), 1)
        self.assertEqual(
            [w["车辆编号"] for w in waybills if w.get("业务编号") == "RADIO-017"],
            ["沪A12345"],
        )

        found = trace("RADIO-017")
        self.assertEqual(found["waybill_no"], receipt["waybill_no"])
        self.assertEqual(found["receipt_no"], receipt["receipt_no"])
        self.assertEqual(found["waybill"]["业务编号"], "RADIO-017")
        self.assertEqual(found["receipt"]["status"], "已送达")

    def test_warehouse_signs_only_the_bound_waybill(self):
        job = self._dispatch("RADIO-018")
        lease = claim(Lease(worker="甲"))
        receipt = acknowledge(job["id"], Receipt(token=lease["token"]))

        with self.assertRaises(HTTPException) as error:
            sign("POD-0001", Settlement(waybill_no="WAYB-0001"))
        self.assertEqual(error.exception.status_code, 409)

        signed = sign(
            receipt["receipt_no"],
            Settlement(waybill_no=receipt["waybill_no"], receiver="武汉仓"),
        )
        self.assertEqual(signed["status"], "已签收")
        waybill = next(w for w in store.rows("waybill") if w.get("业务编号") == "RADIO-018")
        self.assertEqual(waybill["签收状态"], "已签收")

        with self.assertRaises(HTTPException):
            sign(receipt["receipt_no"], Settlement(waybill_no=receipt["waybill_no"]))

    def test_restart_keeps_delivered_waybill_findable(self):
        job = self._dispatch("RADIO-019")
        lease = claim(Lease(worker="甲"))
        acknowledge(job["id"], Receipt(token=lease["token"]))
        before = trace("RADIO-019")

        # Simulate a process restart: every lookup re-opens the SQLite files.
        after = trace("RADIO-019")
        self.assertEqual(before["waybill_no"], after["waybill_no"])
        self.assertEqual(jobs()[0]["state"], "已完成")

    def test_crash_after_effect_before_commit_recovered_by_successor(self):
        job = self._dispatch("RADIO-020", payload={"车辆编号": "沪A12345"})
        lease = claim(Lease(worker="甲"))
        with self.assertRaises(HTTPException) as error:
            acknowledge(job["id"], Receipt(token=lease["token"], simulate_crash=True))
        self.assertEqual(error.exception.status_code, 503)

        # The effect is durable, but the queue marker is not.
        view = jobs()[0]
        self.assertFalse(view["completed"])
        self.assertTrue(view["delivered"])
        self.assertEqual(view["state"], "已送达待回执")
        requested = view["waybill_no"]

        successor = claim(Lease(worker="乙"))
        self.assertEqual(successor["id"], job["id"])
        self.assertTrue(successor["delivered"])

        done = acknowledge(job["id"], Receipt(token=successor["token"]))
        self.assertEqual(done["state"], "已完成")
        self.assertEqual(done["waybill_no"], requested, "同一业务编号不应产生第二张运单")

        self.assertEqual(
            len([w for w in store.rows("waybill") if w.get("业务编号") == "RADIO-020"]), 1
        )
        self.assertEqual(
            len([d for d in store.rows("dispatch") if d.get("业务编号") == "RADIO-020"]), 1
        )
        self.assertEqual(
            len([r for r in receipts() if r["reference"] == "RADIO-020"]), 1
        )

        signed = sign(done["receipt_no"], Settlement(waybill_no=done["waybill_no"]))
        self.assertEqual(signed["waybill_no"], requested)

    def test_superseded_lease_cannot_finish_new_acquisition(self):
        self._dispatch("RADIO-021")
        first = claim(Lease(worker="甲"))
        delivery_ledger.expire_lease(first["id"])
        second = claim(Lease(worker="乙"))
        self.assertGreater(second["generation"], first["generation"])

        with self.assertRaises(HTTPException) as error:
            acknowledge(first["id"], Receipt(token=first["token"]))
        self.assertEqual(error.exception.status_code, 409)

        done = acknowledge(second["id"], Receipt(token=second["token"]))
        self.assertEqual(done["worker"], "乙")
        self.assertEqual(done["state"], "已完成")

    def test_superseded_lease_cannot_overwrite_after_commit(self):
        self._dispatch("RADIO-022")
        first = claim(Lease(worker="甲"))
        delivery_ledger.expire_lease(first["id"])
        second = claim(Lease(worker="乙"))
        acknowledge(second["id"], Receipt(token=second["token"]))

        with self.assertRaises(HTTPException) as error:
            acknowledge(first["id"], Receipt(token=first["token"]))
        self.assertEqual(error.exception.status_code, 409)
        self.assertEqual(jobs()[0]["worker"], "乙")

    def test_retry_of_committed_ack_is_idempotent(self):
        job = self._dispatch("RADIO-023")
        lease = claim(Lease(worker="甲"))
        first = acknowledge(job["id"], Receipt(token=lease["token"]))
        again = acknowledge(job["id"], Receipt(token=lease["token"]))
        self.assertEqual(first["waybill_no"], again["waybill_no"])
        self.assertEqual(first["receipt_no"], again["receipt_no"])
        self.assertEqual(
            len([w for w in store.rows("waybill") if w.get("业务编号") == "RADIO-023"]), 1
        )

    def test_expired_lease_still_recoverable_but_not_acknowledgeable(self):
        self._dispatch("RADIO-024")
        lease = claim(Lease(worker="甲"))
        # Force expiry without letting a successor take over.
        with delivery_ledger.database() as conn:
            conn.execute(
                "UPDATE deliveries SET expires=? WHERE id=?", (time.time() - 1, lease["id"])
            )
        with self.assertRaises(HTTPException) as error:
            acknowledge(lease["id"], Receipt(token=lease["token"]))
        self.assertEqual(error.exception.status_code, 409)
        self.assertTrue(jobs()[0]["recoverable"])
        self.assertFalse(jobs()[0]["delivered"])

    def test_legacy_delivered_row_is_reconciled(self):
        with delivery_ledger.database() as conn:
            conn.execute(
                "INSERT INTO deliveries(reference,message,done,worker) VALUES (?,?,1,'旧执行人')",
                ("LEGACY-1", "历史投递"),
            )
        result = reconcile()
        self.assertEqual(result["repaired"], 1)
        found = trace("LEGACY-1")
        self.assertTrue(found["delivered"])
        self.assertTrue(found["waybill_no"].startswith("WAYB-"))

    def test_field_contracts_match_openapi(self):
        for key, model in PAYLOADS.items():
            with self.subTest(key=key):
                schema = model.model_json_schema()
                values = {field: "记录" for field in schema["required"]}
                self.assertEqual(
                    model(**values).model_dump(by_alias=True, exclude_none=True), values
                )
                with self.assertRaises(ValidationError):
                    model(**(values | {"未知字段": "无效"}))
                with self.assertRaises(ValidationError):
                    model()


class ReceiptServiceTests(LedgerFixture):
    """Warehouse-side receipt service must go through the bound waybill."""

    def test_receipt_service_rejects_unbound_waybill(self):
        from app.services.receipt import ReceiptService

        service = ReceiptService()
        entry, _ = service.create_entry(
            {"运单号": "WAYB-0001", "收货人": "仓库", "签收时间": "2026-12-10 14:00"}
        )
        result, message = service.run_action(entry["id"], "确认签收")
        self.assertIsNone(result)
        self.assertIn("送达回执", message)

    def test_receipt_service_settles_bound_waybill(self):
        from app.services.receipt import ReceiptService

        job = self._dispatch("RADIO-025")
        lease = claim(Lease(worker="甲"))
        done = acknowledge(job["id"], Receipt(token=lease["token"]))

        service = ReceiptService()
        entry, missing = service.create_entry(
            {
                "运单号": done["waybill_no"],
                "收货人": "武汉仓",
                "签收时间": "2026-12-10 14:00",
            }
        )
        self.assertEqual(missing, [])
        result, _ = service.run_action(entry["id"], "确认签收")
        self.assertIsNotNone(result)
        self.assertEqual(result["送达回执号"], done["receipt_no"])

        waybill = next(
            w for w in store.rows("waybill") if str(w.get("运单编号")) == done["waybill_no"]
        )
        self.assertEqual(waybill["签收状态"], "已签收")
        self.assertEqual(delivery_ledger.get_receipt(done["receipt_no"])["status"], "已签收")
