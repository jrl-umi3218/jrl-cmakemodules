cmake_minimum_required(VERSION 3.22)

project(mv-empty-minimal LANGUAGES NONE)

find_package(jrl-cmakemodules 2.0.0 CONFIG REQUIRED)
jrl_configure_defaults()

set(CMAKE_MODULE_PATH "${CMAKE_CURRENT_SOURCE_DIR}/../cmake")

# An empty MINIMAL_VERSION is a mistake, not "no version requested": cmake_parse_arguments
# reports it as a missing value for the keyword instead of dropping the requirement.
jrl_find_package(FakeDep REQUIRED MINIMAL_VERSION "")
