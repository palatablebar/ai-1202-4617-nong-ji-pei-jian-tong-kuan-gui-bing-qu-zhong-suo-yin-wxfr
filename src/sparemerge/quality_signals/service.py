import sqlite3
from typing import Any, Dict, List, Sequence

from sparemerge.supplier_catalog.contracts import AgriSpareCatalogItem
from sparemerge.quality_signals.contracts import AgriSpareSignalBundle, AgriSpareTelemetryPoint
from sparemerge.quality_signals.return_feed import (
    agm_compute_srm_guardrail,
    agm_convert_to_canonical_unit,
    agm_resolve_point_in_time_signals,
)


class AgriSpareTelemetryService:
    def __init__(self, agm_conn: sqlite3.Connection) -> None:
        self._agm_conn = agm_conn

    def current_agm_tel_gen(self) -> int:
        agm_row = self._agm_conn.execute(
            "SELECT agm_generation FROM agm_edition_ledger WHERE agm_domain_slot = ?",
            ("telemetry",),
        ).fetchone()
        return int(agm_row[0]) if agm_row else 1

    def active_agm_schema(self) -> str:
        agm_row = self._agm_conn.execute(
            "SELECT agm_state_json FROM agm_runtime_state WHERE agm_state_key = ?",
            ("agm_telemetry_schema",),
        ).fetchone()
        return str(agm_row[0]) if agm_row else "v2"

    def list_agm_points(self) -> List[AgriSpareTelemetryPoint]:
        agm_rows = self._agm_conn.execute(
            "SELECT spare_id, agm_obs_val, agm_obs_unit, agm_schema_ver, agm_sampled_at, agm_arrived_at, agm_exp_arm, agm_arm_impr, agm_arm_fail "
            "FROM agm_telemetry_feed ORDER BY agm_sampled_at ASC, agm_arrived_at ASC"
        ).fetchall()
        return [
            AgriSpareTelemetryPoint(
                spare_id=r[0],
                agm_obs_val=float(r[1]),
                agm_obs_unit=r[2],
                agm_schema_ver=r[3],
                agm_sampled_at=r[4],
                agm_arrived_at=r[5],
                agm_exp_arm=r[6],
                agm_arm_impr=int(r[7]),
                agm_arm_fail=int(r[8]),
            )
            for r in agm_rows
        ]

    def ingest_agm_point(self, agm_payload: Dict[str, Any], agm_at: str) -> Dict[str, Any]:
        agm_tid = str(agm_payload.get("spare_id", agm_payload.get("item_id", ""))).strip()
        agm_u = str(agm_payload.get("unit", "ppm")).strip()
        agm_sv = str(agm_payload.get("schema_ver", "v2")).strip()
        agm_sa = str(agm_payload.get("sampled_at", agm_at)).strip()
        agm_ia = str(agm_payload.get("ingested_at", agm_at)).strip()
        agm_rv = float(agm_payload.get("value", agm_payload.get("raw_value", 0.0)))
        agm_cv, agm_cu = agm_convert_to_canonical_unit(agm_rv, agm_u)
        agm_arm = str(agm_payload.get("arm", "")).strip()
        agm_exp = int(agm_payload.get("exposures", 0))
        agm_fl = int(agm_payload.get("failures", 0))
        if not agm_tid:
            raise ValueError("AGM_MISSING_TELEMETRY_ID")
        with self._agm_conn:
            self._agm_conn.execute(
                "INSERT INTO agm_telemetry_feed "
                "(spare_id, agm_obs_val, agm_obs_unit, agm_schema_ver, agm_sampled_at, agm_arrived_at, agm_exp_arm, agm_arm_impr, agm_arm_fail) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (agm_tid, agm_rv, agm_u, agm_sv, agm_sa, agm_ia, agm_arm, agm_exp, agm_fl),
            )
            self._agm_conn.execute(
                "INSERT INTO agm_runtime_state (agm_state_key, agm_state_json, agm_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(agm_state_key) DO UPDATE SET agm_state_json=excluded.agm_state_json, agm_updated_at=excluded.agm_updated_at",
                ("agm_telemetry_schema", agm_sv, agm_at),
            )
            self._agm_conn.execute(
                "UPDATE agm_edition_ledger SET agm_generation = agm_generation + 1, agm_updated_at = ? WHERE agm_domain_slot = ?",
                (agm_at, "telemetry"),
            )
        return {
            "spare_id": agm_tid,
            "canonical_value": agm_cv,
            "canonical_unit": agm_cu,
            "schema_ver": agm_sv,
            "telemetry_generation": self.current_agm_tel_gen(),
        }

    def resolve_agm_bundle(self, spare_parts: Sequence[AgriSpareCatalogItem], agm_at: str) -> AgriSpareSignalBundle:
        agm_readings = self.list_agm_points()
        agm_res = agm_resolve_point_in_time_signals(spare_parts, agm_readings, agm_at)
        agm_grd = agm_compute_srm_guardrail(agm_readings, agm_at)
        return AgriSpareSignalBundle(
            agm_tel_gen=self.current_agm_tel_gen(),
            agm_active_schema=self.active_agm_schema(),
            agm_signals=agm_res,
            agm_guardrail=agm_grd,
        )
