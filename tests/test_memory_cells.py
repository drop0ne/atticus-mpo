"""tests/test_memory_cells.py — memory cells, packs, validation, and compilation."""
from __future__ import annotations

from core.memory_cells import (
    CellPack,
    CellValidationError,
    MemoryCell,
    MemoryCellKind,
    MemoryCellRegistry,
    MergeStrategy,
    PromptCell,
    compile_system_prompt,
    get_cell_pack,
    get_memory_cell,
    get_registry,
    list_cell_packs,
    list_memory_cells,
    list_selectable_memory_cells,
    validate_memory_cell,
)
from core.types import ProviderName

# ─────────────────────────── fixtures ────────────────────────────────────────

def _make_cell(**kwargs: object) -> MemoryCell:
    defaults: dict[str, object] = {
        "cell_id": "test_cell_v1",
        "version": 1,
        "kind": MemoryCellKind.BEHAVIOR,
        "priority": 500,
        "scope": "global",
        "enabled": True,
        "provider_compatibility": (ProviderName.OPENAI, ProviderName.ANTHROPIC),
        "merge_strategy": MergeStrategy.APPEND,
        "content": "Do something useful.",
        "locked": False,
    }
    defaults.update(kwargs)
    return MemoryCell(**defaults)  # type: ignore[arg-type]


# ─────────────────────────── builtin cells ───────────────────────────────────

class TestBuiltinCells:
    def test_required_cells_exist(self) -> None:
        ids = {c.cell_id for c in list_memory_cells()}
        for required in (
            "atticus_identity_v1",
            "atticus_governance_v1",
            "engineering_behavior_v1",
            "strict_completion_v1",
            "critique_role_v1",
            "architect_role_v1",
            "openai_provider_shim_v1",
            "anthropic_provider_shim_v1",
            "gemini_provider_shim_v1",
        ):
            assert required in ids, f"Missing builtin cell: {required}"

    def test_locked_cells_exist(self) -> None:
        locked = [c for c in list_memory_cells() if c.locked]
        assert len(locked) >= 3

    def test_selectable_excludes_locked(self) -> None:
        selectable = list_selectable_memory_cells()
        assert selectable
        assert all(not c.locked for c in selectable)

    def test_provider_shims_are_provider_specific(self) -> None:
        oai_shim = get_memory_cell("openai_provider_shim_v1")
        assert oai_shim is not None
        assert ProviderName.OPENAI in oai_shim.provider_compatibility
        assert ProviderName.ANTHROPIC not in oai_shim.provider_compatibility

    def test_get_missing_cell_returns_none(self) -> None:
        assert get_memory_cell("nonexistent_xyz") is None

    def test_all_builtin_cells_pass_validation(self) -> None:
        for cell in list_memory_cells():
            errors = validate_memory_cell(cell)
            assert errors == [], f"Cell {cell.cell_id} failed validation: {errors}"


# ─────────────────────────── validation ──────────────────────────────────────

class TestCellValidation:
    def test_valid_cell_no_errors(self) -> None:
        assert validate_memory_cell(_make_cell()) == []

    def test_empty_cell_id(self) -> None:
        errors = validate_memory_cell(_make_cell(cell_id=""))
        fields = [e.field for e in errors]
        assert "cell_id" in fields

    def test_version_zero(self) -> None:
        errors = validate_memory_cell(_make_cell(version=0))
        assert any(e.field == "version" for e in errors)

    def test_negative_priority(self) -> None:
        errors = validate_memory_cell(_make_cell(priority=-1))
        assert any(e.field == "priority" for e in errors)

    def test_empty_scope(self) -> None:
        errors = validate_memory_cell(_make_cell(scope=""))
        assert any(e.field == "scope" for e in errors)

    def test_empty_content(self) -> None:
        errors = validate_memory_cell(_make_cell(content=""))
        assert any(e.field == "content" for e in errors)

    def test_empty_provider_compatibility(self) -> None:
        errors = validate_memory_cell(_make_cell(provider_compatibility=()))
        assert any(e.field == "provider_compatibility" for e in errors)

    def test_multiple_errors_returned(self) -> None:
        errors = validate_memory_cell(_make_cell(cell_id="", content="", version=0))
        assert len(errors) >= 3

    def test_validation_error_fields(self) -> None:
        err = CellValidationError("my_cell", "content", "must not be empty")
        assert err.cell_id == "my_cell"
        assert err.field == "content"
        assert "empty" in err.message


