# Package export and relocation helpers for all Muon repositories.
if(COMMAND muon_install_package_config)
  return()
endif()

include(GNUInstallDirs)
include(CMakePackageConfigHelpers)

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
