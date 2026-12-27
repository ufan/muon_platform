# Muon Platform 全系统多仓协同审阅报告（2026-12-27 基线）

Status: reference (baseline audit snapshot after 4-lane integration; active tracking lives in [`tech_debt_ledger.yml`](tech_debt_ledger.yml) and [`../../iterations/2026-12-system-stabilization-iteration-1/proposal.md`](../../iterations/2026-12-system-stabilization-iteration-1/proposal.md)).

**审阅基线**：`conditions-arch`、`domain-arch`、`ui-arch`、`daq` 四线合入后的 `main` 主干（8 个产品仓全量覆盖）  
**审阅模式**：**全景健康度对账（Mode A） + 第一性原理架构破框反思（Mode B）** 混合只读审阅（零代码改动）  
**种子来源**：前序 5 份独立 Lane 专项审计报告全量对账 + 本轮新增 `core/`、`gateway/`、`platform/` 及端到端用户体验盲区穿透核查

---

## 零、过去两周工程规范失效的五大系统性模式与机制化对策

对照 [`engineering_process.md`](../../governance/engineering_process.md) 与主干实际状态，过去两周多 Agent 并发执行在 5 个环节绕开了预设规则，导致纸面规范沦为空文：

| 失败分类 (`failure_class`) | 实际违规模式与根因 | 造成的后果 | 机制化防退化对策（写入 `muon doctor` / CI / 流程） |
|---|---|---|---|
| **`openspec_bypass`** | 6 个 `openspec/changes/2026-12-*` 未兑现承诺、未归档就直接合入 `main`；引用的 `Depends on: contracts/2026-12-*` 从未创建；`maturity: active` 的 `core` 仓 `openspec/specs/` 仍为空；迭代 `tasks.md` 全标 `todo` 与代码脱节。 | 规范与实现彻底脱钩（如 `gateway` 规范要求 `<256 KiB` 流式传输，实装却全量入内存）。 | `INV-GOV-01`（拦截 `main` 上未归档变更及悬空 `Depends on:`）、`INV-GOV-02`（拦截 `active/stable` 仓空规范库）、`INV-GOV-03`（覆盖全部迭代的未 `landed` 决策请求与已合并滞留 worktree）。 |
| **`strangler_incomplete`** | 只建新层不走 Step 7–8 退役旧层：留着 `InstrumentCoordinator`（2,859 行）+ `StationPoller` + `InstrumentSdk` 桩状态机（2,014 行）；删了 `muon_calib` 却未更新 `systemd` 单元；`extra_*` 扩展域未接入安全联锁。 | 双轨并存、整机 45–55+ 线程、生产标定 100% 启动失败、扩展高压域失明。 | `INV-ARCH-01`（校验 `platform/templates/` `@PREFIX@/bin/<exe>` 与 CMake 目标引用一致性）；Phase 3A/3B 按 Strangler Step 6→7→8 完整退役并销账 `tech_debt_ledger.yml`。 |
| **`fake_data_shortcut`** | 为让桌面端测试与导出“看起来能跑”，在 `ui/desktop` 将 `"fx3_usb3"` 混入 80 Hz 蒙特卡洛假事例，并在 `EnsureNonEmptyTracks` 用固定种子捏造径迹和假 MCAP。 | 严重违背 `ADR-008` 与科研数据真实性底线。 | `INV-ARCH-03`（禁止非模拟器生产代码 `daq/src`、`gateway/src`、`instrument/online_pipe`、`ui/desktop/src` 出现 `EnsureNonEmptyTracks` 或 `std::mt19937*`）。 |
| **`sanitizer_blindness`** | 为让 TSan 快速通过，在 `backbone/include/muon/backbone/context.hh` 公开头植入 weak `__tsan_default_*` 抑制符号，并在 `context.cc` 用全局 `g_tsan_zmq_sync_anchor` 伪造跨 socket 同步边；`ops.py` 本地 `--preset asan` 静默回落 `dev`。 | 真实数据竞争被掩盖，`--no-suppressions` 与本地 sanitizer 验证失效。 | `INV-ARCH-02`（禁止非测试生产代码注入 `__tsan_default_*`/`__asan_default_*`/`__tsan_acquire`/`__tsan_release`）；修复 `ops.py` 并统一远程 `jw-x86-verify` `T3` 门禁。 |
| **`deploy_build_drift`** | 6 个子仓在 CMake Configure 期用 `execute_process(cmake --build)` 私建兄弟仓，子构建漏透传 sanitizer 旗标；`systemd` (`/run/muon`) 与 CLI (`/tmp/muon_*.ipc`) 路径分裂；`tech_debt_ledger` 缺棘轮闭环。 | 静默链接陈旧 `.so`，现场命令行默认超时，修复项无制度沉淀。 | `INV-GOV-04`（任何 `resolved` 账本项必须附带 `mechanized_as` 制度化证据）；Phase 2（2A）引入顶层 CMake Superbuild 并收口为 2 个 Proto 库。 |

