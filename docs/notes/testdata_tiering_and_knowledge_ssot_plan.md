# `testdata` 双层存储瘦身、`testdata -> study` 单向桥接与 Dual-SSOT 知识治理执行计划

Status: proposed.

本文件是一份**自包含的跨仓执行蓝图与新 Session 交接规范**，供全新独立会话在主工作区 `<trunk>`（`/home/yong/src/xlab/jianwei/muon_wkspc`）直接读取并按序落地，无需回溯历史聊天记录。

> **生命周期约束（`muon-promote`）**：本计划所有阶段执行并验收闭环后，必须按 `platform/.agents/skills/muon-promote/SKILL.md` 将本文件状态更新为 `Status: historical`，并附上「原章节 -> 最终落点文档/代码」映射表。

---

## 1. 目标与总体架构决策（Overview & Architectural Decisions）

本计划协同完成三项已与 Owner 对齐的长期治理目标：

1. **`testdata/` 两级分层存储（`T1` 本地快迭代 + `T2` `jw-srv-dev` 远端归档）与本地瘦身（`96.1 GiB -> ~180 MiB`）**：
   - 在本机仅保留 `testdata/catalog.yml` 完整目录账本与总预算 `< 300 MiB` 的 **`T1` 快迭代数据集**（供日常 CTest、配置验证与 `< 2 s` 离线回归）；
   - 将全量多小时黄金标定/长测原始数据归档至 **`T2` 远端存储**（`MUON_DATA_REMOTE`，默认 `jw-srv-dev:/data/muon/testdata/golden`），本地安全驱逐（`evict`）大体积字节；
   - 在 `jw-srv-dev` 建立零拷贝批处理约定（`export MUON_DATA_ROOT=/data/muon/testdata/golden`），大块数据批处理直接在备份服务器就地执行。
2. **`testdata -> study/sources/` 单向数据源血缘桥接（不合并两仓、零 `.mcap` 复制）**：
   - 保持 `testdata/`（面向 CI/CTest 与算法回归的不可变数据集账本，`ADR-011`）与 `study/`（面向物理机制、`Q-*` 研究问题闭环、多源研究与经验沉淀的知识库，`ADR-0001..0007`）职责正交、**不合并两仓**；
   - 由 `study/sources/<source-id>/datapackage.json` 通过结构化字段 `upstream.testdata_refs` 单向引用 `testdata` 数据集版本，运行时按 `$MUON_DATA_ROOT` 解析，严禁在 `study/` 中复制 `.mcap` 原始文件，也严禁 `sources/` 反向依赖 `studies/` 或 `experience/`。
3. **双单一真源（Dual-SSOT）经验去重沉淀与 `INV-GOV-05` 跨仓引用门禁**：
   - **Class A（探测器物理 / 标定判据 / FAT 物理规程）**：唯一真源位于 `study/experience/`（`EXP-*`、`METHOD-*`、`WF-*`）；
   - **Class B（软件架构 / CLI 契约 / 自动化测试门禁）**：唯一真源位于 `platform/` 与各产品代码仓；
   - 跨界严禁双写复制，统一通过规范命名空间标识（`study:*` / `platform:*` / `testdata:<id>@<ver>`）单点引用，并由 `muon doctor` 新增 **`INV-GOV-05`** 机械化校验全工作区跨仓引用完整性。

---

## 2. 并行会话协同矩阵与前置保护检查（Pre-Flight Safety Guards — 新 Session 第一步必查）

### 2.1 三会话并行无冲突边界表

| 会话角色 | 工作目录 | 写权限仓 | 职责范围 | 与本任务的边界 |
|---|---|---|---|---|
| **Session 1** | `.worktrees/slowctrl-td28` | `instrument [rw]` | `TD-QUAL-28`（`StationHost` 异步域轮询与 `required_hv_stale` 容错） | **零交集** |
| **Session 2** | `.worktrees/calib-closure` | `core [rw]`, `instrument [rw]` | `TD-QUAL-23, 24, 26, 27`（三段式 `Seed-Calibrate -> Parameter-Tune -> Polish-Calibrate` 闭环） | **严禁本任务修改 `core/` 代码**；见下方说明 |
| **Session 3（本计划）** | `<trunk>`（`/home/yong/src/xlab/jianwei/muon_wkspc`） | `testdata [rw]`, `study [rw]`, `platform [rw]` | 本文档 Phase 1..3 | 不触碰任何 C++ 产品仓 |

