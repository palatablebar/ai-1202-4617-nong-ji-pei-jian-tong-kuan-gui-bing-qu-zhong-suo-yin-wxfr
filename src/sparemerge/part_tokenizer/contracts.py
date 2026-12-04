from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Tuple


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
class AgriSpareSpecFacet:
    """追问上下文中抽取的单一规格切面（尺寸 / 齿型 / 弯向 / 材质等）。"""

    agm_key: str
    agm_value: str
    agm_surface: str
    agm_source: str
    agm_unit_mm: Optional[float] = None

    def serialize_agm_facet(self) -> Dict[str, Any]:
        agm_out: Dict[str, Any] = {
            "facet_key": self.agm_key,
            "value": self.agm_value,
            "surface": self.agm_surface,
            "source": self.agm_source,
        }
        if self.agm_unit_mm is not None:
            agm_out["unit_mm"] = self.agm_unit_mm
        return agm_out


@dataclass(frozen=True)
class AgriSpareDialogTurn:
    """单条历史话轮按“查询时现行词典”重新解析后的结果（旧词义不冻结）。"""

    agm_index: int
    agm_raw_text: str
    agm_normalized_text: str
    agm_rewritten_text: str
    agm_terms: Tuple[str, ...]
    agm_applied_rule_ids: Tuple[str, ...]
    agm_facets: Tuple[AgriSpareSpecFacet, ...]

    def serialize_agm_turn(self) -> Dict[str, Any]:
        return {
            "turn_index": self.agm_index,
            "raw_text": self.agm_raw_text,
            "normalized_text": self.agm_normalized_text,
            "rewritten_text": self.agm_rewritten_text,
            "resolved_terms": list(self.agm_terms),
            "applied_rule_ids": list(self.agm_applied_rule_ids),
            "facets": [f.serialize_agm_facet() for f in self.agm_facets],
        }


@dataclass(frozen=True)
class AgriSpareDialogResolution:
    """多轮追问的上下文归并结果：规格切面继承/覆盖策略与现行词义重解析轨迹。"""

    agm_has_history: bool
    agm_policy: str
    agm_elliptical: bool
    agm_spec_changed: bool
    agm_lexicon_generation: int
    agm_carry_lexicon_generation: int
    agm_carry_revalidated: bool
    agm_current_facets: Tuple[AgriSpareSpecFacet, ...]
    agm_history_facets: Tuple[AgriSpareSpecFacet, ...]
    agm_effective_facets: Tuple[AgriSpareSpecFacet, ...]
    agm_turns: Tuple[AgriSpareDialogTurn, ...]
    agm_carry_terms: Tuple[str, ...]
    agm_trace: Tuple[str, ...]

    @property
    def agm_dimension(self) -> str:
        for agm_facet in self.agm_effective_facets:
            if agm_facet.agm_key == "dimension":
                return agm_facet.agm_value
        return ""

    def serialize_agm_dialog(self) -> Dict[str, Any]:
        agm_dimension = self.agm_dimension
        agm_dim_facet = next(
            (f for f in self.agm_effective_facets if f.agm_key == "dimension"), None
        )
        agm_current_dim = next(
            (f.agm_value for f in self.agm_current_facets if f.agm_key == "dimension"),
            "",
        )
        agm_history_dim = next(
            (f.agm_value for f in self.agm_history_facets if f.agm_key == "dimension"),
            "",
        )
        return {
            "has_history": self.agm_has_history,
            "policy": self.agm_policy,
            "elliptical_followup": self.agm_elliptical,
            "spec_changed": self.agm_spec_changed,
            "lexicon_generation": self.agm_lexicon_generation,
            "carry_lexicon_generation": self.agm_carry_lexicon_generation,
            "carry_revalidated_against_current_lexicon": self.agm_carry_revalidated,
            "effective_dimension": agm_dimension,
            "dimension": agm_dimension,
            "inherited_dimension": agm_history_dim,
            "explicit_dimension": agm_current_dim,
            "dimension_source": agm_dim_facet.agm_source if agm_dim_facet is not None else "",
            "current_facets": [f.serialize_agm_facet() for f in self.agm_current_facets],
            "history_facets": [f.serialize_agm_facet() for f in self.agm_history_facets],
            "effective_facets": [f.serialize_agm_facet() for f in self.agm_effective_facets],
            "history_turns": [t.serialize_agm_turn() for t in self.agm_turns],
            "carryover_terms": list(self.agm_carry_terms),
            "trace": list(self.agm_trace),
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
    agm_dialog: Optional[AgriSpareDialogResolution] = None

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
            "dialog_context": self.agm_dialog.serialize_agm_dialog() if self.agm_dialog is not None else None,
        }
