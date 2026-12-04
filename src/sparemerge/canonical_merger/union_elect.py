import hashlib
import math
from typing import Dict, List, Sequence, Tuple

from sparemerge.supplier_catalog.contracts import AgriSpareCatalogItem
from sparemerge.shingle_matcher.contracts import AgriSpareRecallHit
from sparemerge.quality_signals.contracts import AgriSpareResolvedSignal
from sparemerge.canonical_merger.contracts import AgriSpareRankedEntry


def agm_stable_softmax(agm_logits: Sequence[float], agm_temp: float = 1.0) -> List[float]:
    if not agm_logits:
        return []
    agm_t = max(1e-6, float(agm_temp))
    agm_sc = [float(x) / agm_t for x in agm_logits]
    agm_pk = max(agm_sc)
    agm_ex = [math.exp(x - agm_pk) for x in agm_sc]
    agm_dn = sum(agm_ex)
    if agm_dn <= 0.0:
        return [1.0 / len(agm_logits) for _ in agm_logits]
    return [v / agm_dn for v in agm_ex]


def agm_cluster_near_duplicates(spare_parts: Sequence[AgriSpareCatalogItem]) -> List[Tuple[str, ...]]:
    agm_par: Dict[str, str] = {it.spare_id: it.spare_id for it in spare_parts}

    def agm_find(agm_n: str) -> str:
        while agm_par[agm_n] != agm_n:
            agm_par[agm_n] = agm_par[agm_par[agm_n]]
            agm_n = agm_par[agm_n]
        return agm_n

    def agm_unite(agm_a: str, agm_b: str) -> None:
        agm_ra, agm_rb = agm_find(agm_a), agm_find(agm_b)
        if agm_ra != agm_rb:
            if agm_ra < agm_rb:
                agm_par[agm_rb] = agm_ra
            else:
                agm_par[agm_ra] = agm_rb

    agm_ord = sorted(spare_parts, key=lambda x: x.spare_id)
    for agm_i in range(len(agm_ord)):
        agm_ia = agm_ord[agm_i]
        agm_ha = str(agm_ia.agm_meta.get("cluster_hint", ""))
        for agm_j in range(agm_i + 1, len(agm_ord)):
            agm_ib = agm_ord[agm_j]
            agm_hb = str(agm_ib.agm_meta.get("cluster_hint", ""))
            agm_sh = len(set(agm_ia.agm_tags) & set(agm_ib.agm_tags))
            if (agm_ha and agm_ha == agm_hb) or (agm_ia.machine_model == agm_ib.machine_model and agm_sh >= 3):
                agm_unite(agm_ia.spare_id, agm_ib.spare_id)

    agm_grp: Dict[str, List[str]] = {}
    for agm_n in sorted(agm_par):
        agm_grp.setdefault(agm_find(agm_n), []).append(agm_n)
    return [tuple(sorted(ms)) for ms in sorted(agm_grp.values())]


def agm_select_entries(
    agm_hits: Sequence[AgriSpareRecallHit],
    agm_imap: Dict[str, AgriSpareCatalogItem],
    agm_smap: Dict[str, AgriSpareResolvedSignal],
    agm_limit: int,
) -> List[AgriSpareRankedEntry]:
    agm_hmap = {h.spare_id: h for h in agm_hits}
    agm_hitems = [agm_imap[h.spare_id] for h in agm_hits]
    agm_cls = agm_cluster_near_duplicates(agm_hitems)
    agm_el: List[Tuple[float, AgriSpareCatalogItem, AgriSpareRecallHit, AgriSpareResolvedSignal, Tuple[str, ...]]] = []
    for agm_ms in agm_cls:
        agm_best = sorted(agm_ms, key=lambda iid: (agm_smap[iid].agm_canon_val, -agm_imap[iid].agm_base_score, iid))[0]
        spare_part = agm_imap[agm_best]
        agm_hit = agm_hmap[agm_best]
        agm_sig = agm_smap[agm_best]
        agm_sc = (agm_hit.agm_rrf * 30.0) + spare_part.agm_base_score - (agm_sig.agm_canon_val * 0.0002)
        agm_el.append((agm_sc, spare_part, agm_hit, agm_sig, agm_ms))
    agm_el.sort(key=lambda r: (-r[0], r[1].spare_id))
    agm_prs = agm_stable_softmax([r[0] for r in agm_el], agm_temp=1.0)
    agm_res: List[AgriSpareRankedEntry] = []
    for agm_idx, (agm_sc, spare_part, _, agm_sig, agm_ms) in enumerate(agm_el[:agm_limit]):
        agm_res.append(
            AgriSpareRankedEntry(
                spare_id=spare_part.spare_id,
                spare_title=spare_part.spare_title,
                machine_model=spare_part.machine_model,
                agm_score=agm_sc,
                agm_prob=agm_prs[agm_idx],
                agm_sig_val=agm_sig.agm_canon_val,
                agm_sig_src=agm_sig.agm_src_kind,
                agm_fb_reason=agm_sig.agm_fb_reason,
                agm_dec_reason="AGM_CANONICAL_MASTER",
                agm_members=agm_ms,
            )
        )
    return agm_res

