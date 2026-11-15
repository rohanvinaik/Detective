# Tasks

Every unchecked box is remaining work. A checked box names its commit and the measurement that accepted it.
- Take the first unchecked task whose deps are checked.
- The item's warrant, decision, codes and acceptance criterion are its row in [`design.md`](design.md) §6. They are
  not restated here.
- When a row's entries or issues change, re-run
  `python3 crosscheck.py LEDGER.md design.md ../../../docs/REPAIR_QUEUE_2026-10-24.json` from this directory (exit
  `0`).
- An issue closes only on its own acceptance, re-run, with a receipt recorded through
  `scripts/sync_repair_queue.py --accept`. Each open issue's `acceptance_owner` in the queue says what that
  acceptance is.

**Standing commands (AGENTS.md).**
- `export PP=/Users/rohanvinaik/tools/Detective:/Users/rohanvinaik/tools/Wesker`.
- Run every `detective`, `pytest` and `python` call as `PYTHONPATH=$PP .venv/bin/...`.
- The per-issue loop for every item: ground the defect on current code → extract the pure decision → pin it with
  converge → wire it → hand-written intent test → the full gate.
- Gate before every commit:
  - the full suite;
  - `uvx ruff@0.16.7 format <pkg> tests`;
  - `uvx ruff@0.16.7 check <pkg> tests`;
  - `uvx ruff@0.16.7 format --check .`.
- After any Wesker change, also run Detective's suite against the local Wesker.
- Commit to `main` per item. Push per phase, after asking.

## 0. P0: preconditions, rulings, ground first

- [x] 0.1 Wesker `43f76fb`: format `docs/local_guards_check.py` with pinned ruff; push after asking. **2026-11-14:**
  formatted in Wesker `be7ec95` (the output is byte-identical; Wesker suite 2109 passed). Push pending the founder's word.
- [x] 0.2 Ground and fix the order-dependent `test_flag_over_an_unreadable_store_exits_2` (fails in the full suite,
  passes alone). **2026-11-14:** a stale test seam. Since #127 `flag` measures through `audit.audit_profile`, which calls
  the `profile` audit.py bound at import; the test now stubs `Detective.audit.profile`. Product note for B-exit: an
  unknown mutant id with an unreadable store exits 1 without reading the store.
- [x] 0.3 The #143 records: `complete-paired-repair/tasks.md` 14.3a C3 and `docs/REPAIR_WORKFLOW_2026-10-26.md` C3 are
  marked REFUTED, and `complete-paired-repair` points at `design.md` §9. Landed with this change.
- [x] 0.4 Founder's rulings before P1: the spellings (`design.md` §4) and the K-II contact points (§10). Ruled
  2026-11-14.
- [x] 0.5 Founder's ruling before P3: S1's CPU time and the instrument (§3). Ruled 2026-11-14.
- [x] 0.5a Founder's ruling: Knowability II W1 (the missing boundary guards) comes after this build (§11). Ruled
  2026-11-14.
- [x] 0.6 New issues: each one is filed when its item starts, and recorded in the queue then (ruled 2026-11-14). The
  existing issues each item maps to are updated when the item lands.

**Ground first** (§7), measured 2026-11-14. The evidence and fixtures are in `LEDGER.md`'s grounding section, and
the new acceptance cases are in `design.md` §6. Each row ends one of two ways:
- reproduced, and handed to its home item;
- recorded as closed in `LEDGER.md`.