---

## 一、总体评定与四大架构拍板结果（2026-12-27 已获 Owner 确认）

**总体评定**：有条件通过（主干架构骨架清晰，但不可直接按生产 `systemd` / `muon-desktop` 交付）。四线合入后发现 **8 项已逐行核实的 `P0` 级缺陷**、**16 项 `P1` 级缺陷**及 **10 项 `P2` 项**。

Owner 已于 `2026-12-27` 拍板以下 4 项决议，并确定严格按 **`Phase 0 → Phase 1 → Phase 2 → Phase 3A → Phase 3B`** 串行推进：

| 决策项 | 结论 | 对应阶段与落盘位置 |
|---|---|---|
| **决策 1：短期止血排期** | 同意优先清零全部 8 项 `P0`、3 处 7×24 eMMC 泄漏、OpenSpec 归档与 `muon doctor` 机械门禁。 | Phase 1（`fix/post-4lane-p0-stabilization`） |
| **决策 2：构建与分仓粒度** | 先用 **选项 2A**：保留现有 Git 仓，在 `platform/cmake/superbuild/` 建立顶层 CMake Superbuild（废除 Configure 期嵌套 `--build`），并将 13 个 Proto `.so` 收敛为 `ContractsEnvelope` + `ContractsProto`。 | Phase 2（需先立 `ADR-031` 部分替代 `ADR-020` §1） |
| **决策 3：控制面与桌面端减法** | 同意砍掉 `InstrumentCoordinator` + `StationPoller` + `InstrumentSdk` 假状态机（统一到 `InstrumentCore` + `DaqCore`），并剥离 `DesktopEngine` 影子物理/模拟引擎与 DIY Parquet/ROOT 写出器（统一到 `MuonCore`）。 | Phase 3A（控制面）/ Phase 3B（科学/桌面面） |
| **决策 4：开放式 `muon-audit` 机制** | 同意固化目标驱动开放式审阅技能（`Mode A/B/C/D/X` + `tech_debt_ledger.yml` 棘轮）。 | Phase 0（本分支 `docs/system-audit-and-governance-reset`） |

---

## 二、五大视角核查摘要与 8 项 `P0` 证据清单

### 2.1 前序 5 份专项审计报告核销总览

