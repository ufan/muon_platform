# Vendored `Psb::Sdk` (`platform/third_party/psb_sdk/`)

Read-only vendored snapshot of the zero-dependency C++17 `Psb::Sdk` client tier (`psb::PsbBoard`,
`psb::IModbusTransport`, `psb::MemoryModbusTransport`, `psb::CallbackModbusTransport`, and PSB
Protocol v4.0 register/capability headers) per `ADR-030` §4 and `engineering_process.md` §6.

- **Upstream repository:** `hvb_firmware.git` (`host/libs/psb_core/` + `include/`)
- **Upstream commit:** `b86c036ef99e6a0e23f30f325aa8adc5c2b47820`
- **License:** Apache-2.0 (`Copyright (c) 2026 Jianwei`)
- **Third-party dependencies:** None (C++17 standard library + `Threads::Threads`)
- **Excluded tiers:** `Psb::Core` (`libmodbus`/`toml++` daemon runtime), `psb-svc` (gRPC), `psb-tui` (FTXUI), and Zephyr-only `reg_catalog.h`.