> **关于 `core/tests/mcap_standalone_and_provenance_test.cc:1655, 1942` 的交叉点说明**：该测试文件中有两处对 `testdata/golden/shentie/v1/device_3/20260311_1835` 的路径探测，**在目录不存在时会自动 `SKIP`**。因此本任务在 `<trunk>` 退役并清理 `shentie@v1` **不会破坏** Session 2 的 CTest；这两行旧路径的重定向交由拥有 `core [rw]` 的 Session 2 顺手清理即可。

### 2.2 前置保护 G1：`study/` 131 个既有未提交改动保护（硬门禁）

- **`2026-12-30` 实测现状**：`study/` 当前位于分支 `study/shentie-device-3-field-2026`（`HEAD @ 0766149`），工作区存在 **131 个未提交修改/删除/新增文件**（将旧单体 `experience/workflows/W1..W3` 重构为 `ADR-0006` 模块化原子工作流 `WF-*`，且当前 `study/.venv/bin/python study/tools/check_governance.py` 已 `0 violations` 通过，无 `.git/index.lock`）。
- **硬门禁（Step 0 必须先做）**：新 Session 动手编辑 `study/` 任何文件前，**必须先运行 `git -C study status`** 并向 Owner 确认：
  1. 当前没有其它活跃会话正在并发编辑 `study/`；
  2. 是否先将这批已通过 `check_governance.py` 的既有改动独立提交为一个 checkpoint commit，再在其上干净叠加本计划的 Phase 2 与 Phase 3 改动。

### 2.3 前置保护 G2：`testdata/scratch/` 与封存黄金备份保护

- 若 Session 2（`calib-closure`）仍在并行运行，**必须完整保留**：
  - `testdata/scratch/shentie4_analysis_20261229/`
  - `testdata/scratch/golden_shentie4_20261229_run1_7h/`
  - `testdata/scratch/golden_shentie4_20261229_run2_7h/`
- 本任务在 `testdata/` 下仅允许清理：
  - 通过 `muon testdata retire && muon testdata prune --yes` 清理的退役占位集；
  - 通过 `muon testdata evict` 清理的已远端校验通过的 `T2` 大体积数据集；
  - 未跟踪的旧目录 `testdata/muon500_calib/`（`82 MiB`，确认无引用后删除）；
  - `2026-12-29` 之前确认废弃的陈旧 `testdata/scratch/` 目录（不动上述 3 个 `20261229` 目录）。

---

## 3. Ground-Truth 数据与远端存储盘点（`2026-12-30` 实测基线）

### 3.1 本地 `testdata/catalog.yml` 全量盘点（当前总计 `96.1 GiB`）

| Dataset `@version` | 实测体积 | 文件数 | `catalog.yml` 指纹（`sha256`） | CTest / 代码消费者 | 目标处置 |
|---|---:|---:|---|---|---|
| `nankeda@v1` | `972,148,484 B` (`939 MiB`) | `3,908` | `7d58e70b7b398fc965c909e4372ae058d214102c59590676515210d32aaf1359` | `0` | **`retire + prune`**（10-22 未精选占位集） |
| `150only@v1` | `270,259,224 B` (`338 MiB`) | `27,319` | `d3435e65bcef98a677b4806147070db9fbae9bebd2786a40d075e0a5eb758ee5` | `0`（`DAQ-6` 起弃用） | **`retire + prune`** |
| `150fullsys@v1` | `32,455,515,925 B` (`33 GiB`) | `902,734` | `04230d2799bf0f9457b6127c922accac87790f37e90d1a31b00aa84713101fd3` | `0` | **`retire + prune`** |
| `shentie@v1` | `57,193,760,152 B` (`58 GiB`) | `1,481,804` | `8183f4a71b9bc9c69e2c44fa8ec84fb1cb9491527347b2bd71b74388380a60aa` | `0` 必选（2 处可选 `SKIP` 探测在 `core/tests/mcap_standalone_and_provenance_test.cc:1655,1942`） | **`retire + prune`**（历史副本只读存于 `jw-srv-dev:/data/muon/shentie/`） |
| `shentie4-golden-soak@v1` | `1,329,297,113 B` (`1.3 GiB`) | `983` | `ca0ac4ef9fa9c9f3dce89e771752638ebc39e840426247ec0f89221e64cb96c2` | `0`（已 `status: retired`） | **`prune`** |
| *(未跟踪)* `testdata/muon500_calib/` | `~82 MiB` | — | 未入册（12-12 遗留目录） | `0` | 确认无引用后直接删除 |
| `fx3-gen1-raw@v1` | `91,389,262 B` (`88 MiB`) | `5` | `6b8e79e8772ad4e02a26380db09d20174d1e22375083311540774ad150865155` | `daq/tests/golden.yml` (`fx3_golden_replay.cc`), `core` 测试 | **`tier: T1`**（本地保留 + `publish` 至 `jw-srv-dev`） |
| `shentie4-l15-commissioning@v1` | `2,504,412,897 B` (`2.4 GiB`) | `258` | `3d774f44ca5aa1358d63bb70d682d00e63e418a1eec7e38d0b19fc208a939c0c` | `study` / 标定离线批处理 | **`tier: T2`**（`publish` 至 `jw-srv-dev` 并校验指纹后本地 `evict`） |
| `shentie4-golden-soak@v2` | `1,330,476,937 B` (`1.4 GiB`) | `985` | `792d5d2b8c5897685d3961a936ff46ddcd5a1aef495bc89ac83180221996f147` | `study` / 离线回归与 `dE/dx` 批处理 | **`tier: T2`**（`publish` 至 `jw-srv-dev` 并校验指纹后本地 `evict`） |
| *(新建)* `shentie4-v3-quick@v1` | `~80–100 MiB` | `~15` | 导入时生成 | 本地 `< 2 s` 离线迭代与回归 | **`tier: T1`**（本地保留 + `publish` 至 `jw-srv-dev`） |

