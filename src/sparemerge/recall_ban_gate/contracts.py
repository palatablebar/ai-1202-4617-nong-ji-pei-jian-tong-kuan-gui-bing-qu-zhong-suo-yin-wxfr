from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class AgriSpareRestrictionRule:
    spare_id: str
    agm_block_reason: str
    agm_win_start: str
    agm_win_end: str
    agm_is_blocked: bool

    def serialize_agm_restriction(self) -> Dict[str, Any]:
        return {
            "spare_id": self.spare_id,
            "reason_code": self.agm_block_reason,
            "win_start": self.agm_win_start,
            "win_end": self.agm_win_end,
            "suspended": self.agm_is_blocked,
        }


@dataclass(frozen=True)
class AgriSpareAccessGrant:
    agm_user_id: str
    agm_tenant: str
    agm_role: str
    agm_win_start: str
    agm_win_end: str
    agm_revoked: bool

    def serialize_agm_grant(self) -> Dict[str, Any]:
        return {
            "user_id": self.agm_user_id,
            "tenant": self.agm_tenant,
            "role": self.agm_role,
            "win_start": self.agm_win_start,
            "win_end": self.agm_win_end,
            "revoked": self.agm_revoked,
        }


@dataclass(frozen=True)
class AgriSpareGateDecision:
    spare_id: str
    agm_allowed: bool
    agm_block_reason: str

    def serialize_agm_decision(self) -> Dict[str, Any]:
        return {
            "spare_id": self.spare_id,
            "allowed": self.agm_allowed,
            "reason_code": self.agm_block_reason,
        }


@dataclass(frozen=True)
class AgriSpareVisibilitySnapshot:
    agm_rest_gen: int
    agm_visible_ids: Tuple[str, ...] = field(default_factory=tuple)
    agm_blocked: Tuple[AgriSpareGateDecision, ...] = field(default_factory=tuple)
    agm_all_masked: bool = False
    agm_mask_reason: str = ""

    def serialize_agm_visibility(self) -> Dict[str, Any]:
        return {
            "restriction_generation": self.agm_rest_gen,
            "visible_ids": list(self.agm_visible_ids),
            "blocked": [b.serialize_agm_decision() for b in self.agm_blocked],
            "all_masked": self.agm_all_masked,
            "mask_reason": self.agm_mask_reason,
        }
