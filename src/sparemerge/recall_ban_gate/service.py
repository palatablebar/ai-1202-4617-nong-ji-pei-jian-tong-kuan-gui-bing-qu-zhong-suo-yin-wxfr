import json
import sqlite3
from typing import Any, Dict, List, Optional, Sequence

from sparemerge.supplier_catalog.contracts import AgriSpareCatalogItem
from sparemerge.recall_ban_gate.contracts import (
    AgriSpareAccessGrant,
    AgriSpareRestrictionRule,
    AgriSpareVisibilitySnapshot,
)
from sparemerge.recall_ban_gate.defect_block import agm_evaluate_visibility


class AgriSpareRestrictionService:
    def __init__(self, agm_conn: sqlite3.Connection) -> None:
        self._agm_conn = agm_conn

    def current_agm_rest_gen(self) -> int:
        agm_row = self._agm_conn.execute(
            "SELECT agm_generation FROM agm_edition_ledger WHERE agm_domain_slot = ?",
            ("restriction",),
        ).fetchone()
        return int(agm_row[0]) if agm_row else 1

    def list_agm_restrictions(self) -> List[AgriSpareRestrictionRule]:
        agm_rows = self._agm_conn.execute(
            "SELECT spare_id, agm_block_reason, agm_win_start, agm_win_end, agm_is_blocked "
            "FROM agm_restriction_rules ORDER BY spare_id ASC, agm_win_start ASC"
        ).fetchall()
        return [
            AgriSpareRestrictionRule(
                spare_id=r[0],
                agm_block_reason=r[1],
                agm_win_start=r[2],
                agm_win_end=r[3],
                agm_is_blocked=bool(r[4]),
            )
            for r in agm_rows
        ]

    def set_agm_restriction(self, agm_payload: Dict[str, Any], agm_at: str) -> Dict[str, Any]:
        agm_tid = str(agm_payload.get("spare_id", agm_payload.get("item_id", ""))).strip()
        agm_rc = str(agm_payload.get("reason", agm_payload.get("reason_code", "AGM_MANUAL_HOLD"))).strip()
        agm_ws = str(agm_payload.get("win_start", "2026-01-01T00:00:00Z")).strip()
        agm_we = str(agm_payload.get("win_end", "2027-01-01T00:00:00Z")).strip()
        agm_sp = bool(agm_payload.get("suspended", True))
        if not agm_tid or agm_we <= agm_ws:
            raise ValueError("AGM_INVALID_RESTRICTION")
        with self._agm_conn:
            self._agm_conn.execute(
                "INSERT INTO agm_restriction_rules (spare_id, agm_block_reason, agm_win_start, agm_win_end, agm_is_blocked) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(spare_id, agm_win_start) DO UPDATE SET "
                "agm_block_reason=excluded.agm_block_reason, agm_win_end=excluded.agm_win_end, agm_is_blocked=excluded.agm_is_blocked",
                (agm_tid, agm_rc, agm_ws, agm_we, 1 if agm_sp else 0),
            )
            self._agm_conn.execute(
                "UPDATE agm_edition_ledger SET agm_generation = agm_generation + 1, agm_updated_at = ? WHERE agm_domain_slot = ?",
                (agm_at, "restriction"),
            )
        return {"spare_id": agm_tid, "suspended": agm_sp, "restriction_generation": self.current_agm_rest_gen()}

    def upsert_agm_grant(self, agm_payload: Dict[str, Any], agm_at: str) -> Dict[str, Any]:
        agm_uid = str(agm_payload.get("user_id", "")).strip()
        agm_ten = str(agm_payload.get("tenant", "")).strip()
        agm_rol = str(agm_payload.get("role", "")).strip()
        agm_ws = str(agm_payload.get("win_start", "2026-01-01T00:00:00Z")).strip()
        agm_we = str(agm_payload.get("win_end", "2027-01-01T00:00:00Z")).strip()
        agm_rev = bool(agm_payload.get("revoked", False))
        if not agm_uid or agm_we <= agm_ws:
            raise ValueError("AGM_INVALID_GRANT")
        agm_k = f"agm_grant:{agm_uid}"
        agm_doc = json.dumps(
            {"user_id": agm_uid, "tenant": agm_ten, "role": agm_rol, "win_start": agm_ws, "win_end": agm_we, "revoked": agm_rev},
            ensure_ascii=False,
        )
        with self._agm_conn:
            self._agm_conn.execute(
                "INSERT INTO agm_runtime_state (agm_state_key, agm_state_json, agm_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(agm_state_key) DO UPDATE SET agm_state_json=excluded.agm_state_json, agm_updated_at=excluded.agm_updated_at",
                (agm_k, agm_doc, agm_at),
            )
            self._agm_conn.execute(
                "UPDATE agm_edition_ledger SET agm_generation = agm_generation + 1, agm_updated_at = ? WHERE agm_domain_slot = ?",
                (agm_at, "restriction"),
            )
        return {"user_id": agm_uid, "revoked": agm_rev, "restriction_generation": self.current_agm_rest_gen()}

    def get_agm_grant(self, agm_uid: Optional[str]) -> Optional[AgriSpareAccessGrant]:
        if not agm_uid:
            return None
        agm_row = self._agm_conn.execute(
            "SELECT agm_state_json FROM agm_runtime_state WHERE agm_state_key = ?",
            (f"agm_grant:{agm_uid}",),
        ).fetchone()
        if agm_row is None:
            return None
        agm_d = json.loads(agm_row[0])
        return AgriSpareAccessGrant(
            agm_user_id=str(agm_d["user_id"]),
            agm_tenant=str(agm_d["tenant"]),
            agm_role=str(agm_d["role"]),
            agm_win_start=str(agm_d["win_start"]),
            agm_win_end=str(agm_d["win_end"]),
            agm_revoked=bool(agm_d["revoked"]),
        )

    def evaluate_agm_items(
        self,
        spare_parts: Sequence[AgriSpareCatalogItem],
        agm_at: str,
        agm_uid: Optional[str] = None,
    ) -> AgriSpareVisibilitySnapshot:
        agm_gr = self.get_agm_grant(agm_uid)
        agm_vids, agm_blk, agm_am, agm_mr = agm_evaluate_visibility(
            spare_parts, self.list_agm_restrictions(), agm_at, agm_grant=agm_gr
        )
        return AgriSpareVisibilitySnapshot(
            agm_rest_gen=self.current_agm_rest_gen(),
            agm_visible_ids=tuple(agm_vids),
            agm_blocked=tuple(agm_blk),
            agm_all_masked=agm_am,
            agm_mask_reason=agm_mr,
        )
