"""M7 归并索引回执与审计单元测试（覆盖 TRAP-26 / TRAP-35 / TRAP-53）。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from sparemerge.db_store import SupplyDedupLedger
from sparemerge.seed_loader import load_agm_baseline_seed
from sparemerge.part_tokenizer.service import AgriSpareLexiconService
from sparemerge.supplier_catalog.service import AgriSpareCatalogService
from sparemerge.recall_ban_gate.service import AgriSpareRestrictionService
from sparemerge.shingle_matcher.service import AgriSpareRecallService
from sparemerge.quality_signals.service import AgriSpareTelemetryService
from sparemerge.canonical_merger.service import AgriSpareRankerService
from sparemerge.merge_audit.service import AgriSpareAuditService, AgriSpareStaleReceiptError


class TestAgriSpareAudit(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "sparemerge.sqlite3"
        self.store = SupplyDedupLedger(self.db_path)
        load_agm_baseline_seed(self.store.connection)
        self.lex = AgriSpareLexiconService(self.store.connection)
        self.cat = AgriSpareCatalogService(self.store.connection)
        self.rest = AgriSpareRestrictionService(self.store.connection)
        self.recall = AgriSpareRecallService()
        self.tel = AgriSpareTelemetryService(self.store.connection)
        self.ranker = AgriSpareRankerService(self.store.connection)
        self.svc = AgriSpareAuditService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def _issue_sample(self, export_path: Path | None = None):
        items = self.cat.list_agm_items()
        parsed = self.lex.parse_agm_request("收割机拨禾指 76mm", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_agm_items(items, "2026-12-02T10:00:00Z", None)
        rec = self.recall.retrieve_agm_candidates(parsed, items, vis, "4LZ-8型")
        bundle = self.tel.resolve_agm_bundle(items, "2026-12-02T10:00:00Z")
        plan = self.ranker.rank_agm_candidates(rec, items, bundle, 5, "subj-audit", "layer_a", "2026-12-02T10:00:00Z")
        return self.svc.issue_agm_receipt(
            parsed, vis, plan, self.cat.current_agm_cat_gen(), bundle.agm_tel_gen, "2026-12-02T10:00:00Z", export_path
        )

    def test_atomic_receipt_export_and_reload(self) -> None:
        """TRAP-26: 原子 JSON 导出回执且重建数据库连接后可完整回读。"""
        out_file = Path(self._tmp.name) / "receipt_export.json"
        slip = self._issue_sample(export_path=out_file)
        self.assertTrue(out_file.is_file())
        exported = json.loads(out_file.read_text(encoding="utf-8"))
        self.assertEqual(exported["receipt_id"], slip.agm_receipt_id)
        reopened = SupplyDedupLedger(self.db_path)
        try:
            reloaded = AgriSpareAuditService(reopened.connection).load_agm_receipt(slip.agm_receipt_id)
            self.assertIsNotNone(reloaded)
            self.assertEqual(reloaded.agm_edition_digest, slip.agm_edition_digest)
        finally:
            reopened.close()

    def test_stale_receipt_rejected_after_mutation(self) -> None:
        """TRAP-35: 上游词典变更推进世代后，沿用旧回执提交反馈立即触发陈旧异常。"""
        slip = self._issue_sample()
        self.lex.upsert_agm_rule(
            {
                "rule_id": "L-MUT-01",
                "source": "变更验证词",
                "canonical": "新版标准词",
                "priority": 12,
                "equiv_group": "grp-mut",
                "eff_start": "2026-01-01T00:00:00Z",
                "eff_end": "2027-01-01T00:00:00Z",
            },
            "2026-12-02T10:30:00Z",
        )
        chk = self.svc.verify_agm_receipt(slip.agm_receipt_id)
        self.assertFalse(chk.agm_valid)
        self.assertIn("lexicon", chk.agm_mismatched)
        with self.assertRaises(AgriSpareStaleReceiptError):
            self.svc.submit_agm_feedback(slip.agm_receipt_id, "stale-note", "2026-12-02T10:35:00Z")

    def test_edition_vector_propagation(self) -> None:
        """TRAP-53: 限制项更新推进 restriction 世代并反映在四维版本向量中。"""
        ed0 = self.svc.read_agm_editions()
        self.rest.set_agm_restriction(
            {
                "item_id": "AGM-1701",
                "reason": "AGM_PROP_TEST",
                "win_start": "2026-05-01T00:00:00Z",
                "win_end": "2026-12-31T00:00:00Z",
                "suspended": True,
            },
            "2026-12-02T10:20:00Z",
        )
        ed1 = self.svc.read_agm_editions()
        self.assertEqual(ed1.agm_res_g, ed0.agm_res_g + 1)

    def test_feedback_accepted_on_live_receipt(self) -> None:
        slip = self._issue_sample()
        res = self.svc.submit_agm_feedback(slip.agm_receipt_id, "confirm_ok", "2026-12-02T10:05:00Z")
        self.assertTrue(res["accepted"])
        self.assertEqual(res["feedback_count"], 1)

    def test_missing_receipt_returns_not_found(self) -> None:
        chk = self.svc.verify_agm_receipt("CLS-MISSING-000")
        self.assertFalse(chk.agm_valid)
        self.assertEqual(chk.agm_block_reason, "AGM_RECEIPT_NOT_FOUND")

    def test_receipt_digest_deterministic(self) -> None:
        s1 = self._issue_sample()
        s2 = self._issue_sample()
        self.assertEqual(s1.agm_edition_digest, s2.agm_edition_digest)
        self.assertEqual(s1.agm_receipt_id, s2.agm_receipt_id)


if __name__ == "__main__":
    unittest.main()
