import json
from typing import Any, Dict, List, Sequence, Tuple

from sparemerge.supplier_catalog.contracts import AgriSpareCatalogItem, AgriSpareRejectedRow

_AGM_EMPTY_SENTINELS = {"", "-", "n/a", "null", "none", "未知"}


def agm_validate_stage_rows(
    agm_raw_batch: Sequence[Dict[str, Any]],
) -> Tuple[List[AgriSpareCatalogItem], List[AgriSpareRejectedRow]]:
    agm_ok: List[AgriSpareCatalogItem] = []
    agm_bad: List[AgriSpareRejectedRow] = []
    agm_seen_keys = set()

    for agm_idx, agm_rec in enumerate(agm_raw_batch):
        if not isinstance(agm_rec, dict):
            agm_bad.append(AgriSpareRejectedRow(agm_idx, "", "AGM_MALFORMED_ROW", "spare row must be dict"))
            continue
        agm_iid = str(agm_rec.get("spare_id", agm_rec.get("item_id", ""))).strip()
        agm_ttl = str(agm_rec.get("title", agm_rec.get("spare_title", ""))).strip()
        agm_zn = str(agm_rec.get("machine_model", agm_rec.get("zone", ""))).strip()
        agm_cd = str(agm_rec.get("spec_code", agm_rec.get("code", ""))).strip()

        if agm_iid.lower() in _AGM_EMPTY_SENTINELS:
            agm_bad.append(AgriSpareRejectedRow(agm_idx, agm_iid, "AGM_MISSING_ID", "missing spare_id"))
            continue
        if agm_iid in agm_seen_keys:
            agm_bad.append(AgriSpareRejectedRow(agm_idx, agm_iid, "AGM_DUPLICATE_BATCH_ID", "duplicate spare_id"))
            continue
        if agm_ttl.lower() in _AGM_EMPTY_SENTINELS or agm_zn.lower() in _AGM_EMPTY_SENTINELS or agm_cd.lower() in _AGM_EMPTY_SENTINELS:
            agm_bad.append(AgriSpareRejectedRow(agm_idx, agm_iid, "AGM_MISSING_REQUIRED_FIELD", "spare title/zone/code missing"))
            continue

        agm_rtags = agm_rec.get("tags", [])
        if not isinstance(agm_rtags, list) or not [t for t in agm_rtags if str(t).strip()]:
            agm_bad.append(AgriSpareRejectedRow(agm_idx, agm_iid, "AGM_EMPTY_TAGS", "spare tags empty"))
            continue
        agm_tags = tuple(str(t).strip() for t in agm_rtags if str(t).strip())

        try:
            agm_mv = float(agm_rec.get("defect_ppm", agm_rec.get("base_metric", -1.0)))
            agm_sv = float(agm_rec.get("agm_base_score", agm_rec.get("base_score", -1.0)))
            agm_ep = max(1, int(agm_rec.get("exposure_pos", 1)))
        except (TypeError, ValueError):
            agm_bad.append(AgriSpareRejectedRow(agm_idx, agm_iid, "AGM_INVALID_NUMERIC", "invalid defect_ppm or score"))
            continue

        if agm_mv < 0.0:
            agm_bad.append(AgriSpareRejectedRow(agm_idx, agm_iid, "AGM_NEGATIVE_METRIC", f"defect_ppm {agm_mv} < 0"))
            continue
        if not (0.0 <= agm_sv <= 1.0):
            agm_bad.append(AgriSpareRejectedRow(agm_idx, agm_iid, "AGM_SCORE_OUT_OF_RANGE", f"agm_base_score {agm_sv} out of range"))
            continue

        agm_ws = str(agm_rec.get("window_start", "2026-01-01T00:00:00Z")).strip()
        agm_we = str(agm_rec.get("window_end", "2027-06-01T00:00:00Z")).strip()
        if agm_we <= agm_ws:
            agm_bad.append(AgriSpareRejectedRow(agm_idx, agm_iid, "AGM_INVALID_WINDOW", "agm_win_end <= agm_win_start"))
            continue

        agm_std_keys = {
            "spare_id", "item_id", "title", "spare_title", "machine_model", "zone",
            "spec_code", "code", "tags", "defect_ppm", "base_metric",
            "agm_base_score", "base_score", "exposure_pos", "is_new",
            "window_start", "window_end", "extra_meta",
        }
        agm_meta = dict(agm_rec.get("extra_meta", {})) if isinstance(agm_rec.get("extra_meta"), dict) else {}
        for agm_mk, agm_mv2 in agm_rec.items():
            if agm_mk not in agm_std_keys:
                agm_meta[agm_mk] = agm_mv2

        agm_seen_keys.add(agm_iid)
        agm_ok.append(
            AgriSpareCatalogItem(
                spare_id=agm_iid,
                spare_title=agm_ttl,
                machine_model=agm_zn,
                spare_code=agm_cd,
                agm_tags=agm_tags,
                defect_ppm=agm_mv,
                agm_base_score=agm_sv,
                spare_exp_pos=agm_ep,
                spare_is_new=bool(agm_rec.get("is_new", False)),
                agm_win_start=agm_ws,
                agm_win_end=agm_we,
                agm_meta=agm_meta,
            )
        )
    return agm_ok, agm_bad


def agm_serialize_catalog(spare_parts: Sequence[AgriSpareCatalogItem]) -> str:
    agm_ord = sorted(spare_parts, key=lambda x: x.spare_id)
    return json.dumps([it.serialize_agm_item() for it in agm_ord], ensure_ascii=False, sort_keys=True)


def agm_deserialize_catalog(agm_blob: str) -> List[AgriSpareCatalogItem]:
    agm_raw = json.loads(agm_blob)
    agm_out: List[AgriSpareCatalogItem] = []
    for agm_e in agm_raw:
        agm_out.append(
            AgriSpareCatalogItem(
                spare_id=str(agm_e["spare_id"]),
                spare_title=str(agm_e["title"]),
                machine_model=str(agm_e["machine_model"]),
                spare_code=str(agm_e["spec_code"]),
                agm_tags=tuple(agm_e["tags"]),
                defect_ppm=float(agm_e["defect_ppm"]),
                agm_base_score=float(agm_e["agm_base_score"]),
                spare_exp_pos=int(agm_e.get("exposure_pos", 1)),
                spare_is_new=bool(agm_e.get("is_new", False)),
                agm_win_start=str(agm_e["window_start"]),
                agm_win_end=str(agm_e["window_end"]),
                agm_meta=dict(agm_e.get("extra_meta", {})),
            )
        )
    return agm_out
