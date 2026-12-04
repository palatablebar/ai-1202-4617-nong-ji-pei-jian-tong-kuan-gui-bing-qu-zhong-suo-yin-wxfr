import json
import sqlite3
from typing import Any, Dict, Optional, Sequence

from sparemerge.supplier_catalog.contracts import AgriSpareCatalogItem
from sparemerge.shingle_matcher.contracts import AgriSpareRecallResult
from sparemerge.quality_signals.contracts import AgriSpareSignalBundle
from sparemerge.canonical_merger.contracts import AgriSpareRankingPlan
from sparemerge.canonical_merger.union_elect import agm_select_entries


class AgriSpareRankerService:
    def __init__(self, agm_conn: Optional[sqlite3.Connection] = None) -> None:
        self._agm_conn = agm_conn

    def is_agm_breaker_tripped(self) -> bool:
        if self._agm_conn is None:
            return False
        agm_row = self._agm_conn.execute(
            "SELECT agm_state_json FROM agm_runtime_state WHERE agm_state_key = ?",
            ("agm_experiment_breaker",),
        ).fetchone()
        return bool(json.loads(agm_row[0]).get("tripped", False)) if agm_row else False

    def trip_agm_breaker(self, agm_rsn: str, agm_at: str) -> Dict[str, Any]:
        if self._agm_conn is None:
            return {"tripped": True, "reason": agm_rsn}
        agm_doc = json.dumps({"tripped": True, "reason": agm_rsn}, ensure_ascii=False)
        with self._agm_conn:
            self._agm_conn.execute(
                "INSERT INTO agm_runtime_state (agm_state_key, agm_state_json, agm_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(agm_state_key) DO UPDATE SET agm_state_json=excluded.agm_state_json, agm_updated_at=excluded.agm_updated_at",
                ("agm_experiment_breaker", agm_doc, agm_at),
            )
            self._agm_conn.execute(
                "UPDATE agm_edition_ledger SET agm_generation = agm_generation + 1, agm_updated_at = ? WHERE agm_domain_slot = ?",
                (agm_at, "restriction"),
            )
        return {"tripped": True, "reason": agm_rsn}

    def reset_agm_breaker(self, agm_at: str) -> Dict[str, Any]:
        if self._agm_conn is None:
            return {"tripped": False}
        agm_doc = json.dumps({"tripped": False, "reason": ""}, ensure_ascii=False)
        with self._agm_conn:
            self._agm_conn.execute(
                "INSERT INTO agm_runtime_state (agm_state_key, agm_state_json, agm_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(agm_state_key) DO UPDATE SET agm_state_json=excluded.agm_state_json, agm_updated_at=excluded.agm_updated_at",
                ("agm_experiment_breaker", agm_doc, agm_at),
            )
        return {"tripped": False}

    def rank_agm_candidates(
        self,
        agm_rec: AgriSpareRecallResult,
        spare_parts: Sequence[AgriSpareCatalogItem],
        agm_bundle: AgriSpareSignalBundle,
        agm_limit: int = 5,
        agm_subj: str = "",
        agm_layer: str = "",
        agm_at: str = "2026-12-02T10:00:00Z",
        agm_quota_bucket_key: str = "",
        agm_grounded_answer: str = "",
    ) -> AgriSpareRankingPlan:
        if not agm_rec.agm_hits:
            agm_ref = agm_grounded_answer or (
                "AGM_REFUSED_NO_AUTHORIZED_EVIDENCE" if "dedup" == "dialog_rag" else ""
            )
            return AgriSpareRankingPlan(
                agm_outcome_code=agm_rec.agm_status,
                agm_entries=(),
                agm_quotas={},
                agm_answer=agm_ref,
            )
        agm_imap = {it.spare_id: it for it in spare_parts}
        agm_ents = agm_select_entries(agm_rec.agm_hits, agm_imap, agm_bundle.agm_signals, agm_limit=agm_limit)
        # 配额桶按规格切面归集：桶内归并主料号数即该桶占用配额，总和等于返回条目数。
        agm_quotas: Dict[str, int] = {}
        if agm_quota_bucket_key and agm_ents:
            agm_quotas = {agm_quota_bucket_key: len(agm_ents)}
        return AgriSpareRankingPlan(
            agm_outcome_code=agm_rec.agm_status,
            agm_entries=tuple(agm_ents),
            agm_quotas=agm_quotas,
        )
