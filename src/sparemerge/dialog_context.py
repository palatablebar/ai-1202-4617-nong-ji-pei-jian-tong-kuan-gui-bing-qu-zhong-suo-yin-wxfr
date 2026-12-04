"""多轮追问的目录规格闸门与检索配额决策。

文本侧解析（``part_tokenizer.dialog``）给出有效规格切面后，本模块把切面落到
**当前可见**目录条目上，并执行两条不可违背的业务边界：

- 本轮明确改报尺寸时，旧尺寸料号被规格闸门排除，不得进入归并结果；
- 沿用上文尺寸但该尺寸只剩停售/窗口外条目时，闸门判定配额留空，
  绝不放宽到其他尺寸补齐（不做跨规格回填）。

当本轮显式更换描述词、而“继承切面 + 新切面”的组合在可见目录中无解时，
允许退化为“仅本轮显式切面”重新闸门，以识别“换一个描述词 = 找别的规格”。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Sequence, Set, Tuple

from sparemerge.part_tokenizer.contracts import (
    AgriSpareDialogResolution,
    AgriSpareSpecFacet,
)
from sparemerge.part_tokenizer.dialog import (
    agm_extract_dimension_facets,
    agm_normalize_facet_text,
)
from sparemerge.recall_ban_gate.contracts import AgriSpareVisibilitySnapshot
from sparemerge.supplier_catalog.contracts import AgriSpareCatalogItem

#: 闸门不可用时的统一结果码（进入召回结果状态与回执摘要）。
AGM_DIALOG_SPEC_UNAVAILABLE = "AGM_DIALOG_SPEC_UNAVAILABLE"

#: 沿用尺寸无可用件时给专员的确定性作答。
_AGM_EMPTY_DIMENSION_ANSWER = (
    "沿用上一轮尺寸 {dimension} 的配件当前仅剩停售或超出有效窗口的条目，"
    "本次检索配额留空，未以其他尺寸的配件补齐。"
)
_AGM_EMPTY_SPEC_ANSWER = "当前追问规格下没有可售配件，检索配额留空。"


@dataclass(frozen=True)
class AgriSpareDialogGate:
    """规格闸门决策：允许进入召回的可见料号集合与配额/轨迹元数据。"""

    agm_gate_plan: str = "none"  # none / merged / current_only / unavailable
    agm_policy: str = ""
    agm_applied_facets: Tuple[AgriSpareSpecFacet, ...] = ()
    agm_allowed_ids: Optional[Tuple[str, ...]] = None
    agm_relaxed: bool = False
    agm_unavailable: bool = False
    agm_reason_code: str = ""
    agm_dimension: str = ""
    agm_availability: Dict[str, Any] = field(default_factory=dict)
    agm_trace: Tuple[str, ...] = ()
    agm_grounded_answer: str = ""

    def serialize_agm_gate(self) -> Dict[str, Any]:
        return {
            "gate_plan": self.agm_gate_plan,
            "policy": self.agm_policy,
            "applied_facets": [f.serialize_agm_facet() for f in self.agm_applied_facets],
            "allowed_ids": None if self.agm_allowed_ids is None else list(self.agm_allowed_ids),
            "allowed_count": 0 if self.agm_allowed_ids is None else len(self.agm_allowed_ids),
            "relaxed_to_current_spec": self.agm_relaxed,
            "unavailable": self.agm_unavailable,
            "reason_code": self.agm_reason_code,
            "effective_dimension": self.agm_dimension,
            "availability": dict(self.agm_availability),
            "grounded_answer": self.agm_grounded_answer,
            "trace": list(self.agm_trace),
        }


def agm_item_search_blob(spare_part: AgriSpareCatalogItem) -> str:
    """构造条目用于规格匹配的完整可检索文本（标题/料号/标签/正文）。"""
    agm_passage = str(spare_part.agm_meta.get("passage", ""))
    return " ".join(
        [
            spare_part.spare_title,
            spare_part.spare_code,
            " ".join(spare_part.agm_tags),
            agm_passage,
        ]
    )


def agm_item_dimension_values(spare_part: AgriSpareCatalogItem) -> Set[str]:
    """抽取条目自身声明的全部规范尺寸值。"""
    return {f.agm_value for f in agm_extract_dimension_facets(agm_item_search_blob(spare_part), "catalog")}


def agm_item_matches_facet(spare_part: AgriSpareCatalogItem, facet: AgriSpareSpecFacet) -> bool:
    """判定单个目录条目是否满足一个规格切面。"""
    agm_blob = agm_normalize_facet_text(agm_item_search_blob(spare_part))
    if facet.agm_key == "dimension":
        if facet.agm_value in agm_item_dimension_values(spare_part):
            return True
        # 兜底：规范尺寸串直接出现在标题/标签/料号文本中。
        return facet.agm_value.lower() in agm_blob
    return facet.agm_value.lower() in agm_blob


def agm_quota_bucket_key(facets: Sequence[AgriSpareSpecFacet]) -> str:
    """把生效切面映射为配额桶键（桶内归并后条目数之和等于返回条目数）。"""
    if not facets:
        return ""
    agm_dim = next((f for f in facets if f.agm_key == "dimension"), None)
    if agm_dim is not None:
        return f"dimension:{agm_dim.agm_value}"
    agm_first = facets[0]
    return f"{agm_first.agm_key}:{agm_first.agm_value}"


def agm_build_availability_detail(
    facets: Sequence[AgriSpareSpecFacet],
    spare_parts: Sequence[AgriSpareCatalogItem],
    visibility: AgriSpareVisibilitySnapshot,
) -> Dict[str, Any]:
    """统计目标规格在全目录中的存量与可见/停售分布，供配额留空轨迹与审计。"""
    agm_visible_set = set(visibility.agm_visible_ids)
    agm_block_reasons = {d.spare_id: d.agm_block_reason for d in visibility.agm_blocked}
    agm_detail: Dict[str, Any] = {
        "constraints": [f.serialize_agm_facet() for f in facets],
        "catalog_match_count": 0,
        "visible_match_ids": [],
        "unavailable_items": [],
    }
    agm_dim = next((f for f in facets if f.agm_key == "dimension"), None)
    if agm_dim is not None:
        agm_detail["dimension"] = agm_dim.agm_value
    for spare_part in spare_parts:
        if all(agm_item_matches_facet(spare_part, f) for f in facets):
            agm_detail["catalog_match_count"] += 1
            if spare_part.spare_id in agm_visible_set:
                agm_detail["visible_match_ids"].append(spare_part.spare_id)
            else:
                agm_detail["unavailable_items"].append(
                    {
                        "spare_id": spare_part.spare_id,
                        "title": spare_part.spare_title,
                        "reason_code": agm_block_reasons.get(
                            spare_part.spare_id, "AGM_NOT_VISIBLE"
                        ),
                    }
                )
    return agm_detail


def agm_plan_dialog_gate(
    resolution: AgriSpareDialogResolution,
    spare_parts: Sequence[AgriSpareCatalogItem],
    visibility: AgriSpareVisibilitySnapshot,
) -> AgriSpareDialogGate:
    """依据对话解析结果规划规格闸门。

    决策顺序：
    1. 无有效切面 -> 不设规格闸门（保持原有检索行为）；
    2. 合并切面（历史继承 + 本轮覆盖）在可见目录中有命中 -> 采用；
    3. 本轮显式切面比合并切面更窄/不同且合并无解 -> 退化为仅本轮切面；
    4. 仍无解 -> 不可用：返回空允许集与配额留空结论，绝不跨规格回填。
    """
    agm_trace: list[str] = list(resolution.agm_trace)
    if not resolution.agm_effective_facets:
        return AgriSpareDialogGate(
            agm_gate_plan="none",
            agm_policy=resolution.agm_policy,
            agm_trace=tuple(agm_trace),
        )

    agm_visible_set = set(visibility.agm_visible_ids)
    agm_visible_items = [it for it in spare_parts if it.spare_id in agm_visible_set]

    agm_plans: list[Tuple[str, Tuple[AgriSpareSpecFacet, ...]]] = [
        ("merged", resolution.agm_effective_facets)
    ]
    agm_current = resolution.agm_current_facets
    agm_current_keys = {f.agm_key for f in agm_current}
    agm_effective_keys = {f.agm_key for f in resolution.agm_effective_facets}
    if agm_current and agm_current_keys != agm_effective_keys:
        agm_plans.append(("current_only", tuple(agm_current)))

    for agm_plan_name, agm_facets in agm_plans:
        agm_matched = [
            it
            for it in agm_visible_items
            if all(agm_item_matches_facet(it, f) for f in agm_facets)
        ]
        if agm_matched:
            agm_trace.append(
                f"agm:dialog:spec_gate:{agm_plan_name}:matched_visible={len(agm_matched)}"
            )
            if agm_plan_name == "current_only":
                agm_trace.append(
                    "agm:dialog:combined_facets_no_match_relax_to_current_turn_spec"
                )
            return AgriSpareDialogGate(
                agm_gate_plan=agm_plan_name,
                agm_policy=resolution.agm_policy,
                agm_applied_facets=tuple(agm_facets),
                agm_allowed_ids=tuple(it.spare_id for it in agm_matched),
                agm_relaxed=(agm_plan_name == "current_only"),
                agm_dimension=resolution.agm_dimension,
                agm_trace=tuple(agm_trace),
            )

    # 所有切面方案在可见目录中均无命中：配额留空，禁止跨尺寸补齐。
    agm_primary_facets = resolution.agm_effective_facets
    agm_dim_facet = next(
        (f for f in agm_primary_facets if f.agm_key == "dimension"), None
    )
    agm_availability = agm_build_availability_detail(
        agm_primary_facets, spare_parts, visibility
    )
    agm_trace.append(
        "agm:dialog:spec_gate:unavailable:constraints="
        + ",".join(f"{f.agm_key}={f.agm_value}" for f in agm_primary_facets)
    )
    if agm_dim_facet is not None:
        agm_trace.append(
            "agm:dialog:dimension_"
            f"{agm_dim_facet.agm_source}_only_stopped_or_absent:{agm_dim_facet.agm_value}"
        )
        agm_trace.append("agm:dialog:quota_left_empty_no_cross_dimension_backfill")
        agm_answer = _AGM_EMPTY_DIMENSION_ANSWER.format(dimension=agm_dim_facet.agm_value)
    else:
        agm_trace.append("agm:dialog:spec_quota_left_empty")
        agm_answer = _AGM_EMPTY_SPEC_ANSWER

    return AgriSpareDialogGate(
        agm_gate_plan="unavailable",
        agm_policy=resolution.agm_policy,
        agm_applied_facets=tuple(agm_primary_facets),
        agm_allowed_ids=(),
        agm_unavailable=True,
        agm_reason_code=AGM_DIALOG_SPEC_UNAVAILABLE,
        agm_dimension=(agm_dim_facet.agm_value if agm_dim_facet is not None else ""),
        agm_availability=agm_availability,
        agm_trace=tuple(agm_trace),
        agm_grounded_answer=agm_answer,
    )
