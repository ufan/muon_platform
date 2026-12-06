# Reusable CMake cross-compile toolchain file for Forlinx OK3568-C (RK3568, 4x Cortex-A55, aarch64)
# Defaults to Arm GNU Toolchain 10.3-2021.07 bundled in Forlinx Linux 6.1.118 R1 BSP.
#
# Usage:
#   cmake -S <repo> -B build-arm64 -DCMAKE_TOOLCHAIN_FILE=platform/cmake/toolchains/ok3568-aarch64.cmake \
#         -DOK3568_EXTRA_SYSROOT=/path/to/aarch64-staging

set(CMAKE_SYSTEM_NAME Linux)
set(CMAKE_SYSTEM_PROCESSOR aarch64)

if(NOT DEFINED OK3568_TOOLCHAIN_ROOT)
  if(DEFINED ENV{OK3568_TOOLCHAIN_ROOT})
    set(OK3568_TOOLCHAIN_ROOT "$ENV{OK3568_TOOLCHAIN_ROOT}")
  else()
    set(OK3568_TOOLCHAIN_ROOT
      "/home/yong/backup/forlinx/bsp/linux-6.1.118/OK3568-linux-source/prebuilts/gcc/linux-x86/aarch64/gcc-arm-10.3-2021.07-x86_64-aarch64-none-linux-gnu")
  endif()
endif()

set(_OK3568_TRIPLET "aarch64-none-linux-gnu")
set(_OK3568_BIN "${OK3568_TOOLCHAIN_ROOT}/bin/${_OK3568_TRIPLET}")
set(OK3568_SYSROOT "${OK3568_TOOLCHAIN_ROOT}/${_OK3568_TRIPLET}/libc")

if(NOT EXISTS "${_OK3568_BIN}-gcc")
  message(FATAL_ERROR "OK3568 toolchain compiler not found at ${_OK3568_BIN}-gcc")
endif()
if(NOT EXISTS "${OK3568_SYSROOT}/lib64/libc.so.6")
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

set(CMAKE_FIND_ROOT_PATH "${OK3568_SYSROOT}")
if(DEFINED OK3568_EXTRA_SYSROOT AND EXISTS "${OK3568_EXTRA_SYSROOT}")
  list(APPEND CMAKE_FIND_ROOT_PATH "${OK3568_EXTRA_SYSROOT}")
  set(ENV{PKG_CONFIG_SYSROOT_DIR} "${OK3568_EXTRA_SYSROOT}")
  set(ENV{PKG_CONFIG_LIBDIR} "${OK3568_EXTRA_SYSROOT}/lib/pkgconfig:${OK3568_EXTRA_SYSROOT}/usr/lib/pkgconfig:${OK3568_EXTRA_SYSROOT}/usr/share/pkgconfig")
else()
  set(ENV{PKG_CONFIG_SYSROOT_DIR} "${OK3568_SYSROOT}")
  set(ENV{PKG_CONFIG_LIBDIR} "${OK3568_SYSROOT}/usr/lib/pkgconfig")
endif()

set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_PACKAGE ONLY)
