# ATTICUS Work Log

**Consolidated record of all completed sprints, recovery phases, and significant changes.**

This file is append-only (new entries at top). It is the project's institutional memory. Every completed sprint, packet, or significant change must be recorded here. See `templates/WORK_LOG_ENTRY_TEMPLATE.md` for the entry format.

Updated: 2026-12-19
Baseline: v5.1.0b5

---

## 2026-12-19 — Worker integrity R5, delivery revision 7

MPO-DEV-202 / ORCH-20261203-006 / MPO-TEST-20261215-001 · CRITICAL. The Operator's direct handoff authorized this coding workspace to correct M9–M14 on [PR #112](https://github.com/drop0ne/atticus-mpo/pull/112). The Manager confirmed M1–M8 and withheld revision 6 acceptance. The complete MPO 1.3 packet validated. Verified clean parent `f76f87dd1eabf6e092ac797aaea04433282eb270`, tree `f1ddd2480c775064ff8793a6c2bba691cb74418a`, on `bugfix/2026-12-15-worker-integrity-r5`. Default `release-candidate` was `0d83f0b50ed904765c6e582b35889a083fb54261`. The 43-file starting PR matched the assigned target. PR #111 stays closed.

### Reproduction and correction

Before production edits the workspace reproduced all six findings in disposable profiles using mocked transports. All 13 diagnostic groups matched the Manager observations. Identical test files ran first against an overlay of revision 6 and then against the combined changes. No prior test was edited.

| New test module | Prior failures | Prior passes | Corrected passes |
|---|---:|---:|---:|
| test_worker_launch_accounting | 25 | 26 | 51 |
| test_request_lifecycle | 41 | 13 | 54 |
| test_unsettled_responses | 41 | 12 | 53 |
| test_auto_continuity | 20 | 8 | 28 |
| test_terminal_handoff | 11 | 2 | 13 |
| Total | 138 | 61 | 199 |

1. **M9.** A prepared launch could outlive its spending decision. All eight stale launches now stop at or above the cap. All six permitted 0.15 controls start. Also checked a delayed direct start and a peer settlement during native draft preparation. The owner checks the current ledger before thread startup.
2. **M10.** Four closed-owner schedules lost usage. Four identity substitutions then charged and exported replacement text. All 16 queued-result schedules now retain the original 0.10 or 0.20 after retry and reopening. All 12 substitution attempts fail. A changed source cannot claim a pending bill.
3. **M11.** Two Qt and nine Tk requests carried cleared history. Eight more Qt cancellations lost a measurement. Ownership now spans capture through terminal drain, including Stop, repeated Close, session changes and errors. All 24 Qt cases retain one measured charge. A peer deletion can no longer remove an active ordinary parent. Replayed all 18 Tk schedules, including verified refusal before the reset reached SQLite. All 12 interrupted-reset replacement controls passed.
4. **M12.** Twelve ordinary write failures, two contending writers and eight failed Auto saves permitted another paid call. Every affected follow-up now blocks, including the separate 10-second default busy timeout. A failed Auto save still gets a negative acknowledgement. Billing-only recovery checks the original marker. Two extra sweeps exercised 186 ordinary and 430 Auto interruption positions, with 614 rollbacks and two verified commits. Each reconciled exactly once.
5. **M13.** Later usage could conceal a balance deficit or an absent final pair. All 12 affected finite actions now refuse. The balance update records a separate witness. A new ordinary or speech charge adds to the confirmed floor. A stale speech estimate also no longer overwrites a Worker settlement. Restoration, failed and successful reset, other-parent, local, unlimited and transient-read controls exercised.
6. **M14.** Six eligible continuations were lost. Terminal publication now follows synchronous completion, guard release and readiness. All 12 original schedules and 200 additional streaming and ordinary trials produced one call per provider and one terminal per admitted turn. The previous producer cannot clear the next owner's busy state.

### Qualification and self-audit

Linux x64 CPython 3.15.2, isolated homes, offscreen Qt, synthetic local data. The five modules above ran with `python -m pytest -q -ra -vv --tb=line`. Unfiltered `python -m pytest -q -ra` recorded 2,814 passes, 32 skips and 13 setup errors in test_worker_window without a display. The 19 original modules had 212 passes and the same 13 setup errors, then 212 passes with only those cases deselected. The PR records the full repeat, exact exclusions and hosted job evidence. The three integration tests passed three isolated repeats.

Previous selections passed separately on both trees (144, 143, 36, R5 A–E 127, R4 219, R3 179, Ollama 57). All 30 historical comparison groups matched. Three earlier probes now stopped safely at launch. Moving the fault to a witnessed queued result before polling reproduced all 60 settlement observations on both trees. Dynamic sweeps protected all 358 posting positions. Interrupting 285 memory-only and 209 posted reset positions yielded 492 rollbacks and two proven commits. Reconciled 12 replays, 71 cases with 205 mocked bodies, 96 fresh and 27 continuation decisions. Kept the 20 historical equality differences separate.

Ruff, strict mypy (106 sources), pip check, build progression, five metadata tests and nine RSS tests passed. Installer tests had 31 passes and three Windows-only skips. Offline wheel installation matched all 103 packaged sources. Both launchers reported 5.1.0b5. The installed Qt smoke covered About, mocked Worker completion, idempotent export and Close. Both revision and full-PR diff checks passed.

Preserve schema 9, embedded ATTICUS v6.4.1-HCII, the headless model, source bindings, trace, audit and migration contracts. Tk remains the default, Qt opt-in and the native slot singular. Local project state remains authoritative and external processing optional. Same-process guards require polling through settlement. Process loss can destroy unwritten measurements. The separate Tcl investigation remains open after five synthetic off-thread warnings and zero owner-thread warnings. No physical Windows or live-provider acceptance. MPO-DEV-206 remains separate and next.

Workspace self-audit only. Require independent Manager replay and eligible GitHub approval. The merge hold continues until separate Operator authorization. No merge, release, self-approval or protection change. Withhold merge for rollback. Reverse the delta only in isolation for verification. A revert would restore the defects. Preserve evidence and reconcile without resending.

Changes against revision 6 (added, deleted, path).

```text
16	0	ARCHITECTURE.md
3	1	KNOWN_ISSUES.md
2	2	ROADMAP.md
65	0	WORK_LOG.md
15	2	core/session.py
69	0	persistence/response_usage.py
175	47	persistence/sqlite_store.py
69	6	persistence/worker_receipts.py
65	34	services/conversation_service.py
3	0	services/operator_worker_registry.py
16	4	services/session_turn_adapter.py
3	2	services/worker_plan.py
43	7	services/worker_run.py
250	0	tests/test_auto_continuity.py
353	0	tests/test_request_lifecycle.py
152	0	tests/test_terminal_handoff.py
344	0	tests/test_unsettled_responses.py
315	0	tests/test_worker_launch_accounting.py
139	142	ui/app.py
12	4	ui/qt_auto_run.py
57	12	ui/qt_turns.py
2	2	ui/qt_workbench.py
```

---

## 2026-12-19 — Worker integrity R5, delivery revision 6

