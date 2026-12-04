"""M2 多商供货增量与回滚单元测试（覆盖 TRAP-05 / TRAP-23）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from sparemerge.db_store import SupplyDedupLedger
from sparemerge.seed_loader import load_agm_baseline_seed
from sparemerge.supplier_catalog.service import AgriSpareCatalogConflictError, AgriSpareCatalogService


class TestAgriSpareCatalog(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = SupplyDedupLedger(Path(self._tmp.name) / "sparemerge.sqlite3")
        load_agm_baseline_seed(self.store.connection)
        self.svc = AgriSpareCatalogService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_stage_isolates_dirty_rows(self) -> None:
        """TRAP-05: 暂存批次自动隔离缺编号或非法坏行，同时保留合法行且不改在线目录。"""
        before_ids = {it.spare_id for it in self.svc.list_agm_items()}
        rows = [{'item_id': 'AGM-1707', 'title': '联合收割机双联切割动刀片 76mm 粗齿耐磨覆层', 'zone': '4LZ-8型', 'code': 'BLD-76-COAT', 'tags': ['联合收割机双联切割动刀片', '76mm', '粗齿', '覆层'], 'base_metric': 95.0, 'base_score': 0.92, 'exposure_pos': 2, 'is_new': True, 'cluster_hint': 'BLD76', 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}, {'item_id': '', 'title': '缺供应商编码脏配件', 'zone': '4LZ-8型', 'code': '', 'tags': [], 'base_metric': -50.0, 'base_score': 0.1}]
        summary = self.svc.stage_agm_batch("batch-dirty-01", rows, "2026-12-02T11:00:00Z")
        self.assertEqual(summary.agm_accepted_n, 1)
        self.assertEqual(len(summary.agm_rejected_rows), 1)
        after_ids = {it.spare_id for it in self.svc.list_agm_items()}
        self.assertEqual(before_ids, after_ids)

    def test_optimistic_lock_and_monotonic_restore(self) -> None:
        """TRAP-23: 发布与回滚强制校验预期世代，回滚后目录世代继续单调递增。"""
        valid_rows = [{'item_id': 'AGM-1707', 'title': '联合收割机双联切割动刀片 76mm 粗齿耐磨覆层', 'zone': '4LZ-8型', 'code': 'BLD-76-COAT', 'tags': ['联合收割机双联切割动刀片', '76mm', '粗齿', '覆层'], 'base_metric': 95.0, 'base_score': 0.92, 'exposure_pos': 2, 'is_new': True, 'cluster_hint': 'BLD76', 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}]
        self.svc.stage_agm_batch("batch-v2", valid_rows, "2026-12-02T11:00:00Z")
        with self.assertRaises(AgriSpareCatalogConflictError):
            self.svc.publish_agm_batch("batch-v2", expected_gen := 99, "2026-12-02T11:01:00Z")
        pub = self.svc.publish_agm_batch("batch-v2", 1, "2026-12-02T11:02:00Z")
        self.assertEqual(pub.agm_generation, 2)
        with self.assertRaises(AgriSpareCatalogConflictError):
            self.svc.restore_agm_generation(1, 1, "2026-12-02T11:03:00Z")
        rest = self.svc.restore_agm_generation(1, 2, "2026-12-02T11:04:00Z")
        self.assertEqual(rest.agm_generation, 3)
        self.assertEqual(self.svc.current_agm_cat_gen(), 3)

    def test_publish_updates_active_catalog_and_snapshot(self) -> None:
        valid_rows = [{'item_id': 'AGM-1707', 'title': '联合收割机双联切割动刀片 76mm 粗齿耐磨覆层', 'zone': '4LZ-8型', 'code': 'BLD-76-COAT', 'tags': ['联合收割机双联切割动刀片', '76mm', '粗齿', '覆层'], 'base_metric': 95.0, 'base_score': 0.92, 'exposure_pos': 2, 'is_new': True, 'cluster_hint': 'BLD76', 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}]
        new_id = valid_rows[0]["item_id"]
        self.svc.stage_agm_batch("batch-live", valid_rows, "2026-12-02T11:00:00Z")
        ed = self.svc.publish_agm_batch("batch-live", 1, "2026-12-02T11:05:00Z")
        self.assertEqual(ed.agm_generation, 2)
        ids = {it.spare_id for it in self.svc.list_agm_items()}
        self.assertIn(new_id, ids)

    def test_publish_empty_batch_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.publish_agm_batch("non-existent-batch", 1, "2026-12-02T11:05:00Z")

    def test_restore_missing_generation_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.restore_agm_generation(999, 1, "2026-12-02T11:05:00Z")

    def test_stage_empty_batch_id_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.stage_agm_batch("   ", [], "2026-12-02T11:05:00Z")


if __name__ == "__main__":
    unittest.main()
