# Fake dependency.
#
# It reports the version the test asks for with the FAKE_DEP_VERSION variable.
set(FakeDep_FOUND TRUE)

if(NOT DEFINED FAKE_DEP_VERSION)
    set(FAKE_DEP_VERSION 3.5.0)
endif()
# FAKE_DEP_NO_VERSION simulates a package found without reporting any version.
if(NOT FAKE_DEP_NO_VERSION)
    set(FakeDep_VERSION "${FAKE_DEP_VERSION}")
endif()

if(NOT TARGET FakeDep::FakeDep)
    add_library(FakeDep::FakeDep INTERFACE IMPORTED)
endif()
