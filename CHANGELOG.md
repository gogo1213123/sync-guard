# Changelog

## v4.0.1 — 2026-12-31

权限修正：操作员（operator）本来就能建 / 跑作业、配映射和调度，却连一个数据库连接都建不了（新建 / 删除连接只有管理员能做）—— 这不叫「操作员」。现在操作员也能管本机连接；「仅管理员可见（测试库）」仍然只归管理员。

权限修正

- `POST /api/v1/connections`、`DELETE /api/v1/connections/{name}`：要求从 `admin` 放宽到 `operator`（只读 viewer 仍然 403）
- 操作员建的连接 `admin_only` 一律 False（这个标记只有管理员能设；非管理员传了也忽略）
- 非管理员不能通过接口写仓库内连接档案（`store=repo` → 403，只能 `store=local` 存本机）
- 非管理员按名覆盖 / 删除「仅管理员可见」的连接 → 404（当作不存在）
- 前端「数据连接」页：「新建连接」「删除」按钮由「需要管理员权限」改成「需要操作员及以上权限」；「仅管理员可见（测试库）」勾选只对管理员显示

调整后的权限表

| 能力 | viewer 只读 | operator 操作员 | admin 管理员 |
|---|---|---|---|
| 看数据 / 查询 / 报表 | ✅ | ✅ | ✅ |
| 作业、映射、调度、规则表、质量、对账、任务 | ❌ | ✅ | ✅ |
| 连接：新建 / 测试 / 删除（本机档案） | ❌ | ✅ | ✅ |
| 「仅管理员可见（测试库）」连接 | ❌ | ❌ | ✅ |
| 用户管理（建号 / 改角色 / 重置密码 / 启停） | ❌ | ❌ | ✅ |

测试

- `tests/test_api_v1.py`：`test_create_connection_requires_admin` → `test_create_connection_requires_operator`（只读 403 / 操作员 201）；新增 `test_operator_manages_connections_but_not_admin_only`；全量 **264 passed / 2 skipped**

## v4.0.0 — 2026-12-31

「每个账号之间的东西应该互相独立」：**账号工作区** —— 账号自己的东西全部按账号分目录 / 分归属，换个账号登录不再看到别人的作业、工作台、调度、任务、规则表、运行记录。

不兼容变更

- 状态文件按账号分目录：`SYNCGUARD_HOME/users/<账号>/` 下放 `jobs/`（作业 + 映射规格）、`runs/`（新建作业的默认 run_dir）、`studio.json`、`scheduler.json`、`tasks.json`、`task_logs/`、`std_tables.json`、`rule_tables/`、`tmp/`；账号之间互不相干
- 升级自动迁移：`run_web.py` 启动时 `workspace.migrate_legacy()` 把 v3.x 的 `SYNCGUARD_HOME` 根下共享数据整体搬进 `admin` 工作区（只迁一次，标记 `users/.legacy_migrated.json`）；`runs/` 不动（老作业 YAML 里 `run_dir` 指向它）
- `ctl_batch` 增加 `owner` 列（老库 `ensure_control()` 自动补列并提示属主 SQL）：批次归属账号；升级前的老批次 `owner` 为空、仍可见
- 账号名规则收紧：`auth.create_user` 只允许 `[A-Za-z0-9_.-]{2,32}`（与用户管理 API 一致）—— 工作区目录名直接用账号名
- CLI：`spec` / `schedule` 增加 `--user`（也可 `SYNCGUARD_USER`；只有一个启用账号时自动取它）

新功能

- 新增 `syncguard/workspace.py`：账号工作区路径（`user_root` / `user_path` / `state_key`）+ 旧数据迁移（`legacy_owner` / `migrate_legacy`）
- Web API 全部按登录账号取工作区：`/jobs*`、`/mapping*`、`/mappings*`、`/studio`、`/schedules*`、`/std-tables*`、`/tasks*`、`/metadata/lineage`、`/layers`；`taskq` / `scheduler` / `stdtables` 都加了 `owner` 参数（默认 None 走旧路径，兼容 CLI / 老测试）
- 调度后台线程 `scheduler.loop()` 改成逐账号检查（`run_due_all`）；定时跑出来的批次 `owner` = 该账号
- `ctl_batch.owner`：`control.create_batch / latest_batch / last_committed_rows` 加 `owner`；`engine.job_lock` 的 key 带账号（不同账号的同名作业互不阻塞）；`/runs` 只列自己的批次，`/runs/{id}`、`/runs/{id}/reconcile` 别人的批次 → 404；`_heal_stale_running` 只收当前账号的卡死批次
- 顺手补漏：新建 / 编辑作业与映射时也校验 `admin_only` 连接（此前非管理员只是列表看不到，按名引用还能过）
- 前端文案更新为账号工作区路径（Guide / Mapping / Studio）

测试

- 新增 `tests/test_user_isolation.py`（4 条）：旧数据迁移 + 账号名规则、工作台 / 标准表隔离、同名作业的作业 / 调度 / 批次隔离、任务队列隔离
- `tests/test_api_v1.py` / `tests/test_taskq.py` 适配按账号路径；全量 **263 passed / 2 skipped**

## v3.1.0 — 2026-12-31

「测试库」只给管理员看：连接档案加 `admin_only`；README 写入另一台机器跑的 2000 万行验证。

新功能

- 连接档案 `admin_only`（仅管理员可见 · 测试库）：`connstore.Profile.admin_only`（`connections.yaml` 写 `admin_only: true`）；`GET /api/v1/connections` 对非 admin 角色过滤掉这些连接；`/connections/{name}/test|columns|tables` 与 `/query/*`（`_query_dsn`）对非 admin 视为「找不到连接」(404)；`POST /connections` 接受 `admin_only`；`conn add --admin-only`；`Connections.vue` 来源列加「仅管理员」标 + 新建连接表单加「仅管理员可见（测试库）」勾选
- 仓库 demo 连接（`demo_pg_src` / `demo_pg_dst`）标成 `admin_only: true`；本机 `syncguard_src` / `syncguard_dst` 也标上（备份 `connections.yaml.bak-adminonly`）→ 非管理员看到的只剩实际部署用的连接

文档

- README 新增「2000 万行验证（v3.0.2 实测）」：20,000,000 行 / 21 字段 / 200 分片 / 4 worker，802.965 秒（24,907 行/秒），四层对账全 PASS；66 万行脏数据全部被质量规则抓住（4 FAIL + 1 WARN，与注入量逐条相等）

测试

- `tests/test_api_v1.py` 新增 `test_connections_admin_only_hidden_from_non_admin`；全量 **259 passed / 2 skipped**

## v3.0.2 — 2026-12-30

补审查里最后一条和「数据正确性」相关的中级缺口：同一作业没有单实例锁 —— 两批同时跑同一个作业会互相覆盖写同一张目标表，而对账 L3/L4 用全表口径照样 PASS。

数据正确性

- 新增 `engine.job_lock()`：`pg_try_advisory_lock(hashtext('syncguard:' || job))` 会话级 advisory lock（跨进程 / 跨客户端都生效）—— `run()`（worker=None）与 `run_parallel()` 的父进程先拿锁；拿不到抛 `JobBusy`「同一作业已有批次在运行（批次 xxx）：<job>」，连批次都不建；`finally` 里 `pg_advisory_unlock` + 关连接（崩溃 / hard-exit 时 PG 会随会话断开放锁）
- 多进程的 worker 子进程不重复拿锁（各是独立会话；锁在父进程那个会话上）
- API：`POST /jobs/{name}/run`、`POST /mapping/sync` 遇到 `JobBusy` → 409 + 文案；CLI 退出码 4；`run-async` / 调度的任务里同样会以 failed + 该文案收尾
- 说明：没加 `ctl_batch` 的部分唯一索引（`(job) WHERE status='running'`）—— 老库里若已有多条 running 记录（历史崩溃没落 failed 的）会让 `CREATE UNIQUE INDEX` 建不起来；advisory lock 本身已经是跨会话 / 跨进程的全局锁，够用

测试

- `tests/test_sync.py` 新增 3 条：锁被占时 `run` 抛 `JobBusy` 且不建批次、run 结束释放锁、`run_parallel` 也受同一把锁；全量 **258 passed / 2 skipped**

## v3.0.1 — 2026-12-29

补审查里剩下的两条「高」：upsert 覆盖会改写 `_batch_id`（上一批「消失」）、回滚不核验后来批次归属（`conflicts` 恒 0）。加 `_first_batch_id`（首次写入批次，upsert 覆盖不改）+ 回滚按它核验。

数据正确性

- 技术列新增 `_first_batch_id`（首次写入这一行的批次）：`config.tech_cols` / `schema.target_ddl` / `mapping.ddl` / `load.build_writer`；upsert 的 `DO UPDATE SET` 显式排除 `_first_batch_id` —— `_batch_id` 仍是「最后一次写入的批次」，覆盖不再抹掉上一批的归属
- 回滚 `conflicts` 真正生效：`_first_batch_id=本批 且 _batch_id≠本批`（本批创建、被更晚批次覆盖的行）也计入 `conflicts`，只统计不删 —— 以前这类行数不出来，`conflicts` 恒为 0
- 对账 L2 详情加 `first_batch_rows`（本批首次写进来的行现在还剩多少）；status 口径不变（`_batch_id=本批` 的行数 vs 源端）
- 老目标表兼容：`schema.ensure_first_batch_column()`（init_all / run 都会幂等调用）—— 缺 `_first_batch_id` 就 `ALTER TABLE ADD COLUMN` 并用 `_batch_id` 回填；非属主 → `dbprobe.DdlPermissionError` 的可照做提示
- `_restore_one` 恢复旧镜像时若缺 `_first_batch_id` → 用行上的 `_batch_id` 顶上；`security.py` 技术列清单加 `_first_batch_id`

测试

- `tests/test_sync.py` 新增 5 条：upsert 后 `_first_batch_id`/`_batch_id` 语义、被覆盖后回滚报 conflicts、两批往返回滚、L2 `first_batch_rows`、老表补列回填；全量 **255 passed / 2 skipped**

## v3.0.0 — 2026-12-29

删掉「指标开发」功能：`/app/indicators` 页面、`syncguard/indicator.py`、`/api/v1/indicators*`、`python -m syncguard indicator` 整条链路（规则表 xlsx → 三件套 → 装载 → 校验）不再保留；`/metadata/algorithms`（指标算法分析）与 `ctl_indicator` 一并移除。删页面 / 删接口属于不兼容改动，按 SemVer 主版本 +1 → 3.0.0。

删除

- 前端：`views/Indicators.vue` + 路由 `/indicators` + 「更多功能 → 数据开发 → 指标开发」入口 + 命令面板关键词；元数据页的「指标算法分析」tab；`labels.ts` / `domainNames.ts` 里的 indicator 词条；Dashboard / Jobs 的指标作业分支；Studio 的「指标」类型图例；Guide 的指标术语/任务
- 后端：`syncguard/indicator.py` 整个模块；`webapp/api_v1.py` 的 `_indicator_job` / `_indicator_op` / `/indicators*` 5 个接口 / `/metadata/algorithms`；`cli.py` 的 `indicator` 子命令（以及 `init` / `gen` 的 indicator 分支）
- 依赖清理：`lineage.py` 去掉指标血缘分支与 `indicator_algorithms`；`layers.py` 去掉 indicator 分支；`schema.py` 去掉 `ctl_indicator`；`taskq.py` / `api_tasks.py` 去掉指标作业分支；`simulator.generate_lab_report` 删掉
- 新增 `syncguard/sqltypes.py`：`_sql_type`（原在 indicator.py 里）挪出来，聚合作业 / 融合作业继续用
- 资源：删 `examples/jobs/indicator_demo.yaml`、`rules/demo_gcp_rules.xlsx`、`tools/make_demo_rules.py`、`tests/test_indicator.py`；`tests/test_api_v1.py` / `test_connref.py` 里指标相关用例/断言删除；README 删「指标开发」整节与演示命令

