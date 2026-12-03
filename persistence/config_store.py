"""Configuration persistence for Atticus v4.0 alpha."""
from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import stat
import tempfile
import warnings
from pathlib import Path

from core.errors import ConfigError, WorkbenchError
from core.logging_config import get_logger
from core.trace_context import trace_fields
from core.types import ProgramSettings, SecretStr, settings_from_dict, settings_to_storable_dict

log = get_logger("config_store")

APP_DIR = Path.home() / ".atticus"
CONFIG_PATH = APP_DIR / "config.json"
_KEYRING_SERVICE = "atticus"


class SecretStorageUnavailableError(WorkbenchError):
    """Raised when no secure key storage path is available."""


class InsecureStorageWarning(UserWarning):
    """Issued when API keys are written to plaintext JSON."""



def _insecure_plaintext_opted_in() -> bool:
    return (
        os.environ.get("ATTICUS_INSECURE_PLAINTEXT", "").strip() == "1"
        or os.environ.get("WORKBENCH_INSECURE_PLAINTEXT", "").strip() == "1"
    )



def _keyring_available() -> bool:
    return importlib.util.find_spec("keyring") is not None



def _keyring_get(username: str) -> str:
    try:
        import keyring

        value = keyring.get_password(_KEYRING_SERVICE, username)
        return value or ""
    except Exception as exc:  # pragma: no cover  # keyring SDK boundary — can raise arbitrary backend errors
        log.debug("keyring get failed for %r (%s)", username, type(exc).__name__)
        return ""



def _keyring_set(username: str, value: str) -> None:
    try:
        import keyring

        keyring.set_password(_KEYRING_SERVICE, username, value)
    except Exception as exc:  # pragma: no cover  # keyring SDK boundary — can raise arbitrary backend errors
        log.warning("keyring set failed for %r (%s)", username, type(exc).__name__)
        raise SecretStorageUnavailableError(
            "OS keyring write failed. Install/configure a keyring backend "
            "and retry. Earlier credential writes in this save may already have completed.",
            detail=type(exc).__name__,
        ) from exc



def _env_value(name: str) -> str:
    legacy = name.replace("ATTICUS_", "WORKBENCH_")
    return os.environ.get(name, os.environ.get(legacy, ""))



def load_config() -> ProgramSettings:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    raw: dict[str, object] = {}
    insecure_opted_in = _insecure_plaintext_opted_in()

    if CONFIG_PATH.exists():
        try:
            raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:  # pragma: no cover
            log.warning("Failed to read config file, using defaults: %s  %s", exc, trace_fields())
            raw = {}

    cfg = settings_from_dict(raw)

    for env_name, key_name, attr_name, label in (
        ("ATTICUS_OPENAI_KEY", "openai_key", "openai_key", "OpenAI"),
        ("ATTICUS_ANTHROPIC_KEY", "anthropic_key", "anthropic_key", "Anthropic"),
        ("ATTICUS_GEMINI_KEY", "gemini_key", "gemini_key", "Gemini"),
    ):
        env_val = _env_value(env_name)
        current = getattr(cfg, attr_name)
        if env_val:
            cfg = _replace_key(cfg, **{attr_name.split('_')[0]: SecretStr(env_val)})
            log.info("%s key: loaded from environment variable", label)
            continue

        if _keyring_available():
            kr = _keyring_get(key_name)
            if kr:
                cfg = _replace_key(cfg, **{attr_name.split('_')[0]: SecretStr(kr)})
                log.info("%s key: loaded from OS keyring", label)
            elif current and not insecure_opted_in:
                log.warning(
                    "%s key found in plaintext config but ATTICUS_INSECURE_PLAINTEXT / WORKBENCH_INSECURE_PLAINTEXT is not set. Key dropped.",
                    label,
                )
                cfg = _replace_key(cfg, **{attr_name.split('_')[0]: SecretStr("")})
            elif current and insecure_opted_in:
                log.warning("%s key: loaded from plaintext config (insecure mode active)", label)
        elif insecure_opted_in:
            if current:
                log.warning("%s key: loaded from plaintext config (insecure mode active)", label)
        else:
            if current:
                log.warning(
                    "%s key found in plaintext config but keyring is not available and insecure mode is off. Key dropped.",
                    label,
                )
                cfg = _replace_key(cfg, **{attr_name.split('_')[0]: SecretStr("")})

    return cfg



