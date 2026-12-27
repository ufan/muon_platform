# Reusable CMake cross-compile toolchain file for Forlinx OK3568-C (RK3568, 4x Cortex-A55, aarch64).
# Auto-detects Buildroot 2024.02 host toolchain (aarch64-buildroot-linux-gnu, GCC 12.4.0, glibc 2.41,
# sysroot aarch64-buildroot-linux-gnu/sysroot) and falls back to Arm GNU Toolchain 10.3-2021.07
# (aarch64-none-linux-gnu, glibc 2.33, sysroot aarch64-none-linux-gnu/libc) bundled in Forlinx Linux 6.1.118 R1 BSP.
#
# Usage:
#   cmake -S <repo> -B build-arm64 -DCMAKE_TOOLCHAIN_FILE=platform/cmake/toolchains/ok3568-aarch64.cmake \
#         [-DMUON_OK3568_USE_BUILDROOT=ON] [-DOK3568_TOOLCHAIN_ROOT=/path/to/host] \
#         [-DOK3568_EXTRA_SYSROOT=/path/to/aarch64-staging]

# Clear host pkg-config search paths so x86_64 .pc files never leak into cross-compile probes.
unset(ENV{PKG_CONFIG_PATH})

set(CMAKE_SYSTEM_NAME Linux)
set(CMAKE_SYSTEM_PROCESSOR aarch64)

list(APPEND CMAKE_TRY_COMPILE_PLATFORM_VARIABLES
  OK3568_BSP_ROOT
  OK3568_TOOLCHAIN_ROOT
  OK3568_SYSROOT
  OK3568_EXTRA_SYSROOT
  MUON_OK3568_USE_BUILDROOT
  MUON_TARGET_TOOLCHAIN_ROOT
  MUON_TARGET_SYSROOT
  MUON_TARGET_EXTRA_SYSROOT
)

# Accept vendor-neutral MUON_TARGET_* aliases alongside OK3568_* for backward compatibility.
if(NOT DEFINED OK3568_TOOLCHAIN_ROOT OR "${OK3568_TOOLCHAIN_ROOT}" STREQUAL "")
  if(DEFINED MUON_TARGET_TOOLCHAIN_ROOT AND NOT "${MUON_TARGET_TOOLCHAIN_ROOT}" STREQUAL "")
    set(OK3568_TOOLCHAIN_ROOT "${MUON_TARGET_TOOLCHAIN_ROOT}")
  elseif(DEFINED ENV{MUON_TARGET_TOOLCHAIN_ROOT} AND NOT "$ENV{MUON_TARGET_TOOLCHAIN_ROOT}" STREQUAL "")
    set(OK3568_TOOLCHAIN_ROOT "$ENV{MUON_TARGET_TOOLCHAIN_ROOT}")
  endif()
endif()
if(NOT DEFINED OK3568_SYSROOT OR "${OK3568_SYSROOT}" STREQUAL "")
  if(DEFINED MUON_TARGET_SYSROOT AND NOT "${MUON_TARGET_SYSROOT}" STREQUAL "")
    set(OK3568_SYSROOT "${MUON_TARGET_SYSROOT}")
  elseif(DEFINED ENV{MUON_TARGET_SYSROOT} AND NOT "$ENV{MUON_TARGET_SYSROOT}" STREQUAL "")
    set(OK3568_SYSROOT "$ENV{MUON_TARGET_SYSROOT}")
  endif()
endif()
if(NOT DEFINED OK3568_EXTRA_SYSROOT OR "${OK3568_EXTRA_SYSROOT}" STREQUAL "")
  if(DEFINED MUON_TARGET_EXTRA_SYSROOT AND NOT "${MUON_TARGET_EXTRA_SYSROOT}" STREQUAL "")
    set(OK3568_EXTRA_SYSROOT "${MUON_TARGET_EXTRA_SYSROOT}")
  elseif(DEFINED ENV{MUON_TARGET_EXTRA_SYSROOT} AND NOT "$ENV{MUON_TARGET_EXTRA_SYSROOT}" STREQUAL "")
    set(OK3568_EXTRA_SYSROOT "$ENV{MUON_TARGET_EXTRA_SYSROOT}")
  endif()
endif()

if(NOT DEFINED OK3568_BSP_ROOT OR "${OK3568_BSP_ROOT}" STREQUAL "")
  if(DEFINED ENV{OK3568_BSP_ROOT} AND NOT "$ENV{OK3568_BSP_ROOT}" STREQUAL "")
    set(OK3568_BSP_ROOT "$ENV{OK3568_BSP_ROOT}")
  else()
    set(OK3568_BSP_ROOT "$ENV{HOME}/backup/forlinx/bsp/linux-6.1.118/OK3568-linux-source")
  endif()