测试

- 全量 pytest：**250 passed / 2 skipped**；前端 typecheck + build 通过

## v2.1.0 — 2026-12-29

调度页改用「执行时间（年-月-日 时:分）」日期时间选择器（不再要 cron 输入框）；开发工作台从「只看 DAG」改成能干活：节点可预检 / 初始化 / 运行、可按依赖顺序运行整个工作流，节点可拖动、树枝状连线、右键菜单（重命名工作流等），布局存 `SYNCGUARD_HOME/studio.json`。

新功能

- 作业调度页：去掉 cron 输入框，改成 **「执行时间（年-月-日 时:分）」** 日期时间选择器（`el-date-picker type=datetime`，`YYYY-MM-DD HH:mm`）；选完自动换算成 cron（`分 时 日 月 *`，这一天的这个时刻、每年重复）再调原有 `POST /schedules/{name}`；已保存的调度用 `next_run_at` 回填；空提示 / 页面文案同步改掉 cron 说法
- 开发工作台（`/app/studio`）能干活：右侧属性面板加 **预检 / 运行 / 初始化**（预检结果显示在下面；运行走 `run-async` + 轮询 `/tasks/{id}`；初始化只给同步作业；映射 / 指标作业按钮禁用并提示去各自页面）；工具栏加 **「运行整个工作流」**：按依赖拓扑排序逐个 `run-async`，某个失败即停；画布节点状态叠加 running / ok / fail；属性里显示「下次运行」时间（不再显示 cron）
- 工作台画布：**节点可拖动**（pointer 事件 × zoom，松手存位置，画布跟着撑大）；连线改**树枝状贝塞尔曲线**；**右键菜单**三套 —— 节点（预检 / 运行 / 初始化 / 查看运行记录 / 去「作业」页 / 作业调度 / 复制作业名 / 只看所属工作流 / 重命名工作流… / 恢复自动位置）、工作流（重命名 / 运行整个工作流 / 只看 / 复制名 / 恢复自动布局）、空白画布（重命名当前工作流 / 运行整个工作流 / 适应画布 / 重置节点位置 / 刷新）
- **工作流重命名 + 布局持久化**：新增 `GET /api/v1/studio`、`PUT /api/v1/studio`（operator + CSRF，浅合并）→ `SYNCGUARD_HOME/studio.json`（`flows`: 工作流 id → 名字；`positions`: 作业 → {x, y}；`customFlows`: 自建工作流 [{id, name, jobs}]）；名字传空串 = 恢复默认、位置传 `null` = 恢复自动布局；工作流改按 id 识别（改名不影响归属判断）
- **自建工作流**：左侧「工作流」树**空白处右键 → 新建工作流…**（自建工作流排在最前、带「自建」标、空着也列出来）；节点右键 → 「加入工作流「X」」/「从「X」移除」；右键自建工作流 → 重命名 / 删除这个工作流（只删分组不删作业）
- `Runs.vue` 支持 `?job=` 预选（工作台「运行记录」跳过去自动选中该作业）

测试

- `tests/test_api_v1.py` 新增 `test_studio_layout_get_put`（默认空 / PUT 浅合并 / 空名字与 null 恢复 / 非法 body 422 / viewer 403）；全量 **257 passed / 2 skipped**

## v2.0.1 — 2026-12-28

按审查结果收口：配置层补标识符白名单、异常不再回显、keyset 改复合游标、`single` 崩溃记账、源端缩水熔断、本地 JSON 跨进程锁。

安全

- 标识符白名单下沉到 `config.load_job`（`IDENT_RE` / `TABLE_RE` / `check_ident` / `check_table`）：手写 YAML、映射规格、`update_job` 保留下来的旧键都走同一道校验；表名 / 列名 / 分片列 / 主键不合法直接 `ConfigError`，不再拼进 DDL 与 SQL（原来只有 Web「新建作业」校验，可绕过）；映射规格不走 `load_job`，`mapping.load_mapping` 也补了同一套 `check_table` / `check_ident`
- `app.py` 全局 500 不再回显 `str(exc)`：异常原文只进服务端日志，响应固定「内部错误 + 异常类型」。以前 viewer 能从 YAML 报错里拿到 `SYNCGUARD_HOME` 绝对路径，从 `DbError` / `ConfigError` 拿到库地址、DSN 原文与表结构（绕过了 `mask_dsn`）
- `api_tasks._job_file` 改成 listdir 精确匹配（与 `api_v1._job_file` 同一套白名单），不再把用户输入拼成路径后查黑名单 —— `:`、结尾空格 / 点、NUL 都拦住
- 登录限流：IP + 用户名维度 5 分钟窗口，连续 5 次失败返回 429（`_LOGIN_FAILS` / `_login_blocked`）；`auth.verify_login` 对不存在 / 已停用的账号也跑一次 PBKDF2（`_dummy_hash`），消掉枚举有效账号的响应时间差
- `session.key` 用 0600 创建，并对已存在的旧文件收紧一次权限（能读它就能离线伪造任意角色的 token）
- 上传规则表：分块读、累计超 20 MB 立即中止（原来整份读进内存后才判大小）；docx / xlsx 先查解压后总量（`ZIP_MAX_UNCOMPRESSED` 200 MB），挡 zip 炸弹
- 任务队列加容量上限（`QUEUE_MAX` 200）：满了抛 `TaskQueueFull` → 429，任务记 `rejected`，不再无限堆积（`/jobs/{name}/run-async` 返回 429；原先该异常会被兜底成 500）
- 映射规格更新校验失败时把文件恢复成修改前的样子（以前坏配置留在盘上，之后每次读作业都会炸）

数据正确性

- keyset 分页改「(分片列, 业务主键) 复合游标」（`extract._keyset_cursor`）：分片列不唯一（批次号、日期序号）且同值组正好被 LIMIT 切开时，旧实现下一页 `> last` 会把剩下半段整段跳过 → 静默丢行。游标只取 select 里真取到的列，映射规格仍走原有单列行为
- `commit.mode=single`：写真实 `batch_id`（以前写死 `"SINGLE"`，回滚 / 对账都找不到这批行）；恢复时先 `_clear_batch_rows` 清掉本批残留再整批重来 —— 不再重复插入（insert），不再把 `rows_written` 永久记成 0
- 批次完成判定加「写入行数」：分片全部 `committed` 但 `rows_written=0` → 标 `failed`（以前照样算提交，L1 PASS、页面显示「已完成」）
- `empty_source=abort` 增源端缩水熔断：上一批行数 ≥1000 且本批跌到 `write.min_rows_ratio`（默认 0.5）以下 → `EmptySource` + 审计 `SOURCE_SHRUNK`。小表与首跑不参与比较；设 0 关闭。以前只挡源端全空，变子集时旧行成永久孤儿而检查全 PASS
- `ctl_shard` 抢占改 `UPDATE ... RETURNING *`（`control.claim_shard`）：选行与改状态合成一句，`AND status='pending'` 真正生效，不再依赖 `FOR UPDATE SKIP LOCKED` 单点保障
- 回滚取前镜像：只有 `42P01`（v0.1 的库里没有前镜像表）才退回「只删不还原」，其它异常上抛 —— 以前一律吞成空列表，回滚静默丢旧值
- 回滚过滤「本批覆盖本批」的前镜像（`_load_before_images`）：崩溃恢复重跑分片时，upsert 会覆盖本批自己上一次写的行并留下镜像；以前回滚会把它当旧值插回去，删完又冒出一批孤儿（演示里「剩余 2000 行」）

可靠性

- `localstore` 增跨进程文件锁（`_file_lock`，Windows `msvcrt.LK_LOCK` / POSIX `fcntl.flock`）：多进程读-改-写不再丢更新，Windows 上 `os.replace` 也不会被另一个进程正打开目标文件打断

测试

- 新增 `tests/test_v201_fixes.py`：配置注入拦截（表名 / 列名 / 分片列）、`schema.table` 仍可用、重复分片列不丢行、4 进程 × 40 次自增不丢更新、队列满记 `rejected`、zip 解压超限、作业名白名单、崩溃恢复后回滚不留孤儿；另有 2 条补漏用例（映射规格标识符白名单、run-async 队列满 429）；全量 **256 passed / 2 skipped**

未做（下一个版本）

- upsert 冲突时改写 `_batch_id`（要加 `_first_batch_id` 并与对账口径一起改）、回滚对后来批次的归属核验、同作业单实例 advisory lock、调度补跑与 TZ

## v2.0.0 — 2026-12-27

修「运行记录 / 首页体检报 `ConfigError: 配置缺少必填字段：'columns'`」：字段映射作业（带 `fields`、没有 `columns`）被当成默认同步作业去 `load_job`。

- `_job_path()`（默认作业）：只认真正的同步作业（`kind` 为空 / `sync` 且**没有** `fields`）；映射规格、聚合作业、融合作业、指标作业都不再被当成默认同步作业（找不到就返回空 → 页面提示「还没有同步作业」，而不是 ConfigError）
- 运行记录能读映射规格：新增 `_load_cfg_any(path)`（有 `fields` → `mp.load_mapping(path).to_job()`，其余走 `load_job`）；`GET /runs`、`GET /runs/{batch_id}`、`POST /runs/{batch_id}/reconcile` 与 `_sync_job_cfg`（质量 / 目录 / 分层等共用）都改用它 —— 映射页「同步」写的 ctl_batch 也能在运行记录里看到
- `GET /runs` 选到聚合作业 / 融合作业 / 指标作业（不写 ctl_batch）→ 返回空列表 + `note`，不再报错
- 运行记录页：作业下拉不再过滤映射作业
- 版本号规则改成 SemVer（X.Y.Z；升 X/Y 时低位归零；`-alpha/-beta/-rc` 预发布；`+build` 构建信息）—— 本次开始从 **2.0.0** 起
- 测试：`test_runs_accepts_mapping_spec`（只有映射规格时 `/runs` 不报 ConfigError；`?job=映射名` 能读配置、返回空批次）

## v1.20.1 — 2026-12-27

修「映射设计器把非整数列选成分片列 → 运行时报 `ValueError: invalid literal for int()`」：分片列必须是整数列，现在保存 / 校验就拦住。

- 保存映射（`POST /mappings`、`PUT /mappings/{name}`）走 `_build_mapping_cfg` 时调用已有的 `_shard_type_problem()`：分片列不是整数列 → 422「分片列必须是整数列（例如 row_id）：visit_id 的类型是 text」；读不到源表元数据时不拦（保持原行为）
- 映射校验新增 **M008**：分片列必须是源表里的整数列（smallint / integer / bigint …），否则 FAIL → `POST /mapping/sync`、`map --do sync` 会在校验阶段 422，不再跑到 `extract.plan_shards` 才炸
- 映射设计器：「分片列」下拉里非整数列置灰并标「非整数」；保存前同样提示
- 测试：`test_mapping.py` 新增 M008 用例（row_id PASS / visit_id FAIL）；`test_api_v1.py` 的设计器保存用例加「分片列是 text → 422」

