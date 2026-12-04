"""M3 召回停售批次拦截单元测试（覆盖 TRAP-19 / TRAP-43）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from sparemerge.db_store import SupplyDedupLedger
from sparemerge.seed_loader import load_agm_baseline_seed
from sparemerge.supplier_catalog.service import AgriSpareCatalogService
from sparemerge.recall_ban_gate.service import AgriSpareRestrictionService


class TestAgriSpareRestriction(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = SupplyDedupLedger(Path(self._tmp.name) / "sparemerge.sqlite3")
        load_agm_baseline_seed(self.store.connection)
        self.cat = AgriSpareCatalogService(self.store.connection)
        self.svc = AgriSpareRestrictionService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_half_open_window_boundary(self) -> None:
        """TRAP-19: 左闭右开有效窗 [start, end) 在起点生效、终点精确释放。"""
        self.svc.set_agm_restriction(
            {
                "item_id": "AGM-1701",
                "reason": "AGM_WINDOW_TEST",
                "win_start": "2026-12-02T11:00:00Z",
                "win_end": "2026-12-02T12:00:00Z",
                "suspended": True,
            },
            "2026-12-02T11:50:00Z",
        )
        items = self.cat.list_agm_items()
        vis_start = self.svc.evaluate_agm_items(items, "2026-12-02T11:00:00Z", None)
        vis_end = self.svc.evaluate_agm_items(items, "2026-12-02T12:00:00Z", None)
        self.assertNotIn("AGM-1701", vis_start.agm_visible_ids)
        self.assertIn("AGM-1701", vis_end.agm_visible_ids)

    def test_restriction_survives_catalog_restore(self) -> None:
        """TRAP-43: 独立禁售约束不随目录回滚至旧世代而复活已禁售项。"""
        valid_rows = [{'item_id': 'AGM-1707', 'title': '联合收割机双联切割动刀片 76mm 粗齿耐磨覆层', 'zone': '4LZ-8型', 'code': 'BLD-76-COAT', 'tags': ['联合收割机双联切割动刀片', '76mm', '粗齿', '覆层'], 'base_metric': 95.0, 'base_score': 0.92, 'exposure_pos': 2, 'is_new': True, 'cluster_hint': 'BLD76', 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}]
        self.cat.stage_agm_batch("b-r1", valid_rows, "2026-12-02T11:00:00Z")
        self.cat.publish_agm_batch("b-r1", 1, "2026-12-02T11:05:00Z")
        self.svc.set_agm_restriction(
            {
                "item_id": "AGM-1701",
                "reason": "AGM_PERSISTENT_HOLD",
                "win_start": "2026-01-01T00:00:00Z",
                "win_end": "2027-01-01T00:00:00Z",
                "suspended": True,
            },
            "2026-12-02T11:06:00Z",
        )
        self.cat.restore_agm_generation(1, 2, "2026-12-02T11:07:00Z")
        vis = self.svc.evaluate_agm_items(self.cat.list_agm_items(), "2026-12-02T11:08:00Z", None)
        self.assertNotIn("AGM-1701", vis.agm_visible_ids)
        self.assertNotIn("AGM-1704", vis.agm_visible_ids)

    def test_set_restriction_increments_generation(self) -> None:
        g0 = self.svc.current_agm_rest_gen()
        res = self.svc.set_agm_restriction(
            {
                "item_id": "AGM-1701",
                "reason": "AGM_TEMP_BLOCK",
                "win_start": "2026-02-01T00:00:00Z",
                "win_end": "2026-12-31T00:00:00Z",
                "suspended": True,
            },
            "2026-12-02T10:00:00Z",
        )
        self.assertEqual(res["restriction_generation"], g0 + 1)

    def test_release_restriction_restores_visibility(self) -> None:
        self.svc.set_agm_restriction(
            {
                "item_id": "AGM-1704",
                "reason": "AGM_RELEASED",
                "win_start": "2026-01-01T00:00:00Z",
                "win_end": "2027-01-01T00:00:00Z",
                "suspended": False,
            },
            "2026-12-02T10:00:00Z",
        )
        vis = self.svc.evaluate_agm_items(self.cat.list_agm_items(), "2026-12-02T10:10:00Z", None)
        self.assertIn("AGM-1704", vis.agm_visible_ids)

    def test_grant_expiry_and_revocation(self) -> None:
        self.svc.upsert_agm_grant(
            {
                "user_id": "auditor-temp",
                "tenant": "default",
                "role": "reviewer",
                "win_start": "2026-01-01T00:00:00Z",
                "win_end": "2026-12-31T00:00:00Z",
                "revoked": True,
            },
            "2026-12-02T10:00:00Z",
        )
        grant = self.svc.get_agm_grant("auditor-temp")
        self.assertIsNotNone(grant)
        vis = self.svc.evaluate_agm_items(self.cat.list_agm_items(), "2026-12-02T10:05:00Z", "auditor-temp")
        self.assertTrue(vis.agm_all_masked)
        self.assertEqual(len(vis.agm_visible_ids), 0)

    def test_invalid_restriction_window_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.set_agm_restriction(
                {
                    "item_id": "AGM-1701",
                    "win_start": "2026-12-10T00:00:00Z",
                    "win_end": "2026-12-01T00:00:00Z",
                },
                "2026-12-02T10:00:00Z",
            )


if __name__ == "__main__":
    unittest.main()
