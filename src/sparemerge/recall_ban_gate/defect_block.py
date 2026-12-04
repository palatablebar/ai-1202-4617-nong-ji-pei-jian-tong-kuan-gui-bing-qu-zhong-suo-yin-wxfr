from typing import Dict, List, Optional, Sequence, Tuple

from sparemerge.supplier_catalog.contracts import AgriSpareCatalogItem
from sparemerge.recall_ban_gate.contracts import (
    AgriSpareAccessGrant,
    AgriSpareGateDecision,
    AgriSpareRestrictionRule,
)


def agm_in_half_open(agm_at: str, agm_start: str, agm_end: str) -> bool:
    return agm_start <= agm_at < agm_end


def agm_verify_user_acl(
    spare_part: AgriSpareCatalogItem,
    agm_grant: Optional[AgriSpareAccessGrant],
    agm_at: str,
) -> Optional[str]:
    if agm_grant is not None and agm_grant.agm_revoked:
        return "AGM_OPERATOR_SUSPENDED"
    return None


def agm_evaluate_visibility(
    spare_parts: Sequence[AgriSpareCatalogItem],
    agm_rules: Sequence[AgriSpareRestrictionRule],
    agm_at: str,
    agm_grant: Optional[AgriSpareAccessGrant] = None,
) -> Tuple[List[str], List[AgriSpareGateDecision], bool, str]:
    agm_by_id: Dict[str, List[AgriSpareRestrictionRule]] = {}
    for agm_rule in agm_rules:
        agm_by_id.setdefault(agm_rule.spare_id, []).append(agm_rule)

    agm_vis: List[str] = []
    agm_blk: List[AgriSpareGateDecision] = []

    for spare_part in sorted(spare_parts, key=lambda x: x.spare_id):
        agm_irules = sorted(agm_by_id.get(spare_part.spare_id, []), key=lambda r: (r.agm_win_start, r.agm_block_reason))
        agm_hit_reason: Optional[str] = None
        for agm_rule in agm_irules:
            if agm_rule.agm_is_blocked and agm_in_half_open(agm_at, agm_rule.agm_win_start, agm_rule.agm_win_end):
                agm_hit_reason = agm_rule.agm_block_reason
                break
        if agm_hit_reason is not None:
            agm_blk.append(AgriSpareGateDecision(spare_part.spare_id, False, agm_hit_reason))
            continue

        if not agm_in_half_open(agm_at, spare_part.agm_win_start, spare_part.agm_win_end):
            agm_blk.append(AgriSpareGateDecision(spare_part.spare_id, False, "AGM_OUTSIDE_EFFECTIVE_WINDOW"))
            continue

        agm_acl_err = agm_verify_user_acl(spare_part, agm_grant, agm_at)
        if agm_acl_err is not None:
            agm_blk.append(AgriSpareGateDecision(spare_part.spare_id, False, agm_acl_err))
            continue

        agm_vis.append(spare_part.spare_id)

    if not spare_parts:
        return [], agm_blk, False, "AGM_CORPUS_EMPTY"
    if not agm_vis:
        agm_top = agm_blk[0].agm_block_reason if agm_blk else "AGM_ALL_MASKED"
        return [], agm_blk, True, agm_top
    return agm_vis, agm_blk, False, ""
