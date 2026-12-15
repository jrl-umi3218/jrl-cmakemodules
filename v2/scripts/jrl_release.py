#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "tomlkit",
#     "ruamel.yaml",
#     "rich",
#     "packaging",
#     "cmake-parser",
# ]
# ///

"""
# jrl_release.py

Version management script for multi-format projects. Keeps version strings in sync across all tracked files and automates the release process.

## Usage

> Requires [`uv`](https://docs.astral.sh/uv/) — it auto-installs dependencies via PEP 723 inline metadata.

```bash
uv run --no-project jrl_release.py [OPTIONS]
```

## Common Commands

```bash
# Check that all files agree on the current version
uv run --no-project jrl_release.py --check-version

# Bump version
uv run --no-project jrl_release.py --bump patch       # 1.0.0 -> 1.0.1
uv run --no-project jrl_release.py --bump minor       # 1.0.0 -> 1.1.0
uv run --no-project jrl_release.py --bump major       # 1.0.0 -> 2.0.0

# Set a specific version
uv run --no-project jrl_release.py --update-version 1.2.3

# Bump, commit and tag in one step
uv run --no-project jrl_release.py --bump patch --git-commit --git-tag
```

## Options

| Option | Description |
| :--- | :--- |
| `--root <PATH>` | Project root (default: cwd). |
| `--bump {major,minor,patch}` | Bump version component. |
| `--update-version <X.Y.Z>` | Set a specific version. |
| `--dry-run` | Show changes without writing files. |
| `--short` | Print only the version string. |
| `--output-format {text,json}` | Output format (default: text). |
| `--confirm` | Skip interactive prompts. |
| `--list-files` | List tracked files. |
| `--git-commit [MSG]` | Commit changes. Optional message (`{version}` placeholder). |
| `--git-tag [NAME]` | Create a tag. Optional name (`{version}` placeholder). |
| `--git-tag-message <MSG>` | Tag annotation (`{version}` placeholder). |
| `--sign-tag` | GPG-sign the tag (`git tag -s`). Needs a configured signing key. |
| `--push-tag` | Push the tag to the main repository. Only works with github for now. |
| `--git-archive` | Create a .tar.gz archive. |
| `--sign-archive` | GPG-sign the archive. Needs a configured signing key. |
| `--gh-release` | Create Github release. Needs a configured gh cli. |

**Git defaults**: commit `chore: bump version to {version}`, tag `v{version}`, tag message `Release version {version}`.

## Supported Files

| File | Key |
| :--- | :--- |
| `package.xml` | `<version> and <url>` tag |
| `pyproject.toml` | `project.version` and `project.urls` |
| `CHANGELOG.md` | First `## [X.Y.Z]` section (not Unreleased) |
| `pixi.toml` | `[workspace] version` and `[package] version` (pixi-build) |
| `pixi.lock` | Regenerated via `pixi list` |
| `Cargo.toml` | `[package] version` and `[workspace.package] version` |
| `Cargo.lock` | Regenerated via `cargo update --workspace` |
| `CITATION.cff` | `version` key |
| `recipe.yaml` (or `recipe/recipe.yaml`, `.yml`) | `context.version` and `package.version` (conda recipe) |
| `CMakeLists.txt` | `project(... VERSION X.Y.Z ... HOMEPAGE_URL ...)` |
| `debian/changelog` | `version = ...` |
| `conanfile.py` | `version = ...` |

> Requires `pixi` CLI if `pixi.lock` exists in the project root, and `cargo`
> if `Cargo.lock` does.

## Meta-packages

ROS meta-packages are handled automatically: every nested directory with a
`package.xml` is treated like the repository root — the full set of
supported files (`package.xml`, `pyproject.toml`, `CHANGELOG.md`, `pixi.toml`,
`Cargo.toml`, `CITATION.cff`, `recipe.yaml`, `CMakeLists.txt`, `debian/changelog`) is checked there too,
skipping any that don't exist in that nested directory.
Discovery skips hidden directories (`.git`, `.pixi`, `.venv`, …), git submodules,
and — honoring your `.gitignore` via `git check-ignore` — ignored dirs like
`build/` or `dist/`. All discovered files must agree on a single
version to bump version.
"""

import argparse
import datetime
import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from abc import ABC, abstractmethod
from collections import Counter
from pathlib import Path

import cmake_parser
import tomlkit
from packaging.version import InvalidVersion
from packaging.version import parse as parse_version
from rich import box
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.prompt import Confirm
from rich.table import Table
from rich.text import Text
from ruamel.yaml import YAML

# Ensure UTF-8 output so rich box-drawing and ✓/✗ symbols render on Windows.
# Prevents UnicodeEncodeError: 'charmap' codec can't encode characters.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

console = Console()

STYLE_INFO = "bold blue"
STYLE_SUCCESS = "green"
STYLE_SUCCESS_STRONG = "bold green"
STYLE_WARNING = "yellow"
STYLE_WARNING_STRONG = "bold yellow"
STYLE_ERROR = "red"
STYLE_ERROR_STRONG = "bold red"
STYLE_MUTED = "dim"
STYLE_OLD_VALUE = "red"
STYLE_NEW_VALUE = "green"
STYLE_UNCHANGED_VALUE = "dim"
STYLE_HIGHLIGHT = "cyan"

GITHUB_URL = "https://github.com/"


class VersionNotPresent(Exception):
    """Raised when a file exists but has no version field configured."""


class VersionDerived(VersionNotPresent):
    """Raised when a version field refers to another one instead of a value."""


class SectionNotPresent(VersionNotPresent):
    """Raised when the section holding the version field is absent."""


class VersionExtractor(ABC):
    def __init__(self, file_path: Path):
        self.file_path = file_path
        # Display label; discovery overrides it with a root-relative path.
        self.label = file_path.name

    @abstractmethod
    def get_version(self) -> str:
        pass

    @abstractmethod
    def update_version(self, new_version: str) -> None:
        pass

    def check_file_exists(self) -> bool:
        return self.file_path.exists()

    @property
    def id(self) -> tuple:
        """Unique identity of the tracked version field."""
        return (self.file_path,)

    @property
    def name(self) -> str:
        return self.file_path.name

    @property
    def path(self) -> str:
        return str(self.file_path)

    def get_url(self) -> str | None:
        return None

    def validate_url(self, url: str) -> str | None:
        if match := re.match(GITHUB_URL + r"[^/]+/[^/]+", url.strip("/").lower()):
            valid_url = match.group()
            console.print(
                f"[{STYLE_INFO}]Found url {valid_url} in '{self.file_path}'[/{STYLE_INFO}]"
            )
            return valid_url


class XmlVersionExtractor(VersionExtractor):
    def get_version(self) -> str:
        # Simple regex for package.xml to avoid parsing namespaces or losing comments
        with open(self.file_path, "r", encoding="utf-8") as f:
            content = f.read()
        match = re.search(r"<version>(.*?)</version>", content)
        if match:
            return match.group(1).strip()
        raise VersionNotPresent(f"No <version> tag found in {self.name}")

    def update_version(self, new_version: str) -> None:
        with open(self.file_path, "r", encoding="utf-8") as f:
            content = f.read()

        # Replace only the first occurrence which is standard for the package version
        new_content = re.sub(
            r"<version>(.*?)</version>",
            f"<version>{new_version}</version>",
            content,
            count=1,
        )

        with open(self.file_path, "w", encoding="utf-8") as f:
            f.write(new_content)

    def get_url(self) -> str | None:
        if not self.file_path.exists():
            return None
        with open(self.file_path, "r", encoding="utf-8") as f:
            content = f.read()
        for url in re.findall(r"<url[^>]*>(.*?)</url>", content, re.IGNORECASE):
            if valid_url := self.validate_url(url):
                return valid_url
        return None


class TomlVersionExtractor(VersionExtractor):
    def __init__(self, file_path: Path, keys: list[str]):
        super().__init__(file_path)
        self.keys = keys

    @property
    def id(self) -> tuple:
        # Several keys can be tracked in the same file (e.g. pixi.toml, Cargo.toml).
        return (self.file_path, tuple(self.keys))

    def get_version(self) -> str:
        with open(self.file_path, "r", encoding="utf-8") as f:
            data = tomlkit.load(f)

        value = data
        for key in self.keys:
            if key in value:
                value = value[key]
            else:
                # A missing section (e.g. no [package] in pixi.toml) is not an issue.
                error = VersionNotPresent if key == self.keys[-1] else SectionNotPresent
                raise error(f"Key '{'.'.join(self.keys)}' not found in {self.name}")

        # e.g. pixi-build `[package] version = { workspace = true }`,
        # or Cargo `version.workspace = true`
        if isinstance(value, dict) and value.get("workspace") is True:
            raise VersionDerived("Inherited from workspace.version")
        if isinstance(value, dict):
            raise VersionNotPresent(
                f"Key '{'.'.join(self.keys)}' in {self.name} is not a version string"
            )

        return str(value)

    def update_version(self, new_version: str) -> None:
        with open(self.file_path, "r", encoding="utf-8") as f:
            data = tomlkit.load(f)

        # Navigate to the key
        container = data
        for key in self.keys[:-1]:
            if key in container:
                container = container[key]
            else:
                raise ValueError(f"Key '{key}' not found in {self.name}")

        container[self.keys[-1]] = new_version

        with open(self.file_path, "w", encoding="utf-8") as f:
            tomlkit.dump(data, f)

    def get_url(self) -> str | None:
        if not self.file_path.exists():
            return None
        with open(self.file_path, "r", encoding="utf-8") as f:
            data = tomlkit.load(f)
        if "project" in data and "urls" in data["project"]:
            for url in data["project"]["urls"].values():
                if valid_url := self.validate_url(url):
                    return valid_url
        return None


