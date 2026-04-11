# SECURITY.md — ATTICUS

## Secret handling

ATTICUS uses `SecretStr` for provider credentials.

Properties:
- `repr()` and `str()` are redacted
- raw secrets are only accessed through explicit getters at controlled boundaries
- secrets must never appear in logs, exports, exceptions, or UI diagnostics

## Key storage policy

ATTICUS uses a deny-by-default storage policy.

Resolution order on load:
1. environment variables
2. OS keyring (when available)
3. explicit insecure plaintext fallback only when enabled by operator intent

ATTICUS accepts both canonical and legacy environment variable prefixes where supported for compatibility, but ATTICUS naming is the primary path.

## Runtime paths

Canonical runtime path:
- `~/.atticus/`

This directory is used for:
- config
- model cache
- logs
- transcript/session database

Legacy migration from `~/.dual_llm_workbench/` is copy-based and leaves the old path intact as a backup.

## Logs

ATTICUS logging must not leak provider keys or secret values.

Logs may contain:
- provider error class names
- sanitized request diagnostics
- environment/package state

Logs must not contain:
- raw API keys
- raw secret config dumps
- unsafe serialized runtime state that includes secrets

## Profile import/export

Profile export is non-secret by default.

Rules:
- exporting profiles must not silently include keys
- importing profiles must not wipe existing keys when incoming key fields are blank
- secret export/import, if ever implemented, must remain explicitly opt-in and clearly labeled

## Provider model catalogs

Model catalogs may expose metadata such as:
- display labels
- source (live/cache/fallback)
- context limits
- capability hints

This metadata must not be treated as secret.
Provider discovery logic should stay outside the UI layer.

## Unsafe tools

Any code-execution or sandbox-adjacent plugin remains default-off.
Enabling unsafe runtime behavior must require explicit operator action and, where applicable, an environment gate.

## Environment diagnostics

Environment diagnostics are intended for operator troubleshooting and should show:
- interpreter path
- Python version
- package availability
- pip/venv details

They must not reveal secrets.
