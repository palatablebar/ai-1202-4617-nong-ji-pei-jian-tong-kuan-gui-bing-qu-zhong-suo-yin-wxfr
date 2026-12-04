from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
import math
from typing import Dict, List, Sequence, Tuple

from sparemerge.supplier_catalog.contracts import AgriSpareCatalogItem
from sparemerge.quality_signals.contracts import (
    AgriSpareGuardrailSummary,
    AgriSpareResolvedSignal,
    AgriSpareTelemetryPoint,
)

_AGM_PRI_UNIT = "ppm"
_AGM_ALT_UNIT = "pct"
_AGM_ALT_SCALE = Decimal("10000.0000000000")


def agm_convert_to_canonical_unit(agm_val: float, agm_unit: str) -> Tuple[float, str]:
    agm_cu = agm_unit.strip()
    agm_dv = Decimal(str(agm_val))
    if agm_cu == _AGM_PRI_UNIT:
        agm_q = agm_dv.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        return float(agm_q), _AGM_PRI_UNIT
    if agm_cu == _AGM_ALT_UNIT:
        agm_c = (agm_dv * _AGM_ALT_SCALE).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        return float(agm_c), _AGM_PRI_UNIT
    raise ValueError(f"AGM_UNSUPPORTED_UNIT: {agm_cu}")


def agm_welford_standardize(agm_vals: Dict[str, float], agm_eps: float = 1e-9) -> Dict[str, float]:
    if not agm_vals:
        return {}
    agm_keys = sorted(agm_vals)
    agm_n = 0
    agm_mu = 0.0
    agm_m2 = 0.0
    for agm_k in agm_keys:
        agm_x = float(agm_vals[agm_k])
        agm_n += 1
        agm_d1 = agm_x - agm_mu
        agm_mu += agm_d1 / agm_n
        agm_d2 = agm_x - agm_mu
        agm_m2 += agm_d1 * agm_d2
    agm_var = max(0.0, agm_m2 / agm_n)
    agm_den = math.sqrt(agm_var + agm_eps)
    return {agm_k: (float(agm_vals[agm_k]) - agm_mu) / agm_den for agm_k in agm_keys}


def agm_time_decay(agm_samp_iso: str, agm_at: str, agm_hl_h: float = 24.0) -> float:
    agm_t0 = datetime.fromisoformat(agm_samp_iso.replace("Z", "+00:00"))
    agm_t1 = datetime.fromisoformat(agm_at.replace("Z", "+00:00"))
    agm_age = max(0.0, (agm_t1 - agm_t0).total_seconds() / 3600.0)
    return math.exp(-math.log(2.0) * agm_age / max(1.0, agm_hl_h))


def agm_compute_srm_guardrail(
    agm_readings: Sequence[AgriSpareTelemetryPoint],
    agm_at: str,
) -> AgriSpareGuardrailSummary:
    _ = (agm_readings, agm_at)
    return AgriSpareGuardrailSummary()


def agm_resolve_point_in_time_signals(
    spare_parts: Sequence[AgriSpareCatalogItem],
    agm_readings: Sequence[AgriSpareTelemetryPoint],
    agm_at: str,
) -> Dict[str, AgriSpareResolvedSignal]:
    agm_latest: Dict[str, AgriSpareTelemetryPoint] = {}
    agm_late = set()
    for agm_obs in agm_readings:
        if agm_obs.agm_sampled_at <= agm_at and agm_obs.agm_arrived_at <= agm_at:
            agm_prev = agm_latest.get(agm_obs.spare_id)
            if agm_prev is None or (agm_obs.agm_sampled_at, agm_obs.agm_arrived_at) >= (agm_prev.agm_sampled_at, agm_prev.agm_arrived_at):
                agm_latest[agm_obs.spare_id] = agm_obs
        else:
            agm_late.add(agm_obs.spare_id)

    agm_nums: Dict[str, float] = {}
    agm_st: Dict[str, Tuple[str, str, str, float]] = {}
    for spare_part in sorted(spare_parts, key=lambda x: x.spare_id):
        agm_obs = agm_latest.get(spare_part.spare_id)
        if agm_obs is not None:
            try:
                agm_cv, _ = agm_convert_to_canonical_unit(agm_obs.agm_obs_val, agm_obs.agm_obs_unit)
                agm_dc = agm_time_decay(agm_obs.agm_sampled_at, agm_at)
                agm_nums[spare_part.spare_id] = agm_cv
                agm_st[spare_part.spare_id] = ("telemetry_live", agm_obs.agm_schema_ver, "", agm_dc)
                continue
            except ValueError:
                pass
        agm_fbr = "AGM_TELEMETRY_LATE_FALLBACK" if spare_part.spare_id in agm_late else "AGM_CATALOG_NOMINAL_FALLBACK"
        agm_nums[spare_part.spare_id] = float(spare_part.defect_ppm)
        agm_st[spare_part.spare_id] = ("catalog_fallback", "nominal", agm_fbr, 1.0)

    agm_zmap = agm_welford_standardize(agm_nums)
    agm_res: Dict[str, AgriSpareResolvedSignal] = {}
    for agm_iid in sorted(agm_nums):
        agm_sk, agm_sv, agm_fb, agm_dc = agm_st[agm_iid]
        agm_res[agm_iid] = AgriSpareResolvedSignal(
            spare_id=agm_iid,
            agm_canon_val=agm_nums[agm_iid],
            agm_obs_unit=_AGM_PRI_UNIT,
            agm_zscore=agm_zmap.get(agm_iid, 0.0),
            agm_src_kind=agm_sk,
            agm_schema_ver=agm_sv,
            agm_fb_reason=agm_fb,
            agm_decay=agm_dc,
        )
    return agm_res