# ─────────────────────────── cell packs ──────────────────────────────────────

class TestCellPacks:
    def test_builtin_packs_exist(self) -> None:
        pack_ids = {p.pack_id for p in list_cell_packs()}
        for required in (
            "minimal",
            "engineering_standard",
            "strict_engineering",
            "bridge_critic",
            "bridge_architect",
        ):
            assert required in pack_ids, f"Missing builtin pack: {required}"

    def test_engineering_standard_contains_identity(self) -> None:
        pack = get_cell_pack("engineering_standard")
        assert pack is not None
        assert "atticus_identity_v1" in pack.cell_ids

    def test_bridge_critic_contains_critique_role(self) -> None:
        pack = get_cell_pack("bridge_critic")
        assert pack is not None
        assert "critique_role_v1" in pack.cell_ids

    def test_bridge_architect_contains_architect_role(self) -> None:
        pack = get_cell_pack("bridge_architect")
        assert pack is not None
        assert "architect_role_v1" in pack.cell_ids

    def test_get_missing_pack_returns_none(self) -> None:
        assert get_cell_pack("nonexistent_pack") is None

    def test_pack_len(self) -> None:
        pack = get_cell_pack("minimal")
        assert pack is not None
        assert len(pack) == 2

    def test_builtin_flag_set(self) -> None:
        pack = get_cell_pack("minimal")
        assert pack is not None
        assert pack.builtin is True


# ─────────────────────────── registry ────────────────────────────────────────

class TestMemoryCellRegistry:
    def test_register_valid_cell(self) -> None:
        reg = MemoryCellRegistry()
        cell = _make_cell(cell_id="custom_cell_v1")
        errors = reg.register_cell(cell)
        assert errors == []
        assert reg.get_cell("custom_cell_v1") is not None

    def test_register_invalid_cell_not_stored(self) -> None:
        reg = MemoryCellRegistry()
        cell = _make_cell(cell_id="", content="")
        errors = reg.register_cell(cell)
        assert len(errors) > 0
        # The cell should not have been added (empty id means dict[""] would be set)
        # But validation fails so it is NOT stored
        # Since cell_id="" the key would be "" — verify no new non-empty cell was added
        stored = [c for c in reg.list_cells() if c.cell_id not in {c2.cell_id for c2 in list_memory_cells()}]
        assert stored == []

    def test_register_custom_pack(self) -> None:
        reg = MemoryCellRegistry()
        pack = CellPack(
            pack_id="my_pack",
            name="My Pack",
            description="Test pack",
            cell_ids=("atticus_identity_v1",),
        )
        reg.register_pack(pack)
        assert reg.get_pack("my_pack") is not None

    def test_resolve_pack_cells_filters_by_provider(self) -> None:
        reg = MemoryCellRegistry()
        cells = reg.resolve_pack_cells("engineering_standard", ProviderName.OPENAI)
        assert cells
        for cell in cells:
            assert ProviderName.OPENAI in cell.provider_compatibility

    def test_resolve_missing_pack_returns_empty(self) -> None:
        reg = MemoryCellRegistry()
        assert reg.resolve_pack_cells("no_such_pack", ProviderName.OPENAI) == []

    def test_cells_for_provider_includes_locked(self) -> None:
        reg = MemoryCellRegistry()
        cells = reg.cells_for_provider(ProviderName.OPENAI, selected_cell_ids=[])
        cell_ids = {c.cell_id for c in cells}
        assert "atticus_identity_v1" in cell_ids
        assert "atticus_governance_v1" in cell_ids

    def test_cells_for_provider_includes_selected_unlocked(self) -> None:
        reg = MemoryCellRegistry()
        cells = reg.cells_for_provider(
            ProviderName.OPENAI,
            selected_cell_ids=["engineering_behavior_v1"],
        )
        assert any(c.cell_id == "engineering_behavior_v1" for c in cells)

    def test_cells_for_provider_excludes_unselected_unlocked(self) -> None:
        reg = MemoryCellRegistry()
        cells = reg.cells_for_provider(ProviderName.OPENAI, selected_cell_ids=[])
        cell_ids = {c.cell_id for c in cells}
        assert "engineering_behavior_v1" not in cell_ids

    def test_cells_for_provider_sorted_by_priority_desc(self) -> None:
        reg = MemoryCellRegistry()
        cells = reg.cells_for_provider(ProviderName.OPENAI, selected_cell_ids=[])
        priorities = [c.priority for c in cells]
        assert priorities == sorted(priorities, reverse=True)

    def test_module_registry_singleton(self) -> None:
        reg1 = get_registry()
        reg2 = get_registry()
        assert reg1 is reg2


