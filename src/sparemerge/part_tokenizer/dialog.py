"""多轮追问的规格上下文解析（M1 对话扩展）。

业务契约（采购配件检索的短追问场景）：

1. 短追问常省掉尺寸等规格切面，需要从最近历史话轮继承，才能找回同款归并簇；
2. 当前话轮明确报出的尺寸/描述词按“同轴覆盖”处理，旧值不得继续约束结果；
3. 只换一个描述词也可能是在找别的规格 —— 解析层如实标记 ``spec_changed``，
   由目录闸门决定硬约束与退化策略；
4. 历史话轮一律用“查询时点的现行词典”重新改写，词典规则更新后，
   追问沿用的旧词义立即失效，携带的只能是现行词义下的词条。

本模块只做文本侧解析，不依赖目录与数据库；目录侧的规格闸门见
``sparemerge.dialog_context``。
"""

from __future__ import annotations

import re
import unicodedata
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from sparemerge.part_tokenizer.contracts import (
    AgriSpareDialogResolution,
    AgriSpareDialogTurn,
    AgriSpareSpecFacet,
    AgriSpareTermRule,
)
from sparemerge.part_tokenizer.shingle_norm import agm_rewrite_with_spans

#: 尺寸表达式：数值 + 单位（覆盖全角数字/字母经 NFKC 归一后的写法）。
_AGM_DIMENSION_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*((?:mm|mms|毫米|厘米|cm|米|m|英寸|inch|吋|寸))",
    re.IGNORECASE,
)

#: 单位到毫米的换算倍率。
_AGM_DIM_UNIT_FACTOR_MM: Mapping[str, float] = {
    "mm": 1.0,
    "mms": 1.0,
    "毫米": 1.0,
    "cm": 10.0,
    "厘米": 10.0,
    "m": 1000.0,
    "米": 1000.0,
    "inch": 25.4,
    "英寸": 25.4,
    "吋": 25.4,
    "寸": 33.333333333333336,
}

#: 描述词规格轴：同一轴内的词互斥，当前话轮的值覆盖历史同轴向值。
_AGM_DESCRIPTOR_AXES: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("tooth", ("粗齿", "细齿", "中齿", "双齿", "单齿", "锯齿", "粗牙", "细牙")),
    ("bend", ("左弯加厚", "右弯加厚", "左弯", "右弯", "直弯")),
    ("thickness", ("耐磨加厚", "加厚款", "加厚", "薄型")),
    ("coating", ("耐磨覆层", "覆层", "涂层", "镀铬", "喷涂")),
    ("grade", ("原厂", "副厂", "原装", "通用件", "通用")),
    ("crop", ("水稻", "玉米", "小麦", "大豆", "棉花", "甘蔗")),
    ("material", ("锰钢", "合金钢", "碳钢", "淬火钢", "淬火")),
)

#: 切面在报告与合并结果中的稳定排序。
_AGM_AXIS_ORDER: Mapping[str, int] = {
    "dimension": 0,
    "tooth": 1,
    "bend": 2,
    "thickness": 3,
    "coating": 4,
    "grade": 5,
    "crop": 6,
    "material": 7,
}

#: 最多回看的历史话轮数（取最近若干条，按时间正序处理）。
_AGM_MAX_HISTORY_TURNS = 3


def agm_normalize_facet_text(text: str) -> str:
    """NFKC 归一并小写，用于规格切面抽取与目录条目匹配。"""
    return unicodedata.normalize("NFKC", str(text)).lower()


def agm_canonical_dimension(value_num: str, unit: str) -> str:
    """把带单位的尺寸归一为以 mm 表示的规范值，如 ``76`` + ``mm`` -> ``76mm``。"""
    factor = _AGM_DIM_UNIT_FACTOR_MM.get(unit.lower(), 1.0)
    mm_value = float(value_num) * factor
    return f"{mm_value:g}mm"


