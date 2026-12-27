# Protobuf C++ codegen + FileDescriptorSet generation for Muon Platform v3 (ADR-019, ADR-020).
# Supports native protoc generation on dev hosts and pre-generated staging during cross-compilation.
if(COMMAND muon_add_proto_library)
  return()
endif()

include("${CMAKE_CURRENT_LIST_DIR}/MuonDependencies.cmake")

set(MUON_CODEGEN_PREGENERATED_DIR "" CACHE PATH
  "Optional root dir containing host pre-generated commsdsl/ and proto/ trees")
set(MUON_PROTO_PREGENERATED_DIR "" CACHE PATH
  "Optional dir containing host pre-generated Protobuf C++/descriptors and proto_meta.txt")

function(_muon_resolve_proto_pregen out_var)
  if(MUON_PROTO_PREGENERATED_DIR)
    set(${out_var} "${MUON_PROTO_PREGENERATED_DIR}" PARENT_SCOPE)
  elseif(MUON_CODEGEN_PREGENERATED_DIR)
    set(${out_var} "${MUON_CODEGEN_PREGENERATED_DIR}/proto" PARENT_SCOPE)
  else()
    set(${out_var} "" PARENT_SCOPE)
  endif()
endfunction()

function(_muon_find_protoc out_var)
  if(TARGET protobuf::protoc AND NOT CMAKE_CROSSCOMPILING)
    set(${out_var} $<TARGET_FILE:protobuf::protoc> PARENT_SCOPE)
  else()
    find_program(_muon_protoc_prog protoc REQUIRED)
    set(${out_var} "${_muon_protoc_prog}" PARENT_SCOPE)
  endif()
endfunction()

function(_muon_verify_proto_pregen pregen_dir import_root)
  set(_meta_file "${pregen_dir}/proto_meta.txt")
  if(NOT EXISTS "${_meta_file}")
    message(FATAL_ERROR
      "MuonProtoCodegen: missing '${_meta_file}' in pre-generated directory '${pregen_dir}'.")
  endif()

  file(STRINGS "${_meta_file}" _meta_lines ENCODING UTF-8)
  set(_meta_protoc_ver "")
  foreach(_line IN LISTS _meta_lines)
    if(_line MATCHES "^PROTOC_VERSION=([0-9]+\\.[0-9]+\\.[0-9]+)")
      set(_meta_protoc_ver "${CMAKE_MATCH_1}")
    elseif(_line MATCHES "^PROTO_SHA256 ([^=]+)=([0-9a-fA-F]+)$")
      string(MAKE_C_IDENTIFIER "${CMAKE_MATCH_1}" _key_id)
      set(_meta_sha_${_key_id} "${CMAKE_MATCH_2}")
    endif()
  endforeach()

  if(NOT _meta_protoc_ver)
    message(FATAL_ERROR "MuonProtoCodegen: PROTOC_VERSION missing in ${_meta_file}")
  endif()

  if(DEFINED Protobuf_VERSION AND Protobuf_VERSION MATCHES "^([0-9]+\\.[0-9]+\\.[0-9]+)")
    set(_target_pb_ver "${CMAKE_MATCH_1}")
    if(NOT _target_pb_ver STREQUAL _meta_protoc_ver)
      message(FATAL_ERROR
        "MuonProtoCodegen: pre-generated protoc version (${_meta_protoc_ver}) does not match "
        "target Protobuf library version (${_target_pb_ver}).")
    endif()
  endif()

  foreach(_abs_p IN LISTS ARGN)
    file(RELATIVE_PATH _rel "${import_root}" "${_abs_p}")
    string(MAKE_C_IDENTIFIER "${_rel}" _key_id)
    if(NOT DEFINED _meta_sha_${_key_id})
      message(FATAL_ERROR
        "MuonProtoCodegen: missing SHA-256 entry for '${_rel}' in ${_meta_file}. "
        "Re-run contracts/scripts/pregen_host_codegen.sh.")
    endif()
    file(SHA256 "${_abs_p}" _actual_sha)
    if(NOT _actual_sha STREQUAL _meta_sha_${_key_id})
      message(FATAL_ERROR
        "MuonProtoCodegen: pre-generated Protobuf files are STALE for '${_rel}'!\n"
        "  current SHA-256 : ${_actual_sha}\n"
        "  meta SHA-256    : ${_meta_sha_${_key_id}}\n"
        "Re-run contracts/scripts/pregen_host_codegen.sh on the dev host.")
    endif()
  endforeach()
