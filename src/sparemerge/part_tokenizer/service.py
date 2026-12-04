import sqlite3
from typing import Any, Dict, List, Optional, Sequence

from sparemerge.part_tokenizer.contracts import AgriSpareParsedQuery, AgriSpareTermRule
from sparemerge.part_tokenizer.dialog import agm_resolve_dialog_context
from sparemerge.part_tokenizer.shingle_norm import (
    agm_build_equivalence_classes,
    agm_detect_rule_overlaps,
    agm_rewrite_with_spans,
    agm_select_best_rules,
)


class AgriSpareLexiconService:
    def __init__(self, agm_conn: sqlite3.Connection) -> None:
        self._agm_conn = agm_conn

    def current_agm_lex_gen(self) -> int:
        agm_row = self._agm_conn.execute(
            "SELECT agm_generation FROM agm_edition_ledger WHERE agm_domain_slot = ?",
            ("lexicon",),
        ).fetchone()
        return int(agm_row[0]) if agm_row else 1

    def list_agm_rules(self) -> List[AgriSpareTermRule]:
        agm_rows = self._agm_conn.execute(
            "SELECT agm_rule_id, agm_alias_src, agm_canon_dst, agm_rule_prio, agm_equiv_grp, agm_eff_start, agm_eff_end "
            "FROM agm_lexicon_rules ORDER BY agm_rule_prio DESC, agm_rule_id ASC"
        ).fetchall()
        return [
            AgriSpareTermRule(
                agm_rule_id=r[0],
                agm_alias_src=r[1],
                agm_canon_dst=r[2],
                agm_rule_prio=int(r[3]),
                agm_equiv_grp=r[4],
                agm_eff_start=r[5],
                agm_eff_end=r[6],
            )
            for r in agm_rows
        ]

    def upsert_agm_rule(self, agm_payload: Dict[str, Any], agm_at: str) -> Dict[str, Any]:
        agm_rid = str(agm_payload.get("rule_id", "")).strip()
        agm_src = str(agm_payload.get("source", agm_payload.get("source_phrase", ""))).strip()
        agm_dst = str(agm_payload.get("canonical", agm_payload.get("canonical_phrase", ""))).strip()
        if not agm_rid or not agm_src or not agm_dst:
            raise ValueError("AGM_INVALID_LEXICON_RULE")
        agm_prio = int(agm_payload.get("priority", 10))
        agm_grp = str(agm_payload.get("equiv_group", "")).strip()
        agm_es = str(agm_payload.get("eff_start", "2026-01-01T00:00:00Z")).strip()
        agm_ee = str(agm_payload.get("eff_end", "2027-01-01T00:00:00Z")).strip()
        if agm_ee <= agm_es:
            raise ValueError("AGM_INVALID_EFFECTIVE_WINDOW")
        with self._agm_conn:
            self._agm_conn.execute(
                "INSERT INTO agm_lexicon_rules "
                "(agm_rule_id, agm_alias_src, agm_canon_dst, agm_rule_prio, agm_equiv_grp, agm_eff_start, agm_eff_end) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(agm_rule_id) DO UPDATE SET "
                "agm_alias_src=excluded.agm_alias_src, agm_canon_dst=excluded.agm_canon_dst, "
                "agm_rule_prio=excluded.agm_rule_prio, agm_equiv_grp=excluded.agm_equiv_grp, "
                "agm_eff_start=excluded.agm_eff_start, agm_eff_end=excluded.agm_eff_end",
                (agm_rid, agm_src, agm_dst, agm_prio, agm_grp, agm_es, agm_ee),
            )
            self._agm_conn.execute(
                "UPDATE agm_edition_ledger SET agm_generation = agm_generation + 1, agm_updated_at = ? WHERE agm_domain_slot = ?",
                (agm_at, "lexicon"),
            )
        agm_gen = self.current_agm_lex_gen()
        agm_ovs = agm_detect_rule_overlaps(self.list_agm_rules())
        return {
            "rule_id": agm_rid,
            "lexicon_generation": agm_gen,
            "overlap_count": len(agm_ovs),
            "overlaps": [o.serialize_agm_overlap() for o in agm_ovs],
        }

    def parse_agm_request(
        self,
        spare_query: str,
        agm_at: str,
        agm_history: Optional[Sequence[str]] = None,
    ) -> AgriSpareParsedQuery:
        agm_rules = self.list_agm_rules()
        agm_lex_gen = self.current_agm_lex_gen()
        agm_amap = agm_select_best_rules(agm_rules, agm_at)
        agm_ntxt, agm_rtxt, agm_sp, agm_exp = agm_rewrite_with_spans(spare_query, agm_amap)
        # 多轮追问上下文：历史话轮按当前词典重新解析，抽取并继承规格切面。
        agm_dialog = agm_resolve_dialog_context(
            spare_query,
            agm_exp,
            list(agm_history or ()),
            agm_amap,
            agm_lex_gen,
        )
        for agm_ct in agm_dialog.agm_carry_terms:
            if agm_ct not in agm_exp:
                agm_exp.append(agm_ct)
        agm_eq = agm_build_equivalence_classes(agm_rules)
        agm_ovs = agm_detect_rule_overlaps(agm_rules)
        return AgriSpareParsedQuery(
            spare_query=spare_query,
            agm_norm_query=agm_ntxt,
            agm_rewritten_query=agm_rtxt,
            agm_lex_gen=agm_lex_gen,
            agm_spans=tuple(agm_sp),
            agm_terms=tuple(agm_exp),
            agm_equiv_map=agm_eq,
            agm_overlaps=tuple(agm_ovs),
            agm_carryover=agm_dialog.agm_carry_terms,
            agm_dialog=agm_dialog,
        )