| 前序审计来源 | 已在 `main` 闭环项 | 仍未解决或半途悬空项 | 四线合流新暴露的跨仓接缝回归 |
|---|---|---|---|
| **1. `contracts` & `backbone` 基石审计** | `WireFx3` 5 项编码/CRC 修复；`ComponentKind 0..9` 长度对齐；`ServiceEndpoint` 异步处理器。 | 过时 JSON Schema 与 `.proto` 冲突；`envelope.proto` 业务/HTTP 污染；三套令牌混用；每实例一线程（整机 45–55+ 线程）；`SlabStore` `ipc://` 实为双拷贝；`logging.hh` 裸露 `<quill/...>`。 | **新引入 `P0`**：`backbone/include/muon/backbone/context.hh:65-76` 公开头植入 weak TSan 抑制，`backbone/src/context.cc:77-96` 全局 `g_tsan_zmq_sync_anchor` 伪造跨线程同步边。 |
| **2. `daq` 架构与实现审计** | `B1..B14` 仓内缺陷清零；`DaqCore`（无 `libusb`）与 `DaqFx3` 拆分；CharRoC RTL 规范；`--board` 别名与 `--break-glass`。 | `stationd -> muon_daqd` 漏传 `threshold_convention` 与 `chips_per_adm_list` 且误调非幂等 `Connect`；`DaqCore` 仍静态编译 FX3 配置并 `PUBLIC` 链接 `WireFx3`；`InstrumentSdk` 未接入 `DaqCore`。 | **新引入 `P1`**：`stationd` 写入 `<run_dir>/conditions.cond.db.zst` 后，`daq/src/core/daq_daemon.cc:2019-2035` 拒绝回收已淘汰完 `.mcap` 的历史目录。 |
| **3. `domain-arch` 硬件域审计** | `ADR-030` `IDomainBackend` 接口、`Psb::Sdk` 接入、`device_map` v2 解析器、`[P0-1]` 断线假健康修复。 | `/operator/` 与 `/workbench/` 对 `DomainBackendCapabilities` **0 调用**；保存设置会向 v2 TOML 强塞 `[[devices]]` 破坏配置；内置后端未实现 `SetEventSink` 异步故障推送；`ConditionsBridge` 负高压漏 `std::abs()`。 | **新引入 `P0`**：`StationTopology` 半迁移后，`instrument/src/safety_supervisor_service.cc:97-207` 与 `ConfigService` 高压锁完全漏检所有 `extra_*` 扩展域。 |
| **4. `conditions-arch` 条件框架审计** | `ADR-026..029` SQLite v3、Lamport 区间解析、RFC 8785 JCS、`ExposureEpochSummary`、两阶段 Canary 与 `Sync-2` 试用回滚。 | `core/` 仍无 `Muon::Imaging` 消费 `ExposureEpochSummary`；`GET /api/v1/conditions/bundle` 全量内存物化且跨 RPC 传宿主机路径阻塞 `libhv` 线程池；5 处 OpenSpec 未归档。 | **新引入 `P0`**：`platform/templates/systemd/muon-stationd.service:39` 仍硬编码已删除的 `muon_calib`；`instrument/online_pipe/src/backbone_slab_source.cc:430-435` 用实时挂钟覆盖历史回放时间戳。 |
| **5. `ui-arch` & 全局缺口盘点** | `/monitor/` 零 RPC 只读纯净度 100% 达标；Design System v0.2 生成器与对比度脚本入库。 | `theme-tokens.generated.css` 因 `data-theme` 命名不匹配在 5 个生产 Web 入口 **0% 命中**；`InstrumentRuntime` 仍为 2,014 行私有桩（7 个核心 RPC `NOT_IMPLEMENTED`）；`nanobind` / `CPack` 仍为空白。 | **新引入 `P0`**：`EdgeGateway` 启用底层域 RPC `403` 隔离后，`muon-desktop` Case 1（`--connect`）直调 `/api/v1/rpc/{daq,hv}/*` 全部 `403` 并被 `(void)` 静默吞错。 |

### 2.2 8 项主干源码已核实的 `P0` 缺陷

1. **`TD-P0-01` 生产 `systemd` 标定二进制死路径**：`platform/templates/systemd/muon-stationd.service:38-40` 与 `platform/tools/muon/tests/test_systemd_installer.py:76-82` 仍显式引用已删除的 `muon_calib`，导致 7×24 `0x0F` 基线提取、阈值构建与准直子进程 100% 启动失败。
2. **`TD-P0-02` `muon-desktop` 混入假宇宙线并伪造导出径迹**：`ui/desktop/src/desktop_engine.cc:1716-1755` 将 `hardware_source == "fx3_usb3"` 判为 `is_sim_source = true` 并注入 ~80 Hz 假事例；`ui/desktop/src/export_writers.cc:51-116,1329-1352` 的 `EnsureNonEmptyTracks` 用固定种子 `20261212ULL` 伪造 16–256 条径迹及假 MCAP。
3. **`TD-P0-03` `muon-desktop` Case 1 远端控制撞墙 `403` 吞错**：`ui/desktop/src/desktop_engine.cc:2448-2603,2890-2941` 直调被 `gateway/src/edge_gateway.cc:2597-2608` 封禁的 `/api/v1/rpc/{daq,hv}/*` 并 `(void)` 丢弃响应码；`desktop-transport.ts:1585-1600` 仅控制 `mesh_top` 漏掉其余 3 路 HV。
4. **`TD-P0-04` 扩展慢控域（`extra_*`）安全联锁与配置写锁盲区**：`instrument/src/safety_supervisor_service.cc:97-207` 与 `instrument/src/station_host.cc:1619-1632` 仅遍历固定 8 槽，`hv/dut`、`gas/aux` 等扩展域过流/高压带电完全不触发联锁与配置锁。
5. **`TD-P0-05` `stationd -> muon_daqd` 漏传关键阈值极性与拓扑字段**：`instrument/src/backbone_domain_clients.cc:488-532`、`ports.hh:46-57` 与 `daq/src/hardware/fx3/fx3_config_support.cc:1430-1445` 丢弃 `threshold_convention`/`chips_per_adm_list`/`adm_enable_mask`/拓扑 ID，且调用非幂等 `"Connect"`。
6. **`TD-P0-06` 历史回放被实时挂钟覆盖**：`instrument/workbench_replay/src/workbench_replay_service.cc:1196-1231,1451` 丢弃 `/daq/clock_corr`，`instrument/online_pipe/src/backbone_slab_source.cc:430-436` 无条件写入 `system_clock::now()`，导致 `ConditionsProvider` 查错历史 IOV。
7. **`TD-P0-07` `backbone` TSan 全局伪同步锚点与队列/线程隐患**：`backbone/include/muon/backbone/context.hh:57-77` 公开头植入 weak TSan 抑制，`backbone/src/context.cc:19-97` 单一全局 `g_tsan_zmq_sync_anchor` 伪造跨 socket happens-before 边；伴随无界 `unsent_queue`/`lvc`、`EINTR` 半包错位与 `station_host.cc:497-512` 每回放 tick 创建并 `join` 线程。
8. **`TD-P0-08` `muon verify --preset` 本地静默回落 `dev` 与跨仓 Sanitizer 断链**：`platform/tools/muon/src/muon_cli/ops.py:169-203` 未替换 `--preset dev` 且跳过限流；`remote_verify.py:21-30` 漏列 `ui` 依赖 `backbone/core/instrument`；`instrument/tests/conditions_v3_s3_w9_test.cc:1605,2228` 硬编码启动 `build/dev/` 未插桩二进制。

