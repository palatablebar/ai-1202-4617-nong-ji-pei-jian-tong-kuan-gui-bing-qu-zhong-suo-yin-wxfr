from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class AgriSpareEditionVector:
    agm_lex_g: int
    agm_cat_g: int
    agm_res_g: int
    agm_tel_g: int

    def serialize_agm_editions(self) -> Dict[str, int]:
        return {
            "lexicon": self.agm_lex_g,
            "catalog": self.agm_cat_g,
            "restriction": self.agm_res_g,
            "telemetry": self.agm_tel_g,
        }


@dataclass(frozen=True)
class ClusterReceipt:
    agm_receipt_id: str
    agm_issued_at: str
    agm_query_text: str
    agm_outcome_code: str
    agm_editions: AgriSpareEditionVector
    agm_edition_digest: str
    agm_item_ids: Tuple[str, ...] = field(default_factory=tuple)
    agm_feedback_cnt: int = 0

    def serialize_agm_receipt(self) -> Dict[str, Any]:
        return {
            "receipt_id": self.agm_receipt_id,
            "issued_at": self.agm_issued_at,
            "query_text": self.agm_query_text,
            "outcome_code": self.agm_outcome_code,
            "editions": self.agm_editions.serialize_agm_editions(),
            "edition_digest": self.agm_edition_digest,
            "item_ids": list(self.agm_item_ids),
            "feedback_count": self.agm_feedback_cnt,
        }


@dataclass(frozen=True)
class AgriSpareReceiptCheck:
    agm_receipt_id: str
    agm_valid: bool
    agm_block_reason: str
    agm_mismatched: Tuple[str, ...] = field(default_factory=tuple)
    agm_bound_ed: Dict[str, int] = field(default_factory=dict)
    agm_live_ed: Dict[str, int] = field(default_factory=dict)

    def serialize_agm_check(self) -> Dict[str, Any]:
        return {
            "receipt_id": self.agm_receipt_id,
            "valid": self.agm_valid,
            "reason_code": self.agm_block_reason,
            "mismatched_slots": list(self.agm_mismatched),
            "bound_editions": dict(self.agm_bound_ed),
            "live_editions": dict(self.agm_live_ed),
        }