- [x] 0.7 Control in the mutant-left state voids a real kill (entry 56) → B-control. **2026-11-14: reproduced.**
- [x] 0.8 `shared_state` misattribution (entry 52) → B-control. **2026-11-14: reproduced; it also fabricates a crash detection and a suggested test that fails on the original.**
- [x] 0.9 Write-refusal attribution, `7c3d0d2`'s fixture (entry 69) → B-write. **2026-11-14: reproduced.**
- [x] 0.10 Memory rollup "NOT bounded" on a capped in-process run (entry 44) → B-memory. **2026-11-14: reproduced; macOS enforces a cap set above the process's size, and Wesker never sets one.**
- [x] 0.11 Instrument allocations charged to the mutant (entry 11) → B-instrument, B-memory. **2026-11-14: reproduced; the instrument's own thread start dies inside the cap window.**
- [x] 0.12 G-effort: process CPU time charges the instrument's threads (entry 11) → S1 scoping. **2026-11-14: reproduced, split: other threads are about 3%; the step counter on the test's own thread dominates, and the relative bound cancels it.**
- [x] 0.13 The removal probe ignores reach qualification (entry 91) → B-redundant. **2026-11-14: reproduced; `--remove` DELETED a test whose reach was `incomplete_subprocess`.**
- [x] 0.14 Wesker's effective rate excludes candidates; empty case 100 vs 0 (entry 108) → B-classes. **2026-11-14: reproduced; 100% reported where 6/11 is true.**
- [x] 0.15 `not_proven` rendered installed (entry 6) → B-install. **2026-11-14: reproduced.**
- [x] 0.16 The fallback labels a survivor "killable" with no search (entry 2, `592de1f`) → B-classes. **2026-11-14: reproduced.**
- [x] 0.17 `has_line_gap` differs between audit and converge (entry 2) → B-consult. **2026-11-14: not reproduced at the Writes row (closed); it surfaces as a route divergence between the verbs.**
- [x] 0.18 Audit's `--check-strict` never reads validity (entry 9) → B-exit. **2026-11-14: reproduced (`collection_incomplete`: strict audit 0, converge 3).**
- [x] 0.19 The dead `"exception"` disjunct in `SUITE_DETECTION_KILLS` (entry 2) → B-pairing. **2026-11-14: reproduced (dead; also re-spelled at `cli.py:12053`).**
- [x] 0.20 Memo-transparency premise (entry 3) → S1. **2026-11-14: reproduced, stronger: a test failing under plain pytest is recorded green.**
- [x] 0.21 The isolated worker's `sys.path` vs the session's (entry 8) → B-load. **2026-11-14: reproduced, through module identity (`src.pkg.lazy`).**
- [x] 0.22 A superset suite pins less (entry 131) → B-control. **2026-11-14: could not measure as stated; measured instead: early stop on a run kill skips a later value killer, and session state carries across profiles.**
- [x] 0.23 `repr` pins hash-order dependent (entry 38) → B-golden. **2026-11-14: reproduced for the suggested assertion and for an object holding a frozenset; a plain frozenset is pinned sorted.**
- [x] 0.24 Untyped tests credited with kills (entry 22) → B-redundant. **2026-11-14: reproduced, on the library route.**
- [x] 0.25 `count_basis` "exact" from absence (entry 35) → B-faults. **2026-11-14: not reproduced (closed); side finding: the count depends on worker recycling (→ S2).**
- [x] 0.26 `ExecutableProperty.confidence` reaching a surface (entry 29) → B-confidence. **2026-11-14: not reproduced (closed): read by nothing, so B-confidence is not built.**
- [x] 0.27 A bounded stop with a value witness beyond the bound (the 2026-11-14 review) → B-diverged. **2026-11-14: reproduced; no lever raises the bound; an unbounded run certified under the enforced policy id.**
- [x] 0.28 A value captured at import changes the result with identical bytecode (review) → B-cache, S1. **2026-11-14: reproduced; the stale verdict proposed removing the hand-written test.**
- [x] 0.29 The audit hook is blind to `time.time()` and `os.environ.get()` (review) → S1. **2026-11-14: reproduced; the capture proxy misses `from os import environ`.**
- [x] 0.30 Restoring a target binding leaves a fixture's alias contaminated (review) → S2, B-control. **2026-11-14: reproduced; restoring in place is unsound in both directions.**

## 1. P1: Signs (S4)

- [x] 1.1 B-faults: P1's part. Deps: 0.2, 0.25. **2026-11-14, `59f3cf1`:** 71 of 76 converted (66 direct, 5 three-valued), plus a
  real defect fixed: converge read `shape_hazards` off a type that never declares it, so its rows never rendered.
  The residue (5) is reads of facts Detective stashes on Wesker's `ProfilingResult`, which no type declares
  (`not_consulted_dynamic` ×4, `routing_error` ×1). It completes with 2.1, where the S3 record declares the
  profile's own facts, and 7.1, where a cache hit's routing evidence is part of the revalidated basis. That
  residue is CARRIED: it is part of 2.1's and 7.1's acceptance (`FAULT_OPEN` empty), not a P1 dependency, so P2 does
  not wait on itself.
- [x] 1.2 B-exit: the per-cause table and its registration, first, so later items register into it. Deps: 0.2, 0.18.
  **2026-11-14, `bca61d5`:**
  - `Detective/exits.py` owns the table and the pinned `exit_code`; every verb derives its exit from it.
  - Rows held for their owning task: 1.4 (the step-budget stop), 3.2 (the wall), 4.2 and 4.5 (the shared-state
    and write attributions, held at 3), 4.3 (the refused survivor) and 4.6 (the memory cut).