def agm_extract_dimension_facets(text: str, source: str) -> Tuple[AgriSpareSpecFacet, ...]:
    """从文本中抽取全部尺寸切面（同一文本可出现多个尺寸）。"""
    agm_norm = agm_normalize_facet_text(text)
    agm_out: List[AgriSpareSpecFacet] = []
    for agm_match in _AGM_DIMENSION_RE.finditer(agm_norm):
        agm_num = agm_match.group(1)
        agm_unit = agm_match.group(2)
        agm_canon = agm_canonical_dimension(agm_num, agm_unit)
        agm_mm = float(agm_num) * _AGM_DIM_UNIT_FACTOR_MM.get(agm_unit.lower(), 1.0)
        agm_out.append(
            AgriSpareSpecFacet(
                agm_key="dimension",
                agm_value=agm_canon,
                agm_surface=agm_match.group(0).strip(),
                agm_source=source,
                agm_unit_mm=agm_mm,
            )
        )
    return tuple(agm_out)


def agm_extract_descriptor_facets(text: str, source: str) -> Tuple[AgriSpareSpecFacet, ...]:
    """按内置规格轴抽取描述词切面；每轴取文本中出现的最长别名。"""
    agm_norm = agm_normalize_facet_text(text)
    agm_out: List[AgriSpareSpecFacet] = []
    for agm_key, agm_aliases in _AGM_DESCRIPTOR_AXES:
        agm_hit: Optional[str] = None
        for agm_alias in sorted(agm_aliases, key=len, reverse=True):
            if agm_alias.lower() in agm_norm:
                agm_hit = agm_alias
                break
        if agm_hit is not None:
            agm_out.append(
                AgriSpareSpecFacet(
                    agm_key=agm_key,
                    agm_value=agm_hit,
                    agm_surface=agm_hit,
                    agm_source=source,
                )
            )
    return tuple(agm_out)


def agm_extract_facets(text: str, source: str) -> Tuple[AgriSpareSpecFacet, ...]:
    """抽取文本中的全部规格切面并按稳定轴序排列。"""
    agm_facets = list(agm_extract_dimension_facets(text, source))
    agm_facets.extend(agm_extract_descriptor_facets(text, source))
    return tuple(agm_order_facets(agm_facets))


def agm_order_facets(facets: Sequence[AgriSpareSpecFacet]) -> Tuple[AgriSpareSpecFacet, ...]:
    return tuple(
        sorted(
            facets,
            key=lambda f: (_AGM_AXIS_ORDER.get(f.agm_key, 99), f.agm_value, f.agm_surface),
        )
    )