### 3.2 远端服务器 `jw-srv-dev` 实测基线

- **SSH 别名**：`jw-srv-dev`（已在 `.muon/bench/bench.yml` 登记，`BatchMode=yes` 免密可用）。
- **磁盘容量**：`/dev/sdc1` 挂载于 `/data`（总 `15 TiB`，已用 `13 TiB`，可用 **`827 GiB`**）。
- **目录权限**：`/data/muon`（`drwxrwxr-x muon:muon`）可写；历史车队原始数据只读存于 `/data/muon/shentie/`。
- **目标归档路径**：`jw-srv-dev:/data/muon/testdata/golden/`（存放全量 `T1 + T2` 精选集约需 `~4.0 GiB`，占可用空间 `< 0.5%`）。

---

## 4. Phase 1 详细实施设计：`testdata` 双层存储与远端批处理工作区

### 4.1 规范与文档更新

- **`platform/docs/adr/ADR-011_test_data.md`**：增补 2026-12-30 分层存储修订（Two-Tier Amendment）：
  - 定义 **`T1`（Local Quick-Iteration Tier）**：常驻本地 `testdata/golden/`，全仓 `T1` 合计 `< 300 MiB`，覆盖全部必选 CTest 与 `< 2 s` 离线快速迭代；
  - 定义 **`T2`（Remote Bulk Golden Archive Tier）**：本地只存 `catalog.yml` 元数据与指纹，实体只读驻留 `MUON_DATA_REMOTE`（默认 `jw-srv-dev:/data/muon/testdata/golden`），按需 `fetch` 或在 `jw-srv-dev` 就地零拷贝批处理。
- **`testdata/README.md`**：更新子命令参考（`publish` / `fetch` / `evict` / `verify --remote`）并补充 **`jw-srv-dev` 专用批处理工作区指引**：
  ```bash
  # 在 jw-srv-dev 的专用批处理工作区中，零拷贝直接复用归档全集：
  export MUON_DATA_ROOT=/data/muon/testdata/golden
  muon testdata status
  muon-pipe run -i "$(muon testdata path shentie4-golden-soak@v2)/..." ...
  ```

### 4.2 `testdata/tools/testdata.py` 精确改动与防坑规范

1. **`catalog.yml` 版本字段扩展**：
   - 每个版本支持 `tier: T1 | T2`（旧条目缺省按 `T1` 兼容；本次为全部活跃版本显式标注 `tier`）。
   - `import` 子命令新增 `--tier {T1,T2}`（默认 `T1`）。
2. **`status` 状态分类扩展**：
   - `T1-ok`（本地存在且指纹一致）
   - `T1-missing`（`T1` 缺失，告警）
   - `T2-cached`（`T2` 本地有缓存且指纹一致）
   - `T2-remote-only`（`T2` 本地已驱逐，正常预期态，不报错）
   - `retired-present (prunable)` / `retired` / `CORRUPT`
