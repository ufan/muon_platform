# Entry module for MuonCMake (platform/cmake/)
if(DEFINED _MUON_CMAKE_LOADED)
  muon_setup_package_discovery()
  return()
endif()
set(_MUON_CMAKE_LOADED TRUE)

get_filename_component(MUON_CMAKE_DIR "${CMAKE_CURRENT_LIST_FILE}" DIRECTORY)
list(APPEND CMAKE_MODULE_PATH "${MUON_CMAKE_DIR}")

include("${MUON_CMAKE_DIR}/MuonCompileOptions.cmake")
include("${MUON_CMAKE_DIR}/MuonDependencies.cmake")
include("${MUON_CMAKE_DIR}/MuonCommsDslCodegen.cmake")
include("${MUON_CMAKE_DIR}/MuonProtoCodegen.cmake")
include("${MUON_CMAKE_DIR}/MuonPackageHelpers.cmake")

muon_setup_package_discovery()
