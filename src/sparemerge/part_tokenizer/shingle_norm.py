import re
import unicodedata
from typing import Dict, List, Sequence, Tuple

from sparemerge.part_tokenizer.contracts import (
    AgriSpareOverlapWarning,
    AgriSpareTermRule,
    AgriSpareTokenSpan,
)

_AGM_TOKEN_RE = re.compile(r"[0-9a-zA-Z\u4e00-\u9fff][0-9a-zA-Z\u4e00-\u9fff._/-]*")


def agm_project_nfkc_offsets(spare_query: str) -> Tuple[List[Tuple[int, int]], str, List[str]]:
    agm_spans: List[Tuple[int, int]] = []
    agm_chars: List[str] = []
    agm_pos = 0
    agm_len = len(spare_query)
    while agm_pos < agm_len:
        agm_end = agm_pos + 1
        while agm_end < agm_len and unicodedata.combining(spare_query[agm_end]):
            agm_end += 1
        agm_cluster = spare_query[agm_pos:agm_end]
        agm_nfkc = unicodedata.normalize("NFKC", agm_cluster)
        agm_bare = "".join(ch for ch in agm_nfkc if not unicodedata.combining(ch))
        agm_low = agm_bare.lower()
        for agm_ch in agm_low:
            agm_chars.append(agm_ch)
            agm_spans.append((agm_pos, agm_end))
        agm_pos = agm_end
    return agm_spans, "".join(agm_chars), agm_chars


def agm_detect_rule_overlaps(agm_rules: Sequence[AgriSpareTermRule]) -> List[AgriSpareOverlapWarning]:
    agm_grouped: Dict[str, List[AgriSpareTermRule]] = {}
    for agm_rule in agm_rules:
        _, agm_k, _ = agm_project_nfkc_offsets(agm_rule.agm_alias_src)
        agm_grouped.setdefault(agm_k.strip(), []).append(agm_rule)
    agm_warns: List[AgriSpareOverlapWarning] = []
    for agm_src in sorted(agm_grouped):
        agm_ord = sorted(agm_grouped[agm_src], key=lambda r: (r.agm_eff_start, r.agm_eff_end, r.agm_rule_id))
        for agm_i in range(len(agm_ord)):
            agm_l = agm_ord[agm_i]
            for agm_j in range(agm_i + 1, len(agm_ord)):
                agm_r = agm_ord[agm_j]
                if agm_r.agm_eff_start < agm_l.agm_eff_end and agm_l.agm_eff_start < agm_r.agm_eff_end:
                    if agm_l.agm_canon_dst != agm_r.agm_canon_dst:
                        agm_warns.append(
                            AgriSpareOverlapWarning(
                                agm_alias_src=agm_src,
                                agm_first_rule=agm_l.agm_rule_id,
                                agm_second_rule=agm_r.agm_rule_id,
                                agm_ov_start=max(agm_l.agm_eff_start, agm_r.agm_eff_start),
                                agm_ov_end=min(agm_l.agm_eff_end, agm_r.agm_eff_end),
                            )
                        )
    return agm_warns


def agm_build_equivalence_classes(agm_rules: Sequence[AgriSpareTermRule]) -> Dict[str, Tuple[str, ...]]:
    agm_parent: Dict[str, str] = {}

    def agm_find(agm_node: str) -> str:
        while agm_parent[agm_node] != agm_node:
            agm_parent[agm_node] = agm_parent[agm_parent[agm_node]]
            agm_node = agm_parent[agm_node]
        return agm_node

    def agm_unite(agm_a: str, agm_b: str) -> None:
        agm_parent.setdefault(agm_a, agm_a)
        agm_parent.setdefault(agm_b, agm_b)
        agm_ra, agm_rb = agm_find(agm_a), agm_find(agm_b)
        if agm_ra != agm_rb:
            if agm_ra < agm_rb:
                agm_parent[agm_rb] = agm_ra
            else:
                agm_parent[agm_ra] = agm_rb

    for agm_rule in sorted(agm_rules, key=lambda r: r.agm_rule_id):
        _, agm_sn, _ = agm_project_nfkc_offsets(agm_rule.agm_alias_src)
        _, agm_cn, _ = agm_project_nfkc_offsets(agm_rule.agm_canon_dst)
        agm_sc, agm_cc = agm_sn.strip(), agm_cn.strip()
        if agm_sc and agm_cc:
            agm_unite(agm_sc, agm_cc)
            if agm_rule.agm_equiv_grp:
                agm_unite(agm_rule.agm_equiv_grp.lower(), agm_cc)

    agm_buckets: Dict[str, List[str]] = {}
    for agm_node in sorted(agm_parent):
        agm_buckets.setdefault(agm_find(agm_node), []).append(agm_node)
    agm_classes: Dict[str, Tuple[str, ...]] = {}
    for agm_members in agm_buckets.values():
        agm_sorted_m = tuple(sorted(set(agm_members)))
        agm_classes[agm_sorted_m[0]] = agm_sorted_m
    return agm_classes


