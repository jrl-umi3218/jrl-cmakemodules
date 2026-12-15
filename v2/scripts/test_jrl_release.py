#!/usr/bin/env uv run --no-project
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "pytest>=8.4.2",
#     "pytest-cov>=5.0.0",
#     "pytest-mock>=3.12.0",
#     # The following dependencies must be kept in sync with jrl_release.py
#     "tomlkit",
#     "ruamel.yaml",
#     "rich",
#     "packaging",
#     "cmake-parser",
# ]
# ///

"""
Comprehensive unit tests for jrl_release.py.

Run with:
    uv run test_jrl_release.py               # Run all tests
    uv run test_jrl_release.py -v            # Verbose output
    uv run test_jrl_release.py -k test_xml   # Run specific tests
"""

import argparse
import json
import re
import subprocess
import sys
from datetime import date
from io import StringIO
from pathlib import Path
from unittest.mock import Mock

import pytest
from rich.console import Console

# Import the module under test
sys.path.insert(0, str(Path(__file__).parent))
import jrl_release as release

# ============================================================================
# FIXTURES
# ============================================================================


@pytest.fixture
def sample_package_xml(tmp_path):
    """Create a sample package.xml file."""
    content = """<?xml version="1.0"?>
<package format="2">
  <name>test_package</name>
  <version>1.0.0</version>
  <description>Test package</description>
</package>"""
    file_path = tmp_path / "package.xml"
    file_path.write_text(content, encoding="utf-8")
    return file_path


@pytest.fixture
def sample_pyproject_toml(tmp_path):
    """Create a sample pyproject.toml file."""
    content = """[project]
name = "test-project"
version = "1.0.0"
description = "Test project"
"""
    file_path = tmp_path / "pyproject.toml"
    file_path.write_text(content, encoding="utf-8")
    return file_path


@pytest.fixture
def sample_poetry_pyproject_toml(tmp_path):
    """Create a sample pyproject.toml file with Poetry format."""
    content = """[tool.poetry]
name = "test-project"
version = "2.5.10"
description = "Test project with Poetry"
"""
    file_path = tmp_path / "pyproject.toml"
    file_path.write_text(content, encoding="utf-8")
    return file_path


@pytest.fixture
def sample_pixi_toml(tmp_path):
    """Create a sample pixi.toml file."""
    content = """[workspace]
version = "1.0.0"
name = "test-workspace"
"""
    file_path = tmp_path / "pixi.toml"
    file_path.write_text(content, encoding="utf-8")
    return file_path


@pytest.fixture
def sample_conanfile_py(tmp_path):
    """Create a sample conanfile.py file."""
    content = """class Pkg:
    name = "test-pkg"
    version = "1.2.3"
    # other content
"""
    file_path = tmp_path / "conanfile.py"
    file_path.write_text(content, encoding="utf-8")
    return file_path


@pytest.fixture
def sample_citation_cff(tmp_path):
    """Create a sample CITATION.cff file."""
    content = """cff-version: 1.2.0
title: "Test Project"
version: 1.0.0
date-released: "2024-01-01"
"""
    file_path = tmp_path / "CITATION.cff"
    file_path.write_text(content, encoding="utf-8")
    return file_path


@pytest.fixture
def sample_cmake_lists(tmp_path):
    """Create a sample CMakeLists.txt file."""
    content = """cmake_minimum_required(VERSION 3.10)
project(TestProject VERSION 1.0.0 DESCRIPTION "A test project")

add_library(testlib src/test.cpp)
"""
    file_path = tmp_path / "CMakeLists.txt"
    file_path.write_text(content, encoding="utf-8")
    return file_path


@pytest.fixture
def sample_changelog(tmp_path):
    """Create a sample CHANGELOG.md file."""
    content = """# Changelog

All notable changes to this project will be documented in this file.

## [Unreleased]

### Added
- New feature coming soon

## [1.0.0] - 2024-01-15

### Fixed
- Added links in changelog

## [0.1.0] - 2024-01-14

### Added
- Initial release

[Unreleased]: https://github.com/example/project/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/example/project/compare/v0.1.0...v1.0.0
[0.1.0]: https://github.com/example/project/releases/tag/v0.1.0
"""
    file_path = tmp_path / "CHANGELOG.md"
    file_path.write_text(content, encoding="utf-8")
    return file_path


@pytest.fixture
def malformed_xml(tmp_path):
    """Create a malformed XML file."""
    content = """<?xml version="1.0"?>
<package>
  <name>broken</name>
  <!-- Missing version tag -->
</package>"""
    file_path = tmp_path / "broken.xml"
    file_path.write_text(content, encoding="utf-8")
    return file_path


@pytest.fixture
def malformed_toml(tmp_path):
    """Create a malformed TOML file."""
    content = """[project
name = "broken"
# Missing closing bracket
"""
    file_path = tmp_path / "broken.toml"
    file_path.write_text(content, encoding="utf-8")
    return file_path


@pytest.fixture
def project_dir(
    tmp_path,
    sample_package_xml,
    sample_pyproject_toml,
    sample_pixi_toml,
    sample_citation_cff,
    sample_cmake_lists,
    sample_changelog,
):
    """Create a complete project directory with all version files."""
    # Files are already created in tmp_path by the fixtures
    return tmp_path


@pytest.fixture
def meta_package_dir(tmp_path):
    """Create a meta-package repository: root aggregator + nested ROS packages."""
    changelog_content = """# Changelog

## [Unreleased]

## [1.0.0] - 2024-01-15

### Added
- Initial release
"""
    (tmp_path / "CHANGELOG.md").write_text(changelog_content, encoding="utf-8")
    (tmp_path / "CMakeLists.txt").write_text(
        "cmake_minimum_required(VERSION 3.10)\n"
        "project(meta_pkg VERSION 1.0.0)\n"
        "add_subdirectory(pkg_a)\n"
        "add_subdirectory(pkg_b)\n",
        encoding="utf-8",
    )

    for package_name in ("pkg_a", "pkg_b"):
        package_dir = tmp_path / package_name
        package_dir.mkdir()
        (package_dir / "package.xml").write_text(
            f"""<?xml version="1.0"?>
<package format="2">
  <name>{package_name}</name>
  <version>1.0.0</version>
  <description>{package_name}</description>
</package>
""",
            encoding="utf-8",
        )
        (package_dir / "CMakeLists.txt").write_text(
            f"cmake_minimum_required(VERSION 3.10)\nproject({package_name} VERSION 1.0.0)\n",
            encoding="utf-8",
        )

    return tmp_path


@pytest.fixture
def nested_packages_only_dir(tmp_path):
    """Create a repository containing only nested ROS packages (no root files)."""
    for package_name in ("pkg_a", "pkg_b"):
        package_dir = tmp_path / package_name
        package_dir.mkdir()
        (package_dir / "package.xml").write_text(
            f"<package><name>{package_name}</name><version>1.0.0</version></package>",
            encoding="utf-8",
        )
        (package_dir / "CMakeLists.txt").write_text(
            f"project({package_name} VERSION 1.0.0)\n",
            encoding="utf-8",
        )

    return tmp_path


# ============================================================================
# TEST VersionExtractor Base Class
# ============================================================================


def test_version_extractor_properties(sample_package_xml):
    """Test VersionExtractor base properties."""
    extractor = release.XmlVersionExtractor(sample_package_xml)
    assert extractor.file_path == sample_package_xml
    assert extractor.name == "package.xml"
    assert extractor.path == str(sample_package_xml)


def test_version_extractor_file_exists(tmp_path):
    """Test check_file_exists method."""
    extractor = release.XmlVersionExtractor(tmp_path / "package.xml")
    assert not extractor.check_file_exists()

    # Create the file
    (tmp_path / "package.xml").write_text("<version>1.0.0</version>")
    assert extractor.check_file_exists()


# ============================================================================
# TEST XmlVersionExtractor
# ============================================================================


def test_xml_extractor_get_version(sample_package_xml):
    """Test XmlVersionExtractor can read version."""
    extractor = release.XmlVersionExtractor(sample_package_xml)
    assert extractor.get_version() == "1.0.0"


def test_xml_extractor_update_version(sample_package_xml):
    """Test XmlVersionExtractor can update version."""
    extractor = release.XmlVersionExtractor(sample_package_xml)
    extractor.update_version("2.3.4")

    # Verify the update
    assert extractor.get_version() == "2.3.4"

    # Verify structure is preserved
    content = sample_package_xml.read_text(encoding="utf-8")
    assert "<name>test_package</name>" in content
    assert "<version>2.3.4</version>" in content


def test_xml_extractor_missing_version_tag(malformed_xml):
    """Test XmlVersionExtractor raises VersionNotPresent for missing version tag."""
    extractor = release.XmlVersionExtractor(malformed_xml)
    with pytest.raises(release.VersionNotPresent, match="No <version> tag found"):
        extractor.get_version()


def test_xml_extractor_multiple_version_tags(tmp_path):
    """Test XmlVersionExtractor only updates first version tag."""
    content = """<?xml version="1.0"?>
<package>
  <version>1.0.0</version>
  <depends>
    <package version="0.5.0"/>
  </depends>
</package>"""
    file_path = tmp_path / "multi_version.xml"
    file_path.write_text(content, encoding="utf-8")

    extractor = release.XmlVersionExtractor(file_path)
    extractor.update_version("2.0.0")

    updated_content = file_path.read_text(encoding="utf-8")
    assert "<version>2.0.0</version>" in updated_content
    assert '<package version="0.5.0"/>' in updated_content  # Should remain unchanged