## v1.20.0 — 2026-12-26

先连库解析、再决定 DDL：表不是当前账号建的（DBA 预建 / 历史遗留 / 别的账号建的）也能用，不再被 PG 的 42501 打断。

- 新增 `syncguard/dbprobe.py`「连库先探」：`relation()`（对象在不在 / 属主是谁 / 当前账号是不是属主）、`can()` / `table_privileges()` / `can_create_in_schema()` / `env_summary()`；`apply_ddl()` 逐条判断 —— 表 / 索引已存在 → 直接跳过（不靠 `IF NOT EXISTS`：PG 的 `CREATE INDEX IF NOT EXISTS` 即使索引已存在也会先查表属主 → 42501）；缺对象又没权限 → 不抛裸 42501，而是给一条 `denied` 记录，写清「缺什么 / 属主是谁 / 让谁跑哪条 SQL / 或 `ALTER TABLE ... OWNER TO`」；`require_owner()` 给 DROP / 重建这类必须属主的动作做前置检查
- 接入所有 DDL 入口：`engine.init_all`（源表 / 目标表 / 控制表；`force` 的 DROP 先 `require_owner`）、`control.ensure_control`、模拟数据 `simulator.generate` / `generate_lab_report`、映射 `POST /mapping/ddl?apply=1` 与 `POST /mapping/sync`、`python -m syncguard map --do ddl --apply`、企业模型 / 融合 / 指标装载的 `DROP + CREATE`（aggregate / join / indicator）、目录 / 码表控制面 `catalog.ensure_catalog` / `standards.ensure_standards`
- 把「探库」提前到校验：`mapping.validate` 新增 **M007**（目标表属主 / 建表权限：属主=当前账号 → PASS；非属主 → WARN「已存在的结构不动，缺索引/改结构会被跳过并提示让属主补」；目标表不存在且当前账号没 CREATE 权限 → FAIL）；M001 / M005 区分「表不存在」与「表存在但没 SELECT 权限（属主 xxx）」；`preflight` 同步（PRE-01 / PRE-02 同上；新增 **PRE-11** 目标表属主提示）
- 「登录连接数据库」时就解析一眼：`POST /connections/{name}/test` 多返回 `current_user` / `schema` / `can_create`
- 报错给能照着做的提示：`DdlPermissionError`（`webapp/app.py` 全局异常处理 → 任何接口都返回 409；CLI 退出码 3）；standards 加列 / 建标准视图撞 42501 也转成同样提示；`/jobs/{name}/run` 同样 409；例：「缺索引 ux_x_bk，但表 x 的属主是 codex，当前账号 syncguard 不是属主，建不了。  让属主（codex）执行：CREATE UNIQUE INDEX ...  或把表交给当前账号：ALTER TABLE x OWNER TO syncguard;」
- 测试：新增 `tests/test_dbprobe.py`（假连接验证「已存在就跳过 / denied 文案 / 建缺失对象 / require_owner」；真 PG 验证 `apply_ddl` 幂等、`relation()` / `env_summary()`）；`tests/test_mapping.py` 加 M007 用例；全量 242 passed / 2 skipped
- 未做（下个版本）：映射设计器选非整数列当分片列时应在保存时拦住（`_shard_type_problem` 目前只在作业页「新建作业」那条路）

## v1.19.0 — 2026-12-25

标准表改为「导入自己的规则表」：预置的 35 张拿走，网页点「导入规则表」选文件；导入的规则表归一化成统一格式 CSV 存进 `rule_tables/` 文件夹（可查看 / 删除 / 再导入）；`SYNCGUARD_HOME` 默认路径改成可移植。

- 预置标准表移出：`SYNCGUARD_HOME/std_tables.json`（两份 Word 解析出的 35 表 / 1315 字段）已删除并备份到工作区 `_agent_work/std_tables_35_backup_20261225.json`；设计器「标准表」下拉默认是空的，并提示去导入
- 新增 `POST /api/v1/std-tables/import`（multipart 上传，operator + CSRF）：按后缀解析 → 并入 `std_tables.json`（同名表覆盖、不重复）；支持 `.docx`（采集目录两种版式）、`.xlsx`（标准库 zipfile 读 sheet）、`.csv`（utf-8/gbk，表头同义词认列：表名 / 字段名 / 数据项 / 类型 / 长度 / 必填 / 主键 / 说明 / 值域）、`.txt`（文本导出）；上限 20MB，认不出字段表 → 422 说明原因
- 规则表文件夹 `SYNCGUARD_HOME/rule_tables/`：每次导入都把解析结果写成一份统一格式 CSV「`<原文件名>.csv`」（表名, 中文表名, 字段名, 数据项, 类型, 长度, 必填, 主键, 说明, 值域；UTF-8 带 BOM 方便 Excel 打开），既是存档也是可再次导入的格式
- `std_tables.json` 继续做合并索引（程序读），每张标准表多 `file` 字段指回 `rule_tables/` 里的文件；`load_catalog()` 对账 —— 文件夹里没有的文件，对应标准表自动失效（手动删文件也生效，不用两头维护）
- 新接口：`DELETE /api/v1/std-tables/files/{name}`（删文件 + 摘掉它带来的标准表）；`GET /api/v1/std-tables` 返回 `files`（文件 / 原始文件 / 大小 / 修改时间 / 表数 / 字段数）与 `dir`；`POST /std-tables/import` 返回 `rule_file`
- 设计器：「自动匹配」旁新增「导入规则表」按钮：优先用 `window.showOpenFilePicker({ startIn: 'desktop' })`（Edge/Chrome，localhost 是安全上下文 → 系统文件框默认定位桌面）；不支持的浏览器退回 `<input type=file>`；导入成功后自动切回「标准表」tab 并选中第一张导入的表；旁边「已导入 N 个文件」→ 弹窗列出规则表文件（文件、原始文件、表/字段、导入时间、删除，带确认）；删掉当前选中的表会清空目标行；空标准表提示改成「点『导入规则表』选文件…」
- `SYNCGUARD_HOME` 默认目录可移植：环境变量 `SYNCGUARD_HOME` → 老默认 `D:\GitHub\sync-guard-data`（**存在才用**，本机数据不动）→ 有 D 盘用 `D:\sync-guard-data` → 没 D 盘（或 Mac/Linux）用 `~/sync-guard-data`；`api_v1` 连接列表接口不再自己写死路径
- 迁移：本机 14:09 已导入的那份《广东省全民健康数据采集目录-20260402.docx》（15 表 / 736 字段）已补成 `rule_tables/广东省全民健康数据采集目录-20260402.csv`，能在「已导入文件」里看到与删除
- 命令行入口保留：`python -m syncguard spec --do import --file <docx|txt>` / `--do list` / `--do show --table`
- 测试：新增上传导入测试（CSV / txt 文本导出 / 错类型 / 认不出 / viewer 403）、规则表文件测试（files 列表 / DELETE 摘表 / 404 / 手动删文件自动失效）、`home_dir` 回退测试；README 与截图（`mapping.png`）同步更新

## v1.18.2 — 2026-12-25

修「表列得出来、字段读不到」：查询接口没按 SELECT 权限过滤，没权限的表会返回 200 + 0 列。

- `query._table_rows`：PostgreSQL 下默认只列当前账号有 `SELECT` 权限的表 / 视图（`has_table_privilege(current_user, c.oid, 'SELECT')`）；之前用 `pg_class` 列全表，再查 `information_schema.columns`（按权限过滤）→ 没权限的表变成 0 列，界面只能显示「这张表没有读到字段」
- `query._resolve_table`：表存在但没权限 → `QueryError(403)`：「没有 SELECT 权限：public.dwd_visit_diag（表存在，但当前数据库账号读不到，属主 codex；请让 DBA 授权 SELECT，或换一个能读到它的连接）」
- 影响面：`GET /connections/{name}/tables`、`GET /connections/{name}/columns`、`POST /query/*` 都用这套查询
- 测试：新增 1 个单元测试（无权限 → 403、真不存在 → 404）
- 说明：数据和权限无关的「读不到字段」——`TRUNCATE` 不会影响列元数据；本机 `syncguard_src.public.dwd_visit_diag` / `dwd_visit_diag_map` 是早期留下的旧表，属主 `codex`，`syncguard` 没 SELECT，所以之前会 0 列

## v1.18.1 — 2026-12-25

防「后端进程没重启 → 新接口 404」的误会：前端构建时把版本号写进 bundle，页面加载时和 `/healthz` 里后端进程的版本对比。

- `vite.config.ts` 通过 `define` 注入 `__APP_VERSION__`（取 package.json 的 version）；`src/env.d.ts` 声明
- `Shell.vue`：进入页面时 `fetch('/healthz')`，若后端进程版本 ≠ 前端版本 → 顶部红色提示条「服务端进程还是旧代码（vX），前端已经是 vY：后端改完必须重启 python run_web.py，否则新加的接口会 404」+「刷新页面」按钮
- `api.ts`：404 且响应里没有 `error` 字段时，提示改为「请求失败 (404)：接口不存在 —— 后端进程可能还是旧代码，请重启 python run_web.py」
- 背景：v1.18.0 改完后端后，浏览器里的静态文件（磁盘热更新）已经是新版设计器，但 08:33 启动的 5000 端口进程还是旧代码，调 `/api/v1/std-tables` 直接 404；重启进程即恢复

## v1.18.0 — 2026-12-25

字段映射从「手写 YAML」升级为「网页拖拽设计器」，目标字段可以直接来自两份 Word 采集目录。

- 标准表目录：`spec.parse_dump` 支持解析 Word 的文本导出（目录行自动过滤）；新增 `syncguard/stdtables.py`，把《广东省智慧健康核心数据集 V1.3》20 表 / 579 字段与《广东省全民健康数据采集目录》15 表 / 736 字段导入到 `SYNCGUARD_HOME/std_tables.json`（仓库外，文档内容不进公开仓库），每个字段算出 `pg_type` 与映射规格可用的 `map_type`
- CLI：`python -m syncguard spec --do import --file <docx|txt> ...` / `--do list` / `--do show --table t_patient`
- 新接口：`GET /api/v1/std-tables`、`GET /api/v1/std-tables/{table}`；`POST /api/v1/mappings`、`PUT /api/v1/mappings/{name}`（设计器保存 / 修改映射规格，写用户作业目录，`mapping.load_mapping` 校验通过才落盘）；`POST /api/v1/mappings/auto-match`（按 字段名 / 中文名 相似度 + 类型一致性给每个目标字段挑 top-3 候选源字段，规则 + 字符串相似度，不是训练出来的模型）；`GET /api/v1/mapping` 补 `description` / `source_connection` / `target_connection` / `shard_size`
- 校验放宽：`mapping.validate` 的 M003 从「主键必须同名直取」放宽为「主键必须是源字段直取（允许改名映射）」，常量 / 拼接 / 码值映射做主键仍然禁止
- 前端：`Mapping.vue` 重写为「已有规格详情 + 拖拽设计器」：左侧源表字段可拖、右侧目标字段行是拖放区（目标可选标准表或数据库表），支持点击选中兜底、自动匹配、主键勾选、类型 / 非空 / cast / 码值映射 / 常量 / 拼接、分片列与分片大小、保存与编辑回填
- 测试：新增 3 个接口测试（标准表目录与自动匹配、设计器保存与修改、viewer 只读），并调整 1 个 M003 映射校验测试

