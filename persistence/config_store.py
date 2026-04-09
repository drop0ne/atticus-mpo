"""Configuration persistence for Atticus v4.0 alpha."""
from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import stat
import warnings
from pathlib import Path

from core.errors import WorkbenchError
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
        log.debug("keyring get failed for %r: %s", username, exc)
        return ""



def _keyring_set(username: str, value: str) -> None:
    try:
        import keyring

        keyring.set_password(_KEYRING_SERVICE, username, value)
    except Exception as exc:  # pragma: no cover  # keyring SDK boundary — can raise arbitrary backend errors
        log.warning("keyring set failed for %r: %s", username, exc)
        raise SecretStorageUnavailableError(
            "OS keyring write failed. Install/configure a keyring backend "
            "or set ATTICUS_INSECURE_PLAINTEXT=1 (or legacy WORKBENCH_INSECURE_PLAINTEXT=1) to use plaintext fallback.",
            detail=str(exc),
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



def save_config(cfg: ProgramSettings) -> Path:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    storable = settings_to_storable_dict(cfg)

    openai_from_env = bool(_env_value("ATTICUS_OPENAI_KEY"))
    anthropic_from_env = bool(_env_value("ATTICUS_ANTHROPIC_KEY"))
    gemini_from_env = bool(_env_value("ATTICUS_GEMINI_KEY"))
    insecure_opted_in = _insecure_plaintext_opted_in()

    has_openai_key = bool(cfg.openai_key) and not openai_from_env
    has_anthropic_key = bool(cfg.anthropic_key) and not anthropic_from_env
    has_gemini_key = bool(cfg.gemini_key) and not gemini_from_env

    if _keyring_available():
        if has_openai_key:
            _keyring_set("openai_key", cfg.openai_key.get_secret())
        if has_anthropic_key:
            _keyring_set("anthropic_key", cfg.anthropic_key.get_secret())
        if has_gemini_key:
            _keyring_set("gemini_key", cfg.gemini_key.get_secret())
        storable["openai_key"] = ""
        storable["anthropic_key"] = ""
        storable["gemini_key"] = ""
        log.info("API keys saved to OS keyring  %s", trace_fields())
    elif insecure_opted_in:
        warnings.warn(
            "API keys are being stored in plaintext at "
            f"{CONFIG_PATH} because ATTICUS_INSECURE_PLAINTEXT=1 (or legacy WORKBENCH_INSECURE_PLAINTEXT=1) is set. "
            "This is insecure. Use OS keyring or environment variables instead.",
            InsecureStorageWarning,
            stacklevel=2,
        )
        log.warning("API keys written to plaintext config: %s", CONFIG_PATH)
    else:
        storable["openai_key"] = ""
        storable["anthropic_key"] = ""
        storable["gemini_key"] = ""
        CONFIG_PATH.write_text(json.dumps(storable, indent=2), encoding="utf-8")
        _set_restrictive_permissions(CONFIG_PATH)
        if has_openai_key or has_anthropic_key or has_gemini_key:
            raise SecretStorageUnavailableError(
                "No secure key storage is available. Install the 'keyring' package, "
                "use ATTICUS_OPENAI_KEY / ATTICUS_ANTHROPIC_KEY / ATTICUS_GEMINI_KEY "
                "environment variables, or set ATTICUS_INSECURE_PLAINTEXT=1 "
                "(developer use only). Your API keys have NOT been saved — they remain active for this session only.",
                detail="keyring not available, ATTICUS_INSECURE_PLAINTEXT / WORKBENCH_INSECURE_PLAINTEXT not set",
            )
        return CONFIG_PATH

    CONFIG_PATH.write_text(json.dumps(storable, indent=2), encoding="utf-8")
    _set_restrictive_permissions(CONFIG_PATH)
    return CONFIG_PATH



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
