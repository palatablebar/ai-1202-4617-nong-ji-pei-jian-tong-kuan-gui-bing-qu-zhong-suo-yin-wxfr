import json
import sqlite3
from typing import Any, Dict, List, Sequence

from sparemerge.supplier_catalog.contracts import AgriSpareCatalogItem, AgriSpareEditionRecord, AgriSpareStageSummary
from sparemerge.supplier_catalog.feed_staging import (
    agm_deserialize_catalog,
    agm_serialize_catalog,
    agm_validate_stage_rows,
)


class AgriSpareCatalogConflictError(RuntimeError):
    pass


class AgriSpareCatalogService:
    def __init__(self, agm_conn: sqlite3.Connection) -> None:
        self._agm_conn = agm_conn

    def current_agm_cat_gen(self) -> int:
        agm_row = self._agm_conn.execute(
            "SELECT agm_generation FROM agm_edition_ledger WHERE agm_domain_slot = ?",
            ("catalog",),
        ).fetchone()
        return int(agm_row[0]) if agm_row else 1

    def list_agm_items(self) -> List[AgriSpareCatalogItem]:
        agm_rows = self._agm_conn.execute(
            "SELECT spare_id, spare_title, machine_model, spare_code, spare_tags_json, defect_ppm, "
            "agm_base_score, spare_exp_pos, spare_is_new, agm_win_start, agm_win_end, spare_meta_json "
            "FROM agm_active_spares ORDER BY spare_id ASC"
        ).fetchall()
        return [
            AgriSpareCatalogItem(
                spare_id=r[0],
                spare_title=r[1],
                machine_model=r[2],
                spare_code=r[3],
                agm_tags=tuple(json.loads(r[4])),
                defect_ppm=float(r[5]),
                agm_base_score=float(r[6]),
                spare_exp_pos=int(r[7]),
                spare_is_new=bool(r[8]),
                agm_win_start=r[9],
                agm_win_end=r[10],
                agm_meta=json.loads(r[11]),
            )
            for r in agm_rows
        ]

    def stage_agm_batch(self, agm_batch_id: str, agm_rows: Sequence[Dict[str, Any]], agm_at: str) -> AgriSpareStageSummary:
        agm_bid = agm_batch_id.strip()
        if not agm_bid:
            raise ValueError("AGM_EMPTY_BATCH_ID")
        agm_ok, agm_bad = agm_validate_stage_rows(agm_rows)
        with self._agm_conn:
            self._agm_conn.execute("DELETE FROM agm_staged_spares WHERE agm_batch_id = ?", (agm_bid,))
            for spare_part in agm_ok:
                self._agm_conn.execute(
                    "INSERT INTO agm_staged_spares (agm_batch_id, spare_id, agm_snapshot_json, agm_updated_at) "
                    "VALUES (?, ?, ?, ?)",
                    (agm_bid, spare_part.spare_id, json.dumps(spare_part.serialize_agm_item(), ensure_ascii=False), agm_at),
                )
        return AgriSpareStageSummary(agm_batch_id=agm_bid, agm_accepted_n=len(agm_ok), agm_rejected_rows=tuple(agm_bad))

    def _save_agm_snapshot(self, agm_gen: int, agm_act: str, agm_at: str) -> AgriSpareEditionRecord:
        agm_cur = self.list_agm_items()
        agm_blob = agm_serialize_catalog(agm_cur)
        self._agm_conn.execute(
            "INSERT OR REPLACE INTO agm_catalog_snapshots (agm_generation, agm_source_action, agm_updated_at, agm_snapshot_json) "
            "VALUES (?, ?, ?, ?)",
            (agm_gen, agm_act, agm_at, agm_blob),
        )
        return AgriSpareEditionRecord(agm_generation=agm_gen, agm_item_n=len(agm_cur), agm_source_action=agm_act, agm_pub_at=agm_at)

    def _upsert_agm_row(self, spare_part: AgriSpareCatalogItem) -> None:
        self._agm_conn.execute(
            "INSERT INTO agm_active_spares "
            "(spare_id, spare_title, machine_model, spare_code, spare_tags_json, defect_ppm, "
            "agm_base_score, spare_exp_pos, spare_is_new, agm_win_start, agm_win_end, spare_meta_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(spare_id) DO UPDATE SET "
            "spare_title=excluded.spare_title, machine_model=excluded.machine_model, spare_code=excluded.spare_code, "
            "spare_tags_json=excluded.spare_tags_json, defect_ppm=excluded.defect_ppm, "
            "agm_base_score=excluded.agm_base_score, spare_exp_pos=excluded.spare_exp_pos, "
            "spare_is_new=excluded.spare_is_new, agm_win_start=excluded.agm_win_start, "
            "agm_win_end=excluded.agm_win_end, spare_meta_json=excluded.spare_meta_json",
            (
                spare_part.spare_id,
                spare_part.spare_title,
                spare_part.machine_model,
                spare_part.spare_code,
                json.dumps(list(spare_part.agm_tags), ensure_ascii=False),
                spare_part.defect_ppm,
                spare_part.agm_base_score,
                spare_part.spare_exp_pos,
                1 if spare_part.spare_is_new else 0,
                spare_part.agm_win_start,
                spare_part.agm_win_end,
                json.dumps(spare_part.agm_meta, ensure_ascii=False),
            ),
        )

    def publish_agm_batch(self, agm_batch_id: str, agm_exp_gen: int, agm_at: str) -> AgriSpareEditionRecord:
        agm_live = self.current_agm_cat_gen()
        if int(agm_exp_gen) != agm_live:
            raise AgriSpareCatalogConflictError(f"AGM_STALE_GENERATION: expected={agm_exp_gen} live={agm_live}")
        agm_staged = self._agm_conn.execute(
            "SELECT agm_snapshot_json FROM agm_staged_spares WHERE agm_batch_id = ? ORDER BY spare_id ASC",
            (agm_batch_id,),
        ).fetchall()
        if not agm_staged:
            raise ValueError(f"AGM_EMPTY_STAGE_BATCH: {agm_batch_id}")
        with self._agm_conn:
            agm_has = self._agm_conn.execute("SELECT 1 FROM agm_catalog_snapshots WHERE agm_generation = ?", (agm_live,)).fetchone()
            if agm_has is None:
                self._save_agm_snapshot(agm_live, "baseline", agm_at)
            for (agm_pstr,) in agm_staged:
                spare_part = agm_deserialize_catalog("[" + agm_pstr + "]")[0]
                self._upsert_agm_row(spare_part)
            self._agm_conn.execute("DELETE FROM agm_staged_spares WHERE agm_batch_id = ?", (agm_batch_id,))
            agm_next = agm_live + 1
            self._agm_conn.execute(
                "UPDATE agm_edition_ledger SET agm_generation = ?, agm_updated_at = ? WHERE agm_domain_slot = ?",
                (agm_next, agm_at, "catalog"),
            )
            return self._save_agm_snapshot(agm_next, f"publish:{agm_batch_id}", agm_at)

    def restore_agm_generation(self, agm_target_gen: int, agm_exp_gen: int, agm_at: str) -> AgriSpareEditionRecord:
        agm_live = self.current_agm_cat_gen()
        if int(agm_exp_gen) != agm_live:
            raise AgriSpareCatalogConflictError(f"AGM_STALE_GENERATION: expected={agm_exp_gen} live={agm_live}")
        agm_snap = self._agm_conn.execute(
            "SELECT agm_snapshot_json FROM agm_catalog_snapshots WHERE agm_generation = ?",
            (int(agm_target_gen),),
        ).fetchone()
        if agm_snap is None:
            raise ValueError(f"AGM_UNKNOWN_SNAPSHOT: {agm_target_gen}")
        spare_parts = agm_deserialize_catalog(agm_snap[0])
        with self._agm_conn:
            self._agm_conn.execute("DELETE FROM agm_active_spares")
            for spare_part in spare_parts:
                self._upsert_agm_row(spare_part)
            agm_next = agm_live + 1
            self._agm_conn.execute(
                "UPDATE agm_edition_ledger SET agm_generation = ?, agm_updated_at = ? WHERE agm_domain_slot = ?",
                (agm_next, agm_at, "catalog"),
            )
            return self._save_agm_snapshot(agm_next, f"restore:{agm_target_gen}", agm_at)
