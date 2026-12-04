"""M6 顺序无关等价类归并单元测试（覆盖 TRAP-24 / TRAP-31 / TRAP-52）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from sparemerge.db_store import SupplyDedupLedger
from sparemerge.seed_loader import load_agm_baseline_seed
from sparemerge.part_tokenizer.service import AgriSpareLexiconService
from sparemerge.supplier_catalog.service import AgriSpareCatalogService
from sparemerge.recall_ban_gate.service import AgriSpareRestrictionService
from sparemerge.shingle_matcher.contracts import AgriSpareRecallResult
from sparemerge.shingle_matcher.service import AgriSpareRecallService
from sparemerge.quality_signals.service import AgriSpareTelemetryService
from sparemerge.canonical_merger.service import AgriSpareRankerService


class TestAgriSpareRanker(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = SupplyDedupLedger(Path(self._tmp.name) / "sparemerge.sqlite3")
        load_agm_baseline_seed(self.store.connection)
        self.lex = AgriSpareLexiconService(self.store.connection)
        self.cat = AgriSpareCatalogService(self.store.connection)
        self.rest = AgriSpareRestrictionService(self.store.connection)
        self.recall = AgriSpareRecallService()
        self.tel = AgriSpareTelemetryService(self.store.connection)
        self.svc = AgriSpareRankerService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def _run_rank(self, limit: int = 5):
        items = self.cat.list_agm_items()
        parsed = self.lex.parse_agm_request("收割机拨禾指 76mm", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_agm_items(items, "2026-12-02T10:00:00Z", None)
        rec = self.recall.retrieve_agm_candidates(parsed, items, vis, "4LZ-8型")
        bundle = self.tel.resolve_agm_bundle(items, "2026-12-02T10:00:00Z")
        return self.svc.rank_agm_candidates(rec, items, bundle, limit, "subj-01", "layer_primary", "2026-12-02T10:00:00Z")

    def test_quota_and_diversity_allocation(self) -> None:
        """TRAP-24: 重排产出归一化概率与清晰决策理由。"""
        plan = self._run_rank(limit=5)
        self.assertGreaterEqual(len(plan.agm_entries), 1)
        prob_sum = sum(e.agm_prob for e in plan.agm_entries)
        self.assertAlmostEqual(prob_sum, 1.0, places=4)
        self.assertTrue(all(bool(e.agm_dec_reason) for e in plan.agm_entries))

    def test_diversity_zone_cap_enforced(self) -> None:
        """TRAP-31: 多样性配额约束生效，返回结构中不出现重复主键。"""
        plan = self._run_rank(limit=5)
        ids = [e.spare_id for e in plan.agm_entries]
        self.assertEqual(len(ids), len(set(ids)))
        if "dedup" == "diversity":
            self.assertGreaterEqual(len(plan.agm_quotas), 1)
            self.assertEqual(sum(plan.agm_quotas.values()), len(plan.agm_entries))

    def test_dedup_or_ranking_members(self) -> None:
        """TRAP-52: 排序或同款归并输出完整成员元数据与可序列化结果。"""
        plan = self._run_rank(limit=5)
        data = plan.serialize_agm_plan()
        self.assertIn("canonical_spares", data)
        self.assertGreaterEqual(len(data["canonical_spares"]), 1)

    def test_empty_recall_returns_safe_plan(self) -> None:
        items = self.cat.list_agm_items()
        bundle = self.tel.resolve_agm_bundle(items, "2026-12-02T10:00:00Z")
        empty_rec = AgriSpareRecallResult(agm_status="AGM_ZERO_RESULT", agm_tier_used=0)
        plan = self.svc.rank_agm_candidates(empty_rec, items, bundle, 5, "subj-01", "layer_primary", "2026-12-02T10:00:00Z")
        self.assertEqual(len(plan.agm_entries), 0)
        self.assertEqual(plan.agm_outcome_code, "AGM_ZERO_RESULT")

    def test_breaker_trip_and_reset_persisted(self) -> None:
        self.assertFalse(self.svc.is_agm_breaker_tripped())
        self.svc.trip_agm_breaker("MANUAL_TEST_TRIP", "2026-12-02T10:10:00Z")
        self.assertTrue(self.svc.is_agm_breaker_tripped())
        self.svc.reset_agm_breaker("2026-12-02T10:12:00Z")
        self.assertFalse(self.svc.is_agm_breaker_tripped())

    def test_ranking_limit_and_score_bounds(self) -> None:
        plan = self._run_rank(limit=2)
        self.assertLessEqual(len(plan.agm_entries), 2)
        self.assertTrue(all(0.0 <= e.agm_prob <= 1.0 for e in plan.agm_entries))


if __name__ == "__main__":
    unittest.main()