endif()

if(NOT DEFINED MUON_OK3568_USE_BUILDROOT AND DEFINED ENV{MUON_OK3568_USE_BUILDROOT})
  set(MUON_OK3568_USE_BUILDROOT "$ENV{MUON_OK3568_USE_BUILDROOT}")
endif()

if(NOT DEFINED OK3568_TOOLCHAIN_ROOT OR "${OK3568_TOOLCHAIN_ROOT}" STREQUAL "")
  if(DEFINED ENV{OK3568_TOOLCHAIN_ROOT} AND NOT "$ENV{OK3568_TOOLCHAIN_ROOT}" STREQUAL "")
    set(OK3568_TOOLCHAIN_ROOT "$ENV{OK3568_TOOLCHAIN_ROOT}")
  else()
    set(_ok3568_skip_buildroot FALSE)
    if(DEFINED MUON_OK3568_USE_BUILDROOT AND NOT MUON_OK3568_USE_BUILDROOT)
      set(_ok3568_skip_buildroot TRUE)
    endif()
    if(NOT _ok3568_skip_buildroot)
      foreach(_br_host IN ITEMS
          "/home/forlinx/app-sdk/aarch64-buildroot-linux-gnu_sdk-buildroot"
          "${OK3568_BSP_ROOT}/buildroot/output/rockchip_ok3568-c/host"
          "${OK3568_BSP_ROOT}/buildroot/output/latest/host"
          "${OK3568_BSP_ROOT}/buildroot/output/host")
        if(EXISTS "${_br_host}/bin/aarch64-buildroot-linux-gnu-gcc")
          set(OK3568_TOOLCHAIN_ROOT "${_br_host}")
          break()
        endif()
      endforeach()
    endif()
    if(NOT DEFINED OK3568_TOOLCHAIN_ROOT OR "${OK3568_TOOLCHAIN_ROOT}" STREQUAL "")
      if(MUON_OK3568_USE_BUILDROOT)
        message(FATAL_ERROR
          "MUON_OK3568_USE_BUILDROOT=ON but Buildroot host toolchain was not found under "
          "${OK3568_BSP_ROOT}/buildroot/output/{rockchip_ok3568-c,latest,}/host. "
          "Build Buildroot or pass -DOK3568_TOOLCHAIN_ROOT=/path/to/buildroot/host.")
      endif()
      set(OK3568_TOOLCHAIN_ROOT
        "${OK3568_BSP_ROOT}/prebuilts/gcc/linux-x86/aarch64/gcc-arm-10.3-2021.07-x86_64-aarch64-none-linux-gnu")
    endif()
  endif()
endif()

if(EXISTS "${OK3568_TOOLCHAIN_ROOT}/bin/aarch64-buildroot-linux-gnu-gcc")
  set(_OK3568_TRIPLET "aarch64-buildroot-linux-gnu")
  set(_OK3568_DEFAULT_SYSROOT "${OK3568_TOOLCHAIN_ROOT}/${_OK3568_TRIPLET}/sysroot")
else()
  if(MUON_OK3568_USE_BUILDROOT)
    message(FATAL_ERROR
      "MUON_OK3568_USE_BUILDROOT=ON but Buildroot compiler not found at "
      "${OK3568_TOOLCHAIN_ROOT}/bin/aarch64-buildroot-linux-gnu-gcc")
  endif()
  set(_OK3568_TRIPLET "aarch64-none-linux-gnu")
  set(_OK3568_DEFAULT_SYSROOT "${OK3568_TOOLCHAIN_ROOT}/${_OK3568_TRIPLET}/libc")
endif()

set(_OK3568_BIN "${OK3568_TOOLCHAIN_ROOT}/bin/${_OK3568_TRIPLET}")
if(NOT DEFINED OK3568_SYSROOT OR "${OK3568_SYSROOT}" STREQUAL "")
  if(DEFINED ENV{OK3568_SYSROOT} AND NOT "$ENV{OK3568_SYSROOT}" STREQUAL "")
    set(OK3568_SYSROOT "$ENV{OK3568_SYSROOT}")
  else()
    set(OK3568_SYSROOT "${_OK3568_DEFAULT_SYSROOT}")
  endif()
endif()

if(NOT EXISTS "${_OK3568_BIN}-gcc")
  message(FATAL_ERROR "OK3568 toolchain compiler not found at ${_OK3568_BIN}-gcc")
endif()
if(NOT EXISTS "${OK3568_SYSROOT}/lib64/libc.so.6" AND NOT EXISTS "${OK3568_SYSROOT}/lib/libc.so.6")
  message(FATAL_ERROR "OK3568 sysroot libc not found at ${OK3568_SYSROOT}")
