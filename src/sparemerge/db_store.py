"""农机配件同款归并去重索引 SQLite WAL 持久化存储层。"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Dict, Optional, Tuple

DEFAULT_AGM_DB_REL = Path("data/sparemerge_ledger.sqlite3")
AGM_EDITION_SLOTS: Tuple[str, ...] = ("lexicon", "catalog", "restriction", "telemetry")


def resolve_agm_db_path(explicit_path: Optional[str] = None) -> Path:
    """按参数与环境变量 SPAREMERGE_DB_PATH 解析 SQLite 数据库文件路径。"""
    raw_path = explicit_path or os.environ.get("SPAREMERGE_DB_PATH", "").strip()
    if raw_path:
        return Path(raw_path).expanduser()
    return DEFAULT_AGM_DB_REL


def _build_agm_schema_statements() -> Tuple[str, ...]:
    """构造农机配件同款归并去重索引所需的 9 张业务与版本台账表 DDL。"""
    return (
        """
        CREATE TABLE IF NOT EXISTS agm_edition_ledger (
            agm_domain_slot TEXT PRIMARY KEY,
            agm_generation INTEGER NOT NULL,
            agm_updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS agm_lexicon_rules (
            agm_rule_id TEXT PRIMARY KEY,
            agm_alias_src TEXT NOT NULL,
            agm_canon_dst TEXT NOT NULL,
            agm_rule_prio INTEGER NOT NULL,
            agm_equiv_grp TEXT NOT NULL,
            agm_eff_start TEXT NOT NULL,
            agm_eff_end TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS agm_active_spares (
            spare_id TEXT PRIMARY KEY,
            spare_title TEXT NOT NULL,
            machine_model TEXT NOT NULL,
            spare_code TEXT NOT NULL,
            spare_tags_json TEXT NOT NULL,
            defect_ppm REAL NOT NULL,
            agm_base_score REAL NOT NULL,
            spare_exp_pos INTEGER NOT NULL,
            spare_is_new INTEGER NOT NULL,
            agm_win_start TEXT NOT NULL,
            agm_win_end TEXT NOT NULL,
            spare_meta_json TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS agm_staged_spares (
            agm_batch_id TEXT NOT NULL,
            spare_id TEXT NOT NULL,
            agm_snapshot_json TEXT NOT NULL,
            agm_updated_at TEXT NOT NULL,
            PRIMARY KEY (agm_batch_id, spare_id)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS agm_catalog_snapshots (
            agm_generation INTEGER PRIMARY KEY,
            agm_source_action TEXT NOT NULL,
            agm_updated_at TEXT NOT NULL,
            agm_snapshot_json TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS agm_restriction_rules (
            spare_id TEXT NOT NULL,
            agm_block_reason TEXT NOT NULL,
            agm_win_start TEXT NOT NULL,
            agm_win_end TEXT NOT NULL,
            agm_is_blocked INTEGER NOT NULL,
            PRIMARY KEY (spare_id, agm_win_start)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS agm_telemetry_feed (
            spare_id TEXT NOT NULL,
            agm_obs_val REAL NOT NULL,
            agm_obs_unit TEXT NOT NULL,
            agm_schema_ver TEXT NOT NULL,
            agm_sampled_at TEXT NOT NULL,
            agm_arrived_at TEXT NOT NULL,
            agm_exp_arm TEXT NOT NULL,
            agm_arm_impr INTEGER NOT NULL,
            agm_arm_fail INTEGER NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS agm_issued_receipts (
            agm_receipt_id TEXT PRIMARY KEY,
            agm_issued_at TEXT NOT NULL,
            agm_query_text TEXT NOT NULL,
            agm_outcome_code TEXT NOT NULL,
            agm_editions_json TEXT NOT NULL,
            agm_edition_digest TEXT NOT NULL,
            agm_result_ids_json TEXT NOT NULL,
            agm_feedback_cnt INTEGER NOT NULL DEFAULT 0
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS agm_runtime_state (
            agm_state_key TEXT PRIMARY KEY,
            agm_state_json TEXT NOT NULL,
            agm_updated_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_agm_tel_item ON agm_telemetry_feed (spare_id, agm_sampled_at)",
        "CREATE INDEX IF NOT EXISTS idx_agm_rest_item ON agm_restriction_rules (spare_id, agm_is_blocked)",
    )


class SupplyDedupLedger:
    """管理农机配件同款归并去重索引的 SQLite WAL 连接、表结构初始化与状态统计。"""

    def __init__(self, db_path: Path) -> None:
        self.agm_db_path = Path(db_path)
        self.agm_db_path.parent.mkdir(parents=True, exist_ok=True)
        self._agm_conn: sqlite3.Connection = sqlite3.connect(
            str(self.agm_db_path),
            check_same_thread=False,
            timeout=15.0,
        )
        self._agm_conn.execute("PRAGMA journal_mode=WAL")
        self._agm_conn.execute("PRAGMA synchronous=NORMAL")
        self._agm_conn.execute("PRAGMA foreign_keys=ON")
        self._agm_conn.execute("PRAGMA busy_timeout=5000")
        self.initialize_agm_schema()

    @property
    def connection(self) -> sqlite3.Connection:
        return self._agm_conn

    def initialize_agm_schema(self, init_at: str = "2026-12-01T00:00:00Z") -> None:
        with self._agm_conn:
            for ddl_sql in _build_agm_schema_statements():
                self._agm_conn.execute(ddl_sql)
            for slot_name in AGM_EDITION_SLOTS:
                self._agm_conn.execute(
                    "INSERT OR IGNORE INTO agm_edition_ledger (agm_domain_slot, agm_generation, agm_updated_at) VALUES (?, ?, ?)",
                    (slot_name, 1, init_at),
                )

    def fetch_agm_counts(self) -> Dict[str, int]:
        """返回关键表当前记录数，用于健康检查与运维巡检。"""
        table_map = {
            "lexicon_rules": "agm_lexicon_rules",
            "spares": "agm_active_spares",
            "staged_rows": "agm_staged_spares",
            "snapshots": "agm_catalog_snapshots",
            "restrictions": "agm_restriction_rules",
            "telemetry_points": "agm_telemetry_feed",
            "receipts": "agm_issued_receipts",
        }
        counts: Dict[str, int] = {}
        for label, tbl_name in table_map.items():
            row = self._agm_conn.execute(f"SELECT COUNT(1) FROM {tbl_name}").fetchone()
            counts[label] = int(row[0]) if row else 0
        return counts

    def read_agm_journal_mode(self) -> str:
        row = self._agm_conn.execute("PRAGMA journal_mode").fetchone()
        return str(row[0]).lower() if row else "unknown"

    def close(self) -> None:
        if self._agm_conn is not None:
            self._agm_conn.close()