# ============================================================================
# TEST TomlVersionExtractor
# ============================================================================


def test_toml_extractor_get_version(sample_pyproject_toml):
    """Test TomlVersionExtractor can read version from pyproject.toml."""
    extractor = release.TomlVersionExtractor(
        sample_pyproject_toml, ["project", "version"]
    )
    assert extractor.get_version() == "1.0.0"


def test_toml_extractor_poetry_format(sample_poetry_pyproject_toml):
    """Test TomlVersionExtractor with Poetry format."""
    extractor = release.TomlVersionExtractor(
        sample_poetry_pyproject_toml, ["tool", "poetry", "version"]
    )
    assert extractor.get_version() == "2.5.10"


def test_toml_extractor_update_version(sample_pyproject_toml):
    """Test TomlVersionExtractor can update version."""
    extractor = release.TomlVersionExtractor(
        sample_pyproject_toml, ["project", "version"]
    )
    extractor.update_version("3.1.4")

    assert extractor.get_version() == "3.1.4"

    # Verify structure is preserved
    content = sample_pyproject_toml.read_text(encoding="utf-8")
    assert 'name = "test-project"' in content


def test_toml_extractor_pixi_format(sample_pixi_toml):
    """Test TomlVersionExtractor with pixi.toml format."""
    extractor = release.TomlVersionExtractor(sample_pixi_toml, ["workspace", "version"])
    assert extractor.get_version() == "1.0.0"

    extractor.update_version("1.2.3")
    assert extractor.get_version() == "1.2.3"


PIXI_BUILD_TOML = """[workspace]
name = "test-workspace"
version = "1.0.0"
preview = ["pixi-build"]

[package]
name = "test-package"
version = "1.0.0"

[package.build]
backend = { name = "pixi-build-cmake", version = "*" }
"""


def test_toml_extractor_pixi_build_package_version(tmp_path):
    """TomlVersionExtractor reads/updates [package].version in a pixi-build pixi.toml."""
    file_path = tmp_path / "pixi.toml"
    file_path.write_text(PIXI_BUILD_TOML, encoding="utf-8")

    extractor = release.TomlVersionExtractor(file_path, ["package", "version"])
    assert extractor.get_version() == "1.0.0"

    extractor.update_version("1.2.3")
    assert extractor.get_version() == "1.2.3"
    # [workspace] version is left to its own extractor.
    workspace = release.TomlVersionExtractor(file_path, ["workspace", "version"])
    assert workspace.get_version() == "1.0.0"


def test_toml_extractor_pixi_build_package_version_inherited(tmp_path):
    """[package] version = { workspace = true } is not a version of its own."""
    file_path = tmp_path / "pixi.toml"
    file_path.write_text(
        PIXI_BUILD_TOML.replace(
            'name = "test-package"\nversion = "1.0.0"',
            'name = "test-package"\nversion = { workspace = true }',
        ),
        encoding="utf-8",
    )

    extractor = release.TomlVersionExtractor(file_path, ["package", "version"])
    with pytest.raises(release.VersionDerived, match="workspace"):
        extractor.get_version()


def test_cli_update_version_pixi_build(tmp_path, mocker):
    """--update-version updates both [workspace] and [package] versions in pixi.toml."""
    (tmp_path / "pixi.toml").write_text(PIXI_BUILD_TOML, encoding="utf-8")
    mocker.patch(
        "sys.argv",
        ["jrl_release.py", "--root", str(tmp_path), "--update-version", "2.3.4"],
    )

    try:
        release.main()
    except SystemExit as e:
        assert e.code == 0

    content = (tmp_path / "pixi.toml").read_text(encoding="utf-8")
    assert content.count('version = "2.3.4"') == 2
    assert 'version = "*"' in content  # build backend constraint untouched


def test_cli_check_version_pixi_build_mismatch(tmp_path, mocker):
    """--check-version reports a mismatch between [workspace] and [package]."""
    (tmp_path / "pixi.toml").write_text(
        PIXI_BUILD_TOML.replace(
            'name = "test-package"\nversion = "1.0.0"',
            'name = "test-package"\nversion = "0.9.0"',
        ),
        encoding="utf-8",
    )
    mocker.patch(
        "sys.argv", ["jrl_release.py", "--root", str(tmp_path), "--check-version"]
    )

    with pytest.raises(SystemExit) as exc_info:
        release.main()

    assert exc_info.value.code == 1


CARGO_TOML = """[package]
name = "test-crate"
version = "1.0.0"
edition = "2021"

[dependencies]
serde = { version = "1.0", features = ["derive"] }
"""

CARGO_WORKSPACE_TOML = """[workspace]
members = ["crates/*"]
resolver = "2"

[workspace.package]
version = "1.0.0"
edition = "2021"

[workspace.dependencies]
serde = "1.0"
"""


def test_toml_extractor_cargo_package_version(tmp_path):
    """TomlVersionExtractor reads/updates [package].version in Cargo.toml."""
    file_path = tmp_path / "Cargo.toml"
    file_path.write_text(CARGO_TOML, encoding="utf-8")

    extractor = release.TomlVersionExtractor(file_path, ["package", "version"])
    assert extractor.get_version() == "1.0.0"

    extractor.update_version("1.2.3")
    assert extractor.get_version() == "1.2.3"
    content = file_path.read_text(encoding="utf-8")
    assert 'version = "1.0", features = ["derive"]' in content  # deps untouched


def test_toml_extractor_cargo_workspace_package_version(tmp_path):
    """TomlVersionExtractor reads/updates [workspace.package].version in Cargo.toml."""
    file_path = tmp_path / "Cargo.toml"
    file_path.write_text(CARGO_WORKSPACE_TOML, encoding="utf-8")

    extractor = release.TomlVersionExtractor(
        file_path, ["workspace", "package", "version"]
    )
    assert extractor.get_version() == "1.0.0"

    extractor.update_version("1.2.3")
    assert extractor.get_version() == "1.2.3"
    # No [package] table in a virtual manifest.
    package = release.TomlVersionExtractor(file_path, ["package", "version"])
    with pytest.raises(release.VersionNotPresent):
        package.get_version()


def test_toml_extractor_cargo_version_workspace_inherited(tmp_path):
    """Cargo `version.workspace = true` is not a version of its own."""
    file_path = tmp_path / "Cargo.toml"
    file_path.write_text(
        CARGO_TOML.replace('version = "1.0.0"', "version.workspace = true"),
        encoding="utf-8",
    )

    extractor = release.TomlVersionExtractor(file_path, ["package", "version"])
    with pytest.raises(release.VersionNotPresent):
        extractor.get_version()


def test_cli_update_version_cargo_workspace(tmp_path, mocker):
    """--update-version updates [workspace.package] and [package] in Cargo.toml."""
    (tmp_path / "Cargo.toml").write_text(
        CARGO_WORKSPACE_TOML + '\n[package]\nname = "root-crate"\nversion = "1.0.0"\n',
        encoding="utf-8",
    )
    mocker.patch(
        "sys.argv",
        ["jrl_release.py", "--root", str(tmp_path), "--update-version", "2.3.4"],
    )

    try:
        release.main()
    except SystemExit as e:
        assert e.code == 0

    content = (tmp_path / "Cargo.toml").read_text(encoding="utf-8")
    assert content.count('version = "2.3.4"') == 2
    assert 'serde = "1.0"' in content


def test_cli_check_version_cargo_mismatch(tmp_path, mocker):
    """--check-version reports a mismatch between Cargo.toml and another file."""
    (tmp_path / "Cargo.toml").write_text(CARGO_TOML, encoding="utf-8")
    (tmp_path / "CITATION.cff").write_text('version: "0.9.0"\n', encoding="utf-8")
    mocker.patch(
        "sys.argv", ["jrl_release.py", "--root", str(tmp_path), "--check-version"]
    )

    with pytest.raises(SystemExit) as exc_info:
        release.main()

    assert exc_info.value.code == 1


def test_update_lock_file_cargo(tmp_path, mocker):
    """Cargo.lock is regenerated via `cargo update --workspace`."""
    (tmp_path / "Cargo.lock").write_text("version = 4\n", encoding="utf-8")
    mock_run = mocker.patch("subprocess.run")
    mock_run.return_value.returncode = 0

    path = release.update_cargo_lock(tmp_path)

    assert path == str(tmp_path / "Cargo.lock")
    mock_run.assert_called_once_with(
        ["cargo", "update", "--workspace"], check=False, cwd=tmp_path, timeout=60
    )


def test_update_lock_file_missing_or_dry_run(tmp_path, mocker):
    """No lock file: None. Dry run: the lock path, but nothing is executed."""
    mock_run = mocker.patch("subprocess.run")

    assert release.update_cargo_lock(tmp_path) is None
    (tmp_path / "Cargo.lock").write_text("version = 4\n", encoding="utf-8")
    assert release.update_cargo_lock(tmp_path, dry_run=True) == str(
        tmp_path / "Cargo.lock"
    )
    mock_run.assert_not_called()


def test_update_lock_file_tool_not_found(tmp_path, mocker):
    """A missing tool raises RuntimeError with an install hint."""
    (tmp_path / "Cargo.lock").write_text("version = 4\n", encoding="utf-8")
    mocker.patch("subprocess.run", side_effect=FileNotFoundError)

    with pytest.raises(RuntimeError, match="https://rustup.rs"):
        release.update_lock_file(
            tmp_path, "Cargo.lock", ["cargo", "update"], "https://rustup.rs"
        )