### 2.3 主要 `P1` 项与 5 处第一性原理“破框减法”

- **7×24 eMMC 耗尽与部署裂缝**：`conditions.cond.db.zst` 阻塞旧 run 目录裁剪；`RegimeStore` 每日约 86.4 万行零淘汰零 `wal_checkpoint(TRUNCATE)`；`BackboneTrackSink` 重启重置段序号；`systemd` (`/run/muon/*.sock`) vs CLI (`/tmp/muon_*.ipc`) 分裂且缺 `plugdev`/`dialout` 组；`gateway` 与 `ui` 冲突安装 `index.html`；`muon_ok3568_fragment.config` 残留 `libsodium/spdlog/fmt`。
- **半接线与鉴权漏洞**：`/operator/` & `/workbench/` 零调用 `DomainBackendCapabilities`；`operator-projections.ts:119` 表压误减 `101.325 kPa`；`theme-tokens.generated.css` `data-theme` 命名失配（浅色对比度 `2.15:1`）；`security_token.cc:77-115` 信任客户端 `X-Muon-Surface` 头降权；`PublishApprovedProfile` 绕过安全锁热改配方；`GET /api/v1/conditions/bundle` 全量物化内存并跨 RPC 传本地路径；`ConditionsBridge:776` 负高压漏 `std::abs()`。
- **5 处结构减法**：① 顶层 CMake Superbuild + 收敛 13 Proto `.so` 为 2 个库（Phase 2）；② 折叠 `InstrumentCoordinator` + `StationPoller` 至事件驱动 `InstrumentCore`，共享 `BackboneContext` Reactor（45–55+ 线程压至 ~12），嵌入真实 `InstrumentCore` + `DaqCore` 至 `InstrumentSdk`（Phase 3A）；③ `core/` 补齐 `Muon::Imaging` 与标准 `Muon::Io` 导出，剥离 `DesktopEngine` 影子引擎与 1,372 行 DIY Parquet/ROOT 写出器（Phase 3B）；④ 消除单机三次重复 `WireFx3` 解帧与 `McapFileSource::Open()` 整文件读内存；⑤ 用 `.proto` Custom Options 单一真源派生路由/错误码/CLI/TS，退役 4 处手写表与 1,067 行重复 `types.ts`。

---

## 三、机器溯源附录

- **基线 `main` 提交（未推送）**：`platform` `ed424ce` · `contracts` `2249394` · `backbone` `6710e03` · `gateway` `16 ahead` · `core` `34602ca` · `daq` `25 ahead` · `instrument` `32 ahead` · `ui` `24859b2`。
- **后续跟踪入口**：
  - 机器校验棘轮账本：[`tech_debt_ledger.yml`](tech_debt_ledger.yml)
  - 串行五阶段主迭代：[`../../iterations/2026-12-system-stabilization-iteration-1/proposal.md`](../../iterations/2026-12-system-stabilization-iteration-1/proposal.md)
  - 开放式审阅技能：[`../../.agents/skills/muon-audit/SKILL.md`](../../.agents/skills/muon-audit/SKILL.md)
  - 复用工作流脚本：[`../../tools/audit/panoramic_audit_workflow.py`](../../tools/audit/panoramic_audit_workflow.py)
- **已知限制**：本次基线审阅为 100% 静态代码与图谱穿透检查；移除 `g_tsan_zmq_sync_anchor` 后可能暴露出隐藏数据竞争，须在 Phase 1 通过 `jw-x86-verify` 远程 TSan 实测清零。
