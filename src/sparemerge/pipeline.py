"""农机配件同款归并去重索引主业务编排管道：串联 7 个独立子包并维护四维版本同步。"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from sparemerge.db_store import SupplyDedupLedger
from sparemerge.part_tokenizer.service import AgriSpareLexiconService
from sparemerge.supplier_catalog.service import AgriSpareCatalogConflictError, AgriSpareCatalogService
from sparemerge.recall_ban_gate.service import AgriSpareRestrictionService
from sparemerge.shingle_matcher.service import AgriSpareRecallService
from sparemerge.shingle_matcher.contracts import AgriSpareRecallResult
from sparemerge.quality_signals.service import AgriSpareTelemetryService
from sparemerge.canonical_merger.service import AgriSpareRankerService
from sparemerge.merge_audit.service import AgriSpareAuditService, AgriSpareStaleReceiptError
from sparemerge.dialog_context import AgriSpareDialogGate, agm_plan_dialog_gate, agm_quota_bucket_key


class SpareMergePipeline:
    """负责农机配件同款归并去重索引的在线检索、暂存发布、回滚、禁售更新与回执核验。"""

    def __init__(self, store: SupplyDedupLedger) -> None:
        self.agm_store = store
        self.agm_lock = threading.RLock()
        conn = store.connection
        self.agm_lexicon = AgriSpareLexiconService(conn)
        self.agm_catalog = AgriSpareCatalogService(conn)
        self.agm_restriction = AgriSpareRestrictionService(conn)
        self.agm_recall = AgriSpareRecallService()
        self.agm_telemetry = AgriSpareTelemetryService(conn)
        self.agm_ranker = AgriSpareRankerService(conn)
        self.agm_audit = AgriSpareAuditService(conn)

    def read_agm_status(self) -> Dict[str, Any]:
        """汇总数据库模式、表记录数、四维世代与熔断状态。"""
        with self.agm_lock:
            editions = self.agm_audit.read_agm_editions()
            return {
                "service": "sparemerge",
                "title": "农机配件同款归并去重索引",
                "mode": "dedup",
                "db_path": str(self.agm_store.agm_db_path),
                "journal_mode": self.agm_store.read_agm_journal_mode(),
                "editions": editions.serialize_agm_editions(),
                "active_schema": self.agm_telemetry.active_agm_schema(),
                "breaker_tripped": self.agm_ranker.is_agm_breaker_tripped(),
                "counts": self.agm_store.fetch_agm_counts(),
            }

    def execute_agm_query(
        self,
        query_text: str,
        at: str = "2026-12-02T10:00:00Z",
        zone: str = "",
        limit: int = 5,
        user_id: Optional[str] = None,
        subject_id: str = "",
        layer: str = "",
        history: Optional[Sequence[str]] = None,
        export_receipt_path: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """执行从词典解析、禁售过滤、多轮规格闸门、双路召回、双时点遥测到重排与回执签发的完整链路。"""
        with self.agm_lock:
            parsed = self.agm_lexicon.parse_agm_request(
                query_text,
                at,
                history,
            )
            items = self.agm_catalog.list_agm_items()
            cat_gen = self.agm_catalog.current_agm_cat_gen()
            visibility = self.agm_restriction.evaluate_agm_items(
                items,
                at,
                user_id,
            )
            # 多轮追问规格闸门：继承/覆盖尺寸与描述词，落盘到可见目录；
            # 沿用尺寸仅剩停售件时判定配额留空，且不跨尺寸回填。
            dialog_resolution = parsed.agm_dialog
            if dialog_resolution is not None:
                dialog_gate = agm_plan_dialog_gate(dialog_resolution, items, visibility)
            else:
                dialog_gate = AgriSpareDialogGate()
            if dialog_gate.agm_unavailable:
                recall_res = AgriSpareRecallResult(
                    agm_status=dialog_gate.agm_reason_code,
                    agm_tier_used=0,
                    agm_trace=dialog_gate.agm_trace,
                    agm_hits=(),
                )
            else:
                recall_res = self.agm_recall.retrieve_agm_candidates(
                    parsed,
                    items,
                    visibility,
                    zone,
                    agm_gate_ids=dialog_gate.agm_allowed_ids,
                )
            bundle = self.agm_telemetry.resolve_agm_bundle(items, at)
            quota_bucket_key = (
                agm_quota_bucket_key(dialog_gate.agm_applied_facets)
                if dialog_gate.agm_gate_plan in ("merged", "current_only")
                else ""
            )
            plan = self.agm_ranker.rank_agm_candidates(
                recall_res,
                items,
                bundle,
                limit,
                subject_id,
                layer,
                at,
                agm_quota_bucket_key=quota_bucket_key,
                agm_grounded_answer=dialog_gate.agm_grounded_answer,
            )
            slip = self.agm_audit.issue_agm_receipt(
                parsed,
                visibility,
                plan,
                cat_gen,
                bundle.agm_tel_gen,
                at,
                export_receipt_path,
            )
            plan_data = plan.serialize_agm_plan()
            dialog_resolution_data = (
                dialog_resolution.serialize_agm_dialog()
                if dialog_resolution is not None
                else None
            )
            dialog_gate_data = dialog_gate.serialize_agm_gate()
            dialog_gate_data["quota_summary"] = {
                "requested_limit": int(limit),
                "allocated_canonical_clusters": len(plan_data["canonical_spares"]),
                "empty_slots": max(0, int(limit) - len(plan_data["canonical_spares"])),
                "quota_left_empty": bool(dialog_gate.agm_unavailable),
                "effective_dimension": dialog_gate.agm_dimension,
            }
            return {
                "service": "sparemerge",
                "evaluated_at": at,
                "outcome_code": plan_data["outcome_code"],
                "canonical_spares": plan_data["canonical_spares"],
                "quota_allocation": plan_data["quota_allocation"],
                "experiment_arm": plan_data["experiment_arm"],
                "breaker_tripped": plan_data["breaker_tripped"],
                "breaker_reason": plan_data["breaker_reason"],
                "grounded_answer": plan_data["grounded_answer"],
                "context_carryover": list(parsed.agm_carryover),
                "dialog_context": (
                    {**dialog_resolution_data, "gate": dialog_gate_data}
                    if dialog_resolution_data is not None
                    else {"gate": dialog_gate_data}
                ),
                "dialog": {
                    "resolution": dialog_resolution_data,
                    "gate": dialog_gate_data,
                },
                "query_analysis": parsed.serialize_agm_query(),
                "visibility": visibility.serialize_agm_visibility(),
                "recall": recall_res.serialize_agm_recall(),
                "telemetry": bundle.serialize_agm_bundle(),
                "receipt": slip.serialize_agm_receipt(),
            }

    def upsert_agm_lexicon_rule(self, payload: Dict[str, Any], at: str) -> Dict[str, Any]:
        with self.agm_lock:
            return self.agm_lexicon.upsert_agm_rule(payload, at)

    def list_agm_lexicon_rules(self) -> List[Dict[str, Any]]:
        with self.agm_lock:
            return [r.serialize_agm_rule() for r in self.agm_lexicon.list_agm_rules()]

    def stage_agm_catalog_batch(
        self,
        batch_id: str,
        rows: Sequence[Dict[str, Any]],
        at: str,
    ) -> Dict[str, Any]:
        with self.agm_lock:
            summary = self.agm_catalog.stage_agm_batch(batch_id, rows, at)
            return summary.serialize_agm_stage()

    def publish_agm_catalog_batch(
        self,
        batch_id: str,
        expected_generation: int,
        at: str,
    ) -> Dict[str, Any]:
        with self.agm_lock:
            edition = self.agm_catalog.publish_agm_batch(batch_id, expected_generation, at)
            return edition.serialize_agm_edition()

    def restore_agm_catalog_generation(
        self,
        target_generation: int,
        expected_generation: int,
        at: str,
    ) -> Dict[str, Any]:
        with self.agm_lock:
            edition = self.agm_catalog.restore_agm_generation(target_generation, expected_generation, at)
            return edition.serialize_agm_edition()

    def list_agm_catalog_items(self) -> List[Dict[str, Any]]:
        with self.agm_lock:
            return [it.serialize_agm_item() for it in self.agm_catalog.list_agm_items()]

    def set_agm_restriction(self, payload: Dict[str, Any], at: str) -> Dict[str, Any]:
        with self.agm_lock:
            return self.agm_restriction.set_agm_restriction(payload, at)

    def upsert_agm_grant(self, payload: Dict[str, Any], at: str) -> Dict[str, Any]:
        with self.agm_lock:
            return self.agm_restriction.upsert_agm_grant(payload, at)

    def ingest_agm_telemetry(self, payload: Dict[str, Any], at: str) -> Dict[str, Any]:
        with self.agm_lock:
            return self.agm_telemetry.ingest_agm_point(payload, at)

    def trip_agm_breaker(self, reason: str, at: str) -> Dict[str, Any]:
        with self.agm_lock:
            return self.agm_ranker.trip_agm_breaker(reason, at)

    def reset_agm_breaker(self, at: str) -> Dict[str, Any]:
        with self.agm_lock:
            return self.agm_ranker.reset_agm_breaker(at)

    def verify_agm_receipt(self, receipt_id: str) -> Dict[str, Any]:
        with self.agm_lock:
            chk = self.agm_audit.verify_agm_receipt(receipt_id)
            return chk.serialize_agm_check()

    def submit_agm_feedback(self, receipt_id: str, note: str, at: str) -> Dict[str, Any]:
        with self.agm_lock:
            return self.agm_audit.submit_agm_feedback(receipt_id, note, at)


AgriSparePipelineConflictError = AgriSpareCatalogConflictError
AgriSparePipelineStaleReceiptError = AgriSpareStaleReceiptError