def test_cli_update_version_cargo_lock_failure_restores(tmp_path, mocker):
    """A failed lock regeneration restores Cargo.toml and Cargo.lock."""
    (tmp_path / "Cargo.toml").write_text(CARGO_TOML, encoding="utf-8")
    (tmp_path / "Cargo.lock").write_text("version = 4\n", encoding="utf-8")
    mock_run = mocker.patch("subprocess.run")
    mock_run.return_value.returncode = 101
    mocker.patch(
        "sys.argv",
        ["jrl_release.py", "--root", str(tmp_path), "--update-version", "2.0.0"],
    )

    with pytest.raises(SystemExit) as exc_info:
        release.main()

    assert exc_info.value.code == 1
    assert (tmp_path / "Cargo.toml").read_text(encoding="utf-8") == CARGO_TOML
    assert (tmp_path / "Cargo.lock").read_text(encoding="utf-8") == "version = 4\n"


def test_cli_update_version_second_lock_failure_restores_first(tmp_path, mocker):
    """If cargo fails after pixi regenerated pixi.lock, both locks are restored."""
    (tmp_path / "Cargo.toml").write_text(CARGO_TOML, encoding="utf-8")
    (tmp_path / "pixi.lock").write_text("old pixi lock\n", encoding="utf-8")
    (tmp_path / "Cargo.lock").write_text("old cargo lock\n", encoding="utf-8")

    def fake_run(command, cwd=None, **kwargs):
        if command[0] not in ("pixi", "cargo"):  # e.g. git probes
            return subprocess.CompletedProcess(command, 1, stdout="", stderr="")
        lock = "pixi.lock" if command[0] == "pixi" else "Cargo.lock"
        (cwd / lock).write_text("regenerated\n", encoding="utf-8")
        return subprocess.CompletedProcess(command, 0 if command[0] == "pixi" else 101)

    mocker.patch("subprocess.run", side_effect=fake_run)
    mocker.patch(
        "sys.argv",
        ["jrl_release.py", "--root", str(tmp_path), "--update-version", "2.0.0"],
    )

    with pytest.raises(SystemExit) as exc_info:
        release.main()

    assert exc_info.value.code == 1
    assert (tmp_path / "pixi.lock").read_text(encoding="utf-8") == "old pixi lock\n"
    assert (tmp_path / "Cargo.lock").read_text(encoding="utf-8") == "old cargo lock\n"
    assert (tmp_path / "Cargo.toml").read_text(encoding="utf-8") == CARGO_TOML


RECIPE_YAML = """context:
  name: test-package
  version: "1.0.0"

package:
  name: ${{ name }}
  version: ${{ version }}

requirements:
  build:
    - ${{ compiler('cxx') }}
    - cmake
"""


def test_yaml_extractor_recipe_context_version(tmp_path):
    """context.version is updated, keeping the recipe's formatting."""
    file_path = tmp_path / "recipe.yaml"
    file_path.write_text(RECIPE_YAML, encoding="utf-8")

    extractor = release.YamlVersionExtractor(file_path, ["context", "version"])
    assert extractor.get_version() == "1.0.0"

    extractor.update_version("1.2.3")
    assert file_path.read_text(encoding="utf-8") == RECIPE_YAML.replace(
        '"1.0.0"', '"1.2.3"'
    )


def test_yaml_extractor_recipe_templated_package_version(tmp_path):
    """package.version: ${{ version }} is not a version of its own."""
    file_path = tmp_path / "recipe.yaml"
    file_path.write_text(RECIPE_YAML, encoding="utf-8")

    extractor = release.YamlVersionExtractor(file_path, ["package", "version"])
    with pytest.raises(release.VersionDerived, match="Templated"):
        extractor.get_version()


def test_find_recipe_search_order(tmp_path):
    """recipe.yaml by default, and next to the manifest wins over recipe/."""
    assert release.find_recipe(tmp_path) == tmp_path / "recipe.yaml"

    (tmp_path / "recipe").mkdir()
    (tmp_path / "recipe" / "recipe.yml").write_text(RECIPE_YAML, encoding="utf-8")
    assert release.find_recipe(tmp_path) == tmp_path / "recipe" / "recipe.yml"

    (tmp_path / "recipe.yaml").write_text(RECIPE_YAML, encoding="utf-8")
    assert release.find_recipe(tmp_path) == tmp_path / "recipe.yaml"


def test_cli_check_version_recipe_mismatch(tmp_path, mocker):
    """--check-version reports a mismatch between recipe.yaml and pixi.toml."""
    (tmp_path / "recipe.yaml").write_text(
        RECIPE_YAML.replace('"1.0.0"', '"0.9.0"'), encoding="utf-8"
    )
    (tmp_path / "pixi.toml").write_text(PIXI_BUILD_TOML, encoding="utf-8")
    mocker.patch(
        "sys.argv", ["jrl_release.py", "--root", str(tmp_path), "--check-version"]
    )

    with pytest.raises(SystemExit) as exc_info:
        release.main()

    assert exc_info.value.code == 1


def test_cli_check_version_derived_not_a_warning(tmp_path, mocker, capsys):
    """Templated / inherited versions show as Derived, not as warnings."""
    (tmp_path / "recipe.yaml").write_text(RECIPE_YAML, encoding="utf-8")
    (tmp_path / "pixi.toml").write_text(PIXI_BUILD_TOML, encoding="utf-8")
    # main() swaps the global console for one bound to the captured stderr.
    mocker.patch.object(release, "console", release.console)
    mocker.patch(
        "sys.argv",
        [
            "jrl_release.py",
            "--root",
            str(tmp_path),
            "--check-version",
            "--output-format",
            "json",
        ],
    )

    with pytest.raises(SystemExit) as exc_info:
        release.main()

    assert exc_info.value.code == 0
    files = {f["file"]: f for f in json.loads(capsys.readouterr().out)["files"]}
    assert files["recipe.yaml (package)"]["status"] == "Derived"
    assert files["recipe.yaml (package)"]["message"] == "Templated: ${{ version }}"


def test_cli_check_version_missing_section_not_reported(tmp_path, mocker, capsys):
    """A pixi.toml without [package] / a recipe without context: is not a warning."""
    (tmp_path / "pixi.toml").write_text(
        '[workspace]\nname = "x"\nversion = "1.0.0"\n', encoding="utf-8"
    )
    (tmp_path / "recipe.yaml").write_text(
        "package:\n  name: x\n  version: 1.0.0\n", encoding="utf-8"
    )
    mocker.patch.object(release, "console", release.console)
    mocker.patch(
        "sys.argv",
        [
            "jrl_release.py",
            "--root",
            str(tmp_path),
            "--check-version",
            "--output-format",
            "json",
        ],
    )

    with pytest.raises(SystemExit) as exc_info:
        release.main()

    assert exc_info.value.code == 0
    files = {f["file"]: f for f in json.loads(capsys.readouterr().out)["files"]}
    assert files["pixi.toml (workspace)"]["status"] == "Found"
    assert files["recipe.yaml (package)"]["status"] == "Found"
    assert "pixi.toml (package)" not in files
    assert "recipe.yaml (context)" not in files


def test_yaml_extractor_missing_version_in_present_section(tmp_path):
    """A section without its version key is still reported as not present."""
    file_path = tmp_path / "recipe.yaml"
    file_path.write_text("context:\n  name: x\n", encoding="utf-8")

    extractor = release.YamlVersionExtractor(file_path, ["context", "version"])
    with pytest.raises(release.VersionNotPresent) as exc_info:
        extractor.get_version()
    assert not isinstance(exc_info.value, release.SectionNotPresent)


def test_collect_version_checks_recipe_labels(tmp_path):
    """Both recipe fields are tracked, labelled by section."""
    (tmp_path / "recipe.yaml").write_text(RECIPE_YAML, encoding="utf-8")

    labels = {check.label for check in release.collect_version_checks(tmp_path)}

    assert "recipe.yaml (context)" in labels
    assert "recipe.yaml (package)" in labels


def test_toml_extractor_missing_key(sample_pyproject_toml):
    """Test TomlVersionExtractor raises VersionNotPresent for missing key."""
    extractor = release.TomlVersionExtractor(
        sample_pyproject_toml, ["nonexistent", "key"]
    )
    with pytest.raises(
        release.VersionNotPresent, match="Key 'nonexistent.key' not found"
    ):
        extractor.get_version()


def test_toml_extractor_preserves_formatting(tmp_path):
    """Test TomlVersionExtractor preserves TOML formatting."""
    content = """# Comment preserved
[project]
name = "test"  # inline comment
version = "1.0.0"

[tool.other]
key = "value"
"""
    file_path = tmp_path / "formatted.toml"
    file_path.write_text(content, encoding="utf-8")

    extractor = release.TomlVersionExtractor(file_path, ["project", "version"])
    extractor.update_version("2.0.0")

    updated = file_path.read_text(encoding="utf-8")
    assert "# Comment preserved" in updated
    assert "# inline comment" in updated
    assert 'version = "2.0.0"' in updated


# ============================================================================
# TEST YamlVersionExtractor
# ============================================================================


def test_yaml_extractor_get_version(sample_citation_cff):
    """Test YamlVersionExtractor can read version."""
    extractor = release.YamlVersionExtractor(sample_citation_cff, ["version"])
    assert extractor.get_version() == "1.0.0"


