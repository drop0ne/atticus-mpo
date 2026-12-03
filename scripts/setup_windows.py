"""Set up the Windows desktop environment, rooted at this script's checkout."""

from __future__ import annotations

import argparse
import json
import os
import site
import stat
import subprocess
import sys
import sysconfig
import tomllib
from importlib.metadata import distributions
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname


class SetupError(RuntimeError):
    """A prerequisite failed before the next installation step."""


def check_runtime() -> None:
    if (
        sys.implementation.name != "cpython"
        or sys.version_info[:3] != (3, 15, 2)
        or sys.version_info.releaselevel != "final"
        or sysconfig.get_platform() != "win-amd64"
        or sysconfig.get_config_var("Py_GIL_DISABLED")
    ):
        raise SetupError(
            f"Expected standard x64 CPython 3.15.2 for Windows. Found "
            f"{sys.version.split()[0]} ({sysconfig.get_platform()}) at {sys.executable}."
        )


def check_checkout(root: Path) -> None:
    top = subprocess.check_output(
        ["git", "-C", str(root), "rev-parse", "--show-toplevel"], text=True
    ).strip()
    if Path(top).resolve() != root:
        raise SetupError(f"The installer must belong to the ATTICUS checkout root: {root}")
    subprocess.run(
        [
            "git",
            "ls-files",
            "--error-unmatch",
            "main.py",
            "pyproject.toml",
            "install_atticus_windows_requirements.cmd",
        ],
        cwd=root,
        check=True,
        stdout=subprocess.DEVNULL,
    )
    with (root / "pyproject.toml").open("rb") as project_file:
        project = tomllib.load(project_file).get("project", {})
    if (
        project.get("name") != "atticus"
        or project.get("scripts", {}).get("atticus") != "main:main"
        or not (root / "main.py").is_file()
        or (root / ".python-version").read_text().strip() != "3.15.2"
    ):
        raise SetupError(f"Expected an ATTICUS development checkout pinned to 3.15.2 at {root}.")


def _check_link(path: Path) -> None:
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise SetupError(f"Refusing redirected environment path: {path}")
    if stat.S_ISREG(info.st_mode) and info.st_nlink > 1:
        raise SetupError(f"Refusing shared hard-linked file in the environment: {path}")


def _check_editable_install(root: Path) -> None:
    packages = root / ".venv" / "Lib" / "site-packages"
    for dist in distributions(path=[str(packages)]):
        try:
            name = dist.metadata["Name"]
        except KeyError as exc:
            raise SetupError(f"Incomplete distribution metadata in {packages}.") from exc
        if not name or name.lower() != "atticus":
            continue
        metadata = json.loads(dist.read_text("direct_url.json") or "{}")
        if not isinstance(metadata, dict) or not isinstance(metadata.get("dir_info", {}), dict):
            raise SetupError(f"Invalid ATTICUS installation metadata in {packages}.")
        if metadata.get("dir_info", {}).get("editable"):
            url = urlsplit(metadata.get("url", ""))
            location = ("//" + url.netloc if url.netloc else "") + url.path
            if url.scheme != "file" or Path(url2pathname(location)).resolve() != root:
                raise SetupError(
                    f"The editable ATTICUS install in {packages} belongs to a different checkout."
                )


def check_destination(root: Path) -> bool:
    """Validate before executing an existing environment or writing through its paths."""
    env = root / ".venv"
    if not os.path.lexists(env):
        return False
    _check_link(env)
    if not env.is_dir():
        raise SetupError(f"Expected a directory at {env}.")
    if not any(env.iterdir()):
        return False
    cfg = env / "pyvenv.cfg"

    def fail_walk(error: OSError) -> None:
        raise error

    for parent, dirs, files in os.walk(env, onerror=fail_walk):
        for name in dirs + files:
            _check_link(Path(parent) / name)
    if not cfg.is_file() or not (env / "Scripts" / "python.exe").is_file():
        raise SetupError(f"{env} contains files but is not a complete Windows venv.")
    settings = {}
    for line in cfg.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep:
            settings[key.strip().lower()] = value.strip()
    destination = os.path.normcase(str(env))
    command = os.path.normcase(settings.get("command", ""))
    if (
        settings.get("include-system-site-packages", "").lower() != "false"
        or settings.get("version") != "3.15.2"
        or not command.endswith((" " + destination, ' "' + destination + '"'))
    ):
        raise SetupError(
            f"{env} is shared, stale, or was created for another location. "
            "Preserve it and use a separate clean checkout."
        )
    _check_editable_install(root)
    return True


def run_command(args: list[str], root: Path) -> None:
    # Ignore user/global pip destinations and unrelated active environments.
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(("PIP_", "PYTHON")) and k.upper() != "VIRTUAL_ENV"
    }
    env["PIP_CONFIG_FILE"] = os.devnull
    subprocess.run(args, cwd=root, env=env, check=True)


def install_dependencies(root: Path, dev: bool) -> None:
    python = str(root / ".venv" / "Scripts" / "python.exe")
    pip = [python, "-I", "-m", "pip", "--isolated", "--require-virtualenv"]
    install = [*pip, "install", "--index-url", "https://pypi.org/simple"]
    run_command([*install, "--upgrade", "pip", "setuptools", "wheel"], root)
    extras = "qt,secure,dev" if dev else "qt,secure"
    run_command(
        [
            *install,
            "--report",
            str(root / ".venv" / "install-report.json"),
            "--editable",
            f".[{extras}]",
        ],
        root,
    )
    run_command([*pip, "check"], root)
    imports = (
        "import sqlite3, tkinter, openai, anthropic, google.genai, httpx, keyring; "
        "from PySide6 import QtCore, QtGui, QtWidgets; import main; "
        "print('SQLite', sqlite3.sqlite_version, 'Tk', tkinter.TkVersion, 'Qt', QtCore.qVersion())"
    )
    run_command([python, "-I", "-c", imports], root)


def setup(root: Path, dev: bool) -> None:
    check_runtime()
    check_checkout(root)
    env = root / ".venv"
    if not check_destination(root):
        run_command([sys.executable, "-I", "-m", "venv", str(env)], root)
        if not check_destination(root):
            raise SetupError(f"Virtual environment creation did not finish at {env}.")
    python = env / "Scripts" / "python.exe"
    run_command([str(python), "-I", str(Path(__file__).resolve()), "--verify-interpreter"], root)
    install_dependencies(root, dev)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dev", action="store_true", help="also install test, lint and type tools")
    parser.add_argument("--verify-interpreter", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    try:
        if args.verify_interpreter:
            check_runtime()
            env = root / ".venv"
            if (
                Path(sys.prefix) != env
                or sys.prefix == sys.base_prefix
                or Path(sys.executable) != env / "Scripts" / "python.exe"
                or site.ENABLE_USER_SITE
            ):
                raise SetupError(f"Interpreter is not isolated at {env}: {sys.executable}")
            print(f"Using {sys.executable} ({sys.version})", flush=True)
        else:
            setup(root, args.dev)
            print(f"Setup complete in {root}. From this checkout, launch Qt in PowerShell with:")
            print(r".\.venv\Scripts\python.exe main.py --qt")
    except (SetupError, OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"ATTICUS setup failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