# ─────────────────────────── compatibility ────────────────────────────────────

class TestCellCompatibility:
    def test_compatible_with_matching_provider(self) -> None:
        cell = _make_cell(provider_compatibility=(ProviderName.OPENAI,))
        assert cell.is_compatible_with(ProviderName.OPENAI)

    def test_not_compatible_with_other_provider(self) -> None:
        cell = _make_cell(provider_compatibility=(ProviderName.OPENAI,))
        assert not cell.is_compatible_with(ProviderName.ANTHROPIC)

    def test_shim_only_applies_to_its_provider(self) -> None:
        gemini_shim = get_memory_cell("gemini_provider_shim_v1")
        assert gemini_shim is not None
        assert gemini_shim.is_compatible_with(ProviderName.GEMINI)
        assert not gemini_shim.is_compatible_with(ProviderName.OPENAI)


# ─────────────────────────── prompt compilation ───────────────────────────────

class TestPromptCompilation:
    def test_compile_includes_locked_cells(self) -> None:
        compiled = compile_system_prompt(
            provider=ProviderName.OPENAI,
            base_system_prompt="",
            objective="",
            selected_cell_ids=[],
        )
        assert "atticus_identity_v1" in compiled.active_cell_ids
        assert "atticus_governance_v1" in compiled.active_cell_ids

    def test_compile_includes_provider_shim(self) -> None:
        compiled = compile_system_prompt(
            provider=ProviderName.GEMINI,
            base_system_prompt="",
            objective="",
            selected_cell_ids=[],
        )
        assert "gemini_provider_shim_v1" in compiled.active_cell_ids

    def test_compile_does_not_include_other_provider_shim(self) -> None:
        compiled = compile_system_prompt(
            provider=ProviderName.OPENAI,
            base_system_prompt="",
            objective="",
            selected_cell_ids=[],
        )
        assert "anthropic_provider_shim_v1" not in compiled.active_cell_ids

    def test_compile_includes_selected_unlocked_cell(self) -> None:
        compiled = compile_system_prompt(
            provider=ProviderName.OPENAI,
            base_system_prompt="",
            objective="",
            selected_cell_ids=["engineering_behavior_v1"],
        )
        assert "engineering_behavior_v1" in compiled.active_cell_ids

    def test_compile_excludes_unselected_unlocked_cell(self) -> None:
        compiled = compile_system_prompt(
            provider=ProviderName.OPENAI,
            base_system_prompt="",
            objective="",
            selected_cell_ids=[],
        )
        assert "engineering_behavior_v1" not in compiled.active_cell_ids

    def test_compile_includes_base_system_prompt(self) -> None:
        compiled = compile_system_prompt(
            provider=ProviderName.OPENAI,
            base_system_prompt="Custom operator note.",
            objective="",
            selected_cell_ids=[],
        )
        assert "Custom operator note." in compiled.system_prompt

    def test_compile_includes_objective(self) -> None:
        compiled = compile_system_prompt(
            provider=ProviderName.OPENAI,
            base_system_prompt="",
            objective="Build a useful tool.",
            selected_cell_ids=[],
        )
        assert "Build a useful tool." in compiled.system_prompt

    def test_layers_ordered_by_priority_desc(self) -> None:
        compiled = compile_system_prompt(
            provider=ProviderName.OPENAI,
            base_system_prompt="sys",
            objective="obj",
            selected_cell_ids=["engineering_behavior_v1"],
        )
        # Identity (1000) should appear before governance (900) before behavior (800)
        text = compiled.system_prompt
        identity_pos = text.find("atticus_identity_v1")
        governance_pos = text.find("atticus_governance_v1")
        behavior_pos = text.find("engineering_behavior_v1")
        assert identity_pos < governance_pos < behavior_pos

    def test_compile_returns_typed_result(self) -> None:
        from core.memory_cells import CompiledPrompt
        compiled = compile_system_prompt(
            provider=ProviderName.ANTHROPIC,
            base_system_prompt="",
            objective="",
            selected_cell_ids=[],
        )
        assert isinstance(compiled, CompiledPrompt)
        assert compiled.provider == ProviderName.ANTHROPIC
        assert isinstance(compiled.active_cell_ids, tuple)
        assert isinstance(compiled.layers, tuple)

    def test_compile_all_providers_returns_different_shims(self) -> None:
        """Each provider gets its own shim; compiled prompts differ."""
        prompts = {
            p: compile_system_prompt(
                provider=p, base_system_prompt="", objective="", selected_cell_ids=[]
            ).system_prompt
            for p in ProviderName
        }
        # Cloud providers get distinct shims; Ollama has no shim yet
        cloud_prompts = {k: v for k, v in prompts.items() if k != ProviderName.OLLAMA}
        assert len(set(cloud_prompts.values())) == 3