class YamlVersionExtractor(VersionExtractor):
    def __init__(self, file_path: Path, keys: list[str]):
        super().__init__(file_path)
        self.keys = keys
        self.yaml = YAML()
        self.yaml.preserve_quotes = True
        # Keep sequences indented under their key, as in conda recipes.
        self.yaml.indent(mapping=2, sequence=4, offset=2)

    @property
    def id(self) -> tuple:
        return (self.file_path, tuple(self.keys))

    def get_version(self) -> str:
        with open(self.file_path, "r", encoding="utf-8") as f:
            data = self.yaml.load(f)

        value = data
        for key in self.keys:
            if key in value:
                value = value[key]
            else:
                # A missing section (e.g. no [package] in pixi.toml) is not an issue.
                error = VersionNotPresent if key == self.keys[-1] else SectionNotPresent
                raise error(f"Key '{'.'.join(self.keys)}' not found in {self.name}")

        # e.g. conda recipe `package.version: ${{ version }}`
        if "${{" in str(value):
            raise VersionDerived(f"Templated: {value}")

        return str(value)

    def update_version(self, new_version: str) -> None:
        with open(self.file_path, "r", encoding="utf-8") as f:
            data = self.yaml.load(f)

        container = data
        for key in self.keys[:-1]:
            container = container[key]

        container[self.keys[-1]] = new_version

        with open(self.file_path, "w", encoding="utf-8") as f:
            self.yaml.dump(data, f)


class ConanfileVersionExtractor(VersionExtractor):
    def get_version(self) -> str:
        content = self.file_path.read_text()
        if match := re.search(r'\s*version\s*=\s*["\']([^"\']+)["\']', content):
            return match.group(1)
        raise VersionNotPresent(f"Version not found in {self.name}")

    def update_version(self, new_version: str) -> None:
        pattern = re.compile(r'(\s*version\s*=\s*["\'])([^"\']+)(["\'])')
        content = self.file_path.read_text()
        if not pattern.search(content):
            raise VersionNotPresent(f"Version not found in {self.name}")
        new_content, _count = pattern.subn(
            lambda m: f"{m.group(1)}{new_version}{m.group(3)}", content, count=1
        )
        self.file_path.write_text(new_content)


class CMakeListsVersionExtractor(VersionExtractor):
    """Specialized extractor for CMakeLists.txt that uses cmake-parser
    and handles both direct VERSION and variables (e.g., from package.xml)."""

    def get_version(self) -> str:
        with open(self.file_path, "r", encoding="utf-8") as f:
            content = f.read()

        try:
            # Parse the CMakeLists.txt file
            tree = cmake_parser.parse(content)

            fallback_version = None
            project_version = None

            # Walk through all commands
            for node in tree:
                if hasattr(node, "name"):
                    # Look for set(PROJECT_VERSION "...")
                    if node.name.lower() == "set":
                        args = self._get_command_args(node)
                        if len(args) >= 2 and args[0] == "PROJECT_VERSION":
                            # Remove quotes from version string
                            fallback_version = args[1].strip('"')

                    # Look for project(...VERSION ...)
                    elif node.name.lower() == "project":
                        args = self._get_command_args(node)
                        # Find VERSION keyword
                        try:
                            version_idx = args.index("VERSION")
                            if version_idx + 1 < len(args):
                                ver = args[version_idx + 1]
                                # Check if it's a variable reference
                                if not ver.startswith("${"):
                                    project_version = ver.strip('"')
                        except ValueError:
                            pass

            # If project() uses a variable, return fallback
            if fallback_version and not project_version:
                return fallback_version

            # If project() has a literal version, use that
            if project_version:
                return project_version

        except Exception:  # noqa: BLE001, S110
            pass  # cmake-parser failed, fall back to regex

        return self._get_version_regex(content)

    def get_url(self) -> str | None:
        if not self.file_path.exists():
            return None
        with open(self.file_path, "r", encoding="utf-8") as f:
            content = f.read()
        if match := re.search(r'HOMEPAGE_URL\s+"([^"]+)"', content):
            return self.validate_url(match.group(1))
        return None

    def _get_command_args(self, node) -> list[str]:
        """Extract arguments from a cmake command node."""
        args = []
        if hasattr(node, "body"):
            for item in node.body:
                if hasattr(item, "contents"):
                    args.append(item.contents)
        return args

    def _get_version_regex(self, content: str) -> str:
        """Fallback regex-based version extraction."""
        # Finds set(PROJECT_VERSION "X.Y.Z") or set(PROJECT_VERSION X.Y.Z)
        fallback_pattern = re.compile(
            r'set\s*\(\s*PROJECT_VERSION\s+"?([0-9]+\.[0-9]+\.[0-9]+)"?\s*\)',
            re.MULTILINE,
        )
        fallback_match = fallback_pattern.search(content)

        # Also check if project() uses a literal version or variable
        project_pattern = re.compile(
            r'project\s*\([^)]*VERSION\s+"?([\d.]+|\$\{[^}]+\})"?', re.MULTILINE
        )
        project_match = project_pattern.search(content)

        # If project() uses a variable, use the fallback version
        if project_match and project_match.group(1).startswith("${"):
            if fallback_match:
                return fallback_match.group(1)
            raise VersionNotPresent(
                f"{self.name} reads version from variable {project_match.group(1)}, no fallback found"
            )

        # If project() uses a literal, return it
        if project_match and not project_match.group(1).startswith("${"):
            return project_match.group(1)

        raise VersionNotPresent(f"No version found in {self.name}")

    def update_version(self, new_version: str) -> None:
        with open(self.file_path, "r", encoding="utf-8") as f:
            content = f.read()

        # 1. Update fallback version: matches set(PROJECT_VERSION 1.2.3) or set(PROJECT_VERSION "1.2.3")
        #    Always replaces it without quotes: set(PROJECT_VERSION 1.2.3)
        fallback_pattern = re.compile(
            r'(set\s*\(\s*PROJECT_VERSION\s+)"?([0-9]+\.[0-9]+\.[0-9]+)"?\s*\)',
            re.MULTILINE,
        )

        def repl_fallback(match):
            return f"{match.group(1)}{new_version})"

        content = fallback_pattern.sub(repl_fallback, content, count=1)

        # 2. Update literal version in project(): matches VERSION 1.2.3 or VERSION "1.2.3"
        #    Always replaces it without quotes: VERSION 1.2.3
        project_pattern = re.compile(
            r'(project\s*\([^)]*VERSION\s+)"?([\d.]+)"?', re.MULTILINE
        )

        def repl_project(match):
            return f"{match.group(1)}{new_version}"

        content = project_pattern.sub(repl_project, content, count=1)

        with open(self.file_path, "w", encoding="utf-8") as f:
            f.write(content)


class DebianChangelogVersionExtractor(VersionExtractor):
    """Specialized extractor for debian/changelog files.

    Expects standard format: package (version) distribution; urgency=...
    """

    @property
    def name(self) -> str:
        return "debian/changelog"

    def get_version(self) -> str:
        """Extracts and returns the clean upstream version string (omitting the Debian suffix)."""
        with open(self.file_path, "r", encoding="utf-8") as f:
            first_line = f.readline()

        if not first_line:
            raise VersionNotPresent(f"Changelog file {self.name} is empty")

        match = re.match(r"^[a-zA-Z0-9.+_-]+\s+\(([^)]+)\)", first_line)
        if match:
            full_version = match.group(1)
            # Splits on '-' or '~' to strip the packaging revision (e.g., '1.3.3-1debian1' -> '1.3.3')
            return re.split(r"[-~]", full_version)[0]

        raise VersionNotPresent(
            f"Could not parse Debian version from first line of {self.name}"
        )

    def _get_raw_full_version(self) -> str:
        """Internal helper to get the un-stripped full version string with its suffix."""
        with open(self.file_path, "r", encoding="utf-8") as f:
            first_line = f.readline()
        match = re.match(r"^[a-zA-Z0-9.+_-]+\s+\(([^)]+)\)", first_line)
        return match.group(1) if match else ""

    def update_version(self, new_version: str) -> None:
        # Compare core upstream versions safely to avoid duplicate entries
        try:
            if self.get_version() == re.split(r"[-~]", new_version)[0]:
                return  # Skip adding a duplicate entry
        except VersionNotPresent:
            pass

        # Grab the raw full version string to parse its suffix before reading full file
        try:
            current_full_version = self._get_raw_full_version()
        except Exception:  # noqa: BLE001
            current_full_version = ""

        with open(self.file_path, "r", encoding="utf-8") as f:
            content = f.read()

        # Parse the first line to reuse metadata
        first_line = content.splitlines()[0] if content.strip() else ""
        match = re.match(
            r"^([a-zA-Z0-9.+_-]+)\s+\([^)]+\)\s+([^;]+);\s*(urgency=\w+)",
            first_line,
        )

        if match:
            package_name = match.group(1)
            distribution = match.group(2).strip()
            urgency = match.group(3)
        else:
            package_name = "package"
            distribution = "unstable"
            urgency = "urgency=medium"

        # Determine the final version string to write, preserving the suffix
        new_upstream = re.split(r"[-~]", new_version)[0]
        if "-" in new_version or "~" in new_version:
            formatted_version = new_version
        elif current_full_version and (
            "-" in current_full_version or "~" in current_full_version
        ):
            suffix_match = re.search(r"([-~].*)$", current_full_version)
            suffix = suffix_match.group(1) if suffix_match else "-1"
            formatted_version = f"{new_upstream}{suffix}"
        else:
            formatted_version = f"{new_upstream}-1"

        # Fetch maintainer details
        repo_dir = self.file_path.parent
        name_ok, git_name = run_git_command(["config", "user.name"], cwd=repo_dir)
        email_ok, git_email = run_git_command(["config", "user.email"], cwd=repo_dir)

        if name_ok and email_ok:
            maintainer = f"{git_name} <{git_email}>"
        else:
            maintainer = "Maintainer <maintainer@example.com>"

        # Format RFC 5322 timestamp
        now = datetime.datetime.now(datetime.timezone.utc).astimezone()
        debian_date = now.strftime("%a, %d %b %Y %H:%M:%S %z")

        # Write out using the compliant version with the preserved suffix
        new_entry = (
            f"{package_name} ({formatted_version}) {distribution}; {urgency}\n\n"
            f"  * New release: version {new_upstream}\n\n"
            f" -- {maintainer}  {debian_date}\n\n"
        )

        updated_content = new_entry + content

        with open(self.file_path, "w", encoding="utf-8") as f:
            f.write(updated_content)


