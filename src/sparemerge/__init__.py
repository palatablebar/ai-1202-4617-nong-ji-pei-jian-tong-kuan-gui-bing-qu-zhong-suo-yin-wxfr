"""农机配件同款归并去重索引后端服务包。"""

from sparemerge.db_store import SupplyDedupLedger, resolve_agm_db_path
from sparemerge.pipeline import SpareMergePipeline
from sparemerge.seed_loader import load_agm_baseline_seed, load_agm_dirty_bundle

PACKAGE_NAME = "sparemerge"
SERVICE_TITLE = "农机配件同款归并去重索引"
DEFAULT_PORT = 18256
DEFAULT_ENDPOINT = "/api/v1/clusters"
METRIC_FIELD = "defect_ppm"
METRIC_UNIT = "ppm"
ALT_METRIC_UNIT = "pct"
ZONE_FIELD = "machine_model"
ARCHETYPE_MODE = "dedup"
RESULT_COLLECTION_KEY = "canonical_spares"


def describe_agm_package() -> dict[str, object]:
    """返回服务包元信息，便于自检与路由清单核对。"""
    return {
        "package": PACKAGE_NAME,
        "title": SERVICE_TITLE,
        "port": DEFAULT_PORT,
        "endpoint": DEFAULT_ENDPOINT,
        "metric": METRIC_FIELD,
        "unit": METRIC_UNIT,
        "zone_field": ZONE_FIELD,
        "mode": ARCHETYPE_MODE,
    }


__all__ = [
    "ARCHETYPE_MODE",
    "DEFAULT_ENDPOINT",
    "DEFAULT_PORT",
    "METRIC_FIELD",
    "METRIC_UNIT",
    "PACKAGE_NAME",
    "RESULT_COLLECTION_KEY",
    "SERVICE_TITLE",
    "ZONE_FIELD",
    "SupplyDedupLedger",
    "SpareMergePipeline",
    "describe_agm_package",
    "load_agm_baseline_seed",
    "load_agm_dirty_bundle",
    "resolve_agm_db_path",
]
