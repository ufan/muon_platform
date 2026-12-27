# Muon Platform Shared Vendor Dependencies (`platform/third_party/`)

Single canonical vendor tree resolved via `platform/cmake/MuonDependencies.cmake` across all C++ repositories (`contracts`, `backbone`, `gateway`, `core`, `daq`, `instrument`) with zero cross-repo duplication. System/Buildroot packages (`protobuf`, `libzmq`, `cppzmq`, `oneTBB`, `sqlite3`, `zstd`, `nlohmann-json`, `libusb-1.0`, `libmodbus`, `spdlog`, `fmt`, `catch2`) are discovered via `find_package` / `pkg-config` first.

| Directory | Upstream Project | Version / Commit | License | Consuming Repo(s) |
|---|---|---|---|---|
| `asio/` | `chriskohlhoff/asio` | `v1.39.0` (`ASIO_STANDALONE`) | BSL-1.0 | `backbone/`, `instrument/` |
| `cli11/` | `CLIUtils/CLI11` | `v2.3.2` | BSD-3-Clause | `core/`, `gateway/`, `instrument/` |
| `comms/` | `commschamp/comms` | `v5.6` (`74476d7`) | MPL-2.0 | `contracts/wire/` |
| `hfsm2/` | `andrew-gresyk/HFSM2` | `v2.12.1` (`d286577`) | MIT | `daq/`, `instrument/` |
| `jsoncons/` | `danielaparker/jsoncons` | `6603831` | BSL-1.0 | `contracts/`, `core/`, `instrument/` |
| `libhv/` | `ithewei/libhv` | `v1.3.4` (`b1a6cbd`) | BSD-3-Clause | `gateway/` ONLY |
| `mcap/` | `foxglove/mcap` | `v2.2.0` (`ce83d8e`) | MIT | `core/io/`, `daq/` |
| `rapidcsv/` | `d99kris/rapidcsv` | `v9.09` | BSD-3-Clause | `core/` |
| `readerwriterqueue/` | `cameron314/readerwriterqueue` | `07abad5` | BSD-2-Clause | `backbone/`, `daq/` |
| `sqlitecpp/` | `SRombauts/SQLiteCpp` | `v4.0.0` (`7302cd3`) | MIT | `core/conditions/`, `instrument/` |
| `tomlplusplus/` | `marzer/tomlplusplus` | `9cd09ed` | MIT | `core/`, `instrument/` |
| `eigen3/` | `libeigen/eigen` | `3.4.0` | MPL-2.0 | `core/recon/` |
| `quill/` | `odygrd/quill` | `v9.0.3` | MIT | `backbone/` (log helper), `daq/`, `instrument/`, `gateway/` |
| `boost_histogram/` | `boostorg/{histogram,config,core,mp11,variant2,throw_exception,assert}` | `Boost 1.87` minimal standalone subset (`313` headers) | BSL-1.0 | `core/` (`pipeline/`, `monitoring/`, `qc/`, `cli/`, pImpl-isolated) |
| `nanoarrow/` | `apache/arrow-nanoarrow` (bundled + `flatcc` IPC) | `v0.9.0` | Apache-2.0 | `core/io/`, `core/cli/` |
| `ftxui/` | `ArthurSonzogni/FTXUI` | `v5.0.0` (minimal static library subset, zero `ncurses`/X11/Wayland) | MIT | `instrument/` (`muonctl` tunnel TUI) |
| `psb_sdk/` | `jianwei/hvb_firmware` (`Psb::Sdk` zero-dep C++17 subset) | `b86c036` (Protocol v4.0) | Apache-2.0 | `instrument/` (`Muon::Domains` `PsbDomainBackend`) |
| `nanobind/` | `wjakob/nanobind` (+ bundled `Tessil/robin-map` headers) | `v3.1.0` | BSD-3-Clause / MIT | `instrument/sdk/` (`_muon_sdk` `abi3` Python bindings) |