class ChangelogVersionExtractor(VersionExtractor):
    def __init__(self, file_path: Path, pattern: str = ""):
        super().__init__(file_path)

    def get_version(self) -> str:
        with open(self.file_path, "r", encoding="utf-8") as f:
            content = f.read()

        # Look for ## [Version]
        matches = re.findall(r"^## \[(.*?)\]", content, re.MULTILINE)
        for version in matches:
            if version.lower() != "unreleased":
                return version
        raise VersionNotPresent(f"No released version found in {self.name}")

    def update_version(self, new_version: str) -> None:
        with open(self.file_path, "r", encoding="utf-8") as f:
            content = f.read()

        today = datetime.date.today().isoformat()  # noqa: DTZ011

        # Insert new release section

        pattern = r"^## \[Unreleased\]"
        if not re.search(pattern, content, re.MULTILINE):
            console.print(
                f"[{STYLE_WARNING}]Warning: Could not find '## [Unreleased]' in CHANGELOG.md. Skipping update.[/{STYLE_WARNING}]"
            )
            return

        replacement = f"## [Unreleased]\n\n## [{new_version}] - {today}"

        new_content = re.sub(pattern, replacement, content, count=1, flags=re.MULTILINE)

        # Add new release link and update unreleased link

        pattern = r"^\[Unreleased\]: (https://.+)/(v.+)\.\.\.HEAD$"

        if match := re.search(pattern, new_content, re.MULTILINE):
            url, old_version = match.groups()
            replacement = f"[Unreleased]: {url}/v{new_version}...HEAD\n[{new_version}]: {url}/{old_version}...v{new_version}"
            new_content = re.sub(pattern, replacement, new_content, flags=re.MULTILINE)
        else:
            console.print(
                f"[{STYLE_WARNING}]Warning: Link definitions in CHANGELOG.md can't be updated automatically.[/{STYLE_WARNING}]"
            )

        with open(self.file_path, "w", encoding="utf-8") as f:
            f.write(new_content)

        console.print(f"[{STYLE_INFO}]Updated CHANGELOG.md.[/{STYLE_INFO}]")


def git_ignored_abs_dirs(repo_dir: Path) -> set:
    """Absolute paths of git-ignored directories for the repo containing ``repo_dir``.

    Runs ``git ls-files --directory`` from ``repo_dir`` so git resolves the
    enclosing repository itself; paths are reported relative to ``repo_dir`` and
    resolved to absolute Paths. Empty when ``repo_dir`` is not inside a repo.

    Used to prune ignored dirs (e.g. build/, output/) during discovery instead
    of walking into them.
    """
    try:
        result = subprocess.run(
            [
                "git",
                "ls-files",
                "--others",
                "--ignored",
                "--exclude-standard",
                "--directory",
                "-z",
            ],
            check=False,
            cwd=repo_dir,
            capture_output=True,
            text=True,
        )
    except (FileNotFoundError, OSError):
        return set()

    if result.returncode != 0:
        return set()

    return {
        (repo_dir / entry.rstrip("/")).resolve()
        for entry in result.stdout.split("\0")
        if entry
    }


def drop_git_ignored(root_dir: Path, paths: list[Path]) -> list[Path]:
    """Drop paths that git ignores, honoring each path's own enclosing repo.

    Candidates may live in independent nested git repositories even when
    ``root_dir`` is not itself a repo (e.g. a plain folder holding several
    checkouts). Anchoring a single ``git check-ignore`` at ``root_dir`` would
    then bail out entirely and leak ignored build trees like ``output/`` into
    the results. Instead, resolve the repository that actually contains each
    candidate and run ``git check-ignore`` there. Paths outside any repo are
    always kept.
    """
    if not paths:
        return paths

    # Group candidates by the git repo top-level that contains them.
    groups: dict[Path, list[Path]] = {}
    for p in paths:
        ok, top = run_git_command(["rev-parse", "--show-toplevel"], p.parent)
        if not ok or not top:
            continue  # not inside any repo -> always kept
        groups.setdefault(Path(top).resolve(), []).append(p)

    ignored: set = set()
    for top_path, repo_paths in groups.items():
        rel = [str(p.resolve().relative_to(top_path)) for p in repo_paths]
        try:
            result = subprocess.run(
                ["git", "check-ignore", "-z", "--stdin"],
                check=False,
                cwd=top_path,
                input="\0".join(rel) + "\0",
                capture_output=True,
                text=True,
            )
        except (FileNotFoundError, OSError):
            continue  # keep this repo's candidates on git failure

        # 0 = some ignored, 1 = none ignored; anything else is an error, keep all.
        if result.returncode not in (0, 1):
            continue

        ignored_rel = {chunk for chunk in result.stdout.split("\0") if chunk}
        ignored.update(p for p, r in zip(repo_paths, rel) if r in ignored_rel)

    return [p for p in paths if p not in ignored]


def git_submodule_dirs(root_dir: Path) -> set:
    """Absolute paths of git submodule working trees (empty outside a git repo)."""
    ok, top = run_git_command(["rev-parse", "--show-toplevel"], root_dir)
    if not ok or not top:
        return set()
    top = Path(top)

    ok, out = run_git_command(
        ["config", "--file", ".gitmodules", "-z", "--get-regexp", "path"], top
    )
    if not ok or not out:
        return set()

    dirs = set()
    for record in out.split("\0"):
        key, _, value = record.partition("\n")
        if key.endswith(".path") and value:
            dirs.add((top / value).resolve())
    return dirs


def drop_submodules(root_dir: Path, paths: list[Path]) -> list[Path]:
    """Drop paths inside git submodules (they are versioned independently)."""
    if not paths:
        return paths
    subdirs = git_submodule_dirs(root_dir)
    if not subdirs:
        return paths
    kept = []
    for p in paths:
        resolved = p.resolve()
        if any(resolved == s or s in resolved.parents for s in subdirs):
            continue
        kept.append(p)
    return kept


def discover_package_roots(root_dir: Path) -> list[Path]:
    """Discover nested ROS package roots (dirs with a package.xml, root excluded).

    Skips hidden directories (.git, .pixi, ...), git submodules, and — inside a
    git repo — anything git ignores (.gitignore, global excludes), like `fd`.

    Hidden and ignored directories are pruned during the walk so we never
    descend into large trees like `.venv` or `build/`. Nested repositories are
    handled too: each one's ignore rules are learned when its top-level is
    reached, so an ignored `output/` build tree is pruned even when `root_dir`
    itself is not a git repo.
    """
    # Seed from root_dir's own repo (covers root being, or living inside, a repo).
    ignored_abs = git_ignored_abs_dirs(root_dir)
    candidates = []
    for dirpath, dirnames, filenames in os.walk(root_dir):
        current = Path(dirpath)
        # A nested repo brings its own .gitignore; learn what it ignores before
        # descending, so its build trees are pruned regardless of root_dir.
        if current != root_dir and (current / ".git").exists():
            ignored_abs |= git_ignored_abs_dirs(current)
        kept = []
        for d in dirnames:
            if d.startswith("."):
                continue
            if ignored_abs and (current / d).resolve() in ignored_abs:
                continue
            kept.append(d)
        dirnames[:] = kept
        if current != root_dir and "package.xml" in filenames:
            candidates.append(current / "package.xml")
    candidates = drop_git_ignored(root_dir, candidates)
    candidates = drop_submodules(root_dir, candidates)
    return sorted({package_xml.parent for package_xml in candidates})


def find_recipe(root_dir: Path) -> Path:
    """Conda recipe at the first location pixi-build searches (default: recipe.yaml)."""
    candidates = [
        root_dir / name
        for name in (
            "recipe.yaml",
            "recipe.yml",
            "recipe/recipe.yaml",
            "recipe/recipe.yml",
        )
    ]
    return next((path for path in candidates if path.exists()), candidates[0])


