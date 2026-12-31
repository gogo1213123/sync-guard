# 医疗数据同步可靠性保障平台（sync-guard）

![tests](https://github.com/gogo1213123/sync-guard/actions/workflows/tests.yml/badge.svg)

一个针对**跨库批量同步**的可运行 Demo：解决"不丢、不重、可续跑、可追责"。

需求不是编的：来自医疗 ETL 实践中反复出现的真实故障——
断点漂移、数据与断点不同事务、无幂等、无对账、批次无法归因、源端空表静默清空。
本仓库把这些故障抽象成可复现的实验，再给出可验证的解法。

> 所有数据由程序生成，不包含任何真实医院、患者、表结构或连接信息。

> **架构**：按《数据仓库系统》架构图落地 —— 逐块对照见 [docs/architecture.md](docs/architecture.md)

---

## 三分钟验证（需要本机 PostgreSQL）

```powershell
git clone https://github.com/gogo1213123/sync-guard.git
cd sync-guard
pip install -r requirements.txt psycopg2-binary

# 先按下方「主目标：PostgreSQL」建库 + sg_test schema，并配置 SYNCGUARD_PG_SRC / SYNCGUARD_PG_DST
python -m pytest                                          # 全量测试（PostgreSQL）
python -m syncguard demo --job examples/jobs/outpatient_diag_pg.yaml --rows 5000
```

`demo` 会自己走完一条完整链路：生成 5000 行模拟数据 → 分片同步 → 人为崩溃 → 断点恢复
→ 四层对账（全 PASS）→ 删掉 3 行再对账（L2/L3/L4 必须 FAIL）→ 按批次回滚。

只想看界面：`python run_web.py`，然后打开 <http://127.0.0.1:5000>。

---

## 版本历史

| 版本 | 能力 | 一句话 |
|---|---|---|
| v0.1 | 同步引擎 | 分片双提交点 + 行级批次标识 + 四层对账 + 国标码表 + 数仓目录 |
| v0.2 | 可靠性补强 | 覆盖前镜像回滚、归并对账、多进程抢占、质量规则、批次指标 |
| v0.3.0 | 方言判定 | PostgreSQL / MySQL 的能力表 + 连接探测 |
| v0.3.1 | 连接档案 | `conn add/list/test/rm`，密码永不落盘 |
| v0.4.0 | 作业引用连接 | `source/target` 可用 `connection:` 代替 `dsn:` |
| v0.5.0 | 字段映射 | 直取 / 常量 / 类型转换 / 码值映射 / 拼接，PG→PG 跑通 |
| v0.6.0 | 登录与账号 | viewer / operator / admin 三角色，首启随机初始密码 |
| v0.7.0 | 新版前端 | Vue 3 SPA 挂在 `/app`，`/api/v1/*` + CSRF |
| v0.7.2 | 连接只读修复 | 仓库内 demo 档案禁止界面删除（事故回归） |
| v0.7.3 | 采集目录建仓 | DOCX → spec → 建表 DDL + 溯源链路骨架 |
| v0.7.4 | 可视化查询 | 选连接 / 表 / 字段直接看数，只读、元数据白名单、LIMIT 夹紧 |
| v0.7.8 | 运行记录 | 批次列表 + 详情（指标 / 分片 / 四层对账）+ 立即对账 |
| v0.8.0 | 指标开发 | 规则表 xlsx → 模块 → 三件套 → 装载 → 校验 + 看板 |
| v0.9.0 | 数据管理① | 按架构图落地：数据质量页 + 数据标准页（`docs/architecture.md`） |
| v0.9.1 | 数据管理② | 数仓目录页 + 映射页（侧边栏「建设中」清零） |
| v0.10.0 | 元数据管理 | 血缘关系分析 + 指标算法 + 存储周期（`/app/metadata`） |
| v0.10.1 | 数据分层 | 7 层数据分层模型 + `/app/layers`（作业 `layer:` 标注） |
| v0.11.0 | 安全 + 接口校验 | 分级分类/脱敏（`/app/security`）+ 接口质量校验（`/app/quality` 卡片） |
| v0.12.0 | 作业调度 | 获取层 ETL 调度：cron 定时跑作业（`/app/schedule`，本地 JSON 调度配置） |
| **v1.0.0** | **收口** | 15 张页面截图重拍、三分钟验证补指标链路、文档收口 |
| v1.1.0 | 企业模型 | 主题聚合（`aggregate` 作业：group_by + count/sum/avg/min/max，示例 `dm_visit_dept`） |
| v1.2.0 | 界面改版 | 分组侧栏 + 图标、彩色 KPI 卡、快捷入口、浅/暗双主题；功能 0 删减 |
| v1.3.0 | 数据开发工作台 | 参照 DataWorks：8 个顶层模块 + `/app/studio` 工作流 DAG（资源树 / 作业节点 / 依赖 / 属性面板） |
| v1.3.1 | 树错位修复 | 工作流图标被 `.flow` 类冲突绝对定位 → 画布容器改名 `.canvas-flow`；点工作流不再折叠树 |
| v1.4.0 | 使用指南 + 命名统一 | 新增 `/app/guide`（上手 6 步 / 模块地图 / 名词解释 / 常见任务）；节点→作业、中文工作流名、色块两字、单页模块不画侧栏 |
| v1.5.0 | 数据层中间层 | 轻度 `dws_visit_dept_diag` · 融合 `dwm_visit_lab`（新增 `kind: join`）· 中度 `dwa_dept_lab` 三个示例作业 |
| v1.6.0 | 用户管理页 | 账号从 CLI 搬到界面：建用户 / 改角色 / 重置密码 / 启停（admin 专用；最后一个 admin 不可停用或降级） |
| v1.7.0 | 异步任务队列 | `taskq.py` + `/api/v1/tasks` + `/app/tasks`：作业异步执行、状态/日志轮询（任务队列页 + 作业页弹窗） |
| v1.8.0 | BI 报表雏形 | `report.py` + `reports/*.yaml` + `/api/v1/reports` + `/app/report`（纯 CSS 条形图 + 明细表） |
| v1.9.0 | 权限即时生效 | `verify_session` 回查本地账号文件（停用/降级立即生效）；导航「用户管理」仅 admin 可见 |
| v1.10.0 | PostgreSQL 单线 | 演示作业全部改 PostgreSQL；删除旧本地演示库与 `outpatient_diag.yaml` |
| v1.11.0 | 收尾修复 | 内置报表改 PG 数据源；`aggregate` 支持 `null_label`（NULL 归入「未知」）；用户创建 201 / 校验错误统一 JSON；`/users` 路由守卫 |
| v1.12.0 | 导航与首页改版 | 8 顶栏 → 5 工作域 + 管理员「系统管理」；常驻左栏 + 页内子标签；任务优先首页；`Ctrl+K` 页面搜索 + 最近访问；作业/运行/质量/调度/血缘中文化；目录与数据标准非属主 `42501` 权限修复 |
| v1.13.0 | 聚焦核心流程 + 业务表名 | 主导航收敛为 4 项（首页 / 同步作业 / 数据资产 / 更多功能）；首页明确“选择作业 → 预检 → 运行 → 对账”四步；新增表/作业中文业务名映射与「业务表 / 内部表」切换；README 清理经历相关表述 |
| v4.0.1 | 操作员可管连接 | 新建 / 删除连接从 admin 放宽到 operator（只读仍 403）；`admin_only` 标记仍只有管理员能设；非管理员不能写 `store=repo`、也删不了 admin_only 连接（404） |
| **v4.0.0** | **账号工作区隔离** | 每个账号一个工作区 `SYNCGUARD_HOME/users/<账号>/`：作业 / 映射、工作台、调度、任务、规则表、运行记录都按账号隔离；升级自动把旧共享数据迁进 admin 工作区；`ctl_batch` 加 `owner`（批次 / 作业锁按账号）；CLI `--user` |
| v3.1.0 | 测试库仅管理员可见 + 20M 验证入档 | 连接档案 `admin_only`（仅 admin 可见 / 可用；非 admin 列表不可见、按名访问 404）；仓库 demo 连接与本机 syncguard_src/dst 已标上；README 新增「2000 万行验证（v3.0.2 实测）」 |
| v3.0.2 | 同作业单实例锁 | `engine.job_lock()`：`pg_try_advisory_lock(hashtext('syncguard:'||job))` —— 同一作业同时只允许一个批次（`run` / `run_parallel` 父进程拿，worker 不重复拿）；拿不到抛 `JobBusy`（API 409 / CLI 4），不建批次 |
| v3.0.1 | upsert 归属 + 回滚核验 | 加 `_first_batch_id`（首次写入批次，upsert 覆盖不改）；回滚 `conflicts` 能数出「本批创建后被更晚批次覆盖」的行（只统计不删）；L2 详情加 `first_batch_rows`；老目标表 init/run 时自动补列并用 `_batch_id` 回填 |
| v3.0.0 | 删掉指标开发 | 移除 `/app/indicators`、`syncguard/indicator.py`、`/api/v1/indicators*`、`cli indicator`、`ctl_indicator`、`/metadata/algorithms`（指标算法）与演示规则表；`_sql_type` 挪到 `sqltypes.py` 给聚合 / 融合用（不兼容 → 主版本 3.0.0） |
| v2.1.0 | 调度改日期选择器 + 工作台能干活 | 调度页去掉 cron 输入框，改「执行时间（年-月-日 时:分）」选择器（内部换算 cron）；开发工作台：节点 预检/初始化/运行 + 按依赖「运行整个工作流」；节点可拖动、树枝状连线、右键菜单（重命名工作流等）；布局存 `SYNCGUARD_HOME/studio.json`（GET/PUT `/api/v1/studio`） |
| v2.0.1 | 审查收口 | 标识符白名单下沉到配置层、500 不回显异常原文、登录限流与账号枚举防护、上传 / 队列容量上限；keyset 改复合游标（重复分片列不再丢行）、`single` 崩溃记账、批次完成校验、源端缩水熔断、`ctl_shard` 抢占 `RETURNING`、回滚前镜像异常上抛、`localstore` 跨进程文件锁 |
| v1.14.0 | PostgreSQL-only | 彻底移除旧本地嵌入式库：数据层 / 查询 / 报表 / DDL / 方言 / 测试 / CI 统一 PostgreSQL；账号 / 调度 / 任务元数据改 JSON 文档；测试使用 `sg_test` 隔离 schema |
| v1.14.1 | 文档收尾 | README / CHANGELOG 清理经历时长相关字样；全仓库无旧本地库引用 |
| v2.0.0 | 运行记录不再认错作业 | 映射规格（带 fields）不再被当默认同步作业 → 不再报 `ConfigError: 缺少 'columns'`；运行记录 / 质量等页面能读映射规格（映射页「同步」写的批次也能看）；聚合 / 融合 / 指标作业不写批次 → 空列表不报错；版本号改 SemVer，从 2.0.0 起 |
| v1.20.1 | 分片列必须是整数 | 映射设计器把非整数列选成分片列时，保存 / 校验就拦住（M008 + 保存 422 + 下拉置灰），不再等到运行时 `ValueError: invalid literal for int()` |
| v1.20.0 | 先探库、再改结构 | 表不是当前账号建的（DBA 预建 / 历史遗留）也不再撞 42501：新 `dbprobe` 连库先解析（对象在不在 / 属主是谁 / 有没有权限），DDL 表或索引已存在就跳过，缺对象没权限就提示「属主是谁、让谁跑哪条 SQL」；映射校验加 M007 属主/建表权限、预检加 PRE-11；测试连接返回 current_user / schema / can_create |
| v1.19.0 | 导入规则表 + 规则表文件夹 | 预置的 35 张标准表拿走；网页「导入规则表」（系统文件框默认桌面）选 .docx / .xlsx / .csv / .txt → 解析入库；每次导入归一成统一格式 CSV 存 `SYNCGUARD_HOME/rule_tables/`（可 Excel 打开 / 可再导入 / 删文件即失效），网页「已导入 N 个文件」可管理删除；`SYNCGUARD_HOME` 默认路径可移植（未设环境变量且无老目录 → 有 D 盘用 `D:\sync-guard-data`，没 D 盘用 `~/sync-guard-data`） |
| v1.18.2 | 无权限表提示 | 表清单只列当前账号能 SELECT 的表；表存在但没权限时给 403「没有 SELECT 权限（属主 xxx）」，不再 200 返 0 列显示「没有读到字段」 |
| v1.18.1 | 旧进程提示 | 前端 bundle 注入版本号，与 `/healthz` 的后端版本不一致时顶部提示「请重启 run_web.py」；404 文案点明接口不存在 |
| v1.18.0 | 拖拽式字段映射 | 字段映射页拖拽设计器（源字段 → 标准表 / 数据库表字段，自动匹配候选）；标准表目录存 `SYNCGUARD_HOME/std_tables.json`；主键允许改名直取 |
| v1.17.0 | 失败收尾 + 窗口更好用 | 运行异常 / 超时卡死的批次自动落 `failed`（不再一直「运行中」）；作业对话框可拖动、可缩放（双击手柄复位）；新建默认填作业名与上次用的连接 |
| v1.16.0 | 作业更好用 | 主键自动识别（目标表唯一索引 / 源表主键，可改）；建好的作业可「编辑」（名称不可改）；刷新有最短 loading 与「最近刷新 HH:mm:ss」 |
| v1.15.1 | 连接向导防呆 | 选 PostgreSQL 不再预填 postgres 用户/库名（改为留空 + 必填）；必须「测试连接」成功才能保存连接；作业对话框的表清单失败提示指向「数据连接」 |
| v1.15.0 | 自建作业 | 应用只读用户作业目录 `SYNCGUARD_HOME/jobs`，8 个演示作业移到 `examples/jobs/` 只作参考；作业页「新建作业」选连接/表/字段/主键/写入模式 → 预检 / 初始化 / 运行 / 删除 |

---

## 主目标：PostgreSQL

这个组件是为 PostgreSQL 写的跨库同步：源库、目标库是**两个独立 database**，两条独立连接，
没有跨库事务——和真实生产环境的约束一致。

一次性准备（用管理员账号执行，仅本地演示用）：

```sql
CREATE ROLE syncguard LOGIN PASSWORD '<自定一个本地口令>';   -- 只在本机 demo 用，别写进仓库
CREATE DATABASE syncguard_src OWNER syncguard;
CREATE DATABASE syncguard_dst OWNER syncguard;

-- 分别在 syncguard_src 和 syncguard_dst 中执行（测试隔离 schema）
CREATE SCHEMA sg_test;
```

```powershell
cd <项目目录>
. .\local_env.ps1                                   # PGPASSWORD + 两个 DSN（该文件已 gitignore）
python -m pytest -v                                 # 全量测试（使用 sg_test 隔离 schema）
python -m pytest tests/test_pg.py -v               # 仅 PG 端到端回归
python -m syncguard demo --job examples/jobs/outpatient_diag_pg.yaml --rows 20000
python experiments/run_matrix.py --backend pg       # 六场景矩阵（PG 版）
```

已在 **PostgreSQL 18.4** 实测：崩溃→恢复→对账→回滚全流程通过，
六个场景的完整结果见 `experiments/results/matrix_pg.md`。

数据同步、查询、报表、测试与 CI 全部只使用 PostgreSQL；本地账号 / 调度 / 任务队列元数据使用
`SYNCGUARD_HOME` 下的 JSON 文档，不再依赖嵌入式数据库。


### 表不是当前账号建的也能用（先探库，再改结构）

PostgreSQL 有个坑：`CREATE INDEX IF NOT EXISTS` 即使索引**已经存在**，也会先检查「你是不是这张表的属主」，
非属主账号直接 42501（`必须是表 xxx 的属主`）。现实里的库往往不是应用账号建的（DBA 预建、历史遗留、别的账号建的），
所以 sync-guard 不假设「表一定是我建的」：连上库后先解析一遍（对象在不在 / 属主是谁 / 当前账号能不能建），
再决定每条 DDL —— 已存在就跳过；缺对象又没权限，就给一条能照着做的提示
（缺什么、属主是谁、让属主跑哪条 SQL，或 `ALTER TABLE xx OWNER TO 当前账号`），而不是一句 42501。

- 映射页「校验」的 **M007**、作业页「预检」的 **PRE-11** 会先把目标表属主 / 建表权限报出来
- 数据连接「测试连接」会返回当前账号 / 默认 schema / 能不能建表
- 只写数据（INSERT / UPDATE / DELETE）本来就不需要属主，只有建索引 / 改结构 / DROP 才要

## 可视化看板

```powershell
python run_web.py        # 或 PyCharm 运行配置「⑨ 启动可视化」
```

打开 <http://127.0.0.1:5000> 会跳到新版界面 `/app/`；接口文档（FastAPI 自动生成）在
<http://127.0.0.1:5000/docs>。

**v0.7.3 起只有一套界面**：旧 Jinja 页面连同 `/action/*` 表单接口一起删除，能力迁到 SPA（`/app`）与命令行：

| 能力 | 界面入口 | 命令行 |
|---|---|---|
| 同步看板 / 批次详情 | `/app/runs` | `python -m syncguard status --job ...` |
| 数据标准 | `/app/std` | `python -m syncguard std --job ... --do all` |
| 数据质量 | `/app/quality` | `python -m syncguard quality --job ...` |
| 数据表 | `/app/catalog`（仅 PostgreSQL） | `syncguard/catalog.py` 函数 |
| 字段映射 | `/app/mapping` | `python -m syncguard map --job ... --do validate|ddl|sync` |

演示动作同理走命令行（`gen` / `run` / `run --fault crash` / `reconcile` / `rollback`），
界面本身不含业务逻辑。

### 新建自己的同步作业

应用只读**用户作业目录**（默认 `SYNCGUARD_HOME/jobs`，可用 `SYNCGUARD_JOBS_DIR` 覆盖）；
仓库里的 `examples/jobs/*.yaml` 只是参考示例，不会出现在界面的作业列表里。

1. 在「数据连接」（`/app/connections`）配好源库 / 目标库连接
2. 打开「同步作业 → 作业」，点右上角「新建作业」：选源连接与源表、目标连接与目标表（表清单从库里读，也可手输）
3. 主键**自动识别**：选完源表先按源表主键 / 唯一键带出，选完目标表再按目标表主键 / 唯一索引覆盖（upsert 要目标端唯一索引）；可随时手改，改过之后不再自动覆盖
4. 同步字段默认全选，分片列默认整数列 `row_id`，写入模式 `upsert`（更新写入）/ `insert`（追加写入）
5. 回到列表：预检 → 初始化（非破坏性补建表结构）→ 运行（异步任务 + 实时日志）→「运行记录」对账；建好的作业可点「编辑」改配置（作业名不可改），不需要的作业可删除
6. 对话框可拖动标题栏移动、右下角手柄缩放（双击手柄恢复默认大小）；新建时会带默认作业名与上次用的连接

作业配置就是 `SYNCGUARD_HOME/jobs/<作业名>.yaml`，格式与 `examples/jobs/` 里的示例一致，可照着改。
### 表与字段注释

源端 1 张 + 目标端 12 张，共 13 张表、116 个字段全部带中文注释，Navicat 设计表视图直接可见：

```powershell
python -m syncguard comment --job examples/jobs/outpatient_diag_pg.yaml
```

`init` 建表时也会自动写入注释，重建表不会丢。

---

## 数据标准（码表）

码表不是"随便找几个码值写进去"，每条都必须能追溯到标准号：

| 码表 | 标准号 | 标准性质 | 核实状态 |
|---|---|---|---|
| 性别 `GENDER` | GB/T 2261.1-2003 | 国家标准 | 已核实（全量 4 条） |
| 就诊类型 `VISIT_TYPE` | WS/T 364-2023 | 卫生行业标准 | **待核对**（码值占位，不参与判定） |
| 疾病诊断 `DIAG_ICD10` | GB/T 14396-2016 | 国家标准 | 已核实（标准号，仅示例条目） |
| 行政区划 `REGION` | GB/T 2260 | 国家标准 | 已核实（标准号，仅示例条目） |

同样重要的一点：**不是所有字段都有国标**。就诊流水号、患者主索引、医生工号、院内科室编码
从来就没有全国统一码，只能是院内字典。仓库把这 13 个字段逐个登记了"有标准 / 院内自定义"，
不假装它们有国标（见 `syncguard/standards.py` 的 `FIELD_STANDARDS`）。

```powershell
python main.py std --job examples/jobs/outpatient_diag_pg.yaml --do all
```

- `--do seed` 写入码表（幂等，重复执行不产生重复行）
- `--do view` 建/刷新标准化视图 `v_dwd_visit_diag_std`（码值 → 标准名称 + 命中标记）
- `--do check` 码表校验：PASS / WARN / FAIL 三档
- 界面入口：侧边栏「数据标准」（`/app/std`）

**一个刻意的设计**：演示数据默认注入 1% 非国标码值（`--dirty 0.01`），
所以典型结果是 **四层对账全 PASS，同时码表校验 FAIL 2 项**——同步没错，是上游数据脏。
跑批成功不等于数据可用，这两件事必须分开看。

细节与踩坑（临床版 ICD 差异、区划码≠机构码、码表版本管理）见
[docs/data_standards.md](docs/data_standards.md)；
码表还没核实完的条目，按 [docs/standard_lookup_checklist.md](docs/standard_lookup_checklist.md)
的清单逐条核对，再用 `tools/import_standard.py` 导入。

---

## 核心机制

```
源库 ──keyset 分页──> 抽取 ──写入(带批次列)──> 目标库
                         │                        │
                         └──> 控制面 ctl_* 表 <───┘
                              批次 / 分片状态 / 审计 / 对账结果
```

**1. 每个分片两个提交点**

```
T1  置分片 running
T2  写数据 ──────────────── 提交（数据已落库）
     ← 崩溃窗口：数据在，检查点没写
T3  置分片 data_committed
T4  置分片 committed
```

崩溃后能识别出"状态是 running 但库里有 5000 行"的分片，这就是"未知状态分片"。

**2. 目标端每行带身份**

`_batch_id`（最后一次写入的批次）、`_first_batch_id`（首次写入的批次，upsert 覆盖不改）、`_shard_no`、`_row_hash`、`_loaded_at`。
有了它，才能回答"这批数据是哪次跑出来的""这批创建的行现在归谁""按批次回滚要删哪些行"。

**3. 两种恢复策略（按写模式区分）**

| 写模式 | 恢复动作 | 为什么 |
|---|---|---|
| `insert`（追加） | 先按 `(_batch_id,_shard_no)` 删残行，再重写 | 追加写不幂等，必须清理 |
| `upsert` | 直接重写，不删 | 结果相同；删除反而可能删掉被本批覆盖的旧行 |

**4. 四层对账（只查行数是假对账）**

| 层 | 查什么 | 能抓什么 |
|---|---|---|
| L1 提交状态 | 批次与全部分片是否 committed | 作业"看起来成功"但分片没走完 |
| L2 行数 | 源端分片范围行数 vs 目标端本批行数 | 丢数、重复写入 |
| L3 主键集合 | 主键多重集合差异（目标端全表口径） | 跨批次重复、键错位 |
| L4 内容指纹 | 目标端按业务列**重算** md5 后比对 | 行数对、主键对，但字段被改 |

L4 刻意**不信任** `_row_hash` 列本身：它用业务列重算，再顺带比对
`_row_hash` 是否与内容一致。否则改数据不改 hash 就能骗过对账。

---

## 回滚、并发与质量

| 能力 | 怎么用 | 解决什么 |
|---|---|---|
| 覆盖前镜像 | 自动：upsert 前把将被覆盖的旧行写入 `ctl_before_image` | 回滚能**还原**旧值，而不只是删掉本批写入 |
| 多进程分片抢占 | `python -m syncguard run --job ... --workers 4` | 分片只被一个进程处理（PG 用 `FOR UPDATE SKIP LOCKED`） |
| 配置化质量规则 | `python -m syncguard quality --job ...` | 非空率 / 值域 / 范围 / 唯一，和码表校验互补 |
| 批次指标 | `python -m syncguard status --job ...` | 墙钟、吞吐、最慢分片，排障不用猜 |

---

## 新版界面（`/app`）

Vue 3 + Element Plus 的单页应用，`/` 自动跳转到 `/app/`。默认只露出 4 个主入口（首页 / 同步作业 / 数据资产 / 更多功能），其余能力收在「更多功能」；表名与作业名显示中文业务名，物理名保留在副标题。信息架构的官方参考与取舍见 [docs/ux-direction.md](docs/ux-direction.md)。

```powershell
# 首次构建前端（需要 Node）
scripts\build_web.ps1

# 启动后访问
python run_web.py            # http://127.0.0.1:5000/app
```

| 功能 | 路径 | 说明 |
|---|---|---|
| 登录 | `/app/login` | 账号由管理员创建 |
| 首页 | `/app/` | 产品说明 + 四步同步流程 + 数据源/可用作业/最近同步 + 最近一次同步 |
| 更多功能 | `/app/more` | 数据开发、运维调度、数据治理、数据服务与系统管理的统一入口 |
| 使用指南 | `/app/guide` | 四步上手 / 入口与页面（由导航自动生成）/ 名词解释 / 常见任务 |
| 作业 | `/app/jobs` | 新建自己的同步作业（选源/目标连接与表、主键与字段、写入模式）→ 预检 / 初始化 / 运行 / 删除；搜索 + 类型筛选 |
| 运行记录 | `/app/runs` | 批次列表 + 详情（指标 / 分片 / 四层对账 / 立即对账） |
| 数据连接 | `/app/connections` | 测试连接（密码只进内存）、admin 可增删 |
| 数据表 | `/app/catalog` | 业务表 / 内部表切换；中文业务名 + 分层 + 字段/注释覆盖/快照/结构变更 |
| 数据质量 | `/app/quality` | 质量规则 + 校验结果（通过 / 警告 / 未通过） |
| 开发工作台 | `/app/studio` | 工作流资源树 + 作业节点 DAG 画布 + 属性面板；节点可拖动（位置存 `SYNCGUARD_HOME/studio.json`）+ 树枝状连线；右键菜单：重命名工作流 / 预检 / 运行 / 初始化 / 查看运行记录 / 复制作业名 / 恢复自动位置…；左侧「工作流」空白处右键可**新建工作流**（节点右键加入/移出）；「运行整个工作流」按依赖顺序逐个跑（失败即停） |
| 字段映射 | `/app/mapping` | 拖拽设计器：左源字段 → 右目标字段（标准表 / 数据库表），自动匹配候选、主键、码值映射；校验 / DDL / 同步 |
| 作业调度 | `/app/schedule` | 获取层 ETL 调度：cron 定时跑同步作业 + 调度记录 |
| 任务队列 | `/app/tasks` | 异步作业列表 / 状态 / 实时日志；作业页「运行」走异步 |
| 元数据 | `/app/metadata` | 血缘关系分析 / 数据存储周期分析 |
| 数据分层 | `/app/layers` | 接口层 → 存储层 → 轻度 → 融合 → 中度 → 企业模型 → 信息子层 |
| 数据标准 | `/app/std` | 国标码表 / 字段标准覆盖 / 码表校验 |
| 安全管理 | `/app/security` | 字段分级分类（L1~L4）+ 脱敏样例 |
| 用户管理 | `/app/users` | 账号 / 角色 / 启停 / 重置密码（admin 专用，入口在「更多功能 → 系统管理」） |
| 数据查询 | `/app/query` | 登录连接后选表 + 字段，只读取数（最多 1000 行） |
| 数据报表 | `/app/report` | 只读 BI 报表：reports/*.yaml 定义 + 条形图 + 明细表 |

| 登录 | 首页 |
|---|---|
| ![](docs/screenshots/login.png) | ![](docs/screenshots/overview.png) |
| **更多功能** | **作业** |
| ![](docs/screenshots/more.png) | ![](docs/screenshots/jobs.png) |
| **运行记录** | **数据连接** |
| ![](docs/screenshots/runs.png) | ![](docs/screenshots/connections.png) |
| **数据表** | **数据质量** |
| ![](docs/screenshots/catalog.png) | ![](docs/screenshots/quality.png) |
| **开发工作台** | |
| ![](docs/screenshots/studio.png) | |
| **字段映射** | **作业调度** |
| ![](docs/screenshots/mapping.png) | ![](docs/screenshots/schedule.png) |
| **任务队列** | **元数据** |
| ![](docs/screenshots/tasks.png) | ![](docs/screenshots/metadata.png) |
| **数据分层** | **数据标准** |
| ![](docs/screenshots/layers.png) | ![](docs/screenshots/std.png) |
| **安全管理** | **用户管理** |
| ![](docs/screenshots/security.png) | ![](docs/screenshots/users.png) |
| **数据查询** | **数据报表** |
| ![](docs/screenshots/query.png) | ![](docs/screenshots/report.png) |
| **使用指南** | |
| ![](docs/screenshots/guide.png) | |

前端源码在 `webapp/frontend/`，构建产物在 `webapp/static/app/`（**已入库**）。
改完前端必须重新构建并一起提交，CI 会校验产物是否为最新。

---

## 可视化查询（v0.7.4）

`/app/query`：点「登录数据库」选连接 + 输密码 → 选表（可手输）→ 勾字段 → 查。只读，不会改库。

- 后端 `syncguard/query.py`：`list_tables` / `list_columns` / `select_rows`；接口 `POST /api/v1/query/{tables,columns,rows}`
- 安全：表名、字段名必须在数据库元数据里真实存在（白名单），标识符按方言加引号，`LIMIT` 服务端夹紧 1..1000；
  PostgreSQL 用只读会话 + `statement_timeout=15s`，MySQL 只执行构造好的 SELECT
- 密码仍不落盘：页面输入后只随请求进内存拼进 DSN
- 数据库登录态：登录一次后记在服务端内存会话（绑定 web 登录，8h），切页 / 刷新不用重输；
  点「断开」或退出登录即清空，服务重启失效
- 条件过滤：`字段 运算符 值`（= / != / 包含 / > / >= / < / <= / 为空 / 不为空），多条件 AND；
  字段走元数据白名单、值走参数绑定
- 支持 PostgreSQL / MySQL（驱动分别是 `psycopg2` / `pymysql`）

---

## 登录与账号（v0.6.0）

默认只监听 `127.0.0.1`（本机）。要让同事访问，用 `SYNCGUARD_HOST=0.0.0.0` 启动，
程序会打印局域网地址；账号由你创建，**不开放注册**。

```powershell
# 首次：建管理员（随机初始密码只打印这一次）
python -m syncguard user init

# 建账号（角色：viewer 只读 / operator 可执行 / admin 可管账号）
python -m syncguard user add --name zhangsan --role operator
python -m syncguard user passwd --name zhangsan
python -m syncguard user list

# 启动（只给本机用）
python run_web.py
# 给局域网用
$env:SYNCGUARD_HOST = "0.0.0.0"; python run_web.py
```

| 能力 | viewer 只读 | operator 操作员 | admin 管理员 |
|---|---|---|---|
| 看数据 / 查询 / 报表 | ✅ | ✅ | ✅ |
| 作业、映射、调度、规则表、质量、对账、任务 | ❌ | ✅ | ✅ |
| 连接：新建 / 测试 / 删除（本机档案） | ❌ | ✅ | ✅ |
| 「仅管理员可见（测试库）」连接 | ❌ | ❌ | ✅ |
| 用户管理（建号 / 改角色 / 重置密码 / 启停） | ❌ | ❌ | ✅ |

---

## 字段映射（v0.5.0）

把"源表字段 → 目标表字段"写成一份规格，校验、生成建表语句、按映射同步：

```powershell
python -m syncguard map --job examples/jobs/map_outpatient_diag.yaml --do validate   # 校验字段/主键/码表/类型
python -m syncguard map --job examples/jobs/map_outpatient_diag.yaml --do ddl        # 只打印建表语句
python -m syncguard map --job examples/jobs/map_outpatient_diag.yaml --do sync --reset
```

支持的 5 种转换：**直取 / 常量 / 类型转换 / 码值映射（查 `std_code_item`）/ 拼接**。

### 网页拖拽设计器（v1.18.0）

不用手写 YAML：打开「更多功能 → 字段映射」→「新建映射」：

1. 左边选 **源连接 + 源表**，拉出源字段；
2. 右边选 **目标**：标准表（来自两份 Word 采集目录，如 `ods_outpatient_info` / `t_patient`）或数据库表；
3. 把左边的源字段**拖到**右边目标字段行上（或点一下源字段再点目标行）；「自动匹配」会按字段名 / 中文名相似度先填一遍候选；
4. 每行可改：类型 / 非空 / `cast` / 码值映射 / 常量 / 拼接；勾选主键、选分片列；
5. 「保存映射」写进用户作业目录（`SYNCGUARD_HOME/jobs/<名字>.yaml`），然后照旧 校验 → DDL → 同步。

**标准表不预置**：点设计器里的「导入规则表」→ 系统文件框（Edge/Chrome 下默认打开桌面）→ 选 Word(.docx) / Excel(.xlsx) / CSV / 文本导出(.txt) → 解析进 `SYNCGUARD_HOME/std_tables.json`（本机、不进公开仓库）。每次导入还会归一成一份统一格式 CSV 存到 `SYNCGUARD_HOME/rule_tables/<原文件名>.csv`（可 Excel 打开、可再次导入、删掉即失效）；设计器「已导入 N 个文件」里可查看和删除。CSV/XLSX 要有一行表头：`表名(可无) / 字段名(或字段代码、数据项代码) / 数据项(中文名) / 类型 / 长度 / 必填 / 主键 / 说明`。

```powershell
python -m syncguard spec --do import --file 核心数据集.docx --file 全民健康.txt   # 命令行导入（.docx 或文本导出）
python -m syncguard spec --do list                                               # 看已导入的标准表
python -m syncguard spec --do show --table t_patient
```
码值未命中会置 NULL 并计数——所以典型结果是 **四层对账 PASS、码值未命中若干行**：
同步是对的，数据本身不合规，这两件事必须分开看。

---

## 采集目录建仓（v0.7.3）

把省级采集目录 DOCX 直接转成可执行的建表语句和溯源链路骨架，省掉 579 个字段的手工誊抄。

```powershell
# 只看解析结果
python tools/gen_warehouse.py --docx "D:\docs\核心数据集.docx" --dry-run

# 生成 PG 建表语句 + 链路骨架（产物写仓库外，不进 Public 仓库）
python tools/gen_warehouse.py --docx "D:\docs\核心数据集.docx" ^
    --dialect pg --schema ods ^
    --out  %SYNCGUARD_HOME%\warehouse_pg.sql ^
    --lineage-out %SYNCGUARD_HOME%\lineages.yaml
```

- **支持两种版式**，自动识别：核心数据集（`序号|数据项名称|数据项代码|…|主键`）与全民健康目录（`字段名|数据项|类型|宽度|要求|…`）
- **输出**：`CREATE TABLE`（含复合主键与注释）、`lineages.yaml`（按实体域串联的逐跳追踪骨架）
- **实测口径**：核心数据集 V1.3 → 20 张表 / 579 字段；全民目录 → 15 张表 / 736 字段
- **已验证**：PG 18 上整段执行成功（20 表 / 579 列 / 20 主键，注释齐全）
- **未验证**：MySQL 版只是按语法生成，方言层未接，未在实例上跑过
- **依赖**：只需标准库（`zipfile` + `ElementTree`），不引入 python-docx

> 生成的是 **ODS 毛坯**：文档的必填约束原样落地（496/579 列 NOT NULL），
> 直接灌脏数据会大面积失败；DWD/保留层结构需另行设计。见「已知边界」。

---

## 连接管理（v0.3.1）

连接档案分两处，**密码永不落盘**：

| 位置 | 放什么 | 是否公开 |
|---|---|---|
| 仓库内 `connections.yaml` | 只放 demo（`demo_pg_src` / `demo_pg_dst`） | 是 |
| 仓库外 `SYNCGUARD_HOME`（未设时：老目录 `D:\GitHub\sync-guard-data` 存在就用它；否则有 D 盘用 `D:\sync-guard-data`，没 D 盘用 `~/sync-guard-data`） | 真实连接 | 否 |

仓库内档案是**只读**的：`conn rm` 和 Web 界面都不会删它（会直接报错），
因为它是跟着仓库走的 demo 数据。要改 demo 就直接编辑 `connections.yaml`，
或用 `conn add --store repo --force` 覆盖同名项。

```powershell
python -m syncguard conn list
python -m syncguard conn add --name mysql_local --dsn "mysql://root@127.0.0.1:3306/mysql"
python -m syncguard conn test mysql_local      # 当场提示输入密码，不回显
python -m syncguard conn rm mysql_local
```

规则：DSN 里**不能带密码**（带了会被拒绝）；`conn test` 把密码只在内存里拼进 DSN，
不写文件、不进日志、不打印（输出统一走 `mask_dsn`）。

v0.4.0 起，作业配置可以直接引用连接名，不用再写完整 DSN：

```yaml
source:
  connection: demo_pg_src      # 与 dsn: 二选一
  table: src_visit_diag
target:
  connection: demo_pg_dst
  table: dwd_visit_diag
```


### 仅管理员可见的连接（测试库，v3.1.0）

连接档案可以标 `admin_only: true` —— **只有管理员（admin）能看到 / 用到它**，其他角色（operator / viewer）
在「数据连接」列表里看不到，按名字访问 `/connections/{name}/columns|tables|test` 与 `/query/*` 也是 404
（别人看到的就是实际部署的那几条连接）。

- 界面：新建连接表单里勾「仅管理员可见（测试库）」；列表的「来源」列会给这类连接打「仅管理员」标
- 命令行：`python -m syncguard conn add --name demo_x --dsn ... --admin-only`
- 仓库 demo 连接（`demo_pg_src` / `demo_pg_dst`）已默认标上 `admin_only: true`
- v4.0.1：操作员（operator）也能新建 / 删除**本机**连接（此前只有管理员能建，操作员连数据库都连不上）；「仅管理员可见（测试库）」这个标记只有管理员能设，操作员按名删 admin_only 连接也是 404；非管理员不能写仓库内档案（`store=repo` → 403）

### 账号工作区隔离（v4.0.0）

每个账号一个独立工作区：`SYNCGUARD_HOME/users/<账号>/` —— 换账号登录看到的是自己的东西，
作业 / 映射规格、工作台布局、调度、异步任务、规则表与标准表、运行记录都按账号隔离。

```
SYNCGUARD_HOME/
  users.json / session.key / connections.yaml    ← 全局：账号、会话密钥、本机连接档案（管理员维护）
  users/<账号>/
    jobs/          作业 & 映射规格 YAML
    runs/          对账报告等运行产物（新建作业的默认 run_dir）
    studio.json    开发工作台布局
    scheduler.json 调度配置与运行记录
    tasks.json + task_logs/     异步任务与日志
    std_tables.json + rule_tables/  标准表目录 / 导入的规则表（统一 CSV）
    tmp/           docx 解析临时目录
```

- **升级迁移**：v3.x 的共享数据在 `SYNCGUARD_HOME` 根下；升级后第一次 `python run_web.py` 会把它们整体搬进
  `admin` 工作区（只迁一次，记在 `users/.legacy_migrated.json`）。老批次（`ctl_batch.owner` 为空）仍可见。
- **运行记录**：`ctl_batch` 加 `owner` 列 —— 新建批次记当前账号；`/runs` 只列自己的批次；
  `/runs/{batch_id}`、`/runs/{batch_id}/reconcile` 别人的批次 → 404；作业锁 key 带账号（同名作业互不阻塞）。
- **命令行**：`syncguard spec ... --user <账号>`、`syncguard schedule ... --user <账号>`（也可 `SYNCGUARD_USER`；
  只有一个启用账号时自动取它）。
- **连接档案仍是全局的**（`connections.yaml`，管理员维护，`admin_only` 决定非管理员能否看到）——
  账号隔离的是「账号自己的东西」，连接是这台机器的部署配置。

---

## 实验矩阵（真实跑出来的数）

30000 行、分片 5000 行、在第 3 个分片**数据提交后**强杀进程：

| 场景 | 设计 | 崩溃后已落库 | 恢复动作 | 恢复重读行 | 最终行数 | 重复行 | 缺失行 | 可按批次定位 | 可按批次回滚 |
|---|---|---:|---|---:|---:|---:|---:|:---:|:---:|
| S1 | 单事务 · 无批次列 · 追加写 | 0 | 重跑全量 | 30000 | 30000 | 0 | 0 | 否 | 否 |
| S2 | 分片提交 · 无批次列 · 追加写 | 15000 | 重跑全量 | 30000 | 45000 | **15000** | 0 | 否 | 否 |
| S3 | 分片提交 · 批次列 · 追加写 | 15000 | 断点续跑 | **15000** | 30000 | 0 | 0 | 是 | 是 |
| S4 | 分片提交 · 批次列 · UPSERT | 15000 | 断点续跑 | **15000** | 30000 | 0 | 0 | 是 | 是 |
| S5 | 重复执行 3 次 · 追加写（无唯一键） | - | 连续跑 3 次 | 90000 | 90000 | **60000** | 0 | 是 | 是 |
| S6 | 重复执行 3 次 · UPSERT（唯一键） | - | 连续跑 3 次 | 90000 | 30000 | 0 | 0 | 是 | 是 |

复跑：`python experiments/run_matrix.py`，结果写入 `experiments/results/`。

**怎么读这张表**

- S1 说明"单事务"不是安全，是**把风险推迟**：崩溃后一行不剩，还得全量重来；而且没有进度记录，不知道跑到哪。
- S2 是最常见的现场：分片提交有进度，但**没有身份**，重跑就是 15000 行重复。
- S3 和 S4 用**同一个崩溃点**做到 0 丢 0 重，恢复只重读 15000 行而不是 30000。
- S5/S6 说明幂等不靠自觉：**没有唯一键，跑三次就是三倍数据**。

---

## 2000 万行验证（v3.0.2 实测）

一次 2000 万行住院病案明细的跨库同步实测（模拟数据 · GB 口径 · 含 66 万行脏数据）——结论：**不丢、不重、内容一致**，
脏数据全部被质量层抓住、没有一条演变成传输错误。

| 项 | 数字 |
|---|---|
| 规模 | 20,000,000 行 / 21 个业务字段（`src_inpatient_record` → `dwd_inpatient_record`，住院病案明细） |
| 分片 | 100,000 行/片 × 200 片；`run --workers 4` 四进程抢占 |
| 灌源 | `COPY` 20,000,000 行 / 143 秒，业务主键 20,000,000 无重复（固定种子） |
| 运行 | 读 20,000,000 = 写 20,000,000，200/200 分片，0 错误；802.965 秒（24,907 行/秒） |
| 四层对账 | L1~L4 全 PASS：行数差 0、仅源有 / 仅目标有 0、重复键 0、内容指纹不一致 0 |
| 质量检查 | 4 FAIL + 1 WARN：性别码 200,175 / 区划 100,187 / 就诊类型 59,984 / 金额 200,849 / 科室空 99,907 —— 与注入量逐条相等；主键唯一 PASS |

- 口径：性别 GB/T 2261.1、行政区划 GB/T 2260（23 个示例码）、诊断 GB/T 14396（ICD-10，20 个示例条目）、
  就诊类型 1 门诊 / 2 急诊 / 3 住院、医保类型 1/2/3/9、出院转归 1/2/3/4/9
- 脏数据（按比例注入，全部被质量规则抓住，没有一条导致丢行 / 重行 / 内容差异）：性别码 `7` 1%、区划 `999999` 0.5%、
  科室空 0.5%、金额 -1 / 99999999 1%、就诊类型 `8` 0.3%
- 命令：`preflight → init → run --workers 4 → reconcile → quality`（全部走 `python -m syncguard ...`）
- 环境：单机 Windows + 嵌入式 PostgreSQL 16（`pgserver`），源 / 目标两个独立 database
- 说明：这是**正常路径**的验证（不含崩溃恢复 / 回滚 —— 那些见上面的「实验矩阵」与 `tests/`）；
  复现脚本是另一台机器上跑的，未入仓库

---

## 已知边界（v1 没做，以及为什么）

| 限制 | 原因 | 后续 |
|---|---|---|
| 不支持"先清空再写入" | 那正是源端空表静默清空目标的原因（源端为空时熔断） | 若必须支持，需配合快照重命名 |
| 不做 CDC / 增量水位线 | 先证明"同步可靠"，再谈"同步实时" | 二期 |

| 前镜像会随覆盖次数增长 | 每次覆盖存一份旧行快照，宽表 / 高频覆盖会放大存储 | 加保留期清理（按批次或时间） |
| 映射只验证 PG→PG | 方言层尚未接 MySQL，先验证"规格 + 校验 + 执行"这条链路 | v0.6 接 MySQL 后再做异构映射 |
| 映射不做自动推断 | 误映射的代价高于人工确认 | 后续做"候选建议 + 人工确认"，不直接执行 |
| 映射只有 5 种转换 | 刻意不执行任意 SQL 表达式，避免注入与不可控行为 | 更复杂转换按白名单逐步加 |
| 生成的 DDL 只有 ODS 层 | 采集目录只描述采集结构，DWD/保留层不在文档里 | DWD 单独设计，不复用生成器 |
| 生成表 NOT NULL 占 85% | 文档把「必填」当硬约束；ODS 直灌脏数据会大面积入库失败 | 加 `--relax` 后置校验 |
| 生成表无技术列、无二级索引 | 文档不描述 `_batch_id` / `_loaded_at`，也不描述查询模式 | 加 `--tech-cols` / `--indexes` |
| MySQL DDL 未在实例上验证 | 方言层尚未接 MySQL，只做了语法生成 | 接入 MySQL 后统一回归 |
| 调度错过窗口不补跑、无 TZ | 长任务跨过下一次触发时中间窗口会丢 | 记 `skipped` 并从上次计划时间推进 |

**v0.2 修掉的三条**：UPSERT 改写批次归属（→ 前镜像 + 回滚还原）、只支持单进程（→ `run --workers N`）、
PG 对账把整表读进内存（→ 服务端游标 + 按主键归并）。

---

## 与公司工作的边界

- 不含任何公司源码、表名、字段名、连接串、账号
- 不含任何真实患者或业务数据；模拟数据由 `syncguard/simulator.py` 生成
- 只借用"问题定义"，不借用实现
- 采集目录建仓的**代码**在仓库里；目录原文与派生出的字段清单、`lineages.yaml` 一律放仓库外
- 本目录可独立对外演示

---

## 目录

```
./  （仓库根目录）
├─ main.py               命令行入口（PyCharm / 命令行都从它开始）
├─ run_web.py            看板启动入口
├─ webapp/               Web 入口（FastAPI）+ SPA 构建产物（static/app）
├─ syncguard/            核心代码
│  ├─ db.py              PostgreSQL 连接、事务与批量写
│  ├─ localstore.py      本地 JSON 文档存储（users / scheduler / tasks）
│  ├─ schema.py          源/目标/控制面建表语句
│  ├─ control.py         批次登记、分片状态机、审计
│  ├─ extract.py         分片规划 + keyset/offset 分页
│  ├─ load.py            批次列写入 + UPSERT + 行指纹
│  ├─ engine.py          执行、两个提交点、崩溃恢复、回滚
│  ├─ reconcile.py       四层对账
│  ├─ preflight.py       跑批前预检
│  ├─ standards.py       数据标准：国标码表 / 字段对照 / 码表校验
│  ├─ quality.py         数据质量规则：非空率 / 值域 / 范围 / 唯一
│  ├─ metrics.py         批次指标：墙钟耗时 / 吞吐 / 慢分片
│  ├─ dialect.py         SQL 方言判定与能力声明（PostgreSQL / MySQL）
│  ├─ mapping.py         字段映射 + 码值映射（规格校验 / DDL / 转换）
│  ├─ sqltypes.py        数据类型 → SQL 类型（聚合 / 融合共用）
│  ├─ stdtables.py       标准表目录（两份 Word 采集目录 → std_tables.json）+ 字段相似度自动匹配
│  ├─ catalog.py         数仓目录：元数据扫描 / 快照 / 结构漂移
│  ├─ spec.py            采集目录 DOCX -> 字段/主键 -> 建表 DDL + 链路骨架
│  ├─ aggregate.py       企业模型：主题聚合（group_by + count/sum/avg/min/max）
│  ├─ join.py            融合中间层：两表等值关联成宽表（left/right + on + columns）
│  ├─ taskq.py           异步任务队列：tasks.json + 日志文件 + 单 worker（/api/v1/tasks）
│  ├─ report.py          BI 报表：reports/*.yaml 只读报表（白名单列 / 排序 / 限行）
│  ├─ layers.py          数据分层：作业 layer 标注 -> 7 层（接口层 → … → 信息子层）
│  ├─ lineage.py         元数据：表级血缘
│  ├─ security.py        安全：字段分级分类（L1~L4）+ 脱敏样例
│  ├─ interface.py       接口质量校验：源表体检（行数 / 主键 / 时间列 / 空值率）
│  ├─ scheduler.py       获取层 ETL 调度：cron 定时跑作业（scheduler.json）
│  ├─ jobstore.py        用户作业目录（SYNCGUARD_HOME/jobs）
│  ├─ simulator.py       模拟数据
│  └─ cli.py             命令行
├─ examples/jobs/        示例作业（应用默认不读取，供 CLI demo / 参考）
│  ├─ outpatient_diag_pg.yaml    PostgreSQL 版作业配置（dsn 直连）
│  ├─ dws_visit_dept_diag.yaml   轻度中间层（aggregate：科室 × 诊断）
│  ├─ dwm_visit_lab.yaml         融合中间层（join：就诊诊断 ⋈ 血常规）
│  └─ dwa_dept_lab.yaml          中度中间层（aggregate：融合宽表按科室汇总）
├─ tools/
│  ├─ import_standard.py 标准码值导入器（CSV/XLSX → std_code_item，支持 dry-run）
│  ├─ gen_warehouse.py   采集目录建仓器（DOCX → DDL / lineages.yaml）
│  └─ make_demo_rules.py 生成演示规则表（标准库 xlsx 写入）
├─ tests/                238 个测试（PostgreSQL + sg_test 隔离 schema；少数环境相关用例自动跳过）
├─ experiments/          对照实验矩阵（PostgreSQL）
├─ local_env.ps1         PG 环境变量（gitignored）
├─ docs/design.md        设计说明与面试讲解
├─ docs/data_standards.md 数据标准说明（哪些字段有国标、哪些没有）
├─ docs/standard_lookup_checklist.md 待核对标准的核对清单与导入流程
├─ .github/workflows/    CI：每次 push 自动跑测试
└─ LICENSE               MIT
```