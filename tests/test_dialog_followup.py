"""多轮追问规格上下文归并测试。

覆盖采购配件检索的五条追问契约：
1. 短追问承接上一条尺寸，结果仍按同款等价类归并；
2. 丢了上文时短查询无法锁定同款（多规格并存），而只换一个描述词可能指向别的规格；
3. 明确改报尺寸后，旧尺寸料号不得进入归并结果；
4. 沿用尺寸只剩停售件时检索配额留空，不以其他尺寸补齐；
5. 词典规则更新后，历史话轮按现行词义重解析，召回符合现行词典。
"""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Tuple

from sparemerge.db_store import SupplyDedupLedger
from sparemerge.http_app import create_agm_http_server
from sparemerge.pipeline import SpareMergePipeline
from sparemerge.seed_loader import load_agm_baseline_seed

AGM_AT = "2026-12-02T10:00:00Z"
AGM_BLADE_76_MEMBERS = {"AGM-1701", "AGM-1702", "AGM-1703"}


class TestAgriSpareDialogFollowup(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = SupplyDedupLedger(Path(self._tmp.name) / "dialog.sqlite3")
        load_agm_baseline_seed(self.store.connection)
        self.pipe = SpareMergePipeline(self.store)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def _query(self, text: str, history: List[str] | None = None, at: str = AGM_AT) -> Dict[str, Any]:
        return self.pipe.execute_agm_query(query_text=text, at=at, history=history)

    @staticmethod
    def _ids(result: Dict[str, Any]) -> List[str]:
        return [entry["spare_id"] for entry in result["canonical_spares"]]

    @staticmethod
    def _all_members(result: Dict[str, Any]) -> set[str]:
        members: set[str] = set()
        for entry in result["canonical_spares"]:
            members.update(entry.get("cluster_members", [entry["spare_id"]]))
        return members

    def test_followup_inherits_dimension_and_merges_same_model(self) -> None:
        """契约1：承接“收割机拨禾指 76mm”追问“替换刀片”，仍归并为 BLD76 同款簇。"""
        result = self._query("替换刀片", history=["收割机拨禾指 76mm"])
        self.assertEqual(result["outcome_code"], "AGM_OK")
        self.assertEqual(self._ids(result), ["AGM-1701"])
        master = result["canonical_spares"][0]
        self.assertEqual(set(master["cluster_members"]), AGM_BLADE_76_MEMBERS)
        # 停售批 AGM-1704 已被禁售闸门剔除；84mm 异规格不得泄漏。
        self.assertNotIn("AGM-1704", master["cluster_members"])
        self.assertNotIn("AGM-1706", self._all_members(result))
        dialog = result["query_analysis"]["dialog_context"]
        self.assertTrue(dialog["has_history"])
        self.assertTrue(dialog["elliptical_followup"])
        self.assertEqual(dialog["policy"], "inherit_history_facets")
        self.assertEqual(dialog["effective_dimension"], "76mm")
        self.assertEqual(dialog["effective_facets"][0]["source"], "history")
        self.assertEqual(result["quota_allocation"], {"dimension:76mm": 1})
        self.assertEqual(result["dialog"]["gate"]["gate_plan"], "merged")
        self.assertEqual(
            set(result["dialog"]["gate"]["allowed_ids"]), AGM_BLADE_76_MEMBERS
        )
        # 携带词条中必须有独立尺寸 token，保证召回侧也能命中尺寸。
        self.assertIn("76mm", result["query_analysis"]["expanded_terms"])

    def test_short_query_without_history_cannot_recover_single_model(self) -> None:
        """契约2a：没有上文时，“替换刀片”同时召回 76 与 84 两个规格，无法锁定同款。"""
        result = self._query("替换刀片")
        ids = self._ids(result)
        self.assertIn("AGM-1701", ids)
        self.assertIn("AGM-1706", ids)
        dialog = result["query_analysis"]["dialog_context"]
        self.assertFalse(dialog["has_history"])
        self.assertEqual(dialog["policy"], "plain_query")
        self.assertEqual(dialog["effective_dimension"], "")
        self.assertEqual(result["dialog"]["gate"]["gate_plan"], "none")

    def test_changed_descriptor_points_to_other_spec(self) -> None:
        """契约2b：只把粗齿换成细齿，应识别为别的规格并召回 84mm 细齿专款。"""
        result = self._query(
            "细齿的替换刀片",
            history=["联合收割机双联切割动刀片 76mm 粗齿"],
        )
        self.assertEqual(self._ids(result), ["AGM-1706"])
        self.assertNotIn("AGM-1701", self._all_members(result))
        gate = result["dialog"]["gate"]
        self.assertEqual(gate["gate_plan"], "current_only")
        self.assertTrue(gate["relaxed_to_current_spec"])
        self.assertTrue(
            any(f["facet_key"] == "tooth" and f["value"] == "细齿" for f in gate["applied_facets"])
        )
        self.assertEqual(result["quota_allocation"], {"tooth:细齿": 1})
        dialog = result["query_analysis"]["dialog_context"]
        self.assertTrue(dialog["spec_changed"])

    def test_explicit_dimension_change_excludes_old_dimension(self) -> None:
        """契约3：本轮明确改报 84mm（含中文单位）后，76mm 旧料号不得进归并结果。"""
        for current in ("84mm的呢", "换成84毫米"):
            with self.subTest(current=current):
                result = self._query(current, history=["收割机拨禾指 76mm"])
                self.assertEqual(self._ids(result), ["AGM-1706"])
                self.assertEqual(self._all_members(result), {"AGM-1706"})
                self.assertEqual(result["quota_allocation"], {"dimension:84mm": 1})
                gate = result["dialog"]["gate"]
                self.assertEqual(gate["gate_plan"], "merged")
                self.assertEqual(gate["effective_dimension"], "84mm")
                self.assertEqual(gate["allowed_ids"], ["AGM-1706"])

    def test_inherited_dimension_only_stopped_leaves_quota_empty(self) -> None:
        """契约4：沿用的 76mm 只剩停售件时配额留空，禁止用 84mm 等其他尺寸补齐。"""
        for item_id in ("AGM-1701", "AGM-1702", "AGM-1703"):
            self.pipe.set_agm_restriction(
                {
                    "item_id": item_id,
                    "reason": "AGM_STOP_SALE",
                    "win_start": "2026-01-01T00:00:00Z",
                    "win_end": "2027-01-01T00:00:00Z",
                    "suspended": True,
                },
                AGM_AT,
            )
        result = self._query("替换刀片", history=["收割机拨禾指 76mm"])
        self.assertEqual(result["canonical_spares"], [])
        self.assertEqual(result["quota_allocation"], {})
        self.assertEqual(result["outcome_code"], "AGM_DIALOG_SPEC_UNAVAILABLE")
        gate = result["dialog"]["gate"]
        self.assertTrue(gate["unavailable"])
        self.assertEqual(gate["reason_code"], "AGM_DIALOG_SPEC_UNAVAILABLE")
        self.assertEqual(gate["effective_dimension"], "76mm")
        # 不得跨尺寸回填：84mm 的 AGM-1706 与旋耕弯刀 AGM-1705 都不能出现。
        self.assertEqual(self._ids(result), [])
        self.assertNotIn("AGM-1706", [h["spare_id"] for h in result["recall"]["hits"]])
        availability = gate["availability"]
        self.assertEqual(availability["dimension"], "76mm")
        self.assertEqual(availability["catalog_match_count"], 4)
        unavailable_ids = {item["spare_id"] for item in availability["unavailable_items"]}
        self.assertEqual(unavailable_ids, {"AGM-1701", "AGM-1702", "AGM-1703", "AGM-1704"})
        self.assertTrue(result["grounded_answer"])
        trace_text = "|".join(result["recall"]["relaxation_trace"]) + "|" + "|".join(gate["trace"])
        self.assertIn("quota_left_empty_no_cross_dimension_backfill", trace_text)

    def test_lexicon_update_revalidates_carried_old_sense(self) -> None:
        """契约5：词典把“收割机拨禾指”改指向旋耕弯刀后，追问携带词义按现行词典失效重算。"""
        update = self.pipe.upsert_agm_lexicon_rule(
            {
                "rule_id": "D-01",
                "source": "收割机拨禾指",
                "canonical": "IT245 锰钢旋耕弯刀",
                "priority": 99,
                "equiv_group": "agm-tiller",
                "eff_start": "2026-01-01T00:00:00Z",
                "eff_end": "2027-01-01T00:00:00Z",
            },
            "2026-12-02T11:00:00Z",
        )
        self.assertEqual(update["lexicon_generation"], 2)
        result = self._query(
            "还有替换的吗",
            history=["收割机拨禾指"],
            at="2026-12-02T12:00:00Z",
        )
        dialog = result["query_analysis"]["dialog_context"]
        self.assertEqual(dialog["lexicon_generation"], 2)
        self.assertEqual(dialog["carry_lexicon_generation"], 2)
        self.assertTrue(dialog["carry_revalidated_against_current_lexicon"])
        turn = dialog["history_turns"][0]
        self.assertIn("锰钢旋耕弯刀", turn["rewritten_text"])
        self.assertIn("D-01", turn["applied_rule_ids"])
        carryover = result["query_analysis"]["context_carryover"]
        self.assertTrue(any("锰钢旋耕弯刀" in term for term in carryover))
        # 旧词义“联合收割机双联切割动刀片”不得再作为沿用词条携带。
        self.assertNotIn("联合收割机双联切割动刀片", carryover)
        self.assertEqual(result["receipt"]["editions"]["lexicon"], 2)
        ids = self._ids(result)
        self.assertIn("AGM-1705", ids)
        self.assertEqual(ids[0], "AGM-1705")

    def test_parser_level_carry_keeps_dimension_token(self) -> None:
        parsed = self.pipe.agm_lexicon.parse_agm_request(
            "替换刀片",
            AGM_AT,
            ["收割机拨禾指 76mm"],
        )
        self.assertIn("76mm", parsed.agm_terms)
        self.assertIsNotNone(parsed.agm_dialog)
        self.assertEqual(parsed.agm_dialog.agm_dimension, "76mm")
        serialized = parsed.serialize_agm_query()
        self.assertIn("dialog_context", serialized)
        self.assertEqual(serialized["dialog_context"]["effective_dimension"], "76mm")


class TestAgriSpareDialogHttp(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = SupplyDedupLedger(Path(self._tmp.name) / "dialog_http.sqlite3")
        load_agm_baseline_seed(self.store.connection)
        self.pipe = SpareMergePipeline(self.store)
        self.server = create_agm_http_server("127.0.0.1", 0, self.pipe)
        self.port = int(self.server.server_address[1])
        self._thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self._thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self._thread.join(timeout=2.0)
        self.store.close()
        self._tmp.cleanup()

    def _http(self, method: str, path: str, body: Dict[str, Any] | None = None) -> Tuple[int, Dict[str, Any]]:
        url = f"http://127.0.0.1:{self.port}{path}"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                return int(resp.status), json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            return int(err.code), json.loads(err.read().decode("utf-8"))

    def test_post_history_followup_merges_same_model(self) -> None:
        status, body = self._http(
            "POST",
            "/api/v1/clusters",
            {"query": "替换刀片", "history": ["收割机拨禾指 76mm"], "at": AGM_AT},
        )
        self.assertEqual(status, 200)
        self.assertEqual([e["spare_id"] for e in body["canonical_spares"]], ["AGM-1701"])
        self.assertEqual(body["quota_allocation"], {"dimension:76mm": 1})
        self.assertEqual(body["dialog_context"]["effective_dimension"], "76mm")
        self.assertTrue(body["receipt"]["receipt_id"])

    def test_get_history_repeated_params_applies_context(self) -> None:
        query = urllib.parse.urlencode(
            {"q": "替换刀片", "at": AGM_AT, "history": ["收割机拨禾指 76mm"]},
            doseq=True,
        )
        with urllib.request.urlopen(
            f"http://127.0.0.1:{self.port}/api/v1/clusters?{query}", timeout=5.0
        ) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        self.assertEqual([e["spare_id"] for e in body["canonical_spares"]], ["AGM-1701"])

    def test_http_empty_quota_when_inherited_dimension_stopped(self) -> None:
        for item_id in ("AGM-1701", "AGM-1702", "AGM-1703"):
            status, _ = self._http(
                "POST",
                "/api/v1/restrictions",
                {
                    "item_id": item_id,
                    "reason": "AGM_STOP_SALE",
                    "win_start": "2026-01-01T00:00:00Z",
                    "win_end": "2027-01-01T00:00:00Z",
                    "suspended": True,
                    "at": AGM_AT,
                },
            )
            self.assertEqual(status, 200)
        status, body = self._http(
            "POST",
            "/api/v1/clusters",
            {"query": "替换刀片", "history": ["收割机拨禾指 76mm"], "at": AGM_AT},
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["canonical_spares"], [])
        self.assertEqual(body["quota_allocation"], {})
        self.assertEqual(body["outcome_code"], "AGM_DIALOG_SPEC_UNAVAILABLE")
        self.assertTrue(body["dialog"]["gate"]["unavailable"])
        self.assertTrue(body["grounded_answer"])


if __name__ == "__main__":
    unittest.main()
