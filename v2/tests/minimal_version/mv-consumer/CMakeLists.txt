cmake_minimum_required(VERSION 3.22)

project(mv-consumer LANGUAGES NONE)

# mv-project's generated dependencies.cmake imports FakeDep with the find module it installed,
# and checks its version.
find_package(mv-project REQUIRED)

if(NOT TARGET mv-project::mv)
    message(FATAL_ERROR "mv-project::mv target not found")
endif()

if(NOT TARGET FakeDep::FakeDep)
    message(FATAL_ERROR "FakeDep::FakeDep target not found")
endif()

install(CODE "message(STATUS \"Found target: mv-project::mv\")")
