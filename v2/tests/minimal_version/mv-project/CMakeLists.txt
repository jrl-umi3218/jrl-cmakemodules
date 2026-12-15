cmake_minimum_required(VERSION 3.22)

project(mv-project VERSION 1.0.0 LANGUAGES NONE)

find_package(jrl-cmakemodules 2.0.0 CONFIG REQUIRED)
jrl_configure_defaults()

set(CMAKE_MODULE_PATH "${CMAKE_CURRENT_SOURCE_DIR}/../cmake")

if(MV_FIND_REQUIRED)
    set(REQUIRED_ARG REQUIRED)
endif()

jrl_find_package(FakeDep ${REQUIRED_ARG} MINIMAL_VERSION 3 EXPECTED_TARGETS FakeDep::FakeDep)

# CHECK markers read by the tests.
message(STATUS "CHECK: FakeDep_FOUND=${FakeDep_FOUND}")

add_library(mv INTERFACE)
# An optional dependency is only linked when jrl_find_package accepted it.
if(FakeDep_FOUND)
    target_link_libraries(mv INTERFACE FakeDep::FakeDep)
endif()

jrl_add_export_component(NAME mv TARGETS mv)
jrl_export_package()

install(CODE "message(STATUS \"CHECK: installed\")")