def build_root_checks(root_dir: Path) -> list[VersionExtractor]:
    """Build the version extractors tracked at the repository root."""
    return [
        XmlVersionExtractor(root_dir / "package.xml"),
        TomlVersionExtractor(root_dir / "pyproject.toml", ["project", "version"]),
        ChangelogVersionExtractor(root_dir / "CHANGELOG.md", r""),
        TomlVersionExtractor(root_dir / "pixi.toml", ["workspace", "version"]),
        TomlVersionExtractor(root_dir / "pixi.toml", ["package", "version"]),
        TomlVersionExtractor(root_dir / "Cargo.toml", ["package", "version"]),
        TomlVersionExtractor(
            root_dir / "Cargo.toml", ["workspace", "package", "version"]
        ),
        YamlVersionExtractor(root_dir / "CITATION.cff", ["version"]),
        YamlVersionExtractor(find_recipe(root_dir), ["context", "version"]),
        YamlVersionExtractor(find_recipe(root_dir), ["package", "version"]),
        CMakeListsVersionExtractor(root_dir / "CMakeLists.txt"),
        DebianChangelogVersionExtractor(root_dir / "debian/changelog"),
        ConanfileVersionExtractor(root_dir / "conanfile.py"),
    ]


def collect_version_checks(root_dir: Path) -> list[VersionExtractor]:
    """Root checks plus the same set of checks for each nested package.

    Each nested package is treated exactly like the repository root: the same
    file/key combinations are checked, and any that don't exist in the nested
    package directory are simply skipped (VersionExtractor.check_file_exists()).
    """
    checks = list(build_root_checks(root_dir))
    seen_ids = {check.id for check in checks}

    for package_root in discover_package_roots(root_dir):
        for check in build_root_checks(package_root):
            if check.id in seen_ids:
                continue
            checks.append(check)
            seen_ids.add(check.id)

    # Label nested files by their relative path so identical basenames stay distinct.
    checks_per_file = Counter(check.file_path for check in checks)
    for check in checks:
        try:
            check.label = str(check.file_path.relative_to(root_dir))
        except ValueError:
            check.label = check.file_path.name
        # A file tracking several version fields (e.g. pixi.toml, Cargo.toml,
        # recipe.yaml) gets its table appended so each field stays distinct.
        if checks_per_file[check.file_path] > 1:
            section = ".".join(check.keys[:-1])
            check.label += f" ({section})"  # [...] would be rich markup

    return checks


def validate_semver(version: str) -> str:
    try:
        parsed = parse_version(version)
        return str(parsed)
    except InvalidVersion:
        raise argparse.ArgumentTypeError(
            f"'{version}' is not a valid Semantic Version."
        )


def parse_semver(version: str) -> tuple[int, int, int]:
    """Parse a semantic version string into major, minor, patch components."""
    match = re.match(r"^(\d+)\.(\d+)\.(\d+)$", version.strip())
    if not match:
        raise ValueError(f"Invalid semver format: {version}")
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def bump_version(version: str, bump_type: str) -> str:
    """Bump a semantic version by major, minor, or patch."""
    major, minor, patch = parse_semver(version)

    if bump_type == "major":
        return f"{major + 1}.0.0"
    elif bump_type == "minor":
        return f"{major}.{minor + 1}.0"
    elif bump_type == "patch":
        return f"{major}.{minor}.{patch + 1}"
    else:
        raise ValueError(f"Invalid bump type: {bump_type}")


def collect_versions(
    checks: list[VersionExtractor],
) -> tuple[set, list[str]]:
    """Collect distinct versions and parse errors across all files. No console output."""
    versions: set = set()
    errors: list[str] = []
    for check in checks:
        if check.check_file_exists():
            try:
                versions.add(check.get_version())
            except VersionNotPresent:
                pass  # file exists but has no version configured; skip
            except Exception as e:  # noqa: BLE001
                errors.append(f"{check.label}: {e}")
    return versions, errors


def report_version_problems(versions: set, errors: list[str]) -> None:
    """Print parse warnings and version-mismatch errors from collect_versions()."""
    if errors:
        console.print(
            f"[{STYLE_WARNING}]Warning: Failed to parse version from some files:[/{STYLE_WARNING}]"
        )
        for error in errors:
            console.print(f"  [{STYLE_MUTED}]• {error}[/{STYLE_MUTED}]")

    if len(versions) > 1:
        console.print(
            f"[{STYLE_INFO}]Tip:[/{STYLE_INFO}] use --update-version X.Y.Z to set a single version across all files."
        )
        console.print(
            f"[{STYLE_ERROR}]Error: version mismatch — multiple versions found: "
            f"{', '.join(sorted(versions))}[/{STYLE_ERROR}]"
        )
    elif not versions:
        console.print(
            f"[{STYLE_ERROR}]Error: No version found in any files.[/{STYLE_ERROR}]"
        )


def get_current_version(checks: list[VersionExtractor]) -> str | None:
    """Consensus version across all files, reporting any problems."""
    versions, errors = collect_versions(checks)
    report_version_problems(versions, errors)
    return next(iter(versions)) if len(versions) == 1 else None


def infer_change_type(
    old_version: str, new_version: str, bump_type: str | None = None
) -> str:
    """Infer change type label (major/minor/patch/custom)."""
    if bump_type in {"major", "minor", "patch"}:
        return bump_type

    try:
        old_major, old_minor, old_patch = parse_semver(old_version)
        new_major, new_minor, new_patch = parse_semver(new_version)
    except ValueError:
        return "custom"

    if new_major != old_major:
        return "major"
    if new_minor != old_minor:
        return "minor"
    if new_patch != old_patch:
        return "patch"
    return "no-change"


def show_version_diff(
    old_version: str, new_version: str, bump_type: str | None = None
) -> None:
    """Display a visual diff between old and new versions."""
    old_parts = old_version.split(".")
    new_parts = new_version.split(".")

    # Build colored versions with highlights on changed parts
    old_colored_parts = []
    new_colored_parts = []

    for old, new in zip(old_parts, new_parts):
        if old != new:
            old_colored_parts.append(f"[{STYLE_OLD_VALUE}]{old}[/{STYLE_OLD_VALUE}]")
            new_colored_parts.append(f"[{STYLE_NEW_VALUE}]{new}[/{STYLE_NEW_VALUE}]")
        else:
            old_colored_parts.append(
                f"[{STYLE_UNCHANGED_VALUE}]{old}[/{STYLE_UNCHANGED_VALUE}]"
            )
            new_colored_parts.append(
                f"[{STYLE_UNCHANGED_VALUE}]{new}[/{STYLE_UNCHANGED_VALUE}]"
            )

    old_colored = ".".join(old_colored_parts)
    new_colored = ".".join(new_colored_parts)

    change_type = infer_change_type(old_version, new_version, bump_type)

    panel = Panel(
        f"[bold]{old_colored} → {new_colored}[/bold]",
        title=f"[{STYLE_WARNING_STRONG}]Version Change ({change_type})[/{STYLE_WARNING_STRONG}]",
        border_style=STYLE_WARNING,
        expand=False,
    )
    console.print(panel)


def validate_version_progression(
    old_version: str, new_version: str, bump_type: str
) -> None:
    """Validate and warn about unusual version progressions."""
    try:
        old_major, old_minor, old_patch = parse_semver(old_version)
        new_major, new_minor, new_patch = parse_semver(new_version)
    except ValueError:
        return  # Can't validate non-semver

    warnings = []

    # Check for skipped versions
    if bump_type == "major":
        if new_major != old_major + 1:
            warnings.append(
                f"Major version jump: {old_major} → {new_major} (skipping versions)"
            )
    elif bump_type == "minor":
        if new_major != old_major:
            warnings.append(
                f"Major version changed during minor bump: {old_major} → {new_major}"
            )
        elif new_minor != old_minor + 1:
            warnings.append(
                f"Minor version jump: {old_minor} → {new_minor} (skipping versions)"
            )
    elif bump_type == "patch":
        if new_major != old_major:
            warnings.append(
                f"Major version changed during patch bump: {old_major} → {new_major}"
            )
        elif new_minor != old_minor:
            warnings.append(
                f"Minor version changed during patch bump: {old_minor} → {new_minor}"
            )
        elif new_patch != old_patch + 1:
            warnings.append(
                f"Patch version jump: {old_patch} → {new_patch} (skipping versions)"
            )

    # Check for backward version
    if (new_major, new_minor, new_patch) <= (old_major, old_minor, old_patch):
        warnings.append("New version is not greater than old version")

    if warnings:
        console.print(
            f"[{STYLE_WARNING_STRONG}]⚠ Version Progression Warnings:[/{STYLE_WARNING_STRONG}]"
        )
        for warning in warnings:
            console.print(f"  [{STYLE_WARNING}]• {warning}[/{STYLE_WARNING}]")
        console.print()


