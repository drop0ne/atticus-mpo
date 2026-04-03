from __future__ import annotations

import zipfile
from pathlib import Path

from core.file_utils import safe_extract_zip


def test_safe_extract_zip_extracts_normal_files(tmp_path: Path) -> None:
    zip_path = tmp_path / "sample.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("notes/readme.md", "hello")
        zf.writestr("config/app.yaml", "x: 1")

    extract_to = tmp_path / "workspace"
    extracted = safe_extract_zip(zip_path, extract_to)

    extracted_rel = sorted(p.relative_to(extract_to).as_posix() for p in extracted)
    assert extracted_rel == ["config/app.yaml", "notes/readme.md"]
    assert (extract_to / "notes" / "readme.md").read_text(encoding="utf-8") == "hello"


def test_safe_extract_zip_skips_zip_slip_entries(tmp_path: Path) -> None:
    zip_path = tmp_path / "malicious.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("../escape.txt", "nope")
        zf.writestr("safe.txt", "ok")

    extract_to = tmp_path / "workspace"
    extracted = safe_extract_zip(zip_path, extract_to)

    assert [p.name for p in extracted] == ["safe.txt"]
    assert not (tmp_path / "escape.txt").exists()
    assert (extract_to / "safe.txt").read_text(encoding="utf-8") == "ok"