## v1.17.0 — 2026-12-25

修「运行失败还显示运行中」的收尾问题 + 新建作业窗口可移动 / 可缩放 / 带默认值。

- 失败收尾：`engine.run` 运行异常（如 upsert 缺唯一约束 → ON CONFLICT 报错）时，把批次与未完成分片落成 `failed`并写 `BATCH_FAILED` 审计（新增 `control.mark_failed`），不再停在 running；注入崩溃（`InjectedCrash`）仍保持 running，保留崩溃恢复实验语义；`run_parallel` 失败同样收尾
- 卡死自愈：`/api/v1/runs`、`/api/v1/runs/{id}` 读取时，把「超过 15 分钟仍是 running 且任务队列里没有该作业的活动任务」的批次自动标 failed（进程被杀 / 异常中断的兜底）
- 数据修复：库里 2026-12-24 卡住的批次 `B20261224T091741-2831`（`text` 作业，当时主键选了 `row_id` 导致 ON CONFLICT 报错）已补记为 failed
- 新建 / 编辑作业对话框：标题栏可拖动（`draggable`）；右下角手柄可缩放（宽 560~1280、高 240~视口高-200；双击手柄恢复默认 760 宽 + 自适应高度）；`top` 6vh + 滚动区 `calc(100vh - 290px)`，900 高度视口下不再顶出屏幕
- 新建默认值：作业名称默认 `sync_<YYYYMMDD>_<HHmm>`（同名自动加 `_2`）；源 / 目标连接默认取上次成功创建用的那一对（`localStorage`），没有则按名字含 `src` / `dst` 匹配，再不行取前两条；只预选连接并预载表清单，不替你选表
- 测试：新增 2 个测试（运行异常后批次 = failed、分片 = failed 且写入 BATCH_FAILED；`/runs` 自愈超时 running、新 running 不动）

## v1.16.0 — 2026-12-24

作业页补三处使用体验：刷新有反馈、建好的作业能改、主键自动识别。

- 识别主键：`GET /api/v1/connections/{name}/columns` 增加 `primary_key` / `unique_keys`（`query._key_rows`：PostgreSQL 读 `pg_index`，排除表达式索引与部分索引；MySQL 读 `information_schema.statistics`）；作业对话框选完源表先按源表主键 / 唯一键带出主键，选完目标表再按目标表主键 / 唯一索引覆盖（upsert 走目标端唯一索引），并显示「已按…识别主键」提示；手动改过之后不再自动覆盖；识别出的主键自动补进同步字段
- 编辑作业：新增 `GET /api/v1/jobs/{name}`（详情，仅同步作业）与 `PUT /api/v1/jobs/{name}`（校验规则同新建；只改用户作业目录里的 YAML，手写的 quality / page / commit / layer 等保留）；作业页操作列新增「编辑」：作业名称创建后不可改，连接 / 表 / 主键 / 字段 / 分片 / 写入模式可改；viewer 只读、非同步作业禁用
- 刷新反馈：作业页与运行记录页的 `load()` 最短 loading 450ms，工具栏显示「最近刷新 HH:mm:ss」；过期请求不会提前关掉新请求的 loading
- 修复：操作列加宽后在 1440 宽度下表格横向溢出（写模式被固定列遮住）—— 源 → 目标列调回 320
- 测试：新增 3 个接口测试（`/columns` 识别主键与唯一索引、`GET/PUT /jobs/{name}` 编辑并保留手写 quality、非同步作业 422 + viewer 403）

## v1.15.1 — 2026-12-24

修「新建作业」里目标表清单加载失败（用户 `postgres` 密码认证失败）暴露的连接向导问题。

- 数据连接向导：选 PostgreSQL 后不再预填 `数据库=postgres`、`用户名=postgres`（本项目的应用账号是 `syncguard`，预填会让人建出一条连不上的连接）；改为留空 + 占位提示（`例如 syncguard_dst` / `例如 syncguard`）
- 数据连接向导：主机 / 数据库名 / 用户名必填；**必须「测试连接」成功才能保存**，改了任一字段后之前的测试结果作废
- 作业页「新建作业」：源表 / 目标表 / 字段清单加载失败的提示里补上「或到「数据连接」检查该连接的主机 / 端口 / 数据库 / 用户名」
- 说明：连接档案按设计不存密码（密码走 `PGPASSWORD` 或测试时当场输入），所以这里修的是档案里的 用户名 / 数据库名

## v1.15.0 — 2026-12-24

作业不再“开箱就有一批演示配置”，改成用户自己建、自己用。

- 用户作业目录：新增 `syncguard/jobstore.py`（`SYNCGUARD_JOBS_DIR` 覆盖，默认 `SYNCGUARD_HOME/jobs`）；`webapp/api_v1.py` / `webapp/api_tasks.py` / `run_web.py` 调度线程统一读写该目录
- 示例作业：仓库 `jobs/*.yaml` 的 8 个演示配置移到 `examples/jobs/`，应用不再默认读取；作业里的相对路径（`rules/`、`runs*`）同步改为 `../../`
- 新接口：`POST /api/v1/jobs`（新建同步作业，校验连接 / 表 / 主键 / 字段 / 写入模式后写`SYNCGUARD_HOME/jobs/<name>.yaml`）、`DELETE /api/v1/jobs/{name}`、`POST /api/v1/jobs/{name}/init`（非破坏性建表）、`GET /api/v1/connections/{name}/tables`、`GET /api/v1/connections/{name}/columns`（新建作业时选表 / 选字段）
- 作业页重写：空列表给出「新建作业」引导；新建对话框按 连接 → 表 → 字段 → 主键 / 同步字段 / 分片列 / 写入模式 逐步选择；列表保留搜索、类型筛选、预检、运行（异步 + 实时日志）、初始化、删除；viewer 只读
- 空作业目录：`/jobs` 返回 `[]`，`/runs` 返回空列表，`/quality` 等默认作业接口返回 422 明确提示，不再回退演示作业
- 修复：带 schema 前缀的表名不再生成非法索引名（`sg_test.t` → `ix_sg_test_t_row_id`）；`POST /jobs` 的写入模式与引擎对齐为 `upsert | insert`（`append` 兼容映射为 `insert`）
- 测试：新增 5 个接口测试（新建 / 校验 / 删除 / 初始化 / 预检 / 运行、表与字段清单、空作业目录）；全量 224 passed + 2 skipped（共 226 个用例）

## v1.14.1 — 2026-12-24

- README / CHANGELOG 清理剩余的经历时长相关字样；全仓库确认无旧本地库引用
## v1.14.0 — 2026-12-24

彻底移除旧本地嵌入式库：应用代码、测试夹具、CI 与文档统一到 PostgreSQL，本地元数据改用 JSON 文档。

- 数据层：`syncguard/db.py` 改为 PostgreSQL-only；删除旧本地库访问分支、方言及查询/报表/DDL 支持
- 本地元数据：`auth.py` → `SYNCGUARD_HOME/users.json`；`scheduler.py` → `scheduler.json`；`taskq.py` → `tasks.json` + `task_logs/<id>.log`；新增 `localstore.py`（线程锁 + 原子写入）
- 测试：`tests/conftest.py` 改用 PostgreSQL 隔离 schema `sg_test`（`SYNCGUARD_PG_SRC` / `SYNCGUARD_PG_DST`），23 个测试文件全部迁移到 PG；测试不再触碰 public 演示库
- CI：`test` 矩阵（Python 3.10 / 3.12）自带 PostgreSQL 服务并创建 `syncguard_src` / `syncguard_dst` / `sg_test`；移除旧本地库测试路径与重复 `test-pg` job，保留 `test-web`
- 清理：README / docs / 应用文案移除旧本地库与旧 `.db` 状态文件说明；删除旧本地库实验矩阵结果；前端移除对应类型展示
- 验证：PostgreSQL `sg_test` 上 **219 passed + 2 skipped**（共 221 个用例）；GitHub Actions 全绿

## v1.13.0 — 2026-12-24

继续降低首次使用门槛：把主导航收敛到核心同步流程，并给表名/作业名补上中文业务名。

- 导航：5 工作域 + 系统管理 → 4 个主入口（首页 / 同步作业 / 数据资产 / 更多功能）；
  同步作业下只保留 作业 / 运行记录 / 数据连接，数据资产下只保留 数据表 / 数据质量；
  开发、调度、治理、服务与用户管理统一收进 `/app/more`「更多功能」页
- 首页：改成“产品承诺 + 一次同步四步（选择作业 → 预检 → 运行同步 → 对账）+ 3 个状态卡（数据源 / 可用作业 / 最近同步）+ 最近一次同步”；
  可用作业排除 mapping / indicator / broken；历史批次显示“历史同步批次”而非裸作业 ID
- 表/作业命名：新增 `webapp/frontend/src/domainNames.ts` 统一业务名与说明；
  作业、运行记录、数据表、元数据血缘、数据分层、开发工作台、数据查询下拉均以中文业务名为主、物理名作副标题/提示；
  保持 `dwd/dws/dwm/dm` 数仓分层命名规范不强行改物理表名
- 数据表页：新增 业务表（默认）/ 内部表 / 全部 切换，默认隐藏 `ctl_*`、`std_*` 内部控制表；
  摘要卡改为业务字段口径，结构漂移时间与变化类型中文化
- 作业页：指标作业与映射作业禁用预检/运行并给出明确去向（原指标作业点击运行会进入异步队列后失败）
- 修复：运行记录表格列宽在 1440 宽度下横向溢出；首页/运行记录历史批次不再把 `map_e2e` 当业务名
- README：清理经历时长相关表述；更新界面入口、页面表与 21 张截图（新增 `more.png`）
- 前端 typecheck/build 通过；截图重拍 21 张
## v1.12.0 — 2026-12-23

界面信息架构与任务首页改版 + 数仓目录 / 数据标准非属主权限修复。

- 导航：8 个顶栏模块 → 5 个工作域（首页 / 数据开发 / 集成与运维 / 资产与治理 / 数据服务）+ 管理员专属「系统管理」；
  改为常驻左侧导航 + 模块内横向子标签，默认落地页调整为高频任务（作业 / 数仓目录 / 数据查询）
- 首页：改为任务优先（数据连接 / 作业配置 / 最近运行 / 最近写入 4 个可点击 KPI + 3 个下一步任务 + 最近运行 + 最近使用 + 环境）；
  无数据时切换三步上手引导；最近访问基于 localStorage `sg-recent-pages`，退出登录清空
- 发现性：`Ctrl/Cmd+K` 页面搜索面板（中文关键词 + 相关度排序 + 键盘上下/回车/Esc）；浏览器标题由 `nav.ts` 自动生成；
  使用指南的入口数 / 页面数 / 页面地图改为从 `nav.ts` 动态生成（不再硬编码「8 个模块 · 15 个页面」）
- 中文化与一致性：作业类型 / 写模式、批次 / 分片 / 任务状态、质量规则类型 / 级别 / 结果、调度状态、血缘类型、角色统一中文；
  时间统一 `YYYY-MM-DD HH:mm:ss`（悬停保留原始值）；清理 `conn list`、`jobs/*.yaml`、`committed`、`aggregate`、`(admin)` 等外露原值