class TestAtticus641Cells:
    """Tests for the ATTICUS v6.4.1 cell archive ingestion."""

    def test_641_cells_registered(self) -> None:
        from core.memory_cells import ATTICUS_641_CELLS, get_registry
        registry = get_registry()
        for cell in ATTICUS_641_CELLS:
            assert registry.get_cell(cell.cell_id) is not None, f"Cell {cell.cell_id} not registered"

    def test_641_governance_cells_are_governance_kind(self) -> None:
        from core.memory_cells import ATTICUS_641_CELLS, MemoryCellKind
        gov_cells = [c for c in ATTICUS_641_CELLS if c.cell_id.startswith("atticus_gov_")]
        assert len(gov_cells) == 9
        for cell in gov_cells:
            assert cell.kind == MemoryCellKind.GOVERNANCE

    def test_641_runtime_cells_are_behavior_kind(self) -> None:
        from core.memory_cells import ATTICUS_641_CELLS, MemoryCellKind
        rt_cells = [c for c in ATTICUS_641_CELLS if "runtime" in c.cell_id or "alert" in c.cell_id or "overlay" in c.cell_id]
        for cell in rt_cells:
            assert cell.kind == MemoryCellKind.BEHAVIOR

    def test_641_cells_have_nonempty_content(self) -> None:
        from core.memory_cells import ATTICUS_641_CELLS
        for cell in ATTICUS_641_CELLS:
            assert len(cell.content) > 20, f"Cell {cell.cell_id} has too-short content"

    def test_641_cells_have_archive_provenance(self) -> None:
        from core.memory_cells import ATTICUS_641_CELLS
        for cell in ATTICUS_641_CELLS:
            assert "Archive:" in cell.metadata.notes, f"Cell {cell.cell_id} missing archive provenance"

    def test_641_governance_pack_exists(self) -> None:
        from core.memory_cells import get_cell_pack
        pack = get_cell_pack("atticus_641_governance")
        assert pack is not None
        assert len(pack.cell_ids) == 11

    def test_641_full_pack_exists(self) -> None:
        from core.memory_cells import get_cell_pack
        pack = get_cell_pack("atticus_641_full")
        assert pack is not None
        assert len(pack.cell_ids) >= 22

    def test_641_full_pack_compiles_for_all_providers(self) -> None:
        from core.memory_cells import compile_system_prompt, get_cell_pack
        pack = get_cell_pack("atticus_641_full")
        assert pack is not None
        for provider in (ProviderName.OPENAI, ProviderName.ANTHROPIC, ProviderName.GEMINI, ProviderName.OLLAMA):
            compiled = compile_system_prompt(
                provider=provider,
                base_system_prompt="",
                objective="test",
                selected_cell_ids=list(pack.cell_ids),
            )
            assert len(compiled.system_prompt) > 500
            assert len(compiled.active_cell_ids) > 10

    def test_641_cell_count(self) -> None:
        from core.memory_cells import ATTICUS_641_CELLS
        assert len(ATTICUS_641_CELLS) == 18


