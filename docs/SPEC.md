# 农机配件同款归并去重索引接口与数据契约规范

## 1. 服务定位

- **包名**：`sparemerge`
- **使用角色**：农机配件供应链目录专员
- **主业务对象**：多供应商重复上报的农机易损件目录条目
- **主业务结果**：经等价类归并并选定权威主料号的精简检索索引
- **核心指标字段**：`defect_ppm`（标准单位 `ppm`，兼容辅助单位 `pct`，换算倍率 `10000.0`）
- **业务分区字段**：`machine_model`

## 2. SQLite WAL 数据表清单

| 表名 | 角色 | 主键 / 唯一约束 |
| --- | --- | --- |
| `agm_edition_ledger` | 四维世代台账（lexicon/catalog/restriction/telemetry） | `PRIMARY KEY (agm_domain_slot)` |
| `agm_lexicon_rules` | 词典映射与生效时间窗规则 | `PRIMARY KEY (agm_rule_id)` |
| `agm_active_spares` | 在线主目录记录 | `PRIMARY KEY (spare_id)` |
| `agm_staged_spares` | 暂存待发布批次（坏行已隔离） | `PRIMARY KEY (agm_batch_id, spare_id)` |
| `agm_catalog_snapshots` | 历史目录世代全量快照 | `PRIMARY KEY (agm_generation)` |
| `agm_restriction_rules` | 禁售/停权独立约束表（不随目录回滚覆盖） | `PRIMARY KEY (spare_id, agm_win_start)` |
| `agm_telemetry_feed` | 双时点（采样/到达）遥测与实验观测流水 | 索引 `(spare_id, agm_sampled_at)` |
| `agm_issued_receipts` | 已签发回执与四维世代摘要台账 | `PRIMARY KEY (agm_receipt_id)` |
| `agm_runtime_state` | 授权凭据、Schema 版本与熔断开关状态 | `PRIMARY KEY (agm_state_key)` |

## 3. HTTP API 端点与状态码

- `GET /healthz` → `200 OK`：返回 WAL 模式、各表计数、四维世代与熔断状态。
- `GET /routes` → `200 OK`：返回全部已注册路由清单。
- `GET /api/v1/editions` → `200 OK`：返回当前四维世代号与有效 Schema。
- `GET|POST /api/v1/clusters` → `200 OK`：执行主查询，返回 `canonical_spares`、词典解析、可见性决策、召回轨迹、遥测摘要及绑定世代的 `receipt`。
- `POST /api/v1/lexicon` → `200 OK` / `400 Bad Request`：写入或更新词典规则并递增 `lexicon` 世代。
- `POST /api/v1/catalog/stage` → `200 OK`：校验待发布批次，合法行写入暂存表，非法行原样返回至 `rejected`。
- `POST /api/v1/catalog/publish` → `200 OK` / `409 Conflict`：校验 `expected_generation` 乐观锁后签发新世代。
- `POST /api/v1/catalog/restore` → `200 OK` / `409 Conflict`：按历史快照恢复主目录并继续递增目录世代号，保留独立禁售约束。
- `POST /api/v1/restrictions` / `POST /api/v1/grants` / `POST /api/v1/telemetry` → `200 OK`：分别推进 `restriction` / `telemetry` 世代。
- `GET /api/v1/receipts/<receipt_id>` → `200 OK`（有效） / `409 Conflict`（世代已漂移） / `404 Not Found`。
- `POST /api/v1/receipts/<receipt_id>/feedback` → `200 OK` / `409 Conflict`（陈旧回执拦截）。

### 3.1 多轮追问上下文契约（`/api/v1/clusters`）

- 请求体可选 `history: string[]`（时间正序，最后一条为“上一条”用户原话）；`GET /api/v1/clusters` 支持重复 `history` 查询参数；CLI 对应可重复传入 `--history`。
- 解析层（`query_analysis.dialog_context`）对每条历史话轮按**查询时点生效的词典**重新改写，并抽取规格切面：尺寸（`76mm`/`７６ｍｍ`/`76毫米` 等，归一为 mm）与描述词轴（粗齿/细齿、左弯/右弯、加厚、覆层、原厂/副厂、作物、材质等）。
- 切面合并规则：历史切面为底，本轮显式切面同轴覆盖；本轮无任何规格切面的短追问（如“替换刀片”）按 `inherit_history_facets` 完整继承上文尺寸；本轮更换描述词标记 `spec_changed`，合并约束无解时闸门退化为“仅本轮显式切面”（`gate_plan=current_only`，`relaxed_to_current_spec=true`），以识别“换一个描述词即找别的规格”。
- 目录闸门（响应顶层 `dialog.gate`）只在当前可见条目上执行硬过滤：明确改报尺寸后旧尺寸料号不进入召回与归并；沿用尺寸在可见目录中无命中（仅剩停售/窗口外条目）时返回 `outcome_code=AGM_DIALOG_SPEC_UNAVAILABLE`、`canonical_spares=[]`、`quota_allocation={}`，轨迹含 `agm:dialog:quota_left_empty_no_cross_dimension_backfill`，绝不以其他尺寸补齐；`dialog.gate.availability` 给出目标尺寸的全目录存量与停售明细。
- `quota_allocation` 在规格闸门命中时为 `{"dimension:<值>": <归并主料号数>}`（描述词退化时为 `{"<轴>:<值>": n}`），桶内计数之和等于 `canonical_spares` 条数；空配额时为 `{}`，`dialog.gate.quota_summary` 另给 `requested_limit/allocated_canonical_clusters/empty_slots/quota_left_empty`。
- 词典世代更新后，历史携带词条（`dialog_context.carryover_terms` 与各 `history_turns[].resolved_terms`）一律来自现行规则，`carry_revalidated_against_current_lexicon=true` 且 `carry_lexicon_generation` 等于当前 `lexicon` 世代；旧词义的规范词不会被冻结携带。

## 4. CLI 子命令约定

- `python3 -m sparemerge init-db [--force]`：建表并幂等装载 `sample_data/baseline_seed.json`。
- `python3 -m sparemerge status`：打印当前数据库状态与四维世代。
- `python3 -m sparemerge search-spares --query "..." [--at ...] [--zone ...]`：执行单次查询并输出结构化 JSON。
- `python3 -m sparemerge demo-dirty`：一键演示脏查询退化、零结果轨迹与坏行隔离。
- `python3 -m sparemerge stage / publish / restore / verify-receipt / feedback`：直接从终端验证目录发布、回滚与回执防漂移。
