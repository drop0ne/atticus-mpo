"""
tests/test_committed_boundary_mark.py

Regression tests for the committed-boundary mark placement invariant.

The committed_end mark must be placed at "end-1c" (the last actual
character), never at tk.END (one position past the implicit trailing
newline).  Placing it at tk.END makes the cleanup delete(mark, "end-1c")
a backwards no-op, leaving stale preview text in the widget.
"""
from __future__ import annotations

import pytest

# ── 1. Source-level invariant checks ───────────────────────────────────


class TestBoundaryMarkSourceInvariant:
    """Every mark_set for committed_end must use 'end-1c', never tk.END."""

    @pytest.fixture(autouse=True)
    def _load_source(self) -> None:
        with open("ui/app.py", encoding="utf-8") as f:
            self.src = f.read()

    def test_no_mark_set_to_tk_end(self) -> None:
        """mark_set(committed_end, tk.END) must not appear."""
        for i, line in enumerate(self.src.splitlines(), 1):
            if "_committed_end_mark" in line and "mark_set" in line:
                assert "tk.END" not in line, (
                    f"Line {i}: mark_set uses tk.END instead of 'end-1c': "
                    f"{line.strip()}"
                )

    def test_mark_set_uses_end_minus_1c(self) -> None:
        """All mark_set calls for committed_end must target 'end-1c'."""
        mark_set_lines = [
            line.strip()
            for line in self.src.splitlines()
            if "_committed_end_mark" in line
            and "mark_set" in line
            and "1.0" not in line  # exclude init at "1.0"
        ]
        assert len(mark_set_lines) >= 2, "Expected at least 2 mark_set calls"
        for line in mark_set_lines:
            assert '"end-1c"' in line, (
                f"mark_set does not use 'end-1c': {line}"
            )

    def test_delete_targets_end_minus_1c(self) -> None:
        """All delete calls from committed_end must target 'end-1c'."""
        delete_lines = [
            line.strip()
            for line in self.src.splitlines()
            if "_committed_end_mark" in line and "delete" in line
        ]
        assert len(delete_lines) >= 2, "Expected at least 2 delete calls"
        for line in delete_lines:
            assert '"end-1c"' in line, (
                f"delete target is not 'end-1c': {line}"
            )

    def test_mark_gravity_is_left(self) -> None:
        """The mark must have left gravity for correct insert behavior."""
        assert 'mark_gravity(self._committed_end_mark, "left")' in self.src


# ── 2. Tk widget behavioral tests (skipped in headless CI) ─────────────


class TestBoundaryMarkBehavior:
    """Verify the mark placement invariant with a real Tk Text widget."""

    @pytest.fixture(autouse=True)
    def _setup_tk(self) -> None:
        tk = pytest.importorskip("tkinter")
        try:
            self.root = tk.Tk()
            self.root.withdraw()
        except tk.TclError:
            pytest.skip("No display available")
        self.text = tk.Text(self.root)
        self.mark = "committed_end"
        self.text.mark_set(self.mark, "1.0")
        self.text.mark_gravity(self.mark, "left")
        yield
        self.root.destroy()

    def test_mark_at_end_1c_allows_cleanup(self) -> None:
        """After mark at end-1c, delete(mark, end-1c) is a safe no-op."""
        self.text.insert("end", "committed content\n\n")
        self.text.mark_set(self.mark, "end-1c")

        mark_idx = self.text.index(self.mark)
        end_idx = self.text.index("end-1c")
        # Mark should be AT end-1c (same position) — delete is a no-op
        assert self.text.compare(self.mark, "<=", "end-1c"), (
            f"mark={mark_idx} should be <= end-1c={end_idx}"
        )

    def test_mark_at_tk_end_breaks_cleanup(self) -> None:
        """After mark at tk.END, delete(mark, end-1c) is a backwards no-op."""
        import tkinter as tk

        self.text.insert("end", "committed content\n\n")
        self.text.mark_set(self.mark, tk.END)

        # Mark should be PAST end-1c — this is the bug
        assert self.text.compare(self.mark, ">", "end-1c"), (
            "Expected mark at tk.END to be past end-1c"
        )

    def test_preview_cleanup_works_after_end_1c_placement(self) -> None:
        """Full round-trip: commit → preview → cleanup → re-commit."""
        # 1. Simulate committed content
        self.text.insert("end", "Turn 1 header\n")
        self.text.insert("end", "Turn 1 body\n\n")
        self.text.mark_set(self.mark, "end-1c")

        # 2. Simulate preview (inserted after mark, left gravity keeps mark)
        self.text.insert("end", "Preview header\n")
        self.text.insert("end", "Preview body\n\n")

        # Mark should be before end-1c now (preview is after mark)
        assert self.text.compare(self.mark, "<", "end-1c")

        # 3. Cleanup: delete from mark to end-1c
        self.text.delete(self.mark, "end-1c")

        # 4. Verify preview is gone, only committed content remains
        content = self.text.get("1.0", "end-1c")
        assert "Turn 1 header" in content
        assert "Turn 1 body" in content
        assert "Preview" not in content

    def test_preview_cleanup_fails_after_tk_end_placement(self) -> None:
        """Demonstrates the bug: mark at tk.END makes cleanup a no-op.

        When the mark is at tk.END, it stays PAST all content even after
        new inserts (Tk shifts marks that are after the insert position).
        So delete(mark, end-1c) is a backwards range → silent no-op →
        stale preview text survives.
        """
        import tkinter as tk

        # 1. Committed content, mark at tk.END (the bug)
        self.text.insert("end", "Turn 1 header\n")
        self.text.insert("end", "Turn 1 body\n\n")
        self.text.mark_set(self.mark, tk.END)

        # 2. Insert preview
        self.text.insert("end", "Preview header\n")
        self.text.insert("end", "Preview body\n\n")

        # 3. Attempt cleanup: delete from mark to end-1c
        self.text.delete(self.mark, "end-1c")

        # 4. BUG: preview is NOT cleaned up — mark is past end-1c
        content = self.text.get("1.0", "end-1c")
        assert "Preview" in content, (
            "Expected stale preview to survive (demonstrating the tk.END bug)"
        )