def agm_resolve_dialog_context(
    current_text: str,
    current_terms: Sequence[str],
    history: Optional[Sequence[str]],
    agm_active_map: Mapping[str, AgriSpareTermRule],
    agm_lex_gen: int,
) -> AgriSpareDialogResolution:
    """解析当前追问与历史话轮，产出切面继承策略与现行词典下的携带词条。

    :param current_text: 本轮追问原文。
    :param current_terms: 本轮文本已经过现行词典改写得到的展开词条。
    :param history: 历史话轮原文列表（时间正序，最后一条为“上一条”）。
    :param agm_active_map: 查询时点生效的词典规则映射（已按优先级择优）。
    :param agm_lex_gen: 当前词典世代号。
    """
    agm_trace: List[str] = []
    agm_raw_history = [str(h).strip() for h in (history or ()) if str(h).strip()]
    agm_recent = agm_raw_history[-_AGM_MAX_HISTORY_TURNS:]

    agm_turns: List[AgriSpareDialogTurn] = []
    agm_history_latest: Dict[str, AgriSpareSpecFacet] = {}
    agm_carry_terms: List[str] = []
    agm_carry_seen = set()
    agm_current_term_keys = {str(t).strip().lower() for t in current_terms if str(t).strip()}

    for agm_idx, agm_htext in enumerate(agm_recent):
        # 关键：历史话轮用“当前生效词典”重新改写，而不是冻结上一轮的解析结果。
        agm_h_norm, agm_h_rewritten, agm_h_spans, agm_h_terms = agm_rewrite_with_spans(
            agm_htext, dict(agm_active_map)
        )
        agm_rule_ids = tuple(
            dict.fromkeys(sp.agm_rule_id for sp in agm_h_spans if sp.agm_rule_id)
        )
        agm_h_facets = agm_extract_facets(agm_htext, "history")
        for agm_facet in agm_h_facets:
            # 更近的话轮对同一规格轴取值优先。
            agm_history_latest[agm_facet.agm_key] = agm_facet
        agm_turns.append(
            AgriSpareDialogTurn(
                agm_index=agm_idx,
                agm_raw_text=agm_htext,
                agm_normalized_text=agm_h_norm,
                agm_rewritten_text=agm_h_rewritten,
                agm_terms=tuple(agm_h_terms),
                agm_applied_rule_ids=agm_rule_ids,
                agm_facets=agm_h_facets,
            )
        )
        agm_trace.append(
            f"agm:dialog:history_turn_{agm_idx}_reparsed_under_lexicon_generation_{agm_lex_gen}"
        )
        for agm_term in agm_h_terms:
            agm_key = str(agm_term).strip().lower()
            if (
                agm_key
                and agm_key not in agm_carry_seen
                and agm_key not in agm_current_term_keys
            ):
                agm_carry_seen.add(agm_key)
                agm_carry_terms.append(str(agm_term).strip())

    agm_current_facets = agm_extract_facets(current_text, "current")
    agm_current_map = {f.agm_key: f for f in agm_current_facets}
    agm_history_facets = agm_order_facets(agm_history_latest.values())

    # 合并策略：历史切面为底，本轮显式切面同轴覆盖。
    agm_effective_map: Dict[str, AgriSpareSpecFacet] = dict(agm_history_latest)
    agm_effective_map.update(agm_current_map)
    agm_effective_facets = agm_order_facets(agm_effective_map.values())

    agm_spec_changed = any(
        agm_key in agm_history_latest
        and agm_current_map[agm_key].agm_value != agm_history_latest[agm_key].agm_value
        for agm_key in agm_current_map
    )
    agm_elliptical = bool(agm_recent) and not agm_current_facets

    if not agm_recent:
        agm_policy = "single_turn_explicit_spec" if agm_current_facets else "plain_query"
    elif agm_elliptical:
        # 短追问未报任何规格：完整继承上文尺寸/描述词，找回同款。
        agm_policy = "inherit_history_facets"
    elif agm_spec_changed:
        # 只换一个描述词/尺寸：本轮显式规格覆盖旧值，可能指向别的规格。
        agm_policy = "current_spec_override"
    else:
        agm_policy = "current_spec_with_inherited_context"

    if agm_recent:
        agm_trace.append(f"agm:dialog:policy:{agm_policy}")
        agm_dim_facet = next(
            (f for f in agm_effective_facets if f.agm_key == "dimension"), None
        )
        if agm_dim_facet is not None:
            agm_trace.append(
                "agm:dialog:effective_dimension:"
                f"{agm_dim_facet.agm_value}:source={agm_dim_facet.agm_source}"
            )
        if agm_spec_changed:
            agm_trace.append("agm:dialog:spec_descriptor_changed_by_current_turn")
        agm_trace.append(f"agm:dialog:carry_terms_resolved:{len(agm_carry_terms)}")

    return AgriSpareDialogResolution(
        agm_has_history=bool(agm_raw_history),
        agm_policy=agm_policy,
        agm_elliptical=agm_elliptical,
        agm_spec_changed=agm_spec_changed,
        agm_lexicon_generation=agm_lex_gen,
        agm_carry_lexicon_generation=agm_lex_gen if agm_recent else agm_lex_gen,
        agm_carry_revalidated=bool(agm_recent),
        agm_current_facets=tuple(agm_current_facets),
        agm_history_facets=agm_history_facets,
        agm_effective_facets=agm_effective_facets,
        agm_turns=tuple(agm_turns),
        agm_carry_terms=tuple(agm_carry_terms),
        agm_trace=tuple(agm_trace),
    )
