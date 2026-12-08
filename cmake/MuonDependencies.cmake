# Centralized third-party resolution for Muon Platform v3 (ADR-019).
# Supports workspace superbuilds, independent sibling builds, Buildroot/system packages,
# and offline/online standalone SDK releases via MUON_VENDOR_DIR without duplicate vendor copies.
if(COMMAND muon_provide_tbb)
  return()
endif()

set(MUON_DEPS_MODE "SYSTEM_FIRST" CACHE STRING "Dependency discovery policy: SYSTEM_FIRST | BUILDROOT | FETCH")

# Locate canonical vendor cache: explicit -DMUON_VENDOR_DIR -> platform/third_party -> repo-local third_party
if(NOT DEFINED MUON_VENDOR_DIR OR NOT EXISTS "${MUON_VENDOR_DIR}")
  get_filename_component(_muon_plat_dir "${CMAKE_CURRENT_LIST_DIR}/.." REALPATH)
  if(EXISTS "${_muon_plat_dir}/third_party")
    set(MUON_VENDOR_DIR "${_muon_plat_dir}/third_party" CACHE PATH "Canonical Muon third-party cache" FORCE)
  elseif(DEFINED ENV{MUON_VENDOR_DIR} AND EXISTS "$ENV{MUON_VENDOR_DIR}")
    set(MUON_VENDOR_DIR "$ENV{MUON_VENDOR_DIR}" CACHE PATH "Canonical Muon third-party cache" FORCE)
  elseif(EXISTS "${CMAKE_SOURCE_DIR}/third_party")
    set(MUON_VENDOR_DIR "${CMAKE_SOURCE_DIR}/third_party" CACHE PATH "Canonical Muon third-party cache" FORCE)
  elseif(EXISTS "${CMAKE_SOURCE_DIR}/../platform/third_party")
    get_filename_component(_ws_tp "${CMAKE_SOURCE_DIR}/../platform/third_party" REALPATH)
    set(MUON_VENDOR_DIR "${_ws_tp}" CACHE PATH "Canonical Muon third-party cache" FORCE)
  endif()
endif()

