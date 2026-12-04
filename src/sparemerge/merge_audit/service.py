import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, Optional

from sparemerge.part_tokenizer.contracts import AgriSpareParsedQuery
from sparemerge.recall_ban_gate.contracts import AgriSpareVisibilitySnapshot
from sparemerge.canonical_merger.contracts import AgriSpareRankingPlan
from sparemerge.merge_audit.contracts import AgriSpareEditionVector, AgriSpareReceiptCheck, ClusterReceipt
from sparemerge.merge_audit.cluster_proof import (
    agm_atomic_write_json,
    agm_build_receipt_id,
    agm_compare_editions,
    agm_compute_edition_digest,
)


class AgriSpareStaleReceiptError(RuntimeError):
    def __init__(self, agm_chk: AgriSpareReceiptCheck) -> None:
        super().__init__(agm_chk.agm_block_reason)
        self.agm_check = agm_chk


class AgriSpareAuditService:
    def __init__(self, agm_conn: sqlite3.Connection) -> None:
        self._agm_conn = agm_conn

    def read_agm_editions(self) -> AgriSpareEditionVector:
        agm_rows = self._agm_conn.execute("SELECT agm_domain_slot, agm_generation FROM agm_edition_ledger").fetchall()
        agm_vals = {str(sl): int(gn) for sl, gn in agm_rows}
        return AgriSpareEditionVector(
            agm_lex_g=agm_vals.get("lexicon", 1),
            agm_cat_g=agm_vals.get("catalog", 1),
            agm_res_g=agm_vals.get("restriction", 1),
            agm_tel_g=agm_vals.get("telemetry", 1),
        )

    def issue_agm_receipt(
        self,
        agm_parsed: AgriSpareParsedQuery,
        agm_vis: AgriSpareVisibilitySnapshot,
        agm_plan: AgriSpareRankingPlan,
        agm_cat_gen: int,
        agm_tel_gen: int,
        agm_at: str,
        agm_export: Optional[Path] = None,
    ) -> ClusterReceipt:
        agm_editions = AgriSpareEditionVector(
            agm_lex_g=agm_parsed.agm_lex_gen,
            agm_cat_g=agm_cat_gen,
            agm_res_g=agm_vis.agm_rest_gen,
            agm_tel_g=agm_tel_gen,
        )
        agm_iids = tuple(e.spare_id for e in agm_plan.agm_entries)
        agm_dig = agm_compute_edition_digest(agm_editions, agm_iids, agm_plan.agm_outcome_code)
        agm_rid = agm_build_receipt_id(agm_at, agm_parsed.spare_query, agm_dig)
        with self._agm_conn:
            self._agm_conn.execute(
                "INSERT OR REPLACE INTO agm_issued_receipts "
                "(agm_receipt_id, agm_issued_at, agm_query_text, agm_outcome_code, agm_editions_json, agm_edition_digest, agm_result_ids_json, agm_feedback_cnt) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, COALESCE((SELECT agm_feedback_cnt FROM agm_issued_receipts WHERE agm_receipt_id = ?), 0))",
                (
                    agm_rid,
                    agm_at,
                    agm_parsed.spare_query,
                    agm_plan.agm_outcome_code,
                    json.dumps(agm_editions.serialize_agm_editions(), sort_keys=True),
                    agm_dig,
                    json.dumps(list(agm_iids), ensure_ascii=False),
                    agm_rid,
                ),
            )
        agm_slip = ClusterReceipt(
            agm_receipt_id=agm_rid,
            agm_issued_at=agm_at,
            agm_query_text=agm_parsed.spare_query,
            agm_outcome_code=agm_plan.agm_outcome_code,
            agm_editions=agm_editions,
            agm_edition_digest=agm_dig,
            agm_item_ids=agm_iids,
            agm_feedback_cnt=0,
        )
        if agm_export is not None:
            agm_atomic_write_json(agm_export, agm_slip.serialize_agm_receipt())
        return agm_slip

    def load_agm_receipt(self, agm_receipt_id: str) -> Optional[ClusterReceipt]:
        agm_row = self._agm_conn.execute(
            "SELECT agm_receipt_id, agm_issued_at, agm_query_text, agm_outcome_code, agm_editions_json, agm_edition_digest, agm_result_ids_json, agm_feedback_cnt "
            "FROM agm_issued_receipts WHERE agm_receipt_id = ?",
            (agm_receipt_id,),
        ).fetchone()
        if agm_row is None:
            return None
        agm_ed = json.loads(agm_row[4])
        return ClusterReceipt(
            agm_receipt_id=agm_row[0],
            agm_issued_at=agm_row[1],
            agm_query_text=agm_row[2],
            agm_outcome_code=agm_row[3],
            agm_editions=AgriSpareEditionVector(
                agm_lex_g=int(agm_ed["lexicon"]),
                agm_cat_g=int(agm_ed["catalog"]),
                agm_res_g=int(agm_ed["restriction"]),
                agm_tel_g=int(agm_ed["telemetry"]),
            ),
            agm_edition_digest=agm_row[5],
            agm_item_ids=tuple(json.loads(agm_row[6])),
            agm_feedback_cnt=int(agm_row[7]),
        )

    def verify_agm_receipt(self, agm_receipt_id: str) -> AgriSpareReceiptCheck:
        agm_slip = self.load_agm_receipt(agm_receipt_id)
        if agm_slip is None:
            return AgriSpareReceiptCheck(agm_receipt_id=agm_receipt_id, agm_valid=False, agm_block_reason="AGM_RECEIPT_NOT_FOUND")
        agm_live = self.read_agm_editions()
        return agm_compare_editions(agm_receipt_id, agm_slip.agm_editions, agm_live)

    def submit_agm_feedback(self, agm_receipt_id: str, agm_note: str, agm_at: str) -> Dict[str, Any]:
        agm_chk = self.verify_agm_receipt(agm_receipt_id)
        if not agm_chk.agm_valid:
            raise AgriSpareStaleReceiptError(agm_chk)
        with self._agm_conn:
            self._agm_conn.execute(
                "UPDATE agm_issued_receipts SET agm_feedback_cnt = agm_feedback_cnt + 1 WHERE agm_receipt_id = ?",
                (agm_receipt_id,),
            )
            self._agm_conn.execute(
                "INSERT INTO agm_runtime_state (agm_state_key, agm_state_json, agm_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(agm_state_key) DO UPDATE SET agm_state_json=excluded.agm_state_json, agm_updated_at=excluded.agm_updated_at",
                (f"agm_fb:{agm_receipt_id}", json.dumps({"note": agm_note, "at": agm_at}, ensure_ascii=False), agm_at),
            )
        agm_upd = self.load_agm_receipt(agm_receipt_id)
        return {
            "receipt_id": agm_receipt_id,
            "accepted": True,
            "feedback_count": agm_upd.agm_feedback_cnt if agm_upd else 1,
            "live_editions": agm_chk.agm_live_ed,
        }
