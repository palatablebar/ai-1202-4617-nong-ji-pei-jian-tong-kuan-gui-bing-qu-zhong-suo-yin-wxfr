from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class AgriSpareCatalogItem:
    spare_id: str
    spare_title: str
    machine_model: str
    spare_code: str
    agm_tags: Tuple[str, ...]
    defect_ppm: float
    agm_base_score: float
    spare_exp_pos: int
    spare_is_new: bool
    agm_win_start: str
    agm_win_end: str
    agm_meta: Dict[str, Any] = field(default_factory=dict)

    def serialize_agm_item(self) -> Dict[str, Any]:
        return {
            "spare_id": self.spare_id,
            "title": self.spare_title,
            "machine_model": self.machine_model,
            "spec_code": self.spare_code,
            "tags": list(self.agm_tags),
            "defect_ppm": self.defect_ppm,
            "agm_base_score": self.agm_base_score,
            "exposure_pos": self.spare_exp_pos,
            "is_new": self.spare_is_new,
            "window_start": self.agm_win_start,
            "window_end": self.agm_win_end,
            "extra_meta": dict(self.agm_meta),
        }


@dataclass(frozen=True)
class AgriSpareRejectedRow:
    agm_row_idx: int
    agm_cand_id: str
    agm_block_reason: str
    agm_detail: str

    def serialize_agm_rejected(self) -> Dict[str, Any]:
        return {
            "row_index": self.agm_row_idx,
            "candidate_id": self.agm_cand_id,
            "reason_code": self.agm_block_reason,
            "detail": self.agm_detail,
        }


@dataclass(frozen=True)
class AgriSpareStageSummary:
    agm_batch_id: str
    agm_accepted_n: int
    agm_rejected_rows: Tuple[AgriSpareRejectedRow, ...]

    def serialize_agm_stage(self) -> Dict[str, Any]:
        return {
            "batch_id": self.agm_batch_id,
            "accepted_count": self.agm_accepted_n,
            "rejected": [r.serialize_agm_rejected() for r in self.agm_rejected_rows],
        }


@dataclass(frozen=True)
class AgriSpareEditionRecord:
    agm_generation: int
    agm_item_n: int
    agm_source_action: str
    agm_pub_at: str

    def serialize_agm_edition(self) -> Dict[str, Any]:
        return {
            "generation": self.agm_generation,
            "item_count": self.agm_item_n,
            "source_action": self.agm_source_action,
            "published_at": self.agm_pub_at,
        }