- 错误态：作业 / 数仓目录 / 数据标准刷新失败时保留上次数据，显示持久错误 + 重试入口，不再把接口失败伪装成「没有作业 / 没有表 / 没有码表」
- 权限修复（真实跨属主环境）：`syncguard/catalog.py` 容忍控制表非属主 `COMMENT` 的 42501；
  `syncguard/standards.py` 跳过已存在索引 / 列的重复 DDL、容忍 `COMMENT` 42501、非属主已有标准视图时保留；
  `catalog.png` / `std.png` 从报错空页恢复为真实数据（21 表 / 179 字段 / 50% 注释覆盖；4 码表 / 24 码值 / 13 字段标准）
- 文档与截图：新增 `docs/ux-direction.md`（Snowflake / Databricks / Microsoft Fabric / DataWorks 官方参考与取舍）；重拍 20 张页面截图
- 测试 216 → 223：新增 `tests/test_catalog.py`（4 例）与 `tests/test_standards.py` 非属主权限 3 例
## v1.11.0 — 2026-12-23

收尾 v1.10.0 旧本地库遗留 + 四处小瑕疵（v1.10.0 → v1.11.0）。

- 修 v1.10.0 漏改：`reports/*.yaml` 仍指向已删除的 `data/target.db`，报表接口报错、`docs/screenshots/report.png` 截到报错；
  两个内置报表改 PostgreSQL `syncguard_dst`，重拍 report.png
- `aggregate` 新增可选 `null_label`：NULL 维度用 `COALESCE(col, '标签') AS col` 归入标签组（默认不配置仍保留 NULL 分组）；
  不静默过滤，NULL 维度行仍计入汇总；三个聚合作业配 `null_label: 未知`，PG 重跑后
  dm_visit_dept 41 / dws_visit_dept_diag 410 / dwa_dept_lab 40 行，组数与总量守恒
- API：`POST /api/v1/users` 成功改 201 Created；`GET /api/v1/reports/{name}?limit=abc` 改由 `_coerce_limit` 校验 → 400 统一错误 JSON；
  `webapp/app.py` 新增 `RequestValidationError` handler，其它接口校验错误统一 422 `{error, detail}`
- 前端：`/users` 路由加 `adminOnly` meta，viewer / operator 手输 `/app/users` 直接重定向 `/`，不再先渲染再 403
- 其它收尾：`run_demo.ps1` 改 `outpatient_diag_pg.yaml` 并自动加载 `local_env.ps1`（存在时）；`report.py` / `db.py` 过时注释更新
- 测试 200 → 216（206 passed + 10 PG skipped）；新增 `tests/test_reports_config.py`、aggregate `null_label` 用例、422 统一错误与 201 断言

## v1.10.0 — 2026-12-23

去掉旧本地库演示：演示作业全部改 PostgreSQL（只留 PG 一条线）。

- 删除旧本地库演示：`jobs/outpatient_diag.yaml`、`data/*.db`（4 个旧本地库文件）、`connections.yaml` 的 `demo_local`
- 5 个作业改 PG dsn：`dm_visit_dept` / `dws_visit_dept_diag` / `dwm_visit_lab` / `dwa_dept_lab` → `syncguard_dst`；
  `indicator_demo` → 源 `syncguard_src` / 目标 `syncguard_dst`
- PG 侧补齐：`syncguard_src.public.src_lab_report`（606 行，从旧本地库迁入）；`indicator_demo` 重跑生成
  `crf_xuechanggui`（279 行）/ `crf_xuetang`（140 行）；4 个 aggregate/join 在 PG 上重跑：
  dm_visit_dept 41 / dws_visit_dept_diag 410 / dwm_visit_lab 1110 / dwa_dept_lab 40
- 测试随行调整：`outpatient_diag` → `outpatient_diag_pg`、`demo_local` → `demo_pg_src`；
  「旧本地库作业被拒 422」「预检」改用 `make_job` 的临时 PostgreSQL 作业（不再依赖演示作业）
- README：三分钟验证改 PG 版；删「旧本地库降级路径」一节

## v1.9.0 — 2026-12-23

权限即时生效 + 导航按角色过滤（用户管理页的两个遗留问题）。

- `auth.verify_session()` 每次校验都回查本地账号文件：用户被停用 → 会话立刻失效（401）；
  角色被改 → 以库里最新角色为准（降级立即生效，不用等 token 8 小时过期）
- 新增 `auth.get_user_state(username)`
- 前端 Shell 导航：`用户管理` 只对 admin 显示（viewer / operator 看不到入口；直接访问 /users 仍由 API 403 兜底）
- 测试：`test_auth` 新增「停用 / 改角色立即生效」用例；`test_users_api` 的旧「停用后旧会话仍可操作」用例改写为验证新行为
- 用例 199 → 200；版本 1.8.0 → 1.9.0

## v1.8.0 — 2026-12-23

BI 报表雏形：补 信息子层 / 数据封装 的最后一格（只读报表 + 条形图）。

- 新增 `syncguard/report.py`：`reports/*.yaml` 报表定义（source + columns + order_by + limit，可选 group_by + metrics）；
  标识符白名单校验、不执行任意 SQL；limit 默认 50 / 硬上限 200
- 新增 `reports/dept_visit_report.yaml`（科室就诊量 Top 10）与 `reports/dept_lab_report.yaml`（科室血常规 hgb 均值 Top 10）
- 新增 `webapp/api_reports.py`：GET /api/v1/reports、GET /api/v1/reports/{name}?limit=（viewer 可读）
- 新增页面 `/app/report`「数据报表」（数据服务 → 数据报表）：左选报表 + 纯 CSS 横向条形图 + 明细表，limit 10/20/50
- docs/architecture.md：数据封装 / 信息子层 ⚠ 更新为「BI 报表雏形已做」；用例 +13（tests/test_report.py）

## v1.7.0 — 2026-12-23

异步任务队列 + 实时日志：长作业不再卡住请求线程（运维中心）。

- 新增 `syncguard/taskq.py`：SYNCGUARD_HOME/tasks.json 的 `task` 记录 + 单 daemon worker（首次 submit 懒启动，队列空即退出）；
  作业按 kind 分派（aggregate / join / load_job + engine.run），日志逐行落库；`submit / list_tasks / get_task`
- 新增 `webapp/api_tasks.py`：GET /api/v1/tasks、GET /api/v1/tasks/{id}（含 log）、
  POST /api/v1/jobs/{name}/run-async（operator+ / CSRF）→ 202 {task_id}
- 新增页面 `/app/tasks`「任务队列」（运维中心 → 任务队列）：任务列表 + 状态 + 日志弹窗（1.5s 轮询）
- 作业页「运行」改为异步：调用 run-async → 弹窗轮询状态与日志，done 后刷新
- 用例 +4（tests/test_taskq.py）

## v1.6.0 — 2026-12-23

用户管理页：账号管理从 CLI 搬到界面（应用层 · 权限管理闭环）。

- 新增 `webapp/api_users.py`：GET /api/v1/users、POST /api/v1/users、POST /api/v1/users/{name}/password、
  POST /api/v1/users/{name}/active、POST /api/v1/users/{name}/role（admin 专用，写操作要 CSRF）
- `syncguard/auth.py` 新增 `set_role()`（校验角色 / 用户存在）
- 防呆：不能停用或降级自己；不能停用或降级最后一个启用的 admin；密码 ≥ 8 位；重名 409
- 新增页面 `/app/users`「用户管理」（安全中心 → 用户管理）：列表 / 新建弹窗 / 改角色 / 重置密码 / 启停
- 用例 +8（tests/test_users_api.py）

## v1.5.0 — 2026-12-23

数据层中间层补齐：轻度 / 融合 / 中度各一个真实示例作业（架构对照「数据层」⚠ → ✅）。

- 新增 `syncguard/join.py`：`kind: join` 融合作业 —— `left` / `right` 各一个 DSN+表（可跨库），
  `on: [左列, 右列]` 等值关联，`how: left|inner`，`columns: [alias.列]` 白名单；内存哈希连接；重跑幂等
- 新增示例作业：
  - `jobs/dws_visit_dept_diag.yaml`（轻度中间层）：aggregate 按「科室 × 诊断」汇总 → 410 行
  - `jobs/dwm_visit_lab.yaml`（融合中间层）：`dwd_visit_diag ⋈ crf_xuechanggui`（patient_key = vid）→ 1179 行
  - `jobs/dwa_dept_lab.yaml`（中度中间层）：融合宽表按科室汇总 → 41 行
- `join` 接入：`_job_summary` 的 type、`job_preflight`（放行）、`job_run`、`scheduler.run_due`、
  `layers.collect`（DEFAULT_LAYER 融合中间层）、`lineage.collect`（左右表两条边）、`cli join` 子命令
- 前端工作台：节点类型加「融合作业」（玫红色块）、图例、作业类型 tab
- 坑：PyYAML（YAML 1.1）会把不加引号的 `on:` 解析成布尔键 `True` —— yaml 里写 `"on"`，代码里也兼容
- 用例 171 → 174（test_join 2 个 + join API 1 个）

## v1.4.0 — 2026-12-22

使用指南 + 命名统一。

- 新增 `/app/guide`「使用指南」页：三分钟上手 6 步（可点跳转）、模块地图（8 模块 15 页）、
  名词解释（作业 / 工作流 / 批次 / 分片 / 四层对账 / 数据分层 / 映射 / 指标 / 聚合 / 质量规则 / 码表）、常见任务
- 顶栏右侧加「使用指南」入口（? 图标）；总览页标题旁加「使用指南」按钮
- 命名统一：
  - 工作台里「节点」一律改叫「作业」：作业类型 tab、同步作业 / 映射作业 / 指标作业 / 聚合作业、
    上游作业 / 下游作业、计数与底部说明
  - 节点色块从单字「同 / 映 / 指 / 聚」改为「同步 / 映射 / 指标 / 聚合」（30px 宽，节点 210 → 224）
  - 工作流名不再直接显示源表：`src_visit_diag` → 门诊诊断数据流，`src_lab_report` → 检验指标数据流；
    未配置别名的回退源表名，标题栏另标「源表 xxx」；搜索可按中文工作流名过滤
  - 侧栏：单页模块（总览 / 安全中心 / 数据服务）不再画一列导航；去掉与顶栏重复的模块标题；
    「数据开发」模块的入口页改名「开发工作台」
- 截图重拍（新增 guide.png，共 17 张）

## v1.3.1 — 2026-12-22

修数据开发工作台资源树的错位：

- 树节点图标（`data.kind === 'flow'`）和画布容器 `.flow` 同名，被 `.flow { position: absolute; left: 0; top: 0 }`
  套到图标上 → 工作流的蓝色图标被绝对定位到行首，盖住展开三角、贴到文字上
- 画布容器改名 `.canvas-flow`（模板 + CSS 各一处），冲突消除
- el-tree 加 `:expand-on-click-node="false"`：点工作流节点只切换画布，不再折叠树
- 截图重拍（studio.png）；版本 1.3.0 → 1.3.1

## v1.3.0 — 2026-12-22

参照 DataWorks：从「颜色布局」升级到「架构」——模块化导航 + 数据开发工作台（工作流 → 节点 → 依赖）。

