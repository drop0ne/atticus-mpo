# ATTICUS MPO / Meta-Cognition Architecture Extension

Updated: 2026-04-05
Branch: `refactor/2026-04-05-transcript-manager`
Status: Active extension plan
Parent Programs:
- `STREAMING_HEADLESS_ARCH_PLAN.md`
- `STREAMING_HEADLESS_PROGRESS.md`

---

## Purpose

This document extends the current streaming/headless refactor with a broader ATTICUS MPO architecture objective:
- dynamic orchestration runtime
- local-first inference
- robust Ollama integration
- Gemma 4 local integration
- pattern / loop persistence
- routing + consensus execution
- temporal memory cells
- selective packet compilation
- telemetry-driven bounded optimization

This extension is additive to the current 7-phase streaming/headless program and must be tracked as a controlled architecture expansion, not a chat-only idea.

---

## Source Intake

This extension is based on the operator-provided MPO architecture note and should be treated as the authoritative new direction for this workstream.

Core operator goals:
- normalize multiple providers behind one canonical interface
- support local-first inference
- make Gemma 4 a first-class local provider profile
- integrate Ollama as a major local runtime path
- persist reusable orchestration patterns
- execute consensus protocols
- build temporal memory cells
- compile selective context packets
- use telemetry for bounded self-improvement only

---

## Strategic Position

The immediate transcript stabilization sprint remains active and bounded.

This MPO extension defines the next architectural layer above that sprint.

Priority rule:
1. stabilize transcript/runtime boundaries first
2. then land Provider Kernel and local-provider normalization
3. then add MPO subsystems in controlled stages

---

## Canonical MPO Upgrade Line

Do **not** frame the next-generation ATTICUS build as merely:
- adding Gemma 4
- adding Ollama

Frame it as:
- replacing ad hoc provider-specific orchestration with a **canonical Provider Kernel**
- then layering **Pattern / Loop**, **Routing + Consensus**, **Memory Cell**, **Packet Compiler**, and **Telemetry** subsystems on top

This prevents Gemma/Ollama from becoming one-off integrations and instead makes them first-class parts of the runtime.

---

## Six MPO Subsystems

### Subsystem 1 — Provider Kernel

Purpose:
- normalize all provider execution behind one internal contract
- ATTICUS owns conversation state, not the provider runtime

Core rule:
- providers are stateless workers from the orchestrator’s perspective

Suggested contract:

```python
class ModelRequest(BaseModel):
    task_type: Literal["chat", "reason", "tool_call", "embed", "summarize", "route_vote"]
    messages: list[Message]
    tools: list[ToolSpec] = []
    output_schema: dict | None = None
    memory_packet: MemoryPacket | None = None
    controls: InferenceControls
    target_profile: str | None = None

class ModelResponse(BaseModel):
    content: str | None
    tool_calls: list[ToolCall] = []
    structured_data: dict | None = None
    reasoning_summary: str | None = None
    telemetry: ProviderTelemetry
    consensus_vote: ConsensusVote | None = None
```

Requirements:
- provider state separation
- canonical request/response envelopes
- capability registry per provider profile
- prompt transcoder layer per model family when needed

### Subsystem 2 — Pattern / Loop Engine

Purpose:
- replace hard-coded orchestration loops with versioned Pattern Packs

Requirements:
- save
- load
- replay
- inspect
- version
- trace export
- pause / resume

### Subsystem 3 — Routing + Consensus Engine

Purpose:
- formalize routing and consensus as explicit protocols

Consensus protocol skeleton:
- vote collection
- agreement scoring
- contradiction check
- canonicalization
- dedupe preflight
- temporal tagging
- memory-cell encoding
- DB commit
- session-memory insert
- lineage graph update

Consensus classes:
- `soft_consensus`
- `hard_consensus`
- `operator_required`
- `conflict_persisting`
- `insufficient_evidence`

### Subsystem 4 — Memory Cell Engine

Purpose:
- manage temporal, typed, deduplicated, lineage-aware memory cells

Minimum cell types:
- `raw_chat_span`
- `semantic_summary`
- `decision_record`
- `claim_record`
- `tool_result`
- `pattern_trace`
- `operator_directive`
- `consensus_commit`
- `telemetry_snapshot`
- `supercell`

### Subsystem 5 — Packet Compiler

Purpose:
- selectively inject only the right memory/context into the right requests

Packet classes:
- `code_debug_packet`
- `research_packet`
- `policy_packet`
- `consensus_review_packet`
- `memory_reconciliation_packet`

### Subsystem 6 — Telemetry + Bounded Self-Improvement

Purpose:
- collect runtime data and propose bounded improvements
- prevent uncontrolled self-rewrite

Rule:
- telemetry may propose deltas
- deltas must be shadow-tested or operator/policy approved before promotion
- no silent W0-style mutation behavior

---

## Ollama + Gemma 4 Integration Policy

### Ollama

Ollama should be treated as a major local-runtime target, not a bolt-on adapter.

Recommended adapter model:
- native Ollama adapter first
- OpenAI-compatible shim second for external compatibility only

Why:
- core ATTICUS runtime should prefer the native adapter path
- compatibility shims should not become the primary control plane

### Gemma 4

Gemma 4 should be integrated as a **profile family**, not one flat connector.

Recommended profiles:
- `ollama/gemma4-e2b`
- `ollama/gemma4-e4b`
- `ollama/gemma4-26b`
- `ollama/gemma4-31b`

Per-profile metadata should include:
- workload class
- quantization class
- expected VRAM/RAM band
- context policy
- tool-calling reliability score
- multimodal support flags
- prompt formatter version

Gemma 4 also needs a **PromptTranscoder** layer so ATTICUS canonical messages are rendered into correct model-family syntax at dispatch time.

---

## Meta-Cognition Positioning

Gemma 4 local should be part of the **meta cognition engine**, not merely a front-panel chat provider.

Recommended meta-cognition roles:
- `meta_router`
- `meta_critic`
- `meta_summarizer`
- `meta_guard`
- `local_fallback_reasoner`

These should be policy-routed internal roles first, with transcript visibility controlled by runtime rules.

---

## Recommended Build Order

1. Provider Kernel
2. Ollama native adapter
3. Gemma 4 profile family + PromptTranscoder
4. Pattern Pack save/load runtime
5. Routing + Consensus Engine
6. Memory Cell Engine with temporal model
7. Packet Compiler
8. Telemetry-driven bounded optimization

This sequence is the canonical MPO extension path.

---

## Relationship to the Existing 7-Phase Streaming Program

### Immediate constraint
The current active sprint remains limited to:
- Tk preview stabilization
- partial stop/cancel retention

### Extension rule
The MPO extension should not interrupt the current stabilization work.

Instead:
- the MPO extension is logged now
- architecture is anchored now
- execution begins after the current stabilization sprint reaches a controlled review gate

---

## Governance Rule

This extension must use the same markdown-driven round-robin process already established for the streaming/headless program.

Progress is tracked in:
- `MPO_META_COGNITION_PROGRESS.md`

---

## Current Recommendation

Short-term:
- finish the current transcript stabilization sprint
- do not attempt the full MPO subsystem build in the same patch cycle

Next architectural sprint:
- start with Provider Kernel + Ollama + Gemma 4 profile family

Long-term:
- use the six subsystem model as the canonical ATTICUS MPO roadmap