# ── Patch 3 / Patch 4 (KERNEL-STAB-v1): Ollama governance parity ──────────


class TestOllamaGovernanceParity:
    """Ollama must receive the same governance/identity cells as cloud
    providers after inclusion in _ALL_PROVIDERS."""

    def test_ollama_gets_governance_cells(self) -> None:
        compiled = compile_system_prompt(
            provider=ProviderName.OLLAMA,
            base_system_prompt="",
            objective="",
            selected_cell_ids=[],
        )
        assert "atticus_identity_v1" in compiled.active_cell_ids
        assert "atticus_governance_v1" in compiled.active_cell_ids

    def test_ollama_does_not_get_cloud_shims(self) -> None:
        compiled = compile_system_prompt(
            provider=ProviderName.OLLAMA,
            base_system_prompt="",
            objective="",
            selected_cell_ids=[],
        )
        assert "openai_provider_shim_v1" not in compiled.active_cell_ids
        assert "anthropic_provider_shim_v1" not in compiled.active_cell_ids
        assert "gemini_provider_shim_v1" not in compiled.active_cell_ids

    def test_ollama_cells_for_provider_returns_nonempty(self) -> None:
        registry = get_registry()
        cells = registry.cells_for_provider(ProviderName.OLLAMA, [])
        assert len(cells) > 0


class TestOllamaPromptCompilation:
    """Patch 4: Ollama prompt compilation baseline."""

    def test_ollama_compiles_with_selected_cells(self) -> None:
        compiled = compile_system_prompt(
            provider=ProviderName.OLLAMA,
            base_system_prompt="Local provider instructions.",
            objective="Test objective.",
            selected_cell_ids=["engineering_behavior_v1"],
        )
        assert "atticus_identity_v1" in compiled.active_cell_ids
        assert "engineering_behavior_v1" in compiled.active_cell_ids
        assert len(compiled.system_prompt) > 100

    def test_ollama_prompt_layers_include_objective(self) -> None:
        compiled = compile_system_prompt(
            provider=ProviderName.OLLAMA,
            base_system_prompt="",
            objective="Build a local tool.",
            selected_cell_ids=[],
        )
        assert any(layer.title == "objective" for layer in compiled.layers)

    def test_ollama_prompt_layers_include_base_prompt(self) -> None:
        compiled = compile_system_prompt(
            provider=ProviderName.OLLAMA,
            base_system_prompt="You are a local assistant.",
            objective="",
            selected_cell_ids=[],
        )
        assert any(
            layer.title == "operator-system-prompt" for layer in compiled.layers
        )


# ── Patch 9 (KERNEL-STAB-v1): PromptCell naming alias ────────────────────


class TestPromptCellAlias:
    """PromptCell must be a type alias for MemoryCell."""

    def test_prompt_cell_is_memory_cell(self) -> None:
        assert PromptCell is MemoryCell

    def test_prompt_cell_construction(self) -> None:
        cell = PromptCell(
            cell_id="alias_test_v1",
            version=1,
            kind=MemoryCellKind.BEHAVIOR,
            priority=500,
            scope="global",
            enabled=True,
            provider_compatibility=(ProviderName.OPENAI,),
            merge_strategy=MergeStrategy.APPEND,
            content="test via alias",
        )
        assert isinstance(cell, MemoryCell)
        assert cell.cell_id == "alias_test_v1"
