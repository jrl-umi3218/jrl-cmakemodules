cmake_minimum_required(VERSION 3.22)
project(minimal_vesion LANGUAGES NONE)

include(${CMAKE_CURRENT_SOURCE_DIR}/../add_cmake_test.cmake)

enable_testing()

add_cmake_test(NAME jrl-cmakemodules SOURCE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../../..")

# 1. The dependency reports a new enough version: jrl_find_package accepts it.
add_cmake_test(
    NAME mv-project-new
    SOURCE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/mv-project"
    DEPENDS jrl-cmakemodules
    EXTRA_OPTIONS "-DFAKE_DEP_VERSION=3.5.0"
)

# 2. The dependency is older than MINIMAL_VERSION: jrl_find_package refuses it.
add_cmake_test(
    NAME mv-project-old
    SOURCE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/mv-project"
    DEPENDS jrl-cmakemodules
    EXTRA_OPTIONS "-DFAKE_DEP_VERSION=2.9.0"
    PASS_REGULAR_EXPRESSION "does not satisfy MINIMAL_VERSION"
)

# 3. A consumer built against a new enough dependency imports the package.
add_cmake_test(
    NAME mv-consumer-new
    SOURCE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/mv-consumer"
    DEPENDS mv-project-new
    EXTRA_OPTIONS "-DFAKE_DEP_VERSION=3.5.0"
)

# 4. A consumer with an older dependency is stopped by the guard exported in
# mv-project's dependencies.cmake, even though mv-project itself was built against 3.5.0.
add_cmake_test(
    NAME mv-consumer-old
    SOURCE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/mv-consumer"
    DEPENDS mv-project-new
    EXTRA_OPTIONS "-DFAKE_DEP_VERSION=2.9.0"
    PASS_REGULAR_EXPRESSION "does not satisfy MINIMAL_VERSION"
)

# 5. A request without a version is refused, not read as "no version requested".
add_cmake_test(
    NAME mv-empty-minimal
    DEPENDS jrl-cmakemodules
    PASS_REGULAR_EXPRESSION "Missing values for keyword\\(s\\): MINIMAL_VERSION"
)

# 6. A package found without reporting a version cannot satisfy the request either: the
# requirement would silently disappear.
add_cmake_test(
    NAME mv-project-nover
    SOURCE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/mv-project"
    DEPENDS jrl-cmakemodules
    EXTRA_OPTIONS "-DFAKE_DEP_NO_VERSION=ON"
    PASS_REGULAR_EXPRESSION "does not report its version"
)
