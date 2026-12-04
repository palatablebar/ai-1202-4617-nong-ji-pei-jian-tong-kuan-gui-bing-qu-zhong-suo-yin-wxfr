"""端到端集成测试：覆盖 HTTP API、CLI 子命令、乐观锁、回滚、陈旧回执 409 与重启持久化。"""

from __future__ import annotations

import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Dict, Tuple

from sparemerge.cli import run_agm_cli
from sparemerge.db_store import SupplyDedupLedger
from sparemerge.http_app import create_agm_http_server
from sparemerge.pipeline import SpareMergePipeline
from sparemerge.seed_loader import load_agm_baseline_seed


class TestAgriSpareEndToEnd(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "sparemerge_e2e.sqlite3"
        self.store = SupplyDedupLedger(self.db_path)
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

    def test_http_healthz_routes_and_query(self) -> None:
        st, hz = self._http("GET", "/healthz")
        self.assertEqual(st, 200)
        self.assertEqual(hz["status"], "ok")
        self.assertEqual(hz["journal_mode"], "wal")

        st, rt = self._http("GET", "/routes")
        self.assertEqual(st, 200)
        self.assertGreaterEqual(len(rt["routes"]), 10)

        st, qr = self._http(
            "POST",
            "/api/v1/clusters",
            {'text': '收割机拨禾指 76mm', 'at': '2026-12-02T10:00:00Z', 'zone': '4LZ-8型'},
        )
        self.assertEqual(st, 200)
        self.assertGreaterEqual(len(qr["canonical_spares"]), 1)
        self.assertTrue(bool(qr["receipt"]["receipt_id"]))

    def test_http_stage_publish_restore_and_conflict(self) -> None:
        rows = [{'item_id': 'AGM-1707', 'title': '联合收割机双联切割动刀片 76mm 粗齿耐磨覆层', 'zone': '4LZ-8型', 'code': 'BLD-76-COAT', 'tags': ['联合收割机双联切割动刀片', '76mm', '粗齿', '覆层'], 'base_metric': 95.0, 'base_score': 0.92, 'exposure_pos': 2, 'is_new': True, 'cluster_hint': 'BLD76', 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}, {'item_id': '', 'title': '缺供应商编码脏配件', 'zone': '4LZ-8型', 'code': '', 'tags': [], 'base_metric': -50.0, 'base_score': 0.1}]
        st, stg = self._http("POST", "/api/v1/catalog/stage", {"batch_id": "e2e-b1", "rows": rows, "at": "2026-12-02T11:00:00Z"})
        self.assertEqual(st, 200)
        self.assertEqual(stg["accepted_count"], 1)
        self.assertEqual(len(stg["rejected"]), 1)

        st_bad, _ = self._http("POST", "/api/v1/catalog/publish", {"batch_id": "e2e-b1", "expected_generation": 9, "at": "2026-12-02T11:01:00Z"})
        self.assertEqual(st_bad, 409)

        st_ok, pub = self._http("POST", "/api/v1/catalog/publish", {"batch_id": "e2e-b1", "expected_generation": 1, "at": "2026-12-02T11:02:00Z"})
        self.assertEqual(st_ok, 200)
        self.assertEqual(pub["generation"], 2)

        st_res, rest = self._http("POST", "/api/v1/catalog/restore", {"target_generation": 1, "expected_generation": 2, "at": "2026-12-02T11:03:00Z"})
        self.assertEqual(st_res, 200)
        self.assertEqual(rest["generation"], 3)

    def test_http_stale_receipt_returns_409_and_reload_persists(self) -> None:
        st, qr = self._http("POST", "/api/v1/clusters", {'text': '收割机拨禾指 76mm', 'at': '2026-12-02T10:00:00Z', 'zone': '4LZ-8型'})
        self.assertEqual(st, 200)
        rid = qr["receipt"]["receipt_id"]

        st_v1, v1 = self._http("GET", f"/api/v1/receipts/{rid}")
        self.assertEqual(st_v1, 200)
        self.assertTrue(v1["valid"])

        self._http(
            "POST",
            "/api/v1/lexicon",
            {
                "rule_id": "L-E2E-01",
                "source": "联调别名",
                "canonical": "联调规范词",
                "priority": 15,
                "equiv_group": "e2e-grp",
                "at": "2026-12-02T11:10:00Z",
            },
        )
        st_fb, fb = self._http("POST", f"/api/v1/receipts/{rid}/feedback", {"note": "stale", "at": "2026-12-02T11:11:00Z"})
        self.assertEqual(st_fb, 409)
        self.assertFalse(fb["check"]["valid"])

    def test_http_restriction_survives_restore(self) -> None:
        rows = [{'item_id': 'AGM-1707', 'title': '联合收割机双联切割动刀片 76mm 粗齿耐磨覆层', 'zone': '4LZ-8型', 'code': 'BLD-76-COAT', 'tags': ['联合收割机双联切割动刀片', '76mm', '粗齿', '覆层'], 'base_metric': 95.0, 'base_score': 0.92, 'exposure_pos': 2, 'is_new': True, 'cluster_hint': 'BLD76', 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}]
        self._http("POST", "/api/v1/catalog/stage", {"batch_id": "e2e-b2", "rows": rows, "at": "2026-12-02T11:00:00Z"})
        self._http("POST", "/api/v1/catalog/publish", {"batch_id": "e2e-b2", "expected_generation": 1, "at": "2026-12-02T11:01:00Z"})
        self._http(
            "POST",
            "/api/v1/restrictions",
            {
                "item_id": "AGM-1701",
                "reason": "AGM_E2E_HOLD",
                "win_start": "2026-01-01T00:00:00Z",
                "win_end": "2027-01-01T00:00:00Z",
                "suspended": True,
                "at": "2026-12-02T11:02:00Z",
            },
        )
        self._http("POST", "/api/v1/catalog/restore", {"target_generation": 1, "expected_generation": 2, "at": "2026-12-02T11:03:00Z"})
        st, qr = self._http("POST", "/api/v1/clusters", {'text': '收割机拨禾指 76mm', 'at': '2026-12-02T10:00:00Z', 'zone': '4LZ-8型'})
        self.assertEqual(st, 200)
        returned_ids = {item["spare_id"] for item in qr["canonical_spares"]}
        self.assertNotIn("AGM-1701", returned_ids)

    def test_cli_status_query_and_dirty_demo(self) -> None:
        cli_db = str(Path(self._tmp.name) / "cli_demo.sqlite3")
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = run_agm_cli(["--db", cli_db, "status"])
        self.assertEqual(rc, 0)
        st_data = json.loads(buf.getvalue())
        self.assertEqual(st_data["editions"]["catalog"], 1)

        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            rc2 = run_agm_cli(["--db", cli_db, "demo-dirty"])
        self.assertEqual(rc2, 0)
        dirty_out = json.loads(buf2.getvalue())
        self.assertGreaterEqual(len(dirty_out["stage_isolation"]["rejected"]), 1)

    def test_archetype_specific_flow(self) -> None:
        if "dedup" == "experiment":
            late_q = dict({'text': '收割机拨禾指 76mm', 'at': '2026-12-02T10:00:00Z', 'zone': '4LZ-8型'})
            late_q["at"] = "2026-12-02T20:00:00Z"
            st, qr = self._http("POST", "/api/v1/clusters", late_q)
            self.assertEqual(st, 200)
            self.assertTrue(qr["breaker_tripped"])
            self.assertEqual(qr["experiment_arm"], "control")
        elif "dedup" == "dialog_rag":
            revoked_q = dict({'text': '收割机拨禾指 76mm', 'at': '2026-12-02T10:00:00Z', 'zone': '4LZ-8型'})
            revoked_q["user_id"] = "guest-expired"
            st, qr = self._http("POST", "/api/v1/clusters", revoked_q)
            self.assertEqual(st, 200)
            self.assertEqual(len(qr["canonical_spares"]), 0)
            self.assertTrue(bool(qr["grounded_answer"]))
        else:
            st, ed = self._http("GET", "/api/v1/editions")
            self.assertEqual(st, 200)
            self.assertEqual(ed["editions"]["lexicon"], 1)

    def test_reopen_store_persists_editions_and_receipts(self) -> None:
        st, qr = self._http("POST", "/api/v1/clusters", {'text': '收割机拨禾指 76mm', 'at': '2026-12-02T10:00:00Z', 'zone': '4LZ-8型'})
        self.assertEqual(st, 200)
        rid = qr["receipt"]["receipt_id"]
        reopened = SupplyDedupLedger(self.db_path)
        try:
            pipe2 = SpareMergePipeline(reopened)
            chk = pipe2.verify_agm_receipt(rid)
            self.assertTrue(chk["valid"])
        finally:
            reopened.close()

    def test_http_bad_request_and_not_found_handled(self) -> None:
        st404, _ = self._http("GET", "/api/v1/does-not-exist")
        self.assertEqual(st404, 404)
        st400, _ = self._http("POST", "/api/v1/catalog/stage", {"batch_id": "bad", "rows": "not-a-list"})
        self.assertEqual(st400, 400)


if __name__ == "__main__":
    unittest.main()