3. **`verify` 语义与 `--remote` 模式**：
   - 默认 `muon testdata verify`：校验所有本地在盘的 `active` 数据集；`T1-missing` 视为失败（除非显式 `--allow-missing`）；`T2-remote-only` 视为合法跳过并打印 `remote-only`。
   - 新增 `muon testdata verify --remote [--remote-uri <host:path>]`：通过 SSH 在 `MUON_DATA_REMOTE` 上对全部 `active` 数据集（`T1 + T2`）实算指纹并与 `catalog.yml` 比对。
4. **新增 `publish` / `fetch` / `evict` 子命令与核心防坑不变量**：
   - **配置解析**：`--remote` 参数优先，其次环境变量 `MUON_DATA_REMOTE`，默认 `jw-srv-dev:/data/muon/testdata/golden`。
   - **核心防坑不变量（Integer-`mtime` Fingerprint Invariant）**：
     - `testdata.py` 现有 `fingerprint(root)` 哈希输入为排序后的 `f"{rel}\0{st.st_size}\0{int(st.st_mtime)}\n"`。
     - **严禁丢失文件秒级 `mtime`**！`publish` 与 `fetch` 必须使用 `rsync -ltpgoD --chmod=D555,F444`（保持精确整型时间戳与只读权限）先同步至同级临时目录 `<ver>.tmp-<pid>`，随后通过同一套内联 Python `fingerprint` 算法校验与 `catalog.yml` 100% 一致，确认无误后再原子 `mv` 为 `<ver>`（若目标已存在且指纹一致则幂等跳过）。
   - **`evict <ref...>` 安全硬门禁（绝不误删无远端备份的数据）**：
     - 若目标版本 `tier != "T2"`，立即拒绝并退出（`exit 1`）；
     - 删除本地目录前，**必须实时通过 SSH 连接 `MUON_DATA_REMOTE` 实算远端 `<id>/<ver>` 目录的 `fingerprint`**；若远端不可达、目录缺失或指纹与本地 `catalog.yml` 不一致，**立即拒绝删除**并报错退出；
     - 校验一致后，先将本地目录 `chmod -R u+w` 再 `shutil.rmtree`，保持 `catalog.yml` 中的元数据与指纹完整不变。
5. **单元测试 `testdata/tests/test_testdata_tiering.py`**：
   - 使用 `tmp_path` + 本地目录/SSH shim 覆盖：
     1. `publish` 保留整型 `mtime` 且远端 `fingerprint` 100% 一致；
     2. `publish -> evict -> status(T2-remote-only) -> fetch -> verify` 全闭环；
     3. 远端缺失或远端文件被篡改时 `evict` 必须拒绝删除并保留本地字节；
     4. 对 `tier: T1` 数据集执行 `evict` 必须拒绝。

### 4.3 `shentie4-v3-quick@v1`（`tier: T1`, `~80–100 MiB`）精确裁剪清单

从 `shentie4-l15-commissioning@v1` 与 `shentie4-golden-soak@v2` 中组合以下最小代表性切片，通过 `muon testdata import shentie4-v3-quick v1 --tier T1 ...` 入册并同步 `publish` 至 `jw-srv-dev`：

- `conditions/`：
  - `conditions_run1.db`、`conditions_run2.db`
  - `pedestal.cond.ecsv`、`trigger_threshold.cond.ecsv`
  - `COMMISSIONING_DOSSIER.json`、`scurve_scan.json`
- `run1_sample/`：
  - Day Run 1 的 `1` 个代表性原始 `.mcap` 分段 + 对应在线 `tracks_seg_*.mcap`
- `run2_sample/`：
  - Overnight Run 2（`F*=30, k_sigma*=3.25`）的 `1` 个代表性原始 `.mcap` 分段 + 对应在线 `tracks_seg_*.mcap`
  - `telem_rollups_run2_snapshot.sqlite`、`instrument_journal_run2_snapshot.db`、`GOLDEN_MANIFEST.json`

### 4.4 Phase 1 有序执行步骤

1. 实现 `testdata.py` 扩展 + `testdata/tests/test_testdata_tiering.py` 并跑通 `pytest testdata/tests -q`。
2. 在 `testdata/catalog.yml` 为 `fx3-gen1-raw@v1` 标注 `tier: T1`，为 `shentie4-l15-commissioning@v1` 与 `shentie4-golden-soak@v2` 标注 `tier: T2`。
3. 依次 `publish`：`fx3-gen1-raw@v1`、`shentie4-l15-commissioning@v1`、`shentie4-golden-soak@v2` 到 `jw-srv-dev:/data/muon/testdata/golden/`，并运行 `muon testdata verify --remote` 确认 `3/3` 指纹一致。
4. 组装、导入并 `publish` `shentie4-v3-quick@v1`（`tier: T1`, `~80–100 MiB`）。
5. 退役 4 个 10-22 占位集：
   ```bash
   for ds in shentie@v1 150fullsys@v1 nankeda@v1 150only@v1; do
     muon testdata retire "$ds" --note "uncurated 2026-10-22 legacy placeholder; raw fleet history preserved read-only at jw-srv-dev:/data/muon/shentie/; superseded by fx3-gen1-raw@v1 and shentie4-*"
   done
   muon testdata prune --yes
   ```
