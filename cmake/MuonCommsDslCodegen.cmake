# CommsDSL C++ header codegen with optional host pre-generation verification (OK3568 cross-compile).
if(COMMAND muon_add_commsdsl_headers)
  return()
endif()

set(MUON_CODEGEN_PREGENERATED_DIR "" CACHE PATH
  "Optional root dir containing host pre-generated commsdsl/ and proto/ trees")
set(MUON_COMMSDSL_PREGENERATED_DIR "" CACHE PATH
  "Optional dir containing host pre-generated CommsDSL headers and commsdsl_meta.txt")

function(_muon_resolve_commsdsl_pregen out_var)
  if(MUON_COMMSDSL_PREGENERATED_DIR)
    set(${out_var} "${MUON_COMMSDSL_PREGENERATED_DIR}" PARENT_SCOPE)
  elseif(MUON_CODEGEN_PREGENERATED_DIR)
    set(${out_var} "${MUON_CODEGEN_PREGENERATED_DIR}/commsdsl" PARENT_SCOPE)
  else()
    set(${out_var} "" PARENT_SCOPE)
  endif()
endfunction()

function(muon_add_commsdsl_headers target_name)
  cmake_parse_arguments(ARG "" "SCHEMA;OUT_DIR" "" ${ARGN})
  if(NOT ARG_SCHEMA)
    message(FATAL_ERROR "muon_add_commsdsl_headers(${target_name}): SCHEMA is required")
  endif()
  get_filename_component(_abs_schema "${ARG_SCHEMA}" ABSOLUTE BASE_DIR "${CMAKE_CURRENT_SOURCE_DIR}")
  if(NOT EXISTS "${_abs_schema}")
    message(FATAL_ERROR "muon_add_commsdsl_headers(${target_name}): schema not found: ${_abs_schema}")
  endif()

  _muon_resolve_commsdsl_pregen(_pregen_dir)
  if(_pregen_dir)
    set(_meta_file "${_pregen_dir}/commsdsl_meta.txt")
    set(_pregen_inc "${_pregen_dir}/include")
    if(NOT EXISTS "${_meta_file}" OR NOT IS_DIRECTORY "${_pregen_inc}")
      message(FATAL_ERROR
        "MuonCommsDslCodegen: invalid MUON_COMMSDSL_PREGENERATED_DIR '${_pregen_dir}' "
        "(expected commsdsl_meta.txt and include/)")
    endif()

    file(SHA256 "${_abs_schema}" _actual_sha256)
    file(STRINGS "${_meta_file}" _meta_lines ENCODING UTF-8)
    set(_expected_sha256 "")
    set(_commsdsl_ver "")
    foreach(_line IN LISTS _meta_lines)
      if(_line MATCHES "^SCHEMA_SHA256=([0-9a-fA-F]+)$")
        set(_expected_sha256 "${CMAKE_MATCH_1}")
      elseif(_line MATCHES "^COMMSDSL2COMMS_VERSION=(.+)$")
        set(_commsdsl_ver "${CMAKE_MATCH_1}")
      endif()
    endforeach()

    if(NOT _expected_sha256)
      message(FATAL_ERROR "MuonCommsDslCodegen: SCHEMA_SHA256 missing in ${_meta_file}")
    endif()
    if(NOT _actual_sha256 STREQUAL _expected_sha256)
      message(FATAL_ERROR
        "MuonCommsDslCodegen: pre-generated CommsDSL headers are STALE for ${_abs_schema}!\n"
        "  schema SHA-256 : ${_actual_sha256}\n"
        "  meta SHA-256   : ${_expected_sha256}\n"
        "Re-run contracts/scripts/pregen_host_codegen.sh on the dev host.")
    endif()

    message(STATUS
      "MuonCommsDslCodegen: using pre-generated headers (${_pregen_inc}, commsdsl2comms ${_commsdsl_ver}, SHA-256 verified)")
    target_include_directories(${target_name} SYSTEM PRIVATE "${_pregen_inc}")
    return()
  endif()

  if(NOT ARG_OUT_DIR)
    set(ARG_OUT_DIR "${CMAKE_CURRENT_BINARY_DIR}/generated/commsdsl")
  endif()
  find_program(MUON_COMMSDSL2COMMS_EXECUTABLE commsdsl2comms REQUIRED)
  set(_gen_inc "${ARG_OUT_DIR}/include")
  set(_stamp "${ARG_OUT_DIR}/.commsdsl.stamp")
  file(MAKE_DIRECTORY "${_gen_inc}")
  file(RELATIVE_PATH _rel_schema "${CMAKE_CURRENT_SOURCE_DIR}" "${_abs_schema}")

  add_custom_command(
    OUTPUT "${_stamp}"
    COMMAND "${CMAKE_COMMAND}" -E make_directory "${ARG_OUT_DIR}"
    COMMAND "${MUON_COMMSDSL2COMMS_EXECUTABLE}" --warn-as-err -o "${ARG_OUT_DIR}" "${_abs_schema}"
    COMMAND "${CMAKE_COMMAND}" -E touch "${_stamp}"
    DEPENDS "${_abs_schema}"
    COMMENT "Generating CommsDSL headers from ${_rel_schema}"
    VERBATIM
  )
  add_custom_target(${target_name}_commsdsl DEPENDS "${_stamp}")
  add_dependencies(${target_name} ${target_name}_commsdsl)
  target_include_directories(${target_name} SYSTEM PRIVATE "${_gen_inc}")
endfunction()