def test_yaml_extractor_update_version(sample_citation_cff):
    """Test YamlVersionExtractor can update version."""
    extractor = release.YamlVersionExtractor(sample_citation_cff, ["version"])
    extractor.update_version("2.1.0")

    assert extractor.get_version() == "2.1.0"

    # Verify other fields are preserved
    content = sample_citation_cff.read_text(encoding="utf-8")
    assert "cff-version: 1.2.0" in content
    assert 'title: "Test Project"' in content or "title: 'Test Project'" in content


def test_yaml_extractor_missing_key(sample_citation_cff):
    """Test YamlVersionExtractor raises VersionNotPresent for missing key."""
    extractor = release.YamlVersionExtractor(sample_citation_cff, ["nonexistent"])
    with pytest.raises(release.VersionNotPresent, match="Key 'nonexistent' not found"):
        extractor.get_version()


def test_yaml_extractor_nested_key(tmp_path):
    """Test YamlVersionExtractor with nested keys."""
    content = """metadata:
  release:
    version: 3.2.1
"""
    file_path = tmp_path / "nested.yaml"
    file_path.write_text(content, encoding="utf-8")

    extractor = release.YamlVersionExtractor(
        file_path, ["metadata", "release", "version"]
    )
    assert extractor.get_version() == "3.2.1"

    extractor.update_version("4.0.0")
    assert extractor.get_version() == "4.0.0"


# ============================================================================
# TEST ConanfileVersionExtractor
# ============================================================================
def test_conanfile_extractor_get_version(sample_conanfile_py):
    """Test ConanfileVersionExtractor can read version from conanfile.py."""
    extractor = release.ConanfileVersionExtractor(sample_conanfile_py)
    assert extractor.get_version() == "1.2.3"


def test_conanfile_extractor_update_version(sample_conanfile_py):
    """Test ConanfileVersionExtractor can update version."""
    extractor = release.ConanfileVersionExtractor(sample_conanfile_py)
    extractor.update_version("4.5.6")
    assert extractor.get_version() == "4.5.6"
    # Verify structure is preserved
    content = sample_conanfile_py.read_text(encoding="utf-8")
    assert "name = " in content and "class Pkg:" in content


# ============================================================================
# TEST CMakeListsVersionExtractor
# ============================================================================


def test_cmake_extractor_get_version_simple(sample_cmake_lists):
    """Test CMakeListsVersionExtractor can extract version from simple CMakeLists.txt."""
    extractor = release.CMakeListsVersionExtractor(sample_cmake_lists)
    assert extractor.get_version() == "1.0.0"


def test_cmake_extractor_get_version_multiline(tmp_path):
    """Test CMakeListsVersionExtractor with multiline project()."""
    content = """cmake_minimum_required(VERSION 3.22)

project(
  TestProject
  DESCRIPTION "JRL CMake utility toolbox"
  HOMEPAGE_URL "http://github.com/example/project"
  VERSION 2.5.10
  LANGUAGES CXX
)

add_library(testlib src/test.cpp)
"""
    file_path = tmp_path / "CMakeLists.txt"
    file_path.write_text(content, encoding="utf-8")

    extractor = release.CMakeListsVersionExtractor(file_path)
    assert extractor.get_version() == "2.5.10"


def test_cmake_extractor_with_fallback_version(tmp_path):
    """Test CMakeListsVersionExtractor with PROJECT_VERSION variable and fallback."""
    content = """cmake_minimum_required(VERSION 3.22)

# Read version from package.xml if available
set(PROJECT_VERSION "3.1.4") # Default fallback version
if(EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/package.xml")
  file(READ "${CMAKE_CURRENT_SOURCE_DIR}/package.xml" PACKAGE_XML_CONTENT)
  string(REGEX MATCH "<version>([0-9]+\\.[0-9]+\\.[0-9]+)</version>" _ "${PACKAGE_XML_CONTENT}")
  if(CMAKE_MATCH_1)
    set(PROJECT_VERSION "${CMAKE_MATCH_1}")
  endif()
endif()

project(
  TestProject
  DESCRIPTION "Test project"
  VERSION ${PROJECT_VERSION}
  LANGUAGES NONE
)
"""
    file_path = tmp_path / "CMakeLists.txt"
    file_path.write_text(content, encoding="utf-8")

    extractor = release.CMakeListsVersionExtractor(file_path)
    # Should extract from the fallback set(PROJECT_VERSION "3.1.4")
    assert extractor.get_version() == "3.1.4"


def test_cmake_extractor_update_version_simple(sample_cmake_lists):
    """Test CMakeListsVersionExtractor can update version in simple CMakeLists.txt."""
    extractor = release.CMakeListsVersionExtractor(sample_cmake_lists)
    extractor.update_version("2.0.0")

    # Verify the update
    assert extractor.get_version() == "2.0.0"

    # Verify structure is preserved
    content = sample_cmake_lists.read_text(encoding="utf-8")
    assert "cmake_minimum_required" in content
    assert "add_library" in content
    assert 'DESCRIPTION "A test project"' in content


@pytest.mark.parametrize("version_format", ["1.0.0", '"1.0.0"'])
def test_cmake_extractor_update_version_multiline(tmp_path, version_format):
    """Test CMakeListsVersionExtractor can update version in multiline project() with and without quotes."""
    content = f"""cmake_minimum_required(VERSION 3.22)

project(
  TestProject
  DESCRIPTION "Test project"
  VERSION {version_format}
  LANGUAGES CXX
)
"""
    file_path = tmp_path / "CMakeLists.txt"
    file_path.write_text(content, encoding="utf-8")

    extractor = release.CMakeListsVersionExtractor(file_path)
    extractor.update_version("1.2.3")

    assert extractor.get_version() == "1.2.3"
    content = file_path.read_text(encoding="utf-8")
    assert "VERSION 1.2.3" in content
    assert '"1.2.3"' not in content


@pytest.mark.parametrize("version_format", ["1.0.0", '"1.0.0"'])
def test_cmake_extractor_update_fallback_version(tmp_path, version_format):
    """Test CMakeListsVersionExtractor updates both fallback and project version, ensuring quotes are dropped."""
    content = f"""cmake_minimum_required(VERSION 3.22)

set(PROJECT_VERSION {version_format})

project(
  TestProject
  VERSION ${{PROJECT_VERSION}}
  LANGUAGES NONE
)
"""
    file_path = tmp_path / "CMakeLists.txt"
    file_path.write_text(content, encoding="utf-8")

    extractor = release.CMakeListsVersionExtractor(file_path)
    extractor.update_version("2.5.0")

    # Check that fallback was updated and has no quotes
    content = file_path.read_text(encoding="utf-8")
    assert "set(PROJECT_VERSION 2.5.0)" in content
    assert '"2.5.0"' not in content


def test_cmake_extractor_no_version_found(tmp_path):
    """Test CMakeListsVersionExtractor raises error when no version found."""
    content = """cmake_minimum_required(VERSION 3.10)
project(TestProject DESCRIPTION "No version here")
"""
    file_path = tmp_path / "CMakeLists.txt"
    file_path.write_text(content, encoding="utf-8")

    extractor = release.CMakeListsVersionExtractor(file_path)
    with pytest.raises(release.VersionNotPresent, match="No version found"):
        extractor.get_version()


def test_cmake_extractor_preserves_structure(tmp_path):
    """Test CMakeListsVersionExtractor preserves file structure and formatting."""
    content = """# This is a comment
cmake_minimum_required(VERSION 3.22)

# Another comment
project(
  TestProject
  VERSION 1.5.2
  DESCRIPTION "Test"
  LANGUAGES CXX
)

# Build configuration
set(CMAKE_CXX_STANDARD 17)
add_library(mylib src/lib.cpp)
"""
    file_path = tmp_path / "CMakeLists.txt"
    file_path.write_text(content, encoding="utf-8")

    extractor = release.CMakeListsVersionExtractor(file_path)
    extractor.update_version("1.5.3")

    content = file_path.read_text(encoding="utf-8")
    # Check comments are preserved
    assert "# This is a comment" in content
    assert "# Another comment" in content
    assert "# Build configuration" in content
    # Check other settings preserved
    assert "CMAKE_CXX_STANDARD" in content
    assert "add_library" in content
    # Check version updated
    assert "VERSION 1.5.3" in content


# ============================================================================
# TEST DebianChangelogVersionExtractor
# ============================================================================


# A simple mock function that matches the signature of jrl_release's real run_git_command
# This is used to monkeypatch the jrl_release module to ensure environment repeatability
def mock_run_git_command(args, cwd):
    if "user.name" in args:
        return True, "Jane Doe"
    if "user.email" in args:
        return True, "jane.doe@example.com"
    return False, ""


def test_debian_extractor_get_version_strips_suffix(tmp_path):
    """Test that get_version successfully extracts only the upstream version part."""
    content = """my-package (1.3.3-1debian1) unstable; urgency=medium

  * Bug fixes.

 -- Maintainer <maintainer@example.com>  Sat, 04 Jul 2026 12:00:00 +0200
"""
    file_path = tmp_path / "changelog"
    file_path.write_text(content, encoding="utf-8")

    extractor = release.DebianChangelogVersionExtractor(file_path)

    # Should cleanly return just the core upstream version
    assert extractor.get_version() == "1.3.3"