6. 执行本地 `T2` 驱逐：
   ```bash
   muon testdata evict shentie4-l15-commissioning@v1 shentie4-golden-soak@v2
   ```
7. 确认无引用后删除未跟踪的 `testdata/muon500_calib/`，运行 `du -sh testdata/golden` 确认本地体积已降至 **`~180 MiB`**。

---

## 5. Phase 2 详细实施设计：`testdata -> study/sources/` 单向数据源桥接

> **前置检查**：执行本阶段前必须已完成第 2.2 节的 `study/` 131 个既有未提交改动确认！

1. **扩展 `study/governance/specs/SPEC-02-input-and-source-contract.md` §1.3（`upstream` 对象）**：
   - 新增可选字段 `"testdata_refs": ["<dataset-id>@v<N>", ...]`，用于声明该物理采集活动对应的不可变 `muon_testdata` 数据集版本（运行时按 `$MUON_DATA_ROOT` 解析，`tracked_in_git: false`，严禁复制 `.mcap` 进入 `study/`）。
2. **更新 `study/tools/check_governance.py`（`check_sources_and_one_way_flow`）**：
   - 若 `datapackage.json` 的 `upstream` 包含 `testdata_refs`：
     - 校验类型为 `list[str]`，每项严格匹配 `^[a-z0-9-]+@v[0-9]+$`；
     - 若工作区同级存在 `../testdata/catalog.yml`，读取校验每个 `<id>@<ver>` 均真实存在且 `status == "active"`（确保 `study` 独立克隆时无 `../testdata` 也不误报，在组合工作区内则强校验）。
3. **新增数据源包 `study/sources/shentie-device-4-v3-commissioning-and-soak-2026-12/datapackage.json`**：
   - 遵循 `SPEC-01` / `SPEC-02`（严禁使用 `dev4`、`d4` 等禁用缩写）：
     - `name`: `"shentie-device-4-v3-commissioning-and-soak-2026-12"`
     - `truth_tier`: `"verified_telemetry"`, `timezone`: `"Asia/Shanghai (UTC+8)"`
     - `hardware_context.subject_id`: `"shentie-device-4"`
     - `hardware_context` 明确记录：RJ45 4 对 LVDS 铜线网口 ADM 链路（非光纤）、`field_relative` (`0x4000`) 阈值约定、3 层 Mesh + 共享 Drift（`CH4 = max(Mesh) + 100 V`）、连续流 `15.0 sccm Ar/CO2`、锁定 `ADAS1128 REG0 F*=30` 与 $k_\sigma^*=3.25$。
     - `upstream.testdata_refs`: `["shentie4-l15-commissioning@v1", "shentie4-golden-soak@v2", "shentie4-v3-quick@v1"]`
   - 在 `study/sources/README.md`（当前 `34/100` 行）新增 1 行登记（`35/100 <= 100` 行预算）。

---

## 6. Phase 3 详细实施设计：Dual-SSOT 经验去重沉淀与 `INV-GOV-05` 跨仓引用门禁

### 6.1 双单一真源（Dual-SSOT）分工宪章

| 知识类别 | 唯一权威真源（SSOT） | 典型内容 | 跨仓引用方式 |
|---|---|---|---|
| **Class A：探测器物理与出厂/现场经验** | **`study/experience/`** (`cases/EXP-*`, `methods/METHOD-*`, `workflows/WF-*`) | 气体/雪崩物理、ASIC 饱和与 `dE/dx` 观测量、高压击穿/微放电前兆规律、多参数因果标定顺序与数值验收区、环境/振动耦合机理 | 工程仓以 `` `study:EXP-*` `` / `` `study:WF-*` `` / `` `study:METHOD-*` `` 单点引用 |
| **Class B：软件架构、CLI 契约与测试门禁** | **`platform/` 与各产品代码仓** (`docs/adr/`, `governance/`, `<repo>/SPEC.md`) | Three-Bus / HFSM2 架构边界、CLI 参数/退出码/JSON schema、`Conditions v3` IOV 证书无环不变量、`L0..L3` 自动化测试栈 | `study/` 以行内代码 `` `platform:ADR-*` `` / `` `platform:TD-*` `` / `` `testdata:<id>@<ver>` `` 引用 |
| **不可变历史日志** | `platform/docs/audits/YYYY-MM-DD-*.md`、`study/studies/*/report*.md` | 特定日期的审计快照与专题研究报告 | 原样保留，不回改正文 |

