# Package export, discovery, and relocation helpers for all Muon repositories.
if(COMMAND muon_install_package_config)
  return()
endif()

include(GNUInstallDirs)
include(CMakePackageConfigHelpers)

# Normalize standalone sibling-package discovery (ADR-031):
#  1. Purge stale cached `*_DIR` entries pointing at retired `_deps/` staging or deleted paths.
#  2. In standalone workspace builds, append sibling `../build/stage/<preset>` to CMAKE_PREFIX_PATH.
#  3. On Linux, propagate existing `<pfx>/lib` directories into CMAKE_BUILD_RPATH so tests run
#     without manual LD_LIBRARY_PATH exports.
macro(muon_setup_package_discovery)
  foreach(_muon_pkg_dir_var IN ITEMS
      MuonContracts_DIR MuonBackbone_DIR MuonCore_DIR
      MuonDaq_DIR MuonGateway_DIR MuonInstrument_DIR)
    if(DEFINED ${_muon_pkg_dir_var} AND "${${_muon_pkg_dir_var}}" MATCHES "/_deps/")
      unset(${_muon_pkg_dir_var} CACHE)
    elseif(DEFINED ${_muon_pkg_dir_var} AND NOT "${${_muon_pkg_dir_var}}" STREQUAL ""
           AND NOT "${${_muon_pkg_dir_var}}" MATCHES "-NOTFOUND$"
           AND NOT EXISTS "${${_muon_pkg_dir_var}}")
      unset(${_muon_pkg_dir_var} CACHE)
    endif()
  endforeach()
  unset(_muon_pkg_dir_var)

  if(EXISTS "${CMAKE_CURRENT_BINARY_DIR}/_deps")
    file(REMOVE_RECURSE "${CMAKE_CURRENT_BINARY_DIR}/_deps")
  endif()

  if(NOT CMAKE_CROSSCOMPILING AND NOT CMAKE_PROJECT_NAME STREQUAL "MuonWorkspaceSuperbuild")
    if(EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/../platform/cmake/MuonCMake.cmake")
      get_filename_component(_muon_preset_name "${CMAKE_CURRENT_BINARY_DIR}" NAME)
      set(_muon_ws_stage_dir "${CMAKE_CURRENT_SOURCE_DIR}/../build/stage/${_muon_preset_name}")
      if(EXISTS "${_muon_ws_stage_dir}")
        get_filename_component(_muon_ws_stage_real "${_muon_ws_stage_dir}" REALPATH)
        list(FIND CMAKE_PREFIX_PATH "${_muon_ws_stage_real}" _muon_stage_idx)
        if(_muon_stage_idx EQUAL -1)
          list(APPEND CMAKE_PREFIX_PATH "${_muon_ws_stage_real}")
        endif()
        unset(_muon_stage_idx)
        unset(_muon_ws_stage_real)
      endif()
      unset(_muon_ws_stage_dir)
      unset(_muon_preset_name)
    endif()
  endif()

  if(UNIX AND NOT APPLE)
    set(_muon_rpath_prefixes ${CMAKE_PREFIX_PATH})
    if(DEFINED ENV{CMAKE_PREFIX_PATH} AND NOT "$ENV{CMAKE_PREFIX_PATH}" STREQUAL "")
      string(REPLACE ":" ";" _muon_env_pfxs "$ENV{CMAKE_PREFIX_PATH}")
      list(APPEND _muon_rpath_prefixes ${_muon_env_pfxs})
      unset(_muon_env_pfxs)
    endif()
    foreach(_muon_pfx IN LISTS _muon_rpath_prefixes)
      if(_muon_pfx AND EXISTS "${_muon_pfx}/lib")
        list(APPEND CMAKE_BUILD_RPATH "${_muon_pfx}/lib")
      endif()
      if(_muon_pfx AND EXISTS "${_muon_pfx}/lib64")
        list(APPEND CMAKE_BUILD_RPATH "${_muon_pfx}/lib64")
      endif()
    endforeach()
    if(CMAKE_BUILD_RPATH)
      list(REMOVE_DUPLICATES CMAKE_BUILD_RPATH)
    endif()
    unset(_muon_pfx)
    unset(_muon_rpath_prefixes)
  endif()
endmacro()

function(muon_install_package_config)
  cmake_parse_arguments(ARG "" "PACKAGE_NAME;VERSION;CONFIG_IN;NAMESPACE;COMPATIBILITY" "TARGETS" ${ARGN})
  if(NOT ARG_COMPATIBILITY)
    set(ARG_COMPATIBILITY "SameMajorVersion")
  endif()
  if(NOT ARG_NAMESPACE)
    set(ARG_NAMESPACE "Muon::")
  endif()

  if(ARG_TARGETS)
    install(TARGETS ${ARG_TARGETS}
      EXPORT ${ARG_PACKAGE_NAME}Targets
      RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR}
      LIBRARY DESTINATION ${CMAKE_INSTALL_LIBDIR}
      ARCHIVE DESTINATION ${CMAKE_INSTALL_LIBDIR}
    )
  endif()

  install(EXPORT ${ARG_PACKAGE_NAME}Targets
    NAMESPACE ${ARG_NAMESPACE}
    DESTINATION "${CMAKE_INSTALL_LIBDIR}/cmake/${ARG_PACKAGE_NAME}"
  )

  configure_package_config_file(
    "${ARG_CONFIG_IN}"
    "${CMAKE_CURRENT_BINARY_DIR}/${ARG_PACKAGE_NAME}Config.cmake"
    INSTALL_DESTINATION "${CMAKE_INSTALL_LIBDIR}/cmake/${ARG_PACKAGE_NAME}"
  )
  write_basic_package_version_file(
    "${CMAKE_CURRENT_BINARY_DIR}/${ARG_PACKAGE_NAME}ConfigVersion.cmake"
    VERSION "${ARG_VERSION}"
    COMPATIBILITY "${ARG_COMPATIBILITY}"
  )
  install(FILES
    "${CMAKE_CURRENT_BINARY_DIR}/${ARG_PACKAGE_NAME}Config.cmake"
    "${CMAKE_CURRENT_BINARY_DIR}/${ARG_PACKAGE_NAME}ConfigVersion.cmake"
    DESTINATION "${CMAKE_INSTALL_LIBDIR}/cmake/${ARG_PACKAGE_NAME}"
  )