def agm_select_best_rules(agm_rules: Sequence[AgriSpareTermRule], agm_at: str) -> Dict[str, AgriSpareTermRule]:
    agm_active: Dict[str, List[AgriSpareTermRule]] = {}
    for agm_rule in agm_rules:
        if agm_rule.agm_eff_start <= agm_at < agm_rule.agm_eff_end:
            _, agm_ns, _ = agm_project_nfkc_offsets(agm_rule.agm_alias_src)
            agm_key = agm_ns.strip()
            if agm_key:
                agm_active.setdefault(agm_key, []).append(agm_rule)
    agm_chosen: Dict[str, AgriSpareTermRule] = {}
    for agm_key, agm_cands in agm_active.items():
        agm_ranked = sorted(agm_cands, key=lambda r: (-r.agm_rule_prio, r.agm_rule_id))
        agm_chosen[agm_key] = agm_ranked[0]
    return agm_chosen


def agm_rewrite_with_spans(
    spare_query: str,
    agm_active_map: Dict[str, AgriSpareTermRule],
) -> Tuple[str, str, List[AgriSpareTokenSpan], List[str]]:
    agm_cspans, agm_norm_txt, _ = agm_project_nfkc_offsets(spare_query)
    agm_tok_spans: List[AgriSpareTokenSpan] = []
    agm_parts: List[str] = []
    agm_exp: List[str] = []
    agm_seen = set()

    for agm_m in _AGM_TOKEN_RE.finditer(agm_norm_txt):
        agm_ns, agm_ne = agm_m.start(), agm_m.end()
        if agm_ns >= len(agm_cspans) or agm_ne - 1 >= len(agm_cspans):
            continue
        agm_os = agm_cspans[agm_ns][0]
        agm_oe = agm_cspans[agm_ne - 1][1]
        agm_surf = spare_query[agm_os:agm_oe]
        agm_tn = agm_m.group(0)
        agm_hit_rule = agm_active_map.get(agm_tn)
        if agm_hit_rule is None:
            for agm_sk in sorted(agm_active_map, key=lambda k: (-len(k), k)):
                if agm_sk in agm_tn:
                    agm_hit_rule = agm_active_map[agm_sk]
                    break
        if agm_hit_rule is not None:
            _, agm_cn, _ = agm_project_nfkc_offsets(agm_hit_rule.agm_canon_dst)
            agm_rw = agm_cn.strip()
            agm_rid = agm_hit_rule.agm_rule_id
        else:
            agm_rw = agm_tn
            agm_rid = ""
        agm_tok_spans.append(
            AgriSpareTokenSpan(
                agm_surface=agm_surf,
                agm_normalized=agm_tn,
                agm_orig_start=agm_os,
                agm_orig_end=agm_oe,
                agm_rewritten=agm_rw,
                agm_rule_id=agm_rid,
            )
        )
        agm_parts.append(agm_rw)
        for agm_w in agm_rw.split():
            if agm_w and agm_w not in agm_seen:
                agm_seen.add(agm_w)
                agm_exp.append(agm_w)
        if agm_tn and agm_tn not in agm_seen:
            agm_seen.add(agm_tn)
            agm_exp.append(agm_tn)

    return agm_norm_txt, " ".join(agm_parts), agm_tok_spans, agm_exp


def agm_merge_dialog_context(agm_cur_terms: List[str], agm_history: List[str]) -> Tuple[str, ...]:
    agm_extra: List[str] = []
    for agm_hint in agm_history[:2]:
        agm_clean = agm_hint.strip()
        if agm_clean and agm_clean not in agm_cur_terms:
            agm_extra.append(agm_clean)
    return tuple(agm_extra)

