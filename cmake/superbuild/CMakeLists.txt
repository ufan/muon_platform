cmake_minimum_required(VERSION 3.20)
project(MuonWorkspaceSuperbuild VERSION 0.3.0 LANGUAGES C CXX)

# Pure-CMake workspace Superbuild (ADR-031): single Ninja graph chaining
#   contracts -> backbone -> core -> daq -> gateway -> instrument -> ui
# Zero product C++ lives inside platform/. Standalone single-repo builds remain first-class.
#
# Usage from workspace root:
#   muon build [--preset dev|release|asan|tsan] [--test]
#   cmake --preset dev -S platform/cmake/superbuild

include(CTest)
include(GNUInstallDirs)

if(NOT DEFINED MUON_WS_ROOT OR "${MUON_WS_ROOT}" STREQUAL "")
  get_filename_component(MUON_WS_ROOT "${CMAKE_CURRENT_LIST_DIR}/../../.." REALPATH)
endif()

set(MUON_VENDOR_DIR "${MUON_WS_ROOT}/platform/third_party" CACHE PATH "Canonical Muon third-party cache" FORCE)

# Initialize MuonCMake once at root scope (ccache, mold, C++17, global providers).
include("${CMAKE_CURRENT_LIST_DIR}/../MuonCMake.cmake")

if(CMAKE_CROSSCOMPILING AND BUILD_TESTING)
  set(_muon_default_sb_ui OFF)
else()
  set(_muon_default_sb_ui ON)
endif()

option(MUON_SUPERBUILD_CONTRACTS "Include contracts" ON)
option(MUON_SUPERBUILD_BACKBONE "Include backbone" ON)
option(MUON_SUPERBUILD_CORE "Include core (MuonCore SDK)" ON)
option(MUON_SUPERBUILD_DAQ "Include daq" ON)
option(MUON_SUPERBUILD_GATEWAY "Include gateway" ON)
option(MUON_SUPERBUILD_INSTRUMENT "Include instrument" ON)
option(MUON_SUPERBUILD_UI "Include ui" ${_muon_default_sb_ui})

if(MUON_SUPERBUILD_CONTRACTS AND EXISTS "${MUON_WS_ROOT}/contracts/CMakeLists.txt")
  add_subdirectory("${MUON_WS_ROOT}/contracts" "${CMAKE_BINARY_DIR}/contracts")
endif()
if(MUON_SUPERBUILD_BACKBONE AND EXISTS "${MUON_WS_ROOT}/backbone/CMakeLists.txt")
  add_subdirectory("${MUON_WS_ROOT}/backbone" "${CMAKE_BINARY_DIR}/backbone")
endif()
if(MUON_SUPERBUILD_CORE AND EXISTS "${MUON_WS_ROOT}/core/CMakeLists.txt")
  add_subdirectory("${MUON_WS_ROOT}/core" "${CMAKE_BINARY_DIR}/core")
endif()
if(MUON_SUPERBUILD_DAQ AND EXISTS "${MUON_WS_ROOT}/daq/CMakeLists.txt")
  add_subdirectory("${MUON_WS_ROOT}/daq" "${CMAKE_BINARY_DIR}/daq")
endif()
if(MUON_SUPERBUILD_GATEWAY AND EXISTS "${MUON_WS_ROOT}/gateway/CMakeLists.txt")
  add_subdirectory("${MUON_WS_ROOT}/gateway" "${CMAKE_BINARY_DIR}/gateway")
endif()
if(MUON_SUPERBUILD_INSTRUMENT AND EXISTS "${MUON_WS_ROOT}/instrument/CMakeLists.txt")
  add_subdirectory("${MUON_WS_ROOT}/instrument" "${CMAKE_BINARY_DIR}/instrument")
endif()
if(MUON_SUPERBUILD_UI AND EXISTS "${MUON_WS_ROOT}/ui/CMakeLists.txt")
  add_subdirectory("${MUON_WS_ROOT}/ui" "${CMAKE_BINARY_DIR}/ui")
endif()
