import hashlib
import json
import os
from pathlib import Path
from typing import Dict, List, Sequence

from sparemerge.merge_audit.contracts import AgriSpareEditionVector, AgriSpareReceiptCheck


def agm_compute_edition_digest(agm_editions: AgriSpareEditionVector, agm_iids: Sequence[str], agm_outc: str) -> str:
    agm_body = json.dumps(
        {"editions": agm_editions.serialize_agm_editions(), "items": list(agm_iids), "outcome": agm_outc, "pkg": "sparemerge"},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(agm_body.encode("utf-8")).hexdigest()[:24]


def agm_build_receipt_id(agm_at: str, spare_query: str, agm_dig: str) -> str:
    agm_seed = f"{agm_at}|{spare_query}|{agm_dig}|CLS"
    return "CLS-" + hashlib.sha256(agm_seed.encode("utf-8")).hexdigest()[:12].upper()


def agm_compare_editions(
    agm_receipt_id: str,
    agm_bound: AgriSpareEditionVector,
    agm_live: AgriSpareEditionVector,
) -> AgriSpareReceiptCheck:
    agm_bm = agm_bound.serialize_agm_editions()
    agm_lm = agm_live.serialize_agm_editions()
    agm_diffs: List[str] = [sl for sl in ("lexicon", "catalog", "restriction", "telemetry") if agm_bm[sl] != agm_lm[sl]]
    if agm_diffs:
        return AgriSpareReceiptCheck(
            agm_receipt_id=agm_receipt_id,
            agm_valid=False,
            agm_block_reason="AGM_STALE_EDITION_MISMATCH",
            agm_mismatched=tuple(agm_diffs),
            agm_bound_ed=agm_bm,
            agm_live_ed=agm_lm,
        )
    return AgriSpareReceiptCheck(
        agm_receipt_id=agm_receipt_id,
        agm_valid=True,
        agm_block_reason="AGM_RECEIPT_VALID",
        agm_mismatched=(),
        agm_bound_ed=agm_bm,
        agm_live_ed=agm_lm,
    )


def agm_atomic_write_json(agm_dst: Path, agm_payload: Dict[str, object]) -> Path:
    agm_dst.parent.mkdir(parents=True, exist_ok=True)
    agm_tmp = agm_dst.with_suffix(agm_dst.suffix + ".tmp")
    agm_tmp.write_text(json.dumps(agm_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(agm_tmp, agm_dst)
    return agm_dst
