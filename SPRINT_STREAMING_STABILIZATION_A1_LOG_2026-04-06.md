# Sprint A1 Execution Log - 2026-04-06

## A1.2: Stale Preview Cleanup in `_render_transcript()`

### Status: COMPLETE

### Root Cause (Confirmed)
- `_render_active_tail()` renders preview content after `_committed_end_mark` during streaming
- When the stream finalizes, `_render_transcript()` fast-path appends the committed turn at `tk.END` — after the stale preview
- Result: stale preview + committed turn both appear as duplicate headers

### Patch Applied

**File:** `ui/app.py`
**Lines changed:** 893-897 (inserted between existing lines 891-899)

```python
# A1.2: Remove stale preview content left by _render_active_tail()
# before the fast-path append or full rebuild proceeds.
self.transcript_text.config(state=tk.NORMAL)
self.transcript_text.delete(self._committed_end_mark, "end-1c")
self.transcript_text.config(state=tk.DISABLED)
```

**Location:** Top of `_render_transcript()`, after `cancel_stream()` and `get_transcript()`, before fast-path/full-rebuild logic.

**Mechanical effect:** Clears any residual preview content from the widget before either the fast-path append or full rebuild proceeds. Both paths then operate on a clean committed-content boundary.

### Validation

**Sprint-relevant tests (56 passed):**
```
tests/test_transcript_manager.py  — 21 passed
tests/test_d130.py                — 27 passed
tests/test_d131.py                —  8 passed
```

**Full test suite (1058 passed, 5 failed, 26 skipped):**
All 5 failures are pre-existing and unrelated to A1.2:
- `test_dev_lifecycle_has_directive` — stale assertion on DEV_LIFECYCLE.md wording
- `test_total_broad_catch_inventory` — broad-catch count drift from dependency updates
- `test_all_broad_catches_annotated` — same root cause as above
- `test_speak_returns_none_for_invalid_wav` — TTS service behavior change
- `test_cancel_calls_session` — mock setup issue in worker window test

No regressions introduced by A1.2.

### Scope Verification
- [x] Patch is minimal (5 lines inserted)
- [x] No Provider Kernel changes
- [x] No Gemma/Ollama changes
- [x] No DB schema changes
- [x] No bridge architecture changes
- [x] No scope bleed

---

## A1.4: Partial-Stop Retention

### Status: PENDING

---

## A1.5: Regression Tests

### Status: PENDING
