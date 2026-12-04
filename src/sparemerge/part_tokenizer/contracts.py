from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class AgriSpareTermRule:
    agm_rule_id: str
    agm_alias_src: str
    agm_canon_dst: str
    agm_rule_prio: int
    agm_equiv_grp: str
    agm_eff_start: str
    agm_eff_end: str

    def serialize_agm_rule(self) -> Dict[str, Any]:
        return {
            "rule_id": self.agm_rule_id,
            "source_phrase": self.agm_alias_src,
            "canonical_phrase": self.agm_canon_dst,
            "priority": self.agm_rule_prio,
            "equiv_group": self.agm_equiv_grp,
            "eff_start": self.agm_eff_start,
            "eff_end": self.agm_eff_end,
        }


@dataclass(frozen=True)
class AgriSpareTokenSpan:
    agm_surface: str
    agm_normalized: str
    agm_orig_start: int
    agm_orig_end: int
    agm_rewritten: str
    agm_rule_id: str = ""

    def serialize_agm_span(self) -> Dict[str, Any]:
        return {
            "surface": self.agm_surface,
            "normalized": self.agm_normalized,
            "orig_start": self.agm_orig_start,
            "orig_end": self.agm_orig_end,
            "rewritten": self.agm_rewritten,
            "rule_id": self.agm_rule_id,
        }


@dataclass(frozen=True)
class AgriSpareOverlapWarning:
    agm_alias_src: str
    agm_first_rule: str
    agm_second_rule: str
    agm_ov_start: str
    agm_ov_end: str

    def serialize_agm_overlap(self) -> Dict[str, Any]:
        return {
            "source_phrase": self.agm_alias_src,
            "first_rule_id": self.agm_first_rule,
            "second_rule_id": self.agm_second_rule,
            "overlap_start": self.agm_ov_start,
            "overlap_end": self.agm_ov_end,
        }


@dataclass(frozen=True)
class AgriSpareParsedQuery:
    spare_query: str
    agm_norm_query: str
    agm_rewritten_query: str
    agm_lex_gen: int
    agm_spans: Tuple[AgriSpareTokenSpan, ...] = field(default_factory=tuple)
    agm_terms: Tuple[str, ...] = field(default_factory=tuple)
    agm_equiv_map: Dict[str, Tuple[str, ...]] = field(default_factory=dict)
    agm_overlaps: Tuple[AgriSpareOverlapWarning, ...] = field(default_factory=tuple)
    agm_carryover: Tuple[str, ...] = field(default_factory=tuple)

    def serialize_agm_query(self) -> Dict[str, Any]:
        return {
            "raw_text": self.spare_query,
            "normalized_text": self.agm_norm_query,
            "rewritten_text": self.agm_rewritten_query,
            "lexicon_generation": self.agm_lex_gen,
            "spans": [sp.serialize_agm_span() for sp in self.agm_spans],
            "expanded_terms": list(self.agm_terms),
            "equivalence_classes": {k: list(v) for k, v in self.agm_equiv_map.items()},
            "overlaps": [ow.serialize_agm_overlap() for ow in self.agm_overlaps],
            "context_carryover": list(self.agm_carryover),
        }