> **独立克隆防坑约束（Standalone-Clone Pitfall）**：`study/tools/check_governance.py` 会对 `study/` 内所有相对 Markdown 链接执行 `resolved.exists()` 检查。因此 `study/` 文档引用工程仓或数据集时，**一律使用行内代码命名空间 token**（如 `` `platform:ADR-011` ``、`` `testdata:shentie4-golden-soak@v2` ``），**严禁**写 `../../platform/...` 相对路径，确保 `study` 单独克隆时 `check_governance.py` 100% 通过。

### 6.2 Class A 经验沉淀入 `study/experience/`（附 `shentie-device-4` 实证真值）

执行时严格遵守 `study` 的 `ADR-0002`（英文主档 + `.zh-CN.md` 伴生档）、`ADR-0005`（行数上限：`AGENTS.md <= 90L`、`experience/INDEX.md <= 100L`、`workflows/INDEX.md <= 80L`、`WF-*.md <= 90L`、`WF-*.zh-CN.md <= 75L`）与 `SPEC-01`（禁用缩写词）：

1. **新增经验卡 `study/experience/cases/EXP-DAQ-01_adas1128-gain-saturation-and-2d-landau-dedx/`**（`card.md` + 紧凑 `golden_slice.csv`，登记至 `study/experience/INDEX.md` [`48/100L`] 与 `INDEX.zh-CN.md`，关联 `study/research/QUESTIONS.md` 中的 `Q-GAIN-03` 或按 `Q_ID_RE` 新增 `Q-PIPE-05`）：
   - **实证数据与机理（直接落盘，无需重算）**：
     - `ADAS1128` 16-bit 模式下零电流基线位于 `0x4000`（`16,384` LSB）；默认 `REG0 = 0x80010F`（`F=15`, `0.004759 fC/LSB`）负向满量程仅 `78.0 fC`，在工作高压下导致单条 `raw_adc == 0x0000` 触底截断并在一维电荷谱产生 $n \times Q_{\text{rail}}$ 谐波尖峰，但对三维径迹重建效率与空间残差无阻塞影响。
     - 通过 `F ∈ {15, 22, 30, 42}` 多目标扫描（SNR $\times$ 饱和率 $\times$ 空间残差），锁定 **`F* = 30`**（`0.009518 fC/LSB`，满量程扩展至 `156.0 fC`），将单条触底饱和率压低至 `< 1.5%`，同时保持 `> 90%` 的 MIP SNR。
     - **非阻塞架构法则**：`kCalibFlagAdcSaturated` 必须 100% 观测性非阻塞（绝不丢弃饱和击中或阻断径迹/通量测量），仅在 `dE/dx` 能损拟合时按 `!kCalibFlagAdcSaturated` 分层过滤。
     - **2D 天顶角修正 `Landau ⊗ Gauss` 能损观测量**：单视图 1D 簇电荷混杂阈值次邻条截断（ballistic deficit）、X/Y 电荷分配不均与 $\sec\theta$ 路径差，不呈标准 Landau 分布；必须对三维在轨无饱和簇构造双视图路径归一化电荷 $Q_{\text{2D},\perp,l} = \frac{1}{2}(Q_{X,l}+Q_{Y,l})\cos\theta$ 并执行 `Landau ⊗ Gauss`（`Langau`）拟合（已在 `shentie-device-4` 5 天历史 MongoDB、5 天原始 `.dat` v3 重分析、7h Day Run 1 与 7h Overnight Run 2 三方对比中闭合验证）。