def run_git_command(args: list[str], cwd: Path) -> tuple[bool, str]:
    """Run a git command and return (success, output)."""
    try:
        result = subprocess.run(
            ["git"] + args,
            check=False,
            cwd=cwd,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            return False, result.stderr.strip()
        return True, result.stdout.strip()
    except subprocess.CalledProcessError as e:
        return False, e.stderr or ""
    except FileNotFoundError:
        return False, "git command not found"


def git_commit_version(
    root_dir: Path,
    version: str,
    auto_confirm: bool,
    custom_message: str | None = None,
    files_to_stage: list[str] | None = None,
) -> bool:
    """Commit version changes to git."""
    success, _ = run_git_command(["rev-parse", "--git-dir"], root_dir)
    if not success:
        console.print(
            f"[{STYLE_WARNING}]Not a git repository, skipping git commit.[/{STYLE_WARNING}]"
        )
        return False

    _, status_output = run_git_command(["status", "--porcelain"], root_dir)
    if not status_output:
        console.print(f"[{STYLE_WARNING}]No changes to commit.[/{STYLE_WARNING}]")
        return False

    commit_message = (
        custom_message.format(version=version)
        if custom_message
        else f"chore: bump version to {version}"
    )

    if not auto_confirm:
        confirmed = Confirm.ask(
            f"[bold]Commit changes with message: '{commit_message}'?[/bold]",
            default=True,
        )
        if not confirmed:
            console.print(f"[{STYLE_WARNING}]Git commit skipped.[/{STYLE_WARNING}]")
            return False

    if files_to_stage:
        rel_paths = [str(Path(p).relative_to(root_dir)) for p in files_to_stage]
        console.print(f"[{STYLE_MUTED}]$ git add {' '.join(rel_paths)}[/{STYLE_MUTED}]")
        run_git_command(["add"] + files_to_stage, root_dir)
    else:
        console.print(f"[{STYLE_MUTED}]$ git add -u[/{STYLE_MUTED}]")
        run_git_command(["add", "-u"], root_dir)

    console.print(f"[{STYLE_MUTED}]$ git commit -m '{commit_message}'[/{STYLE_MUTED}]")
    success, output = run_git_command(["commit", "-m", commit_message], root_dir)
    if success:
        console.print(
            f"[{STYLE_SUCCESS}]✓ Committed changes: {commit_message}[/{STYLE_SUCCESS}]"
        )
        return True
    else:
        console.print(f"[{STYLE_ERROR}]Failed to commit: {output}[/{STYLE_ERROR}]")
        return False


def git_tag_version(
    root_dir: Path,
    version: str,
    auto_confirm: bool,
    custom_tag_name: str | None = None,
    custom_tag_message: str | None = None,
    sign: bool = False,
) -> tuple[bool, str]:
    """Create a git tag for the version.

    When ``sign`` is True the tag is GPG-signed (``git tag -s``); otherwise an
    annotated tag is created (``git tag -a``).
    """
    success, _ = run_git_command(["rev-parse", "--git-dir"], root_dir)
    if not success:
        console.print(
            f"[{STYLE_WARNING}]Not a git repository, skipping git tag.[/{STYLE_WARNING}]"
        )
        return False, ""

    tag_name = (
        custom_tag_name.format(version=version) if custom_tag_name else f"v{version}"
    )
    tag_message = (
        custom_tag_message.format(version=version)
        if custom_tag_message
        else f"Release version {version}"
    )

    success, _ = run_git_command(["rev-parse", tag_name], root_dir)
    if success:
        console.print(
            f"[{STYLE_WARNING}]Tag {tag_name} already exists.[/{STYLE_WARNING}]"
        )
        return False, ""

    if not auto_confirm:
        confirmed = Confirm.ask(
            f"[bold]Create git tag '{tag_name}'?[/bold]", default=True
        )
        if not confirmed:
            console.print(f"[{STYLE_WARNING}]Git tag skipped.[/{STYLE_WARNING}]")
            return False

    tag_flag = "-s" if sign else "-a"
    console.print(
        f"[{STYLE_MUTED}]$ git tag {tag_flag} {tag_name} -m '{tag_message}'[/{STYLE_MUTED}]"
    )
    success, output = run_git_command(
        ["tag", tag_flag, tag_name, "-m", tag_message], root_dir
    )
    if success:
        console.print(f"[{STYLE_SUCCESS}]✓ Created tag: {tag_name}[/{STYLE_SUCCESS}]")
        return True, tag_name
    else:
        console.print(f"[{STYLE_ERROR}]Failed to create tag: {output}[/{STYLE_ERROR}]")
        return False, ""


def push_tag(root_dir: Path, tag_name: str, project_url: str) -> bool:
    url = project_url.replace(GITHUB_URL, "git@github.com:")
    git_args = ["push", url, tag_name]
    console.print(f"[{STYLE_MUTED}]$ git {' '.join(git_args)}")
    success, output = run_git_command(git_args, cwd=root_dir)
    if success:
        console.print(f"[{STYLE_SUCCESS}]✓ Pushed tag: {tag_name}[/{STYLE_SUCCESS}]")
    else:
        console.print(f"[{STYLE_ERROR}]Failed to push tag: {output}[/{STYLE_ERROR}]")
    return success


def git_archive(
    root_dir: Path, archive_name: str, tag_name: str, sign: bool = False
) -> bool:
    """Create a .tar.gz archive from git for the version.

    When ``sign`` is True, a detached GPG .tar.gz.sig file is added.
    """
    git_args = ["archive", "--format", "tgz", "--output", archive_name, tag_name]
    console.print(f"[{STYLE_MUTED}]$ git {' '.join(git_args)}")
    success, output = run_git_command(git_args, cwd=root_dir)
    if not success:
        console.print(
            f"[{STYLE_ERROR}]Failed to create archive: {output}[/{STYLE_ERROR}]"
        )
        return False

    if sign:
        call = [
            "gpg",
            "--detach-sign",
            "--armor",
            "-o",
            f"{archive_name}.sig",
            archive_name,
        ]
        console.print(f"[{STYLE_MUTED}]$ {' '.join(call)}")
        result = subprocess.run(
            call, check=False, cwd=root_dir, capture_output=True, text=True
        )
        if result.returncode != 0:
            console.print(
                f"[{STYLE_ERROR}]Failed to sign archive: {result.stderr}[/{STYLE_ERROR}]"
            )
            return False

    return True


def gh_release(
    root_dir: Path,
    target_version: str,
    project_url: str,
    archive_name: str | None = None,
    sign: bool = False,
    dry_run: bool = False,
) -> tuple[bool, str]:
    """Create a github release and return (success, output)."""

    title = f"Release v{target_version}"
    repo = project_url.removeprefix(GITHUB_URL)
    call = ["gh", "release", "create", "--title", title, "--repo", repo]

    # include latest release notes
    changelog = root_dir / "CHANGELOG.md"
    if changelog.is_file():
        notes = changelog.read_text().split("\n## ")
        if len(notes) >= 3:  # 0: header, 1: unreleased, 2: latest
            today = datetime.date.today().isoformat()  # noqa: DTZ011
            call = [
                *call,
                "--notes",
                notes[1].replace("[Unreleased]", f"[{target_version}] - {today}")
                if dry_run
                else notes[2],
            ]
        else:
            console.print(
                f"[{STYLE_WARNING}]Warning: No release notes available in CHANGELOG.md yet.[/{STYLE_WARNING}]"
            )

    call = [*call, f"v{target_version}"]

    # include .tar.gz archive and .tar.gz.sig signature
    if archive_name is not None:
        call = [*call, archive_name]
        if sign:
            call = [*call, f"{archive_name}.sig"]

    print_call = "$ '" + "' '".join(c.replace("'", "\\'") for c in call) + "'"
    if dry_run:
        return True, print_call

    console.print(f"[{STYLE_MUTED}]$ {print_call}")
    try:
        result = subprocess.run(
            call, check=False, cwd=root_dir, capture_output=True, text=True
        )
        if result.returncode != 0:
            return False, result.stderr.strip()
        return True, result.stdout.strip()
    except subprocess.CalledProcessError as e:
        return False, e.stderr or ""


def update_lock_file(
    root_dir: Path,
    lock_name: str,
    command: list[str],
    install_url: str,
    dry_run: bool = False,
    backups: dict[Path, Path] | None = None,
) -> str | None:
    """Regenerate a lock file by running `command` in root_dir.

    The lock file is added to `backups` before being rewritten, so a later
    failure restores it. Returns the path to the lock file if it exists (and
    so is, or in dry run would be, regenerated), None otherwise.
    """
    lock_path = root_dir / lock_name
    tool = command[0]
    cmd_str = " ".join(command)

    if not lock_path.exists():
        return None

    if dry_run:
        return str(lock_path)

    if backups is not None:
        backup_file(backups, lock_path)

    console.print(
        f"[{STYLE_INFO}]Running '{cmd_str}' to update {lock_name}...[/{STYLE_INFO}]"
    )
    try:
        result = subprocess.run(
            command,
            check=False,
            cwd=root_dir,
            timeout=60,
        )

        if result.returncode != 0:
            console.print(
                f"[{STYLE_ERROR}]Error: '{cmd_str}' returned non-zero exit code: {result.returncode}[/{STYLE_ERROR}]"
            )
            console.print(
                f"[{STYLE_ERROR}]Failed to update {lock_name}. Please ensure '{tool}' is installed.[/{STYLE_ERROR}]"
            )
            raise RuntimeError(f"'{cmd_str}' failed with exit code {result.returncode}")

    except subprocess.TimeoutExpired:
        console.print(
            f"[{STYLE_ERROR}]Error: '{cmd_str}' command timed out[/{STYLE_ERROR}]"
        )
        raise RuntimeError(f"'{cmd_str}' command timed out after 60 seconds")
    except FileNotFoundError:
        console.print(
            f"[{STYLE_ERROR}]Error: '{tool}' command not found[/{STYLE_ERROR}]"
        )
        console.print(
            f"[{STYLE_ERROR}]{lock_name} exists but '{tool}' executable is not available.[/{STYLE_ERROR}]"
        )
        console.print(
            f"[{STYLE_INFO}]Please install {tool}: {install_url}[/{STYLE_INFO}]"
        )
        raise RuntimeError(f"'{tool}' executable not found. Install from {install_url}")
    except Exception as e:
        console.print(
            f"[{STYLE_ERROR}]Error: Failed to run '{cmd_str}': {e}[/{STYLE_ERROR}]"
        )
        raise RuntimeError(f"Failed to run '{cmd_str}': {e}") from e

    console.print(
        f"[{STYLE_SUCCESS}]✓ Updated {lock_name} via '{cmd_str}'[/{STYLE_SUCCESS}]"
    )

    return str(lock_path)


def update_pixi_lock(
    root_dir: Path,
    dry_run: bool = False,
    backups: dict[Path, Path] | None = None,
) -> str | None:
    """Update pixi.lock file by running 'pixi list'.

    Returns the path to pixi.lock if it exists, None otherwise.
    """
    return update_lock_file(
        root_dir, "pixi.lock", ["pixi", "list"], "https://pixi.sh", dry_run, backups
    )


def update_cargo_lock(
    root_dir: Path,
    dry_run: bool = False,
    backups: dict[Path, Path] | None = None,
) -> str | None:
    """Update Cargo.lock file by running 'cargo update --workspace'.

    Only the workspace crates' own versions are refreshed, not dependencies.
    Returns the path to Cargo.lock if it exists, None otherwise.
    """
    return update_lock_file(
        root_dir,
        "Cargo.lock",
        ["cargo", "update", "--workspace"],
        "https://rustup.rs",
        dry_run,
        backups,
    )


def create_backups(file_paths: list[Path]) -> dict[Path, Path]:
    """Create backup copies of files in a temporary directory.

    Returns a mapping of original paths to backup paths.
    """
    backups: dict[Path, Path] = {}
    for file_path in file_paths:
        backup_file(backups, file_path)
    return backups


def backup_file(backups: dict[Path, Path], file_path: Path) -> None:
    """Add a backup copy of file_path to backups (no-op if missing or already there)."""
    # Deduplicate: a file may carry several tracked version fields.
    if file_path in backups or not file_path.exists():
        return

    if backups:
        temp_dir = next(iter(backups.values())).parent
    else:
        temp_dir = Path(tempfile.mkdtemp(prefix="release_backup_"))

    # Index-prefix the name so files sharing a basename don't collide.
    backup_path = temp_dir / f"{len(backups):04d}_{file_path.name}"
    shutil.copy2(file_path, backup_path)
    backups[file_path] = backup_path


def restore_backups(backups: dict[Path, Path]) -> None:
    """Restore files from backups and cleanup temporary directory."""
    if not backups:
        return

    # Get temp directory from first backup
    temp_dir = None
    for original_path, backup_path in backups.items():
        if backup_path.exists():
            shutil.copy2(backup_path, original_path)
            temp_dir = backup_path.parent

    # Clean up temp directory
    if temp_dir and temp_dir.exists():
        shutil.rmtree(temp_dir)


def cleanup_backups(backups: dict[Path, Path]) -> None:
    """Remove backup files without restoring."""
    if not backups:
        return

    # Get temp directory from first backup
    temp_dir = None
    for backup_path in backups.values():
        temp_dir = backup_path.parent
        break

    # Clean up temp directory
    if temp_dir and temp_dir.exists():
        shutil.rmtree(temp_dir)


def list_version_files(checks: list[VersionExtractor]) -> None:
    """List all files that are checked for versions."""
    table = Table(title="Version Files", box=box.ROUNDED)
    table.add_column("File", style="cyan")
    table.add_column("Path", style="dim")
    table.add_column("Exists", justify="center")
    table.add_column("Type", style="magenta")

    for check in checks:
        exists = (
            f"[{STYLE_SUCCESS}]✓[/{STYLE_SUCCESS}]"
            if check.check_file_exists()
            else f"[{STYLE_ERROR}]✗[/{STYLE_ERROR}]"
        )
        file_type = check.__class__.__name__.replace("VersionExtractor", "")
        table.add_row(check.label, str(check.file_path), exists, file_type)

    console.print(table)
    sys.exit(0)


def handle_check_version(checks: list[VersionExtractor], args) -> bool:
    """Handle the --check-version command.

    Returns True if all files agree on one version, False otherwise.
    """
    results = []
    versions_found = set()
    errors = False

    if not args.short:
        console.print(
            f"[{STYLE_INFO}]Checking versions in {args.root}...[/{STYLE_INFO}]"
        )

    for check in checks:
        result = {
            "file": check.label,
            "version": None,
            "status": "Unknown",
            "message": "",
        }

        if not check.check_file_exists():
            result["status"] = "Missing"
            result["message"] = "File not found"
        else:
            try:
                version = check.get_version()
                result["version"] = version
                result["status"] = "Found"
                versions_found.add(version)
            except SectionNotPresent:
                continue  # field not used in this file; don't report it
            except VersionDerived as e:
                result["status"] = "Derived"
                result["message"] = str(e)
            except VersionNotPresent as e:
                result["status"] = "Warning"
                result["message"] = str(e)
            except Exception as e:  # noqa: BLE001
                result["status"] = "Error"
                result["message"] = str(e)
                errors = True

        results.append(result)

    consensus_version = None
    if len(versions_found) == 1:
        consensus_version = next(iter(versions_found))
    elif len(versions_found) > 1:
        errors = True
        consensus_version = "MISMATCH"

    if args.output_format == "json":
        consistent = not errors and len(versions_found) == 1
        out_payload = {
            "consensus_version": consensus_version,
            "files": results,
            "consistent": consistent,
        }
        print(json.dumps(out_payload, indent=2))
        return consistent

    # Standard Rich table output
    table = Table(title="Version Check Summary", box=box.ROUNDED)
    table.add_column("File", style="cyan")
    table.add_column("Version", style="magenta")
    table.add_column("Status", justify="center")
    table.add_column("Details")

    for res in results:
        status_style = res["status"]
        if res["status"] == "Found":
            status_style = f"[{STYLE_SUCCESS}]Found[/{STYLE_SUCCESS}]"
        elif res["status"] == "Missing":
            status_style = f"[{STYLE_WARNING}]Missing[/{STYLE_WARNING}]"
        elif res["status"] == "Derived":
            status_style = f"[{STYLE_MUTED}]Derived[/{STYLE_MUTED}]"
        elif res["status"] == "Warning":
            status_style = f"[{STYLE_WARNING}]Warning[/{STYLE_WARNING}]"
        elif res["status"] == "Error":
            status_style = f"[{STYLE_ERROR}]Error[/{STYLE_ERROR}]"

        version_display = res["version"] if res["version"] else "-"
        if res["version"]:
            if (
                consensus_version
                and consensus_version != "MISMATCH"
                and res["version"] == consensus_version
            ):
                version_display = f"[{STYLE_SUCCESS}]{res['version']}[/{STYLE_SUCCESS}]"
            elif consensus_version == "MISMATCH":
                version_display = f"[{STYLE_ERROR}]{res['version']}[/{STYLE_ERROR}]"

        table.add_row(res["file"], version_display, status_style, res["message"])

    if not args.short:
        console.print(table)

    if args.short and consensus_version and consensus_version != "MISMATCH":
        print(consensus_version)

    tag_check_failed = False
    tag_format_is_valid = False
    if hasattr(args, "check_tag") and args.check_tag:
        if not args.check_tag.startswith("v"):
            tag_check_failed = True
            errors = True
        else:
            tag_version = args.check_tag.lstrip("v")
            if (
                consensus_version
                and consensus_version != "MISMATCH"
                and consensus_version != tag_version
            ):
                tag_check_failed = True
                tag_format_is_valid = True
                errors = True

    if errors:
        if len(versions_found) > 1:
            console.print(
                f"\n[{STYLE_INFO}]Tip:[/{STYLE_INFO}] use --update-version X.Y.Z to set a single version across all files."
            )
            console.print(
                f"[{STYLE_ERROR_STRONG}]FAILURE:[/{STYLE_ERROR_STRONG}] version mismatch — conflicting versions: {', '.join(sorted(versions_found))}"
            )
        elif tag_check_failed:
            if not tag_format_is_valid:
                console.print(
                    f"\n[{STYLE_ERROR_STRONG}]FAILURE:[/{STYLE_ERROR_STRONG}] Tag version ({args.check_tag}) format is invalid. It should start with 'v' and be a semantic version."
                )
            else:
                console.print(
                    f"\n[{STYLE_ERROR_STRONG}]FAILURE:[/{STYLE_ERROR_STRONG}] Tag version ({args.check_tag.lstrip('v')}) does not match consensus version ({consensus_version})."
                )
        else:
            console.print(
                f"\n[{STYLE_ERROR_STRONG}]FAILURE:[/{STYLE_ERROR_STRONG}] parsing errors encountered."
            )
        return False
    elif not versions_found:
        console.print(
            f"\n[{STYLE_ERROR_STRONG}]FAILURE:[/{STYLE_ERROR_STRONG}] No version files found in {args.root}."
        )
        return False
    else:
        if not args.short:
            console.print(
                f"\n[{STYLE_SUCCESS_STRONG}]SUCCESS:[/{STYLE_SUCCESS_STRONG}] All files match version [{STYLE_SUCCESS}]{consensus_version}[/{STYLE_SUCCESS}]."
            )
        return True


def perform_version_updates(
    checks: list[VersionExtractor],
    target_version: str,
    dry_run: bool = False,
) -> tuple[list[str], list[str], bool, list[tuple[str, str, str]]]:
    """Apply version updates to all files.

    Returns: (updated_files, updated_file_paths, failed, dry_run_rows)
    dry_run_rows contains (name, old_version, new_version) tuples when dry_run=True.
    """
    updated_files = []
    updated_file_paths = []
    failed = False
    dry_run_rows: list[tuple[str, str, str]] = []

    for check in checks:
        if check.check_file_exists():
            try:
                if dry_run:
                    curr = check.get_version()
                    dry_run_rows.append((check.label, curr, target_version))
                else:
                    try:
                        old_version = check.get_version()
                    except VersionNotPresent:
                        continue
                    except Exception:  # noqa: BLE001
                        old_version = "?"
                    check.update_version(target_version)
                    dry_run_rows.append((check.label, old_version, target_version))
                    line = Text()
                    line.append(f"  {check.label:<28} ", style="cyan")
                    line.append(old_version, style=STYLE_OLD_VALUE)
                    line.append("  →  ", style="dim")
                    line.append(target_version, style=STYLE_NEW_VALUE)
                    console.print(line)
                updated_files.append(check.label)
                if str(check.file_path) not in updated_file_paths:
                    updated_file_paths.append(str(check.file_path))
            except VersionNotPresent:
                pass  # file exists but has no version configured; skip
            except Exception as e:  # noqa: BLE001
                console.print(
                    f"[{STYLE_ERROR}]Failed to update {check.label}: {e}[/{STYLE_ERROR}]"
                )
                if not dry_run:
                    failed = True

    return updated_files, updated_file_paths, failed, dry_run_rows


def print_lock_rows(lock_paths: list[str]) -> None:
    for lock_path in lock_paths:
        line = Text()
        line.append(f"  {Path(lock_path).name:<28}", style="cyan")
        line.append("regenerated", style="dim")
        console.print(line)


def show_dry_run_panel(
    dry_run_rows: list[tuple[str, str, str]],
    lock_paths: list[str],
    git_lines: list[str],
) -> None:
    """Display a unified dry-run preview."""
    console.print(
        f"\n[{STYLE_WARNING_STRONG}]Dry run — no files were modified[/{STYLE_WARNING_STRONG}]"
    )
    console.print()

    console.print("  [bold cyan]Files[/bold cyan]")
    console.print(f"  [dim]{'─' * 44}[/dim]")
    for name, old, new in dry_run_rows:
        line = Text()
        line.append(f"  {name:<28}", style="cyan")
        line.append(old, style=STYLE_OLD_VALUE)
        line.append("  →  ", style="dim")
        line.append(new, style=STYLE_NEW_VALUE)
        console.print(line)
    print_lock_rows(lock_paths)

    if git_lines:
        console.print()
        console.print("  [bold cyan]Git[/bold cyan]")
        console.print(f"  [dim]{'─' * 44}[/dim]")
        for cmd in git_lines:
            console.print(f"  [{STYLE_MUTED}]{cmd}[/{STYLE_MUTED}]", highlight=False)
    console.print()


def show_result_panel(
    lock_paths: list[str],
) -> None:
    """Display a polished summary of completed version updates."""
    print_lock_rows(lock_paths)
    console.print()
    console.print(
        f"[{STYLE_SUCCESS_STRONG}]✓ Version updated successfully[/{STYLE_SUCCESS_STRONG}]"
    )


class RichHelpAction(argparse.Action):
    def __init__(
        self,
        option_strings,
        dest=argparse.SUPPRESS,
        default=argparse.SUPPRESS,
        help=None,
    ):
        super().__init__(
            option_strings=option_strings,
            dest=dest,
            default=default,
            nargs=0,
            help=help,
        )

    def __call__(self, parser, namespace, values, option_string=None):
        if parser.description:
            console.print(Markdown(parser.description))

        # Print the standard argparse usage and options
        # We clear the description to avoid printing the markdown source again
        original_description = parser.description
        parser.description = None

        console.print(Text("\nCommand Reference:\n", style="bold"))
        console.print(Text(parser.format_help()))

        parser.description = original_description
        parser.exit()


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        add_help=False,
    )
    parser.add_argument(
        "-h",
        "--help",
        action=RichHelpAction,
        help="Show this help message and exit",
    )
    parser.add_argument(
        "--root", type=Path, default=Path.cwd(), help="Project root directory"
    )
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Auto-confirm all actions without prompting.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would change without modifying files.",
    )
    parser.add_argument(
        "--git-commit",
        nargs="?",
        const=True,
        default=None,
        metavar="MESSAGE",
        help="Commit version changes to git. Optionally provide a custom commit message. Use {version} as placeholder. Default: 'chore: bump version to {version}'",
    )
    parser.add_argument(
        "--git-tag",
        nargs="?",
        const=True,
        default=None,
        metavar="NAME",
        help="Create a git tag for the new version. Optionally provide a custom tag name. Use {version} as placeholder. Default: 'v{version}'",
    )
    parser.add_argument(
        "--git-tag-message",
        type=str,
        default=None,
        metavar="MESSAGE",
        help="Custom git tag message. Use {version} as placeholder for version number. Default: 'Release version {version}'",
    )
    parser.add_argument(
        "--sign-tag",
        action="store_true",
        help="GPG-sign the git tag (uses 'git tag -s' instead of '-a'). Requires a configured signing key (git config user.signingkey). Only meaningful with --git-tag.",
    )
    parser.add_argument(
        "--push-tag",
        action="store_true",
        help="Push the tag to the main repository. Only works with github for now.",
    )

    parser.add_argument(
        "--git-archive",
        action="store_true",
        help="Create a .tar.gz archive of the project with git",
    )
    parser.add_argument(
        "--sign-archive",
        action="store_true",
        help="GPG-sign the git archive. Requires a configured signing key. Only meaningful with --git-archive.",
    )
    parser.add_argument(
        "--gh-release",
        action="store_true",
        help="Create Github release. Requires a configured gh cli.",
    )

    parser.add_argument(
        "--short",
        action="store_true",
        help="Output only the final version string.",
    )
    parser.add_argument(
        "--output-format",
        choices=["text", "json"],
        default="text",
        help="Output format (default: text).",
    )

    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--version",
        action="store_true",
        help="Show jrl-cmakemodules-scripts version and exit",
    )
    group.add_argument(
        "--check-version", action="store_true", help="Check versions across files."
    )
    group.add_argument(
        "--list-files",
        action="store_true",
        help="List all files that are checked for versions.",
    )
    group.add_argument(
        "--update-version",
        type=str,
        help="Update version in all files (enforces semver).",
    )
    group.add_argument(
        "--bump",
        choices=["major", "minor", "patch"],
        help="Bump the project version.",
    )

    parser.add_argument(
        "--check-tag",
        type=str,
        help="Check that the consensus version matches the given tag (e.g., v2.15.0). Only meaningful with --check-version.",
    )

    args = parser.parse_args()

    if args.version:
        print(importlib.metadata.version("jrl_cmakemodules_scripts"))
        sys.exit(0)

    root_dir = args.root

    # Redirect console output to stderr for clean stdout with json/short
    global console
    if args.short or args.output_format == "json":
        console = Console(file=sys.stderr)
    else:
        console = Console()

    if args.check_tag and not args.check_version:
        parser.error("--check-tag requires --check-version")

    if args.update_version:
        try:
            if not re.match(r"^\d+\.\d+\.\d+$", args.update_version):
                console.print(
                    f"[{STYLE_ERROR}]Invalid SemVer '{args.update_version}'. strict X.Y.Z required.[/{STYLE_ERROR}]"
                )
                sys.exit(1)
        except Exception as e:  # noqa: BLE001
            console.print(
                f"[{STYLE_ERROR}]Error validating version: {e}[/{STYLE_ERROR}]"
            )
            sys.exit(1)

    checks: list[VersionExtractor] = collect_version_checks(root_dir)

    if args.list_files:
        if args.output_format == "json":
            files_list = []
            for check in checks:
                files_list.append(
                    {
                        "name": check.label,
                        "path": str(check.file_path),
                        "exists": check.check_file_exists(),
                        "type": check.__class__.__name__.replace(
                            "VersionExtractor", ""
                        ),
                    }
                )
            print(json.dumps(files_list, indent=2))
        else:
            list_version_files(checks)
        sys.exit(0)

    if args.check_version:
        sys.exit(0 if handle_check_version(checks, args) else 1)

    current_version = None
    new_version_str = None

    if args.update_version:
        new_version_str = args.update_version
        versions, _ = collect_versions(checks)
        current_version = next(iter(versions)) if len(versions) == 1 else None
        if not args.dry_run:
            console.print(
                f"[{STYLE_INFO}]Updating versions to {new_version_str} in {root_dir}...[/{STYLE_INFO}]"
            )
    elif args.bump:
        current_version = get_current_version(checks)
        if not current_version:
            sys.exit(1)

        try:
            new_version_str = bump_version(current_version, args.bump)
        except ValueError as e:
            console.print(f"[{STYLE_ERROR}]Error: {e}[/{STYLE_ERROR}]")
            sys.exit(1)

        show_version_diff(current_version, new_version_str, args.bump)
        validate_version_progression(current_version, new_version_str, args.bump)

        if args.dry_run or args.confirm:
            confirmed = True
        else:
            confirmed = Confirm.ask(
                f"\n[bold]Do you want to upgrade from [{STYLE_INFO}]{current_version}[/{STYLE_INFO}] to [{STYLE_NEW_VALUE}]{new_version_str}[/{STYLE_NEW_VALUE}]?[/bold]",
                default=True,
            )

        if not confirmed:
            console.print(f"[{STYLE_WARNING}]Upgrade cancelled.[/{STYLE_WARNING}]")
            sys.exit(0)

    if new_version_str is None:
        console.print(
            f"[{STYLE_ERROR}]Internal error: target version is undefined.[/{STYLE_ERROR}]"
        )
        sys.exit(1)
    target_version: str = new_version_str

    backups = {}
    if not args.dry_run:
        file_paths_to_backup = [
            check.file_path for check in checks if check.check_file_exists()
        ]
        backups = create_backups(file_paths_to_backup)
        console.print(
            f"[{STYLE_MUTED}]Created backups for {len(backups)} files[/{STYLE_MUTED}]"
        )

    try:
        if not args.dry_run and args.output_format == "text":
            console.print()
            console.print("  [bold cyan]Files[/bold cyan]")
            console.print(f"  [dim]{'─' * 44}[/dim]")
        updated_files, updated_file_paths, failed, dry_run_rows = (
            perform_version_updates(checks, target_version, args.dry_run)
        )

        if failed:
            if backups:
                console.print(
                    f"[{STYLE_WARNING}]Restoring files from backup due to failures...[/{STYLE_WARNING}]"
                )
                restore_backups(backups)
                console.print(
                    f"[{STYLE_SUCCESS}]Files restored from backup[/{STYLE_SUCCESS}]"
                )
            sys.exit(1)

        try:
            lock_paths: list[str] = []
            if lock_path := update_pixi_lock(root_dir, args.dry_run, backups):
                lock_paths.append(lock_path)
            if lock_path := update_cargo_lock(root_dir, args.dry_run, backups):
                lock_paths.append(lock_path)
            for lock_path in lock_paths:
                updated_files.append(Path(lock_path).name)
                updated_file_paths.append(lock_path)
        except RuntimeError as e:
            console.print(
                f"[{STYLE_ERROR}]Lock file update failed: {e}[/{STYLE_ERROR}]"
            )
            if backups:
                console.print(
                    f"[{STYLE_WARNING}]Restoring files from backup...[/{STYLE_WARNING}]"
                )
                restore_backups(backups)
                console.print(
                    f"[{STYLE_SUCCESS}]Files restored from backup[/{STYLE_SUCCESS}]"
                )
            sys.exit(1)

        if backups:
            cleanup_backups(backups)
    except Exception as e:
        console.print(f"[{STYLE_ERROR}]Unexpected error: {e}[/{STYLE_ERROR}]")
        if backups:
            console.print(
                f"[{STYLE_WARNING}]Restoring files from backup...[/{STYLE_WARNING}]"
            )
            restore_backups(backups)
            console.print(
                f"[{STYLE_SUCCESS}]Files restored from backup[/{STYLE_SUCCESS}]"
            )
        raise

    if args.output_format == "json":
        res_json = {
            "previous_version": current_version,
            "new_version": target_version,
            "updated_files": updated_files,
            "dry_run": args.dry_run,
        }
        print(json.dumps(res_json, indent=2))

    elif args.short:
        print(target_version)

    project_url = ""
    archive_name = ""
    if args.push_tag:
        for check in checks:
            if url := check.get_url():
                project_url = url
                break
        else:
            where = "CMakeLists.txt, package.xml, or pyproject.toml"
            console.print(
                f"[{STYLE_ERROR_STRONG}]Error: can't push tag without a github homepage in {where}.[/{STYLE_ERROR_STRONG}]"
            )
            sys.exit(1)
        if args.git_archive:
            archive_name = f"{project_url.split('/')[-1]}-{target_version}.tar.gz"

    if args.dry_run:
        git_lines: list[str] = []
        if args.git_commit is not None:
            custom_message = None if args.git_commit is True else args.git_commit
            commit_message = (
                custom_message.format(version=target_version)
                if custom_message
                else f"chore: bump version to {target_version}"
            )
            rel_paths = (
                [str(Path(p).relative_to(root_dir)) for p in updated_file_paths]
                if updated_file_paths
                else None
            )
            git_lines.append(f"$ git add {' '.join(rel_paths) if rel_paths else '-u'}")
            git_lines.append(f"$ git commit -m '{commit_message}'")

        if args.git_tag is not None:
            custom_tag_name = None if args.git_tag is True else args.git_tag
            tag_name = (
                custom_tag_name.format(version=target_version)
                if custom_tag_name
                else f"v{target_version}"
            )
            tag_message = (
                args.git_tag_message.format(version=target_version)
                if args.git_tag_message
                else f"Release version {target_version}"
            )
            tag_flag = "-s" if args.sign_tag else "-a"
            git_lines.append(f"$ git tag {tag_flag} {tag_name} -m '{tag_message}'")
            if args.push_tag:
                url = project_url.replace(GITHUB_URL, "git@github.com:")
                git_lines.append(f"$ git push {url} {tag_name}")

        if args.git_archive:
            git_lines.append(
                f"$ git archive --format tgz --output {archive_name} {tag_name}"
            )

            if args.sign_archive:
                git_lines.append(
                    f"$ gpg --detach-sign --armor -o {archive_name}.sig {archive_name}"
                )

        if args.gh_release:
            _, call = gh_release(
                root_dir,
                target_version,
                project_url,
                archive_name,
                args.sign_archive,
                dry_run=True,
            )
            git_lines.append(call)

        show_dry_run_panel(dry_run_rows, lock_paths, git_lines)
        sys.exit(0)
    else:
        if not args.short and args.output_format == "text":
            show_result_panel(lock_paths)

        # Git operations - only perform if explicitly requested
        if args.git_tag is not None and args.git_commit is None:
            console.print(
                f"[{STYLE_WARNING}]Warning: --git-tag used without --git-commit. The tag will point to the current HEAD, not the version bump commit.[/{STYLE_WARNING}]"
            )

        if args.sign_tag and args.git_tag is None:
            console.print(
                f"[{STYLE_WARNING}]Warning: --sign-tag has no effect without --git-tag.[/{STYLE_WARNING}]"
            )

        if args.gh_release and not args.push_tag:
            console.print(
                f"[{STYLE_WARNING}]Warning: --gh-release has no effect without --push-tag.[/{STYLE_WARNING}]"
            )

        if args.sign_archive and args.git_archive is None:
            console.print(
                f"[{STYLE_WARNING}]Warning: --sign-archive has no effect without --git-archive.[/{STYLE_WARNING}]"
            )

        if args.git_archive and (root_dir / archive_name).is_file():
            console.print(
                f"[{STYLE_WARNING_STRONG}]Warning: {archive_name} already exists ![/{STYLE_WARNING_STRONG}]"
            )
            if Confirm.ask(
                "[bold]Remove this file (and the .sig if it is also there) and continue ?[/bold]",
                default=True,
            ):
                (root_dir / archive_name).unlink()
                sig = root_dir / f"{archive_name}.sig"
                if sig.is_file():
                    sig.unlink()
            else:
                sys.exit(1)

        if args.git_commit is not None:
            custom_message = None if args.git_commit is True else args.git_commit
            git_commit_version(
                root_dir,
                target_version,
                args.confirm,
                custom_message,
                updated_file_paths,
            )

        if args.git_tag is not None:
            custom_tag_name = None if args.git_tag is True else args.git_tag
            _success, tag_name = git_tag_version(
                root_dir,
                target_version,
                args.confirm,
                custom_tag_name,
                args.git_tag_message,
                args.sign_tag,
            )

            if args.push_tag:
                success = push_tag(root_dir, tag_name, project_url)
                if not success:
                    sys.exit(1)

        if args.git_archive and archive_name:
            success = git_archive(root_dir, archive_name, tag_name, args.sign_archive)
            if not success:
                sys.exit(1)

        if args.gh_release:
            if args.git_tag is None:
                console.print(
                    f"[{STYLE_WARNING}]Warning: --gh-release has no effect without --git-tag.[/{STYLE_WARNING}]"
                )
            elif not args.push_tag:
                console.print(
                    f"[{STYLE_WARNING}]Warning: --gh-release has no effect without --push-tag.[/{STYLE_WARNING}]"
                )
            else:
                success, _ = gh_release(
                    root_dir,
                    target_version,
                    project_url,
                    archive_name,
                    args.sign_archive,
                )
                if not success:
                    sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        console.print(
            f"\n[{STYLE_WARNING}]Operation cancelled by user (Ctrl+C).[/{STYLE_WARNING}]"
        )
        sys.exit(130)