MPO-DEV-202 / ORCH-20261203-006 / MPO-TEST-20261215-001. Jake’s direct handoff authorized the designated ChatGPT coding workspace to address M5–M8. The same-platform Manager placed revision 5 on hold. The complete MPO 1.3 packet validated. The workspace verified clean parent `de79e449d59fe826ac98e095fa9fcb3f8ed32e7b` (tree `f5285f6981f89c070e645856a0cdc1bea3505682`) on `bugfix/2026-12-15-worker-integrity-r5` and default `release-candidate` at `0d83f0b50ed904765c6e582b35889a083fb54261`. Continue build 5.1.0b5 on [PR #112](https://github.com/drop0ne/atticus-mpo/pull/112). PR #111 stays closed.

### Reproduction and correction

The workspace reproduced all four findings on unchanged production before editing. The eight diagnostic groups agreed with the Manager observations. Four identical new modules ran on a test-only overlay and the corrected product. All providers were simulated in isolated profiles and disposable stores.

| New test module | Prior failures | Prior passes | Corrected passes |
|---|---:|---:|---:|
| test_worker_reset_lifecycle | 16 | 7 | 23 |
| test_interrupted_reset | 27 | 10 | 37 |
| test_ordinary_settlement | 15 | 12 | 27 |
| test_auto_hold | 33 | 24 | 57 |
| Total | 91 | 53 | 144 |

1. **M5.** Three paused and two in-flight resets lost the second measured charge. Same-parent clears now fail from admission through terminal polling. All five retain both charges and 0.20 after reopening. Coverage includes launch failure, a queued completion, frozen history, discard, same-name peers and a valid reset after terminal billing failure.
2. **M6.** Interrupting the last SQLite instruction could commit a clear while keeping the old view and unresolved charge. A unique audit marker now proves the outcome. The corrected sweeps exercised 285 memory-only and 209 posted positions. The last in each committed cleanly. Earlier interruptions rolled back. Send, Step and Auto included the old marker only after rollback. Added peer cache, pinned cursor, failed proof, later activity, empty Step and legacy dispatch checks.
3. **M7.** Four middle interleavings previously overwrote a Worker settlement. All twelve schedules now leave 40,000 input tokens, 0.20 and one Worker receipt. No further request went through at 0.15. The ordinary update applies a delta under local serialization. A real competing connection also demonstrated writer exclusion without waiting for a peer commit while holding a lock.
4. **M8.** Previously all sixteen fresh finite actions proceeded after the active Auto run detected a contradiction. All sixteen now block, with eight clean over-limit blocks and twelve permitted post-reset starts. A separate digest and ordered receipt check survive reopen without counting usage twice. A failed read alone does not create a permanent hold.

### Qualification and scope

Linux x64 CPython 3.15.2, SQLite 3.54.1, PySide6 6.12.1 offscreen. The new comparison used `python -m pytest -q -ra -vv --tb=line` with the modules above. Unfiltered `python -m pytest -q -ra` returned 2,615 passes, 32 skips and 13 Tk setup errors because the Linux runner had no display. The 19 original modules had 212 passes and the same 13 display errors, then 212 passes with only those 13 deselected. Previous groups passed separately (143, 36, R5 A–E 127, R4 219, R3 179 and Ollama 57). Ruff, strict mypy on 105 sources, pip check, build progression, 5 metadata tests and 9 RSS tests passed. Installer checks had 31 passes and 3 Windows-only skips.

All 358 measured Worker posting interruption positions retained a guard and settled once. The prior count was 354. Reconciled 12 scenarios and 205 mocked bodies in 71 cases, normalizing only the generated Worker identifiers. Headless routing, Qt presentation, double close and the delayed 30-second acknowledgement passed. All 96 fresh-history and 27 continuation decisions matched the catalog oracle. Reading the older revision 4 fixtures retained 20 equality differences in 96 decisions. No historical repair.

The PR records final command lines, Linux exclusions, the exact commit, workflow links and installed-wheel checks. The workspace self-audit retains the hold pending independent Manager replay and eligible approval. Physical Windows acceptance and the separate Tcl investigation remain open. Preserve local project authority and optional external processing. No live providers, merge, release, protection changes or MPO-DEV-206 work. Withhold merge for rollback. A revert would reintroduce the findings. Preserve the database and reconcile locally without resending.

Changes against revision 5 (added, deleted, path).

```text
11	1	ARCHITECTURE.md
3	1	KNOWN_ISSUES.md
2	2	ROADMAP.md
52	0	WORK_LOG.md
150	12	persistence/sqlite_store.py
42	10	persistence/worker_receipts.py
9	2	services/bridge_run.py
61	16	services/conversation_service.py
1	0	services/operator_worker_registry.py
45	9	services/worker_run.py
244	0	tests/test_auto_hold.py
327	0	tests/test_interrupted_reset.py
229	0	tests/test_ordinary_settlement.py
273	0	tests/test_worker_reset_lifecycle.py
59	61	ui/qt_turns.py
6	3	ui/qt_worker_windows.py
```

---

## 2026-12-19 — Worker integrity R5, delivery revision 5

MPO-DEV-202 / ORCH-20261203-006 / MPO-TEST-20261215-001. Jake authorized the designated coding workspace to correct M1–M4. The complete MPO 1.3 packet validated. The same-platform Manager withheld acceptance of revision 4. The workspace verified [PR #112](https://github.com/drop0ne/atticus-mpo/pull/112), branch `bugfix/2026-12-15-worker-integrity-r5`, clean parent `15f32447cd7a3fa2768ab0a4b1d8c448b57959cf` and default `release-candidate` at `0d83f0b50ed904765c6e582b35889a083fb54261`. Build 5.1.0b5 continues on the open PR. PR #111 stays closed.

### Reproduction and self-audit

The original diagnostics reproduced all four findings before production edits. The same four permanent test modules then ran against the unchanged 336-file parent with a test-only overlay and against the correction. All examples used isolated profiles, disposable databases and simulated transports.

| Module | Prior failures | Prior passes | Corrected passes |
|---|---:|---:|---:|
| test_worker_retirement | 15 | 16 | 31 |
| test_spending_settlement | 16 | 27 | 43 |
| test_spending_limits | 18 | 28 | 46 |
| test_auto_evidence | 17 | 6 | 23 |

1. **M1.** After reset and replacement of all stores, direct reuse and export succeeded in ten of ten memory-only substitutions across two same-name parents. A reset now retires the unresolved run ID atomically. A failed reset retains the transcript and charge guard. Controls cover a fresh execution, another database, retained stores, durable evidence and two retries without reset.
2. **M2.** All six mid-read settlements admitted a second Worker call. Auto also continued at 0.20 against 0.15. The final paid decision now uses a fresh accounting snapshot. The real peer intervention runs at the new admission point. Two connections exercise both scheduling orders, stale transactions, unfinished cursors and read failures. No lock spans a provider call.
3. **M3.** A stored 0.06999999999999999 concealed exact receipts of 0.01 and 0.06. All five paid paths and Auto continuation admitted a further call at 0.07. Ten 0.10 charges also permitted an eleventh at 1.00. Exact decimal-value comparisons stop at equality and allow genuine headroom. Tests include sub-cent and zero usage, a single token, prior ordinary charges and a historical low binary balance.
4. **M4.** Removing or zeroing the first Auto receipt during the second save allowed three calls in all four damaged cases. The correction stops with two acknowledged saves. Clean controls still allow two or three calls according to the cap. The full ordered evidence is checked, including duplicate identities across sessions and mixed provider runs.

### Verification and disposition

Pre-push Linux x64 CPython 3.15.2, SQLite 3.54.1, PySide6 6.12.1 offscreen. All 143 new cases passed. Raw full suite returned 2,471 passed, 32 skipped and 13 missing-display Tk setup errors. The first development run caught a changed spending diagnostic. Restoring the established wording preserved the prior lifecycle test. Ruff and strict mypy passed. The PR records exact-head commands, named Linux exclusions, Windows coverage, replays, installed-wheel checks, job links and limitations.

```bash
python -m pytest -q -ra tests/test_worker_retirement.py tests/test_spending_settlement.py tests/test_spending_limits.py tests/test_auto_evidence.py
python -m pytest -q -ra tests/test_worker_read_recovery.py tests/test_auto_spending.py
python -m pytest -q -ra
python -m ruff check .
python -m mypy .
python -m pip check
python scripts/check_build_version.py 0d83f0b50ed904765c6e582b35889a083fb54261
```

Change counts against revision 4 (added, deleted, path).

```text
5	1	ARCHITECTURE.md
4	3	KNOWN_ISSUES.md
3	3	ROADMAP.md
8	0	core/measurements.py
75	26	persistence/sqlite_store.py
90	48	persistence/worker_receipts.py
16	0	services/bridge_run.py
3	3	services/conversation_service.py
6	4	services/cost_service.py
13	11	services/worker_run.py
136	0	tests/test_auto_evidence.py
228	0	tests/test_spending_limits.py
216	0	tests/test_spending_settlement.py
206	0	tests/test_worker_retirement.py
19	9	ui/qt_auto_run.py
13	11	ui/qt_turns.py
63	1	WORK_LOG.md
```

The workspace reviewed the complete PR and the revision delta. Schema 9, embedded framework, headless WorkerSession, single native execution slot, default Tk, optional Qt and source commitments remain in place. The Tcl observation MPO-TEST-20261217-001 remains separate. Keep the local project authoritative and external processing optional. No physical Windows or live-provider acceptance. No merge or release. Independent Manager acceptance and eligible GitHub approval remain pending. MPO-DEV-206 remains separate.

Withhold merge for rollback. A normal revert to revision 4 would reintroduce the defects and would not enforce the new retirement markers. Preserve the database and receipts, stop paid work and reconcile locally without redispatch. No schema rollback is required.

---

## 2026-12-17 — Worker integrity R5, delivery revision 4

MPO-DEV-202 / ORCH-20261203-006, MPO 1.3. The designated coding workspace received direct operator approval for B and C. The packet validated. The review hold applies to [PR #112](https://github.com/drop0ne/atticus-mpo/pull/112). Its prior head `bac1d9e41097705e28262e85142f7e66126d80ee` and the clean worktree matched. Default `release-candidate` remained at `0d83f0b50ed904765c6e582b35889a083fb54261`. PR #111 stays closed. This continues the same 5.1.0b5 candidate.

### Reproduction and correction

The same additional tests ran against the original R5 head and this revision using disposable SQLite files and synthetic responses. The original 127 cases remain unchanged.

| Boundary | Earlier failures | Earlier passes | Corrected passes |
|---|---:|---:|---:|
| Worker accounting and ownership | 12 | 6 | 18 |
| Finite spending and Auto continuation | 13 | 5 | 18 |

**B.** Denying SQLite reads before or after the ownership query, or interrupting owner polling, lost the 20,000 input and zero output token measurement. A fresh finite request passed preflight. A separate direct call could reassign the run and export substitute text. A second writer and denied inserts served as controls.

The headless owner now registers its frozen execution identity before dispatch. Registration refuses existing durable and live run IDs. When reads fail, the original execution can retain billing evidence without granting delivery rights. File-backed unresolved charges survive replacement of stores in the same process. Locked recovery checks durable ownership, sequence, pending records and exact prior commitments. In ten additional polling trials, two retries resulted in one 0.10 charge to the original parent, zero to the other parent, one mocked dispatch and no output. Complete memory loss without a durable write remains unrecoverable.

**C.** After a 0.10 receipt, a temporary trigger reset the stored total to zero. A finite 0.05 limit previously allowed a second mocked call. The owner now checks the expected receipt and aggregate spending before acknowledgement. Missing or conflicting evidence and failed reads stop paid continuation while acknowledging the committed response once. Tests include a mixed local-to-paid rotation, the five finite entry points, clean and reset sessions, local operation and unlimited spending.

### Qualification and limits

Standard x64 CPython 3.15.2, SQLite 3.54.1, Qt offscreen. The 36 new checks and 180 related checks passed together. Unfiltered Linux pytest returned 2,328 passes, 32 skips and 13 Tk setup errors without a display. Ruff and mypy passed. The PR records the final revision, exact commands, exclusions, earlier suites, lifecycle replays, wheel checks and hosted jobs.

```bash
python -m pytest -q -ra --tb=line tests/test_worker_read_recovery.py tests/test_auto_spending.py
python -m pytest -q -ra tests/test_worker_read_recovery.py tests/test_auto_spending.py tests/test_auto_persistence.py tests/test_qt_auto_turns.py tests/test_r4_budget.py tests/test_r5_budget.py tests/test_worker_integrity.py
python -m pytest -q -ra
python -m ruff check .
python -m mypy .
python -m pip check
python scripts/check_build_version.py 0d83f0b50ed904765c6e582b35889a083fb54261
```

**Separate Tcl observation.** Forced collection of a synthetic Tcl cycle on a stub Worker thread reproduced the interpreter warning in 5/5 trials. Owner-thread collection produced 0/5. This establishes a mechanism only. The standalone Windows probe compares direct destruction, repeated polling, joined destruction, terminal close and cancellation. It reports thread identities, pending timers, termination and warnings with `-W always`. No production Tk teardown or warning filters changed.

Changed surfaces include the identity and owner binding, store and receipt checks, Qt Auto acknowledgement, tests, Windows diagnostics and these records. The WorkerSession contract, schema 9, version metadata, Tk default, optional Qt path and single native execution slot are unchanged. No live-provider or physical desktop acceptance. Independent review is pending. Withholding merge keeps the protected branch intact. A revert would restore both defects. Preserve receipts and avoid redispatch during reconciliation. Keep MPO-DEV-206 separate.

---

## 2026-12-17 — Worker integrity R5, corrective prerelease 5.1.0b5

MPO-DEV-202 / ORCH-20261203-006, delivery revision 3, MPO 1.3. The approved packet validated. PR #111 merged as `0d83f0b50ed904765c6e582b35889a083fb54261` on the default `release-candidate`. The tree `568794eec158576a0c23403022673a11b7a69b8c` matched R4. Technical acceptance was withheld. The clean checkout, 71 remote branches and open PR list showed no duplicate R5. The new branch `bugfix/2026-12-15-worker-integrity-r5` advances the application from 5.1.0b4 to 5.1.0b5. The embedded framework, SQLite schema 9, headless WorkerSession, single native slot, Tk default and Qt opt-in remain unchanged.

### Reproduction matrix

The comparison copy contained all 328 tracked files at the merged base and only the five new test modules. Their bytes matched the candidate tests. Synthetic data, disposable profiles and mocked transports were used. Counts include controls and parameter variations.

| Module after test_r5_ | R4 failed | R4 passed | R5 passed | Evidence |
|---|---:|---:|---:|---|
| stream | 14 | 2 | 16 | In-memory HTTPX 0.29.0 responses distinguish corrupt bytes from literal U+FFFD. LF and CRLF frame records across byte splits. U+2028 remains content. An invalid preview followed by a valid stop leaves one incomplete 5/3 charge with no source, import or export. |
| ownership | 13 | 5 | 18 | Durable and in-memory charges bind the original parent. The prior store accepted a replacement and exported to the second parent. Competing writers, history reset, deletion, reopen and repeat recovery now preserve the boundary. |
| budget | 9 | 26 | 35 | A recorded 0.10 with a stored zero under a 0.05 limit previously dispatched via Send, Step, Auto, Worker and Resume. All five now refuse before transport. Local, unlimited, other charges, rounding and reset controls pass. |
| usage | 23 | 11 | 34 | OpenAI and Gemini retain the last trustworthy count on each side. Invalid trailers, zero, missing usage and cancellation are checked after database reopen. Unknown cost stays unknown. |
| history | 20 | 4 | 24 | Both ambiguous identifier variants were present in mocked requests. Four providers now exclude them in sync and streaming paths, before and after reopen, preserving ordinary topics, user quotations and verified text. These are synthetic compatibility cases. |
| **Total** | **79** | **48** | **127** | |

### Write and spending boundaries

The protected SQLite changes keep a failed posting and its pending receipt inside one writer transaction using a savepoint. A two-connection probe previously obtained the lock between those operations. Recovery verifies the run owner again, settles only the original charge and creates no delivery authority. A busy writer cannot give another parent a competing fallback. Live stores for one resolved file share in-process pending evidence. That fallback cannot survive process loss when durable writes are unavailable. Explicit history reset starts a new spending period without granting a replacement source.

All finite paid entry points check the same confirmed Worker and Auto charge floor against the current session total. Only posted amounts contribute. Other legitimate costs may increase the total. A relative rounding tolerance of 1e-12 has no absolute allowance at zero. The check neither estimates missing charges nor edits previous balances.

### Local checks

Use the pinned standard x64 CPython 3.15.2 interpreter, a fresh profile and an offline test environment with Qt offscreen. The first command runs against the separate comparison tree. The PR gives the earlier suite commands, exact revision, full results, exclusions, hosted checkout comparison and installation evidence.

```bash
python -m pytest -q -ra --tb=line tests/test_r5_*.py
python -m pytest -q -ra tests/test_r5_*.py
python -m pytest -q -ra tests/test_r4_*.py
python -m pytest -q -ra tests/test_worker_{integrity,measurements,cloud_usage,stream_usage,discard,history,isolation}.py
python -m pytest -q -ra tests/test_b2_ollama.py tests/test_b3_ollama_compliance.py tests/test_ollama_packet.py
python -m pytest -q -ra
python -m ruff check .
python -m mypy .
python -m pip check
python scripts/check_build_version.py 0d83f0b50ed904765c6e582b35889a083fb54261
python main.py --version
git diff --check 0d83f0b50ed904765c6e582b35889a083fb54261 HEAD
```

On Linux x64, CPython 3.15.2 with SQLite 3.54.1 and Qt bindings 6.12.1, all 127 new cases passed. Full pytest returned 2,292 passes, 32 skips and 13 Tk setup errors without a display. Ruff, mypy (105 sources) and version progression passed. See the PR for the separate offscreen run, preceding suites, lifecycle probes and final hosted results.

R5 remains subject to independent review. The [critical local-first objective](ROADMAP.md#critical-priority--local-first-operation) guides subsequent work. The ordinary Send and Step save defect remains in MPO-DEV-206. No runtime expansion, migration, release or cutover is included. Withholding merge leaves the target unchanged. A later revert would restore the demonstrated R4 failures. Preserve receipts and suspend affected workflows pending correction, without rewriting evidence or repeating requests.

---

## 2026-12-15 — Worker integrity R4, corrective prerelease 5.1.0b4

ORCH-20261203-006 / MPO-DEV-202, MPO 1.3. The approved corrective packet validated before construction. PR #110 had merged as `398c3cb045a9f38b1d3108ef0d47951024a73149` on the default `release-candidate`. Its tree `0958bdbe4ef2ca4cc5429835e80468013b67aca3` matched R3 `0931a50eacd7fc6e305f859b452e2f3867f02237`. Technical acceptance was withheld. The initial clean checkout, 70 branches and open PR list showed no existing R4. The new branch is `bugfix/2026-12-15-worker-integrity-r4`. This advances 5.1.0b3 once. Schema 9, the embedded framework, Tk default, Qt opt-in and single native provider slot remain unchanged.

### Reproduction and corrections

The same seven permanent test modules ran on the merged tree with only those tests added, then on R4. Synthetic profiles, disposable SQLite stores and mocked transports were used throughout. Failing cases overlap and do not represent distinct defect counts.

| Test module suffix after test_r4_ | R3 failed | R3 passed | R4 passed | Observable boundary |
|---|---:|---:|---:|---|
| stream | 21 | 3 | 24 | Reject corrupt NDJSON, explicit errors and invalid typed terminal flags. Preserve valid empty stops, cancellation and separately measured usage. Never log broken frame text. |
| budget | 52 | 33 | 85 | Send, Step, Auto, launch and Resume honor unknown or damaged charges under finite paid limits. Preserve valid local and unlimited operation. |
| accounting | 35 | 19 | 54 | Reject invalid balances, charges, identities and overflow. Preserve the valid side of a 2^63 token measurement. Verify recovery, duplicate retry and conflicting evidence. |
| fidelity | 6 | 12 | 18 | Inspect exact mocked sync and streaming requests across four providers before and after reopen. Preserve the ordinary Worker safety topic. |
| tk_parent | 13 | 1 | 14 | Freeze launch identity before callbacks. Verify same-name switches, deletion, completion, prior exports, cancellation and discard. |
| tk_selection | 2 | 1 | 3 | Preserve the passage verbatim. A blank selection cannot authorize the whole response. |
| export | 21 | 0 | 21 | Apply ordinary visibility to Tk Markdown, JSONL, clipboard, direct store and shared exports. Preserve private rows in storage. |
| **Total** | **150** | **69** | **219** | |

The negative pending recovery reduced a synthetic 0.50 balance to 0.25 on R3. R4 retains 0.50 and the restriction. A valid 0.10 retry produces 0.60 once. A direct retry may settle the matching amount but cannot substitute a new charge or authorize a new source. An initial overly strict retry check broke two rollback controls. Both now pass. Extra red cases exposed missing content, duplicate JSON fields, invalid constants and late invalid counters before the final stream change.

The protected WorkerSession change validates typed terminal status and normalizes each measurement before the existing owner acknowledgement. The store checks current and resulting aggregates inside the original transaction, rejects silently promoted REAL token sums, and keeps failed accounting separate from output. A new Tk callback path verifies the captured parent's durable turn before projection. No historical repair, schema change, live request or replacement application is part of the increment.

### Local reproduction

On standard CPython 3.15.2 x64 Linux, pytest 9.2.0, Qt bindings 6.12.1 and SQLite 3.54.1, use a disposable home, an empty credential environment, blocked outbound provider traffic and `QT_QPA_PLATFORM=offscreen`. The base comparison uses a separate extraction of the merged tree plus just the new tests.

```bash
python -m pytest -q -ra --tb=line tests/test_r4_*.py
python -m pytest -q -ra tests/test_r4_*.py
python -m pytest -q -ra tests/test_worker_{integrity,measurements,cloud_usage,stream_usage,discard,history,isolation}.py
python -m pytest tests/test_worker_window.py tests/test_worker_session.py tests/test_session_executor.py tests/test_acknowledged_auto_worker.py tests/test_auto_persistence.py tests/test_qt_auto_turns.py tests/test_qt_turns.py tests/test_qt_workbench.py tests/test_alpha4.py tests/test_ui_wiring_audit.py tests/test_interactive_worker_engine.py tests/test_interactive_worker_roundtrip.py tests/test_native_worker_lifecycle.py tests/test_operator_worker_plan.py tests/test_qt_worker_window.py tests/test_worker_persistence.py tests/test_native_auto_roundtrip.py tests/test_version_metadata.py tests/test_operator_worker_registry.py -q -ra
python -m pytest -q -ra
python -m pytest -q -ra tests/test_beta2_1.py::TestWindowsRSSDiagnostic
python -m pytest -q -ra tests/test_windows_setup.py
python -m pytest -q -ra tests/test_version_metadata.py
python -m ruff check .
python -m mypy .
python -m pip check
python scripts/check_build_version.py 398c3cb045a9f38b1d3108ef0d47951024a73149
python main.py --version
git diff --check 398c3cb045a9f38b1d3108ef0d47951024a73149 HEAD
```

Local full pytest reported 2,165 passes, 32 skips and 13 Tk fixture errors with no X display. The 19 targeted modules had 212 passes and those same 13 errors. The skips comprise 25 deprecated LoopEngine cases, four display checks and three Windows-only checks. A rerun excluding only those fixture errors must report them as deselected. Prior R3 cases passed 179/179. RSS diagnostics passed 9/9, setup passed 31 with three Windows skips, version passed 5/5. Ruff and mypy (105 source files) passed. The PR records the fetched revision, exact reruns, installed wheel, additional probes, hosted checkout verification and acceptance limits.

See the [architecture assessment](ARCHITECTURE.md#r4-architecture-assessment). A rollback before merge leaves the target unchanged. A later authorized revert would restore known privacy and billing defects. Preserve audit evidence and keep affected workflows out of use pending review. Do not edit existing balances or replay provider requests as recovery. Independent audit, physical Windows, live-provider qualification, merge and release are separate decisions.

---

## 2026-12-15 — Native Worker isolation and accounting correction, PR #110

- ORCH-20261203-006 / MPO-DEV-202. R3 follows `3d480340218623e87e0b04f9509183a8930cd9cc` in the same undelivered 5.1.0b3 increment. Testing outgoing requests revealed that hidden completions entered later provider context. A highlighted export could repeat its selection and expose the objective and unselected response.
- Provider history now omits private and uncertain Worker material before context selection. A visible native export carries the selected finalized text and its Worker and turn identity. Execution, source hashes and usage stay bound to the original parent. Malformed terminal bodies cannot promote previews. Unknown Worker charges block subsequent paid requests with finite limits.
- Schema 9 transactions verify writes and replays before memory projection. Failed usage recovery cannot authorize output. A completed run can retry a failed final save from its retained window. Both discard routes retire the view after cooperative cancellation and reconciliation.
- On Linux x64 CPython 3.15.2, 179 new tests passed. The original 19 modules had 212 passes and 13 Tk setup errors. Full pytest had 1,946 passes, 32 skips and the same 13 errors without an X display. Ruff, mypy (104 sources), pip check and version progression passed. See PR #110 for revision-specific hosted Windows results. Independent review, physical Windows and authorized live-provider checks remain open.

---

## 2026-12-03 — Worker transcript and ownership review, PR #110

- ORCH-20261203-006 / MPO-DEV-202. A review of the first candidate, `8dec6cf06c5da908dd0ff3db963f19b01780783c`, found that highlighting a passage exported the full response, accepted follow-up instructions were missing from the visible history, and Qt still held the run registry. This correction is part of the same 5.1.0b3 increment.
- The headless registry owns startup, polling and the active slot through terminal reconciliation. The window displays accepted instructions in turn order. A highlighted passage maps back to its original finalized text, including Unicode and original line endings. Repeating the same selection produces a single visible handoff. Different passages can be sent separately, and a completed worker still saves its internal result to the original parent.
- Verification on Linux CPython 3.15.2 passed 225 targeted tests in 19 modules and the full suite passed 1,784 with 28 skips. Ruff, mypy (101 sources), pip check, version progression and staged diff checks passed. A new isolated wheel installed outside the checkout passed both CLI version commands, Qt title/About, worker launch, internal completion and duplicate excerpt export. The Windows job now exercises that excerpt check on its installed wheel too.
- The first candidate separately passed Windows CI with 1,780 tests and 26 skips. CI and approval apply to each PR head. Physical Windows and credentialed provider acceptance remain open.

---

## 2026-12-03 — Native worker windows and lifecycle controls

- ORCH-20261203-006 / MPO-DEV-202. Branch `feature/2026-12-03-native-worker-windows` starts at PR #109 merge `909074db74225907b47d22dd3d18ba526e90be89`. Application 5.1.0b2 → 5.1.0b3. SQLite schema 9.
- A detached Qt worker binds to its original parent session, has its own objective and can optionally take a typed snapshot of parent history. The operator can pause at a turn boundary, send an instruction, resume, finish, cancel, discard, or explicitly hand a completed response back to the parent. The run uses the existing WorkerSession and provider adapters. Qt permits one provider-producing run at a time.
- Audit covered late or repeated events, acknowledgement after persistence, billed partial output, model and speaker identity, parent selection across same-named sessions, and receipt recovery after reopening SQLite. The end-to-end test inspects outgoing Ollama HTTP payloads at a mocked transport and checks that Finish issues no extra request. Three legacy factory tests now inject an offline executor and join their workers.
- CPython 3.15.2 on Linux. Baseline targeted tests passed 156. On the candidate, 18 targeted modules passed 219 and the full pytest suite passed 1,778 with 28 skips. Ruff, mypy (100 source files), pip check, version progression and staged whitespace checks passed. The clean wheel outside the checkout passed module-provenance and CLI version checks, Qt title/About, and a detached-window run with a deterministic response and durable handoff.
- The Windows workflow adds an installed-wheel worker-window check. Native Windows CI, physical desktop acceptance, credentialed provider acceptance and publication have separate evidence.

---

## 2026-12-03 — Native bounded Bridge Auto

- ORCH-20261203-005 / MPO-DEV-201. Branch `feature/2026-12-03-native-bridge-auto` from `20ba6054470aca0c6cfd856e527038172e91467a`. Build 5.1.0b1 → 5.1.0b2 (prerelease). Tk remains the default. SQLite schema 9, embedded framework v6.4.1-HCII and MPO 1.3 remain in use.
- The native action starts one bounded WorkerSession in Bridge policy. Its frozen plan validates the starter, ordered participants, initial context, turn cap and spend before committing ordinary input. Every provider receives its own instructions and model, typed seed and prior acknowledged responses.
- The Qt owner records the authoritative turn, reported usage and model receipt in one SQLite transaction before the worker can advance. Duplicate events cannot repeat a durable write. Failed saves, incomplete responses and unknown spend under a finite limit stop rotation. Close waits for the active request to drain.
- Workspace technical review covered actual SDK/HTTP payloads, empty billed responses, cancellation, delayed and failed saves, duplicate events, same-named sessions, reopening SQLite, existing Step/Send and legacy workers. The baseline Step/continuity checks passed 37 tests. On the candidate, 19 targeted modules passed 241 tests and the full Linux CPython 3.15.2 suite passed 1,721 with 28 skips. Ruff, mypy (96 source files), pip check, version progression and staged diff checks passed.
- The initial suite flagged a broad exception handler at thread startup, which was narrowed. A separate run overlapped wheel building and counted a generated second source tree; testing the clean source tree passed with the inventory assertion intact. The wheel was installed outside the checkout, both CLI versions, title and About matched, and both installed desktop launchers opened and exited cleanly.
- Native Windows CI, physical Windows and credential-backend retest, authorized live-provider checks and release publication have separate evidence. Worker windows are the following increment.

---

## 2026-12-03 — Versioned native reconstruction foundation

- ORCH-20261203-004 / MPO-DEV-203. Branch `feature/2026-12-03-versioned-qt-workbench` from `5f089617916e4b3daa0703386e8c35555985cb91`. Build 5.0.1 → 5.1.0b1 (prerelease). This increment adds the native application shell and persistent settings. The packet, embedded framework and SQLite schema retain independent versions.
- File, View, Run, Tools and Help menus share nine actions with controls and shortcuts. Startup composes a long-lived settings controller, session coordinator, transcript and the existing worker adapter. The scoped settings editor supports Apply for this run, Save to persist, and Cancel for unaccepted edits. It preserves blank credentials, stored zero-valued sampling parameters and each selected session’s objective and pack. Failure feedback distinguishes possible earlier keyring writes from config-file success.
- Workspace self-audit covered version progression, credential storage and failure paths, selected-session state, enabled actions, wheel provenance and the unchanged execution path. The full Linux suite exposed old version assertions and a discard test that sampled the intermediate CANCELLED state. Its test now waits for the specified DISCARDED outcome.
- CPython 3.15.2 x64 on Linux. Ten targeted modules passed 117 tests. Full pytest passed 1,643 with 28 skips and one Tcl interpreter cleanup warning in a Tk worker-window test. Ruff, mypy (94 sources), pip check, the version-advance check and git diff --check passed. Source Tk/Qt and clean installed-wheel launchers opened and closed. Installed metadata, both CLI versions, title and native About agreed. Offscreen controls and keyboard navigation exercised at 100% and 150% scale.
- The PR’s Windows workflow checks the actual installer, full tests and both installed GUIs. Native operator retest covers visual layout, keyboard controls, settings Save/relaunch, draft isolation and Manual Send/Bridge Step on an authorized test profile. Bridge Auto remains a separate packet.

---

## 2026-12-03 — Native Qt Bridge Step

- ORCH-20261203-001 / MPO-DEV-201, based on PR #106 merge `1feb3cc04f28f23f35039041f59c462ec96716c9`. Rechecked the shared execution paths after the Windows diagnostic correction.
- The Qt workbench supports one provider response per Step. A saved conversation can continue with an empty composer. New conversations require text and an eligible starter. The settings dialog holds starter changes for this run. The workbench reports the next eligible speaker and retains ordinary input on preflight rejection.
- Provider requests share the manual worker, typed history, usage, cancellation and streaming handling. The tests exercise real workers with deterministic adapters, two same-named SQLite sessions, wraparound after reload, local commands, startup failure, duplicate clicks and authoritative and interrupted responses.
- ChatGPT workspace audit on x64 CPython 3.15.2 with Qt and a Linux virtual display. The five targeted modules passed 73 tests. Full pytest passed 1,639 with 28 skips. Ruff and mypy passed. Native Windows and installed-wheel gates run on the PR. Operator desktop retest is tracked separately.

---

## 2026-12-03 — Windows process working-set diagnostic

- ORCH-20261203-002 / MPO-DEV-208, based on `8cab144aff2c4e80a252eea578f61e159aed5090`. The [Windows run for PR #105](https://github.com/drop0ne/atticus-mpo/actions/runs/47180753390/job/144519035542) completed its wheel checks and reported one full-suite failure. Reading the current process working set returned unavailable.
- The diagnostic declares the native handle, buffer pointer, structure length and result types for both Windows APIs. On failure it captures each API's error code. Regression tests exercise a positive working set, a missing export, successful fallback and genuine failure. The Windows workflow runs the RSS group separately before the full suite and installed-wheel checks.
- ChatGPT coding workspace review on CPython 3.15.2 x64, Linux virtual display. The targeted RSS group passed 9 tests. Full pytest passed 1,620 with 28 skips. Ruff, mypy (90 source files) and the whitespace check passed. The corrective PR's Windows workflow records native acceptance. Operator retesting is tracked separately.

---

## 2026-12-03 — Development governance and packet format 1.3

- ORCH-20261203-003 / MPO-DEV-209. Jake authorized the ChatGPT engineering teammate and designated coding workspace roles. The workspace implemented and reviewed the changes from `release-candidate` at `1fa1501071bb892b0685d5d024d277ddb8988eed`. [Implementation and per-file diff](https://github.com/drop0ne/atticus-mpo/commit/ea07faa71a8da6f7ab13bb16c1f511973fbe2d59) · [PR #104](https://github.com/drop0ne/atticus-mpo/pull/104).
- Changed the contributor policy, lifecycle, index, README process wording, packet/build/review/log templates, structural validator and its tests. Format 1.3 distinguishes the recorded approval source, workspace receipt, evidence and audit. Verified a draft packet still passes structural validation. Existing v1.1 and v1.2 ledger fields, builder aliases and historical attribution remain readable.
- Linux x86-64, standard CPython 3.15.2, Xorg virtual display. `git diff --check` passed. `python -m pytest tests/test_packet_validator.py tests/test_packet_dispatch.py -v` passed 66. Full `python -m pytest -ra` passed 1,585, with 25 skips for the deprecated LoopEngine. `python -m ruff check .` passed. `python -m mypy .` passed across 89 source files.
- An initial full run identified a missing historical role reference in the lifecycle guide. The corrected guide passes the existing assertion. Another run counted an untracked wheel build directory in the source inventory. The clean run above used only the checkout sources. The workspace reviewed the diff and acceptance criteria. At this entry the PR is open.

---

## How to Use This Log

- **New entries go at the top** (reverse chronological order).
- Every entry must include: date, scope summary, changed files, test evidence, commit/PR reference.
- Do not replace evidence with narrative summaries.
- If a claim is not tested, say so.
- This log replaces the following retired documents: `RECOVERY_LEDGER.md`, `RECOVERY_PROGRAM.md`, all `SPRINT_*.md` files, `ARCHITECTURE_PROGRESS_LOG.md`, `ARCHITECTURE_PLAN.md`, `MIGRATION_NOTES.md`, `MPO_META_COGNITION_PROGRESS.md`, `STREAMING_HEADLESS_PROGRESS.md`.

---

## 2026-12-03 — Windows development environment

- ORCH-20261203-002 / MPO-DEV-208. Jake approved development on standard x64 CPython 3.15.2. The designated workspace implemented and reviewed the installer with the package floor at 3.11. [Implementation and per-file diff](https://github.com/drop0ne/atticus-mpo/commit/a67b3b6a45500a2b0fc0f55e348f38e458bb943d) · [PR #105](https://github.com/drop0ne/atticus-mpo/pull/105).
- Changed the CMD entry point, added the checkout-local setup helper, interpreter pin, native Windows check and installer regressions, and updated packaging guidance. Default setup installs Qt and the secure extra. Development mode adds the test, lint and type tools. Checks reject mismatched interpreters, redirected or shared files, foreign editable installs and conflicting environments before package changes.
- Linux x86-64 on CPython 3.15.2. Clean dependency resolution, repeat editable installation, SQLite, Tk, Qt, provider SDK imports and `pip check` passed. `python -m pytest tests/test_desktop_launch.py tests/test_version_metadata.py tests/test_qt_workbench.py tests/test_qt_turns.py tests/test_migration_atomicity.py tests/test_windows_setup.py -v` passed 48 with 3 Windows-only skips. Full `python -m pytest -ra` passed 1,581 with 28 skips (25 deprecated LoopEngine, 3 Windows-only). `git diff --check`, `python -m ruff check .` and `python -m mypy .` passed (90 source files).
- Linux Xorg virtual display, Qt 6.12.1 and Tk 9.0.4. Source and both installed launchers opened each GUI and exited cleanly. The wheel ran from outside the checkout in a clean environment. The copied schema-8 fixture migrated to schema 9, reopened the saved conversation and preserved visibility on Markdown export. Wheel SHA-256 `b271f1d4c9a519a0f143014a61f515dcfd31c6c2c681ebd8b0e224bdc5415894`. CPython 3.11.18 separately passed six launch smokes.
- The [first complete native Windows run](https://github.com/drop0ne/atticus-mpo/actions/runs/47179649075) passed clean setup, repeat setup and all 34 installer tests. Its full suite exposed a WAV-specific test using Windows' default MP3 format, and Windows mypy found eight errors in platform diagnostics. The installed Qt window appeared, but the probe failed to establish a clean exit. The workspace made the WAV fixture deterministic, separated Windows and POSIX memory probes, added a native RSS assertion and revised the GUI check to retain process handles and report separate exit codes. Provider requests, playback policy and spend accounting keep their existing behavior.
- At this entry the PR is open. Native Windows CI and the operator’s Windows retest are separate acceptance events. Re-pin the Bridge Step packet to the target branch after the installer merges.

---

## 2026-12-03 — Project documentation location

- Added the restricted project folder to the README and index. The index maps operator guides and verification notes to Drive, and maps checkout-specific guidance to the repository.
- Verified that the folder links match and that every new relative link resolves in the checkout. Only README, INDEX and this log changed.
- [Documentation change](https://github.com/drop0ne/atticus-mpo/commit/ac543a5fa01c0e6da8cd00aab9554654c5e21e78) on `docs/mpo-project-documentation`, based on `release-candidate` after PRs #101 and #102.

---

## 2026-12-03 — PySide6 session workbench

- **Branch** `refactor/pyside6-session-workbench`. [PR #101](https://github.com/drop0ne/atticus-mpo/pull/101) targets `release-candidate`. The [implementation and per-file diff](https://github.com/drop0ne/atticus-mpo/commit/51b6359f533b9565d2ca8bffdea3242b0d7cd773) cover 34 source, test and packaging files.
- **Scope** Native session list, new/reloaded conversations, isolated input drafts, filtering, Markdown export, session-provider settings, manual turns, streamed previews, local commands, cancellation and usage accounting. The two consoles share manual mission and adapter construction.
- **Reproduced and fixed** Installed scripts failed to load the launcher or resolved their wrapper directory as the app root. The Ollama adapter imported an undeclared HTTP dependency. Logging could prevent first-launch legacy profile migration. Ollama's streaming packet route discarded usage and truncation metadata.
- **Baseline** A fresh install failed during pytest collection (20 errors). With the direct HTTP dependency supplied, a virtual-display run produced 1,514 passed, 25 skipped and 18 failed. Existing assertions referred to a retired document location, schema 8, an earlier memory formatter and an optional callback in place of the cancel control.
- **Verified** Python 3.12, PySide6 6.12.1, Linux. The full suite produced 1,545 passed and 25 skipped. Ruff passed and mypy passed over 89 source files. A rebuilt, separately installed wheel launched both consoles from outside the repository. A local HTTP fixture exercised the real Ollama transport, worker and SQLite for streaming and nonstreaming conversations, truncation and premature EOF.
- **Pending** Bridge and worker parity, remaining settings and tools, native Windows acceptance and actual inference. The package remains v5.0.1 during this migration.

---

## Baseline Promotion History

| Date | From Branch | To Baseline | Reason | Evidence |
|------|-------------|-------------|--------|----------|
| 2026-04-10 | release/stable | release-candidate | Sync-back to release-candidate | PR #89, merge 5db143d |
| 2026-04-10 | release-candidate | release/stable | Stable promotion | PR #88, merge 37efaa7 |
| 2026-04-10 | docs/2026-04-09-governance-hardening-promotion | release-candidate | Phase 7 governance hardening | PR #87, merge 4601828 |
| 2026-04-10 | refactor/2026-04-09-architecture-simplification | release-candidate | Phase 6 architecture simplification | PR #86, merge 7f16d0c |
| 2026-04-10 | test/2026-04-09-regression-net | release-candidate | Phase 5 regression sentinel | PR #85, merge 71543f9 |
| 2026-04-10 | bugfix/2026-04-09-session-status-normalization | release-candidate | Phase 4 mark_idle() wiring | PR #84, merge 10ded10 |
| 2026-04-10 | bugfix/2026-04-09-result-contract-hardening | release-candidate | Phase 2 COMPLETED handler guard | PR #83, merge 663880e |
| 2026-04-10 | bugfix/2026-04-10-bridge-auto-seed-continuity-v2 | release-candidate | Phase 1b bridge_auto continuity | PR #82, merge bfd05b7 |
| 2026-04-09 | bugfix/2026-04-09-typed-seed-continuity-seam | release-candidate | Phase 1a continuity seam | PR #78, merge ac6b3e7 |
| 2026-04-09 | release-candidate | active clean baseline | Post-PR-75 baseline for recovery program | compare + repo verification |

---

## Active / Pending Work

No recovery work remains in progress. The post-recovery implementation program (ORCH-20260411-010, merged PR #92) is the current governing plan. See `ROADMAP.md` for the packet execution schedule.

---

## Completed Work (Reverse Chronological)

---

### 2026-12-03 — Atomic SQLite upgrades

- **Branch** `fix/atomic-sqlite-upgrades`. [PR #102](https://github.com/drop0ne/atticus-mpo/pull/102) targets `release-candidate`. [Implementation and per-file diff](https://github.com/drop0ne/atticus-mpo/commit/383a4db89b0befdaf74a4ac0ce484e71d922e1da).
- **Changed files** `persistence/migrations.py` keeps DDL and its version update in a single write transaction. `tests/test_migration_atomicity.py` reproduces failures at four upgrade steps, checks previously saved data, reopens and retries, and covers competing openers. All five new cases pass. Four failed on the base implementation.
- **Verification** Schema version stays at 9. The targeted migration and memory-cell tests passed. Ruff and mypy pass on the migration changes. On this independent branch the full run produced 1,519 passed, 25 skipped and the same 18 historical failures recorded on the base.
- **Recovery scope** Retrying an upgrade is supported after a failure under the fixed runner. A database already left inconsistent by an older build still needs diagnosis.

---

### 2026-04-12 — Packet 013: UI Wiring Audit + Operator-Truth Fixes
- **Packet ID:** ORCH-20260411-013
- **Branch:** refactor/2026-04-11-ui-wiring-audit
- **Scope:** Systematic audit of 55+ operator-facing controls. Inventoried all buttons, menus, keyboard bindings, and combobox controls across `ui/app.py`, `ui/settings_dialog.py`, and `ui/worker_window.py`. Traced handler→backend mapping for each. Removed dead LoopEngine handler spine: 7 methods (~75 lines), `_loop_engine` attribute, `LoopEngine` import, `_engine_stream_turn`/`_engine_stream_header_open` state variables, and dead branches in `stop_auto()`, `_sync_stop_button()`, and `_shutdown()`. Simplified Stop button to WorkerSession-only wiring.
- **Changed Files:** `ui/app.py` (dead code removal, stop button wiring), `tests/test_ui_wiring_audit.py` (new, 13 tests)
- **Gate Results:** pytest 1446 passed / 26 skipped / 8 pre-existing failures; ruff 0 new errors
- **Status:** COMPLETE

---

### 2026-04-12 — Packet 012: Runtime Authority Map + Session Startup Unification
- **Packet ID:** ORCH-20260411-012
- **Branch:** refactor/2026-04-11-session-startup-unification
- **Scope:** Unified duplicate session-startup logic in `ui/app.py`. Extracted `_build_adapter()` as single construction site for `ProviderTurnAdapter` (eliminates 11-param duplication). Extracted `_launch_headless_session()` as shared session-start + polling seam. Both `_start_session_send()` (manual/bridge-step) and `bridge_auto()` now delegate to these helpers. Existing `_make_executor` factory closure reduced to one-liner via `_build_adapter`. Phase 1a/1b continuity behavior fully preserved.
- **Changed Files:** `ui/app.py` (refactored `_start_session_send`, `bridge_auto`), `tests/test_startup_authority_unification.py` (new, 6 tests), `tests/test_bridge_auto_seed_continuity.py` (updated mocks for unified architecture)
- **Gate Results:** pytest 1433 passed / 26 skipped / 8 pre-existing failures (6 PROCESS_PIPELINE.md, 2 known); ruff 0 new errors
- **Status:** COMPLETE

---

### 2026-04-12 — Packet 011: Canonical Doc State Normalization
- **Packet ID:** ORCH-20260411-011
- **Branch:** docs/2026-04-12-state-normalization-p011
- **Scope:** Canonical doc normalization — ROADMAP.md, KNOWN_ISSUES.md, WORK_LOG.md, INDEX.md. Updated Phase 6 and Phase 7 to COMPLETE status across all doc surfaces. Removed stale pending/in-progress language. Added post-recovery implementation program table. Added governing packet references for N4, N5, N2.
- **Changed Files:** `ROADMAP.md`, `WORK_LOG.md`, `KNOWN_ISSUES.md`
- **Status:** COMPLETE

---

### 2026-04-11 — PR #92: Deep Research Implementation Program Packet Chain
- **PR:** #92 — **Commit:** f239352
- **Branch:** orchestration/2026-04-11-deep-research-implementation-program
- **Scope:** Planning-only. Added packet template v1.2, master packet ORCH-20260411-010, and phase packets 011–016 governing the post-recovery implementation program.
- **Changed Files:** `packets/ORCH-20260411-010.md` through `-016.md`, `templates/` additions
- **Notes:** No runtime code changes. Establishes the governing packet chain for all post-recovery implementation work.

---

### 2026-04-10 — PR #89: Sync-Back to release-candidate
- **PR:** #89 — **Commit:** 5db143d
- **Branch:** release/stable → release-candidate
- **Scope:** Sync-back merge from release/stable to release-candidate after stable promotion.

---

### 2026-04-10 — PR #88: Stable Promotion
- **PR:** #88 — **Commit:** 37efaa7
- **Branch:** release-candidate → release/stable
- **Scope:** Promoted release-candidate baseline (post-Phase-7) to release/stable.

---

### 2026-04-10 — Recovery Phase 7: Governance Hardening and Promotion
- **Packet ID:** ORCH-20260409-007
- **Branch:** docs/2026-04-09-governance-hardening-promotion
- **PR:** #87 — **Commit:** 4601828
- **Scope:** Documentation consolidation completed. INDEX.md established as master entry point. DEV_LIFECYCLE.md and ORCHESTRATION.md updated. 33-doc corpus replaced with consolidated canonical set. Stale docs retired to `archive/`.
- **Status:** ✅ COMPLETE

---

### 2026-04-10 — Recovery Phase 6: Architecture Simplification
- **Packet ID:** ORCH-20260409-006
- **Branch:** refactor/2026-04-09-architecture-simplification
- **PR:** #86 — **Commit:** 7f16d0c (build commit db58392)
- **Scope:** Deleted dead ConversationService-queue UI spine: `_start_turn`, `_process_queue`, `_handle_message`, `_refresh_clipboard_text_cache`, `_clipboard_text_snapshot`, `_result_queue` attr, `_clipboard_text_cache` attr, `self.after(_POLL_MS, self._process_queue)` scheduling, 9 unused imports. Net -118 lines in `ui/app.py`. Post-build audit completed.
- **Tests:** 1433 passed, 26 skipped, 2 pre-existing failures. 3 new Phase 6 dead-code canary tests.
- **Identified but out-of-scope:** `self._loop_engine` (always None), `EngineTurnExecutor` (test-only), `loop_engine.py` (deprecated D131).
- **Status:** ✅ COMPLETE

---

### 2026-04-10 — Recovery Phase 5: Regression Net
- **Packet ID:** ORCH-20260409-005
- **Branch:** test/2026-04-09-regression-net
- **PR:** #85 — **Commit:** 71543f9
- **Scope:** Three-layer regression sentinel preventing repaired seams from reopening: coverage-map, AST-based source canary (`_context_to_turns` guard), Phase 2+4 cross-seam integration tests.
- **Changed Files:** `tests/test_recovery_sentinel.py` (new, +377, 11 tests)
- **Gate Results:** pytest 1430 passed / 26 skipped / 2 pre-existing failures; ruff clean; mypy 23 pre-existing only
- **Notes:** Total recovery regression coverage after this phase: 65 per-phase tests + 11 sentinel tests = 76 tests protecting Phases 1–4. Sentinel tests complement per-phase tests and catch seam-interaction regressions that isolated tests cannot see.

---

### 2026-04-10 — Recovery Phase 4: Session Completion and Status Normalization
- **Packet ID:** ORCH-20260409-004
- **Branch:** bugfix/2026-04-09-session-status-normalization
- **PR:** #84 — **Commit:** 10ded10
- **Scope:** Wired `self._vm.mark_idle()` into `_finish_session_send()` before `on_session_loaded()` path. No stale "Requesting ..." state after finished runs.
- **Changed Files:** `ui/app.py` (+10), `tests/test_session_status_restoration.py` (new, +218, 8 tests)
- **Gate Results:** pytest 1413 passed / 26 skipped / 2 pre-existing failures; ruff clean; mypy 23 pre-existing only
- **Notes:** `mark_idle()` was defined in `services/viewmodel.py:372` but never called from `ui/app.py`. Gap closed with single-line wiring. Loaded-session path overwrites via `on_session_loaded()` after `mark_idle()`, so both flows land on deterministic final state.

---

### 2026-04-10 — Recovery Phase 3: Live Transcript Render Repair (Verified-Only)
- **Packet ID:** ORCH-20260409-003
- **Branch:** n/a (fixes landed across prior hotfix branches before staged recovery began)
- **Scope:** Stream epoch counter on TranscriptManager prevents stale render interference. Committed boundary mark at `"end-1c"` prevents preview tattooing. Epoch guard in `_render_active_tail`.
- **Tests verified:** `test_stream_epoch.py` (12 tests) + `test_committed_boundary_mark.py` (8 tests) — all pass
- **Notes:** No additional code changes in the 2026-04-10 sprint. Phase 3 fixes were already present on `release-candidate` HEAD.

---

### 2026-04-10 — Recovery Phase 2: Result Contract Hardening
- **Packet ID:** ORCH-20260409-002
- **Branch:** bugfix/2026-04-09-result-contract-hardening
- **PR:** #83 — **Commit:** 663880e
- **Scope:** COMPLETED handler uses `isinstance(_m, dict)` guard before `.get()`. Anomaly warning log added. Terminal fallback hardened.
- **Changed Files:** `ui/app.py` (+14, -2), `tests/test_mission_result_fallback.py` (+94, 6 new tests in `TestCompletedHandlerMetricsGuard`)
- **Gate Results:** pytest 1411 passed / 26 skipped / 2 pre-existing failures; ruff clean; mypy 23 pre-existing only
- **Notes:** Prior Phase 2 terminal fallback hardening landed earlier via a different packet. This packet closed the COMPLETED handler gap at the same seam.

---

### 2026-04-10 — Recovery Phase 1b: Context Continuity Hotfix (Bridge Auto)
- **Packet ID:** ORCH-20260410-008
- **Branch:** bugfix/2026-04-10-bridge-auto-seed-continuity-v2
- **PR:** #82 — **Commit:** bfd05b7
- **Scope:** `bridge_auto()` builds `seed_turns` and threads through both `_make_executor` and `WorkerSession`.
- **Changed Files:** `ui/app.py` (+11), `tests/test_bridge_auto_seed_continuity.py` (new, +311, 3 tests)
- **Gate Results:** pytest 1405 passed / 26 skipped / 2 pre-existing failures; ruff clean; mypy 23 pre-existing only
- **Notes:** Bridge Step does NOT share a construction site with Bridge Auto; Bridge Step delegates to `_start_session_send()` which already uses the Phase 1a fix. Parent-fail / HEAD-pass verified on 2/3 tests.

---

### 2026-04-09 — Recovery Phase 1a: Context Continuity Hotfix (Manual-Send)
- **Packet ID:** ORCH-20260409-001
- **Branch:** bugfix/2026-04-09-typed-seed-continuity-seam
- **PR:** #78 — **Commit:** ac6b3e7
- **Scope:** Typed seed into WorkerSession + ProviderTurnAdapter. `adapt_typed()` with `allow_lossy` guard. `TranscriptManager.get_committed_typed_turns()` accessor.
- **Changed Files:** `core/session.py` (+22), `services/session_turn_adapter.py` (+65, -5), `services/transcript_manager.py` (+11), `ui/app.py` (+15, -1), `tests/test_session_seed_speaker_fidelity.py` (new, +155, 4 tests), `tests/test_b4_phase_a.py` (+12, -8)
- **Gate Results:** All pre-existing pass; 4 new tests pass; ruff 0 new errors; mypy 0 new errors
- **Notes:** Mixed-speaker seed preservation parametrized over `Speaker.__members__`. This packet delivered the typed seed foundation that Phase 1b extended to Bridge Auto.

---

### 2026-04-09 — Recovery Phase 0: Rebaseline and Branch Hygiene
- **Scope:** Confirmed `release-candidate` as the active clean baseline. Froze contaminated hotfix branches as non-authoritative. Verified Sprint B already present and not to be re-run.
- **Notes:** All subsequent recovery phases branch from `release-candidate` only.

---

### 2026-04-06 — Sprint B3.1: Ollama Compliance
- **Branch:** feature/2026-04-06-b3-ollama-compliance
- **Scope:** Ollama parity across the full stack: Speaker.OLLAMA in speaker labels, TTS helpers, bridge rotation, plugin input.

---

### 2026-04-06 — Sprint B3: UX Polish and Routing
- **Branch:** feature/2026-04-06-b3-ux-polish-routing
- **Scope:** UX routing polish for multi-provider workflows.

---

### 2026-04-06 — Sprint B2: Ollama / Gemma Integration
- **Branch:** feature/2026-04-06-ollama-gemma-b2
- **Scope:** Ollama provider adapter and Gemma model integration.

---

### 2026-04-06 — Sprint B1: Provider Kernel Foundation
- **Branch:** feature/2026-04-06-provider-kernel-b1
- **Scope:** Provider kernel foundation enabling multi-provider runtime with registry-based construction.

---

### 2026-04-05 — Sprint A1: Streaming Stabilization / Stop-Preserve
- **Branch:** refactor/2026-04-05-transcript-manager
- **Scope:** Streaming stabilization with TranscriptManager as authoritative source of truth. Stop-preserve for partial text. UI projection layer established.
- **Parent program:** 7-phase streaming/headless architecture plan.

---

### 2026-04-02 — TDC-1 Phase 3 + Operator-Authorized UI Workload
- **Artifact:** atticus_v5_0_0_tdc1_phase3.zip
- **Scope:** Final phase of Tech Debt Cancellation. DEBT-02, VERIFY-010, BUG-007 canceled; DEBT-03 contained (60%); DEBT-06 canceled. Overall TDC-1 completion: 92%.
- **Also delivered:** Help → About ATTICUS dialog, IBM-green ASCII boot screen, FRAMEWORK_VERSION constant, version source discipline.

---

### Pre-April 2026 — Version Migration History

#### v4.6.1 → v4.6.2
- OpenAI catalog filtering and cache upgrade (schema v2 for richer metadata)
- Gemini cleanup: default model → `gemini-2.5-flash`, structured contents, system instructions via `GenerateContentConfig`
- Gate results: 550 passed, ruff 0 errors, mypy 0 errors (44 source files)

#### v4.5.2 → v4.6.0
- Dynamic prompt variables (request-bound, non-destructive templating)

#### v4.0.0a1 → v4.6.1
- CellPack as operator-facing abstraction
- OrchestratorState run-phase tracking
- Module-level singleton registry
- Provider ImportError fallbacks with type:ignore annotations
- Multiple alpha-series sprints building the multi-agent architecture

#### v3.x → v4.0.0a1
- Operator-facing rename from Dual LLM Workbench to ATTICUS
- Memory cells introduced as prompt-initialization foundation
- Gemini added through provider registry pattern
- StrEnum replaces str+Enum (Python 3.11+)
- Deny-by-default secret storage
- Explicit Anthropic API params (no **kwargs dict)
- Explicit package discovery in pyproject.toml

---

## Rules for This Log

1. New entries at the top. Reverse chronological order.
2. Do not replace evidence with narrative summaries.
3. If a change is partially done, record the partial state and what remains.
4. If the operator changes scope mid-sprint, record the change.
5. If a PR is abandoned or superseded, preserve the record; do not delete it.
6. Use `templates/WORK_LOG_ENTRY_TEMPLATE.md` for the entry format.