2. **新增原子出厂工作流 `study/experience/workflows/factory-qc/WF-FAT-04_multiparameter-commissioning-and-electrical-fingerprint.md`（`<= 90` 行）+ `.zh-CN.md`（`<= 75` 行）**（必须包含 `SPEC-03 v2.0` 三个标准章节标题；登记至 `study/experience/workflows/INDEX.md` [`45/80L`] 与 `INDEX.zh-CN.md`，并与 `WF-FAT-02` 互相引用）：
   - 固化 **`C0 -> C1 -> C2 -> C3 -> C4 -> C5` 严格因果标定链**：
     - **`C0`**：慢控零扰动接管与气路闭环 $\eta_{\text{flow}}$ / 露点裕度（$\Delta T_{\text{dew}} > 10\,^\circ\text{C}$）/ 重力倾角快照；
     - **`C1`**：前端 `ADAS1128` 增益码 `adc_gain_code`（`F*`）扫描（必须在高压增益曲线前完成，避免 `78 fC` 截断扭曲 Townsend 曲线）；
     - **`C2`**：与性能解耦的出厂高压 `1 Hz` 漏电流毛刺 + `0x0F` 基线非高斯尾 $f_{>5\sigma,l}(V)$ 指纹扫描（`mesh ∈ [850..900] V`, `drift = max(mesh)+100 V`，升压先升 `drift`、降压先降 `mesh`）；区分瞬态毛刺与持续上升击穿电流（连续 `>= 3 s` $I > 80\text{ nA}$ 且 $\Delta I \ge 0$ 立即紧急下电）；基于微放电前兆指数 $S_l(V)$ 无损外推打火上限 $\hat{V}_{\text{spark},l}$，强制安全裕度 $V_l^* \le \hat{V}_{\text{spark},l} - [15..20\text{ V}]$；
     - **`C3`**：`0x81 = 2`（2-of-3 硬件符合）无偏 Tag-and-Probe 高压效率坪 $\hat\varepsilon_l(V)$ 与 2D Townsend 增益曲线扫描，锁定 $V_l^*$（仅当 `<= 900 V` 全程无前兆且未达坪时才允许谨慎上探至 `910 V` 硬上限）；
     - **`C4`**：锁定 $(F^*, V_l^*)$ 后采集 `>= 3,000` 帧 `0x0F` 精修 Guo LM 基线，恢复 `0x81 = 3` 扫描阈值 S-Curve 锁定 $k_\sigma^*$（要求 `track_purity >= 75–80%`, `0` CRC 错误）；
     - **`C5`**：通用三段式 **`Seed-Calibrate -> Parameter-Tune -> Polish-Calibrate`** 闭环（以 `base_survey_only` 种子对齐 -> 响应参数调优 -> 精修对齐与无环证书闭合），确认 `Muon::Qc == SCIENCE_READY`。

### 6.3 Class B 瘦身去重与 `muon-promote` 规则更新（`platform/`）

1. **瘦身 `platform/governance/qualification_and_qc_standard.md`**：
   - 保留 §1（`L0..L3` 矩阵）、§2（`scurve_threshold_scan.py` CLI 调用契约）、§3（8 图集软件管线阶段映射）及 §4.1（`kCalibFlagAdcSaturated` 代码架构不变量）。
   - 将 §4.2（`dE/dx` 物理机理与公式长文）和 §5（`C0..C5` 物理推导、前兆外推与阈值判据长文）精简为紧凑的**软件/CLI 自动化契约表**（`commission_detector.py` 子命令、`COMMISSIONING_DOSSIER.json`、`QC_DOSSIER.json` 与 `SCIENCE_READY` 退出码门禁），物理机理与数值判据统一通过 `` `study:EXP-DAQ-01` ``、`` `study:WF-FAT-02` ``、`` `study:WF-FAT-04` `` 单点引用。
2. **更新 `platform/.agents/skills/muon-promote/SKILL.md`**：
   - 在 Step 3 分类路由表中新增两行明确区分 **Class A（探测器物理、标定机理、FAT 物理判据 -> `study/experience/{cases,methods,workflows}/`）** 与 **Class B（软件架构、CLI/JSON 契约、代码不变量 -> `platform/` 或组件仓 `SPEC.md`）**，明确禁止双写，并运行 `muon agents sync` 同步工作区技能。

### 6.4 `muon doctor` 新增 `INV-GOV-05`（Cross-Repo Knowledge & Dataset Reference Integrity）

1. **实现位置**：`platform/tools/muon/src/muon_cli/governance.py`（并接入 `muon doctor` 检查链）。
2. **扫描范围**：
   - `platform/docs/{architecture,requirements,adr}/`、`platform/governance/`、`platform/.agents/skills/`（排除 `docs/notes/` 与 `docs/audits/` 历史快照）；
   - 当工作区存在 `study/` 时，同时扫描 `study/{governance,sources,research,experience}/`（排除 `cache/`、`.venv/`、`studies/` 历史报告）。