- [x] 1.3 B-classes. The rename of `genuine_equivalent` changes the one line of Knowability II's constraint block
  that names it, in the same commit. Deps: 0.4, 1.2, 0.14, 0.16. **2026-11-15:** Wesker `c9dcca9` and Detective
  `79776a2`; policy 9 → 10 (#53). The cross-repo suite gives 5613 passed against the new Wesker.
  **Residue, carried to its owner:**
  - fence admission over an identical or unclassified mutant (unruled; 1.6, B-pairing's admission table);
  - MC/DC counting any nonzero pytest exit, collection errors included, as a kill (B-classes, Wesker metrics);
  - `zero_survivor_standing`'s cut certificate, to regenerate on a quiet machine;
  - the cli/converge decisions pinned by truth table because converge over-routes (6.1, B-route).
- [ ] 1.4 B-diverged. Deps: 1.2, 1.3, 0.27. Registers its held row in `exits.py`: converge's `ungateable_step_budget_exceeded` becomes the crash
  class (exit 0, named).
- [ ] 1.5 B-history. Deps: 1.3.
- [ ] 1.6 B-pairing (both repositories). Deps: 1.3, 0.19.

## 2. P2: Identity and universe (S3)

- [ ] 2.1 The S3 record (both repositories). It also declares the facts Detective records about a profile
  (`not_consulted_dynamic`, `routing_error`), so B-faults' last 5 reads go direct. That is carried from 1.1, and is
  part of this task's acceptance. Deps: P1.
- [ ] 2.2 B-identity. Deps: 2.1.
- [ ] 2.3 B-universe. Deps: 2.1.
- [ ] 2.4 B-load. Deps: 2.2, 0.21.

## 3. P3: Observation (S1)

- [ ] 3.1 S1, the owned execution observation, with its stated boundary and the setup basis (Wesker). Deps: 0.5, 0.12,
  0.20, 0.28, 0.29, P2.
- [ ] 3.2 B-effort. Deps: 3.1. Registers its held row in `exits.py`: the wall causes (`mutant_wall_undetermined`, `classifier_wall_undetermined`), at
  3 while machine-relative.
- [ ] 3.3 B-golden. Deps: 3.1, 0.23.

## 4. P4: Owned process (S2)

- [ ] 4.1 S2, the owned-process primitive: authored state and containment, each enforced, inside the recycled worker
  too (Wesker). Deps: P2, P3, 0.30.
- [ ] 4.2 B-control. Deps: 4.1, 0.7, 0.8, 0.22. Registers its held row in `exits.py`: `original_also_fails_shared_state`, held at 3 until its
  attribution is measured.
- [ ] 4.3 B-sandbox. Deps: 4.1. Registers its held row in `exits.py`: `refused_survivor` (1) becomes its classified states.
- [ ] 4.4 B-instrument. Deps: 4.1, 0.11.
- [ ] 4.5 B-write. Deps: 4.3, 0.9. Registers its held row in `exits.py`: `write_outside_authority`, held at 3, becomes 2 only where the test's own
  write is observed.
- [ ] 4.6 B-memory. Deps: 4.1, 0.10, 0.11. Registers its held row in `exits.py`: `memory_cut` / `ungateable_memory_cut` split into
  `memory_cap_below_need` (2) and `memory_cap_exceeded` (0).
- [ ] 4.7 B-crash. Deps: 1.2.

## 5. P5: Engine mechanics

- [ ] 5.1 B-install. Deps: P2, 0.15.
- [ ] 5.2 B-bind. Deps: 5.1.
- [ ] 5.3 B-robust. Deps: 5.1.
- [ ] 5.4 B-receiver. Deps: P2.

## 6. P6: Routing and evidence

- [ ] 6.1 B-route. Deps: P2, 3.1.
- [ ] 6.2 B-consult. Deps: 6.1, 0.17.
- [ ] 6.3 B-reach-score. Deps: 4.1.
- [ ] 6.4 B-redundant. Deps: 3.1, 0.13, 0.24.

## 7. P7: Cross-run

- [ ] 7.1 B-cache. Deps: 2.1, 3.1, 4.2, 6.1, 0.28. Carries B-faults' cache-hit read (`routing_error`): its acceptance
  includes `FAULT_OPEN` empty.
- [ ] 7.2 B-merge. Deps: 2.1.

## 8. Conditional

- [x] 8.1 B-confidence. Not built: 0.26 did not reproduce (2026-11-14).

## 9. P8: Records and close

- [ ] 9.1 The `block_fs_writes` boundary documentation (with 4.3).
- [ ] 9.2 READMEs, `--help` and the surfaces brought to the rulings. Each issue is closed with its sha, its pinned
  decision and its measurement.
- [ ] 9.3 Both suites green against the local pair, plus the cross-repo run. Then Knowability II begins on this
  baseline.