def test_debian_extractor_update_version_preserves_suffix(tmp_path, monkeypatch):
    """Test updating the version creates a new block while maintaining the exact custom debian suffix."""
    # Use mock run_git_command to ensure environment repeatability
    monkeypatch.setattr("jrl_release.run_git_command", mock_run_git_command)

    content = """my-package (1.3.2-1debian1) unstable; urgency=medium

  * Previous release.

 -- Jane Doe <jane.doe@example.com>  Fri, 03 Jul 2026 12:00:00 +0200
"""
    file_path = tmp_path / "changelog"
    file_path.write_text(content, encoding="utf-8")

    extractor = release.DebianChangelogVersionExtractor(file_path)
    extractor.update_version("1.3.3")

    updated_content = file_path.read_text(encoding="utf-8")

    # Verify the new top entry structure and version serialization
    assert updated_content.startswith(
        "my-package (1.3.3-1debian1) unstable; urgency=medium"
    )
    assert "Jane Doe <jane.doe@example.com>" in updated_content
    assert "my-package (1.3.2-1debian1)" in updated_content


def test_debian_extractor_update_version_no_duplicate(tmp_path):
    """Test that update_version exits early if the core upstream version is already current."""
    content = """my-package (1.3.3-1debian1) unstable; urgency=medium

  * Current release.

 -- Jane Doe <jane.doe@example.com>  Sat, 04 Jul 2026 12:00:00 +0200
"""
    file_path = tmp_path / "changelog"
    file_path.write_text(content, encoding="utf-8")

    extractor = release.DebianChangelogVersionExtractor(file_path)
    extractor.update_version("1.3.3")

    updated_content = file_path.read_text(encoding="utf-8")

    # Count occurrences; should not append a duplicate block since 1.3.3 is already live
    assert updated_content.count("my-package") == 1


def test_debian_extractor_update_explicit_suffix_provided(tmp_path, monkeypatch):
    """Test that if a specific suffix is intentionally passed inside new_version, it overrides the old suffix."""
    # Use mock run_git_command to ensure environment repeatability
    monkeypatch.setattr("jrl_release.run_git_command", mock_run_git_command)

    content = """my-package (1.3.2-1debian1) unstable; urgency=medium

  * Previous release.

 -- Jane Doe <jane.doe@example.com>  Fri, 03 Jul 2026 12:00:00 +0200
"""
    file_path = tmp_path / "changelog"
    file_path.write_text(content, encoding="utf-8")

    extractor = release.DebianChangelogVersionExtractor(file_path)
    extractor.update_version("1.4.0-0ubuntu1")

    updated_content = file_path.read_text(encoding="utf-8")
    assert updated_content.startswith(
        "my-package (1.4.0-0ubuntu1) unstable; urgency=medium"
    )


# ============================================================================
# TEST ChangelogVersionExtractor
# ============================================================================


def test_changelog_extractor_get_version(sample_changelog):
    """Test ChangelogVersionExtractor can read version."""
    extractor = release.ChangelogVersionExtractor(sample_changelog, "")
    assert extractor.get_version() == "1.0.0"


def test_changelog_extractor_update_version(sample_changelog, capsys):
    """Test ChangelogVersionExtractor can update version."""
    extractor = release.ChangelogVersionExtractor(sample_changelog, "")
    extractor.update_version("1.1.0")

    content = sample_changelog.read_text(encoding="utf-8")
    today = date.today().isoformat()  # noqa: DTZ011

    # Should have both Unreleased and new version
    assert "## [Unreleased]" in content
    assert f"## [1.1.0] - {today}" in content
    assert "## [1.0.0] - 2024-01-15" in content

    # New version should be after Unreleased
    unreleased_idx = content.index("## [Unreleased]")
    new_version_idx = content.index(f"## [1.1.0] - {today}")
    old_version_idx = content.index("## [1.0.0] - 2024-01-15")
    assert unreleased_idx < new_version_idx < old_version_idx

    # Should have both Unreleased and new version links
    assert "\n[Unreleased]: " in content
    assert "\n[1.1.0]: " in content
    assert "\n[1.0.0]: " in content

    # New link should be between old and Unreleased
    unreleased_link_idx = content.index("\n[Unreleased]: ")
    new_version_link_idx = content.index("\n[1.1.0]: ")
    old_version_link_idx = content.index("\n[1.0.0]: ")
    assert unreleased_link_idx < new_version_link_idx < old_version_link_idx


def test_changelog_extractor_no_unreleased(tmp_path, capsys):
    """Test ChangelogVersionExtractor with no Unreleased section."""
    content = """# Changelog

## [1.0.0] - 2024-01-01

Initial release
"""
    file_path = tmp_path / "CHANGELOG.md"
    file_path.write_text(content, encoding="utf-8")

    extractor = release.ChangelogVersionExtractor(file_path, "")
    extractor.update_version("1.1.0")

    # Content should be unchanged
    assert file_path.read_text() == content


def test_changelog_extractor_no_released_version(tmp_path):
    """Test ChangelogVersionExtractor with only Unreleased."""
    content = """# Changelog

## [Unreleased]

- Some changes
"""
    file_path = tmp_path / "CHANGELOG.md"
    file_path.write_text(content, encoding="utf-8")

    extractor = release.ChangelogVersionExtractor(file_path, "")
    with pytest.raises(release.VersionNotPresent, match="No released version found"):
        extractor.get_version()


def test_changelog_extractor_multiple_versions(tmp_path):
    """Test ChangelogVersionExtractor returns first non-Unreleased version."""
    content = """# Changelog

## [Unreleased]

## [2.0.0] - 2024-02-01

## [1.5.0] - 2024-01-15

## [1.0.0] - 2024-01-01
"""
    file_path = tmp_path / "CHANGELOG.md"
    file_path.write_text(content, encoding="utf-8")

    extractor = release.ChangelogVersionExtractor(file_path, "")
    # Should get the first non-Unreleased version
    assert extractor.get_version() == "2.0.0"


# ============================================================================
# TEST Validation Functions
# ============================================================================


@pytest.mark.parametrize(
    "version,expected",
    [
        ("1.0.0", (1, 0, 0)),
        ("2.5.10", (2, 5, 10)),
        ("0.0.1", (0, 0, 1)),
        ("999.888.777", (999, 888, 777)),
    ],
)
def test_parse_semver_valid(version, expected):
    """Test parsing valid semver strings."""
    assert release.parse_semver(version) == expected


@pytest.mark.parametrize(
    "invalid_version",
    [
        "1.2",
        "1.2.3.4",
        "v1.2.3",
        "1.2.a",
        "abc",
        "1.2.3-alpha",
        "1.2.3+build",
    ],
)
def test_parse_semver_invalid(invalid_version):
    """Test parsing invalid semver strings."""
    with pytest.raises(ValueError, match="Invalid semver format"):
        release.parse_semver(invalid_version)


@pytest.mark.parametrize(
    "version,bump_type,expected",
    [
        ("1.0.0", "major", "2.0.0"),
        ("1.0.0", "minor", "1.1.0"),
        ("1.0.0", "patch", "1.0.1"),
        ("2.5.10", "major", "3.0.0"),
        ("2.5.10", "minor", "2.6.0"),
        ("2.5.10", "patch", "2.5.11"),
        ("0.0.1", "patch", "0.0.2"),
    ],
)
def test_bump_version_valid(version, bump_type, expected):
    """Test version bumping."""
    assert release.bump_version(version, bump_type) == expected


def test_bump_version_invalid_type():
    """Test bump_version with invalid bump type."""
    with pytest.raises(ValueError, match="Invalid bump type"):
        release.bump_version("1.0.0", "invalid")


def test_validate_semver_valid():
    """Test validate_semver accepts valid versions."""
    assert release.validate_semver("1.2.3") == "1.2.3"


def test_validate_semver_invalid():
    """Test validate_semver rejects invalid versions."""
    with pytest.raises(argparse.ArgumentTypeError):
        release.validate_semver("invalid")


# ============================================================================
# TEST Version Checking Functions
# ============================================================================


def test_get_current_version_all_match(project_dir):
    """Test get_current_version when all files have same version."""
    checks = [
        release.XmlVersionExtractor(project_dir / "package.xml"),
        release.TomlVersionExtractor(
            project_dir / "pyproject.toml", ["project", "version"]
        ),
    ]

    version = release.get_current_version(checks)
    assert version == "1.0.0"


def test_get_current_version_mismatch(tmp_path, capsys):
    """Test get_current_version with version mismatch."""
    (tmp_path / "package.xml").write_text("<version>1.0.0</version>")
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "2.0.0"\n')

    checks = [
        release.XmlVersionExtractor(tmp_path / "package.xml"),
        release.TomlVersionExtractor(
            tmp_path / "pyproject.toml", ["project", "version"]
        ),
    ]

    version = release.get_current_version(checks)
    assert version is None


def test_get_current_version_no_files(tmp_path, capsys):
    """Test get_current_version when no files exist."""
    checks = [
        release.XmlVersionExtractor(tmp_path / "package.xml"),
        release.TomlVersionExtractor(
            tmp_path / "pyproject.toml", ["project", "version"]
        ),
    ]

    version = release.get_current_version(checks)
    assert version is None


def test_get_current_version_some_missing(tmp_path):
    """Test get_current_version when some files are missing."""
    (tmp_path / "package.xml").write_text("<version>3.2.1</version>")
    # pyproject.toml doesn't exist

    checks = [
        release.XmlVersionExtractor(tmp_path / "package.xml"),
        release.TomlVersionExtractor(
            tmp_path / "pyproject.toml", ["project", "version"]
        ),
    ]

    version = release.get_current_version(checks)
    assert version == "3.2.1"


def test_show_version_diff_capture_output():
    """Test show_version_diff produces output."""
    string_io = StringIO()
    test_console = Console(file=string_io)

    # Temporarily replace global console
    old_console = release.console
    release.console = test_console

    try:
        release.show_version_diff("1.2.3", "2.0.0")
        output = string_io.getvalue()

        assert "1.2.3" in output
        assert "2.0.0" in output
        assert "Version Change" in output
    finally:
        release.console = old_console


