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

- [ ] 0.1 Wesker `43f76fb`: format `docs/local_guards_check.py` with pinned ruff; push after asking.
- [ ] 0.2 Ground and fix the order-dependent `test_flag_over_an_unreadable_store_exits_2` (fails in the full suite,
  passes alone).
- [x] 0.3 The #143 records: `complete-paired-repair/tasks.md` 14.3a C3 and `docs/REPAIR_WORKFLOW_2026-10-26.md` C3 are
  marked REFUTED, and `complete-paired-repair` points at `design.md` §9. Landed with this change.
- [x] 0.4 Founder's rulings before P1: the spellings (`design.md` §4) and the K-II contact points (§10). Ruled
  2026-11-14.
- [x] 0.5 Founder's ruling before P3: S1's CPU time and the instrument (§3). Ruled 2026-11-14.
- [x] 0.5a Founder's ruling: Knowability II W1 (the missing boundary guards) comes after this build (§11). Ruled
  2026-11-14.
- [x] 0.6 New issues: each one is filed when its item starts, and recorded in the queue then (ruled 2026-11-14). The
  existing issues each item maps to are updated when the item lands.

**Ground first** (§7). Each row ends one of two ways:
- reproduced, and handed to its home item;
- recorded as closed in `LEDGER.md`.

- [ ] 0.7 Control in the mutant-left state voids a real kill (entry 56) → B-control
- [ ] 0.8 `shared_state` misattribution (entry 52) → B-control
- [ ] 0.9 Write-refusal attribution, `7c3d0d2`'s fixture (entry 69) → B-write
- [ ] 0.10 Memory rollup "NOT bounded" on a capped in-process run (entry 44) → B-memory
- [ ] 0.11 Instrument allocations charged to the mutant (entry 11) → B-instrument, B-memory
- [ ] 0.12 G-effort: process CPU time charges the instrument's threads (entry 11) → S1 scoping
- [ ] 0.13 The removal probe ignores reach qualification (entry 91) → B-redundant
- [ ] 0.14 Wesker's effective rate excludes candidates; empty case 100 vs 0 (entry 108) → B-classes
- [ ] 0.15 `not_proven` rendered installed (entry 6) → B-install
- [ ] 0.16 The fallback labels a survivor "killable" with no search (entry 2, `592de1f`) → B-classes
- [ ] 0.17 `has_line_gap` differs between audit and converge (entry 2) → B-consult
- [ ] 0.18 Audit's `--check-strict` never reads validity (entry 9) → B-exit
- [ ] 0.19 The dead `"exception"` disjunct in `SUITE_DETECTION_KILLS` (entry 2) → B-pairing
- [ ] 0.20 Memo-transparency premise (entry 3) → S1
- [ ] 0.21 The isolated worker's `sys.path` vs the session's (entry 8) → B-load
- [ ] 0.22 A superset suite pins less (entry 131) → B-control
- [ ] 0.23 `repr` pins hash-order dependent (entry 38) → B-golden
- [ ] 0.24 Untyped tests credited with kills (entry 22) → B-redundant
- [ ] 0.25 `count_basis` "exact" from absence (entry 35) → B-faults
- [ ] 0.26 `ExecutableProperty.confidence` reaching a surface (entry 29) → B-confidence
- [ ] 0.27 A bounded stop with a value witness beyond the bound (the 2026-11-14 review) → B-diverged
- [ ] 0.28 A value captured at import changes the result with identical bytecode (review) → B-cache, S1
- [ ] 0.29 The audit hook is blind to `time.time()` and `os.environ.get()` (review) → S1
- [ ] 0.30 Restoring a target binding leaves a fixture's alias contaminated (review) → S2, B-control

## 1. P1: Signs (S4)

- [ ] 1.1 B-faults. Deps: 0.2, 0.25.
- [ ] 1.2 B-exit: the per-cause table and its registration, first, so later items register into it. Deps: 0.2, 0.18.
- [ ] 1.3 B-classes. The rename of `genuine_equivalent` changes the one line of Knowability II's constraint block
  that names it, in the same commit. Deps: 0.4, 1.2, 0.14, 0.16.
- [ ] 1.4 B-diverged. Deps: 1.2, 1.3, 0.27.
- [ ] 1.5 B-history. Deps: 1.3.
- [ ] 1.6 B-pairing (both repositories). Deps: 1.3, 0.19.

## 2. P2: Identity and universe (S3)

- [ ] 2.1 The S3 record (both repositories). Deps: P1.
- [ ] 2.2 B-identity. Deps: 2.1.
- [ ] 2.3 B-universe. Deps: 2.1.
- [ ] 2.4 B-load. Deps: 2.2, 0.21.

## 3. P3: Observation (S1)

- [ ] 3.1 S1, the owned execution observation, with its stated boundary and the setup basis (Wesker). Deps: 0.5, 0.12,
  0.20, 0.28, 0.29, P2.
- [ ] 3.2 B-effort. Deps: 3.1.
- [ ] 3.3 B-golden. Deps: 3.1, 0.23.

## 4. P4: Owned process (S2)

- [ ] 4.1 S2, the owned-process primitive: authored state and containment, each enforced, inside the recycled worker
  too (Wesker). Deps: P2, P3, 0.30.
- [ ] 4.2 B-control. Deps: 4.1, 0.7, 0.8, 0.22.
- [ ] 4.3 B-sandbox. Deps: 4.1.
- [ ] 4.4 B-instrument. Deps: 4.1, 0.11.
- [ ] 4.5 B-write. Deps: 4.3, 0.9.
- [ ] 4.6 B-memory. Deps: 4.1, 0.10, 0.11.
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

- [ ] 7.1 B-cache. Deps: 2.1, 3.1, 4.2, 6.1, 0.28.
- [ ] 7.2 B-merge. Deps: 2.1.

## 8. Conditional

- [ ] 8.1 B-confidence. Built only if 0.26 reproduces.

## 9. P8: Records and close

- [ ] 9.1 The `block_fs_writes` boundary documentation (with 4.3).
- [ ] 9.2 READMEs, `--help` and the surfaces brought to the rulings. Each issue is closed with its sha, its pinned
  decision and its measurement.
- [ ] 9.3 Both suites green against the local pair, plus the cross-repo run. Then Knowability II begins on this
  baseline.
