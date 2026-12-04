from typing import Sequence

from sparemerge.part_tokenizer.contracts import AgriSpareParsedQuery
from sparemerge.supplier_catalog.contracts import AgriSpareCatalogItem
from sparemerge.recall_ban_gate.contracts import AgriSpareVisibilitySnapshot
from sparemerge.shingle_matcher.contracts import AgriSpareRecallResult
from sparemerge.shingle_matcher.near_dedup import agm_execute_recall


class AgriSpareRecallService:
    def retrieve_agm_candidates(
        self,
        agm_parsed: AgriSpareParsedQuery,
        spare_parts: Sequence[AgriSpareCatalogItem],
        agm_vis: AgriSpareVisibilitySnapshot,
        agm_tzone: str = "",
        agm_bscale: float = 1.0,
        agm_sscale: float = 1.0,
    ) -> AgriSpareRecallResult:
        agm_vset = set(agm_vis.agm_visible_ids)
        agm_vitems = [it for it in spare_parts if it.spare_id in agm_vset]
        return agm_execute_recall(
            agm_vis_items=agm_vitems,
            agm_qterms=agm_parsed.agm_terms,
            agm_tzone=agm_tzone,
            agm_all_masked=agm_vis.agm_all_masked,
            agm_mreason=agm_vis.agm_mask_reason,
            agm_bscale=agm_bscale,
            agm_sscale=agm_sscale,
        )
