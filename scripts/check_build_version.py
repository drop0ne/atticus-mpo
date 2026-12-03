"""Check the working tree's distribution version against a pinned PR base."""

from __future__ import annotations

import argparse
import re
import subprocess
import tomllib
from pathlib import Path

from packaging.version import Version

# These trees ship application code/resources. Include removed and renamed paths.
APP_TREES = {"bootstrap", "core", "persistence", "platform_support", "plugins", "providers", "services", "ui"}
INSTALL_FILES = {"install_atticus_windows_requirements.cmd", "scripts/setup_windows.py", ".python-version"}


def requires_advance(paths: list[str], base: dict, current: dict) -> bool:
    if any(
        name.split("/", 1)[0] in APP_TREES or name in INSTALL_FILES or ("/" not in name and name.endswith(".py"))
        for name in paths if not name.lower().endswith((".md", ".rst"))
    ):
        return True
    if "pyproject.toml" not in paths:
        return False
    # Tool-only edits (pytest, Ruff, etc.) can ship without a new program build.
    return (
        base.get("project") != current.get("project")
        or base.get("build-system") != current.get("build-system")
        or base.get("tool", {}).get("setuptools") != current.get("tool", {}).get("setuptools")
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", help="full commit SHA of the PR base")
    base_sha = parser.parse_args().base
    if not re.fullmatch("[0-9a-fA-F]{40}", base_sha):
        parser.error("expected a full base commit SHA")

    root = Path(__file__).resolve().parents[1]
    base = tomllib.loads(subprocess.check_output(
        ["git", "show", f"{base_sha}:pyproject.toml"], cwd=root, encoding="utf-8"
    ))
    current = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    names = subprocess.check_output(
        ["git", "diff", "--name-only", "--no-renames", "-z", base_sha, "--"], cwd=root,
    ).decode("utf-8", errors="surrogateescape").split("\0")
    old, new = Version(base["project"]["version"]), Version(current["project"]["version"])
    if new < old or (old == new and requires_advance(names, base, current)):
        parser.exit(1, f"Build version {new} must advance beyond base version {old} ({base_sha}).\n")
    print(f"Build version verified: base {old} ({base_sha}), candidate {new}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