function(_muon_find_header_dir out_var pkg_subdir header_rel)
  if(DEFINED MUON_VENDOR_DIR AND EXISTS "${MUON_VENDOR_DIR}/${pkg_subdir}/${header_rel}")
    set(${out_var} "${MUON_VENDOR_DIR}/${pkg_subdir}" PARENT_SCOPE)
  elseif(EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/third_party/${pkg_subdir}/${header_rel}")
    set(${out_var} "${CMAKE_CURRENT_SOURCE_DIR}/third_party/${pkg_subdir}" PARENT_SCOPE)
  else()
    message(FATAL_ERROR "MuonDependencies: Missing vendor directory for '${pkg_subdir}' (${header_rel}). Set -DMUON_VENDOR_DIR=/path/to/platform/third_party.")
  endif()
endfunction()

# ---- System / Buildroot Compiled Libraries ----

function(muon_provide_threads)
  find_package(Threads REQUIRED)
endfunction()

function(muon_provide_tbb)
  if(TARGET TBB::tbb)
    return()
  endif()
  find_package(TBB CONFIG QUIET)
  if(TARGET TBB::tbb)
    return()
  endif()
  find_path(_tbb_inc NAMES oneapi/tbb/flow_graph.h tbb/flow_graph.h)
  find_library(_tbb_lib NAMES tbb tbb12)
  if(_tbb_inc AND _tbb_lib)
    add_library(TBB::tbb UNKNOWN IMPORTED)
    set_target_properties(TBB::tbb PROPERTIES
      IMPORTED_LOCATION "${_tbb_lib}"
      INTERFACE_INCLUDE_DIRECTORIES "${_tbb_inc}"
    )
    find_package(Threads REQUIRED)
    set_property(TARGET TBB::tbb APPEND PROPERTY INTERFACE_LINK_LIBRARIES Threads::Threads)
    return()
  endif()
  message(FATAL_ERROR "MuonDependencies: Intel oneTBB (>=2021.11) not found (install libtbb-dev / Buildroot BR2_PACKAGE_TBB).")
endfunction()

function(muon_provide_protobuf)
  if(TARGET protobuf::libprotobuf)
    return()
  endif()
  find_package(Protobuf CONFIG QUIET)
  if(NOT TARGET protobuf::libprotobuf)
    find_package(Protobuf REQUIRED)
    if(NOT TARGET protobuf::libprotobuf AND TARGET Protobuf::Protobuf)
      add_library(protobuf::libprotobuf ALIAS Protobuf::Protobuf)
    endif()
  endif()
endfunction()

function(muon_provide_zmq)
  if(TARGET Muon::Zmq)
    return()
  endif()
  find_package(ZeroMQ CONFIG QUIET)
  find_package(cppzmq CONFIG QUIET)
  if(TARGET cppzmq AND (TARGET libzmq OR NOT TARGET libzmq-static))
    add_library(muon_dep_zmq INTERFACE)
    add_library(Muon::Zmq ALIAS muon_dep_zmq)
    target_link_libraries(muon_dep_zmq INTERFACE cppzmq)
    return()
  elseif(TARGET cppzmq-static AND TARGET libzmq-static)
    add_library(muon_dep_zmq INTERFACE)
    add_library(Muon::Zmq ALIAS muon_dep_zmq)
    target_link_libraries(muon_dep_zmq INTERFACE cppzmq-static)
    return()
  endif()
  find_path(_cppzmq_inc NAMES zmq.hpp)
  if(NOT _cppzmq_inc)
    message(FATAL_ERROR "MuonDependencies: cppzmq header zmq.hpp not found.")
  endif()
  add_library(muon_dep_zmq INTERFACE)
  add_library(Muon::Zmq ALIAS muon_dep_zmq)
  target_include_directories(muon_dep_zmq SYSTEM INTERFACE "${_cppzmq_inc}")
  if(TARGET libzmq)
    target_link_libraries(muon_dep_zmq INTERFACE libzmq)
  elseif(TARGET libzmq-static)
    target_link_libraries(muon_dep_zmq INTERFACE libzmq-static)
  else()
    find_package(PkgConfig REQUIRED)
    pkg_check_modules(MUON_ZMQ REQUIRED IMPORTED_TARGET libzmq)
    target_link_libraries(muon_dep_zmq INTERFACE PkgConfig::MUON_ZMQ)
  endif()
endfunction()

function(muon_provide_sqlite3)
  if(NOT TARGET SQLite3::SQLite3 AND NOT TARGET SQLite::SQLite3)
    find_package(SQLite3 REQUIRED)
  endif()
  if(TARGET SQLite::SQLite3 AND NOT TARGET SQLite3::SQLite3)
    add_library(SQLite3::SQLite3 ALIAS SQLite::SQLite3)
  endif()
  if(TARGET SQLite3::SQLite3 AND NOT TARGET SQLite::SQLite3)
    add_library(SQLite::SQLite3 ALIAS SQLite3::SQLite3)
  endif()
endfunction()

function(muon_provide_zstd)
  if(TARGET Muon::Zstd)
    return()
  endif()
  find_package(zstd CONFIG QUIET)
  if(TARGET zstd::libzstd_shared)
    add_library(Muon::Zstd ALIAS zstd::libzstd_shared)
    return()
  elseif(TARGET zstd::libzstd_static)
    add_library(Muon::Zstd ALIAS zstd::libzstd_static)
    return()
  endif()
  find_package(PkgConfig REQUIRED)
  pkg_check_modules(MUON_ZSTD REQUIRED IMPORTED_TARGET libzstd)
  add_library(muon_dep_zstd INTERFACE)
  add_library(Muon::Zstd ALIAS muon_dep_zstd)
  target_link_libraries(muon_dep_zstd INTERFACE PkgConfig::MUON_ZSTD)
endfunction()

function(muon_provide_libusb)
  if(NOT TARGET PkgConfig::LIBUSB)
    find_package(PkgConfig REQUIRED)
    pkg_check_modules(LIBUSB REQUIRED IMPORTED_TARGET libusb-1.0)
  endif()
endfunction()

function(muon_provide_libmodbus)
  if(NOT TARGET PkgConfig::MODBUS)
    find_package(PkgConfig REQUIRED)
    pkg_check_modules(MODBUS REQUIRED IMPORTED_TARGET libmodbus)
  endif()
endfunction()

function(muon_provide_nlohmann_json)
  if(NOT TARGET nlohmann_json::nlohmann_json)
    find_package(nlohmann_json REQUIRED)
  endif()
endfunction()

function(muon_provide_catch2)
  if(NOT TARGET Catch2::Catch2WithMain)
    find_package(Catch2 3 QUIET)
  endif()
endfunction()

# ---- Single-Copy Vendor Providers (Headers / Static) ----

function(muon_provide_asio)
  if(TARGET Muon::Asio)
    return()
  endif()
  _muon_find_header_dir(_dir "asio" "include/asio.hpp")
  find_package(Threads REQUIRED)
  add_library(muon_dep_asio STATIC "${_dir}/src/asio.cpp")
  add_library(Muon::Asio ALIAS muon_dep_asio)
  target_include_directories(muon_dep_asio SYSTEM PUBLIC
    "$<BUILD_INTERFACE:${_dir}/include>"
  )
  target_compile_definitions(muon_dep_asio PUBLIC
    ASIO_STANDALONE
    ASIO_SEPARATE_COMPILATION
    ASIO_NO_DEPRECATED
  )
  target_compile_features(muon_dep_asio PUBLIC cxx_std_17)
  target_link_libraries(muon_dep_asio PUBLIC Threads::Threads)
  set_target_properties(muon_dep_asio PROPERTIES POSITION_INDEPENDENT_CODE ON)
endfunction()

function(muon_provide_cli11)
  if(TARGET CLI11::CLI11)
    return()
  endif()
  find_package(CLI11 CONFIG QUIET)
  if(TARGET CLI11::CLI11)
    return()
  endif()
  _muon_find_header_dir(_dir "cli11" "include/CLI/CLI.hpp")
  add_library(muon_dep_cli11 INTERFACE)
  add_library(CLI11::CLI11 ALIAS muon_dep_cli11)
  target_include_directories(muon_dep_cli11 SYSTEM INTERFACE "$<BUILD_INTERFACE:${_dir}/include>")
endfunction()

function(muon_provide_comms)
  if(TARGET Muon::Comms)
    return()
  endif()
  _muon_find_header_dir(_dir "comms" "include/comms/comms.h")
  add_library(muon_dep_comms INTERFACE)
  add_library(Muon::Comms ALIAS muon_dep_comms)
  target_include_directories(muon_dep_comms SYSTEM INTERFACE "$<BUILD_INTERFACE:${_dir}/include>")
endfunction()

function(muon_provide_hfsm2)
  if(TARGET Muon::Hfsm2)
    return()
  endif()
  _muon_find_header_dir(_dir "hfsm2" "include/hfsm2/machine.hpp")
  add_library(muon_dep_hfsm2 INTERFACE)
  add_library(Muon::Hfsm2 ALIAS muon_dep_hfsm2)
  target_include_directories(muon_dep_hfsm2 SYSTEM INTERFACE "$<BUILD_INTERFACE:${_dir}/include>")
endfunction()

function(muon_provide_jsoncons)
  if(TARGET Muon::Jsoncons)
    return()
  endif()
  _muon_find_header_dir(_dir "jsoncons" "include/jsoncons/json.hpp")
  add_library(muon_dep_jsoncons INTERFACE)
  add_library(Muon::Jsoncons ALIAS muon_dep_jsoncons)
  target_include_directories(muon_dep_jsoncons SYSTEM INTERFACE "$<BUILD_INTERFACE:${_dir}/include>")
endfunction()

function(muon_provide_mcap)
  if(TARGET Muon::Mcap)
    return()
  endif()
  muon_provide_zstd()
  _muon_find_header_dir(_dir "mcap" "include/mcap/mcap.hpp")
  add_library(muon_dep_mcap INTERFACE)
  add_library(Muon::Mcap ALIAS muon_dep_mcap)
  target_include_directories(muon_dep_mcap SYSTEM INTERFACE "$<BUILD_INTERFACE:${_dir}/include>")
  target_link_libraries(muon_dep_mcap INTERFACE Muon::Zstd)
endfunction()

function(muon_provide_rapidcsv)
  if(TARGET Muon::Rapidcsv)
    return()
  endif()
  _muon_find_header_dir(_dir "rapidcsv" "rapidcsv.h")
  add_library(muon_dep_rapidcsv INTERFACE)
  add_library(Muon::Rapidcsv ALIAS muon_dep_rapidcsv)
  target_include_directories(muon_dep_rapidcsv SYSTEM INTERFACE "$<BUILD_INTERFACE:${_dir}>")
endfunction()

function(muon_provide_readerwriterqueue)
  if(TARGET Muon::ReaderWriterQueue)
    return()
  endif()
  _muon_find_header_dir(_dir "readerwriterqueue" "readerwriterqueue.h")
  add_library(muon_dep_rwq INTERFACE)
  add_library(Muon::ReaderWriterQueue ALIAS muon_dep_rwq)
  target_include_directories(muon_dep_rwq SYSTEM INTERFACE "$<BUILD_INTERFACE:${_dir}>")
endfunction()

function(muon_provide_sqlitecpp)
  if(TARGET SQLiteCpp)
    return()
  endif()
  muon_provide_sqlite3()
  _muon_find_header_dir(_dir "sqlitecpp" "include/SQLiteCpp/SQLiteCpp.h")
  add_library(SQLiteCpp STATIC
    "${_dir}/src/Backup.cpp"
    "${_dir}/src/Column.cpp"
    "${_dir}/src/Database.cpp"
    "${_dir}/src/Exception.cpp"
    "${_dir}/src/Savepoint.cpp"
    "${_dir}/src/Statement.cpp"
    "${_dir}/src/Transaction.cpp"
  )
  add_library(Muon::SQLiteCpp ALIAS SQLiteCpp)
  target_include_directories(SQLiteCpp SYSTEM PUBLIC "$<BUILD_INTERFACE:${_dir}/include>")
  target_link_libraries(SQLiteCpp PUBLIC SQLite3::SQLite3)
  target_compile_features(SQLiteCpp PUBLIC cxx_std_17)
  set_target_properties(SQLiteCpp PROPERTIES POSITION_INDEPENDENT_CODE ON)
endfunction()

function(muon_provide_tomlplusplus)
  if(TARGET Muon::TomlPlusPlus)
    return()
  endif()
  _muon_find_header_dir(_dir "tomlplusplus" "toml.hpp")
  add_library(muon_dep_tomlpp INTERFACE)
  add_library(Muon::TomlPlusPlus ALIAS muon_dep_tomlpp)
  target_include_directories(muon_dep_tomlpp SYSTEM INTERFACE "$<BUILD_INTERFACE:${_dir}>")
endfunction()

function(muon_provide_libhv)
  if(TARGET muon_hv_static)
    return()
  endif()
  _muon_find_header_dir(_dir "libhv" "CMakeLists.txt")
  set(BUILD_SHARED OFF CACHE BOOL "" FORCE)
  set(BUILD_STATIC ON CACHE BOOL "" FORCE)
  set(BUILD_EXAMPLES OFF CACHE BOOL "" FORCE)
  set(BUILD_UNITTEST OFF CACHE BOOL "" FORCE)
  set(WITH_OPENSSL OFF CACHE BOOL "" FORCE)
  set(WITH_GNUTLS OFF CACHE BOOL "" FORCE)
  set(WITH_MBEDTLS OFF CACHE BOOL "" FORCE)
  set(WITH_NGHTTP2 OFF CACHE BOOL "" FORCE)
  set(WITH_MQTT OFF CACHE BOOL "" FORCE)
  set(WITH_HTTP_CLIENT OFF CACHE BOOL "" FORCE)
  set(WITH_HTTP_SERVER ON CACHE BOOL "" FORCE)
  set(WITH_WEBSOCKET ON CACHE BOOL "" FORCE)
  add_subdirectory("${_dir}" "${CMAKE_BINARY_DIR}/_muon_deps/libhv" EXCLUDE_FROM_ALL)
  if(TARGET muon_hv_static)
    add_library(Muon::Libhv ALIAS muon_hv_static)
  endif()
endfunction()

function(muon_provide_eigen3)
  if(TARGET Muon::Eigen3)
    return()
  endif()
  if(MUON_DEP_MODE STREQUAL "SYSTEM_FIRST")
    find_package(Eigen3 3.3 QUIET NO_MODULE)
    if(TARGET Eigen3::Eigen)
      add_library(Muon::Eigen3 ALIAS Eigen3::Eigen)
      return()
    endif()
  endif()
  _muon_find_header_dir(_dir "eigen3" "Eigen/Dense")
  add_library(muon_dep_eigen3 INTERFACE)
  add_library(Muon::Eigen3 ALIAS muon_dep_eigen3)
  target_include_directories(muon_dep_eigen3 SYSTEM INTERFACE "${_dir}")
  target_compile_definitions(muon_dep_eigen3 INTERFACE EIGEN_NO_DEBUG)
endfunction()

function(muon_provide_hdr_histogram)
  if(TARGET Muon::HdrHistogram)
    return()
  endif()
  if(NOT CMAKE_C_COMPILER_LOADED)
    enable_language(C)
  endif()
  muon_provide_threads()
  _muon_find_header_dir(_dir "hdr_histogram" "include/hdr/hdr_histogram.h")
  add_library(muon_dep_hdr_histogram STATIC
    "${_dir}/src/hdr_histogram.c"
    "${_dir}/src/hdr_encoding.c"
    "${_dir}/src/hdr_histogram_log_no_op.c"
    "${_dir}/src/hdr_interval_recorder.c"
    "${_dir}/src/hdr_thread.c"
    "${_dir}/src/hdr_time.c"
    "${_dir}/src/hdr_writer_reader_phaser.c"
  )
  add_library(Muon::HdrHistogram ALIAS muon_dep_hdr_histogram)
  set_target_properties(muon_dep_hdr_histogram PROPERTIES
    C_STANDARD 11
    C_STANDARD_REQUIRED ON
    POSITION_INDEPENDENT_CODE ON
  )
  target_include_directories(muon_dep_hdr_histogram
    SYSTEM PUBLIC "${_dir}/include"
    PRIVATE "${_dir}/src"
  )
  if(CMAKE_C_COMPILER_ID MATCHES "GNU|Clang")
    target_compile_options(muon_dep_hdr_histogram PRIVATE -Wno-sign-compare -Wno-unused-parameter)
  endif()
  target_link_libraries(muon_dep_hdr_histogram PUBLIC
    Threads::Threads
    $<$<PLATFORM_ID:Linux>:m>
  )
endfunction()

function(muon_provide_tdigest)
  if(TARGET Muon::TDigest)
    return()
  endif()
  _muon_find_header_dir(_dir "tdigest" "include/tdigest.hpp")
  add_library(muon_dep_tdigest INTERFACE)
  add_library(Muon::TDigest ALIAS muon_dep_tdigest)
  target_include_directories(muon_dep_tdigest SYSTEM INTERFACE "${_dir}/include")
endfunction()

function(muon_provide_nanoarrow)
  if(TARGET Muon::Nanoarrow)
    return()
  endif()
  if(NOT CMAKE_C_COMPILER_LOADED)
    enable_language(C)
  endif()
  _muon_find_header_dir(_dir "nanoarrow" "include/nanoarrow/nanoarrow.hpp")
  add_library(muon_dep_nanoarrow STATIC
    "${_dir}/src/nanoarrow.c"
    "${_dir}/src/nanoarrow_ipc.c"
    "${_dir}/src/flatcc.c"
  )
  add_library(Muon::Nanoarrow ALIAS muon_dep_nanoarrow)
  set_target_properties(muon_dep_nanoarrow PROPERTIES
    C_STANDARD 11
    C_STANDARD_REQUIRED ON
    POSITION_INDEPENDENT_CODE ON
  )
  target_include_directories(muon_dep_nanoarrow
    SYSTEM PUBLIC "${_dir}/include"
  )
  if(CMAKE_C_COMPILER_ID MATCHES "GNU|Clang")
    target_compile_options(muon_dep_nanoarrow PRIVATE
      -Wno-unused-function
      -Wno-sign-compare
      -Wno-unused-parameter
    )
  endif()
endfunction()

function(muon_provide_quill)
  if(TARGET Muon::Quill)
    return()
  endif()
  muon_provide_threads()
  _muon_find_header_dir(_dir "quill" "include/quill/Backend.h")
  add_library(muon_dep_quill INTERFACE)
  add_library(Muon::Quill ALIAS muon_dep_quill)
  target_include_directories(muon_dep_quill SYSTEM INTERFACE "${_dir}/include")
  target_link_libraries(muon_dep_quill INTERFACE Threads::Threads)
endfunction()
