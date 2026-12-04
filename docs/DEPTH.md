# 农机配件同款归并去重索引架构与工程深度登记

- **所属领域**：AI/ML — 搜索与推荐（近似重复候选聚类归并与主条择优）
- **服务角色**：面向农机配件供应链目录专员，承接多供应商重复上报的农机易损件目录条目并输出经等价类归并并选定权威主料号的精简检索索引
- **运行依赖**：Python 3.11 纯标准库（零第三方依赖），持久化基于 SQLite WAL 与原子 JSON 导出
- **跨模块版本传播**：词典（lexicon）、目录（catalog）、限制/授权（restriction）、遥测（telemetry）四维世代号经 SQLite 台账单调推进，并在回执核验与反馈提交时严格校对

## 功能模块

| 编号 | 模块名称 | 职责摘要 | 核心文件 | 验证测试 |
| --- | --- | --- | --- | --- |
| M1 | 配件文本归一与切词 | 规整全半角型号符号并保留用于主条核验的字符偏移。 | `src/sparemerge/part_tokenizer/contracts.py`, `src/sparemerge/part_tokenizer/shingle_norm.py`, `src/sparemerge/part_tokenizer/service.py` | `tests/test_part_tokenizer.py` |
| M2 | 多商供货增量与回滚 | 隔离缺供应商编码的坏行并按乐观锁签发合并前目录。 | `src/sparemerge/supplier_catalog/contracts.py`, `src/sparemerge/supplier_catalog/feed_staging.py`, `src/sparemerge/supplier_catalog/service.py` | `tests/test_supplier_catalog.py` |
| M3 | 召回停售批次拦截 | 在聚类与召回前剔除质量通报停售或超期保质配件。 | `src/sparemerge/recall_ban_gate/contracts.py`, `src/sparemerge/recall_ban_gate/defect_block.py`, `src/sparemerge/recall_ban_gate/service.py` | `tests/test_recall_ban_gate.py` |
| M4 | 字符指纹与近似匹配 | 计算字符 shingle Jaccard 相似度并做双路检索与置换不变核验。 | `src/sparemerge/shingle_matcher/contracts.py`, `src/sparemerge/shingle_matcher/near_dedup.py`, `src/sparemerge/shingle_matcher/service.py` | `tests/test_shingle_matcher.py` |
| M5 | 退换货双时点质检 | 读取双时点合规的不良率读数作为权威主条择优依据。 | `src/sparemerge/quality_signals/contracts.py`, `src/sparemerge/quality_signals/return_feed.py`, `src/sparemerge/quality_signals/service.py` | `tests/test_quality_signals.py` |
| M6 | 顺序无关等价类归并 | 使用顺序无关并查集归并同款候选并按确定性规则选定主料号。 | `src/sparemerge/canonical_merger/contracts.py`, `src/sparemerge/canonical_merger/union_elect.py`, `src/sparemerge/canonical_merger/service.py` | `tests/test_canonical_merger.py` |
| M7 | 归并索引回执与审计 | 记录主从料号映射与版本指纹，源目录变更后拒用旧索引回执。 | `src/sparemerge/merge_audit/contracts.py`, `src/sparemerge/merge_audit/cluster_proof.py`, `src/sparemerge/merge_audit/service.py` | `tests/test_merge_audit.py` |
| M1-D | 多轮追问规格上下文归并 | 从历史话轮按现行词典重解析并抽取尺寸/描述词切面，同轴覆盖继承；规格闸门硬过滤、停售尺寸配额留空且不跨尺寸回填。 | `src/sparemerge/part_tokenizer/dialog.py`, `src/sparemerge/dialog_context.py` | `tests/test_dialog_followup.py` |

## 深度陷阱登记表