def test_validate_version_progression_normal():
    """Test validate_version_progression with normal progression."""
    # Should not raise or warn for normal progression
    release.validate_version_progression("1.0.0", "1.0.1", "patch")
    release.validate_version_progression("1.0.0", "1.1.0", "minor")
    release.validate_version_progression("1.0.0", "2.0.0", "major")


def test_validate_version_progression_backwards(capsys):
    """Test validate_version_progression with backwards version."""
    release.validate_version_progression("2.0.0", "1.0.0", "patch")
    captured = capsys.readouterr()
    assert "not greater than old version" in captured.out.lower()


def test_validate_version_progression_wrong_bump_type(capsys):
    """Test validate_version_progression with wrong bump type."""
    release.validate_version_progression("1.0.0", "2.0.0", "patch")
    captured = capsys.readouterr()
    assert "major version changed during patch bump" in captured.out.lower()


def test_validate_version_progression_skipped_versions(capsys):
    """Test validate_version_progression with skipped versions."""
    release.validate_version_progression("1.0.0", "1.0.5", "patch")
    captured = capsys.readouterr()
    assert "skipping versions" in captured.out.lower()


# ============================================================================
# TEST Git Integration Functions (Mocked)
# ============================================================================


def test_run_git_command_success(mocker):
    """Test run_git_command with successful execution."""
    mock_run = mocker.patch("subprocess.run")
    mock_run.return_value = Mock(stdout="success output", stderr="", returncode=0)

    success, output = release.run_git_command(["status"], Path("/fake/path"))

    assert success is True
    assert output == "success output"
    mock_run.assert_called_once()


def test_run_git_command_failure(mocker):
    """Test run_git_command with command failure."""
    mock_run = mocker.patch("subprocess.run")
    mock_run.side_effect = subprocess.CalledProcessError(
        1, ["git"], stderr="error message"
    )

    success, output = release.run_git_command(["status"], Path("/fake/path"))

    assert success is False
    assert output == "error message"


def test_run_git_command_not_found(mocker):
    """Test run_git_command when git is not found."""
    mock_run = mocker.patch("subprocess.run")
    mock_run.side_effect = FileNotFoundError()

    success, output = release.run_git_command(["status"], Path("/fake/path"))

    assert success is False
    assert output == "git command not found"


def test_git_commit_version_success(mocker, tmp_path, capsys):
    """Test git_commit_version with successful commit."""
    mock_run = mocker.patch("jrl_release.run_git_command")
    mock_run.side_effect = [
        (True, ""),  # rev-parse --git-dir
        (True, "M file.txt"),  # status --porcelain
        (True, ""),  # add -u
        (True, "commit successful"),  # commit
    ]

    result = release.git_commit_version(tmp_path, "1.2.3", auto_confirm=True)

    assert result is True
    captured = capsys.readouterr()
    assert "Committed changes" in captured.out


def test_git_commit_version_not_git_repo(mocker, tmp_path, capsys):
    """Test git_commit_version when not in a git repo."""
    mock_run = mocker.patch("jrl_release.run_git_command")
    mock_run.return_value = (False, "not a git repository")

    result = release.git_commit_version(tmp_path, "1.2.3", auto_confirm=True)

    assert result is False
    captured = capsys.readouterr()
    assert "Not a git repository" in captured.out


def test_git_commit_version_no_changes(mocker, tmp_path, capsys):
    """Test git_commit_version with no changes."""
    mock_run = mocker.patch("jrl_release.run_git_command")
    mock_run.side_effect = [
        (True, ""),  # rev-parse --git-dir
        (True, ""),  # status --porcelain (empty = no changes)
    ]

    result = release.git_commit_version(tmp_path, "1.2.3", auto_confirm=True)

    assert result is False
    captured = capsys.readouterr()
    assert "No changes to commit" in captured.out


def test_git_commit_version_user_cancels(mocker, tmp_path, capsys):
    """Test git_commit_version when user cancels."""
    mock_run = mocker.patch("jrl_release.run_git_command")
    mock_run.side_effect = [
        (True, ""),  # rev-parse --git-dir
        (True, "M file.txt"),  # status --porcelain
    ]
    mock_confirm = mocker.patch("rich.prompt.Confirm.ask")
    mock_confirm.return_value = False

    result = release.git_commit_version(tmp_path, "1.2.3", auto_confirm=False)

    assert result is False
    captured = capsys.readouterr()
    assert "skipped" in captured.out.lower()


def test_git_tag_version_success(mocker, tmp_path, capsys):
    """Test git_tag_version with successful tag creation."""
    mock_run = mocker.patch("jrl_release.run_git_command")
    mock_run.side_effect = [
        (True, ""),  # rev-parse --git-dir
        (False, ""),  # rev-parse v1.2.3 (tag doesn't exist)
        (True, "tag created"),  # tag -a
    ]

    result, _ = release.git_tag_version(tmp_path, "1.2.3", auto_confirm=True)

    assert result is True
    captured = capsys.readouterr()
    # Output may contain ANSI escape codes - strip them before checking
    ansi_escape = re.compile(r"\x1b\[[0-9;]*m")
    clean_output = ansi_escape.sub("", captured.out)
    assert "v1.2.3" in clean_output


def test_git_tag_version_signed(mocker, tmp_path, capsys):
    """Test git_tag_version signs the tag with 'git tag -s' when sign=True."""
    mock_run = mocker.patch("jrl_release.run_git_command")
    mock_run.side_effect = [
        (True, ""),  # rev-parse --git-dir
        (False, ""),  # rev-parse v1.2.3 (tag doesn't exist)
        (True, "tag created"),  # tag -s
    ]

    result, _ = release.git_tag_version(tmp_path, "1.2.3", auto_confirm=True, sign=True)

    assert result is True
    # The actual tag creation is the third git call.
    tag_call_args = mock_run.call_args_list[2].args[0]
    assert tag_call_args[:3] == ["tag", "-s", "v1.2.3"]
    assert "-a" not in tag_call_args


def test_git_tag_version_unsigned_uses_annotated(mocker, tmp_path):
    """Test git_tag_version defaults to an annotated tag ('git tag -a')."""
    mock_run = mocker.patch("jrl_release.run_git_command")
    mock_run.side_effect = [
        (True, ""),  # rev-parse --git-dir
        (False, ""),  # rev-parse v1.2.3 (tag doesn't exist)
        (True, "tag created"),  # tag -a
    ]

    result, _ = release.git_tag_version(tmp_path, "1.2.3", auto_confirm=True)

    assert result is True
    tag_call_args = mock_run.call_args_list[2].args[0]
    assert tag_call_args[:3] == ["tag", "-a", "v1.2.3"]
    assert "-s" not in tag_call_args


def test_git_tag_version_already_exists(mocker, tmp_path, capsys):
    """Test git_tag_version when tag already exists."""
    mock_run = mocker.patch("jrl_release.run_git_command")
    mock_run.side_effect = [
        (True, ""),  # rev-parse --git-dir
        (True, "abc123"),  # rev-parse v1.2.3 (tag exists)
    ]

    result, _ = release.git_tag_version(tmp_path, "1.2.3", auto_confirm=True)

    assert result is False
    captured = capsys.readouterr()
    assert "already exists" in captured.out


def test_git_tag_version_user_cancels(mocker, tmp_path):
    """Test git_tag_version when user cancels."""
    mock_run = mocker.patch("jrl_release.run_git_command")
    mock_run.side_effect = [
        (True, ""),  # rev-parse --git-dir
        (False, ""),  # rev-parse v1.2.3 (tag doesn't exist)
    ]
    mock_confirm = mocker.patch("rich.prompt.Confirm.ask")
    mock_confirm.return_value = False

    result = release.git_tag_version(tmp_path, "1.2.3", auto_confirm=False)

    assert result is False


# ============================================================================
# TEST CLI Integration
# ============================================================================


def test_cli_check_version_success(project_dir, mocker, capsys):
    """Test CLI --check-version with all files matching."""
    mocker.patch(
        "sys.argv", ["jrl_release.py", "--root", str(project_dir), "--check-version"]
    )

    with pytest.raises(SystemExit) as exc_info:
        release.main()

    assert exc_info.value.code == 0
    captured = capsys.readouterr()
    assert "SUCCESS" in captured.out or "1.0.0" in captured.out


@pytest.mark.parametrize(
    "tag,expected_code,expected_text",
    [
        ("v1.0.0", 0, "SUCCESS"),
        ("v1.2.0", 1, "FAIL"),
        ("1.0.0", 1, "FAIL"),
    ],
)
def test_cli_check_version_check_tag(
    project_dir, mocker, capsys, tag, expected_code, expected_text
):
    """Test CLI --check-version --check-tag with various tags."""
    mocker.patch(
        "sys.argv",
        [
            "jrl_release.py",
            "--root",
            str(project_dir),
            "--check-version",
            "--check-tag",
            tag,
        ],
    )

    with pytest.raises(SystemExit) as exc_info:
        release.main()

    if expected_code == 0:
        assert exc_info.value.code == 0
    else:
        assert exc_info.value.code != 0
    captured = capsys.readouterr()
    assert expected_text in captured.out or tag in captured.out


