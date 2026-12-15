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
    EXTRA_OPTIONS "-DFAKE_DEP_VERSION=3.5.0" "-DMV_FIND_REQUIRED=ON"
)

# 2. Required dependency older than MINIMAL_VERSION: fatal error.
add_cmake_test(
    NAME mv-project-old
    SOURCE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/mv-project"
    DEPENDS jrl-cmakemodules
    EXTRA_OPTIONS "-DFAKE_DEP_VERSION=2.9.0" "-DMV_FIND_REQUIRED=ON"
    PASS_REGULAR_EXPRESSION "CMake Error at .*does not satisfy MINIMAL_VERSION"
)

# 3. A consumer built against a new enough dependency imports the package.
add_cmake_test(
    NAME mv-consumer-new
    SOURCE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/mv-consumer"
    DEPENDS mv-project-new
    EXTRA_OPTIONS "-DFAKE_DEP_VERSION=3.5.0" "-DMV_FIND_REQUIRED=ON"
)

# 4. A consumer with an older dependency and REQUIRED is stopped by the guard exported in
# mv-project's dependencies.cmake, even though mv-project itself was built against 3.5.0.
add_cmake_test(
    NAME mv-consumer-old
    SOURCE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/mv-consumer"
    DEPENDS mv-project-new
    EXTRA_OPTIONS "-DFAKE_DEP_VERSION=2.9.0" "-DMV_FIND_REQUIRED=ON"
    PASS_REGULAR_EXPRESSION "does not satisfy MINIMAL_VERSION"
)

# 4bis. Same consumer without REQUIRED: warning, mv-project_FOUND and FakeDep_FOUND set to
# FALSE, and the configure/install still completes.
add_cmake_test(
    NAME mv-consumer-old-optional
    SOURCE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/mv-consumer"
    DEPENDS mv-project-new
    EXTRA_OPTIONS "-DFAKE_DEP_VERSION=2.9.0"
    PASS_REGULAR_EXPRESSION
        "CMake Warning at .*does not satisfy MINIMAL_VERSION.*CHECK: mv-project_FOUND=0.*CHECK: FakeDep_FOUND=FALSE.*CHECK: installed"
)

# 5. A request without a version is refused, not read as "no version requested".
add_cmake_test(
    NAME mv-empty-minimal
    DEPENDS jrl-cmakemodules
    PASS_REGULAR_EXPRESSION "Missing values for keyword\\(s\\): MINIMAL_VERSION"
)

# 6. A package found without reporting a version cannot satisfy the request either
add_cmake_test(
    NAME mv-project-nover
    SOURCE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/mv-project"
    DEPENDS jrl-cmakemodules
    EXTRA_OPTIONS "-DFAKE_DEP_NO_VERSION=ON" "-DMV_FIND_REQUIRED=ON"
    PASS_REGULAR_EXPRESSION "CMake Error at .*does not report its version"
)

# 7. Optional dependency, new enough: accepted, exactly like the required one.
add_cmake_test(
    NAME mv-project-optional-new
    SOURCE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/mv-project"
    DEPENDS jrl-cmakemodules
    EXTRA_OPTIONS "-DFAKE_DEP_VERSION=3.5.0" "-DMV_FIND_REQUIRED=OFF"
)

# 8. Optional dependency older than MINIMAL_VERSION: warning, FakeDep_FOUND set to FALSE, and
# the project still goes all the way to the installation.
add_cmake_test(
    NAME mv-project-optional-old
    SOURCE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/mv-project"
    DEPENDS jrl-cmakemodules
    EXTRA_OPTIONS "-DFAKE_DEP_VERSION=2.9.0" "-DMV_FIND_REQUIRED=OFF"
    PASS_REGULAR_EXPRESSION
        "CMake Warning at .*does not satisfy MINIMAL_VERSION.*CHECK: FakeDep_FOUND=FALSE.*CHECK: installed"
)

# 9. Same for a package that does not report its version: warning, FakeDep_FOUND set to FALSE, and
# the project still goes all the way to the installation.
add_cmake_test(
    NAME mv-project-optional-nover
    SOURCE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/mv-project"
    DEPENDS jrl-cmakemodules
    EXTRA_OPTIONS "-DFAKE_DEP_NO_VERSION=ON" "-DMV_FIND_REQUIRED=OFF"
    PASS_REGULAR_EXPRESSION
        "CMake Warning at .*does not report its version.*CHECK: FakeDep_FOUND=FALSE.*CHECK: installed"
)