3. **三类规范跨仓引用校验规则**：
   - **`study:(EXP-[A-Z]+-\d+|METHOD-[A-Z]+-\d+|WF-[A-Z]+-\d+|SPEC-\d+|ADR-\d+|Q-[A-Z]+-\d+)`**：当 `study/` 存在时，校验对应经验目录、方法文件、工作流文件、治理规范/ADR 或 `study/research/QUESTIONS.md` 中的 `Q-*` 条目真实存在；若 `study/` 未检出则优雅跳过（不误报）。
   - **`platform:(ADR-\d+|TD-[A-Z0-9-]+|INV-(?:GOV|ARCH)-\d+)`**：校验对应 `platform/docs/adr/ADR-NNN_*.md`、`platform/docs/audits/tech_debt_ledger.yml` 中的条目 ID、或 `governance.py` 中的不变量 ID 真实存在。
   - **`testdata:([a-z0-9-]+)@(v\d+)`**（以及 `study/sources/*/datapackage.json` 中的 `upstream.testdata_refs`）：当 `testdata/` 存在时，校验 `testdata/catalog.yml` 中存在该 `<id>` 与 `<ver>`，且活跃 `datapackage.json` 引用的版本不得为 `status: retired`。
4. **单元测试**：在 `platform/tools/muon/tests/` 新增测试，覆盖合法跨仓解析、悬空 `study:EXP-*` / `platform:ADR-*` / `testdata:*` 报错、活跃 `datapackage.json` 引用 `retired` 数据集报错、以及 `study/` 或 `testdata/` 缺失时的优雅跳过。

---

## 7. 执行清单、验证门禁与新 Session 启动指令

### 7.1 有序执行清单

- [ ] **Step 0**：核查 `git -C study status`（前置保护 G1）与 `testdata/scratch/`（前置保护 G2），向 Owner 确认 `study/` 既有 131 个未提交文件的提交/隔离方案。
- [ ] **Step 1（Phase 1）**：更新 `ADR-011`、`testdata/README.md`、`testdata/tools/testdata.py` 与 `testdata/tests/test_testdata_tiering.py` -> `publish` 3 个精选集至 `jw-srv-dev` -> 导入并 `publish` `shentie4-v3-quick@v1` -> `retire + prune` 4 个 10-22 占位集与 `@v1` -> `evict` 2 个 `T2` 大数据集 -> 清理 `testdata/muon500_calib/`。
- [ ] **Step 2（Phase 2）**：更新 `SPEC-02` 与 `study/tools/check_governance.py` -> 新增 `study/sources/shentie-device-4-v3-commissioning-and-soak-2026-12/datapackage.json` 并登记至 `study/sources/README.md`。
- [ ] **Step 3（Phase 3A）**：在 `study/experience/` 新增 `EXP-DAQ-01` 与 `WF-FAT-04`（含 `.zh-CN.md`），更新索引与 `WF-FAT-02` 交叉引用。
- [ ] **Step 4（Phase 3B）**：瘦身 `platform/governance/qualification_and_qc_standard.md` §§4.2/5，更新 `muon-promote`（`muon agents sync`），在 `governance.py` 实现 `INV-GOV-05` 及 pytest 单测。
- [ ] **Step 5（全量验证）**：执行第 7.2 节全部验证命令，全部通过。
- [ ] **Step 6（收尾与退役本计划文档）**：按 `muon-promote` 将本文件改为 `Status: historical` 并映射各章节落点；按仓（`testdata`、`study`、`platform`）干净提交（**严禁未经确认 `git push`**）。

### 7.2 验证门禁（Definition of Done）

```bash
# 1. Python 治理与分层存储单测
pytest platform/tools/muon/tests testdata/tests -q

# 2. testdata 本地 T1（~180 MiB）与远端 jw-srv-dev T1+T2 双向指纹校验
du -sh testdata/golden
muon testdata status
muon testdata verify
muon testdata verify --remote

# 3. 确认本地瘦身后产品 CTest 零回归
muon verify daq core

# 4. study 知识库治理门禁（0 violations）
study/.venv/bin/pytest -q
study/.venv/bin/python study/tools/check_governance.py

# 5. 全工作区架构与跨仓引用门禁（含新增 INV-GOV-05）
muon doctor
```

### 7.3 新 Session 一句话启动指令

开启全新 Session（工作区指向 `/home/yong/src/xlab/jianwei/muon_wkspc`）后，直接发送：

```text
请阅读并按序执行 platform/docs/notes/testdata_tiering_and_knowledge_ssot_plan.md（先执行第 2 节前置保护检查并向我确认 study/ 既有未提交改动的处理方式，再推进 Phase 1..3）。
```