- 顶层模块（顶栏深色 tab）：总览 / 数据开发 / 数据集成 / 运维中心 / 数据地图 / 数据质量 / 安全中心 / 数据服务；
  左侧栏只列当前模块的页面（原 14 页全部归类，新增数据开发页 = 15 页）
- 新增 `/app/studio`「数据开发」工作台（DataStudio 式三栏）：
  - 左：资源树 3 个视图 —— 工作流（共享表的连通分量）/ 表（分层）/ 节点类型（同步 / 映射 / 指标 / 聚合）+ 搜索
  - 中：节点级 DAG —— 节点 = 作业（`jobs/*.yaml`），连线 = 上游作业的目标表被下游作业当作源表；
    节点带类型色块 + 目标表 + 最近运行状态点；按最长路径分层、SVG 折线箭头、缩放 / 适应 / 刷新
  - 右：属性面板 —— 节点类型 / 分层 / 描述 / 表流向 / 字段数 / 写模式 / 调度 cron / 上下游节点 / 最近运行
- 作业级依赖由 `/api/v1/metadata/lineage` 的表级边推导；后端 0 新增接口（复用 /layers、/metadata/lineage、/jobs、/runs、/schedules）
- 顶栏由浅色面包屑改为深色模块 tab 条；截图 16 张重拍（新增 studio.png）

## v1.2.0 — 2026-12-22

界面改版：更简洁、更有层次，功能一个不少（纯前端改动，后端接口 0 变更）。

- 设计令牌：`styles/global.css` 从 1 KB 扩成一套主题——主色 / 辅助色（蓝 / 青绿 / 紫 / 琥珀 / 青 / 玫红）、
  渐变、圆角、阴影，浅色 + 暗色双主题；Element Plus 主色 / 卡片 / 表格 / 按钮 / 标签同步跟随
- 侧边栏：纯文字菜单 → **分组导航**（工作台 / 数据接入 / 数据开发 / 数据治理）+ 图标 + 选中态胶囊，
  深色渐变底；底部「本地部署」状态点
- 顶栏：面包屑（sync-guard / 当前页，来自路由 `meta.title`）+ 主题切换图标按钮 + 头像用户名
- 总览：4 张彩色 KPI 卡（图标块 + 左侧色条）+ 6 个快捷入口（作业 / 运行记录 / 数据质量 / 指标开发 / 调度 / 查询）
  + 最近批次表
- 登录页：渐变底 + 光斑 + 品牌卡片
- 全站（14 个页面）：页标题左侧渐变色条、卡片圆角阴影 + 悬浮、表格表头着色、主按钮配色、滚动条
- 修一个旧缺陷：主题之前只写 `localStorage('sg-theme')` 不读 → 刷新回浅色；现在 `main.ts` 启动读回
- 版本号 1.1.0 → 1.2.0（`__init__.py` / `package.json` / `package-lock.json`）；15 张截图重拍

## v1.1.0 — 2026-12-22

按架构图补「企业模型」：主题聚合（aggregate 作业）。

- 新增 `syncguard/aggregate.py`：`kind: aggregate` 作业 —— `group_by` 维度 + 白名单聚合函数
  `count / sum / avg / min / max`（不执行任意 SQL 表达式）；重跑 = DROP + CREATE + INSERT（幂等）
- 新增示例作业 `jobs/dm_visit_dept.yaml`（层：企业模型）：`dwd_visit_diag` → `dm_visit_dept`（按科室汇总就诊次数 / 金额）
- CLI：`python -m syncguard aggregate --job jobs/dm_visit_dept.yaml`
- API：`POST /api/v1/jobs/{name}/run` 支持聚合作业；预检直接放行；`/api/v1/jobs` 的 type 识别 `aggregate`
- 调度（`scheduler.run_due`）也能跑聚合作业；`layers` / `lineage` 识别 aggregate（企业模型层 / 血缘边）
- 用例 168 → 171（test_aggregate 2 个 + 聚合 API 1 个）
## v1.0.0 — 2026-12-22

v1 收口：按《数据仓库系统》架构图的六大块（v0.9 → v0.12）全部落地后的文档收尾。

- README：**15 张页面截图重拍**（原 4 张是 v0.7.0 的旧图）；三分钟验证补「指标开发」链路；
  架构对照入口指向 `docs/architecture.md`；目录补 5 个新模块
- `docs/architecture.md`：应用层状态更新（分级分类 / 脱敏已做）；v0.9.0 → v0.12.0 全部标 ✅
- 自 v0.7.0 起新增：连接向导、运行记录、指标开发、数据查询（条件 / 登录会话）、数据标准、
  数据质量、数仓目录、映射、元数据（血缘 / 指标算法 / 存储周期）、数据分层、安全管理、作业调度
- 用例 168（未配 PG 时 10 个自动跳过）
## v0.12.0 — 2026-12-22

按架构图落地获取层：ETL 调度工具（cron 定时跑同步作业）。

- 新增 `syncguard/scheduler.py`：5 段 cron（分 时 日 月 周；`*`、`*/n`、`a-b`、`a,b`）→ `next_run()`；
  调度配置存 `SYNCGUARD_HOME/scheduler.json`（仓库外，jobs / runs 两个集合）；
  `run_due()` 把到期作业跑掉（`engine.run`），记录批次与状态
- `run_web.py` 启动时开一个 daemon 线程跑 `scheduler.loop()`（`SYNCGUARD_SCHEDULER=0` 可关）
- CLI：`python -m syncguard schedule --do list|set|rm|enable|disable|run-due --name ... --cron '...'`
- API：`GET /api/v1/schedules`、`POST /api/v1/schedules/{name}`、`DELETE /api/v1/schedules/{name}`、
  `POST /api/v1/schedules/run-due`（operator+）
- 新增页面 `/app/schedule`（侧边栏「作业调度」）：每作业 cron 输入 + 保存/清除 + 下次运行 + 调度运行记录
- 用例 164 → 168（test_scheduler 3 个 + 调度 API 1 个）
## v0.11.0 — 2026-12-22

按架构图落地安全管理 + 接口质量校验：数据分级分类、脱敏样例、源端体检。

- 新增 `syncguard/security.py`：列名规则 → 分级（L1 公开 / L2 内部 / L3 敏感 / L4 极敏感）+ 类别 + 是否脱敏；
  `mask_value()` / `masked_samples()` 只给脱敏后的样例（原值不返回）
- 新增 `syncguard/interface.py`：接口质量校验（源表行数 / 主键非空 / 主键唯一 / 时间列有值 / 各列空值率）
- 新增接口：`GET /api/v1/security?job=`、`GET /api/v1/quality/interface?job=`
- 新增页面 `/app/security`（侧边栏「安全管理」）：4 级分布卡 + 字段分级表 + 脱敏样例
- `/app/quality` 新增「接口质量校验」卡片：一键对源表做体检
- 用例 163 → 164
## v0.10.1 — 2026-12-22

按架构图落地数据层：数据分层模型（接口层 → 存储层 → 轻度 → 融合 → 中度 → 企业模型 → 信息子层）+ 「数据分层」页。

