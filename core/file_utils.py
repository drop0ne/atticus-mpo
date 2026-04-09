from __future__ import annotations

import zipfile
from pathlib import Path

from core.logging_config import get_logger
from core.trace_context import trace_fields

log = get_logger("file_utils")


def safe_extract_zip(zip_path: Path, extract_to: Path) -> list[Path]:
    """Safely extract a zip file while mitigating Zip Slip vulnerabilities."""
    extract_to = extract_to.resolve()
    extract_to.mkdir(parents=True, exist_ok=True)
    extracted_files: list[Path] = []

    log.debug("Extracting zip: %s → %s  %s", zip_path.name, extract_to.name, trace_fields())
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            member_path = (extract_to / member.filename).resolve()
            if not str(member_path).startswith(str(extract_to)):
                continue

            if member.is_dir():
                member_path.mkdir(parents=True, exist_ok=True)
                continue

            member_path.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member, "r") as source, open(member_path, "wb") as target:
                target.write(source.read())
            extracted_files.append(member_path)

    log.info("Extracted %d files from %s  %s", len(extracted_files), zip_path.name, trace_fields())
    return extracted_files