endfunction()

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

  _muon_resolve_proto_pregen(_pregen_dir)
  if(NOT _pregen_dir)
    _muon_find_protoc(_protoc_bin)
  endif()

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
    if(_pregen_dir)
      set(_pregen_cc "${_pregen_dir}/generated/${_cc_rel}")
      set(_pregen_hh "${_pregen_dir}/generated/${_hh_rel}")
      if(NOT EXISTS "${_pregen_cc}" OR NOT EXISTS "${_pregen_hh}")
        message(FATAL_ERROR
          "MuonProtoCodegen: missing pre-generated files for '${_rel}' in ${_pregen_dir}/generated")
      endif()
      add_custom_command(
        OUTPUT "${_cc_abs}" "${_hh_abs}"
        COMMAND "${CMAKE_COMMAND}" -E copy_if_different "${_pregen_cc}" "${_cc_abs}"
        COMMAND "${CMAKE_COMMAND}" -E copy_if_different "${_pregen_hh}" "${_hh_abs}"
        DEPENDS "${_pregen_cc}" "${_pregen_hh}"
        COMMENT "Staging pre-generated C++ protobuf code for ${_rel}"
        VERBATIM
      )
    else()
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
    endif()
    list(APPEND _gen_srcs "${_cc_abs}")
    list(APPEND _gen_hdrs "${_hh_abs}")
    list(APPEND _abs_protos "${_abs_p}")
  endforeach()

  if(_pregen_dir)
    _muon_verify_proto_pregen("${_pregen_dir}" "${ARG_IMPORT_ROOT}" ${_abs_protos} ${_abs_proto_deps})
  endif()

  set_source_files_properties(${_gen_srcs} PROPERTIES OBJECT_DEPENDS "${_gen_hdrs}")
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
    if(_pregen_dir)
      get_filename_component(_desc_name "${ARG_DESCRIPTOR_SET_OUT}" NAME)
      if(EXISTS "${_pregen_dir}/contracts.d/${_desc_name}")
        set(_pregen_desc "${_pregen_dir}/contracts.d/${_desc_name}")
      elseif(EXISTS "${_pregen_dir}/${_desc_name}")
        set(_pregen_desc "${_pregen_dir}/${_desc_name}")
      else()
        message(FATAL_ERROR
          "MuonProtoCodegen: missing pre-generated descriptor '${_desc_name}' in ${_pregen_dir}")
      endif()
      add_custom_command(
        OUTPUT "${ARG_DESCRIPTOR_SET_OUT}"
        COMMAND "${CMAKE_COMMAND}" -E copy_if_different "${_pregen_desc}" "${ARG_DESCRIPTOR_SET_OUT}"
        DEPENDS "${_pregen_desc}"
        COMMENT "Staging pre-generated FileDescriptorSet ${_desc_name}"
        VERBATIM
      )
    else()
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
    endif()
    add_custom_target(${target_name}_descriptor ALL DEPENDS "${ARG_DESCRIPTOR_SET_OUT}")
    add_dependencies(${target_name} ${target_name}_descriptor)
  endif()
endfunction()

function(muon_add_proto_descriptor_set target_name)
  cmake_parse_arguments(ARG
    ""
    "IMPORT_ROOT;OUT_FILE"
    "PROTOS"
    ${ARGN})
  if(NOT ARG_OUT_FILE OR NOT ARG_PROTOS)
    message(FATAL_ERROR "muon_add_proto_descriptor_set(${target_name}): OUT_FILE and PROTOS are required")
  endif()
  muon_provide_protobuf()
  if(NOT ARG_IMPORT_ROOT)
    set(ARG_IMPORT_ROOT "${CMAKE_CURRENT_SOURCE_DIR}")
  endif()

  set(_abs_protos "")
  foreach(_p IN LISTS ARG_PROTOS)
    get_filename_component(_abs_p "${_p}" ABSOLUTE BASE_DIR "${CMAKE_CURRENT_SOURCE_DIR}")
    list(APPEND _abs_protos "${_abs_p}")
  endforeach()

  get_filename_component(_out_dir "${ARG_OUT_FILE}" DIRECTORY)
  file(MAKE_DIRECTORY "${_out_dir}")

  _muon_resolve_proto_pregen(_pregen_dir)
  if(_pregen_dir)
    _muon_verify_proto_pregen("${_pregen_dir}" "${ARG_IMPORT_ROOT}" ${_abs_protos})
    get_filename_component(_desc_name "${ARG_OUT_FILE}" NAME)
    if(EXISTS "${_pregen_dir}/contracts.d/${_desc_name}")
      set(_pregen_desc "${_pregen_dir}/contracts.d/${_desc_name}")
    elseif(EXISTS "${_pregen_dir}/${_desc_name}")
      set(_pregen_desc "${_pregen_dir}/${_desc_name}")
    else()
      message(FATAL_ERROR "MuonProtoCodegen: missing pre-generated descriptor '${_desc_name}' in ${_pregen_dir}")
    endif()
    add_custom_command(
      OUTPUT "${ARG_OUT_FILE}"
      COMMAND "${CMAKE_COMMAND}" -E copy_if_different "${_pregen_desc}" "${ARG_OUT_FILE}"
      DEPENDS "${_pregen_desc}"
      COMMENT "Staging pre-generated combined ${_desc_name}"
      VERBATIM
    )
  else()
    _muon_find_protoc(_protoc_bin)
    add_custom_command(
      OUTPUT "${ARG_OUT_FILE}"
      COMMAND "${_protoc_bin}"
        "--proto_path=${ARG_IMPORT_ROOT}"
        --include_imports
        "--descriptor_set_out=${ARG_OUT_FILE}"
        ${_abs_protos}
      DEPENDS ${_abs_protos}
      COMMENT "Generating combined ${ARG_OUT_FILE}"
      VERBATIM
    )
  endif()
  add_custom_target(${target_name} ALL DEPENDS "${ARG_OUT_FILE}")
endfunction()