def save_config(cfg: ProgramSettings, *, require_all: bool = False) -> Path:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    storable = settings_to_storable_dict(cfg)

    credentials = {"openai_key": cfg.openai_key, "anthropic_key": cfg.anthropic_key, "gemini_key": cfg.gemini_key}
    environment_fields: list[str] = []
    keys_to_store: dict[str, SecretStr] = {}
    for field, key in credentials.items():
        external = _env_value(f"ATTICUS_{field.upper()}")
        if external:
            if require_all and key.get_secret() != external:
                raise ConfigError(
                    f"The {field.removesuffix('_key')} credential is supplied by the environment. Use Apply "
                    "for a run-only override, or update that environment variable before saving."
                )
            environment_fields.append(field)
            storable[field] = ""
        elif key:
            keys_to_store[field] = key

    if _keyring_available():
        for name, key in keys_to_store.items():
            _keyring_set(name, key.get_secret())
        storable.update(dict.fromkeys(credentials, ""))
        log.info("API keys saved to OS keyring  %s", trace_fields())
    elif _insecure_plaintext_opted_in():
        if environment_fields and CONFIG_PATH.exists():
            # An environment override is temporary. Preserve the explicitly opted-in
            # credential already on disk instead of copying the override or erasing it.
            try:
                previous = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            except ValueError as exc:
                raise ConfigError("Cannot read stored credentials to preserve environment overrides.") from exc
            if not isinstance(previous, dict):
                raise ConfigError("Expected a settings object when preserving stored credentials.")
            for name in environment_fields:
                if isinstance(previous.get(name), str):
                    storable[name] = previous[name]
        warnings.warn(
            "API keys are being stored in plaintext at "
            f"{CONFIG_PATH} because ATTICUS_INSECURE_PLAINTEXT=1 (or legacy WORKBENCH_INSECURE_PLAINTEXT=1) is set. "
            "This is insecure. Use OS keyring or environment variables instead.",
            InsecureStorageWarning,
            stacklevel=2,
        )
        log.warning("API keys written to plaintext config: %s", CONFIG_PATH)
    else:
        storable.update(dict.fromkeys(credentials, ""))
        if keys_to_store:
            if not require_all:
                # Legacy callers persist non-secret settings even when credentials cannot be stored.
                _write_config_file(storable)
            raise SecretStorageUnavailableError(
                "No secure key storage is available. Install the 'keyring' package, "
                "use ATTICUS_OPENAI_KEY / ATTICUS_ANTHROPIC_KEY / ATTICUS_GEMINI_KEY "
                "environment variables, or explicitly opt into developer plaintext storage. Your API keys have NOT been saved.",
                detail="keyring not available, ATTICUS_INSECURE_PLAINTEXT / WORKBENCH_INSECURE_PLAINTEXT not set",
            )

    _write_config_file(storable)
    return CONFIG_PATH



def _write_config_file(data: dict[str, object]) -> None:
    """Replace the JSON file only after the complete candidate has been written."""
    fd, name = tempfile.mkstemp(dir=CONFIG_PATH.parent, prefix=".config-")
    temp_path = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, indent=2)
        _set_restrictive_permissions(temp_path)
        temp_path.replace(CONFIG_PATH)
    finally:
        temp_path.unlink(missing_ok=True)


def key_storage_status() -> dict[str, str]:
    openai_from_env = bool(_env_value("ATTICUS_OPENAI_KEY"))
    anthropic_from_env = bool(_env_value("ATTICUS_ANTHROPIC_KEY"))
    gemini_from_env = bool(_env_value("ATTICUS_GEMINI_KEY"))
    insecure = _insecure_plaintext_opted_in()
    kr = _keyring_available()

    if openai_from_env or anthropic_from_env or gemini_from_env:
        source = "environment variables (most secure)"
    elif kr:
        source = "OS keyring (secure)"
    elif insecure:
        source = "⚠ plaintext JSON (ATTICUS_INSECURE_PLAINTEXT=1 — developer mode; WORKBENCH_* alias accepted)"
    else:
        source = "⚠ session-only (no persistent storage — install keyring or use env vars)"

    return {
        "source": source,
        "keyring_available": str(kr),
        "insecure_mode": str(insecure),
        "env_openai": str(openai_from_env),
        "env_anthropic": str(anthropic_from_env),
        "env_gemini": str(gemini_from_env),
        "config_path": str(CONFIG_PATH),
    }



def _set_restrictive_permissions(path: Path) -> None:
    with contextlib.suppress(OSError):
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)



def _replace_key(
    cfg: ProgramSettings,
    openai: SecretStr | None = None,
    anthropic: SecretStr | None = None,
    gemini: SecretStr | None = None,
) -> ProgramSettings:
    from dataclasses import replace as dc_replace

    # Use explicit keyword args instead of **dict to satisfy mypy strict
    if openai is not None and anthropic is not None and gemini is not None:
        return dc_replace(cfg, openai_key=openai, anthropic_key=anthropic, gemini_key=gemini)
    if openai is not None and anthropic is not None:
        return dc_replace(cfg, openai_key=openai, anthropic_key=anthropic)
    if openai is not None and gemini is not None:
        return dc_replace(cfg, openai_key=openai, gemini_key=gemini)
    if anthropic is not None and gemini is not None:
        return dc_replace(cfg, anthropic_key=anthropic, gemini_key=gemini)
    if openai is not None:
        return dc_replace(cfg, openai_key=openai)
    if anthropic is not None:
        return dc_replace(cfg, anthropic_key=anthropic)
    if gemini is not None:
        return dc_replace(cfg, gemini_key=gemini)
    return cfg