def test_cli_check_version_mismatch(tmp_path, mocker, capsys):
    """Test CLI --check-version with version mismatch."""
    (tmp_path / "package.xml").write_text("<version>1.0.0</version>")
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "2.0.0"\n')

    mocker.patch(
        "sys.argv", ["jrl_release.py", "--root", str(tmp_path), "--check-version"]
    )

    with pytest.raises(SystemExit) as exc_info:
        release.main()

    assert exc_info.value.code == 1
    captured = capsys.readouterr()
    assert "--update-version" in captured.out


def test_cli_check_version_json_output(project_dir, mocker, capsys):
    """Test CLI --check-version with JSON output."""
    mocker.patch(
        "sys.argv",
        [
            "jrl_release.py",
            "--root",
            str(project_dir),
            "--check-version",
            "--output-format",
            "json",
        ],
    )

    with pytest.raises(SystemExit):
        release.main()

    captured = capsys.readouterr()
    data = json.loads(captured.out)
    assert data["consensus_version"] == "1.0.0"
    assert data["consistent"] is True


def test_cli_check_version_short_output(project_dir, mocker, capsys):
    """Test CLI --check-version with --short flag."""
    mocker.patch(
        "sys.argv",
        ["jrl_release.py", "--root", str(project_dir), "--check-version", "--short"],
    )

    with pytest.raises(SystemExit):
        release.main()

    captured = capsys.readouterr()
    assert captured.out.strip() == "1.0.0"


def test_cli_check_version_short_output_nested_packages_only(
    nested_packages_only_dir, mocker, capsys
):
    """--check-version --short works when only nested packages carry the version."""
    mocker.patch(
        "sys.argv",
        [
            "jrl_release.py",
            "--root",
            str(nested_packages_only_dir),
            "--check-version",
            "--short",
        ],
    )

    with pytest.raises(SystemExit):
        release.main()

    captured = capsys.readouterr()
    assert captured.out.strip() == "1.0.0"


def test_cli_update_version_meta_package(meta_package_dir, mocker):
    """--update-version updates the root and every nested ROS package."""
    mocker.patch(
        "sys.argv",
        [
            "jrl_release.py",
            "--root",
            str(meta_package_dir),
            "--update-version",
            "2.3.4",
        ],
    )

    try:
        release.main()
    except SystemExit as e:
        assert e.code == 0

    for package_name in ("pkg_a", "pkg_b"):
        package_xml = (meta_package_dir / package_name / "package.xml").read_text()
        cmake_lists = (meta_package_dir / package_name / "CMakeLists.txt").read_text()
        assert "<version>2.3.4</version>" in package_xml
        assert "VERSION 2.3.4" in cmake_lists

    # Root files updated too.
    assert "VERSION 2.3.4" in (meta_package_dir / "CMakeLists.txt").read_text()
    assert "## [2.3.4] - " in (meta_package_dir / "CHANGELOG.md").read_text()


def test_cli_list_files(project_dir, mocker, capsys):
    """Test CLI --list-files."""
    mocker.patch(
        "sys.argv", ["jrl_release.py", "--root", str(project_dir), "--list-files"]
    )

    with pytest.raises(SystemExit) as exc_info:
        release.main()

    assert exc_info.value.code == 0
    captured = capsys.readouterr()
    assert "package.xml" in captured.out
    assert "pyproject.toml" in captured.out


def test_cli_list_files_json(project_dir, mocker, capsys):
    """Test CLI --list-files with JSON output."""
    mocker.patch(
        "sys.argv",
        [
            "jrl_release.py",
            "--root",
            str(project_dir),
            "--list-files",
            "--output-format",
            "json",
        ],
    )

    with pytest.raises(SystemExit):
        release.main()

    captured = capsys.readouterr()
    data = json.loads(captured.out)
    assert isinstance(data, list)
    assert any(f["name"] == "package.xml" for f in data)


def test_cli_update_version(project_dir, mocker, capsys):
    """Test CLI --update-version."""
    mocker.patch(
        "sys.argv",
        ["jrl_release.py", "--root", str(project_dir), "--update-version", "2.3.4"],
    )

    # main() may or may not raise SystemExit depending on the path
    try:
        release.main()
    except SystemExit as e:
        # If it does exit, ensure it's successful
        assert e.code == 0

    # Verify files were updated
    xml_content = (project_dir / "package.xml").read_text()
    assert "<version>2.3.4</version>" in xml_content


def test_cli_update_version_invalid_semver(project_dir, mocker, capsys):
    """Test CLI --update-version with invalid semver."""
    mocker.patch(
        "sys.argv",
        ["jrl_release.py", "--root", str(project_dir), "--update-version", "1.2"],
    )

    with pytest.raises(SystemExit) as exc_info:
        release.main()

    assert exc_info.value.code == 1


def test_cli_bump_patch(project_dir, mocker, capsys):
    """Test CLI --bump patch."""
    mock_confirm = mocker.patch("rich.prompt.Confirm.ask")
    mock_confirm.return_value = True

    mocker.patch(
        "sys.argv", ["jrl_release.py", "--root", str(project_dir), "--bump", "patch"]
    )

    release.main()

    # Verify version was bumped from 1.0.0 to 1.0.1
    xml_content = (project_dir / "package.xml").read_text()
    assert "<version>1.0.1</version>" in xml_content


def test_cli_bump_minor(project_dir, mocker):
    """Test CLI --bump minor."""
    mock_confirm = mocker.patch("rich.prompt.Confirm.ask")
    mock_confirm.return_value = True

    mocker.patch(
        "sys.argv", ["jrl_release.py", "--root", str(project_dir), "--bump", "minor"]
    )

    release.main()

    xml_content = (project_dir / "package.xml").read_text()
    assert "<version>1.1.0</version>" in xml_content


def test_cli_bump_major(project_dir, mocker):
    """Test CLI --bump major."""
    mock_confirm = mocker.patch("rich.prompt.Confirm.ask")
    mock_confirm.return_value = True

    mocker.patch(
        "sys.argv", ["jrl_release.py", "--root", str(project_dir), "--bump", "major"]
    )

    release.main()

    xml_content = (project_dir / "package.xml").read_text()
    assert "<version>2.0.0</version>" in xml_content


def test_cli_bump_with_auto_confirm(project_dir, mocker):
    """Test CLI --bump with --confirm flag."""
    mocker.patch(
        "sys.argv",
        ["jrl_release.py", "--root", str(project_dir), "--bump", "patch", "--confirm"],
    )

    release.main()

    xml_content = (project_dir / "package.xml").read_text()
    assert "<version>1.0.1</version>" in xml_content


def test_cli_bump_user_cancels(project_dir, mocker, capsys):
    """Test CLI --bump when user cancels."""
    mock_confirm = mocker.patch("rich.prompt.Confirm.ask")
    mock_confirm.return_value = False

    mocker.patch(
        "sys.argv", ["jrl_release.py", "--root", str(project_dir), "--bump", "patch"]
    )

    with pytest.raises(SystemExit) as exc_info:
        release.main()

    assert exc_info.value.code == 0

    # Version should not be changed
    xml_content = (project_dir / "package.xml").read_text()
    assert "<version>1.0.0</version>" in xml_content


def test_cli_dry_run(project_dir, mocker, capsys):
    """Test CLI --dry-run flag."""
    mocker.patch(
        "sys.argv",
        ["jrl_release.py", "--root", str(project_dir), "--bump", "patch", "--dry-run"],
    )

    with pytest.raises(SystemExit) as exc_info:
        release.main()

    assert exc_info.value.code == 0

    # Version should not be changed
    xml_content = (project_dir / "package.xml").read_text()
    assert "<version>1.0.0</version>" in xml_content

    captured = capsys.readouterr()
    assert "Dry run" in captured.out


def test_cli_git_commit_and_tag(project_dir, mocker, capsys):
    """Test CLI with --git-commit and --git-tag flags."""
    mock_run = mocker.patch("jrl_release.run_git_command")
    mock_run.side_effect = [
        (True, ""),  # rev-parse --git-dir (commit check)
        (True, "M file.txt"),  # status --porcelain
        (True, ""),  # add <files_to_stage>
        (True, "committed"),  # commit
        (True, ""),  # rev-parse --git-dir (tag check)
        (False, ""),  # rev-parse v1.0.1 (tag doesn't exist)
        (True, "tagged"),  # tag -a
    ]

    mocker.patch(
        "sys.argv",
        [
            "jrl_release.py",
            "--root",
            str(project_dir),
            "--bump",
            "patch",
            "--git-commit",
            "--git-tag",
            "--confirm",
        ],
    )

    release.main()

    captured = capsys.readouterr()
    assert "Committed changes" in captured.out
    assert "Created tag" in captured.out


def test_cli_short_output(project_dir, mocker, capsys):
    """Test CLI with --short flag."""
    mocker.patch(
        "sys.argv",
        [
            "jrl_release.py",
            "--root",
            str(project_dir),
            "--update-version",
            "3.2.1",
            "--short",
        ],
    )

    release.main()

    captured = capsys.readouterr()
    assert captured.out.strip() == "3.2.1"


def test_cli_json_output(project_dir, mocker, capsys):
    """Test CLI with --output-format json."""
    mocker.patch(
        "sys.argv",
        [
            "jrl_release.py",
            "--root",
            str(project_dir),
            "--update-version",
            "3.2.1",
            "--output-format",
            "json",
        ],
    )

    release.main()

    captured = capsys.readouterr()
    data = json.loads(captured.out)
    assert data["new_version"] == "3.2.1"
    assert data["previous_version"] is not None  # current version read from files
    assert "updated_files" in data


# ============================================================================
# TEST Helper Functions
# ============================================================================


