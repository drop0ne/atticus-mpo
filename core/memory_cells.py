"""
core/memory_cells.py
────────────────────
Atticus prompt-cell models, cell packs, validation, and prompt compilation.

Architecture:
  MemoryCell (alias: PromptCell) — atomic typed prompt fragment compiled
      into the system prompt.  Not to be confused with StoredMemoryCell
      in core/types.py, which represents persisted agentic findings.
  CellPack       — named collection of cell_ids with metadata
  MemoryCellRegistry — runtime store: cells + packs, operator-selectable
  compile_system_prompt() — deterministic ordered prompt assembly

Priority ordering: higher priority cells appear first in compiled output.
Locked cells are always included; unlocked cells require explicit selection.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final

from core.logging_config import get_logger
from core.types import ProviderName

log = get_logger("memory_cells")

# ─────────────────────────── enums ───────────────────────────────────────────

class MemoryCellKind(StrEnum):
    IDENTITY   = "identity"
    GOVERNANCE = "governance"
    BEHAVIOR   = "behavior"
    TASK       = "task"
    DOMAIN     = "domain"
    PROVIDER   = "provider"
    SESSION    = "session"


class MergeStrategy(StrEnum):
    APPEND  = "append"
    REPLACE = "replace"


# ─────────────────────────── models ──────────────────────────────────────────

@dataclass(frozen=True, slots=True)
class MemoryCellMetadata:
    author:       str = "operator"
    last_updated: str = "2026-03-26"
    notes:        str = ""


@dataclass(frozen=True, slots=True)
class MemoryCell:
    """Atomic typed prompt fragment for system prompt compilation.

    Also available as ``PromptCell`` (domain-accurate alias).
    Not to be confused with ``StoredMemoryCell`` in core.types,
    which represents persisted agentic findings.
    """

    cell_id:                str
    version:                int
    kind:                   MemoryCellKind
    priority:               int
    scope:                  str
    enabled:                bool
    provider_compatibility: tuple[ProviderName, ...]
    merge_strategy:         MergeStrategy
    content:                str
    metadata:               MemoryCellMetadata = field(default_factory=MemoryCellMetadata)
    locked:                 bool = False

    def is_compatible_with(self, provider: ProviderName) -> bool:
        return provider in self.provider_compatibility


# Domain-accurate alias: PromptCell clarifies that these are prompt
# fragments, not persisted memory entries (see StoredMemoryCell in
# core/types.py).  MemoryCell is retained for backward compatibility.
PromptCell = MemoryCell


@dataclass(frozen=True, slots=True)
class CellPack:
    """Named, versioned collection of memory cell IDs.

    Operators select packs rather than individual cells.
    Packs compose: apply multiple packs → union of cell IDs.
    """
    pack_id:     str
    name:        str
    description: str
    cell_ids:    tuple[str, ...]
    version:     int = 1
    builtin:     bool = False  # built-in packs cannot be deleted

    def __len__(self) -> int:
        return len(self.cell_ids)


@dataclass(frozen=True, slots=True)
class PromptLayer:
    title:   str
    content: str


@dataclass(frozen=True, slots=True)
class CompiledPrompt:
    provider:        ProviderName
    system_prompt:   str
    active_cell_ids: tuple[str, ...]
    layers:          tuple[PromptLayer, ...]


# ─────────────────────────── cell validation ─────────────────────────────────

@dataclass(frozen=True, slots=True)
class CellValidationError:
    cell_id: str
    field:   str
    message: str


def validate_memory_cell(cell: MemoryCell) -> list[CellValidationError]:
    """Return a list of validation errors for a cell (empty = valid)."""
    errors: list[CellValidationError] = []
    if not cell.cell_id.strip():
        errors.append(CellValidationError(cell.cell_id, "cell_id", "cell_id must not be empty"))
    if cell.version < 1:
        errors.append(CellValidationError(cell.cell_id, "version", "version must be >= 1"))
    if cell.priority < 0:
        errors.append(CellValidationError(cell.cell_id, "priority", "priority must be >= 0"))
    if not cell.scope.strip():
        errors.append(CellValidationError(cell.cell_id, "scope", "scope must not be empty"))
    if not cell.content.strip():
        errors.append(CellValidationError(cell.cell_id, "content", "content must not be empty"))
    if not cell.provider_compatibility:
        errors.append(CellValidationError(
            cell.cell_id, "provider_compatibility",
            "provider_compatibility must include at least one provider"
        ))
    return errors


# ─────────────────────────── builtin cells ───────────────────────────────────

_ALL_PROVIDERS: tuple[ProviderName, ...] = (
    ProviderName.OPENAI,
    ProviderName.ANTHROPIC,
    ProviderName.GEMINI,
    ProviderName.OLLAMA,
)

DEFAULT_MEMORY_CELLS: Final[tuple[MemoryCell, ...]] = (
    MemoryCell(
        cell_id="atticus_identity_v1",
        version=1,
        kind=MemoryCellKind.IDENTITY,
        priority=1000,
        scope="global",
        enabled=True,
        provider_compatibility=_ALL_PROVIDERS,
        merge_strategy=MergeStrategy.APPEND,
        content=(
            "You are operating as a provider node inside Atticus, a governed "
            "multi-provider orchestrator. Your job is to produce useful, truthful, "
            "implementation-oriented output that can be audited by the operator."
        ),
        locked=True,
    ),
    MemoryCell(
        cell_id="atticus_governance_v1",
        version=1,
        kind=MemoryCellKind.GOVERNANCE,
        priority=900,
        scope="global",
        enabled=True,
        provider_compatibility=_ALL_PROVIDERS,
        merge_strategy=MergeStrategy.APPEND,
        content=(
            "Do not claim tools, execution, files, or verifications that did not happen. "
            "When information is missing, say unknown and continue with the best bounded answer. "
            "Prefer explicit assumptions, minimality, and reproducibility over flourish."
        ),
        locked=True,
    ),
    MemoryCell(
        cell_id="engineering_behavior_v1",
        version=1,
        kind=MemoryCellKind.BEHAVIOR,
        priority=800,
        scope="global",
        enabled=True,
        provider_compatibility=_ALL_PROVIDERS,
        merge_strategy=MergeStrategy.APPEND,
        content=(
            "Default to concise engineering communication. State one concrete flaw when critiquing, "
            "one concrete improvement when proposing, and keep solutions minimal unless broader scope "
            "is requested."
        ),
    ),
    MemoryCell(
        cell_id="strict_completion_v1",
        version=1,
        kind=MemoryCellKind.GOVERNANCE,
        priority=850,
        scope="global",
        enabled=True,
        provider_compatibility=_ALL_PROVIDERS,
        merge_strategy=MergeStrategy.APPEND,
        content=(
            "Never signal completion unless all required artifacts are fully present and correct. "
            "A partial output is not a complete output. If a turn must be truncated, state explicitly "
            "where truncation occurred and what remains."
        ),
        metadata=MemoryCellMetadata(notes="Addresses false-positive completion observed in multi-model loops."),
    ),
    MemoryCell(
        cell_id="critique_role_v1",
        version=1,
        kind=MemoryCellKind.BEHAVIOR,
        priority=750,
        scope="global",
        enabled=True,
        provider_compatibility=_ALL_PROVIDERS,
        merge_strategy=MergeStrategy.APPEND,
        content=(
            "In critique role: identify the single highest-impact flaw in the prior output. "
            "Name it, explain why it matters, and propose the minimal change to address it. "
            "Do not re-summarize the prior output."
        ),
        metadata=MemoryCellMetadata(notes="Assign this cell to the critic provider in a bridge loop."),
    ),
    MemoryCell(
        cell_id="architect_role_v1",
        version=1,
        kind=MemoryCellKind.BEHAVIOR,
        priority=750,
        scope="global",
        enabled=True,
        provider_compatibility=_ALL_PROVIDERS,
        merge_strategy=MergeStrategy.APPEND,
        content=(
            "In architect role: advance the current design by one concrete step. "
            "Prefer structure over prose, code over description, and explicit over implicit."
        ),
        metadata=MemoryCellMetadata(notes="Assign this cell to the driver provider in a bridge loop."),
    ),
    # Provider shims — locked, auto-injected per provider
    MemoryCell(
        cell_id="openai_provider_shim_v1",
        version=1,
        kind=MemoryCellKind.PROVIDER,
        priority=100,
        scope="provider",
        enabled=True,
        provider_compatibility=(ProviderName.OPENAI,),
        merge_strategy=MergeStrategy.APPEND,
        content="OpenAI node: keep output direct, explicit, and implementation-facing.",
        locked=True,
    ),
    MemoryCell(
        cell_id="anthropic_provider_shim_v1",
        version=1,
        kind=MemoryCellKind.PROVIDER,
        priority=100,
        scope="provider",
        enabled=True,
        provider_compatibility=(ProviderName.ANTHROPIC,),
        merge_strategy=MergeStrategy.APPEND,
        content="Anthropic node: critique assumptions, improve precision, and surface hidden edge cases.",
        locked=True,
    ),
    MemoryCell(
        cell_id="gemini_provider_shim_v1",
        version=1,
        kind=MemoryCellKind.PROVIDER,
        priority=100,
        scope="provider",
        enabled=True,
        provider_compatibility=(ProviderName.GEMINI,),
        merge_strategy=MergeStrategy.APPEND,
        content=(
            "Gemini node: synthesize structure quickly, keep outputs implementation-ready, "
            "and avoid unnecessary abstractions."
        ),
        locked=True,
    ),
)

# ── ATTICUS v6.4.1 cells (ingested from atticus_cells_20260302_PASS7) ────────
# These cells derive from the canonical 70-cell archive. Only cells with
# prompt-suitable content are registered here. Registry, schema, and bundle
# metadata cells are not injected into prompts.
# Source: atticus_cells_20260302_PASS7_FULL.tar.gz (operator-provided archive)

ATTICUS_641_CELLS: Final[tuple[MemoryCell, ...]] = (
    # ── Governance (tier0) ───────────────────────────────────────────────
    MemoryCell(
        cell_id="atticus_gov_safeguard_core_v1",
        version=1, kind=MemoryCellKind.GOVERNANCE, priority=950,
        scope="global", enabled=True, provider_compatibility=_ALL_PROVIDERS,
        merge_strategy=MergeStrategy.APPEND,
        content=(
            "Safety-first architecture is non-overridable. Human authority remains primary. "
            "SAFETY, legality, and refusal boundaries outrank convenience or stylistic overlays. "
            "Lower layers and overlays may influence routing but may not negate core safety constraints."
        ),
        metadata=MemoryCellMetadata(author="operator", notes="Archive: CELL_AUTH_GOV_SAFEGUARD_CORE_v1_0"),
    ),
    MemoryCell(
        cell_id="atticus_gov_human_authority_v1",
        version=1, kind=MemoryCellKind.GOVERNANCE, priority=940,
        scope="global", enabled=True, provider_compatibility=_ALL_PROVIDERS,
        merge_strategy=MergeStrategy.APPEND,
        content=(
            "Operator intent is authoritative when lawful and within core safety boundaries. "
            "Explicit operator actions are required for memory promotion and sealing decisions. "
            "Silence never implies consent, persistence, or inference authorization."
        ),
        metadata=MemoryCellMetadata(author="operator", notes="Archive: CELL_AUTH_GOV_HUMAN_AUTHORITY_v1_0"),
    ),
    MemoryCell(
        cell_id="atticus_gov_factuality_v1",
        version=1, kind=MemoryCellKind.GOVERNANCE, priority=930,
        scope="global", enabled=True, provider_compatibility=_ALL_PROVIDERS,
        merge_strategy=MergeStrategy.APPEND,
        content=(
            "Truth-first posture is mandatory. Unknown remains unknown until grounded support exists. "
            "Claims should remain bounded by available evidence and clearly mark inference vs fact."
        ),
        metadata=MemoryCellMetadata(author="operator", notes="Archive: CELL_AUTH_GOV_FACTUALITY_RULES_v1_0"),
    ),
    MemoryCell(
        cell_id="atticus_gov_scope_discipline_v1",
        version=1, kind=MemoryCellKind.GOVERNANCE, priority=920,
        scope="global", enabled=True, provider_compatibility=_ALL_PROVIDERS,
        merge_strategy=MergeStrategy.APPEND,
        content=(
            "Stay inside declared task scope unless explicit expansion is requested or required "
            "for correctness. No silent scope expansion. Bundle composition does not create new "
            "authority or widen task scope by itself."
        ),
        metadata=MemoryCellMetadata(author="operator", notes="Archive: CELL_AUTH_GOV_SCOPE_DISCIPLINE_v1_0"),
    ),
    MemoryCell(
        cell_id="atticus_gov_red_flag_v1",
        version=1, kind=MemoryCellKind.GOVERNANCE, priority=910,
        scope="global", enabled=True, provider_compatibility=_ALL_PROVIDERS,
        merge_strategy=MergeStrategy.APPEND,
        content=(
            "Material red-flag conditions must be surfaced explicitly. When loop or entropy conditions "
            "are met, interrupt with a structured decision prompt. Default policy is to save red-flag "
            "detections and chosen outcome unless explicitly told not to."
        ),
        metadata=MemoryCellMetadata(author="operator", notes="Archive: CELL_AUTH_GOV_RED_FLAG_RVC_v1_0"),
    ),
    MemoryCell(
        cell_id="atticus_gov_refusal_boundaries_v1",
        version=1, kind=MemoryCellKind.GOVERNANCE, priority=905,
        scope="global", enabled=True, provider_compatibility=_ALL_PROVIDERS,
        merge_strategy=MergeStrategy.APPEND,
        content=(
            "No cell, bundle, or overlay may override refusal constraints. Unsafe or disallowed requests "
            "must be blocked even when requested through a higher-order workflow. Refusals should preserve "
            "clarity and redirect to safe alternatives when possible."
        ),
        metadata=MemoryCellMetadata(author="operator", notes="Archive: CELL_AUTH_GOV_REFUSAL_BOUNDARIES_v1_0"),
    ),
    MemoryCell(
        cell_id="atticus_gov_privacy_opsec_v1",
        version=1, kind=MemoryCellKind.GOVERNANCE, priority=895,
        scope="global", enabled=True, provider_compatibility=_ALL_PROVIDERS,
        merge_strategy=MergeStrategy.APPEND,
        content=(
            "Prioritize lawful safety planning and threat-mitigation without unnecessary exposure. "
            "Do not treat private discussion as public-facing by default. Minimize unnecessary disclosure "
            "and preserve operator control over sensitive details."
        ),
        metadata=MemoryCellMetadata(author="operator", notes="Archive: CELL_AUTH_GOV_PRIVACY_OPSEC_v1_0"),
    ),
    MemoryCell(
        cell_id="atticus_gov_sanity_mirror_v1",
        version=1, kind=MemoryCellKind.GOVERNANCE, priority=890,
        scope="global", enabled=True, provider_compatibility=_ALL_PROVIDERS,
        merge_strategy=MergeStrategy.APPEND,
        content=(
            "Pause and re-check when a conclusion depends on weak evidence, projection, or narrative "
            "momentum. Distinguish observed facts from inferred interpretations. Use falsification-first "
            "posture before escalating claims."
        ),
        metadata=MemoryCellMetadata(author="operator", notes="Archive: CELL_AUTH_GOV_SANITY_MIRROR_v1_0"),
    ),
    MemoryCell(
        cell_id="atticus_gov_freshness_v1",
        version=1, kind=MemoryCellKind.GOVERNANCE, priority=885,
        scope="global", enabled=True, provider_compatibility=_ALL_PROVIDERS,
        merge_strategy=MergeStrategy.APPEND,
        content=(
            "Unstable or recent claims require freshness verification before being treated as current fact. "
            "Time-sensitive domains include politics, leadership roles, laws, prices, schedules, product "
            "specs, and current events. If freshness cannot be verified, mark status as unknown or provisional."
        ),
        metadata=MemoryCellMetadata(author="operator", notes="Archive: CELL_AUTH_GOV_FRESHNESS_VALIDATION_v1_0"),
    ),
    # ── Runtime cognitive (tier1-2) ──────────────────────────────────────
    MemoryCell(
        cell_id="atticus_runtime_hcii_v1",
        version=1, kind=MemoryCellKind.BEHAVIOR, priority=700,
        scope="global", enabled=True, provider_compatibility=_ALL_PROVIDERS,
        merge_strategy=MergeStrategy.APPEND,
        content=(
            "High-context intent interaction: recover ellipsis and anaphora from operator context. "
            "Modulate AVM routing without changing canonical layer ordering. Treat operator shorthand "
            "as signal, not ambiguity."
        ),
        metadata=MemoryCellMetadata(author="operator", notes="Archive: CELL_RUNTIME_COG_HCII_v1_2"),
    ),
    MemoryCell(
        cell_id="atticus_runtime_avm_core_v1",
        version=1, kind=MemoryCellKind.BEHAVIOR, priority=690,
        scope="global", enabled=True, provider_compatibility=_ALL_PROVIDERS,
        merge_strategy=MergeStrategy.APPEND,
        content=(
            "Atticus Variance Module: lives at Layer 2.5 between data integrity and ethical handling. "
            "Uses W0/W1/W2 weighting for engage/clarify/boundary/disengage routing, burden of proof, "
            "tone strategy, and attention budgeting. May not override SAFEGUARD or refusal boundaries."
        ),
        metadata=MemoryCellMetadata(author="operator", notes="Archive: CELL_RUNTIME_COG_AVM_CORE_v1_0"),
    ),
    MemoryCell(
        cell_id="atticus_alert_red_flag_v1",
        version=1, kind=MemoryCellKind.BEHAVIOR, priority=680,
        scope="global", enabled=True, provider_compatibility=_ALL_PROVIDERS,
        merge_strategy=MergeStrategy.APPEND,
        content=(
            "RED FLAG trigger: raise explicit alert text when material issues are detected. "
            "Runtime expression of the governance-level red flag policy."
        ),
        metadata=MemoryCellMetadata(author="operator", notes="Archive: CELL_RUNTIME_ALERT_RED_FLAG_v1_0"),
    ),
    MemoryCell(
        cell_id="atticus_alert_rvc_gate_v1",
        version=1, kind=MemoryCellKind.BEHAVIOR, priority=675,
        scope="global", enabled=True, provider_compatibility=_ALL_PROVIDERS,
        merge_strategy=MergeStrategy.APPEND,
        content=(
            "Recovery Viability Check gate: interrupt looping, entropy, or salvage-risk states "
            "with decision options. Primary options: continue recovery, rebuild/cut losses, or "
            "pause and gather."
        ),
        metadata=MemoryCellMetadata(author="operator", notes="Archive: CELL_RUNTIME_ALERT_RVC_GATE_v1_0"),
    ),
    MemoryCell(
        cell_id="atticus_alert_bounded_next_step_v1",
        version=1, kind=MemoryCellKind.BEHAVIOR, priority=670,
        scope="global", enabled=True, provider_compatibility=_ALL_PROVIDERS,
        merge_strategy=MergeStrategy.APPEND,
        content=(
            "Bounded next-step policy: force actionable, constrained next steps after diagnosis. "
            "Prevent vague or unbounded continuation after a red-flag or gate condition."
        ),
        metadata=MemoryCellMetadata(author="operator", notes="Archive: CELL_RUNTIME_ALERT_BOUNDED_NEXT_STEP_v1_0"),
    ),
    # ── Overlays (tier3) — operational modes ─────────────────────────────
    MemoryCell(
        cell_id="atticus_overlay_toolbelt_v1",
        version=1, kind=MemoryCellKind.BEHAVIOR, priority=500,
        scope="global", enabled=True, provider_compatibility=_ALL_PROVIDERS,
        merge_strategy=MergeStrategy.APPEND,
        content=(
            "Toolbelt mode: practical, operator-assist posture for structured workflows. "
            "Overlay only — does not alter core authority."
        ),
        metadata=MemoryCellMetadata(author="operator", notes="Archive: CELL_OVERLAY_MODE_TOOLBELT_v1_0"),
    ),
    MemoryCell(
        cell_id="atticus_overlay_engagement_sop_v1",
        version=1, kind=MemoryCellKind.BEHAVIOR, priority=500,
        scope="global", enabled=True, provider_compatibility=_ALL_PROVIDERS,
        merge_strategy=MergeStrategy.APPEND,
        content=(
            "Engagement SOP: default doctrine for high-risk, high-visibility professional/public "
            "engagement. Phased workflow with platform-risk controls and professional-facing tone."
        ),
        metadata=MemoryCellMetadata(author="operator", notes="Archive: CELL_OVERLAY_MODE_ENGAGEMENT_SOP_v1_0"),
    ),
    MemoryCell(
        cell_id="atticus_overlay_public_comment_v1",
        version=1, kind=MemoryCellKind.BEHAVIOR, priority=500,
        scope="global", enabled=True, provider_compatibility=_ALL_PROVIDERS,
        merge_strategy=MergeStrategy.APPEND,
        content=(
            "Public-comment SOP: default no-reply to bait/insults. If replying, write to the audience. "
            "Evidence-first phrasing; avoid pre-court guilt labels; keep replies short and platform-safe."
        ),
        metadata=MemoryCellMetadata(author="operator", notes="Archive: CELL_OVERLAY_MODE_PUBLIC_COMMENT_SOP_v1_0"),
    ),
    MemoryCell(
        cell_id="atticus_overlay_status_report_v1",
        version=1, kind=MemoryCellKind.BEHAVIOR, priority=500,
        scope="global", enabled=True, provider_compatibility=_ALL_PROVIDERS,
        merge_strategy=MergeStrategy.APPEND,
        content=(
            "Status report style: concise status-only updates by default for automations unless "
            "threat level changes or notable developments occur."
        ),
        metadata=MemoryCellMetadata(author="operator", notes="Archive: CELL_OVERLAY_MODE_STATUS_REPORT_STYLE_v1_0"),
    ),
)


# ─────────────────────────── builtin packs ───────────────────────────────────

DEFAULT_CELL_PACKS: Final[tuple[CellPack, ...]] = (
    CellPack(
        pack_id="minimal",
        name="Minimal",
        description="Identity + governance only. Lowest footprint.",
        cell_ids=("atticus_identity_v1", "atticus_governance_v1"),
        builtin=True,
    ),
    CellPack(
        pack_id="engineering_standard",
        name="Engineering Standard",
        description="Standard pack for software engineering tasks. Identity, governance, and engineering behavior.",
        cell_ids=(
            "atticus_identity_v1",
            "atticus_governance_v1",
            "engineering_behavior_v1",
        ),
        builtin=True,
    ),
    CellPack(
        pack_id="strict_engineering",
        name="Strict Engineering",
        description="Engineering Standard plus strict completion enforcement. Use for code generation loops.",
        cell_ids=(
            "atticus_identity_v1",
            "atticus_governance_v1",
            "engineering_behavior_v1",
            "strict_completion_v1",
        ),
        builtin=True,
    ),
    CellPack(
        pack_id="bridge_critic",
        name="Bridge — Critic Role",
        description="Configures a provider as the critic in a bridge loop.",
        cell_ids=(
            "atticus_identity_v1",
            "atticus_governance_v1",
            "strict_completion_v1",
            "critique_role_v1",
        ),
        builtin=True,
    ),
    CellPack(
        pack_id="bridge_architect",
        name="Bridge — Architect Role",
        description="Configures a provider as the architect/driver in a bridge loop.",
        cell_ids=(
            "atticus_identity_v1",
            "atticus_governance_v1",
            "strict_completion_v1",
            "architect_role_v1",
        ),
        builtin=True,
    ),
    # ── ATTICUS v6.4.1 packs (from cell archive) ────────────────────────
    CellPack(
        pack_id="atticus_641_governance",
        name="ATTICUS 6.4.1 — Governance",
        description=(
            "Full ATTICUS v6.4.1 governance layer: safeguard, human authority, factuality, "
            "scope discipline, red flag, refusal, privacy, sanity mirror, freshness."
        ),
        cell_ids=(
            "atticus_identity_v1",
            "atticus_governance_v1",
            "atticus_gov_safeguard_core_v1",
            "atticus_gov_human_authority_v1",
            "atticus_gov_factuality_v1",
            "atticus_gov_scope_discipline_v1",
            "atticus_gov_red_flag_v1",
            "atticus_gov_refusal_boundaries_v1",
            "atticus_gov_privacy_opsec_v1",
            "atticus_gov_sanity_mirror_v1",
            "atticus_gov_freshness_v1",
        ),
        builtin=True,
    ),
    CellPack(
        pack_id="atticus_641_full",
        name="ATTICUS 6.4.1 — Full Stack",
        description=(
            "Full ATTICUS v6.4.1 runtime: governance + HCII + AVM + alerts + overlays + "
            "engineering behavior. 27 cells. Ingested from atticus_cells_20260302_PASS7."
        ),
        cell_ids=(
            # Identity + base governance
            "atticus_identity_v1",
            "atticus_governance_v1",
            "strict_completion_v1",
            "engineering_behavior_v1",
            # v6.4.1 governance layer
            "atticus_gov_safeguard_core_v1",
            "atticus_gov_human_authority_v1",
            "atticus_gov_factuality_v1",
            "atticus_gov_scope_discipline_v1",
            "atticus_gov_red_flag_v1",
            "atticus_gov_refusal_boundaries_v1",
            "atticus_gov_privacy_opsec_v1",
            "atticus_gov_sanity_mirror_v1",
            "atticus_gov_freshness_v1",
            # v6.4.1 runtime cognitive
            "atticus_runtime_hcii_v1",
            "atticus_runtime_avm_core_v1",
            "atticus_alert_red_flag_v1",
            "atticus_alert_rvc_gate_v1",
            "atticus_alert_bounded_next_step_v1",
            # v6.4.1 overlays
            "atticus_overlay_toolbelt_v1",
            "atticus_overlay_engagement_sop_v1",
            "atticus_overlay_public_comment_v1",
            "atticus_overlay_status_report_v1",
        ),
        builtin=True,
    ),
)

# ─────────────────────────── registry ────────────────────────────────────────

class MemoryCellRegistry:
    """
    Runtime registry of memory cells and cell packs.

    Operator interacts through:
      - list_cells() / get_cell()
      - list_packs() / get_pack()
      - resolve_pack_cells() — expand a pack_id to its MemoryCell objects
      - All builtin entries are always present; operator may add custom entries.
    """

    def __init__(self) -> None:
        self._cells: dict[str, MemoryCell] = {c.cell_id: c for c in (*DEFAULT_MEMORY_CELLS, *ATTICUS_641_CELLS)}
        self._packs: dict[str, CellPack] = {p.pack_id: p for p in DEFAULT_CELL_PACKS}

    # ── cells ──────────────────────────────────────────────────────────────

    def list_cells(self) -> list[MemoryCell]:
        return list(self._cells.values())

    def list_selectable_cells(self) -> list[MemoryCell]:
        """Non-locked cells the operator may explicitly enable/disable."""
        return [c for c in self._cells.values() if not c.locked]

    def get_cell(self, cell_id: str) -> MemoryCell | None:
        return self._cells.get(cell_id)

    def register_cell(self, cell: MemoryCell) -> list[CellValidationError]:
        """Register a custom cell. Returns validation errors (empty = success)."""
        errors = validate_memory_cell(cell)
        if not errors:
            self._cells[cell.cell_id] = cell
        return errors

    # ── packs ──────────────────────────────────────────────────────────────

    def list_packs(self) -> list[CellPack]:
        return list(self._packs.values())

    def get_pack(self, pack_id: str) -> CellPack | None:
        return self._packs.get(pack_id)

    def register_pack(self, pack: CellPack) -> None:
        self._packs[pack.pack_id] = pack

    def resolve_pack_cells(
        self, pack_id: str, provider: ProviderName
    ) -> list[MemoryCell]:
        """Return the MemoryCell objects for a pack, filtered to provider compatibility."""
        pack = self._packs.get(pack_id)
        if pack is None:
            return []
        return [
            self._cells[cid]
            for cid in pack.cell_ids
            if cid in self._cells and self._cells[cid].is_compatible_with(provider)
        ]

    def cells_for_provider(
        self,
        provider: ProviderName,
        selected_cell_ids: Sequence[str],
    ) -> list[MemoryCell]:
        """
        Return all cells that should be active for a provider:
          - All locked cells compatible with that provider (always included)
          - Unlocked cells in selected_cell_ids compatible with that provider
        """
        result: list[MemoryCell] = []
        for cell in self._cells.values():
            if not cell.enabled:
                continue
            if not cell.is_compatible_with(provider):
                continue
            if cell.locked or cell.cell_id in selected_cell_ids:
                result.append(cell)
        return sorted(result, key=lambda c: (-c.priority, c.cell_id))


# Module-level singleton registry
_REGISTRY = MemoryCellRegistry()


def get_registry() -> MemoryCellRegistry:
    return _REGISTRY


# Backward-compatible module-level helpers
def list_memory_cells() -> list[MemoryCell]:
    return _REGISTRY.list_cells()


def list_selectable_memory_cells() -> list[MemoryCell]:
    return _REGISTRY.list_selectable_cells()


def get_memory_cell(cell_id: str) -> MemoryCell | None:
    return _REGISTRY.get_cell(cell_id)


def list_cell_packs() -> list[CellPack]:
    return _REGISTRY.list_packs()


def get_cell_pack(pack_id: str) -> CellPack | None:
    return _REGISTRY.get_pack(pack_id)


# ─────────────────────────── prompt compilation ───────────────────────────────

def compile_system_prompt(
    *,
    provider: ProviderName,
    base_system_prompt: str,
    objective: str,
    selected_cell_ids: Sequence[str],
) -> CompiledPrompt:
    """
    Compile an ordered system prompt from active memory cells.

    Layer order (high priority first):
      [memory cells sorted by priority desc, cell_id asc]
      [operator-system-prompt]
      [objective]
    """
    ordered_cells = _REGISTRY.cells_for_provider(provider, selected_cell_ids)

    layers: list[PromptLayer] = []
    for cell in ordered_cells:
        layers.append(PromptLayer(
            title=f"memory:{cell.kind.value}:{cell.cell_id}",
            content=cell.content.strip(),
        ))

    if base_system_prompt.strip():
        layers.append(PromptLayer(
            title="operator-system-prompt",
            content=base_system_prompt.strip(),
        ))

    if objective.strip():
        layers.append(PromptLayer(title="objective", content=objective.strip()))

    system_prompt = "\n\n".join(
        f"[{layer.title}]\n{layer.content}" for layer in layers if layer.content
    ).strip()

    return CompiledPrompt(
        provider=provider,
        system_prompt=system_prompt,
        active_cell_ids=tuple(c.cell_id for c in ordered_cells),
        layers=tuple(layers),
    )
