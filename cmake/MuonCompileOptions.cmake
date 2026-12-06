# Unified C++17 compiler options, strict warnings, PIC, and relocatable RPATH for all Muon repos.
if(COMMAND muon_apply_compile_options)
  return()
endif()

include(CheckIPOSupported)

set(CMAKE_CXX_STANDARD 17 CACHE STRING "Muon baseline C++ standard (C++17)")
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)

# Allow CMake >= 4.0 to configure older FetchContent/external packages (e.g. oneTBB 2021.11.0).
if(NOT DEFINED CMAKE_POLICY_VERSION_MINIMUM)
  set(CMAKE_POLICY_VERSION_MINIMUM "3.5" CACHE STRING "Minimum policy floor for third-party CMake")
endif()

option(MUON_ENABLE_IPO "Enable LTO/IPO in Release/RelWithDebInfo builds when supported" OFF)
if(MUON_ENABLE_IPO AND NOT CMAKE_BUILD_TYPE STREQUAL "Debug")
  check_ipo_supported(RESULT _muon_ipo_ok OUTPUT _muon_ipo_err)
  if(_muon_ipo_ok)
    set(CMAKE_INTERPROCEDURAL_OPTIMIZATION ON)
  endif()
endif()

function(muon_enable_relocatable_rpath target_name)
  if(UNIX AND NOT APPLE)
    set_target_properties(${target_name} PROPERTIES
      BUILD_RPATH_USE_ORIGIN ON
      INSTALL_RPATH "\$ORIGIN:\$ORIGIN/../lib:\$ORIGIN/../${CMAKE_INSTALL_LIBDIR}"
    )
  endif()
endfunction()

function(muon_apply_compile_options target_name)
  cmake_parse_arguments(ARG "PEDANTIC;WERROR" "" "" ${ARGN})
  target_compile_features(${target_name} PUBLIC cxx_std_17)
  if(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
    target_compile_options(${target_name} PRIVATE -Wall -Wextra)
    if(ARG_PEDANTIC)
      target_compile_options(${target_name} PRIVATE -Wpedantic)
    endif()
    if(ARG_WERROR)
      target_compile_options(${target_name} PRIVATE -Werror)
    endif()
  endif()
  muon_enable_relocatable_rpath(${target_name})
endfunction()