def test_list_version_files_display(project_dir):
    """Test list_version_files displays table."""
    checks = [
        release.XmlVersionExtractor(project_dir / "package.xml"),
        release.TomlVersionExtractor(
            project_dir / "pyproject.toml", ["project", "version"]
        ),
    ]

    # Capture output using StringIO instead of capsys since function calls sys.exit
    string_io = StringIO()
    test_console = Console(file=string_io)
    old_console = release.console
    release.console = test_console

    try:
        with pytest.raises(SystemExit) as exc_info:
            release.list_version_files(checks)
        assert exc_info.value.code == 0

        output = string_io.getvalue()
        assert "package.xml" in output
        assert "pyproject.toml" in output
    finally:
        release.console = old_console


# ============================================================================
# TEST Meta-package Discovery
# ============================================================================


def test_discover_package_roots_meta_package(meta_package_dir):
    """discover_package_roots returns only the nested package roots (root excluded)."""
    roots = release.discover_package_roots(meta_package_dir)

    assert roots == [
        meta_package_dir / "pkg_a",
        meta_package_dir / "pkg_b",
    ]


def test_discover_package_roots_single_package_excludes_root(project_dir):
    """A single package at the root yields no *nested* roots."""
    assert release.discover_package_roots(project_dir) == []


def test_discover_package_roots_skips_hidden_dirs(tmp_path):
    """package.xml under any hidden dir (.git, .pixi, .cache) is skipped, no git needed."""
    for hidden in (".git", ".pixi", ".cache"):
        pkg = tmp_path / hidden / "pkg_x"
        pkg.mkdir(parents=True)
        (pkg / "package.xml").write_text(
            "<package><version>1.0.0</version></package>", encoding="utf-8"
        )

    real_pkg = tmp_path / "pkg_a"
    real_pkg.mkdir()
    (real_pkg / "package.xml").write_text(
        "<package><version>1.0.0</version></package>", encoding="utf-8"
    )

    assert release.discover_package_roots(tmp_path) == [real_pkg]


def test_discover_package_roots_hidden_check_relative_to_root(tmp_path):
    """A hidden component *above* the root must not exclude everything below it."""
    root = tmp_path / ".hidden_parent" / "repo"
    pkg = root / "pkg_a"
    pkg.mkdir(parents=True)
    (pkg / "package.xml").write_text(
        "<package><version>1.0.0</version></package>", encoding="utf-8"
    )

    assert release.discover_package_roots(root) == [pkg]


def test_discover_package_roots_no_builtin_noise_filter(tmp_path):
    """Without a .gitignore, non-hidden dirs like build/ are NOT skipped (user's call)."""
    build_pkg = tmp_path / "build" / "pkg_x"
    build_pkg.mkdir(parents=True)
    (build_pkg / "package.xml").write_text(
        "<package><version>1.0.0</version></package>", encoding="utf-8"
    )

    assert release.discover_package_roots(tmp_path) == [build_pkg]


def _init_git_repo(root):
    """Initialize a minimal git repo for check-ignore tests."""
    for cmd in (
        ["init"],
        ["config", "user.email", "t@t"],
        ["config", "user.name", "t"],
    ):
        subprocess.run(["git"] + cmd, cwd=root, check=True, capture_output=True)


def test_discover_package_roots_respects_gitignore(tmp_path):
    """A package.xml under a git-ignored directory is skipped during discovery."""
    _init_git_repo(tmp_path)
    (tmp_path / ".gitignore").write_text("vendored/\n", encoding="utf-8")

    ignored_pkg = tmp_path / "vendored" / "dep"
    ignored_pkg.mkdir(parents=True)
    (ignored_pkg / "package.xml").write_text(
        "<package><version>9.9.9</version></package>", encoding="utf-8"
    )

    real_pkg = tmp_path / "pkg_a"
    real_pkg.mkdir()
    (real_pkg / "package.xml").write_text(
        "<package><version>1.0.0</version></package>", encoding="utf-8"
    )

    assert release.discover_package_roots(tmp_path) == [real_pkg]


def test_discover_package_roots_skips_submodules(tmp_path):
    """A package.xml inside a git submodule (per .gitmodules) is skipped."""
    _init_git_repo(tmp_path)
    (tmp_path / ".gitmodules").write_text(
        '[submodule "dep"]\n\tpath = ext/dep\n\turl = https://example.com/dep.git\n',
        encoding="utf-8",
    )

    submodule_pkg = tmp_path / "ext" / "dep"
    submodule_pkg.mkdir(parents=True)
    (submodule_pkg / "package.xml").write_text(
        "<package><version>9.9.9</version></package>", encoding="utf-8"
    )

    real_pkg = tmp_path / "pkg_a"
    real_pkg.mkdir()
    (real_pkg / "package.xml").write_text(
        "<package><version>1.0.0</version></package>", encoding="utf-8"
    )

    assert release.discover_package_roots(tmp_path) == [real_pkg]


def test_git_submodule_dirs_empty_without_gitmodules(tmp_path):
    """No .gitmodules (or no repo) yields no submodule dirs."""
    assert release.git_submodule_dirs(tmp_path) == set()
    _init_git_repo(tmp_path)
    assert release.git_submodule_dirs(tmp_path) == set()


def test_drop_git_ignored_noop_without_git(tmp_path):
    """Outside a git repo, no paths are dropped."""
    pkg = tmp_path / "pkg_a"
    pkg.mkdir()
    xml = pkg / "package.xml"
    xml.write_text("<package><version>1.0.0</version></package>", encoding="utf-8")

    assert release.drop_git_ignored(tmp_path, [xml]) == [xml]


def test_collect_version_checks_single_package_unchanged(project_dir):
    """Single-package repos yield exactly the base root checks."""
    (project_dir / "recipe").mkdir()
    (project_dir / "recipe" / "recipe.yml").write_text(RECIPE_YAML, encoding="utf-8")

    checks = release.collect_version_checks(project_dir)
    check_paths = {check.file_path for check in checks}

    assert check_paths == {
        project_dir / "package.xml",
        project_dir / "pyproject.toml",
        project_dir / "CHANGELOG.md",
        project_dir / "pixi.toml",
        project_dir / "Cargo.toml",
        project_dir / "CITATION.cff",
        project_dir / "CMakeLists.txt",
        project_dir / "debian/changelog",
        project_dir / "conanfile.py",
        project_dir / "recipe" / "recipe.yml",
    }


def test_collect_version_checks_meta_package(meta_package_dir):
    """Version checks are collected from the root and every nested package."""
    checks = release.collect_version_checks(meta_package_dir)
    check_paths = {check.file_path for check in checks}

    # Root metadata + root CMakeLists (root CMake is version-managed).
    assert meta_package_dir / "CHANGELOG.md" in check_paths
    assert meta_package_dir / "CMakeLists.txt" in check_paths
    # Nested packages.
    assert meta_package_dir / "pkg_a" / "package.xml" in check_paths
    assert meta_package_dir / "pkg_a" / "CMakeLists.txt" in check_paths
    assert meta_package_dir / "pkg_b" / "package.xml" in check_paths
    assert meta_package_dir / "pkg_b" / "CMakeLists.txt" in check_paths


def test_collect_version_checks_labels_are_root_relative(meta_package_dir):
    """Nested files with identical basenames get distinct, root-relative labels."""
    checks = release.collect_version_checks(meta_package_dir)
    labels = {check.label for check in checks}

    # Root files keep their bare basename.
    assert "CMakeLists.txt" in labels
    # Nested files are disambiguated by their relative path.
    assert str(Path("pkg_a") / "package.xml") in labels
    assert str(Path("pkg_b") / "package.xml") in labels
    assert str(Path("pkg_a") / "CMakeLists.txt") in labels


def test_collect_version_checks_pixi_toml_both_sections(meta_package_dir):
    """pixi.toml gets a [workspace] and a [package] check, at root and nested."""
    checks = release.collect_version_checks(meta_package_dir)
    labels = {check.label for check in checks}

    assert "pixi.toml (workspace)" in labels
    assert "pixi.toml (package)" in labels
    assert f"{Path('pkg_a') / 'pixi.toml'} (package)" in labels


def test_collect_version_checks_cargo_toml_both_sections(meta_package_dir):
    """Cargo.toml gets a (package) and a (workspace.package) check."""
    checks = release.collect_version_checks(meta_package_dir)
    labels = {check.label for check in checks}

    assert "Cargo.toml (package)" in labels
    assert "Cargo.toml (workspace.package)" in labels
    assert f"{Path('pkg_a') / 'Cargo.toml'} (package)" in labels


def test_create_backups_nested_no_collision(tmp_path):
    """Nested files sharing a basename get distinct backups (no clobbering)."""
    (tmp_path / "pkg_a").mkdir()
    (tmp_path / "pkg_b").mkdir()
    a = tmp_path / "pkg_a" / "package.xml"
    b = tmp_path / "pkg_b" / "package.xml"
    a.write_text("<version>1.0.0</version>", encoding="utf-8")
    b.write_text("<version>2.0.0</version>", encoding="utf-8")

    backups = release.create_backups([a, b])

    # Both originals are backed up to distinct files.
    assert len(backups) == 2
    assert len(set(backups.values())) == 2

    # Corrupt the originals, then restore and confirm each got its own content.
    a.write_text("CORRUPT", encoding="utf-8")
    b.write_text("CORRUPT", encoding="utf-8")
    release.restore_backups(backups)

    assert a.read_text() == "<version>1.0.0</version>"
    assert b.read_text() == "<version>2.0.0</version>"


# ============================================================================
# MAIN
# ============================================================================

if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"] + sys.argv[1:]))