- `JobConfig` 新增可选 `layer` 字段（jobs/*.yaml 里写 `layer: 存储层`）；
  不写时按类型兜底（同步 / 映射 = 存储层，指标 = 信息子层）；接口层 = 所有作业的源表
- 新增 `syncguard/layers.py`：从 jobs/*.yaml 推导每层的表与作业
- 新增接口 `GET /api/v1/layers`
- 新增页面 `/app/layers`（侧边栏「数据分层」）：7 层从上到下，每层列 表 + 作业；空层灰显
- 演示作业补 `layer:` 标注（outpatient_diag* / map_outpatient_diag → 存储层，indicator_demo → 信息子层）
- 用例 162 → 163
## v0.10.0 — 2026-12-22

按架构图落地元数据管理：血缘关系分析 + 指标算法分析 + 数据存储周期分析（新页面 `/app/metadata`）。

- 新增 `syncguard/lineage.py`：`collect()` 从 jobs/*.yaml 推导表级血缘（同步作业 / 映射规格 / 指标规则）；
  `indicator_algorithms()` 把规则表展开成「匹配条件 → 取值列 → 目标列」的指标算法清单
- 新增接口：`GET /api/v1/metadata/lineage`、`GET /api/v1/metadata/algorithms`、
  `GET /api/v1/metadata/storage?job=`（基于数仓目录快照；旧本地库返 422）
- 新增页面 `/app/metadata`（侧边栏「元数据」）：三个 tab —— 血缘关系分析 / 指标算法分析 / 数据存储周期分析
  （存储用量、占比、较上一份快照的 Δ行 / Δ大小）
- 用例 160 → 162
## v0.9.2 — 2026-12-22

修复：`Mapping.vue` 被写成 CRLF，导致 CI 的 `test-web` 构建产物与仓库里的不一致（与 v0.7.3 的 Shell.vue 事故同因）。

- 原因：改 `Mapping.vue` 的小脚本用文本模式写文件，Windows 下把 \n 转成了 \r\n；
  git 提交时归一化成 LF → 本地（CRLF）构建的 chunk hash 与 CI（LF）不同
- 修复：`Mapping.vue` 转回 LF 后重建 `webapp/static/app` 产物
## v0.9.1 — 2026-12-22

按架构图落地数据管理②：数仓目录页 + 映射页（侧边栏 4 个「建设中」占位全部清零）。

- 新增接口：`GET /api/v1/catalog`（表 / 字段 / 注释覆盖 / 最近快照 / 结构漂移）、
  `POST /api/v1/catalog/snapshot`、`GET /api/v1/catalog/table`（单表字段 + 索引 + 精确行数）；
  仅 PostgreSQL，旧本地库作业返回 422 提示
- 新增接口：`GET /api/v1/mapping`（映射规格 + 字段表）、`POST /api/v1/mapping/validate`、
  `POST /api/v1/mapping/ddl?apply=0|1`、`POST /api/v1/mapping/sync`
- 新增页面 `/app/catalog`（数仓目录：表列表 / 注释覆盖 / 漂移记录 / 表详情抽屉）
- 新增页面 `/app/mapping`（字段映射：目标字段 ← 来源 / 码值映射 / cast；校验、查看 DDL、执行 DDL、同步）
- 侧边栏「映射」「数仓目录」解除「建设中」→ **4 个占位清零**
- README：旧界面入口表重写（能力 → 界面入口 → 命令行）
- 用例 158 → 160（catalog 422 + mapping 全链路 2 个）
## v0.9.0 — 2026-12-22

按《数据仓库系统》架构图开发第一步（数据管理）：数据质量页 + 数据标准页。

- 新增 `docs/architecture.md`：架构图 → sync-guard 逐块对照（现状 / 缺口）+ 路线图
- 新增接口：`GET /api/v1/quality`（规则 + 最近检查结果）、`POST /api/v1/quality/run`（operator+，写 ctl_quality）；
  `GET /api/v1/standards`（码表 + 字段标准覆盖率 + 校验报告）、`POST /api/v1/standards/seed`、
  `POST /api/v1/standards/view`、`GET /api/v1/standards/{set_code}/items`
- 新增页面 `/app/quality`（数据质量：规则 / 类型 / 级别 / 结果 / 检查行数 / 失败行数 / 明细）
- 新增页面 `/app/std`（数据标准：码表 / 字段覆盖 / 校验 / 未命中率 / 码表明细抽屉）
- 侧边栏「数据标准」「数据质量」解除「建设中」：4 个占位 → 还剩 2 个（映射、数仓目录）
- 用例 155 → 158（质量 API 1 个 + 标准 API 1 个 + 权限 1 个）
## v0.8.4 — 2026-12-21

数据查询页：数据库登录态改成服务端会话，切页 / 刷新不用重新输密码。

- 新增接口：`POST /api/v1/query/login`（验证并记住登录）、`POST /api/v1/query/logout`、
  `GET /api/v1/query/session`
- 密码只放在服务进程内存里（按 web 登录 cookie 绑定，TTL 8h），**不落盘**；
  切页 / 刷新由前端 `/query/session` 恢复连接；点「断开」或退出 web 登录即清空；服务重启失效
- `/query/tables|columns|rows` 不再要求每次带 password（带了也优先用）
- 前端：登录走 `/query/login`；进页面时自动恢复上次的数据库连接
- 用例 153 → 155（新增 2 个：会话持久 + 断开清空、退出 web 登录即清空）
## v0.8.3 — 2026-12-21

修复：数据查询「包含」条件用在数值列时 PG 报错 `操作符不存在: bigint ~~ text`。

- 原因：`LIKE` 只接受文本类型；`data_index` 是 bigint，直接 `LIKE '%2%'` 在 PostgreSQL 上不被允许
  （`=` / `>` 等比较运算符没这个问题，PG 会把字面量隐式转成列类型）
- 修复：`contains` 改为 `CAST(列 AS TEXT) LIKE ... ESCAPE '!'`（MySQL 用 `CAST(列 AS CHAR)`），
  多方言统一；旧本地库同样生效
- 用例 152 → 153（test_query 新增 1 个；test_pg 的数值列 contains 断言补进已有用例）
## v0.8.2 — 2026-12-18

数据查询页：加条件过滤（字段 运算符 值）。

- `syncguard/query.py` 的 `select_rows()` 新增 `filters` 参数：`[{field, op, value}]`，多条件间是 AND
- 运算符：`=` / `!=` / `contains`（LIKE，`!` 转义）/ `>` / `>=` / `<` / `<=` / `is_null` / `not_null`
- 安全：条件字段必须在表元数据白名单内；值全部走占位符（不拼 SQL）；仅支持 AND
- 页面 `/app/query` 新增「条件」区：每行 字段 + 运算符 + 值 + 删除；可加多条
- 用例 146 → 152（test_query 5 个 + API 1 个）
## v0.8.1 — 2026-12-18

修复：`ctl_indicator` 没写表和字段注释，CI 的 `test-pg` 挂掉。

- `schema.CONTROL_COMMENTS` 补上 `ctl_indicator` 的表注释与 9 个字段注释
- （`test_pg_all_tables_and_columns_have_comments` 要求 public 下每张表、每个字段都有注释）
## v0.8.0 — 2026-12-18

指标开发（规则表驱动的指标交付）：规则表 xlsx → 模块 → 三件套 → 装载 → 校验 → 看板。

- 新增 `syncguard/indicator.py`：`parse_rules()` 用标准库读 xlsx（zipfile + ElementTree，不引 openpyxl）；
  列约定：表单 / 目标表 / 字段编码 / 字段名称 / 字段类型 / 匹配字段 / 匹配值 / 取值列 / 是否开发 / 备注；
  每个字段带 Excel 行号可追溯，`是否开发=否` 只登记不纳入提取
- `scaffold` 生成三件套：`探查_<表单>取数源.sql` / `提取_<表单>.sql` / `方案_<表单>.md`（落在 `runs/indicators/` 下，不入库）
- `load` 把「匹配值 → 列」透视装载进 `crf_<表单>`；`verify` 逐字段非空率 + 主键重复 + 源目标行数对账
- 状态机 `todo → scaffolded → loaded → verified | failed`，落新表 `ctl_indicator`
- 新增演示数据：`jobs/indicator_demo.yaml`、`rules/demo_gcp_rules.xlsx`（自造规则，与真实病种无关）、
  `tools/make_demo_rules.py`（标准库生成 xlsx）、`simulator.generate_lab_report()`
- 新增 CLI：`python -m syncguard indicator --job ... --do scan|scaffold|load|verify|status [--form 血常规]`；
  `gen` / `init` 也能识别 `kind: indicator` 的作业
- 新增接口：`GET /api/v1/indicators`、`GET /api/v1/indicators/{form}`、
  `POST /api/v1/indicators/{form}/scaffold|load|verify`（operator+）
- 新增页面 `/app/indicators`（侧边栏「指标开发」）：模块状态表 + 详情抽屉（规则字段 / 校验结果 / 三件套路径）
- 用例 139 → 146（test_indicator 5 个 + API 2 个）
## v0.7.8 — 2026-12-18

运行记录页：把「作业 → 运行 → 看结果」这条链路补上。

- 新增页面 `/app/runs`（侧边栏「运行记录」解禁）：按作业选批次，看状态/行数/耗时/吞吐/分片数
- 批次详情（抽屉）：批次指标（墙钟、吞吐、最慢分片）、分片表（状态/读/写/耗时/worker/错误）、
  四层对账（L1 提交状态 / L2 行数 / L3 主键集合 / L4 内容指纹，逐层给中文摘要）
- 新增 `POST /api/v1/runs/{batch_id}/reconcile`（operator+）：详情里点「立即对账」重跑四层对账并落 `ctl_recon`
- 修：`/runs`、`/runs/{id}` 之前只读默认作业（`SYNCGUARD_JOB`），现在支持 `?job=<作业名>`；
  同时关闭用完的数据库连接
- 修：`Db` 连 PostgreSQL 失败时也走 GBK 解码，不再抛出 `UnicodeDecodeError`
- 用例 137 → 139（新增 `/runs` 按作业查 + 对账接口 2 个）
## v0.7.7 — 2026-12-18

数据查询页：字段多了不再挤成一团（50+ 字段可用）。

- 字段区加搜索框（按字段名 / 类型过滤）、反选、只看已选、已选计数（已选 n / 总数）
- 字段列表改为自适应网格（每列最少 180px）+ 单行省略；长字段名悬停看「名 · 类型」；带边框、超 208px 内部滚动
- 字段超过 20 个时默认不勾选（避免一次查出上百列、结果表宽得没法看），并给出提示
- 全选只作用于当前筛选结果；清空会顺手关掉「只看已选」
## v0.7.6 — 2026-12-18

数据查询页：连接改成「登录数据库」入口，不再常驻连接下拉 + 密码框。

- 进入页面先是「登录数据库」按钮；弹窗里选连接 + 输密码 → 连接成功后才显示查询区
- 已连接时只显示状态条（类型 / 连接名 / 主机:端口 / 库名）+ 「刷新表」「切换连接」「断开」
- 密码只在页面内存里保存（切表、查询时复用），刷新或断开即丢；仍然不落盘
## v0.7.5 — 2026-12-18

修复：PG 密码错误时「加载表」报 `UnicodeDecodeError: 'utf-8' codec can't decode byte 0xd6`。

- **原因**：Windows 中文版 PostgreSQL 的报错文本是 GBK 字节，psycopg2 按 UTF-8 解码抛 `UnicodeDecodeError`，
  原始错误被吞掉，界面只剩一个 `0xd6`
- 新增 `dialect.decode_driver_error()`：遇到 `UnicodeDecodeError` 时回退 GBK/CP936 还原原文
- `query.py` 与 `dialect.probe()` 的连接异常统一转成可读消息，如
  「PostgreSQL 连接失败：… 致命错误: 用户 "syncguard" Password 认证失败」
- 用例 134 → 137
## v0.7.4 — 2026-12-18

可视化查询（只读）：选连接、选表、勾字段就能看数据。

- 新增 `syncguard/query.py`：`list_tables` / `list_columns` / `select_rows`，支持 PostgreSQL / MySQL
- **安全模型**：表名、字段名必须命中数据库元数据（白名单），标识符按方言加引号；
  `LIMIT` 服务端夹紧 1..1000；PostgreSQL 用只读会话并设 `statement_timeout=15s`；
  整个模块没有任何写操作
- 新增接口 `POST /api/v1/query/{tables,columns,rows}`：登录即可调用（viewer 只读也能查）
- 新增页面 `/app/query`（侧边栏「数据查询」）：连接下拉 + 密码（只进内存）+ 表下拉（可手输）
  + 字段多选 + 行数上限 + 结果表格
- 用例 117 → 134（`tests/test_query.py` 10 个 + API 6 个 + PG 1 个）
## v0.7.3 — 2026-12-04

采集目录 DOCX 直接建仓：字段、主键、注释不再手工誊抄。

- 新增 `syncguard/spec.py`：`parse_docx()` 自动识别两种版式（核心数据集 / 全民健康目录），
  输出 `Dataset` / `Field` 结构；`render_ddl()` 生成 PG / MySQL 的 `CREATE TABLE` 与注释；
  `lineages()` 按实体域串出逐跳追踪骨架。只依赖标准库（`zipfile` + `ElementTree`），不引 python-docx
- 新增 `tools/gen_warehouse.py`：`--docx / --dialect / --schema / --out / --lineage-out / --dry-run`
- 实测口径：核心数据集 V1.3 → 20 张表 / 579 列 / 20 个主键；全民健康目录 → 15 张表 / 736 字段
- 真库验证：PG 18 整段 DDL 执行通过（含 579 条列注释）；
  MySQL 版仅按语法生成，方言层未接、未在实例上跑过
- 修掉三个解析缺陷：标题误取「建议提供模块…」导致 15 张表并成 10 张、`N3..5,2` 被算成 `numeric(35,2)`、
  `COMMENT ON COLUMN` 大写列名漏引号（真库报「字段不存在」），三者均加了回归用例
- 用例 105 → 117（新增 `tests/test_spec.py` 12 个）
- **删除旧 Jinja 界面**：同步看板 / 批次详情 / 数仓目录 / 数据标准 / 数据质量 五个页面、
  9 个模板、`static/style.css`、8 个 `/action/*` 表单接口、3 个旧 `/api/*` 接口一并移除；
  能力仍在 `syncguard` 包与命令行（`std` / `quality`），SPA 侧改为「建设中」占位
- 根路径 `/` 直接 307 跳到 `/app/`；未登录访问受保护路径时跳到 `/app/login` 而不是旧登录页
- `app.py` 从 490 行降到约 130 行，版本号改为读 `syncguard.__version__`（不再手写）
- 生成的是 **ODS 毛坯**：NOT NULL 占 85%、无技术列、无二级索引，见 README「已知边界」
- **产物不入库**：目录原文与生成的 DDL / `lineages.yaml` 放仓库外 `SYNCGUARD_HOME`

## v0.7.2 — 2026-12-04

修复：仓库内的 demo 连接被 Web 界面删光。

- **事故原因**：连接页的删除按钮对 `store=repo` 的档案没有任何保护，
  `DELETE /api/v1/connections/{name}?store=repo` 直接重写仓库内 `connections.yaml`，
  3 条 demo 和文件注释头一起被清空，连带 `test_local_overrides_repo`
  与 `test_connections_list_masks_password` 变红
- **现在仓库内档案只读**：`connstore.remove()` 遇到 `store=repo` 抛错且不写文件；
  API 返回 403「仓库内 demo 连接只能在文件里维护，界面不提供删除」
- 连接页「来源」列显示中文（仓库内 / 本机），仓库内档案的删除按钮置灰并提示原因
- 程序重写仓库内档案时保留文件开头的注释头，不再丢失说明
- 增删 demo 连接：直接编辑 `connections.yaml`，或
  `python -m syncguard conn add --store repo ...`
## v0.7.1 — 2026-12-04

连接管理改成 Navicat 式的两步向导。

- 新建连接：先选类型（PostgreSQL / MySQL），再填 连接名称 / 主机 / 端口 / 初始数据库 / 用户名 / 密码 / 备注
- **未保存也能测试**：`POST /api/v1/connections/probe`，密码只用于本次测试
- 连接档案改为**结构化字段**（type/host/port/database/username），不再强制手写 DSN；旧 `dsn:` 写法继续兼容
- 新增 `GET /api/v1/connection-types`（类型、默认端口、能力）
- "保存密码"复选框按约定**置灰**：本系统不保存密码
- 连接列表展示类型、主机:端口、库名、用户名
- 移除 MongoDB 相关代码（本轮只做 PostgreSQL / MySQL）
## v0.7.0 — 2026-12-04

新版前端（Vue 3 SPA，挂在 `/app`），旧 Jinja 界面保持不变。

- **技术栈**：Vue 3 + Vite + TypeScript（strict）+ Element Plus + Pinia + Vue Router；构建产物入库，保证只装 Python 也能跑
- **后端**：新增 `/api/v1/*`（登录/登出/me、连接 CRUD 与测试、作业列表/预检/运行、运行记录与详情）
  - 写接口要求 `X-CSRF-Token` 与 `sg_csrf` cookie 一致
  - 错误统一 `{"error", "detail"}`；401 未登录 / 403 无权限 / 409 冲突 / 422 校验失败
- **页面**：应用外壳（侧边导航 + 顶栏 + 暗色模式）、登录、总览（统计卡 + 最近批次）、连接（表格 + 测试对话框 + 增删）、作业（预检/运行 + 权限禁用）
- **权限**：viewer 的写操作按钮为禁用态并提示原因；admin 才能增删连接
- **CI**：新增 `test-web`（npm ci → 类型检查 → 构建 → `git diff --exit-code` 防产物过期）
- 旧页面（标准/质量/目录）保留在 SPA 导航中以"旧版"入口跳转
## v0.6.4 — 2026-12-03

修复多进程抢占的并发安全 bug（CI 暴露）。

- 原因：每个 worker 启动时都调用 `prepare_batch(batch_id=...)`，其中会把 `running` 分片重置回
  `pending` 并清空 `worker`。结果是 A 抢到的分片被 B 启动时"退回"，同一分片可能被处理两次
- 修复：只有父进程执行 prepare（建批次 / 恢复时重置残片）；worker 只领取任务，
  若未传 batch_id 直接报错
- `test_pg_multi_worker_claims_each_shard_once` 现在能在 CI 稳定通过
## v0.6.3 — 2026-12-03

修复：**空库时首页 500**（CI 暴露，真实用户首次使用也会遇到）。

- 首页对"源表/目标表还不存在"的情况做容错：计数显示 0，并给出"先 init + gen"的引导，
  不再把新装环境打成 500
- 登录后即可看到引导页，不需要先手工建表
## v0.6.2 — 2026-12-03

CI 修复（回退 v0.6.1 的错误改动）。

- `httpx` 上界恢复为 `<1.0`：v0.6.1 收紧到 `<0.30` 后，三个 job 全部在 `pip install` 阶段失败
  （含不依赖 webapp 的 `test-pg`，证明问题在依赖安装而非测试代码）
- 保留 v0.6.1 的两项有效改动：Web 用例在 TestClient 不可用时**跳过**而非报错；CI 矩阵 `fail-fast: false`
- 保留"Show environment"步骤（`python -V` + `pip freeze`），便于下次定位
## v0.6.1 — 2026-12-03

CI 修复：`test (3.10)` 失败。

- `httpx` 上界收紧到 `<0.30`（0.30+ 与 starlette TestClient 未验证，本地 0.29 正常）
- Web 测试改为"TestClient 不可用就跳过"，避免依赖问题把 CI 打红
- CI 矩阵加 `fail-fast: false`，两个 Python 版本都会跑完
- `test` job 增加 `python -V` / `pip freeze` 输出，便于定位环境差异
## v0.6.0 — 2026-12-03

登录与账号（L2 小型团队版的第一块）。

- 新增 `syncguard/auth.py`
  - 密码 PBKDF2-HMAC-SHA256（20 万轮 + 每用户随机盐），只用标准库
  - 会话为 HMAC 签名 cookie（HttpOnly + SameSite=Lax，8 小时过期），服务端不存 session 表
  - 三种角色：`viewer`（只读）/ `operator`（可执行）/ `admin`（可管理账号）
  - 账号存 `SYNCGUARD_HOME/users.json`，与目标库解耦
- 新增 CLI：`user init / list / add / passwd / disable / enable`
  - **不开放注册**：账号只能由管理员创建；首次 `user init` 生成随机密码的 admin
- Web：全站登录守卫（未登录跳 `/login`，`/api/*` 返回 401）、登录页、退出、`/healthz`
  - `viewer` 提交 `/action/*` 会被拒绝
- `run_web.py`：支持 `SYNCGUARD_HOST`（默认 127.0.0.1；`0.0.0.0` 时打印局域网地址）
- `requirements.txt` 补 `Jinja2` 与 `httpx`（此前漏了，模板与接口测试需要）
- 新增 11 个用例（密码/会话/角色/停用/登录流程/未登录拦截/只读账号被拒）

已知边界：CSRF 目前只靠 SameSite=Lax，尚未加入一次性 token。
## v0.5.1 — 2026-12-03

CI 修复：`test-pg` job 在 GitHub 上失败。

- 建库改用 `docker exec <postgres 容器> psql`，不再依赖 runner 是否安装 psql 客户端
- 新增连接自检步骤（打印 `server_version`）
- PG job 同时跑 `tests/test_pg.py` 与 `tests/test_mapping.py`（映射端到端纳入 CI）
- 失败时自动 `docker logs` 输出数据库日志，便于定位
## v0.5.0 — 2026-12-03

字段映射 + 码值映射（PG→PG）。

- 新增 `syncguard/mapping.py`：映射规格（YAML）→ 校验 → DDL → 转换 → 复用现有同步引擎
  - 5 种转换：直取 `source`、常量 `const`、类型转换 `cast`、码值映射 `code_map`、拼接 `concat`
  - 码值映射查目标库 `std_code_item`；**未命中置 NULL 并计数**（不静默放过）
  - 不做任意 SQL 表达式，也不做自动推断
- 新增 CLI：`map --job <规格> --do validate|ddl|sync [--apply] [--reset]`
- 映射在**抽取阶段**完成：分片、双提交点、崩溃恢复、四层对账全部沿用，不另写一套同步逻辑
- 目标表 DDL 由映射的 `type` 生成，沿用 `_batch_id/_shard_no/_row_hash/_loaded_at`
- 示例：`jobs/map_outpatient_diag.yaml`（`src_visit_diag` → `dwd_visit_diag_map`）
- 修复：`init_all(force=True)` 在映射作业下不再误删源表、不再动标准化视图；`init --force` 现在会一起清 `ctl_quality`
- 新增 6 个用例（5 种转换、码值命中/未命中、4 类校验失败、PG 端到端）
## v0.4.0 — 2026-12-03

作业引用连接名。

- `jobs/*.yaml` 的 `source` / `target` 支持 `connection: <名称>`，与 `dsn:` **二选一**
  - 同时写两者、或两者都不写 → 配置错误并给出明确提示
  - 连接名通过 `connstore` 解析；找不到时提示先跑 `syncguard conn list`
- 老写法 `dsn:` 完全兼容，仓库内 4 个原有 job 配置无需修改
- 新增示例 `jobs/outpatient_diag_conn.yaml`（引用 `demo_pg_src` / `demo_pg_dst`）
- 仓库内 demo 连接补为两条：`demo_pg_src` / `demo_pg_dst`（均无密码）
- 新增 5 个用例，覆盖连接解析、未知连接、二选一冲突、缺省报错、全部 job 文件可加载
## v0.3.1 — 2026-12-03

连接档案（密码不落盘）。

- 新增 `syncguard/connstore.py`
  - 只存非密码字段；**DSN 里带密码会被直接拒绝**，从源头杜绝"密码进文件"
  - 真实连接默认落在仓库外 `SYNCGUARD_HOME`（缺省 `D:\GitHub\sync-guard-data`）；
    仓库内 `connections.yaml` 只放 demo 连接，可公开
  - local 档案优先于 repo：同名以 local 为准
- 新增 CLI：`conn add / list / test / rm`
  - `conn test` 在交互终端下用 `getpass` 当场要密码，只在内存拼进 DSN，不写文件、不打印
- 新增 8 个用例（含"拒绝带密码 DSN"与"local 覆盖 repo"）
## v0.3.0 — 2026-12-03

第一步：**SQL 方言判定**（为接入 MySQL 等异构库打底，不改动现有同步逻辑）。

- 新增 `syncguard/dialect.py`
  - 声明层 `detect(dsn)`：按 scheme 判定 PostgreSQL / MySQL(MariaDB)；认不出就报错并列出支持列表
  - 探测层 `probe(dsn)`：连库取服务端版本，核对"声明的方言"是否属实（如 `mariadb://` 实际返回 MariaDB）
  - 能力表：占位符、标识符引号、upsert 关键字（`ON CONFLICT` vs `ON DUPLICATE KEY`）、游标、注释、时区等按方言声明；
    约定业务代码只问 `dialect.supports("能力")`，不再写 `if backend == "postgres"`
  - `mask_dsn()`：输出 DSN 前把密码替换为 `***`
- 新增 CLI：`python -m syncguard dialect [--list] [--dsn <连接串>]`
- 版本号统一为 `0.3.0`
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
- **测试**：40 个用例（PostgreSQL）。
## v0.1 — 2026-12-02

首个公开版本，完成"不丢、不重、可续跑、可追责"的最小闭环：

- **分片同步**：keyset 分页 + 按分片列范围规划分片，避免不稳定排序导致的断点漂移
- **崩溃恢复**：每分片两个提交点（数据提交 / 检查点提交），识别"数据已落库但检查点未写"的未知状态分片，按写模式清理残行或直接重写
- **行级批次标识**：`_batch_id` / `_shard_no` / `_row_hash` / `_loaded_at`，支持按批次定位与回滚
- **四层对账**：L1 提交状态 / L2 行数 / L3 主键多重集 / L4 内容指纹；L3、L4 采用目标端全表口径，可抓跨批次重复
- **数据标准**：4 套国标码表、13 个字段的"有国标 / 院内自定义"判定、标准化视图、PASS/WARN/FAIL 三档校验
- **数仓目录**：元数据快照与结构漂移检测（加列/删列/改类型/加表/删表）
- **可视化看板**：FastAPI + Jinja2，批次、对账、码表、目录四个页面
- **工程化**：25 个 PostgreSQL 测试，GitHub Actions 双 Python 版本 CI
- **对照实验**：6 个场景 × PostgreSQL 18，数据见 `experiments/results/`

已知边界（单进程、无 CDC、UPSERT 覆盖 `_batch_id` 等）见 README「已知边界」一节。