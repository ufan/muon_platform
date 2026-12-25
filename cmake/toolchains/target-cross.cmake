# Vendor-neutral CMake cross-compilation toolchain dispatcher for Muon Platform.
# Referenced by `cross` / `cross-test` CMakePresets across all product repositories so
# individual repositories never hardcode a specific SoM/SoC/SBC vendor.
#
# Usage:
#   MUON_TARGET=ok3568 MUON_TARGET_EXTRA_SYSROOT=/tmp/muon-arm64/sysroot \
#     MUON_CODEGEN_PREGENERATED_DIR=/tmp/muon-arm64/host-pregen \
#     cmake --preset cross
# Or pass an explicit toolchain file via MUON_TOOLCHAIN_FILE (cache variable or env var).

list(APPEND CMAKE_TRY_COMPILE_PLATFORM_VARIABLES
  MUON_TARGET
  MUON_TOOLCHAIN_FILE
  MUON_TARGET_SYSROOT
  MUON_TARGET_EXTRA_SYSROOT
  MUON_TARGET_TOOLCHAIN_ROOT
)

# Resolve MUON_TOOLCHAIN_FILE or MUON_TARGET from cache variable or environment.
if(NOT DEFINED MUON_TOOLCHAIN_FILE OR "${MUON_TOOLCHAIN_FILE}" STREQUAL "")
  if(DEFINED ENV{MUON_TOOLCHAIN_FILE} AND NOT "$ENV{MUON_TOOLCHAIN_FILE}" STREQUAL "")
    set(MUON_TOOLCHAIN_FILE "$ENV{MUON_TOOLCHAIN_FILE}")
  endif()
endif()

if(NOT DEFINED MUON_TARGET OR "${MUON_TARGET}" STREQUAL "")
  if(DEFINED ENV{MUON_TARGET} AND NOT "$ENV{MUON_TARGET}" STREQUAL "")
    set(MUON_TARGET "$ENV{MUON_TARGET}")
  endif()
endif()

set(_muon_delegate_toolchain "")
if(DEFINED MUON_TOOLCHAIN_FILE AND NOT "${MUON_TOOLCHAIN_FILE}" STREQUAL "")
  if(NOT EXISTS "${MUON_TOOLCHAIN_FILE}")
    message(FATAL_ERROR
      "Muon cross toolchain: MUON_TOOLCHAIN_FILE='${MUON_TOOLCHAIN_FILE}' does not exist.")
  endif()
  set(_muon_delegate_toolchain "${MUON_TOOLCHAIN_FILE}")
elseif(DEFINED MUON_TARGET AND NOT "${MUON_TARGET}" STREQUAL "")
  foreach(_cand IN ITEMS
      "${CMAKE_CURRENT_LIST_DIR}/${MUON_TARGET}.cmake"
      "${CMAKE_CURRENT_LIST_DIR}/${MUON_TARGET}-aarch64.cmake"
      "${CMAKE_CURRENT_LIST_DIR}/${MUON_TARGET}-linux.cmake")
    if(EXISTS "${_cand}")
      set(_muon_delegate_toolchain "${_cand}")
      break()
    endif()
  endforeach()
  if("${_muon_delegate_toolchain}" STREQUAL "")
    message(FATAL_ERROR
      "Muon cross toolchain: unknown MUON_TARGET='${MUON_TARGET}' "
      "(no matching toolchain under ${CMAKE_CURRENT_LIST_DIR}).")
  endif()
else()
  message(FATAL_ERROR
    "Muon cross preset requires MUON_TARGET (e.g. MUON_TARGET=ok3568, or use `muon target build`) "
    "or MUON_TOOLCHAIN_FILE. Refusing to fall back to native host compiler.")
endif()

# Normalize generic target sysroot / toolchain overrides from environment when not passed via -D.
foreach(_var IN ITEMS MUON_TARGET_TOOLCHAIN_ROOT MUON_TARGET_SYSROOT MUON_TARGET_EXTRA_SYSROOT)
  if(NOT DEFINED ${_var} OR "${${_var}}" STREQUAL "")
    if(DEFINED ENV{${_var}} AND NOT "$ENV{${_var}}" STREQUAL "")
      set(${_var} "$ENV{${_var}}")
    endif()
  endif()
endforeach()
unset(_var)

# Preserve host Python3 (with PyYAML etc.) when an SDK bin dir is prepended to PATH.
if(NOT DEFINED Python3_EXECUTABLE OR "${Python3_EXECUTABLE}" STREQUAL "")
  if(DEFINED ENV{MUON_HOST_PYTHON3} AND NOT "$ENV{MUON_HOST_PYTHON3}" STREQUAL "")
    set(Python3_EXECUTABLE "$ENV{MUON_HOST_PYTHON3}" CACHE FILEPATH "Host Python3 interpreter")
  elseif(EXISTS "/usr/bin/python3")
    set(Python3_EXECUTABLE "/usr/bin/python3" CACHE FILEPATH "Host Python3 interpreter")
  endif()
endif()

# Forward host pre-generated codegen dir from environment when set.
if(NOT DEFINED MUON_CODEGEN_PREGENERATED_DIR OR "${MUON_CODEGEN_PREGENERATED_DIR}" STREQUAL "")
  if(DEFINED ENV{MUON_CODEGEN_PREGENERATED_DIR} AND NOT "$ENV{MUON_CODEGEN_PREGENERATED_DIR}" STREQUAL "")
    set(MUON_CODEGEN_PREGENERATED_DIR "$ENV{MUON_CODEGEN_PREGENERATED_DIR}" CACHE PATH
      "Host pre-generated codegen root")
  endif()
endif()

include("${_muon_delegate_toolchain}")
unset(_muon_delegate_toolchain)

# Add staged extra sysroot prefix ONLY when explicitly provided (never leak host /usr).
if(DEFINED MUON_TARGET_EXTRA_SYSROOT AND NOT "${MUON_TARGET_EXTRA_SYSROOT}" STREQUAL ""
    AND EXISTS "${MUON_TARGET_EXTRA_SYSROOT}/usr")
  list(FIND CMAKE_PREFIX_PATH "${MUON_TARGET_EXTRA_SYSROOT}/usr" _muon_pfx_idx)
  if(_muon_pfx_idx EQUAL -1)
    list(APPEND CMAKE_PREFIX_PATH "${MUON_TARGET_EXTRA_SYSROOT}/usr")
  endif()
  unset(_muon_pfx_idx)
endif()
