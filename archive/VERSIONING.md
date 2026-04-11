# VERSIONING.md

Versioning policy for ATTICUS.

Purpose:
- keep runtime versioning consistent across UI and packaging
- tell builders exactly what to bump and when
- prevent drift between in-code version constants and packaging metadata

---

## 1) Canonical version surfaces

ATTICUS currently exposes version information in two app-facing places and one framework-facing place:

### App version
These two values must stay synchronized:

1. `pyproject.toml`
   - `[project].version`
   - canonical packaging version

2. `core/types.py`
   - `APP_VERSION`
   - canonical runtime/UI display version

### Framework version
This is separate from the app/package version:

3. `core/types.py`
   - `FRAMEWORK_VERSION`
   - version of the ATTICUS framework/governance baseline

Rule:
- `pyproject.toml:[project].version` and `core/types.py:APP_VERSION` must match in the same patch.
- `FRAMEWORK_VERSION` changes only when the framework baseline actually changes.

---

## 2) Current version shape

Examples:
- prerelease app version: `5.0.0b6`
- runtime display version: `v5.0.0b6`
- framework version: `ATTICUS v6.4.1-HCII`

Normalization rule:
- packaging version in `pyproject.toml` has no leading `v`
- runtime `APP_VERSION` in `core/types.py` includes leading `v`

Example pair:
- `pyproject.toml` → `5.0.0b7`
- `APP_VERSION` → `v5.0.0b7`

---

## 3) Increment policy

### A. Prerelease / internal sprint builds
Use beta-style increments when the app is still in an active prerelease line.

Examples:
- `5.0.0b6` → `5.0.0b7`
- `5.0.0b7` → `5.0.0b8`

Use this when:
- the change is an internal sprint patch
- release stability is still being hardened
- the build is not being declared as the next stable patch release

### B. Patch release
Examples:
- `5.0.0` → `5.0.1`
- `5.0.1` → `5.0.2`

Use this when:
- changes are bugfixes only
- no intended breaking changes
- no substantial new feature surface

### C. Minor release
Examples:
- `5.0.2` → `5.1.0`
- `5.1.0` → `5.2.0`

Use this when:
- backward-compatible features are added
- contributor-visible capabilities expand materially
- the release meaningfully advances the product surface

### D. Major release
Examples:
- `5.2.0` → `6.0.0`

Use this when:
- breaking changes are introduced
- persistence or config compatibility changes require explicit migration
- architecture shifts invalidate prior assumptions for operators or contributors

---

## 4) Builder rule

When a patch changes the app version, the builder must:

1. update `pyproject.toml:[project].version`
2. update `core/types.py:APP_VERSION`
3. leave `FRAMEWORK_VERSION` unchanged unless the framework baseline changed
4. state the bump class explicitly in the PR summary:
   - prerelease
   - patch
   - minor
   - major
5. state the reason for the bump in one line

Required PR note format:

```text
Version bump:
- class: <prerelease|patch|minor|major>
- from: <old_version>
- to: <new_version>
- reason: <one-line justification>
```

---

## 5) Default rule for current repo state

If ATTICUS remains on the active prerelease track and a sprint lands without declaring a stable release, default to:

- `5.0.0bN` → `5.0.0bN+1`

Example:
- current: `5.0.0b6`
- next default prerelease bump: `5.0.0b7`

---

## 6) Framework version rule

`FRAMEWORK_VERSION` is not the same as the app version.

Change `FRAMEWORK_VERSION` only when one of the following is true:
- the ATTICUS framework/governance baseline changed
- a named framework release or patch was adopted
- the framework label shown to operators should intentionally change

Do not bump `FRAMEWORK_VERSION` just because the app received a code patch.

---

## 7) Contributor checklist

Before merging a version-changing patch, verify:
- [ ] `pyproject.toml` version updated
- [ ] `core/types.py:APP_VERSION` updated to match
- [ ] `FRAMEWORK_VERSION` changed only if intentional
- [ ] PR summary includes bump class and reason
- [ ] no version drift remains in the repo

---

## 8) Future improvement

Preferred long-term improvement:
- move to a single-source versioning model where `APP_VERSION` is derived from packaging metadata or a single version module
- keep runtime display formatting (`v...`) as a presentation concern rather than a second independent source of truth

Until then, this file is the governing policy.