| 陷阱编号 | 业务边界与故障场景 | 处理位置 | 验证测试 |
| --- | --- | --- | --- |
| TRAP-19 | 禁售与授权有效窗口严格按左闭右开 [start, end) 判定，起止边界不误放也不误杀 | `src/sparemerge/recall_ban_gate/defect_block.py` | `tests/test_recall_ban_gate.py::TestAgriSpareRestriction::test_half_open_window_boundary` |
| TRAP-22 | 词典同义等价组按对称关系归并，并对生效窗口重叠且映射冲突的规则发出告警 | `src/sparemerge/part_tokenizer/shingle_norm.py` | `tests/test_part_tokenizer.py::TestAgriSpareLexicon::test_equivalence_and_overlap_detection` |
| TRAP-23 | 目录发布与回滚校验预期世代号（乐观锁），冲突返回冲突异常，回滚时世代继续单调递增 | `src/sparemerge/supplier_catalog/service.py` | `tests/test_supplier_catalog.py::TestAgriSpareCatalog::test_optimistic_lock_and_monotonic_restore` |
| TRAP-26 | 回执与审计快照经临时文件刷盘后原子替换写入，服务重启后可完整回读状态 | `src/sparemerge/merge_audit/cluster_proof.py` | `tests/test_merge_audit.py::TestAgriSpareAudit::test_atomic_receipt_export_and_reload` |
| TRAP-35 | 回执绑定词典/目录/限制/遥测四维世代摘要，任一上游变更后沿用旧回执立即拦截 | `src/sparemerge/merge_audit/service.py` | `tests/test_merge_audit.py::TestAgriSpareAudit::test_stale_receipt_rejected_after_mutation` |
| TRAP-42 | 结合词条倒排与代码编码双路召回并采用倒数秩融合（RRF）生成稳定候选集 | `src/sparemerge/shingle_matcher/near_dedup.py` | `tests/test_shingle_matcher.py::TestAgriSpareRecall::test_dual_channel_rrf_fusion` |
| TRAP-43 | 禁售/停权规则独立于目录快照持久化，目录回滚至旧世代后不会复活已禁售项 | `src/sparemerge/recall_ban_gate/service.py` | `tests/test_recall_ban_gate.py::TestAgriSpareRestriction::test_restriction_survives_catalog_restore` |
| TRAP-45 | 严格匹配无命中时按预设层级记录放宽轨迹或返回明确零结果/拒答状态码 | `src/sparemerge/shingle_matcher/near_dedup.py` | `tests/test_shingle_matcher.py::TestAgriSpareRecall::test_zero_result_or_relaxation_trace` |
| TRAP-50 | 监测实验分组流量配比偏斜（SRM）及异常失败率，超阈值立即触发护栏告警与熔断 | `src/sparemerge/quality_signals/return_feed.py` | `tests/test_quality_signals.py::TestAgriSpareTelemetry::test_srm_guardrail_breach_detection` |
| TRAP-52 | 相近同款或重复候选项按主标识归并展示，并保留被归并成员列表供核查 | `src/sparemerge/canonical_merger/union_elect.py` | `tests/test_canonical_merger.py::TestAgriSpareRanker::test_dedup_or_ranking_members` |
| TRAP-54 | 脏查询、空白字符或过期凭据进入请求链时优雅退化并返回清晰可观测状态，不崩溃 | `src/sparemerge/part_tokenizer/service.py` | `tests/test_part_tokenizer.py::TestAgriSpareLexicon::test_dirty_query_graceful_degradation` |
| TRAP-55 | 多轮短追问省略尺寸时从历史继承规格并仍按同款归并；本轮明确改报尺寸后旧尺寸料号硬排除；沿用尺寸仅剩停售件时 `AGM_DIALOG_SPEC_UNAVAILABLE` 配额留空、禁止跨尺寸回填；历史话轮必须按查询时现行词典重解析，规则更新后旧词义不冻结 | `src/sparemerge/part_tokenizer/dialog.py`, `src/sparemerge/dialog_context.py`, `src/sparemerge/pipeline.py` | `tests/test_dialog_followup.py::TestAgriSpareDialogFollowup` |