endif()

set(CMAKE_SYSROOT "${OK3568_SYSROOT}")
set(CMAKE_C_COMPILER   "${_OK3568_BIN}-gcc")
set(CMAKE_CXX_COMPILER "${_OK3568_BIN}-g++")
set(CMAKE_ASM_COMPILER "${_OK3568_BIN}-gcc")
set(CMAKE_AR           "${_OK3568_BIN}-ar" CACHE FILEPATH "Archiver")
set(CMAKE_RANLIB       "${_OK3568_BIN}-ranlib" CACHE FILEPATH "Ranlib")
set(CMAKE_STRIP        "${_OK3568_BIN}-strip" CACHE FILEPATH "Strip")
set(CMAKE_OBJCOPY      "${_OK3568_BIN}-objcopy" CACHE FILEPATH "Objcopy")
set(CMAKE_OBJDUMP      "${_OK3568_BIN}-objdump" CACHE FILEPATH "Objdump")
set(CMAKE_NM           "${_OK3568_BIN}-nm" CACHE FILEPATH "Nm")
set(CMAKE_READELF      "${_OK3568_BIN}-readelf" CACHE FILEPATH "Readelf")

set(CMAKE_C_FLAGS_INIT   "-mcpu=cortex-a55")
set(CMAKE_CXX_FLAGS_INIT "-mcpu=cortex-a55")

if(EXISTS "${OK3568_TOOLCHAIN_ROOT}/bin")
  list(PREPEND CMAKE_PROGRAM_PATH "${OK3568_TOOLCHAIN_ROOT}/bin")
endif()

set(CMAKE_FIND_ROOT_PATH "${OK3568_SYSROOT}")
set(_ok3568_rpath_link_dirs "")
if(DEFINED CMAKE_BINARY_DIR AND NOT "${CMAKE_BINARY_DIR}" STREQUAL "")
  list(PREPEND _ok3568_rpath_link_dirs "${CMAKE_BINARY_DIR}")
endif()
if(DEFINED OK3568_EXTRA_SYSROOT AND NOT "${OK3568_EXTRA_SYSROOT}" STREQUAL "" AND EXISTS "${OK3568_EXTRA_SYSROOT}")
  list(APPEND CMAKE_FIND_ROOT_PATH "${OK3568_EXTRA_SYSROOT}")
  list(APPEND _ok3568_rpath_link_dirs
    "${OK3568_EXTRA_SYSROOT}/usr/lib"
    "${OK3568_EXTRA_SYSROOT}/lib"
  )
  set(ENV{PKG_CONFIG_SYSROOT_DIR} "${OK3568_EXTRA_SYSROOT}")
  set(ENV{PKG_CONFIG_LIBDIR}
    "${OK3568_EXTRA_SYSROOT}/lib/pkgconfig:${OK3568_EXTRA_SYSROOT}/usr/lib/pkgconfig:${OK3568_EXTRA_SYSROOT}/usr/share/pkgconfig:${OK3568_SYSROOT}/lib/pkgconfig:${OK3568_SYSROOT}/usr/lib/pkgconfig:${OK3568_SYSROOT}/usr/share/pkgconfig")
else()
  set(ENV{PKG_CONFIG_SYSROOT_DIR} "${OK3568_SYSROOT}")
  set(ENV{PKG_CONFIG_LIBDIR}
    "${OK3568_SYSROOT}/lib/pkgconfig:${OK3568_SYSROOT}/usr/lib/pkgconfig:${OK3568_SYSROOT}/usr/share/pkgconfig")
endif()
list(APPEND _ok3568_rpath_link_dirs
  "${OK3568_SYSROOT}/usr/lib"
  "${OK3568_SYSROOT}/lib64"
  "${OK3568_SYSROOT}/lib"
)
set(_ok3568_rpath_link_flags "")
foreach(_rl_dir IN LISTS _ok3568_rpath_link_dirs)
  if(EXISTS "${_rl_dir}")
    string(APPEND _ok3568_rpath_link_flags " -Wl,-rpath-link,${_rl_dir}")
  endif()
endforeach()
unset(_ok3568_rpath_link_dirs)
unset(_rl_dir)
if(_ok3568_rpath_link_flags)
  string(APPEND CMAKE_EXE_LINKER_FLAGS_INIT "${_ok3568_rpath_link_flags}")
  string(APPEND CMAKE_SHARED_LINKER_FLAGS_INIT "${_ok3568_rpath_link_flags}")
endif()
unset(_ok3568_rpath_link_flags)

set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_PACKAGE ONLY)