endfunction()

# Inspect the transitive link graph of TARGETS rather than global `if(TARGET ...)` existence,
# so ADR-019 repository DAG guards hold in both standalone builds and MuonWorkspaceSuperbuild.
function(muon_assert_targets_forbid_links)
  cmake_parse_arguments(ARG "" "MESSAGE" "TARGETS;FORBIDDEN" ${ARGN})
  if(NOT ARG_MESSAGE)
    set(ARG_MESSAGE "ADR-019 DAG purity violation")
  endif()
  foreach(_root IN LISTS ARG_TARGETS)
    if(NOT TARGET ${_root})
      continue()
    endif()
    set(_queue "${_root}")
    set(_visited "")
    while(_queue)
      list(POP_FRONT _queue _cur)
      if(_cur IN_LIST _visited)
        continue()
      endif()
      list(APPEND _visited "${_cur}")
      if(NOT TARGET ${_cur})
        continue()
      endif()
      get_target_property(_cur_type ${_cur} TYPE)
      set(_deps "")
      if(NOT _cur_type STREQUAL "INTERFACE_LIBRARY")
        get_target_property(_ll ${_cur} LINK_LIBRARIES)
        if(_ll)
          list(APPEND _deps ${_ll})
        endif()
      endif()
      get_target_property(_ill ${_cur} INTERFACE_LINK_LIBRARIES)
      if(_ill)
        list(APPEND _deps ${_ill})
      endif()
      foreach(_raw_dep IN LISTS _deps)
        string(REGEX REPLACE "\\$<[^:>]+:([^>]+)>" "\\1" _dep "${_raw_dep}")
        if(_dep IN_LIST ARG_FORBIDDEN)
          message(FATAL_ERROR "${ARG_MESSAGE}: target '${_root}' transitively links forbidden '${_dep}' (via '${_cur}')")
        endif()
        if(TARGET ${_dep} AND NOT _dep IN_LIST _visited)
          list(APPEND _queue "${_dep}")
        endif()
      endforeach()
    endwhile()
  endforeach()
endfunction()
