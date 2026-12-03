# Changelog

## v0.2 — 2026-12-03

**Breaking：控制面表结构变更，需要 `python -m syncguard init --job ... --force` 重建。**

- **R1 覆盖前镜像**：UPSERT 前把将被覆盖的旧行写入 `ctl_before_image`；回滚改为「删除本批 + 还原旧值」，
  被更晚批次覆盖的行计入 `conflicts` 并跳过。`engine.rollback()` 返回值由 `int` 改为 `{deleted, restored, conflicts}`。
- **R2 对账重写**：L3/L4 改为按主键流式归并（内存 O(1)）；PG 侧使用服务端游标（named cursor）。
  新增 `content_mismatch`；`source_hashes` / `target_hashes` 改为"参与归并的行数"口径。
- **R3 多进程**：`ctl_shard.worker` + `claim_shard` 抢占；新增 `run --workers N`。
- **R4 数据质量**：新增 `syncguard/quality.py`、`ctl_quality` 表、CLI `quality`、看板 `/quality`。
  支持 `not_null` / `domain` / `range` / `unique` 四类规则。
- **R5 可观测性**：`ctl_shard.elapsed_ms`；新增 `syncguard/metrics.py`（墙钟、吞吐、最慢分片），
  `status` 与批次详情页展示。
- **CI**：新增 `test-pg` job（`postgres:18` service），PG 用例不再只在本地跑。
- **测试**：40 个用例（35 SQLite + 5 PG）。
## v0.1 — 2026-12-02

首个公开版本，完成"不丢、不重、可续跑、可追责"的最小闭环：

- **分片同步**：keyset 分页 + 按分片列范围规划分片，避免不稳定排序导致的断点漂移
- **崩溃恢复**：每分片两个提交点（数据提交 / 检查点提交），识别"数据已落库但检查点未写"的未知状态分片，按写模式清理残行或直接重写
- **行级批次标识**：`_batch_id` / `_shard_no` / `_row_hash` / `_loaded_at`，支持按批次定位与回滚
- **四层对账**：L1 提交状态 / L2 行数 / L3 主键多重集 / L4 内容指纹；L3、L4 采用目标端全表口径，可抓跨批次重复
- **数据标准**：4 套国标码表、13 个字段的"有国标 / 院内自定义"判定、标准化视图、PASS/WARN/FAIL 三档校验
- **数仓目录**：元数据快照与结构漂移检测（加列/删列/改类型/加表/删表）
- **可视化看板**：FastAPI + Jinja2，批次、对账、码表、目录四个页面
- **工程化**：22 个 SQLite 测试 + 3 个 PostgreSQL 测试，GitHub Actions 双 Python 版本 CI
- **对照实验**：6 个场景 × SQLite / PostgreSQL 18，数据见 `experiments/results/`

已知边界（单进程、无 CDC、UPSERT 覆盖 `_batch_id` 等）见 README「已知边界」一节。