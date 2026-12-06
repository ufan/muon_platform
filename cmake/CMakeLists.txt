cmake_minimum_required(VERSION 3.20)
project(MuonWorkspaceSuperbuild VERSION 0.3.0 LANGUAGES C CXX)

# Workspace-wide superbuild chaining contracts -> backbone -> core -> daq -> gateway -> instrument.
# Usage from workspace root:
#   cmake -S platform/cmake -B build/v3-superbuild -G Ninja -DMUON_WS_ROOT=$PWD

if(NOT DEFINED MUON_WS_ROOT)
  get_filename_component(MUON_WS_ROOT "${CMAKE_CURRENT_SOURCE_DIR}/../.." REALPATH)
endif()

set(CMAKE_PREFIX_PATH "${CMAKE_BINARY_DIR}/stage" ${CMAKE_PREFIX_PATH})
set(MUON_VENDOR_DIR "${MUON_WS_ROOT}/platform/third_party" CACHE PATH "" FORCE)

option(MUON_SUPERBUILD_CONTRACTS "Include contracts" ON)
option(MUON_SUPERBUILD_BACKBONE "Include backbone" ON)
option(MUON_SUPERBUILD_CORE "Include core (MuonCore SDK)" ON)
option(MUON_SUPERBUILD_DAQ "Include daq" ON)
option(MUON_SUPERBUILD_GATEWAY "Include gateway" ON)
option(MUON_SUPERBUILD_INSTRUMENT "Include instrument" ON)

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
