cmake_minimum_required(VERSION 3.22)

project(mv-consumer LANGUAGES NONE)

# mv-project's generated dependencies.cmake imports FakeDep with the find module it installed,
# and checks its version.
if(MV_FIND_REQUIRED)
    set(REQUIRED_ARG REQUIRED)
endif()
find_package(mv-project ${REQUIRED_ARG})

# CHECK markers read by the tests.
message(STATUS "CHECK: mv-project_FOUND=${mv-project_FOUND}")
message(STATUS "CHECK: FakeDep_FOUND=${FakeDep_FOUND}")

if(mv-project_FOUND)
    if(NOT TARGET mv-project::mv)
        message(FATAL_ERROR "mv-project::mv target not found")
    endif()
    if(NOT TARGET FakeDep::FakeDep)
        message(FATAL_ERROR "FakeDep::FakeDep target not found")
    endif()
endif()

install(CODE "message(STATUS \"CHECK: installed\")")
