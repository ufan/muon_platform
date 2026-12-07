# Protobuf C++ codegen + FileDescriptorSet generation for Muon Platform v3 (ADR-019, ADR-020).
if(COMMAND muon_add_proto_library)
  return()
endif()

include("${CMAKE_CURRENT_LIST_DIR}/MuonDependencies.cmake")

function(muon_add_proto_library target_name)
  cmake_parse_arguments(ARG
    "SHARED;STATIC"
    "IMPORT_ROOT;OUT_DIR;DESCRIPTOR_SET_OUT"
    "PROTOS;PROTO_DEPS;LINK_TARGETS"
    ${ARGN})
  if(NOT ARG_PROTOS)
    message(FATAL_ERROR "muon_add_proto_library(${target_name}): PROTOS is required")
  endif()
  muon_provide_protobuf()

  set(_lib_kind STATIC)
  if(ARG_SHARED)
    set(_lib_kind SHARED)
  endif()

  if(TARGET protobuf::protoc AND NOT CMAKE_CROSSCOMPILING)
    set(_protoc_bin $<TARGET_FILE:protobuf::protoc>)
  else()
    find_program(_protoc_prog protoc REQUIRED)
    set(_protoc_bin "${_protoc_prog}")
  endif()

  if(NOT ARG_IMPORT_ROOT)
    set(ARG_IMPORT_ROOT "${CMAKE_CURRENT_SOURCE_DIR}")
  endif()
  if(NOT ARG_OUT_DIR)
    set(ARG_OUT_DIR "${CMAKE_CURRENT_BINARY_DIR}/generated")
  endif()
  file(MAKE_DIRECTORY "${ARG_OUT_DIR}")

  set(_abs_proto_deps "")
  foreach(_dp IN LISTS ARG_PROTO_DEPS)
    get_filename_component(_abs_dp "${_dp}" ABSOLUTE BASE_DIR "${CMAKE_CURRENT_SOURCE_DIR}")
    list(APPEND _abs_proto_deps "${_abs_dp}")
  endforeach()

  set(_gen_srcs "")
  set(_gen_hdrs "")
  set(_abs_protos "")
  foreach(_p IN LISTS ARG_PROTOS)
    get_filename_component(_abs_p "${_p}" ABSOLUTE BASE_DIR "${CMAKE_CURRENT_SOURCE_DIR}")
    file(RELATIVE_PATH _rel "${ARG_IMPORT_ROOT}" "${_abs_p}")
    string(REGEX REPLACE "\\.proto$" ".pb.cc" _cc_rel "${_rel}")
    string(REGEX REPLACE "\\.proto$" ".pb.h" _hh_rel "${_rel}")
    set(_cc_abs "${ARG_OUT_DIR}/${_cc_rel}")
    set(_hh_abs "${ARG_OUT_DIR}/${_hh_rel}")
    get_filename_component(_cc_dir "${_cc_abs}" DIRECTORY)
    file(MAKE_DIRECTORY "${_cc_dir}")
    add_custom_command(
      OUTPUT "${_cc_abs}" "${_hh_abs}"
      COMMAND "${_protoc_bin}"
        --proto_path=${ARG_IMPORT_ROOT}
        --cpp_out=${ARG_OUT_DIR}
        "${_abs_p}"
      DEPENDS "${_abs_p}" ${_abs_proto_deps}
      COMMENT "Generating C++ protobuf code for ${_rel}"
      VERBATIM
    )
    list(APPEND _gen_srcs "${_cc_abs}")
    list(APPEND _gen_hdrs "${_hh_abs}")
    list(APPEND _abs_protos "${_abs_p}")
  endforeach()

  add_library(${target_name} ${_lib_kind} ${_gen_srcs})
  target_include_directories(${target_name} PUBLIC
    $<BUILD_INTERFACE:${ARG_OUT_DIR}>
    $<INSTALL_INTERFACE:${CMAKE_INSTALL_INCLUDEDIR}>
  )
  target_link_libraries(${target_name} PUBLIC protobuf::libprotobuf ${ARG_LINK_TARGETS})
  target_compile_features(${target_name} PUBLIC cxx_std_17)
  set_target_properties(${target_name} PROPERTIES
    POSITION_INDEPENDENT_CODE ON
    MUON_PROTO_GENERATED_HEADERS "${_gen_hdrs}"
    MUON_PROTO_OUT_DIR "${ARG_OUT_DIR}"
  )
  if(UNIX AND NOT APPLE AND ARG_SHARED)
    set_target_properties(${target_name} PROPERTIES
      INSTALL_RPATH "\$ORIGIN"
    )
  endif()

  if(ARG_DESCRIPTOR_SET_OUT)
    get_filename_component(_desc_dir "${ARG_DESCRIPTOR_SET_OUT}" DIRECTORY)
    file(MAKE_DIRECTORY "${_desc_dir}")
    add_custom_command(
      OUTPUT "${ARG_DESCRIPTOR_SET_OUT}"
      COMMAND "${_protoc_bin}"
        --proto_path=${ARG_IMPORT_ROOT}
        --include_imports
        --descriptor_set_out=${ARG_DESCRIPTOR_SET_OUT}
        ${_abs_protos}
      DEPENDS ${_abs_protos} ${_abs_proto_deps}
      COMMENT "Generating FileDescriptorSet ${ARG_DESCRIPTOR_SET_OUT}"
      VERBATIM
    )
    add_custom_target(${target_name}_descriptor ALL DEPENDS "${ARG_DESCRIPTOR_SET_OUT}")
    add_dependencies(${target_name} ${target_name}_descriptor)
  endif()
endfunction()
