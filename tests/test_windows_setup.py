"""Project-local Windows setup guards and dependency commands, without network installs."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import setup_windows as setup

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = "install_atticus_windows_requirements.cmd"


def make_environment(root: Path, *, creation_target: Path | None = None) -> Path:
    """Model the standard Windows CPython venv metadata, including its creation path."""
    environment = root / ".venv"
    executable = environment / "Scripts" / "python.exe"
    executable.parent.mkdir(parents=True)
    executable.touch()
    base = Path(sys.base_prefix)
    source_python = base / "python.exe"
    (environment / "pyvenv.cfg").write_text(
        f"home = {base}\n"
        "include-system-site-packages = false\n"
        "version = 3.15.2\n"
        f"executable = {source_python}\n"
        f"command = {source_python} -m venv {creation_target or environment}\n",
        encoding="utf-8",
    )
    return executable


def link_or_skip(link: Path, target: Path, *, directory: bool = True) -> None:
    try:
        link.symlink_to(target, target_is_directory=directory)
    except OSError as exc:
        if os.name == "nt" and getattr(exc, "winerror", None) == 1314:
            pytest.skip("Creating a symlink requires the Windows symlink privilege")
        raise


def test_absent_empty_and_reusable_local_directory(tmp_path: Path) -> None:
    root = tmp_path / "checkout with spaces"
    root.mkdir()
    assert setup.check_destination(root) is False
    (root / ".venv").mkdir()
    assert setup.check_destination(root) is False
    make_environment(root)
    assert setup.check_destination(root) is True


@pytest.mark.parametrize("problem", ["nonempty", "file", "wrong origin", "stale Python", "shared", "missing interpreter"])
def test_rejects_existing_unsafe_destination(tmp_path: Path, problem: str) -> None:
    root = tmp_path / "personal checkout"
    root.mkdir()
    dest = root / ".venv"
    if problem == "file":
        dest.write_text("keep this file", encoding="utf-8")
    elif problem == "nonempty":
        dest.mkdir()
        (dest / "keep.txt").write_text("private content", encoding="utf-8")
    else:
        executable = make_environment(
            root, creation_target=(tmp_path / "another checkout" / ".venv") if problem == "wrong origin" else None,
        )
        config = dest / "pyvenv.cfg"
        if problem == "stale Python":
            config.write_text(config.read_text(encoding="utf-8").replace("3.15.2", "3.15.1"), encoding="utf-8")
        if problem == "shared":
            config.write_text(config.read_text(encoding="utf-8").replace("= false", "= true"), encoding="utf-8")
        if problem == "missing interpreter":
            executable.unlink()
    with pytest.raises(setup.SetupError):
        setup.check_destination(root)
    if problem == "file":
        assert dest.read_text(encoding="utf-8") == "keep this file"
    if problem == "nonempty":
        assert (dest / "keep.txt").read_text(encoding="utf-8") == "private content"


@pytest.mark.parametrize("location", ["root", "nested directory", "nested file", "dangling"])
def test_rejects_linked_environment_content(tmp_path: Path, location: str) -> None:
    root = tmp_path / "checkout"
    root.mkdir()
    external = tmp_path / "other application"
    external.mkdir()
    keep = external / "private.txt"
    keep.write_text("untouched", encoding="utf-8")
    if location == "root":
        link_or_skip(root / ".venv", external)
    else:
        make_environment(root)
        nested = root / ".venv" / "Lib" / "site-packages"
        nested.mkdir(parents=True)
        if location == "nested directory":
            link_or_skip(nested / "pkg", external)
        elif location == "nested file":
            link_or_skip(nested / "pkg.py", keep, directory=False)
        else:
            link_or_skip(nested / "missing", external / "absent")
    with pytest.raises(setup.SetupError):
        setup.check_destination(root)
    assert keep.read_text(encoding="utf-8") == "untouched"
    assert not (external / "absent").exists()


@pytest.mark.skipif(os.name != "nt", reason="Requires Windows cmd.exe and NTFS junction support")
def test_windows_junction_is_rejected(tmp_path: Path) -> None:
    root = tmp_path / "checkout"
    root.mkdir()
    shared = tmp_path / "another project"
    shared.mkdir()
    sentinel = shared / "sentinel"
    sentinel.touch()
    dest = root / ".venv"
    result = subprocess.run(
        f'"{os.environ["COMSPEC"]}" /d /c mklink /J "{dest}" "{shared}"',
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    with pytest.raises(setup.SetupError):
        setup.check_destination(root)
    assert sentinel.is_file()


@pytest.mark.skipif(os.name != "nt", reason="Requires the native Windows CMD entry point")
def test_native_cmd_forwards_arguments_and_exit_code(tmp_path: Path) -> None:
    # Use an isolated stand-in for setup, so this shell test never installs packages.
    root = tmp_path / "MPO space & bang!"
    (root / "scripts").mkdir(parents=True)
    shutil.copyfile(ROOT / INSTALLER, root / INSTALLER)
    (root / "scripts" / "setup_windows.py").write_text(
        "import json, pathlib, sys\n"
        "pathlib.Path(__file__).with_suffix('.json').write_text(json.dumps(sys.argv[1:]))\n"
        "raise SystemExit(17)\n",
        encoding="utf-8",
    )
    # Exercise fallback using the interpreter running pytest, without depending on
    # a specific py.exe registration or the operator's active virtual environment.
    environment = os.environ.copy()
    environment["PATH"] = os.pathsep.join([
        str(Path(sys.executable).parent), str(Path(os.environ["SYSTEMROOT"]) / "System32"),
    ])
    result = subprocess.run(
        f'"{os.environ["COMSPEC"]}" /d /v:off /c call "{root / INSTALLER}" --dev',
        cwd=tmp_path, env=environment, capture_output=True, text=True, check=False, timeout=30,
    )
    assert result.returncode == 17, result.stdout + result.stderr
    assert (root / "scripts" / "setup_windows.json").read_text() == '["--dev"]'
    assert not (root / ".venv").exists()


def make_checkout(root: Path) -> None:
    root.mkdir(parents=True)
    for name in ("main.py", "pyproject.toml", INSTALLER, ".python-version"):
        shutil.copyfile(ROOT / name, root / name)
    subprocess.run(["git", "init", "--quiet", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "add", "."], check=True)


def test_checkout_must_be_tracking_the_project_files_at_the_root(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    make_checkout(root)
    setup.check_checkout(root)
    nested = root / "second checkout"
    nested.mkdir()
    with pytest.raises(setup.SetupError):
        setup.check_checkout(nested)
    subprocess.run(["git", "-C", str(root), "rm", "--quiet", "--cached", "main.py"], check=True)
    with pytest.raises((subprocess.CalledProcessError, setup.SetupError)):
        setup.check_checkout(root)
    assert not (root / ".venv").exists()


@pytest.mark.parametrize(("project", "pin"), [("other-project", "3.15.2"), ("atticus", "3.15.3")])
def test_refuses_other_project_or_wrong_checkout_pin(tmp_path: Path, project: str, pin: str) -> None:
    root = tmp_path / "repo"
    make_checkout(root)
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "{project}"\n[project.scripts]\natticus = "main:main"\n', encoding="utf-8",
    )
    (root / ".python-version").write_text(pin + "\n", encoding="utf-8")
    with pytest.raises(setup.SetupError):
        setup.check_checkout(root)
    assert not (root / ".venv").exists()


@pytest.mark.parametrize(
    ("major", "minor", "patch", "level", "platform", "gil_disabled", "implementation", "valid"),
    [
        (3, 15, 2, "final", "win-amd64", 0, "cpython", True),
        (3, 15, 1, "final", "win-amd64", 0, "cpython", False),
        (3, 15, 3, "final", "win-amd64", 0, "cpython", False),
        (3, 15, 2, "candidate", "win-amd64", 0, "cpython", False),
        (3, 15, 2, "final", "win32", 0, "cpython", False),
        (3, 15, 2, "final", "win-arm64", 0, "cpython", False),
        (3, 15, 2, "final", "linux-x86_64", 0, "cpython", False),
        (3, 15, 2, "final", "win-amd64", 1, "cpython", False),
        (3, 15, 2, "final", "win-amd64", 0, "pypy", False),
    ],
)
def test_runtime_accepts_only_the_requested_build(
    monkeypatch: pytest.MonkeyPatch, major: int, minor: int, patch: int, level: str,
    platform: str, gil_disabled: int, implementation: str, valid: bool,
) -> None:
    from collections import namedtuple
    from types import SimpleNamespace

    version_info = namedtuple("VersionInfo", "major minor micro releaselevel")
    monkeypatch.setattr(setup, "sys", SimpleNamespace(
        version_info=version_info(major, minor, patch, level),
        implementation=SimpleNamespace(name=implementation),
        version=f"{major}.{minor}.{patch}", executable="bootstrap",
    ))
    monkeypatch.setattr(setup.sysconfig, "get_platform", lambda: platform)
    monkeypatch.setattr(setup.sysconfig, "get_config_var", lambda key: gil_disabled if key == "Py_GIL_DISABLED" else None)
    if valid:
        setup.check_runtime()
    else:
        with pytest.raises(setup.SetupError):
            setup.check_runtime()


def test_setup_reuses_environment_and_selects_profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "project with spaces"
    make_checkout(root)
    monkeypatch.setattr(setup, "check_runtime", lambda: None)
    shared = tmp_path / "active unrelated environment"
    shared.mkdir()
    monkeypatch.setenv("VIRTUAL_ENV", str(shared))
    calls: list[list[str]] = []

    def record(args: list[str], cwd: Path) -> None:
        assert cwd == root
        calls.append(args)
        if "venv" in args:
            assert Path(args[-1]) == root / ".venv"
            make_environment(root)

    monkeypatch.setattr(setup, "run_command", record)
    setup.setup(root, False)
    interpreter = str(root / ".venv" / "Scripts" / "python.exe")
    assert calls[0][:4] == [sys.executable, "-I", "-m", "venv"]
    runtime_calls = calls[1:]
    calls = []
    (root / ".venv" / "local-sentinel").touch()
    setup.setup(root, True)
    assert (root / ".venv" / "local-sentinel").exists()
    assert not list(shared.iterdir())
    for commands, expected_extras in [(runtime_calls, {"qt", "secure"}), (calls, {"qt", "secure", "dev"})]:
        assert all(command[0] == interpreter and "--user" not in command for command in commands)
        verify_index = next(i for i, command in enumerate(commands) if "--verify-interpreter" in command)
        install_index = next(i for i, command in enumerate(commands) if "--editable" in command)
        installed = commands[install_index]
        assert set(installed[installed.index("--editable") + 1].removeprefix(".[").removesuffix("]").split(",")) == expected_extras
        assert Path(installed[installed.index("--report") + 1]).parent == root / ".venv"
        pip_commands = [command for command in commands if "pip" in command]
        assert all("--isolated" in command and "--require-virtualenv" in command for command in pip_commands)
        check_index = next(i for i, command in enumerate(commands) if command[-1] == "check")
        assert verify_index < install_index < check_index
        assert "-c" in commands[-1] and "from PySide6 import" in commands[-1][-1]


def test_external_install_overrides_are_excluded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("PIP_TARGET", "PIP_PREFIX", "PIP_USER", "PIP_CONFIG_FILE", "PYTHONPATH", "PYTHONUSERBASE", "VIRTUAL_ENV"):
        monkeypatch.setenv(key, str(tmp_path / "foreign"))
    observed = {}

    def record(args: list[str], *, cwd: Path, env: dict[str, str], check: bool) -> None:
        observed.update(env)
        assert args == ["local-venv-python"] and check and cwd == tmp_path

    monkeypatch.setattr(setup.subprocess, "run", record)
    setup.run_command(["local-venv-python"], tmp_path)
    assert observed["PIP_CONFIG_FILE"] == os.devnull
    assert not {"PIP_TARGET", "PIP_PREFIX", "PIP_USER", "PYTHONPATH", "PYTHONUSERBASE", "VIRTUAL_ENV"}.intersection(observed)


def test_failed_environment_verification_prevents_pip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "repo"
    make_checkout(root)
    make_environment(root)
    monkeypatch.setattr(setup, "check_runtime", lambda: None)
    calls = []

    def reject_verification(args: list[str], cwd: Path) -> None:
        calls.append(args)
        raise subprocess.CalledProcessError(1, args)

    monkeypatch.setattr(setup, "run_command", reject_verification)
    with pytest.raises(subprocess.CalledProcessError):
        setup.setup(root, False)
    assert len(calls) == 1 and "--verify-interpreter" in calls[0]


@pytest.mark.skipif(os.name != "nt", reason="Requires a genuine Windows 3.15.2 interpreter and venv")
def test_native_windows_verification_uses_local_interpreter(tmp_path: Path) -> None:
    import venv

    try:
        setup.check_runtime()
    except setup.SetupError as exc:
        pytest.skip(str(exc))
    root = tmp_path / "MPO with spaces"
    scripts = root / "scripts"
    scripts.mkdir(parents=True)
    helper = scripts / "setup_windows.py"
    shutil.copyfile(Path(setup.__file__), helper)
    env = root / ".venv"
    venv.EnvBuilder(with_pip=False).create(env)
    assert setup.check_destination(root)
    executable = env / "Scripts" / "python.exe"
    result = subprocess.run(
        [str(executable), "-I", str(helper), "--verify-interpreter"],
        cwd=tmp_path, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert str(executable) in result.stdout
    outside = subprocess.run(
        [sys.executable, "-I", str(helper), "--verify-interpreter"],
        cwd=tmp_path, capture_output=True, text=True, timeout=30,
    )
    assert outside.returncode != 0
    assert not (env / "install-report.json").exists()


def test_rejects_hardlinked_package_file_without_touching_other_project(tmp_path: Path) -> None:
    root = tmp_path / "MPO"
    make_environment(root)
    other = tmp_path / "shared-install.txt"
    other.write_text("other project data", encoding="utf-8")
    packages = root / ".venv" / "Lib" / "site-packages"
    packages.mkdir(parents=True)
    linked = packages / "shared.txt"
    os.link(other, linked)
    with pytest.raises(setup.SetupError):
        setup.check_destination(root)
    assert linked.samefile(other)
    assert other.read_text(encoding="utf-8") == "other project data"


@pytest.mark.parametrize("foreign", [False, True], ids=["same-checkout", "foreign-checkout"])
def test_existing_atticus_editable_points_to_this_checkout(tmp_path: Path, foreign: bool) -> None:
    import json

    root = tmp_path / "MPO checkout"
    make_environment(root)
    source = tmp_path / "Other MPO checkout" if foreign else root
    source.mkdir(exist_ok=True)
    marker = source / "source-marker"
    marker.touch()
    dist = root / ".venv" / "Lib" / "site-packages" / "atticus-5.0.1.dist-info"
    dist.mkdir(parents=True)
    (dist / "METADATA").write_text("Metadata-Version: 2.1\nName: atticus\nVersion: 5.0.1\n", encoding="utf-8")
    direct = dist / "direct_url.json"
    record = json.dumps({"url": source.as_uri(), "dir_info": {"editable": True}})
    direct.write_text(record, encoding="utf-8")
    if foreign:
        with pytest.raises(setup.SetupError):
            setup.check_destination(root)
    else:
        assert setup.check_destination(root) is True
    assert direct.read_text(encoding="utf-8") == record
    assert marker.is_file()


def test_install_failure_stops_before_checks_and_imports(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    commands: list[list[str]] = []

    def fail_editable(args: list[str], **kwargs: object) -> None:
        assert kwargs["check"] is True
        commands.append(args)
        if "--editable" in args:
            raise subprocess.CalledProcessError(42, args)

    monkeypatch.setattr(setup.subprocess, "run", fail_editable)
    with pytest.raises(subprocess.CalledProcessError) as caught:
        setup.install_dependencies(tmp_path, dev=False)
    assert caught.value.returncode == 42
    assert "--editable" in commands[-1]
    assert all("check" not in args and "-c" not in args for args in commands)


def test_smoke_import_failure_reaches_installer_caller(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Run the installer's real import program without site packages. All pip
    # subprocesses are replaced, so the regression requires no downloads.
    actual_run = subprocess.run
    commands: list[list[str]] = []

    def run_smoke(args: list[str], **kwargs: object) -> None:
        commands.append(args)
        if "-c" in args:
            idx = args.index("-c")
            actual_run(
                [sys.executable, "-I", "-S", *args[idx:]], cwd=tmp_path,
                capture_output=True, text=True, check=True, timeout=30,
            )

    monkeypatch.setattr(setup.subprocess, "run", run_smoke)
    with pytest.raises(subprocess.CalledProcessError) as caught:
        setup.install_dependencies(tmp_path, dev=True)
    assert "ModuleNotFoundError" in caught.value.stderr
    assert commands[-2][-1] == "check"
    assert "-c" in commands[-1]
