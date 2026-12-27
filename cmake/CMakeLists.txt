cmake_minimum_required(VERSION 3.20)
# Kept for backward compatibility; canonical Superbuild entry lives at superbuild/CMakeLists.txt (ADR-031).
if(NOT DEFINED MUON_WS_ROOT OR "${MUON_WS_ROOT}" STREQUAL "")
  get_filename_component(MUON_WS_ROOT "${CMAKE_CURRENT_SOURCE_DIR}/../.." REALPATH)
endif()
include("${CMAKE_CURRENT_SOURCE_DIR}/superbuild/CMakeLists.txt")
