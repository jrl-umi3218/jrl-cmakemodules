cmake_minimum_required(VERSION 3.22)

project(mv-project VERSION 1.0.0 LANGUAGES NONE)

find_package(jrl-cmakemodules 2.0.0 CONFIG REQUIRED)
jrl_configure_defaults()

set(CMAKE_MODULE_PATH "${CMAKE_CURRENT_SOURCE_DIR}/../cmake")

# FakeDep reports FAKE_DEP_VERSION (3.5.0 unless the test says otherwise)
jrl_find_package(FakeDep REQUIRED MINIMAL_VERSION 3 EXPECTED_TARGETS FakeDep::FakeDep)

add_library(mv INTERFACE)
target_link_libraries(mv INTERFACE FakeDep::FakeDep)

jrl_add_export_component(NAME mv TARGETS mv)
jrl_export_package()
