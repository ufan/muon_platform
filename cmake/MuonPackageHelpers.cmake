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
