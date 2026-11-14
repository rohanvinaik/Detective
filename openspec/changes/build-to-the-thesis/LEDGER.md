# Warrant audit — ledger

Warrant source: the founder's theory documents (operator_completeness/KNOWABILITY + THEOREM_LEDGER + Lean,
COMMUNICATING_DETERMINISM, NEGATIVE_SPECIFICATION, MECHANICAL_LAYER, DETERMINISTIC_SICP, the constraint
blocks, GLOSSARY). Engineering documents are audit subjects, not warrant. Order: by state, newest first
(inventory: `inventory_decisions.tsv`, from `inventory_decisions.py`). Each entry: the state, where it reaches, the warrant claimed, what the
cited text actually says, the finding, and the founder's ruling.


**Method (founder, 2026-11-13).** Audit first, build once.
- For each state, think about what it is FOR and what the thesis requires of it. Then classify it: **correct**,
  **incorrect**, or **not built to the thesis**.
- What building it right requires goes into the build list below.
- No stopgaps, deprecations or partial fixes during the audit. Building happens once, after the audit, as one
  complete system.
- Entry 2's two sign corrections (`a3eb46c`) were built before this method was stated. They are kept.

## Build list (accumulates; built once, after the audit)

- **B-sandbox** (entry 1, #143): a contained speculative run for effectful functions. Writes go to a disposable
  root, and the speculation owns and reaps any child process. A refused survivor is then classified into the
  states that already exist. Carries: the refusal boundary written into `block_fs_writes`; the strict-gate
  coverage of refused survivors (open, the founder's).
- **B-cache** (entries 4, 108): the verdict cache validated against the measurement's observed footprint; the engine identity in a key is a digest of the engine's code, not its version string.
- **B-robust** (entry 5): the import-hook second look applies to every not-entered cause except `not_reached`.
- **B-install** (entry 6): all three install sites measured; installed iff a site took the mutant; one reading in both modes; `not_proven` removed.
- **B-bind** (entry 6): a bare-name install site must hold the original (identity or `__wrapped__` chain), not merely its name.
- **B-instrument** (entry 7): the target never shares module identity with the instrument; in-process only when observed not loaded by the instrument.
- **B-load** (entry 8): `unconstructible` carried as its own reason (reach in this regime), never `harness_error`; the worker reproduces the session's import regime.
- **B-history** (entry 46): `single_valued` only from proof (every return the same constant), placed in the proven class and never offered to `flag`; a zero-argument function is observed (called twice: if the results differ, a `second_call_pair` of `()` and `()`; if they agree, a candidate); Wesker exposes `sub_mode`.
- **B-write** (entry 69): the original's writes on the same test observed (record-only); a write refusal is the test's (`2`) only when the original also writes outside its authority, otherwise the mutant's behaviour, measured contained (B-sandbox).
- **B-control** (entries 52, 56; KNOWABILITY Def. 2.3): each mutant evaluation AND its original control start from the authored state (a fresh process, or the target module's state restored per evaluation); `control_same` then means what it says; `shared_state` is never routed to the user's test nor gating as the world's.
- **B-identity** (entries 8, 75, 77): a module's identity is the name the session observed it imported under (`module_origins`); one static derivation, only where nothing imported it, replaces the four (routing, regime/import line, loader, the isolated worker's). Test ids resolve to the session's collected node ids; no certificate is verified by bare name, and an unresolvable id is named unverifiable, not approximated.
- **B-route** (entry 43): routing resolves the target's references by definition (import-resolved, qualified), never by simple name across the repo, and uses observed reach from an exact prior trace where one exists, within one function's scope.
- **B-memory** (entries 9, 11, 13, 44): the rollup consumes each run's actual cap standing in both modes (today it prints "NOT bounded" for every capped in-process run); the original controlled under the same cap; a stopped mutant classified from it (cap too low: reader-repairable; original fits: a run difference); every run states whether a cap was applied, in both modes; a `MemoryError` is the cap's only when an allocation under the limit raised it (an explicit raise is not); fixture setup watched. Exit codes per B-exit (founder's ruling): cap too low `2`; a runaway (original fits) is crash class, `0` with the cause named.
- **B-pairing** (entries 12, 15, 37): every reach code Wesker emits has Detective's cause and remedy sentence, guarded across the repos; the verdict carries every observed blocked cause, the page shows the dominant; a fact both repos report has one derivation (Wesker's `universe_size` from the measured population and observed codomain).
- **B-effort** (entries 14, 21, 66, 100; founder's ruling 2026-11-13; warrant DETERMINISTIC_SICP §7, "Determinism is the product; wall-clock is noise"): every mutant's bound and verdict are in units of the
  COMPUTATIONAL EFFORT actually spent trying to kill it, normalized to the hardware and load of the running conditions,
  relative to the original's effort on the same test. Never arbitrary wall-clock on a shifting resource baseline.
  - Where Python executes, effort is counted: bytecode steps across ALL code the call executes, not only the target's.
    An original's unbounded re-run is counted, never capped, and the mutant's cap scales from that count.
  - Where C code or the target's own threads execute, effort is CPU time (process-wide, all threads), normalized by the
    calibrated reference workload: load-invariant, because other processes do not consume this process's CPU time.
  - Wall-clock is never a verdict unit. It survives only as a hang detector for a mutant making no computational
    progress (blocked on a lock, a socket, a child), named as that.
  - An effort exceedance is a run difference: crash class (with B-diverged), `0` with the cause named, stating the
    effort bound it exceeded, and the reader's lever (a larger effort budget) named beside it.
- **B-merge** (entry 20): every shard record carries its full measurement universe (regime, interpreter, isolation, memory cap, budgets) and the merge refuses on any disagreement; shards scheduled by function, not file.
- **B-diverged** (entry 16, founder's ruling): a mutant the step budget stops deterministically is run-only, in the crash class. Wesker's `diverged` disposition, converge's standing and exit (COMPLETE modulo it, named, not UNGATEABLE / exit 3 / `repair_measurement`), and the strict gate all read it as crash-class. `undetermined` (a wall) stays could-not-measure.
- **B-classes** (entries 18, 39, 54, 108, 156, 157): candidate codes named as candidates (Wesker `form_b_equivalence`'s `equivalent`, Detective's `genuine_equivalent`); in Wesker too, the kill rate excludes only PROVEN equivalences, a candidate exclusion is named "modulo N candidates", and an empty denominator is "nothing measured" (one derivation for engine, rollup and merge). flag admission admits only `none` (or a fence), refusing any other or unknown fact, named; `distinguishing_fact` gains the diverged fact. KNOWABILITY §10's three classes recorded separately everywhere. Observed kills (including the crash class: crash-only and diverged) are never in `candidate_equivalent`, never named "equivalent", and never routed through `flag_equivalents`; proven equivalences (including identical mutants) are never counted as candidates and never a "modulo" condition (ideally not generated: Wesker #53); only unresolved candidates condition a certificate. Each residual gets its own closing action.
- **B-redundant** (entries 22, 24, 91): redundancy and removal decided only over tests with complete evidence (observed reach, typed outcome); unobserved or untyped means unknown contribution, never "redundant"; kills from untyped tests excluded; `removal_safety` consumes the probe trace's reach qualification (anything but `complete` keeps the candidate, named).
- **B-golden** (entries 25, 34, 115): a golden's observation scope (platform-specific) also decided from what the capture call executed, not the target's imports; the ladder consumes the observed "goldens refused" fact, not a read category: no `--input` ask a golden can never answer, the hand-back with the read's remedy instead; `process_state` becomes a remedy kind; environment dependence observed at capture (the reads the call actually executed, at any depth), and refusal decided per captured call, not per function or by a local-body scan.
- **B-exit** (entry 31, founder's ruling): every verb's exit code is derived per CAUSE, by the owner of its remedy (CD §4),
  in one place. No fifth code.
  - `2` the world: an errored fixture, an untyped test, a test writing outside its temp dir or failing on the original,
    a memory cap below legitimate need, an input the search cannot copy, a module that will not import (every gating
    verb).
  - `3` more room or a re-run: the RUN's spent deadline or budget cut (a fact about the measurement). A per-mutant effort
    exceedance is a fact about the MUTANT: crash class, `0` named (B-effort).
  - `1` the suite or the code: a measured gap, or a typed refusal. A refused survivor is a `1` until B-sandbox
    classifies it; a true instrument limit is a typed refusal.
    An unmeasurable `verify-rewrite --budget` payoff is a typed refusal of the budget claim, `1`; its PRESERVED stays clean
    in the record (DETERMINISTIC_SICP §7's two-ledger rule; founder's ruling on entry 136).
  - `0` with the cause named: a clean run; a conditional certificate modulo candidate-equivalents (KNOWABILITY §10); a
    crash-class residue (crash-only, diverged, runaway memory stops); a reporting verb (bare `audit`, `diagnose`) over
    an unimportable module.
  - **`--check-strict`** (founder's ruling 2026-11-14), following the 2026-10-25 rule that strict fails only on a cause the reader can fix:
    - UNFLAGGED candidate-equivalents: refused, `1`, a typed refusal naming each candidate and both remedies (flag it, or
      supply a distinguishing `--input`);
    - FLAGGED ones: pass (a recorded, defeasible claim);
    - the crash class: passes, named (no fix to owe);
    - proven equivalences: pass (no condition).
    Plain `--check` passes the unflagged residue as `0`, the condition named.
  - **Precedence** (one exit for several causes, by validity): `2` (nothing measured is valid) > a WITNESSED gap `1`
    (its evidence survives any cut) > `3` (the measurement is untrustworthy) > an UNWITNESSED gap `1` (it may be the
    cut, not a hole) > `0`.
- **B-faults** (entry 26): the 76 registered clean-default fault-flag reads converted; `FAULT_OPEN` empty.
- **B-reach-score** (entry 27): `tests_run == 0` split: no test exists (scored gap) / barred tests (named, not a gap) / subprocess-only (measured in the child, or could-not-measure).
- **B-universe** (entry 28): every verdict surface and record names its measurement universe (undeclared plugins, interpreter, isolation, caps, budgets); B-cache and B-merge read the same identity.
- **B-receiver** (entry 29): the receiver-skip sites consume `TargetBinding.receiver_params`; no name-based re-derivation.
- **B-consult** (entry 30): named-but-unconsulted tests are traced by the measurement, not handed back.
- **B-crash** (entry 10): a report kept after a post-body pytest crash is ungateable (named, with the exception and its origin) unless the crash is established as outside the measurement.

**Open for the founder's ruling:**
- none (2026-11-14): every question raised by the audit has a founder's ruling.
- The build plan's own asks were ruled by the founder, 2026-11-14: "Yup, these all seem fine to me": the spellings (`design.md` §4), CPU time and the
  instrument (§3), the Knowability II contact points (§10), W1 after this build, and new issues filed as each item
  starts (§11).

**Leads carried (not established; each is grounded first, with its conditional build home in `design.md` §7; a lead
that does not reproduce is recorded here as closed):**
- the fallback's "killable" label with no search (`592de1f`, entry 2);
- `has_line_gap` differing between audit and converge (entry 2);
- the memo-transparency premise (entry 3);
- the dead `"exception"` disjunct at engine.py:4027;
- audit's `--check-strict` exit never reads measurement validity (entry 9);
- the isolated worker's `sys.path` possibly differing from the session's (entry 8);
- an empty-denominator percentage rendering 0% instead of "nothing measured" (`ci.profile_codebase`, the merge; entry 20);
- `ExecutableProperty.confidence`: hand-set by about thirty producers, persisted in `pins.json` (entry 29);
- `count_basis` reading `exact` from an absent approximation flag (entry 35);
- `repr`-pinned values whose repr is hash-order dependent (`frozenset`, objects holding sets of strings) are not stable across processes (entry 38);
- a superset suite reading as pinning LESS than its subset (entry 131): test interference through shared state or order (B-control's territory);
- kills credited to untyped tests in the kill matrix (entry 22).

**Grounding (2026-11-14): the reproduce-first rows (`design.md` §7, `tasks.md` 0.7–0.30).**

**How it was measured.**
- Code: Detective `fc99642`, Wesker `43f76fb`, CPython 3.14.7, macOS arm64.
- Six agents worked only in `/tmp` fixtures and read every log in full.
- The fixtures are recorded here because `/tmp` does not last. Each becomes an acceptance test of its item.
- "Authored state" below means the variant written into a copy of the fixture and run by a fresh `pytest` process. That is KNOWABILITY Def. 2.3's comparison.

**Leads closed (not reproduced):**
- `count_basis` "exact" from absence (entry 35):
  - the flag's one producer (`validity.py:921`) always computes it;
  - audit always runs isolated, so its count reads `exact`.
  - **Side finding (→ S2):** that "exact" count depends on worker history. For a memoizing `get(k)`, the default gives 7 mutants and 14.3%; recycling the worker after every mutant gives 5 mutants and 80%.
- `ExecutableProperty.confidence` (entry 29):
  - 18 producers, zero production readers;
  - it is only persisted (`pins.py:53,147,175`) and reaches no verdict surface;
  - B-confidence is not built. The field is unread, which is Detective #94's guard.
- `has_line_gap` at audit's Writes row (entry 2): unreachable, because both ladders' order makes the two arguments agree.
  - It surfaces instead as the two verbs ROUTING one state differently. With a `getattr(mod, chr(102))` test and an `os.getpid()` line, audit says HAND BACK (an unconsulted test), while converge says WRITE TEST (a fixture). (→ B-consult)

**Reproduced. Each item's acceptance gains the fixture.**

1. **0.7, control in the mutant-left state (entry 56; → B-control, S2).**
   - Fixture: `EVENTS = []`; `def emit(kind): if kind != "": EVENTS.append(kind)`; test `m.emit(""); assert m.EVENTS == []`.
   - Def. 2.3, from authored state, gives 3 kills and 2 survivors. Wesker gives 0 kills, 4 `original_also_fails` and 1 survivor, in-process and isolated.
   - Mechanism:
     - `_prepare_base_globals` shallow-copies the globals (Wesker `engine.py:7361-7370`), so a mutant writes into the module's own list;
     - the control rebinds only the function name (`engine.py:8196-8259`);
     - the isolated control runs in the same worker (`_isolated_worker.py:814-837, 1001-1006`);
     - a fresh-process control exists (`_control_in_fresh_process`, `:955-974`) but is used only on the robust retry.
2. **0.8, `shared_state` routed to the user (entry 52; → B-control).**
   - Fixture (1da374b's `_LEAK_FILES`): `_limit = [3]`; `def f(x): _limit[0] = min(_limit[0], 3); return x if x <= _limit[0] else _limit[0]`; tests `f(3) == 3`, `f(1) == 1`.
   - The page tells the user to "restore the state the test shares". No test shares state under the authored program: only mutants write `_limit`.
   - The four "no verdict" mutants are 1 kill and 3 survivors from authored state.
   - **Two fabrications** from the same mechanism:
     - a survivor (`VALUE_4ef0fbb8`) is listed "detected by crash", because a prior mutant had emptied `_limit`;
     - converge SUGGESTED `assert f(3) == 0`, which fails on the authored original (`f(3) == 3`).
3. **0.9, write-refusal attribution (entry 69; → B-write).**
   - Fixture: 7c3d0d2's live-session shape. `save(path, text)` stages `f'{path}.tmp-{pid}'` and `os.replace`s it; the test writes under `tmp_path`.
   - The SWAP mutant writes `{"a": 1}.tmp-<pid>` into the project root.
   - Every surface prints "keep the test's writes inside its temporary directory". An audit hook on the original shows the test's writes all land under basetemp, so the cause is false.
   - The original-control run is unarmed (`engine.py:7849-7850`), so the original's writes are never observed.
   - Converge exits 3 and strict audit exits 2.
4. **0.10, memory rollup (entry 44; → B-memory, S2).**
   - With a shim that sets the cap correctly, the cap held and cut `ARITHMETIC_6991af88`, and the same output printed "Memory: NOT bounded. This run is not --isolated …".
   - The engine hardcodes `_memory_standing = "n/a"` in-process (`engine.py:10586, 11809`). The rollup returns early when not isolated (`ci.py:2058-2059`).
   - `--mem-limit-mb` never reaches the in-process window: `address_cap_mb` is passed by no caller (`engine.py:7540`).
   - **Platform fact.** macOS enforces `RLIMIT_AS` set above the process's virtual size. Wesker never sets it, for two reasons:
     - `_mapped_bytes` reads `/proc` and returns 0 (`memory_guard.py:406`);
     - the isolated mode's absolute 512 MB is below the virtual size, so the OS refuses it.
   - The memory_cut warning also names "the isolated worker's cap (`--mem-limit-mb`)" on a run that had neither.
   - In-process equivalence-probe windows are uncapped (`engine.py:10994`).
5. **0.11, instrument charged to the mutant (entry 11; → B-memory, B-instrument, S2).**
   - The MemoryError watch turns on RAISE events for the whole process and checks only `isinstance(exc, MemoryError)` (`_isolated_worker.py:395-402`).
   - A target's explicit `raise MemoryError` (caught, nothing allocated) moved 10 of 16 mutants to `memory_cut`, two of them natively surviving.
   - The instrument starts its `JoinedWorker` thread inside the capped window (`engine.py:8741, 8753`). Under an 8 MB budget the CLI died with exit 1 and an unnamed `RuntimeError: can't start new thread`.
6. **0.12, CPU time and the instrument (G-effort; → S1).**
   - Process CPU includes other threads, but their share is about 3%.
   - The dominant instrument cost is the step counter's callback on the test's own thread: about 90% of that thread's CPU when armed (`monitoring.py:1172`). Per-thread exclusion cannot remove it; the relative bound cancels it, since both arms pay per step.
   - macOS exposes only the current thread's CPU through `time` (`thread_time`). The worker can read its own; another thread's needs `ctypes` into `thread_info`.
7. **0.13, removal ignores reach qualification (entry 91; → B-redundant).**
   - A test that runs the target only in a subprocess (`incomplete_subprocess`) was listed redundant, and `audit --remove` DELETED it.
   - A thread-started test was listed redundant and then kept, with a false reason ("re-run by itself it did not pass"; it passed).
   - A test using a pre-built thread pool was not counted at all.
   - `removal_safety` has no reach-qualification input (`audit.py:1384-1419`), and the probe catches only a thread alive after the run (`audit.py:1559-1568`).
8. **0.14, Wesker's rate and the empty denominator (entry 108; → B-classes).**
   - Fixture: `def flag(x): return 1 if x == 12345 else 0`; test `flag(0) == 0`.
   - The rate read 100% while the true figure is 6/11. All five excluded "equivalents" were probe-only (warrant `""`), counted exactly like bytecode proofs (`engine.py:11413-11435, 11770`), and all five differ from the original at 12345.
   - The empty denominator reads 100 in the engine (`engine.py:903-907`) and 0 in the rollup (`ci.py:2740`) and merge (`shards.py:434`), with a third derivation per file (`ci.py:2700-2705`).
9. **0.15, `not_proven` read as installed (entry 6; → B-install, B-robust).**
   - Fixture: `@wrap` with `functools.wraps`; the test calls `nemod.decorated(2)`.
   - In-process: `Kill rate: 0% (0/0)`, 10 `not_entered (decorator_wrapper)`, UNGATEABLE. Isolated: COMPLETE, 11/13.
   - The hook retry runs only in `_evaluate_isolated` (`engine.py:9452-9466`).
   - The in-process page's advice ("call it through its module attribute") is false: the test does, and the attribute is the wrapper.
10. **0.16, the classification fallback (entry 2, 592de1f; → B-classes, B-exit).**
    - With classification forced to raise, three candidate-equivalents became killable gaps (`killable_gaps` 8, `candidate_equivalent` 0).
    - Nothing says classification failed: `classified` is not passed to `SuiteAudit` (`audit.py:1069, 1164`).
11. **0.18, audit's strict gate ignores validity (entry 9; → B-exit).**
    - A test file failing to collect (`collection_incomplete`) gives `audit --check-strict` exit 0 ("clean") and converge exit 3.
    - The gate reads only `spec_gap` and `meas_incomplete` (`cli.py:11235-11253`). Every run-level cut outside `PER_MUTANT_REASONS` bypasses it.
12. **0.19, the `"exception"` disjunct (entry 2; → B-pairing).**
    - It is dead: every `killed_by="exception"` result is `killed=True` and goes only to `killed_records`, and `value_survivor_records` drops it (`engine.py:856`).
    - `cli.py:12053` re-spells `("crash", "exception")` beside `SUITE_DETECTION_KILLS`.
13. **0.20, memo transparency (entry 3; → S1, S2).**
    - Fixture: `@lru_cache def started(): return time.time()`; test_b `assert time.time() - started() > 0`.
    - With test_b alone, plain pytest FAILS. Detective records it `passed`, admissible, line 7 credited, and its kill counted.
    - The cold trace run's failure is discarded (`line_coverage.py:558-570`). The outcome pass (`engine.py:4726-4769`) inherits the warm cache.
    - The ledger lead said "non-first test"; it holds for the first test too.
14. **0.21, the worker's import identity (entry 8; → B-identity).**
    - Fixture: src layout with `pythonpath = ["src"]`, an empty root `conftest.py`, and a lazy `from pkg.lazy import g` inside the test.
    - The worker built the mutant in `src.pkg.lazy`, a module no test imports, while `sys.modules` held `pkg.lazy` and `src.pkg.lazy` for one file (`_isolated_worker.py:75-107, 150-165`).
    - The result is UNGATEABLE in both modes, with a false cause ("call the function through its module attribute").
15. **0.22, a superset pinning less (entry 131): the lead as stated could not be measured**, because the original inputs were never recorded. What was measured:
    - in one process, a STATE mutant's kill kind flips from `crash` to `assertion` between two profiles of the same suite;
    - the widen's early stop prunes a mutant on its first kill of any kind (`engine.py:10258, 10384`), so a value killer arriving in a later batch never runs. The code's own comment (`engine.py:10229`) says it "never" changes a verdict;
    - widened tests are spliced into the session holder across profiles (`engine.py:10263`; `SessionBaseline.expand` `:4362-4380`).
    - (→ B-classes: a run kill never ends the value search; S2: each profile starts from the authored session.)
16. **0.23, hash-order pins (entry 38; → B-golden).**
    - A plain frozenset is pinned sorted, so that part did not reproduce.
    - Reproduced: `suggested_assertion` prints a hash-ordered `repr` (`cli.py:6209-6224`). It fails under PYTHONHASHSEED 1–5.
    - Reproduced: an object holding a frozenset gets a written `repr` pin (`characterization.py:851-863, 1044`). Under a fixed seed it certified COMPLETE, and it fails under other seeds.
    - The failures are blamed on "mutants left state behind" and "could NOT collect" (`certify.py:209-218`). The page also said "wrote 0 test(s)" for 2.
17. **0.24, untyped tests credited with kills (entry 22; → B-redundant).**
    - On the library route, 8 of 15 mutants are killed only by an untyped test. `mutant_complete` and the redundancy decision rest on them (`audit.py:1134-1150`).
    - The line only it runs reads "run only where it cannot count", a false cause: `missing_line_standing` has no untyped branch.
18. **0.27, a bounded stop with a witness beyond it (2026-11-14 review; → B-diverged, B-effort, B-universe).**
    - Fixture: an LCG loop. The original makes 1,000 iterations; two mutants need 64,000 and 4,096,000; the cap is 42,000.
    - Converge exits 3 UNGATEABLE (`repair_measurement`), while `audit --check-strict` exits 0 on the same state.
    - **No lever raises the bound.** The only knob, `WESKER_STEP_CALIBRATION_LOG`, removes it. With it removed, isolated runs value-kill both (COMPLETE, 17/18).
    - That unbounded run certified under the enforced policy's id (`9.a5aeead0de4f`).
    - Readers that disagree:
      - `"converged": true` beside UNGATEABLE;
      - `step_budget_divergent` `[]` while two diverged;
      - "every-killable-killed=False" beside "✓ every killable mutant killed";
      - no output names the diverged mutants' diffs or bound.
19. **0.28, an import-time environment capture and the cache (2026-11-14 review; → B-cache, B-golden).**
    - Fixture: `RATE = os.environ.get("GROUND_RATE", "1")`; `def f(x): return x * int(RATE)`.
    - With the variable changed, the warm cache served the stale 100% verdict and PROPOSED removing the hand-written test. Cold, it read 67% and 0 pinned.
    - The first run wrote `assert result == 1` as "golden capture (pure + deterministic)".
    - The cache key (`verdict_cache.py:265-328`) holds no environment, import-time state or callee source.
20. **0.29, the observation boundary (2026-11-14 review; → S1, B-golden).**
    - The audit hook fires for `open` only: nothing for `time.time`, `os.environ.get`, `os.getpid`, `random` or `os.urandom`.
    - `sys.monitoring` CALL delivers `time.time` itself. `os.environ` reads arrive as Python code (`Mapping.get`, `_Environ.__getitem__`). `datetime.now`'s clock read is internal to C.
    - Detective's environment detection is static (`purity.py:362-379, 441-496`). Its only runtime observation, the capture's `_RecordingEnviron` proxy, misses `from os import environ`, and wrote a "pure + deterministic" golden of an environment value.
21. **0.30, restoring a binding in place (2026-11-14 review; → S2, B-control).**
    - Fixture: `STORE = []`; `add` appends non-None; a session fixture and `helper.py` alias `STORE`.
    - Current code restores only the function's name (`engine.py:6683-6707, 8135-8142`).
    - Restoring `m.STORE` in place still leaves the aliases with the mutant's object: same result, 3 no-verdict.
    - Restoring before the first evaluation turns the 2 authored kills into survivors.
    - Only a fresh process gives the authored state.
22. **0.2, the order-dependent test, diagnosed by the sixth agent.**
    - The test stubbed `Detective.engine.profile`, but `flag` has measured through `audit.audit_profile` since #127, and that calls the `profile` `audit.py` bound at import (`audit.py:38`). It is a stale test seam, fixed by stubbing `Detective.audit.profile`.
    - **Product note (→ B-exit):** with an unknown mutant id AND an unreadable store, `flag` exits 1 without reading the store. By the precedence ruling, the world's `2` outranks it.

---

## 1. `audit.refused_floor_standing` → `floor | partial | none` (and `audit.gating_unclassified`)

**Introduced:** `e3be6c5` 2026-11-13, "fix(#143): a function whose only open survivors are refused and
crash-detected reads COMPLETE modulo them, named".

**The state:** "NAMED FLOOR" — every unclassified survivor is a mutant whose equivalence search was REFUSED
(a write or process effect) and which the suite detects by CRASH.

**Where it reaches (traced, not taken from the commit message):**
- `converge.py:2937–2943` — `functionally_complete` is made TRUE when the floor covers the unclassified
  residual. `functionally_complete` is the proof metric (ARCHITECTURE §0) and the proof gate `decompose
  --apply` uses to rewrite source.
- `audit.py:1108–1120` — `mutant_complete` likewise.
- `audit.py:1204`, `converge.py:3206` — the floor is ADDED INTO `candidate_equivalent` for `function_basis`,
  so the basis reads `complete`.
- `cli.py:2324–2340` — FINAL banner: `✓ COMPLETE (operator universe · modulo N refused crash-detected …)`.
- `cli.py:7244–7324` — headline codes `complete_modulo_refused`, `complete_modulo_refused_and_equivalent`.
- `audit.gating_unclassified` — `audit --check-strict` exits 0 instead of 2 (an exit code is an epistemic
  sign, COMMUNICATING_DETERMINISM §4).
- `certificates.py:174` — the certificate ledger records `floor`; `--json` `refused_floor`
  (`cli.py:4861`); the decision record; the DONE block (`cli.py:5325`).

**Warrant claimed:** KNOWABILITY §10, "a certificate conditional on what it names".

**What §10 says:** "the honest operational result records observed kills, proven equivalences, and
unresolved candidate-equivalents separately. A certificate modulo those candidates is conditional on their
equivalence; it is weaker than the unconditional score." The conditional certificate is modulo UNRESOLVED
CANDIDATE-EQUIVALENTS — survivors where an unsuccessful search left equivalence open — and its condition is
their EQUIVALENCE.

**Finding: no warrant.**
1. A refused survivor is not a candidate-equivalent: no search ran. It is "could not measure", which
   COMMUNICATING_DETERMINISM §3.1 (last row) forbids from sharing a sign with "measured no gap".
2. A crash-detected survivor is observed to behave differently on the suite, so the §10 condition — its
   equivalence — is falsified by the measurement itself. A certificate "conditional on their equivalence" is
   conditional on something already known false.
3. The commit's load-bearing claim, "no input could add anything", is unestablished: the search that would
   establish it is exactly what was refused.
4. The state is wired into the proof metric (`functionally_complete` / `mutant_complete`) and counted as
   `candidate_equivalent`, so it is not a named caveat on the surface — it changes what the instrument
   certifies and what `decompose --apply` may rewrite.

**Before it (for reference, not a ruling):** such a function read `Incomplete`, `--check-strict` exit 2
("N survivor(s) the equivalence search could not classify"), with the `write_refused_detected` hand-back.

**Founder's ruling (2026-11-13):** remove it; reopen #143 with the bad fix and a more correct approach.
Sandbox (contained speculative run): yes, build it. Strict-gate coverage of these survivors: open, founder's.

**Done:** reverted on `main` as `9edb5b4` (straight revert of `e3be6c5`, 28 files). Gate, 3.14: baseline
`f038f9a` 5446 passed / 1 failed → `9edb5b4` 5427 passed / 1 failed (the 19 = the removed intent file; the
one failure is the pre-existing order-dependent `test_flag_over_an_unreadable_store_exits_2`). #143 reopened,
body replaced (`issue-143-body.md`), evidence comment posted. Not pushed.

**Records (2026-11-14):** `complete-paired-repair/tasks.md` 14.3a row C3 and `docs/REPAIR_WORKFLOW_2026-10-26.md` row C3
are marked REFUTED. The unlanded handoff patches and the sole-detector WIP diff are built on the floor and are
superseded (`design.md` §1).

---

## 2. `cli.real_gaps_text`, `cli.environment_route`, `cli.audit_writes_text` (+ `SuiteAudit.killable_crash_detected`, `SuiteAudit.environment_gated`)

**Introduced:** `4165577` 2026-11-13, "fix(#101): the audit page's `real gaps` row and its `Writes` row say what is
true (also #142)".

**The states:**
- `real_gaps_text(gaps, crash_detected)` splits the killable gaps: "no test kills" / "a test kills only by a crash:
  no test pins the value" / both with counts. The count is `killable_crash_detected` = `report.killable` with
  `suite_detected`.
- `environment_route(env_gate, has_line_gap, has_killable)` → `declare_clock | declare_env | environment_fixture |
  ""`. The diff shows it is the inline condition removed from `converge_next_action`, verbatim.
- `audit_writes_text(route)` → four sentences for audit's `· Writes` row.

**Where it reaches (traced):**
- `real_gaps_text` → `_format_audit`'s `✗ real gaps` row (cli.py:7360). Its only consumer.
- `environment_route` → `converge_next_action` (cli.py:3727; converge's ladder, behaviour unchanged) and
  `_audit_action`'s close_the_gap `· Writes` row (cli.py:7972–7978).
- `audit_writes_text` → that `· Writes` row only.
- Both new fields → `audit --json` via `asdict(report)` (cli.py:11201). Neither feeds `--check`, `--check-strict`,
  `mutant_complete`, `function_basis` or a certificate.

**Warrant claimed:** none from theory. The docstrings cite issue numbers and fields only.

**What the theory says:** NEGATIVE_SPECIFICATION Def. 1.4: a value kill (an assertion distinguishes the returned
value), a run kill (crash or timeout: "pins only that the mutant executed differently, not what it computes"), a
survivor. Value-completeness needs every killable mutant value-killed; run kills bank nothing.

**Finding:**
1. **`real_gaps_text`, classification ran: warranted.** Its clauses are Def. 1.4's survivor and run kill, restricted
   to killable mutants (a value witness exists). The computation reaches it from the measurement:
   - `suite_detected` is `killed_by in ("crash", "exception")` on a value-survivor record (engine.py:4027).
   - Wesker keeps a crash kill only after the covering tests are exhausted with no assertion kill ("a mutant that
     ANY test kills by assertion is recorded value-killed, never a crash-survivor"). So "only by a crash" and "no
     test pins the value" hold over the tests that ran.
   - A timeout is disposition `undetermined`: unscored, never in `killed_records`. So "no test kills" is not false
     of a timeout.
   - No metric moves.
2. **`real_gaps_text`, classification fallback: defect (read, not executed).** When `classify_survivors` raises
   (audit.py:1073 `except Exception`):
   - `killable_gaps` is every `value_survivor_record`, crash-kill records (`killed_by="crash"`) included;
   - `killable_crash_detected` keeps its default 0, because it is set only inside the `try` (audit.py:1037).

   The row then prints "N killable mutant(s) no test kills":
   - (a) For a crash record, this is false by the record's own `killed_by`. "Classification did not run" renders
     identically to "measured 0 crash-detected", which COMMUNICATING_DETERMINISM §9 invariant 5 forbids. This is
     #101's own defect, surviving on this path.
   - (b) "Killable" is not established, because no witness search ran. This predates #101: the fallback is from
     `592de1f`, 2026-07-14.

   Unverified: whether the page elsewhere says the classification failed.
3. **`environment_route`: no new state.** A verbatim lift. The codes it routes (`clock`, `env`, `clock_env`,
   `fixture`, `process_state`, from `environment_gate_kind`) come from `83bb5fc` (2026-11-11), `623dff5` and
   `a96729c` (2026-11-12). Each gets its own entry.
4. **`audit_writes_text`: not an epistemic state.** It is a prose prediction of what converge does. The prediction
   is computed from different arguments than converge's own:

   | | audit's `· Writes` row | converge |
   |---|---|---|
   | `has_killable` | `bool(a.killable_gaps)` | `_converge_blocked` = `not functionally_complete` (killable OR unclassified OR …) |
   | `has_line_gap` | excludes `unconsulted` / `reach_unobserved` lines | all `missing_lines` |
   | clock/env supplied | `False, False` | from the universe |

   The `False, False` is correct for audit: audit takes no `--clock` or `--env`, so the converge it names carries
   neither.

   **Measured** with the pure decisions (`PYTHONPATH=$PP .venv/bin/python`):
   - `environment_route('fixture', True, False)` → `environment_fixture` → "…converge names the fixture a test must
     build and hands back."
   - `converge_next_action(<incomplete|measured|complete>, '', True, True, env_gate='fixture')` → `close_the_gap`.

   In that branch converge prints the `⚠ environment-gated` caveat, then the `--input` ask (cli.py:5290). So for a
   fixture read, an observed line gap, no killable gap and an unclassified survivor open:
   - the audit row says converge hands back;
   - converge does not hand back: it asks for inputs.

   This is AGENTS.md failure mode 2 (a layer re-derives a narrower proxy instead of consuming the signal). The
   commit's "both verbs ask one question" is false at the argument level.

   Unverified:
   - an end-to-end run reaching that state;
   - the `has_line_gap` mismatch, which is probably unreachable inside close_the_gap (gaps = 0 and lines = 0 would
     not route there). Not established.

**Leads for later entries (not ruled here):**
- `a96729c` (`process_state`): the claim "its goldens are all refused (the value describes the interpreter that ran
  it)".
- `83bb5fc`: the claim "an uncovered clock or env read makes every golden inadmissible".
- `592de1f`: the fallback that labels every value survivor "killable" with no search.
- engine.py:4027: the `"exception"` disjunct is dead, because Wesker's `value_survivor_records` excludes exception
  kills (Wesker engine.py:856 counts them as value kills). It predates this commit.

**Founder's ruling (2026-11-13):** fix both, as described:
(1) on the fallback path the crash count comes from each survivor record's own `killed_by`;
(2) audit's route call takes converge's own "anything still open" fact in place of the killable count, after
confirming audit's completeness flag and converge's agree on the same report (if they do not, back to the founder).

**Done (entry 2):** `a3eb46c` on Detective `main`, pushed 2026-11-13.
- `engine.SUITE_DETECTION_KILLS`: the one spelling of crash detection, read by `classify_survivors` and by
  audit's fallback. The fallback's `killable_crash_detected` now counts the records' own `killed_by`.
- `cli.open_residual`: converge's `has_killable`, with `_converge_blocked` reduced to object handling.
  Audit's `· Writes` row passes it `mutant_complete`, `step_budget_divergent`, and killable/unclassified/
  fenced. The completeness flags were checked first: the same four survivor fields of the same report, both
  conjoined with `admits_certificate`, and the same fallback (`value_survived == 0` / `final == 0`).
  Converge's extra conjuncts (a failing floor, its own isolated verification) cannot hold inside audit's
  `close_the_gap`.
- Intent tests: `tests/test_real_gaps_fallback_and_writes_route_intent.py`, 14 passed. Fix 1 disarmed: 2 fail.
  Fix 2 disarmed: 1 fails.
- Suite 3.14: 5439 passed / 1 failed (the order-dependent `test_flag_over_an_unreadable_store_exits_2`, which
  passes alone). Ruff 0.16.7 check and format are clean on `Detective/` and `tests/`.

**Still open from entry 2:**
- the fallback's "killable" label (`592de1f`);
- the `has_line_gap` mismatch;
- no end-to-end run reaching defect 2's state.

---

**Ordering correction (2026-11-13):** the inventory recorded each decision's day only (`--date=short`), so
"newest first" was not true within 2026-11-13. Entries 1 (`e3be6c5`) and 2 (`4165577`) were taken out of order,
and newer commits were skipped. `inventory_decisions.py` now records the full author timestamp (`%aI`). From
here, entries follow that order. The commits newer than `4165577` that are not yet audited are `cdb9434`,
`61bbcc4`, `6d8e13e`, `4df4ccb`, `0346890` and `173736a`.

## 3. `Wesker line_coverage.memo_reset_standing` → `reset | foreign | not_a_cache`

**Introduced:** Wesker `cdb9434` 2026-11-13T03:58:56Z, "fix(#18): a decorator-wrapped target is scoped, built
and named like any other (cache, wraps, alias)".

**The state:** whether a memoizing wrapper (`cache_clear` + `cache_info`) is emptied before a traced test:
- `reset`: the code is in a traced file;
- `foreign`: the code is elsewhere;
- `not_a_cache`: the wrapper lacks the pair.

**Where it reaches (traced):**
- `_memo_standing_of` → `_reset_target_memos` (`== "reset"` → `cache_clear()`), called once in `_trace_one_multi`
  before each traced test.
- Nothing prints, emits or gates on the codes: no page, `--json`, exit code or certificate.

**Warrant claimed:** none from theory (#18 only).

**Finding: no epistemic state reaches any surface.** It is an internal control decision about the instrument's
own intervention. Nothing to remove.

**Lead (not established; the founder's call whether it matters):**
- The intervention rests on a premise stated as fact in `_reset_target_memos`: "a cache is semantically
  transparent, so a test sees the same values from a cold one". That is true of a memo over a pure body, and
  not established for one over an impure body (a cached clock, file or counter read).
- The traced pass ignores the test's outcome (`line_coverage.py:560–570`). Admissibility comes from the separate
  baseline pass, which runs in suite order. So a non-first test is judged green on a warm-memo execution, then
  credited with the lines of a cold-memo execution whose outcome was never observed.
- Before `cdb9434` the mismatch ran the other way (warm trace, nothing credited); this is the defect the commit
  fixed.

**Founder's ruling:** none needed (no surface state). The lead is recorded.

---

## 4. `verdict_cache.key_question`, `canonical_test_identity`, `fixture_origin_scope` → `project | installed`

**Introduced:** Detective `61bbcc4` 2026-11-13T03:54:35Z, "fix(#100): sibling verdict-cache rows coexist, and a
test a converge wrote fingerprints the same next session".

**The states:**
- `key_question`: the named parameters a cache row answers (max, pass, budgets, shaped, sign, regime).
- `canonical_test_identity`: a test's real file plus its member path, the same whichever route collected it.
- `fixture_origin_scope`: whether a fixture-definition file is `installed` (stdlib or site-packages: dropped from
  the test's fingerprint) or `project` (kept).

**Where it reaches (traced):** all three feed the verdict-cache key and its eviction only. No code is printed,
emitted or gated on. But the key decides when a STORED measurement is served as this run's, so the key is
epistemically load-bearing even though its codes are internal.

**Warrant:** DETERMINISTIC_SICP §14 (process finding, ~line 549): "do not tool around the cache keys, whose
completeness is a soundness property."

**Finding (measured): the key is incomplete, and `61bbcc4` made the converge re-run hit it.**
- The key's source component is `ast.dump(node)`, the target function's own syntax tree. It has been since the
  cache's introduction (`592de1f`, 2026-07-14). Code the function calls is not in the key.
- Probe (`/tmp/vcprobe`): `g(x): return x + 1`; `f(x): return g(x) * 2`; one hand-written test,
  `assert f(1) > 0`.
  - Run 1: `converge` writes one test → `✓ COMPLETE · 5/5 killed`.
  - Then only `g` is edited (`return x - 100`). `f` and every test are byte-identical, and both tests now fail.
  - **Warm cache, `converge`:** no mutant progress lines (nothing was measured). The header reads
    `5 behaviours · 5 pinned`. The full report reads "final score 100% (5/5 killed)", "5/5 = 100% … value-pinned",
    "✓ line-complete", and "PROPOSED removals … tests/test_m.py::test_f [hand-written]".
  - **Cache moved aside, same state:** `0 pinned`, 0/5, a line gap on line 6, no removal proposal.
  - Both runs got the FINAL line right (`⚠ FAILING NOW … certificate withheld`): the failing-test detection is
    fresh, and converge's isolated re-verification never runs from cache.
- **Attribution (measured):** the same scenario with only `verdict_cache.py` swapped to `61bbcc4^`, in a disposable
  copy under `/tmp/dprev`: run 2 MISSED and measured fresh (`0 pinned`). Before `61bbcc4` a written test
  fingerprinted differently in the next session, so the re-run never hit its own row. `61bbcc4` fixed that, as
  intended, and the converge → edit → converge loop now serves a measurement of other code as this run's, with no
  replay mark (the only replay sentence is in the trace-CUT row).
- In CD §3.1's terms: "measured on the current code" and "replayed a measurement of different code" share every
  sign on the page. The most consequential of those signs is a proposal to delete a hand-written test.
- `diagnose` and `audit` were not affected in the probe: their requests do not match converge's rows, and audit
  wrote none.

**Finding (read, not executed): `fixture_origin_scope` drops more than the regime digest covers.**
- Fixture origins are DEFINITION files (`pytest_runner.py:598–608`, `fd.func.__code__.co_filename`).
- The regime digest binds pytest's REGISTERED plugins (`session_manifest.py:298–345`: distribution version, or
  path plus content digest).
- A fixture defined in an installed module that is not a registered plugin is now in neither: for example, one
  imported into a conftest (`from somelib.testing import fx`). An upgrade of that package leaves the key unchanged.

**Lead (not established):** `canonical_test_identity` takes the member path after the first `::` of a live id, and
the whole bare name of a re-collected one. Whether a class method's bare name carries its class (`TestC::test_m`
vs `test_m`) was not checked.

**Classification (founder, 2026-11-13): not built to the thesis.** The cache memoizes a measurement, so a hit is a
claim that the stored verdict is what measuring now would produce. That claim is sound only if the key holds every
input of the measurement. Both defects come from DECLARING dependencies instead of OBSERVING them:
- the function's own syntax tree is not its whole input;
- the plugin list does not cover every installed fixture file.

`61bbcc4`'s own change (a re-run hits its own row) is correct, and is kept. No stopgap.

**Build item (B-cache):** validate a hit against the measurement's OBSERVED footprint.
- Record the set of code the measurement actually executed: the function, its callees, the routed tests and their
  fixtures, and the installed code they run through. Today the trace records reach only for the target's files,
  so recording the full executed set is part of the build.
- Store that set with the row: content digests for project code, distribution versions for installed code.
- A hit is valid only if the set still hashes the same.

The check is scoped to one function (the one-function law), costs no re-measurement (laziness), and is complete by
construction. This subsumes the installed-fixture gap and the `canonical_test_identity` lead.

---

## 5. Wesker `robust_hook_standing`, `robust_retry_standing`, `robust_adoption_standing`

**Introduced:** Wesker `6d8e13e` 2026-11-13T02:58:29Z, "fix(#18): robust mode - the isolated worker installs a
decorator-captured mutant at import, with an entry acknowledgement".

**What it is for.** A kill or a survival measures the suite only if a test ran the mutant: entry is what makes a
verdict scored. A decorator, alias, constant or registry that captured the original at import keeps calling it, so
the plain install (which rebinds names afterwards) measures nothing, and the verdict honestly reads `not_entered` /
`not_installed`. Robust mode makes the measurement possible:
- a fresh worker's import hook compiles the target module with the definition replaced by the mutant's
  (decorators kept, no line moved), so every capture takes the mutant;
- an innermost probe acknowledges entry;
- the hooked result is adopted only on POSITIVE entry (`robust_adoption_standing`), otherwise the plain verdict
  stands.

Results land in the existing dispositions. No new state. This is the same principle as B-sandbox: make the
measurement possible, do not add a state for not having made it.

**The decisions:**
- `robust_hook_standing` is `install` or `too_late` (the target was already imported, so no hook can precede it).
- `robust_retry_standing` is `reevaluate_with_hook` for `not_entered`/`not_installed` with cause
  `decorator_wrapper`, `captured_at_import` or `pre_bound_reference` (wider now than the commit message says), and
  `keep` otherwise.
- `robust_adoption_standing` is `adopt` only on construction + positive entry + no timeout + no memory cut, and
  `keep_first` otherwise.

**Classification: correct, and not built fully.**
- **Correct:** the adoption gate. A hooked verdict is scored only on positive entry, and a failed second look never
  overwrites the first. The original's control runs in a separate fresh interpreter, because the hooked process
  holds the mutant.
- **Not built fully:** the retry gate excludes `holder_not_found` and `no_reach_data`, on the stated reason that
  they "have a repair it does not perform". That does not hold.
  - The hook does not need the holder: it replaces the definition at import, so ANY reference into the module
    gets the mutant, wherever the scan failed to look.
  - Adoption already requires positive entry, so a second look on these causes cannot produce a false verdict; it
    costs a fresh worker.
  - Only `not_reached` (nothing calls the function) is outside what the hook repairs.

  The result today: mutants that could be measured stay unscored.

**Lead (not established):** in the hooked process the identity probe is skipped and the sensitive set comes back
empty (`_isolated_worker.py:1013–1015`). This is conservative for kills: control-same failures stay non-kills. Not
checked: whether any consumer reads "none marked identity-sensitive" as "measured none".

**Build item (B-robust):** the second look applies to every `not_entered`/`not_installed` cause except
`not_reached`.

---

## 6. Wesker `install_standing` → `unobserved | installed | not_installed | not_proven`; `bare_binding_standing` → `module_reserved | bindable`

**Introduced:** Wesker `4df4ccb` 2026-11-13T02:45:57Z, "fix(#50): a refused metaclass-owned binding reads
not_installed in both modes, and no test that never touches it is credited with it".

**What it is for.** Installation is a precondition of measurement: a verdict is scored only if the mutant was
INSTALLED where a test reaches it, and then ENTERED. The unscored signs tell the reader which precondition failed:
- `not_installed`: the install could not place it;
- `not_entered`: it was placed, and no test ran it.

Each must be a positive observation.

**`install_standing`: incorrect as rendered.**
- The decision defines installation itself: "an install site is a module/owner rebinding, a rebinding in a test's
  namespace, or the mutant passed to a test as its argument".
- `not_proven` ("nothing took it, nothing refused") is produced because the accessor counts the third site only when
  a binding was refused (`engine.py:7727–7735`: `injected` is 0, unmeasured, in every other branch).
- The consumer then collapses `not_proven` (and `unobserved`) into installed (`!= "not_installed"`), so it renders
  as `not_entered`: "installed, but the test never called it".
- For the decorator-wrapper shape the commit names, the install skips the wrapper and no site holds the mutant: by
  the decision's own definition, it was not installed. The isolated worker reads the same facts as `not_installed`
  (`installed = patched or module_saved`). So one state renders with two signs, by mode.
- The commit's reason, "a missing site is not evidence of non-installation", confuses WHY it was not installed
  (refused, or no site) with WHETHER it was. It was kept so that the `not_entered (decorator_wrapper)` reading (and
  its test) survived.

**`bare_binding_standing`: correct, and partial.** It stops the install rebinding a test module's own `__name__`
and the other names every module carries. But the hazard is wider than those names.
- The bare-name strategies (closure cell, test globals, test module; `_patch_mutant_into_test_ex`) bind WHATEVER
  object holds the target's simple name, without checking it is the original.
- For a method whose owner is not in the test's namespace, a same-named global of the test module (a `get`
  imported from elsewhere) is replaced. Its tests then crash, and are credited as kills: the hazard the commit
  describes, in general form.
- The reserved-name list guards one instance of "binding by name rather than by identity".

**Leads (not established), from the commit's own "not closed":**
- an unscored record still carries `killed_by: crash`;
- `effective_kill_pct: 100` with nothing scored: absence rendered as complete (COMMUNICATING_DETERMINISM §9,
  invariant 5), if it reaches a surface.

**Build items:**
- **B-install:**
  - measure all three install sites always;
  - installed iff a site took the mutant, otherwise `not_installed`, carrying the holder-derived cause
    (`decorator_wrapper`, …);
  - one reading in both modes;
  - `not_proven` removed (it was never a distinct state: one site was left unmeasured).
- **B-bind:** a bare-name site is an install site only if it holds the original (identity, or its `__wrapped__`
  chain). This subsumes the reserved-name list.

---

## 7. Detective `engine.engine_ownership` → `engine_owned | ordinary | unresolved`

**Introduced:** Detective `0346890` 2026-11-13T02:20:38Z, "fix: a target that is part of the measuring engine is
measured isolated, and the page says so".

**What it is for.** A measurement must not perturb the instrument making it. Wesker installs a mutant by patching the
live module. If the measuring process itself runs the target's module, the mutant executes inside the measurement,
and the verdict describes a perturbed instrument. Isolation (the mutant in another process) is the remedy, decided at
`profile()`, the one choke point every verb reaches.

**Where it reaches:** `profile()` forces `isolated` for `engine_owned`. The code rides `ProfilingResult`, `ScopeMap`,
`ConvergeResult` (`--json`, the decision record) and `SuiteAudit`. The pages print an `isolated` row for
`engine_owned` only. `unresolved` cannot arise through `target_engine_ownership`: the paths are realpath'd, and
Detective's own directory is always listed.

**Classification: correct in principle, not built to the thesis in its criterion.**
1. **Declared, not observed (the entry-4 pattern).** "Code the measurement runs" is approximated by "under the
   Detective or Wesker package directory". Everything else is asserted `ordinary` ("the in-process measurement is as
   sound as ever"), including pytest, pluggy, the standard library, the engine's own runtime dependencies, and any
   plugin or hook the session runs. The burden of proof is inverted: in-process is sound only where it is
   established that the instrument does not run the target. The default asserts soundness for everything not in the
   list.
2. **Isolation is not separation for the worker's own code.** The isolated worker is Wesker code: it imports and
   runs Wesker modules in the same process as the mutant. For a Wesker target the worker's copy of that module IS
   the mutated one. Isolation separates the mutant from the parent process, not from the worker's harness. Whether
   any specific target is called by the worker was not measured; the shared module identity holds by construction.
   The separation the thesis needs is a DISTINCT MODULE IDENTITY between instrument and target: the principle
   AGENTS.md already applies to whole-package self-analysis (the renamed `DetectiveUUT/` copy, "because
   `sys.modules` is keyed by dotted name").

**Build item (B-instrument):** the target never shares module identity with the code measuring it.
- In-process only when the target's module is observed NOT to be loaded by the instrument (engine, pytest, plugins,
  session hooks).
- Otherwise, measure where the instrument's copy is distinct from the target's: a worker that does not import the
  target's module as its own code, or the renamed-copy route for the engine's own code.

---

## 8. Wesker `_isolated_worker.standalone_load_standing` → `real_name | standalone | unconstructible`

**Introduced:** Wesker `173736a` 2026-11-13T02:07:54Z, "fix(#46): the isolated worker loads a target no collected
test imports under its real package, or does not build the mutant".

**What it is for.** A mutant must be built in the context the target actually runs in: its module identity, package
and relative imports. Otherwise it is a mutant of a different program. The old fallback loaded an unimported target
as `_wesker_mutant_target`: a module distinct from the one a test's own `import` returns, with broken relative
imports.

**Classification:**
- `real_name`: **correct.** Importing under the dotted name derived from the `sys.path` entry that contains the file
  (verified by `__file__`) puts the mutant in the module the tests get.
- `standalone`: **correct.** The file is importable under no name and needs none, so no test can import it either.
  A later `not_entered` reading is true.
- `unconstructible`: **incorrect as rendered.** The decision names it, then `_build_mutant` returns `None`
  (`_isolated_worker.py:172–173`), the same value every build failure returns. Downstream it is the generic
  "never built" `harness_error`, the sign of a defect in Wesker. Its actual cause is a property of the regime: the
  target's package root is on no `sys.path` of the worker. And since nothing in that regime can import the target by
  name, no test can reach it. Two states, one sign.

**Lead (not established):** the commit's own "not closed" says the worker may not be given the session's import path
("a src layout the worker is not given"). If the isolated worker's `sys.path` can differ from the session's, then
the same target is measured under two import regimes depending on mode.

**Build item (B-load):**
- `unconstructible` is carried as its own reason, read as reach (no test in this regime can import the target), never
  as `harness_error`;
- the worker reproduces the session's import regime.

---

## 9. Detective `memory_cut_text`, `memory_cut_remedy`; the `memory_cut` cut reason; `unresolved_gate_standing`'s `memory_floor`

**Introduced:** Detective `8efb092` 2026-11-13T01:47:41Z, "fix(#45): a mutant over the memory cap is named, unscored
and routed on every Detective surface (Wesker #45)".

**What it is for.** The isolated worker's memory cap stops one mutant so that a runaway cannot take down the whole
measurement. A stopped mutant reached no verdict: could not measure, for that mutant.

**Classification:**
- **Correct:**
  - `memory_cut` is a named cut reason and disposition, so the run reads ungateable (`mutants_memory_cut`) instead of
    "refused without naming a reason";
  - the `⚠ memory cut` row names the stopped mutants from the unscored records, with the cap: "not kills, not
    survivors".
- **Declared, not observed (the entry-4 pattern).** The remedy and the gate both rest on "the two cannot be told apart
  from the record" (cap too low vs a runaway). They can be, by a measurement the system already knows how to make:
  run the ORIGINAL under the same cap.
  - If the original is also stopped, the cap is below what the tests legitimately need: reader-repairable.
  - If the original fits and the mutant is stopped, the mutant is distinguished by EXECUTION: a run difference with
    no value verdict (NEGATIVE_SPECIFICATION Def. 1.4's run side; an unbounded allocation is a liveness-type
    manifestation).
  - Today the page hands both readings to the reader, because the control was not run.
- **The strict-gate extension was decided by the agent.** `memory_floor` ("named, never gating") extends the founder's
  2026-10-25 rule (the strict gate fails only on a cause the reader can fix) on the commit's own authority, citing the
  premise above. This is the move `e3be6c5` made for refused survivors (entry 1, reverted; strict-gate coverage open,
  the founder's).
  - Consequence (read, not executed): `audit --check-strict`'s exit is `audit_gate_exit(spec_gap,
    measurement_incomplete, strict)`, and `memory_floor` is excluded from `measurement_incomplete`
    (`cli.py:11244–11250`). So a function whose only open item is a memory-stopped mutant exits 0 under
    `--check-strict`.

**Lead (not established):** audit's `--check` / `--check-strict` exit never reads measurement validity
(`admits_certificate`). Converge's `--json` exits 3 for an ungateable measurement; audit's gate has no such path. So an
ungateable audit with no unclassified, errored, gating-unresolved or untyped item would exit 0 under `--check-strict`.

**Build item (B-memory):** control the original under the same cap, and classify a stopped mutant from that
measurement:
- original also stopped: the cap is too low, reader-repairable (gating);
- original within the cap: a run difference, no value verdict.

The strict-gate standing of the run-difference case joins the founder's open strict-gate question (with B-sandbox).

---

## 10. Wesker `pytest_runner.crash_standing` → `no_session | session_lost | result_kept`; `describe_crash`; `action.no_live_session_reason`

**Introduced:** Wesker `6757c84` 2026-11-13T01:46:31Z, "fix(#29): a pytest failure after the measurement finished
no longer discards the finished report, and a missing live session names its cause".

**What it is for.** The measurement body runs inside a live pytest session. A pytest crash means different things
depending on when it happened relative to the body.

**Classification:**
- `no_session` and `session_lost` (no result exists: return none): **correct.**
- `no_live_session_reason`: **correct.** Each missing-session cause has its own sentence (`pytest_crashed` with its
  exception, `collection_errors`, `empty_collection`, `pytest_missing`), and an unrecorded cause says that no cause
  was recorded.
- `result_kept`: **keeping the report is right, and its standing is incorrect.**
  - The kept report goes through as an ordinary result: the Action stamps `execution_mode = "pytest-live"`, prints a
    `::warning::`, and then runs the normal gates (`action.py:1001–1015`). None of them reads the crash.
  - The decision's docstring states as fact that a failure after the body "says nothing about it". It lists among
    its examples "a closed stdout that a mutant of the capture machinery left behind". That would be evidence a
    mutant perturbed the instrument DURING the measurement, whose results the kept report holds.
  - The commit message says the CI exception's cause is unknown.
  - So "measured cleanly" and "measured, then the instrument ended in an unexplained failure" share every sign
    after the warning. The badge run measures Wesker's own modules in-process, which ties this to entry 7.

**Build item (B-crash):** a report kept after a post-body crash enters the measurement's validity as a named,
ungateable reason (with the exception and its origin), unless the crash is established as outside the measurement.
Keep the data, do not certify it. No new state: the existing could-not-establish class.

---

## 11. Wesker `memory_guard.inprocess_cap_standing` → `explicit | budget | unbounded`; `engine.memory_cut_run_standing` → `cap_failed_node | cap_swallowed | no_cap`

**Introduced:** Wesker `86b2f8c` 2026-11-13T01:43:31Z, "fix(#29): a mutant that allocates without bound in the
badge run is one mutant with no verdict (memory_cut), not a runner killed by the kernel".

**What it is for.** The in-process badge run had no memory bound, so one runaway mutant got the whole runner killed by
the kernel (exit 137). Each mutant's tests now run inside a per-mutant address-space window (an explicit cap, or the
run's budget: RAM/8, clamped to 256 MB–2 GB).

**Classification:**
- **Correct:** bounding the instrument against a runaway, so that one mutant cannot end the measurement. A
  `MemoryError` under the cap, caught or not (`cap_swallowed`), is `memory_cut`, unscored, never a kill: the
  instrument's own limit must not become a kill. The function's other mutants are still evaluated.
- **Declared, not observed (entry 9's premise, now on by default).** A legitimate mutant that needs more than the
  default budget reads `memory_cut` (the commit's own "not closed"), and the original is not run under the same cap.
  Covered by B-memory.
- **Instrument and target share the cap (entry 7).** In-process, the address-space limit is process-wide: the
  instrument's own allocations during a capped test count against it, so a `MemoryError` raised in Wesker's code
  would be charged to the mutant. Not measured; it holds by construction. Covered by B-instrument.
- **Absence not named (commit's own "not closed").** Where the OS refuses `RLIMIT_AS` (macOS often), the in-process
  run is unbounded, and the summary's memory standing names that for isolated runs only. So "no mutant was stopped"
  is indistinguishable from "no cap existed" (COMMUNICATING_DETERMINISM §9, invariant 5).

**Build item:** folded into B-memory: every run states whether a cap was applied, and which, in both modes.

---

## 12. Wesker `line_coverage.observation_failure_standing` → `observed | tolerated | reach_unknown | refuse`; `action.escaped_exception_reason`

**Introduced:** Wesker `63a4c50` 2026-11-13T01:35:45Z, "fix(#29): a failed observation of one test's trace makes that
test's reach unknown, and a shard that fails for any reason writes a record that names it".

**What it is for.** A trace's absences are read as "this test did not run this line", a measured negative, only if
the observation was complete. A callback delivery still in flight when the evidence is read (a thread an earlier test
leaked, still running the traced file) means the trace may have missed events.

**Classification: correct.**
- `reach_unknown`: the recorded lines stand (observed executions), the test's absences become unknown
  (`incomplete_observation`), and the trace is not cached: could-not-measure, never a measured negative.
- `tolerated`: an uncontained worker already marks the result.
- `refuse`: a caller that cannot express unknown reach raises rather than claims.
- Positives a leaked thread contributes are already qualified by the existing `preexisting` reach fact.
- `escaped_exception_reason`: any exception that escapes a shard writes `measurement_failed` (class, message,
  innermost frame) instead of leaving `report_missing`. A named cause.

**Pairing gap (commit's own "not closed"):** Detective's reach causes have no sentence for `incomplete_observation`,
so it renders as the generic "inspect the trace ledger row". A code one repo emits and the other cannot name.

**Build item (B-pairing):** every reach code Wesker emits has Detective's cause and remedy sentence, guarded across the
two repos so that a new code cannot reach Detective unnamed.

---

## 13. Wesker `engine.worker_succession` → `replace_memory_cut | replace_dead | …`; `_isolated_worker.memory_cut_standing` → `cap_failed_node | cap_swallowed | no_cap`

**Introduced:** Wesker `db9054f` 2026-11-12T21:54:38Z, "fix(#45): which mutants a memory cap stops no longer depends on
what ran before them or on who caught the error".

**What it is for.** Determinism: a mutant's verdict is a function of its own execution, never of run order, the hash
seed, its neighbours, or the code under test's handlers.

**Classification: correct.**
- Category ties now break by name, not by hash-set iteration order.
- The worker is retired after a cap, so the next mutant does not start in a runaway's held address space.
- A `MemoryError` raised while a node runs is watched (`RAISE`), so a handler that swallows it cannot turn the
  instrument's limit into an assertion kill.
- Bound precedence: the deterministic bounds decide (loop budget → `diverged`, cap → `memory_cut`), and the wall, a
  liveness bound, never overrides them.

**Gaps (the commit's own "not closed"):**
- **Two states, one sign.** A `MemoryError` raised on purpose, by the code or a test (`raise MemoryError`), reads as
  the cap. The two are distinguishable: the `RAISE` event gives the code object and offset, so an explicit raise is
  a raise opcode, while the cap's error comes from a failed allocation. A mutant that newly reaches an explicit
  `raise MemoryError` is then a behaviour difference, not an instrument stop.
- A cap hit in a fixture's setup or during collection is not watched.

**Build item:** folded into B-memory: a `MemoryError` is the cap's only when an allocation under the limit raised it,
never an explicit raise; fixture setup is watched as well.

---

## 14. Detective `capture.harvest_stop_status` → `uncontained | cut | base` (as reworked by `e170915`)

**Introduced:** Detective `678e691` 2026-11-12T21:17:58Z (#80, "the capture harvest runs each test under a loop budget
and a calibrated wall"). Reworked by `e170915` 2026-11-12T21:29:12Z ("an original that loops past the probe cap is
compared unarmed under the wall, never refused").

**What it is for.** The harvest runs the existing tests against the ORIGINAL code to collect the inputs they pass and
the values they get back. It needs a bound so a looping test cannot hang it. A count is deterministic; a wall is
machine-dependent.

**Classification: correct as it now stands (after `e170915`), with one measurement left unmade.**
- `678e691` capped the original at a fixed `STEP_PROBE_CAP` (200,000) and called a stop `step_budget`, a
  deterministic partial harvest with no remedy. That made a cap the instrument chose read as a fact about the code.
  A 300,000-iteration function went from COMPLETE to Incomplete.
- `e170915` corrected it with the engine's own rule: an original the count cannot bound is re-run ONCE without the
  count, under the calibrated wall, and is never refused. `step_budget` is gone as a status, and the unbounded tests
  are a named fact (`unarmed`, carried to `--json`).
- **Not built fully:** in the witness search, a mutant of such a function runs "uncapped by count … (there is no
  original count to scale from)". The original's re-run could COUNT without stopping, which gives the reference the
  mutant's count cap needs. Today a long-looping function's divergent mutants can only be decided by the
  machine-dependent wall (`wall-undetermined`), never deterministically.
- Also open (the commit's own): `unarmed` is carried for the call-input harvest only, not the codomain harvest.

**Build item (B-count):** an original's unarmed re-run is counted, not capped, and the mutant's count cap scales from
that observed count.

---

## 15. Detective `equivalence.blocked_cause`, `dominant_blocked_cause`; `cli.blocked_cause_groups`

**Introduced:** Detective `a3e4ee5` 2026-11-12T21:17:27Z, "fix(#80): the witness search names why it could not
classify a mutant".

**What it is for.** When the witness search cannot decide a survivor, the cause decides the remedy. Six causes used to
share `wall-undetermined`.

**Classification: correct.** The sign is split (COMMUNICATING_DETERMINISM §3.1's repair pattern):
`wall-undetermined`, `uncopyable-input`, `write-refused`, `effect-refused`, `truncated-iterator`, `payload-missing`,
`deadline-exhausted` (`original-step-budget` was removed by `e170915`). A blocked verdict with no cause reads
`unclassified`, never a wall. `dominant_blocked_cause` collapses several per-input causes to one, by a named and
justified rule: the cause the reader can act on first, the spent deadline last, and an unnamed cause still reported.

**Not built fully:** the verdict stores only the dominant cause, so `--json` (the machine channel) loses the other
causes the search observed. The page may show the dominant one; the record should carry them all.

**Build item:** folded into B-pairing's surface work: the verdict carries every observed blocked cause, and the page
shows the dominant.

---

## 16. Detective `converge.ungateable_standing` → `mutants_diverged | mutants_undetermined | mutants_diverged_and_undetermined | mutants_memory_cut | ungateable`

**Introduced:** Detective `3192436` 2026-11-12T21:16:57Z, "fix(#80): a certificate's standing says whether mutants were
diverged or undetermined, not the generic ungateable". `mutants_memory_cut` was added by `8efb092`.

**As a sign split: correct.** The umbrella `ungateable` is narrowed only by recorded reasons, and each standing has
its own remedy.

**The classification of `diverged` itself conflicts with the theory text (FOUNDER'S RULING NEEDED).**
- NEGATIVE_SPECIFICATION Def. 1.4, monitorability scope: "a perturbation whose only manifestation is a liveness
  violation (eventually-returns, terminates) has no finite witness and is therefore *run-only*, banking nothing
  toward the value specification exactly as Def. 1.4 already requires of a crash."
- A mutant the step budget stops is "an established exceedance of the declared step bound" (`MutantVerdict.diverged`)
  relative to the original's count: a deterministic, observed run difference. By the cited text it belongs with
  CRASH: run-distinguished, value unpinnable.
- The system treats it as a measurement CUT: `step_budget_exceeded` is a cut reason, so converge's FINAL reads
  UNGATEABLE, exits 3 ("re-run"), and routes `repair_measurement`, though a re-run reproduces it exactly.
  - A crash-only residue reads "✓ COMPLETE (operator universe · modulo N crash-only value gaps)".
  - Audit's strict gate, under the 2026-10-25 ruling, reads the same state as `budget_floor`, never gating.
  - So one state carries two signs across two verbs.
- `mutants_undetermined` (a wall fired, machine-bound) IS could-not-measure. Ungateable is right for it, and B-count
  shrinks the cases where only a wall can decide.

**Proposed classification (for the founder):** a deterministically diverged mutant is run-only, in the crash class
(certificate modulo it, named), not a measurement cut. This changes Wesker's `diverged` disposition (today unscored),
converge's standing and exit, and the strict gate's `budget_floor` together.

**Founder's ruling (2026-11-13): crash class.** A mutant the step budget stops deterministically is run-only: a
measured run difference with no value witness, in the crash class. Not a measurement cut.

**Correction (2026-11-14, after an external review): the argument above was mine, and it overreached.**
- NS's *run-only* applies to a perturbation whose ONLY manifestation is a liveness violation, one with no finite
  witness. A step-budget stop establishes less: the mutant ran past a bound the original fit under.
- The review's counterexample: the original returns `1`; the mutant loops 11 times and returns `2`; the bound is 10.
  The stop is real and deterministic, and the mutant still has a value witness beyond the bound. So "no value
  witness" in the ruling's recorded wording is not established by the stop.
- **What stands of the ruling:** a diverged mutant is crash class, not a measurement cut. A difference was observed,
  so it is never a candidate-equivalent, never offered `flag`, and `--check-strict` passes it named (entry 176).
- **The narrower reading:** its value question is open, exactly as for a crash-only mutant (NS Def. 1.4: a run kill
  banks nothing toward the value specification).
  - It is named with the bound it exceeded, and the reader's lever (a larger effort budget) is named beside it.
  - The certificate is value-complete modulo it, the same sign as today's "modulo N crash-only value gaps".
  - It never authorizes `decompose --apply`, a PRESERVED verdict or a removal.
- **The same correction holds for entry 34's "runaway" memory stop.** What is measured is a cap the original fit
  under and the mutant exceeded. A finite allocation above the cap may still return.
- **Carried in:** `design.md` (B-diverged, B-memory, B-effort, §4), whose `done_run_only` and `memory_runaway` spellings
  are withdrawn.

---

## 17. Detective `cli.trace_remedy` → `lift_both | lift_per_test | lift_session | none_left`

**Introduced:** Detective `c7a716f` 2026-11-12T20:32:41Z, "fix(#142): a DO THIS never names a trace bound the run
already lifted".

**What it is for.** A DO THIS must name an action that can change the outcome. Telling a cut run to pass the
unbounded-trace flags it already carries is a loop, not a remedy.

**Classification: correct.** Each code names only a bound the run still has. `none_left` hands back with the cut
reason's own sentence: when both bounds are already lifted, something else cut the run.

---

## 18. Detective `cli.equivalents_route` → `none | flag | identical_only | history_only | unflaggable`

**Introduced:** Detective `22ca734` 2026-11-12T20:31:54Z, "fix(#140): the ladders consume the classes of an equivalents
residual, not a count that includes them all".

**What it is for.** KNOWABILITY §10 keeps three classes apart: observed kills, proven equivalences, and unresolved
candidate-equivalents. The audit's closing action must follow the class, not a count.

**Classification:**
- `identical_only` → `done_identical`: **correct.** An identical mutant is equivalent by identity, a proof, so
  nothing is flagged.
- `history_only` → `supply_second_call`: **correct.** A stale return is distinguishable by a second call the search
  never made. Offering `flag` would invite a false equivalence claim.
- `flag`: **correct.**
- `unflaggable` → the ladder code `flag_equivalents` for a crash-only residual (the commit's own "kept"):
  **incorrect.**
  - A crash-only mutant is not a candidate-equivalent. Detective's own `distinguishing_fact`: `none` is "the only
    state that is a candidate-equivalent", and a crash is an observed difference (a run kill, Def. 1.4).
  - The root is older: audit's `candidate_equivalent` count "is the UNION (true-equivalent + crash-only)", and the
    field is named `crash_only_equivalent`. So §10's observed-kill class and its candidate class share a count on
    `--json`, and a decision code (`flag_equivalents`) that names an action that does not apply.
  - With B-diverged, step-budget-diverged mutants join this class.

**Build item (B-crashclass):** the crash class (crash-only plus diverged) is its own class everywhere:
- never counted in `candidate_equivalent`;
- never named "equivalent";
- never routed through `flag_equivalents`;
- its residual gets its own closing action, consistent with the certificate's "modulo N … value gaps".

---

## 19. Detective `cli.env_gated_row_text`; `cli.plan_policy_label`

**Introduced:** Detective `623dff5` 2026-11-12T20:27:37Z, "fix(#101): the env-gated row and the audit --plan estimate
say the true thing".

**Classification: correct.**
- `env_gated_row_text` renders the same `environment_gate_kind` code the action ladder routes on, so the row and the
  DO THIS name one remedy from one derivation. An unrecognised kind is named, never defaulted.
- `plan_policy_label` states what the estimate IS: under `--two-sign` it is a static lower bound, and the
  type-conditional OUTPUT mutants "come on top". A lower bound is never presented as the count.
- The codes it renders (`clock`, `env`, `process_state`, `fixture`) are audited at their own entries (`83bb5fc`,
  `a96729c`).

---

## 20. Wesker `shards.*`: `shard_setting`, `plan_standing`, `partition`, `completeness_code`, `record_standing`, `merge_standing`

**Introduced:** Wesker `154d9ee` 2026-11-12T20:24:13Z, "feat(#29): the whole-codebase measurement can be planned, run
and merged as shards, and the merge equals the unsharded run".

**What it is for.** A whole-codebase badge aggregates one-function measurements. Splitting it across jobs is
legitimate only if the merged number IS the unsharded measurement, or no number is published.

**Classification: correct in construction, and the merge's agreement rules cover too little.**
- **Correct:**
  - the partition is deterministic (explicit sorts, no hash or directory order);
  - totals are summed and each percentage computed once from the sums, never averaged;
  - commit, policy id and Wesker version must agree;
  - the measured file set must equal the plan;
  - a shard's refusal returns as itself, and then no number is published;
  - an unreadable or foreign record is a named refusal.
- The "merge equals unsharded" property holds exactly when a function's verdict is independent of its shard-mates:
  the one-function law. Where the system breaks that law elsewhere (B-instrument, shared session budgets), a merge
  would show it. The fixture equality (1, 2, 3, 9 shards) is evidence for the construction, not for that premise.
- **Universe disagreement is reconciled, not refused** (`merge_reports`, `shards.py:421–447`): the memory limit
  takes the shards' `max`, isolation takes `all(...)`, and the regime digest, interpreter and trace or deadline
  budgets are not compared at all. These are universe-defining (entries 7, 9, 11). Shards measured under different
  universes merge into one number with a reconciled label.
- **Not built fully:** the shard unit is the FILE (the commit's own: `engine.py`, at 88 minutes, stays the critical
  path). The law's unit is the function.

**Lead (not established):** percentages divide by `max(denominator, 1)`, so an empty total renders 0% ("measured,
nothing pinned") rather than "nothing measured" (COMMUNICATING_DETERMINISM §3.1, first row's shape). This is
inherited from `ci.profile_codebase`, so it holds unsharded too. Whether a gate stops it before a badge is not
checked.

**Build item (B-merge):**
- every shard record carries its full measurement universe (regime digest, interpreter, isolation, memory cap,
  budgets: the same identity B-cache needs), and the merge refuses on any disagreement;
- shards are scheduled by function, not file.

---

## 21. Wesker `monitoring.harness_slowdown`, `liveness_bound_ms`, `liveness_action`, `parse_compute_budget`

**Introduced:** Wesker `4716bd3` 2026-11-12T20:18:36Z, "fix(#27): a mutant's liveness wall follows the machine, and a
fired wall is retried once before it is undetermined".

**What it is for.** The wall is the bound for work the count does not see. A wall can never be deterministic; the best
it can do is follow the machine, and refuse to conclude when it fires.

**Classification: correct for what a wall is.**
- The reference workload is measured once per process, and the budget is scaled by the slowdown (`unmeasured` is
  not the reference machine; a faster machine never shrinks the bound; a starved one is `capped`, not "slow"). The
  armed cost, already measured on this machine, is added unscaled.
- `liveness_action`: a first fire is retried on a fresh worker with the machine re-measured (keeping the slower
  reading). A second fire, or an unstoppable runaway, is `undetermined`: "never a kill, never survival evidence".
- An invalid compute budget is refused, not ignored.

**Not built fully:** the commit lists "helper loops, C builtins, other threads" as work the count cannot see. C
builtins and other threads are invisible to it. Helper loops are not: they are Python code. The step count covers
only the target's own code objects (and their nested ones). `sys.monitoring` can count jumps in every code object
the call executes, so a helper loop could be bounded deterministically, leaving the wall only for what no count can
see. This carries a cost to measure, but it is the deterministic path the thesis prefers.

**Build item:** folded into B-count: the count covers all Python code the call executes, not only the target's code
objects; the wall remains only for C builtins and other threads.

---

## 22. Detective `audit.function_untyped_tests`; `baseline_failure_disposition` gains `untyped`

**Introduced:** Detective `99a6dcb` 2026-11-12T20:18:14Z, "fix(#124): a test the route could not type is neither passing
nor failing, and the audit says so".

**Classification: correct.** A test whose original-code outcome the route cannot type is ABSENT evidence. It used to
map to `not_failing` (absence read as clean, COMMUNICATING_DETERMINISM §3.1's last row). It is now named `untyped`,
counted as measurement-incomplete (exit 2 under `--check-strict`), and given the true remedy: run it through a live
session.

**Lead (not established):** a kill requires a known-green original outcome. `function_untyped_tests` finds a
function's tests through the kill matrix, so an untyped test CAN appear there, and audit does not remove its kills.
Lines are safe: the admissible view refuses an untyped row.

---

## 23. Detective `cli.fixture_purpose` → `lines | mutants | both | none`

**Introduced:** Detective `a9e679c` 2026-11-12T02:19:58Z, "fix(#101): the process-state hand-back says what it is for".

**Classification: correct.** The hand-back says what the test it asks for must accomplish (reach a line gap, pin
killable mutants whose goldens the read refuses, or both), instead of always describing uncovered lines.

---

## 24. Detective `audit.reach_causes`, `reach_remedies`; the `reach_unobserved` line standing

**Introduced:** Detective `f8205fc` 2026-11-12T02:18:35Z, "fix(#77): a test whose reach Wesker could not observe makes
its lines unknown, never uncovered".

**Classification:**
- **Correct for lines.** A test whose reach was not observed makes its lines unknown, never uncovered. Each cause has
  its own remedy (join the thread; create the pool inside the test; call the target in this process), and an
  unknown cause is named, never dropped.
- **Incorrect for redundancy and removal** (the commit's own "not closed" (2), still live in current code, by
  reading): `redundant_2axis(own_matrix, own_lines)` (audit.py:1149) does not consult unobserved reach. A test whose
  trace could not be observed contributes "no kills, no lines" there, so it reads as redundant ("pointless for kills
  AND lines") and is offered for `--remove`. Absence read as emptiness, ending in a proposal to delete a possibly
  hand-written test: the shape of entry 4.

**Build item (B-redundant):** redundancy and removal are decided only over tests whose evidence is complete (observed
reach, a typed original outcome). A test with unobserved reach or an untyped outcome has an UNKNOWN contribution,
never "redundant". Kills from untyped tests are excluded (entry 22's lead).

---

## 25. Detective `capabilities.process_state_covers`; `environment_gate_kind` gains `process_state`

**Introduced:** Detective `a96729c` 2026-11-12T01:59:44Z, "fix(#101): a line gated on interpreter state is a fixture
hand-back, not an --input ask".

**What it is for.** A function whose return depends on state no argument sets returns a value that describes the
process (or the moment, or the machine) that ran it. A golden would pin that, so goldens are refused (the
capturability gate, `converge.py:1380–1394`, #39). Then an `--input` ask can never be pinned, and the remedy is a test
that controls the state.

**Classification: the routing for `process_state` is right; the state it names is a category proxy, and its
distinguishing claim is false (measured).**
- The decision's docstring: `process_state` is distinguished because "unlike a 'fixture' read — it also withholds
  every golden".
- **Measured** (`uncovered_env_reads(environment_reads(node), False, False)`): a filesystem read, `os.getpid()`,
  `datetime.now()` and `random.random()` are all classed `fixture`, and every one refuses ALL goldens, exactly as
  `sys.modules` does. The capturability gate refuses per function on any uncovered read.
- So the ladder's rule that "a fixture yields to an open killable witness" asks, for every fixture-class read, for an
  `--input` whose golden will be refused: the defect this commit fixed, fixed for one category only.
- The fact the ladder needs is observed, not categorical: every golden of this function is refused. The category
  only decides the remedy's wording (a file under `tmp_path`, a monkeypatched `sys.modules`, a seed, a clock).
- **Deeper (older, `#39`):** refusal is function-wide. One uncovered read anywhere refuses goldens on inputs whose
  path never executes it. Whether a captured call executed the read is observable.

**Build item (B-golden):**
- the ladder consumes the observed "goldens refused" fact: a function whose witnesses cannot be pinned never gets an
  `--input` ask, but the hand-back with the remedy for its read;
- `process_state` becomes a remedy kind, not a routing state;
- golden refusal is decided per captured call, by whether that call executed the read, not per function.

This resolves the lead "the `process_state` and clock/env golden claims": true of their code, and true of every
uncovered read.

---

## 26. Detective `faults.fault_read_disposition` → `not_a_fault | three_valued | registered | clean_default`

**Introduced:** Detective `5e3d914` 2026-11-12T01:55:40Z, "feat(#95): a fault flag is read directly or three-valued".

**Classification: correct rule, not built.** This is COMMUNICATING_DETERMINISM §9 invariant 7 made executable. A fault
flag read with a default meaning "no problem" turns a renamed or unset flag into "clean". The permitted spelling is
three-valued (the `ABSENT` sentinel raises if used as a condition).
- The commit converted no site. **Measured now:** `FAULT_OPEN` still holds **76 reads across 23 fault flags** where
  absence reads as clean:
  - `step_budget_divergent` 10, `floor_failing_tests` 9, `not_consulted_dynamic` 7, `cut_reasons` 6 (an absent cut
    reads gateable), `unscored_records` 6, `failing_tests` 5;
  - `environment_gated`, `missing_line_standings` and `routing_error` 4 each; `load_failure` 3; and so on.
- No later commit lowered it. The guard stops growth; the invariant is broken at 76 places.

**Build item (B-faults):** every registered clean-default read is converted (a direct read where the producer always
sets the field, three-valued where absence is real), and `FAULT_OPEN` is empty.

---

## 27. Wesker `engine.survivor_reach` → `no_test_ran | tests_ran | not_recorded`

**Introduced:** Wesker `5c40bd8` 2026-11-12T01:52:19Z, "fix(#29): a survivor that no test ran against says so".

**Classification: correct as an annotation; the score conflates three states (the commit's own "not closed").**
- Keeping a survivor scored when NO TEST EXISTS for it is right: nothing specifies that behaviour, so it is a
  measured gap, and unscoring it would let an untested function read as complete.
- But `tests_run == 0` covers three states:
  - no test exists: measured gap;
  - tests exist and fail on the original, so they are barred: their evidence is inadmissible, could-not-measure;
  - only a subprocess reaches the code: the suite may pin it, and the in-process measurement cannot see it,
    could-not-measure.
- All three are scored as unpinned, so the badge counts them as measured gaps. The note says "whether the suite pins
  it is not measured here" while the number counts it as measured: CD §3.1, first row's shape (`0 pinned` over
  different causes).
- The scored disposition is also named `survived_after_entry` for a mutant nothing entered.

**Build item (B-reach-score):** separate the three. No test exists: scored gap. Barred tests: their failures named,
not scored as a gap. Subprocess-only: measured in the child (with B-sandbox and B-instrument), or could-not-measure.

---

## 28. Detective `plugins.plugin_declaration` → `blocked | explicit | autoload_off | declared | undeclared`

**Introduced:** Detective `c45dfd0` 2026-11-12T01:50:46Z, "feat(#98): regime and doctor disclose the auto-loaded pytest
plugins the project never declared".

**Classification: correct, per the founder's ruling (disclose, never disable).** An auto-loaded plugin the project never
declared is part of the measurement (measured: 3228 passed became 25 failed). "Not read" (None) is kept apart from
"read, none" (`()`).

**Not built (the commit's own):** the disclosure is on `regime` and `doctor` only, not on converge or audit, the pages
that carry a verdict measured with those plugins loaded.

**Build item (B-universe):** every verdict surface and record names the universe it was measured under (undeclared
plugins, interpreter, isolation, caps, budgets). B-cache's key and B-merge's agreement read the same identity.

---

## 29. Detective `field_consumption.field_consumption_disposition` → `read | registry_stale | exempt_declared | reflected | test_only | unread`

**Introduced:** Detective `805d68d` 2026-11-12T01:47:39Z, "feat(#94): a field-consumption guard".

**Classification: correct as a guard** (the machinery behind AGENTS.md failure mode 2: a computed signal must be
consumed). "Reflected" (emitted whole into `--json`) counts as reaching a surface, which is honest. It guards against
dead fields, not against invented ones.

**From its open list:**
- `TargetBinding.receiver_params`: "about fifteen sites re-derive the receiver skip by parameter NAME instead of
  consuming it". Failure mode 2, live at about fifteen sites: a receiver not named `self`/`cls`, or a function whose
  first parameter is merely named so, is handled by a name guess instead of the computed binding.
- **Lead (its own entry):** `ExecutableProperty.confidence` is hand-set by about thirty producers and persisted in
  `pins.json`. A confidence number asserted rather than measured has exactly the shape of the warrant audit's
  concern.

**Build item (B-receiver):** the receiver-skip sites consume `TargetBinding.receiver_params`; the name-based
re-derivation is removed.

---

## 30. Detective `audit.unconsulted_gap_standing` → `none | unconsulted_only | writable`

**Introduced:** Detective `406b37e` 2026-11-12T01:42:45Z, "fix(#107): lines open only because named tests were not
consulted hand back to the person, not to converge".

**Classification: correct, and not built fully.** When the only open lines are ones named-but-unconsulted tests may run,
converge would write nothing useful, so both ladders, their steps and the record hand back together. A directive
must change what is known.

**Not built fully (the commit's own):** "the unconsulted tests are not themselves consulted by any flag". The instrument
could consult them itself: running a function's few named tests under trace is within that function's scope, and it
turns unknown into observed. Today it hands that measurement to the reader.

**Build item (B-consult):** named-but-unconsulted tests are consulted (traced) by the measurement, so their lines are
observed rather than handed back.

---

## 31. Detective `emission.obligation_portability` → `portable | inexpressible | numeric_model_risk | return_not_integer` (and five other consumers)

**Introduced:** Detective `607faa7` 2026-11-12T01:35:50Z, "fix(#93): the six consumers that collapsed a pinned decision's
codes now carry a named outcome; OPEN is empty".

**Classification: correct.** Six sites kept a decision's codes apart only to fold them again at the consumer. Carrying
each code to its own outcome is COMMUNICATING_DETERMINISM §9 invariant 3.

**Exit-code collision (the commit's own "not closed"), checked against CD §4's alphabet.** CD §4: `0` clean · `1` a
measured gap or a typed refusal · `2` "the world is wrong, fix that and not the code" · `3` "the measurement cannot be
trusted, re-run".
- `verify_rewrite_exit` maps every ABSTAIN to `3`, including `load_failed`. A module that will not import is the world
  being wrong (a `2` by the definition), and re-running cannot help.
- Audit's `--check-strict` uses `2` for "measurement incomplete" (unclassified, errored, untyped). That is the tool's
  own limit, not the world.
- Entry 16's diverged mutant exits `3` though a re-run reproduces it. B-diverged resolves that one.

**Build item (B-exit):** every verb's exit code is derived from the state, by §4's alphabet, in one place.

**Founder's question:**
- (a) The alphabet has no code for "could not establish, and re-running will not change it" (a deterministic
  measurement limit: an unclassified or refused survivor, an untyped test). Which code does that state take?
- (b) §4's own example ("a module that will not import: converge 3, audit --check 1, bare audit 0, diagnose 0"):
  per-verb semantics, or the collision recorded?

---

## 32. Wesker `engine.equivalence_probe_standing` → `probe | refused_memory_cut`; `memory_guard.speculative_address_cap`

**Introduced:** Wesker `381878c` 2026-11-12T01:14:04Z, "fix(#45): under --isolated the measuring process does not run a
mutant uncapped (also #39)".

**Classification: correct as far as it goes; its root is B-sandbox.**
- **Correct:**
  - the equivalence probe runs in a bounded memory window (the parent went from 57 MB to 6 GB before);
  - a mutant the worker cut for memory is never probed. Otherwise a probe that found no difference on invented
    inputs could declare a no-verdict mutant equivalent: absence turned into an equivalence claim;
  - a `MemoryError` refuses that input, never an exception to compare.
- **Root:** the witness search executes mutant code inside the INSTRUMENT'S process at all, so "isolated" does not
  hold for the probe. The window bounds memory; globals, module state and process effects are only guarded.
  B-sandbox (speculation runs in a process it owns) subsumes this window.

---

## 33. Wesker `interrupt.process_tree_members`, `child_wait_disposition`, `abandoned_worker_standing`

**Introduced:** Wesker `62bf514` 2026-11-12T00:54:49Z, "fix(#29): a test the baseline cannot stop is named, a wait on a
child process is stopped, and the hazard lapses with the thread".

**Classification: correct.** A traced test's worker that cannot be stopped shares the working directory, environment,
streams and patched modules with everything measured while it lives, so no measurement during its life is clean.
- The worker is released (the child process tree it waits on is killed, never the measuring process or init) and
  named with where it is parked.
- Each function checks at its start whether it is still live. Absence of a record is never "ended". A worker that ends
  mid-function still taints that function (it was live at the start).
- Workers parked on a lock, socket or C call stay uncontained, and are now named.

---

## 34. Detective `purity.process_state_read`

**Introduced:** Detective `cf8c2d5` 2026-11-12T00:28:22Z, "fix(#96): reads of the interpreter's state are environment
reads, so no golden describes the process".

**Classification: correct class, declared detection.**
- Interpreter-state reads (`sys.modules`, `sys.path`, `platform.*` …) are environment reads that no capability
  controls, so a golden of such a value is declined. Right.
- **Not built to the thesis:** environment dependence is detected by declared name lists over the function's LOCAL
  BODY only. The commit's own limit: "a read one helper down, or `from sys import modules` bound to a bare name, is
  not seen". A function whose helper reads the clock or `sys.modules` passes as pure, and its golden is pinned (green
  at capture, red later), which is the failure the capturability gate (#39) exists to stop. Whether a call depends on
  the environment is observable at capture: the nondeterministic sources the call actually executed, at any depth.

**Build item:** folded into B-golden: environment dependence is observed at capture (the reads the call executed,
transitively), not scanned from the local body.

**Founder's ruling on entry 31 (2026-11-13):** the exit alphabet is per cause, by the owner of the remedy, with no fifth
code. The conditional certificate's candidate-equivalent residue exits `0` with the condition named. Precedence is by
validity: `2` > witnessed `1` > `3` > unwitnessed `1` > `0`. CD §4's won't-import example is a recorded
inconsistency: gating verbs exit `2`; reporting verbs may exit `0` only by naming the cause. This also settles entries 1
and 9's strict-gate questions by remedy owner: a refused survivor is a `1` (a test closes it) until B-sandbox measures
it; a memory cap below legitimate need is a `2`; a runaway stop is crash-class, `0` with the cause named. (Recorded in
B-exit.)

---

## 35. Detective `audit.count_basis` → `in_process_estimate | exact`; `cli.removal_text`; `cli.hand_written_note`

**Introduced:** Detective `6363d83` 2026-11-12T00:26:24Z, "fix(#89): a removal proposal says which tests are
hand-written, audit carries the count qualifier, and two display cuts are marked".

**Classification: correct.** A removal proposal comes from the kill matrix, which cannot see what a test was written to
say, so the page says whose each proposed test is.
- Origin is three-valued: `[hand-written]`, `[generated]`, or `[origin unknown]`. Generated tests are tagged too, so
  the absence of a tag never implies "yours".
- A missing origin is named, not guessed.
- Display cuts now name what they dropped.

**Lead (B-faults class):** `count_basis` returns `exact` whenever the `approximate:mutant_universe` flag is absent.
That is "measured exact" only if the validity always computes the flag positively. Not checked.

---

## 36. Wesker `trace_evidence.reach_qualification` → `complete | incomplete_thread | incomplete_preexisting_thread | …` (`+`-joined)

**Introduced:** Wesker `5a7b725` 2026-11-12T00:23:38Z, "fix(#17): a thread that existed before the test, and ran target
code during it, makes the row's reach unknown, not complete-and-empty".

**Classification: correct.** A thread alive before the test that ran target code during it is WITNESSED but not
ATTRIBUTED: the test's ownership of that work cannot be established. So the test's absences become unknown, not
negative, and no reach is credited that it did not earn. Every cause that holds is named (`+`-joined in a fixed
order), and none collapses into another. Work a pre-existing thread did before or after the window is unobservable,
and the commit says so.

---

## 37. Detective `converge.universe_standing` → `measured_census | estimate | estimate_below_measured`

**Introduced:** Detective `01b410c` 2026-11-12T00:15:31Z, "fix(#134): converge's universe count comes from the measured
policy and count unit, not the one-sign estimate".

**Classification: correct.** Every denominator is a count of mutants under the policy actually measured:
- a comprehensive run's universe is its census (scored plus no-verdict);
- a sampled or cut run's is a named estimate under the same policy and the observed codomain;
- an estimate the measurement contradicts gives way to the census as a named lower bound.

A percentage is never clamped to hide a wrong denominator.

**Pairing gap (the commit's own "not verified"):** Wesker's `ProfilingResult.universe_size` (read by
`scope.py:194`, so `diagnose`) is still the static estimate without the observed codomain. One figure, two
derivations across the repos.

**Build item:** folded into B-pairing: a fact both repos report has one derivation. Wesker's `universe_size` comes from
the measured population (with the observed codomain), as `universe_standing` decides.

---

## 38. Detective `cli.suggested_assertion`

**Introduced:** Detective `ca1cf3b` 2026-11-12T00:05:44Z, "fix(#76): a suggested assertion is satisfiable, names the mutant
it kills, and the FINAL banner's killable is a value gap".

**Classification: correct.** A suggested assertion is a proposed value witness: it must pass on the original and fail
on the mutant. `== nan` can never pass (`nan != nan`), so it was a broken test offered as a kill. A non-literal value is
now compared by `repr`, the form the written pins already use. Each suggestion names the mutant it kills, and the
banner's gap reads `killable (no value pin)` (a value gap with a witness, not "undetected").

**Lead (not established):** a `repr` pin is sound only if the repr is the same in every process. A literal set keeps
`==` (order-independent). But a `frozenset(...)` repr, or an object whose repr contains a set of strings, prints in
hash order, and string hashing changes per process. Such a pin passes where it was written and can fail in the next
process. Whether the suggestions and the written pins can produce one was not checked.

---

## 39. Detective `equivalence.mutant_identity` → `identical | differs | unknown`

**Introduced:** Detective `f59b8e1` 2026-11-12T00:03:34Z, "fix(#142): a survivor whose mutant is the original is equivalent
by identity, named so, and never offered to flag".

**Classification: the decision is correct; its placement conflates §10's classes.**
- **Correct:** a mutant whose syntax tree equals the original's IS the original, a proven equivalence (KNOWABILITY
  §10). The trees are compared directly, it is never searched or offered to `flag`, and a missing tree is `unknown`,
  never identity.
- **Incorrect placement:**
  - identical mutants are counted "a subset of `candidate_equivalent`", and FINAL reads "modulo 1 identical to the
    original";
  - §10 makes a certificate conditional only on UNRESOLVED candidates ("conditional on their equivalence"), and a
    proven equivalence is not a condition, so "modulo" presents a proven fact as an open one;
  - this is entry 18's conflation from the other side: there, observed kills counted as candidates; here, proven
    equivalences.

**Build item:** B-crashclass widens to **B-classes**: §10's three classes are recorded separately everywhere.
- Observed kills include the crash class.
- Proven equivalences include identical mutants, which are never in `candidate_equivalent` and never a "modulo"
  condition (better still, not generated: Wesker #53).
- Only unresolved candidates are counted as candidates, and only they condition a certificate.

---

## 40. Detective `cli.removal_ending` → `removal | ladder`; audit's `prune_by_hand`

**Introduced:** Detective `4dff584` 2026-11-11T23:58:28Z, "fix(#142): audit hands redundant parametrized rows back for
hand-pruning instead of --remove, and a --remove page keeps the ladder's directive last".

**Classification: correct.**
- A DO THIS must do something. `--remove` keeps parametrized rows, so when every redundant test is a row the
  directive is a hand-back, from the disposition `--remove` itself makes, not a read of the id.
- Ruling A4: a removal page never ends DONE above open gaps; the ladder's directive prints last.

The redundancy it acts on is B-redundant's subject.

---

## 41. Detective `equivalence.sign_mirror`; `engine._args_among` (the `witness_in_suite` mark)

**Introduced:** Detective `75a2748` 2026-11-11T23:54:32Z, "fix(#140): the search tries the sign of what it was given, and a
generator's witness input the suite already calls is a test to write, not an --input to supply".

**Classification: correct.**
- Mirroring each tried input's sign widens a sampling search. Under §10 an unsuccessful search never resolves
  negatively, so search breadth changes how many candidates remain, never what a verdict means.
- A witness whose arguments the suite already calls means the gap is the ASSERTION, not the input, so the remedy is
  "write the test", not "supply `--input`".
- **Observation:** a distinguishing input can also be derived from the mutation itself (where original and mutant
  differ), which guard-directed search already does for guards. That is a search-strength direction, not an
  epistemic defect.

---

## 42. Detective `cli.observation_incomplete_remedy`, `residual_ids_key`, `guards_pointer`

**Introduced:** Detective `1795cff` 2026-11-11T23:53:55Z, "fix(#142): an incomplete observation names its next command, the
divergent residual's ids are not \"flaggable\", the capped uncovered row stops pointing at an action that names none".

**Classification: correct.** Each makes a sign point at something real:
- an incomplete observation with a known remedy names the command that can change it: raise the deadline, then
  disable it, never the same value twice. With the bound already lifted it names none. Under B-exit this is `3`
  with its re-run.
- the divergent residual's ids are no longer serialized as `flaggable_ids` (under B-diverged and B-classes they are
  crash-class ids);
- a row says "named in the action below" only when the action names them.

---

## 43. Detective `reachability.file_reacher_names` (test-side route per file)

**Introduced:** Detective `e0ea528` 2026-11-11T23:53:03Z, "fix(#107): the test-side route closes per test file, not across the
repo".

**Classification: correct, and the module side is not built to the law.**
- **Correct:** the one-function law applied to the test side. A repo-wide closure over simple names promoted 2,905
  tests for one target; per file it is 9 plus the 6 helper-routed tests #107 names.
- **Not built:** the module side is still "seeded with the globally closed names of the target's module": a
  repo-wide closure over SIMPLE names (`_module_callers_of`; Wesker's `caller_reaches = bool(_caller_names &
  body_names)`). Generic names (`get`, `put`) promote thousands of tests. Observed live this session: over 3,000
  tests routed at one pure function. Routing is declared by name matching, where both resolution and observation
  are available.

**Build item (B-route):** routing resolves the target's references by definition (import-resolved, qualified), never by
simple name across the repo, and uses the observed reach of an exact prior trace where one exists, within one
function's scope.

---

## 44. Wesker `ci.memory_rollup_standing` → `unbounded | limit_ignored | no_limit | enforced | telemetry_only | partial | none_measured`

**Introduced:** Wesker `d6df1cd` 2026-11-11T23:47:59Z, "fix(#45): the rollup and summary say what bounds memory, and a refused
cap is never silent".

**Classification: correct when written; incorrect now (stale after `86b2f8c`, entry 11).**
- When written, it said what bounds memory, and never let a refused cap or an ignored `--mem-limit-mb` pass silently.
  "A memory-cap stop is a named cut, never a kill" (ruling 14.3a B4).
- **Now (by reading):** the rollup returns `unbounded` for every non-isolated run without an explicit cap, and
  `limit_ignored` for every non-isolated run with one. `describe_memory` prints "Memory: NOT bounded … no per-mutant
  memory cap exists".
  - Since `86b2f8c`, the in-process path caps each mutant (the run's budget, or the explicit cap:
    `inprocess_cap_standing`).
  - So wherever the OS enforces `RLIMIT_AS` (Linux CI), every in-process run's memory line is false.
  - The producer changed and this consumer kept the old model: AGENTS.md failure mode 2.

**Build item:** folded into B-memory: the rollup consumes each run's actual cap standing, in-process and isolated alike.

---

## 45. Detective `cli.environment_gate_kind` → `none | clock | env | clock_env | fixture | process_state`

**Introduced:** Detective `83bb5fc` 2026-11-11T23:43:01Z, "fix(#101): a clock-gated residual is routed to --clock, a
non-declarable read to the fixture hand-back, --input only to argument-gated lines". `process_state` was added by
`a96729c` (entry 25).

**Classification: correct repair; its fixture rule is entry 25's defect.**
- The decision now CONSUMES the environment signal; before, it was only a caveat beside an `--input` ask (failure
  mode 2, repaired).
- A declarable clock or env read outranks killable mutants, since no golden is admissible until it is declared.
- "The fixture hand-back yields to a killable witness" is where entry 25's defect began: every fixture-class read
  refuses all goldens (measured), so that witness can never be pinned. Covered by B-golden.

---

## 46. Detective `equivalence.history_standing` → `"" | single_valued | second_call_pair | needs_second_call`; `form_b_mode`; `returned_value_outcome`

**Introduced:** Detective `fd41f6d` 2026-11-11T23:42:09Z, "fix(#140): a surviving stale is a history-dependent class killed by
one two-call test, never a one-call witness or a flag".

**What it is for.** A stale-return mutant answers each call with the previous call's result within one test, so only a
test that calls twice and sees two different results detects it.

**Classification: correct in shape; `single_valued` claims a proof it does not have (measured).**
- **Correct:**
  - `second_call_pair`: converge writes one test making both calls and asserting both;
  - `needs_second_call`: the remedy is a second call with a different result, and `flag` is not offered;
  - never a one-call "witness" (that was a stale value of an earlier call).
- **Incorrect:** `single_valued` rests on "the function provably returns one value (it takes no argument, OR every
  return is the same constant)".
  - The second is a real syntactic proof (`returns_one_constant`). The first is not: a zero-argument function can
    return a different value on each call (a counter, a global, the clock, a cache).
  - The caller sets `single = not takes_arguments or constant_return` and SKIPS the pair search for it
    (`equivalence.py`, `history_standing` caller). Measured: `history_standing('return_stale', False, False,
    False)` → `single_valued`.
  - So a zero-argument stateful function's stale mutant is declared equivalent, with "`flag` is honest", without the
    one measurement that decides it: calling the function twice and comparing.
- Even where the proof holds, a PROVEN equivalence should not be offered to `flag` at all (B-classes).
- `form_b_mode` parses the structured dimension string `OUTPUT:<mode>:<def line>` and asks Wesker for a dedicated
  `sub_mode` (a pairing item).

**Build item (B-history):**
- `single_valued` only from proof (every return is the same constant), placed in the proven class (B-classes), never
  offered to `flag`;
- a zero-argument function is observed: call it twice; if the results differ, that is a `second_call_pair` of `()`
  and `()`; if they agree, it is a candidate, not a proof;
- Wesker exposes `sub_mode` (B-pairing).

---

## 47. Wesker `ci.harness_standing` → `not_recorded | none | left_ratio`; `harness_dispositions`

**Introduced:** Wesker `368c2db` 2026-11-11T23:41:47Z, "fix(#54): mutants the harness kept out of the kill rate are counted and
named beside it".

**Classification: correct, per the founder's ruling 14.3a C1** (a harness line beside the ratio, gating unchanged).
Mutants that were never built, installed or entered are counted and named beside the kill rate. "Not recorded",
"none" and "left the ratio" render three different lines (absence is not emptiness).

---

## 48. Detective `engine.unconsulted_standing` → `no_path | named_by_string | dynamic`; `reachability.reacher_names`, `module_bindings`, `file_role`

**Introduced:** Detective `9a3be95` 2026-11-11T23:38:39Z, "fix(#107): a test that reaches the target through a helper, alias or
module constant is consulted, cold and warm".

**Classification: correct.** Completing the test-side route statically (helpers, aliases, module constants) makes the suite
independent of the trace cache's warmth. `e0ea528` later bounded it per file (entry 43). Tests that may reach the target
by dynamic dispatch are NAMED, and their lines read "unproven", never "uncovered".

Its own "not closed" confirms entry 4: "the verdict-cache key does not hash helper-module edits". Covered by B-cache.
The dynamic tests are covered by B-consult; the module-side closure by B-route.

---

## 49. Wesker `engine.stronger_kill_reason`, `killer_scan_standing`, `kill_relation_standing`; `isolation.decided_kill_reason`

**Introduced:** Wesker `7cb52b0` 2026-11-11T21:43:30Z, "feat: one profile run can carry the per-test kill relation, in both
modes, without changing any verdict (Detective #145)".

**Classification: correct.** Redundancy and minimal cover need every killer of each mutant, not the first, or they follow
test order and cache warmth.
- One state machine: the verdict is frozen where the unscanned run would return, and the scan only adds cells.
- A cell decided by a loop budget, a wall, a refusal, or a failure outside the call is UNRESOLVED, neither kill nor
  pass. A test the original also fails is determinately no killer.
- A hang or cap reached only after the verdict re-measures unscanned and never replaces it.
- The relation is claimed only when complete.
- Verdict invariance with the scan on and off was checked, not argued.

---

## 50. Detective `minimize.known_killers`, `display_test_id`, `detecting_test_name`; `audit.kill_relation_of`; `minimize.cover_standing`

**Introduced:** Detective `827cfb5` 2026-11-11T23:36:23Z, "fix(#145): the per-test kill relation is read from the profile the
audit already runs, not re-measured once per test".

**Classification: correct.** One derivation: the relation is measured by the run that produced the verdict.
- A cover or redundant set is claimed only under `full_matrix`. Every other standing (`main_unresolved`,
  `test_unmeasured`, `relation_disagrees`, `not_requested`, `engine_lacks_relation`) claims none, and never falls back
  to the order-dependent first-killer credit.
- The detecting test is named deterministically from all killers.
- Redundancy within `full_matrix` still ignores unobserved reach. That is B-redundant's subject (entry 24).

---

## 51. Wesker `engine.first_refusal`

**Introduced:** Wesker `60cc680` 2026-11-11T21:03:27Z, "refactor(#55): the new pylint findings of the independent-evaluation
commits are cleared, with no change to any verdict".

**Classification: correct** (a refactor; behaviour byte-identical, and the tests confirm it). Minor: it keeps the FIRST
refused test in run order, so the NAME it reports follows test order, while the detecting test is now named
deterministically (entry 50). Naming only, not a verdict.

---

## 52. Detective `validity.original_also_fails_cause` → `failing_test | shared_state | unnamed`; `floor_cause_standing`; the page texts

**Introduced:** Detective `1da374b` 2026-11-11T20:50:16Z, "fix(#127): original_also_fails is a named reason on every surface, in
the sign of its own cause".

**Classification: the split is correct; `shared_state`'s remedy is misattributed.**
- **Correct:**
  - "The original also fails" is two causes, read from the named test's typed baseline outcome, never guessed;
  - `failing_test` (fails on the unmutated code at baseline) is the failing floor's: a person decides test or code;
  - `unnamed` when neither is established;
  - the ratio no longer reads complete with mutants in neither side of it;
  - `shared_arguments` is carried, with `absent:` when the engine does not report it.
- **Misattributed:**
  - `shared_state`: the test PASSED at baseline and fails on the original only after a mutant ran in the same process.
    The commit routes it "repaired in the test", and the strict gate counts it repairable.
  - But the control exists to establish what the ORIGINAL does on this test. A control that runs where the mutant
    already altered process state does not measure the original. The contamination is produced by the instrument's
    own procedure (mutant, then control, in one process; the commit measured that `--isolated` workers are reused
    and do not help).
  - So "the original also fails" is not a fact about the original here, and the repair is the instrument's, by the
    founder's determinism ruling (entry 13: "the verdict of a mutant must not depend on its neighbours").

**Build item (B-control):** the original control runs where no mutant has been (a fresh process, or the target module's
state restored). `shared_state` then resolves into a clean control result, or a named instrument limit. It is never
routed to the user's test, and never gates as the world's.

---

## 53. Detective `audit.removal_recheck_standing` → `measured | not_run | collection_short | collection_extra`; `suite_edit.removal_basis_disposition` → `unchanged | changed | unrecorded`

**Introduced:** Detective `59a38ce` 2026-11-11T20:42:23Z, "fix(#104): after `audit --remove` edits a test file, the re-check
measures the edited suite in a fresh process, and a file edited since the proposal is refused".

**Classification: correct.**
- After an edit the live session still holds the old collection, so an in-process re-check measures a suite that no
  longer exists. The in-process refresh was measured to drop fixture-taking tests, a wrong measurement in place of
  a stale one.
- The re-check runs in a fresh process, and anything but an exact count match is `unresolved`, with every measured
  field null.
- A file edited between the proposal and the write is refused by digest, never "delete whatever now bears the name".

---

## 54. Detective `equivalence.distinguishing_fact` → `value_witness | suite_crash | search_crash | none`; `distinction_clause`; `equivalents.contradicting_fact`; `cli.equivalent_flag_admission`

**Introduced:** Detective `1091290` 2026-11-11T20:29:25Z, "fix(#110): a mutant a recorded execution distinguishes is never
flagged, listed or offered as equivalent".

**Classification: correct, and theory-backed** (it quotes KNOWABILITY §10: "a witnessed execution … resolves that ambiguity
positively … unsuccessful search alone cannot"). One derivation, consumed by every layer:
- `none` is "the only candidate-equivalent state";
- a flag that an execution contradicts stays on disk, but the mutant takes its observed state, and the page says by
  what.

**Hazard for the build:** `equivalent_flag_admission` ADMITS any fact it does not recognise (`fact not in (…)` →
`admit`). B-diverged adds a crash-class fact for diverged mutants. Unchanged, `flag` would admit an equivalence claim for
exactly the mutants the founder ruled distinguished. The house default is the opposite (`unresolved_gate_standing`: an
unknown reason fails).

**Build item:** folded into B-classes: flag admission admits only `none` (or a fence), and any other or unknown fact is
refused, named. `distinguishing_fact` gains the diverged fact.

---

## 55. Detective `minimize.cover_standing`, `kill_relation_disagreement`, `needed_candidates` (first #145 fix)

**Introduced:** Detective `f51cd6d` 2026-11-11T20:18:34Z. Its per-test re-measurement was replaced by `827cfb5`; the
surviving decisions are classified at entry 50 (correct).

---

## 56. Wesker `engine.original_control_standing` → `not_a_failure | control_passed | control_differs | control_same`; `pytest_runner.argument_copy_standing` → `copy | uncopyable | uncomparable | identity_bearing`

**Introduced:** Wesker `478d450` 2026-11-11T15:04:51Z, "fix(#55): a kill is a difference from the original on the authored
input, in both execution modes".

**Warrant cited, and checked:** KNOWABILITY Def. 2.3, "a kill is a difference from the original on the SAME, AUTHORED
input".

**Classification:**
- **(A) Fresh arguments: correct.** Every evaluation, the original's and each mutant's, gets a deep copy of the
  authored arguments. Anything uncopyable, uncomparable or identity-bearing stays shared and is NAMED
  (`shared_arguments`).
- **(B) The control "in the process state the mutant left": partially correct.**
  - It rightly voids a failure caused by an EARLIER mutant's leftover corruption.
  - It also voids REAL kills: a mutant whose own side effect accumulates in shared state (an extra append to a
    module-level list) makes the original control, run on top of that state, fail too. So `control_same`, no kill,
    though on the authored state the mutant fails and the original passes.
  - Def. 2.3 needs both runs on the authored state. The commit's own "not closed" names the cascade: "Once a mutant
    corrupts a module global, every later mutant in that process is unscored … until the worker recycles".

**Build item:** B-control widens: each mutant evaluation and its original control start from the AUTHORED state (a fresh
process, or the target's module state restored per evaluation). Nothing restores per evaluation today; `e0ad9e4`'s
restoration works only at the outermost profile boundary.

---

## 57. Wesker `pytest_runner.identity_standing` → `identity_sensitive | fails_on_original | copy_ok`

**Introduced:** Wesker `dd87a62` 2026-11-11T15:21:46Z, "fix(#55): handing a test copies of its arguments is a measured
precondition, not an assumed one".

**Classification: correct.** Whether a test may be handed copies is measured (does it still pass on the original with
copies?), never assumed.

---

## 58. Wesker `mu_minus.stale_memory_standing` → `carry | reset | first`

**Introduced:** Wesker `6e5c7fa` 2026-11-11T15:10:21Z, "fix(#49): the stale wrapper's memory ends with the test that made it, in
both modes".

**Classification: correct.** A stale mutant's memory is bounded by the test that made it, in both modes, so a
stale-return's detectability is a fact about one test.

---

## 59. Wesker `action.progress_gap_notice`

**Introduced:** Wesker `a4424d1` 2026-11-11T15:03:47Z, "fix(#52): a progress line the run could not write is counted, and the
report says the log has a hole".

**Classification: correct.** A hole in the log is named, not silent.

---

## 60. Detective `process_state.module_restoration`

**Introduced:** Detective `e0ad9e4` 2026-11-11T15:03:02Z, "fix(#86): a top-level profile restores sys.path and evicts the project
modules it imported".

**Classification: correct.** At the OUTERMOST profile boundary, `sys.path` is restored and a project's modules are evicted
(each changed module gets its own code), so a later profile of another project cannot bind a predecessor's same-named
module, which was measured happening. This is the module-identity theme (B-instrument). It acts between profiles, not
between mutant evaluations (see B-control).

---

## 61. Wesker `action.stack_dump_owner` → `nested | owner`

**Introduced:** Wesker `2fbd029` 2026-10-25T21:20:18-04:00, "fix(#52): a test that calls the Action inside the measuring process
never silences the run's stall dump".

**Classification: correct as an operational guard; its root is B-instrument.** A process-wide owner marker, plus re-assertion
against a mutant of the arming code, keeps the stall dump alive. The cause is entry 7's: Wesker measures its own
`action.py` in the measuring process ("a mutant of the arming code, which lives in the measured file").

---

## 62. Detective `equivalence.speculative_refusal` → `abort | write_refused | effect_refused`

**Introduced:** Detective `157510e` 2026-10-25T18:51:03-04:00, "fix(#141): a call Detective runs on an input it invented cannot
change Detective's own process".

**Classification: correct; B-sandbox replaces the refusal with containment.**
- A speculative call must not perturb the instrument (lowered rlimits, a real `touch` outside the project). The effect
  is refused before it runs and recorded by the sink, so a target that swallows the refusal is refused anyway. The
  survivor is named by what the function does.
- Its "not closed" (threads, a child spawned under Wesker's write authority, effects CPython does not audit) is the
  boundary documentation entry 1 still owes.
- **For the build:** the effect side is OBSERVED (an audit hook records what the call actually did), while the read side
  (entry 34) is a DECLARED local scan. B-golden should observe reads the way this already observes effects.

---

## 63. Detective `audit.write_refused_standing` → `crash_detected | open`; `cli.write_refused_residual` → `open | detected | none`

**Introduced:** Detective `e341b25` 2026-10-25T17:45:25-04:00, "fix(#105): a write-refused survivor the suite detects is named with
the test that detects it, never handed back as a test to write".

**Classification: correct** (the honest pre-floor state entry 1's revert restored). It argues against the floor itself:
counting a refused survivor toward completeness "is a certificate claim over mutants whose value search never ran". Its
exit code follows B-exit (`1` until B-sandbox measures it).

---

## 64. Detective `audit.missing_line_standing` → `unexecuted | run_by_failing | run_by_errored | run_inadmissibly | unconsulted | reach_unobserved`

**Introduced:** Detective `fc87423` 2026-10-25T15:27:10-04:00, "fix(#139): a line only a failing test runs is unproven, never
\"uncovered\", and the report offers it no --input". `unconsulted` and `reach_unobserved` were added later (entries 48, 24).

**Classification: correct.** It splits a sign that made a false claim about EXECUTION. A line only a failing test runs is
unproven, not uncovered, and offering an `--input` for a line that already runs is wrong. The gap stays a gap (not
proven); only the claim and the remedy change.

---

## 65. Wesker `ci.unresolved_causes`; `ci.UNSCORED_ROLLUP`

**Introduced:** Wesker `fc661d0` 2026-10-25T14:47:21-04:00, "fix(#51): a mutant whose test's write was prevented is counted and named
by the rollup, and no unscored disposition can leave it unnamed".

**Classification: correct.** Every unscored disposition has an owner in one table, so none can leave the denominator
unnamed: the hand-maintained `if` chain was what dropped `write_outside_authority`. Every cause is listed, not just the
first. Under B-diverged, its `diverged → "unresolved"` row moves to the crash class.

---

## 66. Detective `audit.unresolved_gate_standing` (the founder's 2026-10-25 strict-gate ruling)

**Introduced:** Detective `01337aa` 2026-10-25T12:54:28-04:00, "fix(#80): the strict gate names every mutant with no verdict and
fails only on a cause the reader can fix".

**Classification: the founder's ruling, now refined by B-exit, with one CONFLICT for the founder.**
- `memory_floor` was entry 9's extension; B-exit settles it.
- `budget_floor` (diverged) moves to the crash class under B-diverged.
- **Conflict:** the 10-25 ruling calls a fired wall (`undetermined`) `machine_bound`, "named, never gating". B-exit maps a
  fired wall to `3` (more room, re-run). Under B-exit's precedence, a run with an undetermined mutant exits `3` even
  under plain `--check`, which is exactly the pipeline-reddening the 10-25 rule was written to avoid.
  - What differs since 10-25: Wesker #27's calibrated wall plus one retry (entry 21) has landed, so an undetermined
    mutant is now one that fired twice on a machine-relative bound.
  - B-count shrinks the cases only a wall can decide.

---

## 67. Detective `cli.load_failure_remedy` → `missing_module | no_package_context | import_failed | import_raised | unknown`; `converge.zero_survivor_standing` → `all_killed | some_unscored | none_scored`

**Introduced:** Detective `f2be333` 2026-10-25T12:42:40-04:00, "fix(#129): a load failure's Fix row names the repair its own error
names, and a pass that scored nothing never says every mutant was killed".

**Classification: correct.**
- A load failure's Fix row named "install the missing dependency" over EVERY load failure: a false cause ("a false cause
  is worse than silence"). Now it names the repair the error itself names, and an unrecorded error asserts no cause.
- A pass that scored nothing no longer says "every mutant killed".
- Minor: it classifies by matching the rendered error TEXT. The exception's type could be recorded at load and read
  directly.

**Founder's ruling on entry 66 (2026-11-13):** the conflict came from conflating two facts.
- A run-level cut (a spent deadline or budget) is about the MEASUREMENT: `3`.
- A per-mutant exceedance is about the MUTANT: a run difference, crash class, `0` named, by B-diverged's logic and
  NEGATIVE_SPECIFICATION Def. 1.4's monitorability scope.

On the residual: the per-mutant bound must reflect the actual computational effort spent trying to kill the mutant,
normalized to the hardware and load of the running conditions, never wall-clock on a shifting resource baseline
(B-effort). Entry 21's classification moves from "correct for what a wall is" to **not built to the thesis**: a wall is not
the verdict unit.

---

## 68. Wesker `monitoring.mutant_step_cap` → `armed | original_failed | original_undetermined | original_uncounted | unmeasured`; `original_step_observation`; `armed_wall_ms`

**Introduced:** Wesker `3ca7531` 2026-10-25T08:40:42-04:00, "feat(#27): the loop budget's pure decisions, calibrated and pinned".

**Classification: correct in principle; not built to B-effort.**
- **Correct:** the cap rests on the ORIGINAL's count on the SAME test under the SAME instrumentation, and only a counted
  pass is a basis ("a cap there would turn our instrumentation into a verdict"). That is effort relative to the
  original.
- **Not built to B-effort:**
  - every non-`armed` case (an original whose counted run met its wall, a test whose own instrumentation blocks ours, an
    uncounted pass) falls back to "wall-bound only";
  - `armed_wall_ms` converts the count into wall time with a fixed `STEP_ITERATION_US = 16.0` ("about 4x the
    efficiency-core p90"), one machine's figure. On hardware slower than that, the wall can still decide before the
    count.
- Under B-effort those cases use the other effort measures (the uncapped count; normalized CPU time), and the wall is
  only a no-progress detector (neither the count nor CPU time advancing). That removes the per-iteration hardware
  constant.
- The declared margins (`STEP_BUDGET_FACTOR = 32`, floor 10,000) define the bound and are named with the verdict.

---

## 69. Wesker `write_authority.write_authority_disposition` → `inside_authority | outside_authority | fresh_temp_entry | no_effect | unplaceable`

**Introduced:** Wesker `7c3d0d2` 2026-10-25T08:45:22-04:00, "fix: a test run against a mutant cannot write outside its write
authority (Detective #105)".

**Classification: correct containment; the remedy's attribution is unmeasured (entry 52's shape).**
- **Correct:**
  - a test run against a mutant may write only inside its authority (the session's pytest basetemp, entries this
    process created exclusively in the system temp dir, devices);
  - an attempt outside is refused before it lands, and the RECORD is read after the run, so a swallowed guard cannot
    undo it;
  - the mutant gets no verdict, because "a run's outcome after a prevented write is the GUARD's" (a kill would "score
    containment as detection").
- **Unmeasured attribution:**
  - the strict gate's remedy for `write_outside_authority` is "keep the test's writes inside its temporary directory"
    (`01337aa`). But in this commit's own minimal fixture the test KEPT its paths under `tmp_path`; the MUTANT (a SWAP)
    wrote into the root.
  - Two cases share one sign:
    - (i) the test itself writes outside its authority: the test's remedy, `2`;
    - (ii) only the mutant does: the mutant's own distinguishing behaviour, to be measured in B-sandbox's contained run.
  - They are distinguishable by OBSERVING (record-only) the original's writes on the same test. "The baseline and the
    original-control run are never armed", so it is not made.

**Build item (B-write):** the original's writes on the same test are observed (record-only). A write refusal is the
test's (`2`) only when the original also writes outside its authority. Otherwise it is the mutant's behaviour, measured
contained (B-sandbox).

---

## 70. Detective `rewrite.receipt_baseline_standing` → `valid | floor_failing | incomplete | proof_not_passed | unfrozen | policy_unestablished`

**Introduced:** Detective `ffdd41c` 2026-10-25T09:14:07-04:00, "fix(#114): a receipt that cannot be a baseline says why, and a floor
stop no longer claims a written suite".

**Classification: the split is correct; its exit code follows B-exit.**
- Six causes that shared one ABSTAIN and a FALSE cause ("old vs new could not be compared") now each have their own
  sentence, ordered by which remedy must come first.
- converge no longer claims a written suite when nothing was written.
- It keeps every cause at exit `3` ("re-run") so CI branching does not change, including `floor_failing`, where the
  commit says "re-running cannot help". By B-exit (founder's ruling), a failing floor's remedy is the suite's or the
  code's: `1`. Each receipt cause takes its owner's code.

---

## 71. Detective `rewrite.receipt_proof_status` → `passed | unverified | floor_failing`; `rewrite.abstain_reason`; `validity.holder_names`

**Introduced:** Detective `8049510` 2026-10-25T11:11:13-04:00 (a Sonar refactor; rendered sentences byte-identical).

**Classification: correct.** `floor_failing` comes first, so a failing floor is never folded into "passed".

---

## 72. Detective `audit.baseline_failure_disposition` → `failing | errored | untyped | not_failing`; `audit.function_errored_tests`

**Introduced:** Detective `ddbd7c2` 2026-10-25T08:29:16-04:00, "fix(Wesker#17): audit names an errored test apart, never
\"failing\", and the strict gate never passes it as measured". `untyped` was added by `99a6dcb` (entry 22).

**Classification: correct.**
- One table replaces two derivations of one fact, which disagreed (COMMUNICATING_DETERMINISM §9.8: "drift with a delay
  fuse").
- An errored test (its setup or teardown failed) is never asked "is the TEST's expectation wrong?", and it is absent
  evidence, never clean: the strict gate counts it. That is B-exit's `2` (the world: a broken fixture).

---

## 73. Wesker `engine.baseline_failure_standing` → `wrong_expectation | not_an_expectation | not_failing`

**Introduced:** Wesker `bb59488` 2026-10-25T08:20:07-04:00, "fix(#17): failing_tests names a wrong expectation by the typed baseline
outcome, never the run code alone".

**Classification: correct.** `failing_tests` names a test only for a wrong expectation (an `AssertionError` in the call
phase, typed `failed`), by consuming the typed outcome instead of re-deriving a narrower proxy (failure mode 2). A
setup-phase `AssertionError` is accused of nothing and earns no kill. A call-phase non-assertion exception is not named
here; Detective's `baseline_failure_disposition` names it from the typed outcome (entry 72).

---

## 74. Detective `cli._unmeasured_clause`

**Introduced:** Detective `fcd3348` 2026-10-25T11:11:42-04:00, "fix(Wesker#17): the gate's warning names an errored fixture as itself,
never as unclassified survivors".

**Classification: correct.** The gate warning named "unclassified survivors" over a run whose only cause was an errored
fixture, a false cause. Each present cause is now rendered in its own words.

---

## 75. Detective `module_identity.module_identity_name` → `current | namespace | no_package_context`; `namespace_candidates`; `relative_import_level`

**Introduced:** Detective `5efbfe0` 2026-10-25T08:26:05-04:00, "fix(#129): name a namespace module with relative imports by its
package, in every consumer".

**Classification: a correct repair, built on declaration.**
- **Fixed:** a namespace module with relative imports was named so that it could never load, and the reader was told to
  install a dependency.
- **Built on declaration:**
  - the fix KEEPS three derivations of one fact, a module's dotted name (routing, the regime report and generated
    import line, the loader), reconciled by one override where a name cannot work;
  - entry 8's loader adds a fourth (a name from the `sys.path` entry that contains the file);
  - it rejected "the name the tests import" as suite-scale reading (§11). But the live session already records that
    OBSERVED identity, at no extra cost, in the manifest's `module_origins` (dotted name → file).

**Build item (B-identity):** a module's identity is the name the session observed it imported under (`module_origins`).
One static derivation, used only where nothing imported it, replaces the four.

---

## 76. Detective `validity.not_entered_reasons`, `unscored_record_reason`, `measurement_cut_kind` → `none | reach_gap | repair`

**Introduced:** Detective `432bb34` 2026-10-25T05:12:54-04:00, "fix(#77): a not-entered mutant is rendered under the cause Wesker named,
with that cause's repair".

**Classification: correct as it now stands.**
- Each of Wesker's not-entered causes has its own cut reason and repair, consumed instead of thrown away at the adapter
  (failure mode 2).
- Where the original is held travels with the cause, and a holder scan that stopped early is never read as "no holder".
- The other survivors are classified beside a not-entered one.
- Robust mode later made `decorator_wrapper` and `captured_at_import` measurable under `--isolated`, and the sentences
  were updated to say so ("a floor of the in-process measurement … `--isolated` measures it").

---

## 77. Detective `audit.function_test_suite`, `function_failing_tests`; `cli.converge_exit_code`; `decompose_apply.proof_basis_selector` → `nodeid | by_name | none`

**Introduced:** Detective `75dd394` 2026-10-25T04:32:52-04:00, "fix(#114): converge stops before writing when a test that reaches the
function fails".

**Classification:**
- **Correct:** converge stops before writing over a failing floor (it used to write characterization tests pinning
  behaviour the intent test says is wrong). Both verbs read ONE derivation (`function_failing_tests`). The certificate
  records `floor_failing`, so `plan` never reads an older `complete` over it.
- **`converge_exit_code`** maps one code per STANDING: `3` for stale/ungateable/unverified, `1` for `floor_failing`,
  `0` for complete and incomplete. `floor_failing → 1` agrees with B-exit. But:
  - `ungateable` has many causes with different owners (a load failure `2`, a cut `3`, a step-budget stop crash class
    under B-diverged);
  - `incomplete → 0` exits clean over witnessed gaps whose remedy is the reader's (`--input`, a test): `1` under B-exit.
  - B-exit's per-cause derivation replaces it.
- **`proof_basis_selector`'s `by_name`** keeps the misattributing rule this commit describes as a fallback. An id pytest
  cannot select exactly (legacy, unknown origin, display-disambiguated, a bare name) is verified by running every file
  that defines that bare name, which can include unrelated failures, or a different test of the same name.

**Build item:** B-identity widens: test ids are resolved to the session's COLLECTED node ids (observed). A certificate
is never verified by bare name, and an id that cannot be resolved is named as unverifiable rather than approximated.
B-exit absorbs `converge_exit_code`.

---

## 78. Detective `validity.classification_standing` → `classify | classify_beside_unresolved | blocked`; `cli.universe_tail` → `exhaustive | truncated | greedy_floor | exhaustive_unresolved`

**Introduced:** Detective `729d88e` 2026-10-25T04:21:19-04:00, "fix(#80, #126): a mutant with no verdict is named per mutant, never a cut
that blocks every survivor".

**Classification: correct, with its conservative step-budget/wall handling superseded.**
- A per-mutant no-verdict is named on its own and no longer blocks classifying unrelated survivors. Only a run-level or
  unrecognised reason blocks.
- An unknown unscored disposition is named even beside known reasons.
- The universe line reads the same cut reasons the verdict rests on.
- `classify_beside_unresolved` withholds the certificate for `step_budget_exceeded` / `mutant_wall_undetermined`. Under
  B-diverged and B-effort an exceedance is a run difference (crash class), and the certificate is issued modulo it,
  named.

---

## 79. Wesker `engine.converged_coverage_depth` → `cut | profiled | converged | sampled`; `ci.unresolved_cause` → `undetermined | diverged | resolved`

**Introduced:** Wesker `204a760` 2026-10-25T04:21:10-04:00, "fix(#27): a mutant with no verdict is evaluated, not a cut — and the badge
refuses it under its own name".

**Classification: correct, with its conservative handling superseded.**
- DEPTH (was every mutant evaluated?) and ADMISSION (did each reach a verdict?) are separate facts with separate owners.
  `cut` is only for a run that stopped short, where a narrower proxy (`coverage_depth == "cut"`) used to decide
  admission.
- Its own "not closed" asks whether a deterministic diverged mutant should still refuse the badge. The founder's
  B-diverged ruling answers it: crash class.

---

## 80. Wesker `engine.form_b_output_modes` (μ⁻ Form B as source; the `stale` and raise-swallow operators)

**Introduced:** Wesker `c20ad75` 2026-10-25T05:10:24-04:00, "feat(#44): μ⁻ Form B gains stale and raise-swallow; yield mutants reach the
isolated worker".

**Classification: correct.** A Form B mutant is SOURCE: the target's own definition with the mutation applied innermost.
So every evaluator (in-process, the isolated worker, the equivalence check, TCE) builds the same mutant. The yield
mutants survived in isolation only because the worker installed the original. The operators are NEGATIVE_SPECIFICATION
Def. 11.8 (i) `stale` and (viii) `raise`.

---

## 81. Detective `rewrite.replay_selection` → `nodes | files | none`

**Introduced:** Detective `edc872f` 2026-10-25T05:07:57-04:00, "fix(#114): verify-rewrite replays the receipt's exact node ids, never the
whole file".

**Classification: correct.** verify-rewrite replays the receipt's exact node basis (the verification's own collection,
one derivation), never files found by a killer's bare name, which had accused a behaviour-PRESERVING rewrite. The `files`
fallback for a pre-#58 receipt is entry 77's approximation, covered by B-identity: such a receipt is named unverifiable,
not replayed by file.

---

## 82. Detective `cli.universe_carry` → `carry | static | cannot_reproduce`

**Introduced:** Detective `2253c2b` 2026-10-25T04:13:14-04:00, "fix(#115): every printed command carries the run's universe, or is not
printed".

**Classification: correct.** One record (`UniverseOptions`) and one decision, made against the printed verb's OWN parser:
every printed command carries the run's universe-defining options, or it is not printed. This is B-universe's principle,
already built for commands.

---

## 83. Detective `doctor.order_remedy` → `converge_target | converge_region | reread | no_function`

**Introduced:** Detective `549e075` 2026-10-25T03:52:16-04:00, "fix(#111): doctor's ordering remedy names a function converge accepts".

**Classification: correct.** The remedy is a command converge accepts, or a sentence when no function exists. The facts
that close the loop are measured through a path's regions and read from the store converge actually writes, so following
the advice no longer loops.

---

## 84. Detective `cli.flag_id_admission` → `look_up | no_mutant_id | needs_two_sign`

**Introduced:** Detective `974a039` 2026-10-25T03:45:24-04:00, "fix(#128): flag names the policy when an id exists only under --two-sign".

**Classification: correct.** An `OUTPUT_` id under the one-sign policy is refused BY POLICY, before any profile (the id's
category decides it), instead of "no surviving mutant", which blamed the mutant. An empty id is refused as missing, not
looked up.

---

## 85. Detective `cli.marked_cut`

**Introduced:** Detective `08558cc` 2026-10-25T03:39:08-04:00, "fix(#125): a WRITE TEST ask prints every value it asks you to pin whole".

**Classification: correct.** Values the reader is told to type are never cut, and prose cuts say what they dropped. Two
different witnesses no longer collapse into one item because their printed text shared a prefix.

---

## 86. Wesker `action.stack_dump_setting` → `armed | off | invalid`

**Introduced:** Wesker `9362bc5` 2026-10-25T03:18:48-04:00, "fix(#29): a stalled badge run dumps every thread's stack and ends within a
liveness bound".

**Classification: correct** (operational: a stall leaves evidence; an invalid setting is refused, not ignored).

---

## 87. Detective `audit.removal_measurement_state` → `unverified | needed | redundant`

**Introduced:** Detective `09aa3a4` 2026-10-24T00:04:28-04:00, "fix(#133): checkpoint the integrated evidence-flow repair wave" (committed
without gates at the owner's request; its evidence is the recorded R5 receipt).

**Classification: correct.** An inadmissible measurement reads `unverified` and keeps the candidate, never `redundant`
("an empty needed set alone proves nothing"). Its `redundant` still inherits entry 24's gap (need is computed without
unobserved reach), covered by B-redundant.

---

**The 2026-10-25 wave is complete (entries 61–87).**

---

## 88. Wesker `engine.measurement_entry_disposition` → `begin | nested_measurement`

**Introduced:** Wesker `daad6cf` 2026-10-23T23:16:49-04:00, "fix(#32): own monitoring observations and retain unresolved execution facts".

**Classification: correct.**
- A measurement may not begin inside another measurement.
- Monitoring hooks are OWNED rather than raw event masks, so same-event subscribers coordinate.
- An observation failure refuses evidence, and "a timeout is not a kill".
- Its "explicit step exceedance is budget-relative and unscored" is superseded by B-diverged and B-effort (crash class).

---

## 89. Detective `cli.supplied_ask_disposition` → `repeat | progress | not_applicable`

**Introduced:** Detective `9c1276b` 2026-10-08T19:49:18-04:00, "feat: the record the line reads, corrected".

**Classification: correct, per the founder's founding-prompt rulings** (SquishOS FOUNDING_PROMPTS [18]–[22]: Detective
establishes the order and ends loops itself; audit is the line's setup, never an endpoint).
- A loop ends on the first repeat of an ask a supplied value did not change, decided from the ask itself.
- The witness test comes from converge's own writer (one derivation).
- A render failure is named apart from a decline.

---

## 90. Detective `cli.converge_record_code`, `converge_step`, `audit_step`, `regime_step`, `doctor_axis_code`

**Introduced:** Detective `383e54c` 2026-10-08T13:41:12-04:00, "feat: one decision record per invocation".

**Classification: correct** (COMMUNICATING_DETERMINISM §9.8, one reading).
- One decision record per invocation, computed where the result is held and read by the page, `--json` and the ledger
  alike.
- An unknown code is `unknown`, "never a move by fall-through".
- An axis not asked for is `not_read`, never its clean code.

---

## 91. Detective `audit.removal_safety` → `removable | retained_for | reach_unobserved | reach_not_reproduced | reach_unmeasured | reach_over_budget`; `probe_reach_status`; `removal_gate`; `removal_after_reading`; `engine.session_baseline_scope`; `suite_edit.removal_disposition` and the removal helpers

**Introduced:** Detective `4eded8b` 2026-10-03T19:51:53-04:00 (#103).

**Classification: correct in design; the removal act inherits entry 24's gap.**
- **Correct:**
  - a deletion candidate is re-run alone, and EVERY function it executes is consulted, so a test redundant for the
    target but the only one reaching a distant `h` is kept (the measured defect);
  - each refusal cause has its own code and remedy;
  - an unresolved target refuses deletion;
  - the after-reading is measured;
  - `removal_disposition` keeps parametrized rows and ambiguous ids.
- **Gap (by reading):**
  - the probe's reach is `probe_reach_status(raised, item_status)`: `known` whenever the candidate passed alone;
  - the trace's reach qualification (a thread it started outlived it, a subprocess, a pre-existing thread, a failed
    observation: entry 36) is not an input;
  - so a candidate whose probe passed but whose reach was only partly observed reads `known`, the functions it executed
    are under-counted, and it can read `removable`;
  - `removal_safety` predates the reach codes and was never wired to them;
  - entry 24's finding therefore reaches the removal ACT, not only the redundancy sign.

**Build item:** B-redundant widens: `removal_safety` consumes the probe trace's reach qualification. Anything but
`complete` keeps the candidate, named by its cause.

---

## 92. Detective `engine.codomain_source` → `not_needed | carried | harvest_consulted`

**Introduced:** Detective `d9e3fb4` 2026-10-02T04:52:55Z, "fix(#92): the observed codomain travels with the verdict".

**Classification: correct.**
- The observed codomain travels with the verdict (one derivation), so a warm run does not re-harvest over the whole
  collection.
- "Empty is an observation; absent is not": absence never becomes an empty frozenset, which would drop the
  type-conditional survivors.
- A missing codomain is harvested only over the tests `profile` would consult (one function's scope).

---

## 93. Wesker `engine.baseline_reach` → `reached | unreached | unknown`; `engine.not_entered_cause`

**Introduced:** Wesker `7176e9a` 2026-10-02T04:44:28Z, "feat(#18): a mutant that was installed but never entered names WHY".

**Classification: correct.** A not-entered mutant's cause is decided from OBSERVED facts, not from import syntax:
- reach: did a test that actually RAN execute the function? `unknown` when nothing was traced or a trace was cut,
  because "vacuous is not evidence";
- the holder: what reference the install cannot reach.

---

## 94. Detective `cli.residual_done_basis`, `residual_done_why`; `engine.boundary_probe_gate`; `equivalence.boundary_probe_values`

**Introduced:** Detective `cdb4f4d` 2026-10-02T04:38:52Z, "fix(#71): boundary probes reach the residual …, and `modulo N` no longer claims a
frontier it did not establish".

**Classification: correct** (KNOWABILITY §10).
- The old DONE said "Leave them; they are not a gap" over a residual that was only search budget.
- Now an unprobed residual says it may be budget and names the inputs that would test it, and a probed one says a
  bounded search is still not a proof.
- `flag` is offered only for candidate-equivalents, never crash-only.
- Probes are positive-only, and a probe witness overturns a flag (proof outranks judgement).

---

## 95. Wesker `engine.attribution_standing` → `barred | unscreened | usable`; `engine.mutant_scope_route`

**Introduced:** Wesker `87ebdd3` 2026-10-02T04:33:06Z, "fix(#31): the whole-pool fallback runs only baseline-screened tests".

**Classification: correct.** It splits a truthy check that merged two facts. "Usable" meant "not KNOWN to fail", so a
test never baseline-screened could be credited with a kill while failing on the original. `unscreened` now runs
against no mutant until screened. The scope fallback's cause is named and travels with the survivor.

---

## 96. Wesker `engine.nested_acquire_disposition` → `acquire | reentrant | nested_measurement`

**Introduced:** Wesker `b2d790c` 2026-10-02T04:26:50Z, "fix(#28): a test that runs the engine inside a held evaluation is refused by name".

**Classification: correct; root B-instrument.**
- A test that runs the engine inside a held evaluation is refused by name, never waited into. Waiting produced a false
  timeout kill and an orphaned lock.
- The refusal is recorded on the worker before the raise, so a swallowed exception cannot unwrite it.
- Barring such a test from attribution is refused, because that would make "a limit of this regime" a claim about the
  suite.
- The cause is the instrument sharing a process with the target (Wesker measuring Wesker in-process).

---

## 97. Detective `engine.routing_outcome` → `routed | unrouted | routing_failed`

**Introduced:** Detective `08966ba` 2026-10-02T04:18:41Z, "fix(#91): a routing failure is a named cut that runs nothing, never the whole
collection".

**Classification: correct, per the founder's 2026-09-05 ruling** (routing is the APPLICABILITY BOUND, the set of tests a run
may consult for one function, not an optimisation). A routing failure silently degraded to "run the whole collection",
with a gateable, cacheable verdict. It is now a named cut that runs nothing.

---

## 98. Detective `equivalence.nonfinite_float_spelling`, `float_spelling`

**Introduced:** Detective `6196613` 2026-10-02T04:06:52Z, "fix(#78): `nan`, `inf` … are input spellings in every module, and everything
Detective prints parses".

**Classification: correct** (writer and reader paired by one parser).
- A bare `nan` was refused on input, broke generated tests at import, and silently vanished from golden capture.
- Reserved spellings are folded to constants BEFORE the unchanged grammar gate, so no callable is added to a surface
  whose value is that nothing is callable.

---

## 99. Wesker `trace_evidence.baseline_outcome` → `passed | failed | error | untyped`; `item_run_status`

**Introduced:** Wesker `d8c228e` 2026-10-02T03:56:47Z, "fix(#17): skipped, xfailed and errored baselines are typed and never proof; child-thread
reach is observed, not denied".

**Classification: correct.**
- Skipped, xfailed and errored baselines are typed and never proof (an xfail test used to close lines in the
  admissible ledger).
- Child-thread reach errs on the safe side: only threads started during the run are traced, never all threads, which
  would credit a leaked runaway's lines to the traced test (a false POSITIVE in the proof ledger). A thread alive at
  the end marks the row `incomplete_thread`.
- What a thread runs after the test returns cannot change that test's kill, so incompleteness qualifies only the
  ledger's absences.

---

## 100. Wesker `monitoring.step_cap`, `step_budget_verdict` → `unbounded | within | exceeded`

**Introduced:** Wesker `a24171e` 2026-09-26T20:12:54-04:00, "feat: the one owner of sys.monitoring, and a deterministic step budget".

**Classification: correct, and the origin of B-effort's principle.**
- Wesker scored a WALL-CLOCK timeout as a kill, "so a verdict can depend on how busy the machine was". A count is the
  same on every machine at every load, so exceeding it is evidence.
- Its citation, "DETERMINISTIC_SICP law 6", HOLDS through the section the law points to: §7, "The Budget Observable —
  efficiency without wall-clock", opens "Determinism is the product; wall-clock is noise … deterministic, countable
  budgets". It is written for efficiency claims and transferred legitimately to liveness. It is also B-effort's theory
  warrant.

---

## 101. Detective `absorption.absorption_disposition`

**Introduced:** Detective `824b23f` 2026-09-26T15:29:59-04:00, "feat: invariant 7 as a standing guard".

**Classification: correct.** COMMUNICATING_DETERMINISM §9.7 as a guard: every name a defaulted `getattr` reads must be
declared, so a rename fails loudly. Entry 26's 76 open fault-flag reads are the unfinished half (B-faults).

---

## 102. Detective `cli.plugin_presence` → `unnamed | absent | present`

**Introduced:** Detective `84c304f` 2026-09-26T15:22:19-04:00, "fix: the live-session warning asks the interpreter before telling anyone to install a
plugin".

**Classification: correct.** It sent the reader to install `pytest-asyncio` while that plugin was installed and was the one
raising: a false cause. The interpreter is now asked. The remedy wording for a present plugin was later settled by the
founder's "disclose, never disable" (entry 28).

---

## 103. Detective `distinction.distinction_disposition` → `phantom_code | collapse_declared | collapse_stale | collapses | …`

**Introduced:** Detective `d812775` 2026-09-26T15:06:40-04:00, "feat: invariant 3 as a standing guard".

**Classification: correct.** COMMUNICATING_DETERMINISM §3.2/§9.3 as a guard: every consumer distinguishes a decision's
codes, or a reason says why it collapses them; a comparison against a code the decision never returns is drift.

---

## 104. Detective `capture.profile_hook_disposition` → `install | install_and_restore | foreign_unrestorable`

**Introduced:** Detective `2c40ebc` 2026-09-26T14:37:12-04:00.

**Classification: correct.** The harvest never takes a C-level profiler's hook it cannot hand back. It declines and says
why, so "a profiler holds the hook" never reads as "no test reaches this function".

---

## 105. Detective `writer.numeric_backend_name`

**Introduced:** Detective `6e7c2a4` 2026-09-26T14:23:11-04:00.

**Classification: correct.** A decision over the source text was split from a fact about the process (the loaded numpy
version). The golden that had pinned process state, making the suite order-dependent, was removed rather than
regenerated. The general detector gap it flagged for the founder was closed by `cf8c2d5` (entry 34; B-golden).

---

## 106. Detective `trial_journal.trial_recovery_disposition` → `already_restored | restore | diverged`

**Introduced:** Detective `6b8fa2e` 2026-09-26T13:20:21-04:00, "fix: a decompose trial can never be left in the user's source".

**Classification: correct.**
- A trial written into the user's own source is journaled BEFORE the write, so even a hard kill is recoverable.
- `diverged` (edited since) touches nothing and keeps the journal.
- A second trial over an unresolved journal refuses rather than overwrite the only copy of the original.

---

## 107. Detective `atomic_store.store_read_disposition` → `absent | unreadable | corrupt | readable`; `store_write_disposition`

**Introduced:** Detective `bcc433a` 2026-09-26T13:01:45-04:00, "fix: one reader for every durable store — unreadable is not empty".

**Classification: correct.** All seven stores answered absent, unreadable and corrupt alike with `{}`, and the next save
wrote `{}` back: a silent loss of a hand-edited store, or of a person's `inputs.json`. Now an unreadable store refuses
writes, and a corrupt one is moved aside before anything is written.

---

## 108. Wesker `engine.boundary_input_rows` (and, found through it, Wesker's effective kill rate)

**Introduced:** Wesker `ad386de` 2026-09-13T20:59:11-04:00, "fix: the equivalence probe fed one value to every position, so swap mutants read as equivalent".

**Classification:**
- **`boundary_input_rows`: correct.** For three or more parameters the probe fed one value to every position, so
  `pow(a, c)` and its SWAP agreed everywhere and the mutant read equivalent. Rotations now make every pair of positions
  differ in some row.
- **Found through it (by reading current code):**
  - **Wesker's effective kill rate drops CANDIDATE-equivalents from its denominator without naming them.**
    - A survivor `check_equivalent`'s probe could not distinguish is marked `result.equivalent`, counted in
      `total_equivalent` (the code's own comment: it "may be a FALSE equivalent").
    - `effective_kill_pct = killed / (total − equivalent)` (`engine.py:578`).
    - KNOWABILITY §10: an unsuccessful search never resolves an equivalence, and a result modulo candidates is
      conditional and weaker. Here it is presented without the "modulo".
  - **The empty case:** the engine returns `100` when the effective denominator is empty (entry 6's lead, confirmed);
    the shard merge (entry 20) computes the same rate with `max(…, 1)` and returns `0`. One number, two derivations,
    disagreeing on exactly the empty case; both render absence as a value.
  - **Engine identity in the cache:** its own "not changed" note says a cached verdict computed with the old rows "is
    served until the Wesker version moves". The cache's engine identity is a version LABEL, not the engine's code.

**Build items:**
- B-classes extends to Wesker: the kill rate excludes only PROVEN equivalences; a candidate exclusion is named "modulo N
  candidates"; an empty denominator is "nothing measured", with one derivation shared by the engine, the rollup and the
  merge.
- B-cache widens: the engine identity in a key is a digest of the engine's code, not its version string.

---

## 109. Detective `rewrite.order_evidence_standing` → `clear | baseline_order_withheld | order_census_unavailable | unrecorded`

**Introduced:** Detective `1667ea3` 2026-09-11T19:55:15-04:00, "fix: unasked argument-order questions reach the verdict, and absence stops reading as zero".

**Classification: correct.**
- A withheld argument-order question can no longer yield PRESERVED (a transposition the budget never asked about had
  returned PRESERVED). Only `clear` supports preservation.
- Its position is right: below the CHANGED branch, because a direct observation of a difference outranks an inference
  about baseline quality.
- The same argument for the existing `receipt_valid` causes was left alone by the founder and recorded as an
  `xfail(strict=True)` open question (the suite's one XFAIL). It is a standing founder hold, not reopened here.

---

## 110. Detective `converge.swap_budget_disclosure` → `not_budgeted | budgeted_partial | budgeted_none | unavailable`

**Introduced:** Detective `445e585` 2026-09-11T19:07:20-04:00, "feat: Detective reads the argument-order budget and says what it withheld".

**Classification: correct.** Detective consumed `operator_census` in zero places, so a run that withheld argument-order
questions produced a certificate byte-identical to one that asked them all ("absence of evidence … wearing the costume
of evidence of absence"). The certificate stands for the universe the policy asked, with the withheld count disclosed;
`budgeted_none` is kept apart from partial. Entry 109 then keeps a withheld pair from supporting PRESERVED.

---

## 111. Detective `rewrite.policy_identity` → `match | unversioned | unrecorded | moved`

**Introduced:** Detective `fe4d3a5` 2026-09-11T18:19:30-04:00, "feat(#37): a receipt is bound to the QUESTIONS it was measured under".

**Classification: correct.** A receipt's `policy_id` was written and never read, so a receipt from one policy could be
verified by an engine asking a different set of questions. It is now bound to its policy, and each way of being unable
to compare has its own code.

---

## 112. Wesker `swap_plan.swap_pairs`, `swap_plan`, `swap_label`

**Introduced:** Wesker `66e4374` 2026-09-11T17:41:15-04:00, "feat: the argument-order plan — every pair, nearest first, under a hard budget".

**Classification: correct.** Every pair of argument positions is its own question, because "coverage has to count what a KILL
proves": catching a rotation does not pin the pairs it moves. A hard per-call-site budget of 10 (every pair up to five
arguments), nearest first. A withheld pair is counted and disclosed, "never read as verified".

---

## 113. Wesker `engine.execution_lock_disposition` → `acquired | free_but_unacquired | orphaned | held_by_live_thread`; `engine.parse_lock_owner`

**Introduced:** Wesker `7c212fa` 2026-09-10T18:42:33-04:00 and `4c07cb8` 2026-09-10T21:46:17-04:00 (#19).

**Classification: correct.** An execution lock owned by a dead thread hung converge forever, and a cooperative deadline cannot
fire in a stopped thread. The orphan is detected from TWO independent channels (the owner record, and the lock's repr),
because the thread dies in the window before the record is written. The root (an injection landing on a thread inside
the measuring process) is B-instrument's.

---

## 114. Detective `cli.lock_refusal_route` → `retry_fresh_process | retry_isolated | refuse_no_isolated_mode | unknown_disposition | report_defect`

**Introduced:** Detective `8b02a33` 2026-09-10T21:46:38-04:00 (#19).

**Classification: correct.** Each refusal routes to a remedy that changes the outcome: an orphan needs a fresh process,
contention needs isolation, a verb with no isolated mode is never told to use one, and an unknown state prescribes
nothing. Exit codes per B-exit.

---

## 115. Detective `characterization.golden_observation_scope` → `platform_independent | platform_specific`; `float_bearing`; `observation_stamp`

**Introduced:** Detective `1440805` 2026-09-09T21:06:40-04:00, "feat(#70): a golden of a BLAS result is a platform-specific observation, and now says so".

**Classification: correct per the founder's 2026-09-09 ruling ("scope the claim, do not weaken it"); its scope signal is
declared.**
- A float golden from a numeric backend stays exact and records that it is a platform-specific observation. The commit
  names the shape: "corroborated twice … ON ONE MACHINE … nothing recording that the subspace was a subspace."
- **Declared, not observed:** the scope is decided from the TARGET'S OWN imports (`numeric_backend_for(target_source)`).
  A target whose helper calls numpy produces a BLAS float golden that is NOT stamped. That is the local-scan limit of
  entry 34.

**Build item:** folded into B-golden: a golden's observation scope (platform-specific or not) is decided from what the
capture call actually executed (a numeric backend reached at any depth), not from the target's imports.

---

## 116. Detective `cli.universe_claim`, `regime_outcome`, `decompose_apply.decompose_outcome`

**Introduced:** Detective `ca2d7d8` 2026-09-09T20:27:16-04:00 (W1, outcome propagation).

**Classification: correct.** It sets a criterion for when the ledger records a verb's named ending: the ending is not
recoverable from the exit code, AND the verb issues an instruction an operator would repeat. That records the outcome
exactly where exit codes collide: decompose's `proof_cut` (re-run) and `preservation_unproven` (supply an input) share
exit 3 with opposite remedies, a COMMUNICATING_DETERMINISM §3.1 row. Under B-exit those two also differ by exit code.

---

## 117. Detective `cli.no_tests_attribution` → `absent_tests | silent | cause_below`

**Introduced:** Detective `94b43a7` 2026-09-09T20:09:44-04:00.

**Classification: correct**: COMMUNICATING_DETERMINISM §3.1's FIRST row, found live. `diagnose` reported a module that
will not import as "⚠ NO tests — the counts above reflect ABSENT tests" and sent the reader to write tests. Diagnose never
ran the step where a load failure is discovered, and `ScopeMap` had no field to carry it.

---

## 118. Detective `consumption.consumption_disposition`; `declares_pinned_decision`

**Introduced:** Detective `29172d1` 2026-09-09T19:23:20-04:00.

**Classification: correct** (the guard behind failure mode 2). A pinned decision (`reproducibility_verdict`) was
re-implemented inline with zero production callers, and its intent test guarded the orphan. This is also the predicate
this audit's inventory uses.

---

## 119. Detective `ledger.state_basis` → `cheap | escalate_exact`; `ledger.suite_state_comparison`; `doctor.same_recorded_state`

**Introduced:** Detective `354d8c3` 2026-09-09T16:35:45-04:00; wired by `0e2591a` 2026-09-09T19:02:02-04:00.

**Classification: correct, per the founder's 2026-09-09 ruling** ("cheap with fallback triggered when the situation knowably
calls for it").
- The cheap digest is exact in one direction only ("changed" can be a `touch`), so the exact digest is read only when the
  same command repeats and the cheap one says the state moved, where a spiral would hide.
- `0e2591a` found the escalation with zero production callers, and named why: "Built: `state_basis`" was true of the
  decision and silent about the escalation, two facts collapsed in a STATUS VOCABULARY. That is a COMMUNICATING_DETERMINISM
  §3.1 row.

---

## 120. Detective `doctor.process_disposition` → `clear | ground_moved | spiral | order | repeat_no_change`; `doctor.mix_product`

**Introduced:** Detective `bdda854` 2026-09-09T17:15:53-04:00 (doctor's RED axis).

**Classification: correct.** `ground_moved` outranks everything (a comparison across changed ground compares different
things), then a spiral named by its outcome ("you got `fix_load` each time"), then order. An identical re-run is named but
is not a spiral.

---

## 121. Detective `cli.diagnose_next_action`; `cli.audit_next_action` (the ladders)

**Introduced:** Detective `104894c` 2026-09-09T17:03:35-04:00. Their current codes are classified across entries 9, 18, 24, 30,
40 and 44. Changes are carried by B-classes (`flag_equivalents` for a crash-only residual), B-diverged (`done_divergent`)
and B-exit.

---

## 122. Detective `doctor.command_setup_fault`; `doctor.signpost_disposition`; `doctor.setup_disposition`; `doctor.taste_disposition`

**Introduced:** Detective `7826a24` (2026-09-09T12:39:58-04:00), `7fe9869` (13:21:36), `b7af079` (13:48:38): doctor's GREEN and
YELLOW axes and the signpost.

**Classification: correct.**
- A fixed precedence lattice: GREEN > RED > YELLOW.
- `unknown_herb` is NAMED, never admitted by fall-through.
- `clear` ("we looked and nothing caps converge") is kept apart from `nothing_to_read`.
- Survey's own ranking is consumed, not restated, and a test holds the two vocabularies equal.
- The signpost goes only on the static taste verbs that never resolve the regime, not as a second voice on verbs that
  already refuse.
- Doctor never speaks about the code, never writes, never gates.

---

## 123. Detective `certificates.certificate_cut_reasons` (and `measurement_invalid`)

**Introduced:** Detective `41b62c9` 2026-09-08T23:07:31-04:00, "fix(§MI): an invalid measurement is a RECORD, not an absence".

**Classification: correct**: COMMUNICATING_DETERMINISM §4's `measurement_invalid` made real.
- Ungateable and stale certificates had fallen into absence codes ("no certificate ever", "re-converge to find out"). Both
  were false: a certificate exists, and its answer is recorded.
- It also corrects a filing made by reading a field's NAME instead of its contract.

---

## 124. Detective `call_sites.usage_evidence_class` → `resolved | unresolved_object | none`

**Introduced:** Detective `481b7b3` 2026-09-08T17:55:46-04:00, "fix(R4): \"unresolved\" is a third answer, not a shade of silence".

**Classification: correct.** Removing an unsound type inference was right; sending the parameter to silence was the
regression. "We cannot resolve this" and "there is nothing here" are different answers.

---

## 125. Detective `cli.line_gap_rationale` → `every_killable_dead | classification_incomplete | killable_remain`; `line_gap_why`

**Introduced:** Detective `b835603` 2026-09-08T15:25:16-04:00 (R2: derive the Why instead of asserting it).

**Classification: correct.**
- "Every killable mutant is already dead" was printed two rows below "⚠ unclassified 27 — the search could not run", in
  the same report. It is now derived.
- "No input distinguishes them" (a claim about ALL inputs from a bounded search) became "the search found no
  distinguishing input" (KNOWABILITY §10's scoping).

---

## 126. Wesker `isolation.isolated_test_selection` → `unavailable | recorded | collect_plain`

**Introduced:** Wesker `c10e136` 2026-09-08T14:38:12-04:00, "fix: kill attribution follows the asserting test, and isolation preserves identity".

**Classification: correct.** A kill is attributed to the test that actually asserted, and isolation preserves module
identity. (Without it, CI against pinned Wesker ran 13 failures while the local tree read green.)

---

## 127. Detective `converge.verification_disposition` → `reproducible | invalid_verification | cached_verification | unknown_verification_basis | verification_basis_changed | verification_universe_changed | nonreproducible`; `reproducibility_verdict`; `should_verify_reproducibility`; `survey.survey_scan_status`; `rewrite.rewrite_classification_status`; `extract.extraction_target_status`; `array_inputs.array_source_disposition`; `cli.residual_input_route`

**Introduced:** Detective `5324b7b` 2026-09-08T14:32:04-04:00 (the 2026-09-07 audit closure wave).

**Classification: correct.**
- A certificate rests only on a FRESH, ISOLATED, NON-CACHED re-observation that reproduces the in-process one (the same
  survivors, measured universe and basis), and each way that can fail has its own code.
- `survey`, `extract` and `verify-rewrite` each replaced an unsupported affirmative claim with a scoped observation.
- The regression the wave caused was recorded honestly and repaired by `481b7b3` (entry 124).

---

## 128. Detective `ledger.outcome_disposition` → `unobserved | authoritative | nested_only | ambiguous`

**Introduced:** Detective `f7dbe2a` 2026-09-08T14:04:25-04:00 (the observation channel, a founder call of 2026-09-08).

**Classification: correct.** The collector gathers primitive facts with no interpretation, and every decision is built over
them (the SICP separation).
- An absent observation is `unobserved` and "must never read as a clean one".
- Two different codes in one run are `ambiguous`: "a guess in the process record is worse than a gap".

---

## 129. Detective `ledger.spiral_disposition`, `order_disposition`, `environment_drift_disposition`

**Introduced:** Detective `06910ce` 2026-09-08T13:45:00-04:00 (the invocation ledger).

**Classification: correct.** Process is a property of the history, so it gets ONE record and decisions read off it, never
re-derived per command.
- A spiral is a RUN of identical repeats over unchanged state; edit-then-rerun is `repeat_state_changed`, ordinary use.
- "Taste without measurement" is kept apart from "taste before behaviour".
- Interpreter, engine and version drift are separate.

---

## 130. Detective `cli.repair_measurement_route` (16 codes); `cli.measurement_block_route` → `"" | fix_load | close_the_gap | provide_sample`

**Introduced:** Detective `08dbd58` 2026-09-06T17:16:55-04:00 and `58a16a1` 2026-09-06T17:25:44-04:00.

**Classification: correct.**
- A cut is routed by its TYPED reason. A collection failure had been sent to a `--trace-budget 0` catch-all, a timeout's
  remedy; re-running produced byte-identical output, a live spiral.
- Audit and converge read one shared `measurement_block_route`.
- Under B-diverged and B-effort, its per-mutant budget codes (`execution_budget`, and the per-mutant wall) move to the
  crash class; run-level cuts stay `3`.

---

## 131. Detective `converge.regression_recovery` → `ship | retry_unminimized | restore_prior`

**Introduced:** Detective `1fa1a7b` 2026-09-06T07:32:07-04:00.

**Classification: correct.** When trimming a suite would lose a pinned obligation, the untrimmed superset is retried before
falling back to the prior file: "minimality is the price, never the proof".

**Lead (surfaced by the commit, left open):** the SUPERSET also read as regressed, losing two obligations the prior suite
pinned although it contains every prior test. "A superset cannot pin less", unless tests interfere through shared state
or order. That is B-control's territory, and not checked.

---

## 132. Detective `capture.harvest_disposition` → `harvest | enough | cut`; `engine.widen_admission` → `widen | not_consulted`

**Introduced:** Detective `2d247a9` 2026-09-05T23:57:01-04:00.

**Classification: correct, per the founder's 2026-09-05 ruling** ("The system should never be tracing 1500 tests naively …
test suite discovery … to discover tests that are directly applicable to a function"). The widen and the capture harvest
are bounded by applicability.

---

## 133. Detective `survey.survey_disposition`, `_annotation_inexpressible`; `extract.extract_readiness`; `call_sites.usage_inferred_type`

**Introduced:** Detective `e2fa378` 2026-09-06T13:57:50-04:00, `d48ada6` 2026-09-06T20:14:45-04:00, `194fbdd` 2026-09-06T14:37:38-04:00.

**Classification: correct** (DETERMINISTIC_SICP §14).
- `survey` and `extract` are static, advisory and propose-only: they write nothing, prove nothing, and have no `--apply`.
- `extract` takes its disposition FROM `survey`, so they cannot disagree.
- `usage_inferred_type`'s tuple-subscript inference was later found unsound and removed; its successor is entry 124.

---

## 134. Detective `plan.next_move`, `plan.plan_closing`, `plan.queue_order`

**Introduced:** Detective `55f2003` 2026-09-05T15:09:40-04:00 and `e60602f` 2026-09-06T05:32:44-04:00.

**Classification: correct.** One decision consumed by every surface ("two renderers deriving one decision drift"). A gate a
surface lacks is spelled verbatim for the terminal, never paraphrased into a tool. The driver queues follow the plan's
own ordering law, not the file walk.

---

## 135. Detective `judgments.judgment_standing`, `style_flag_refusal`

**Introduced:** Detective `c6cb215` 2026-09-05T14:36:06-04:00 (the style judgment ledger).

**Classification: correct.** Style judgments are user data on their own file, never read by any proof verb. A moved definition
or a changed reading REOPENS a judgment, never silently honoured or dropped.

---

## 136. Detective `budget.ladder_kinds`, `budget_exit` (`verify-rewrite --budget`)

**Introduced:** Detective `0c65e37` 2026-09-05T14:46:04-04:00.

**Classification: correct by DETERMINISTIC_SICP §7, with one exit-code tension.**
- The paired opcode read rides the preservation verdict ("a budget number with no preservation verdict beneath it is a
  speed claim about a function that may no longer be the same function").
- An unmeasurable payoff exits `3`, citing the founder's 2026-09-05 ruling "cannot-determine must never render as
  determined". Under B-exit (2026-11-13) that state, an instrument limit no re-run changes, is a typed refusal, `1`.
  Both rulings agree it must never be `0`; they differ on which non-zero. Open for the founder.

---

## 137. Detective `rewrite.verify_rewrite_replay_row_shown`, `verify_rewrite_note_shown`

**Introduced:** Detective `e5c64df` 2026-09-06T17:07:33-04:00. **Correct:** only what happened is rendered (no replay row for a
replay that never ran, no duplicated line).

---

## 138. Detective `equivalence.state_witness_attrs` (receiver-state observation)

**Introduced:** Detective `684e34b` 2026-09-06T08:20:27-04:00.

**Classification: correct, per the founder's 2026-09-06 ruling** ("implement properly", fallback only). A method's outcome falls
back to its receiver's post-call STATE only when the return-value search finds no witness, so a state-only mutation is
pinnable without taxing methods whose return already distinguishes.

**Founder's ruling on entry 136 (2026-11-14): `1`.** `--budget` asks two questions, which DETERMINISTIC_SICP §7's two-ledger
rule keeps apart (the proof gate owns validity; run quality gates only the evidence about the machinery).
- An unmeasurable payoff is a typed refusal of the BUDGET claim, `1`, naming its owner: the code (an annotation the ladder
  supports) or the instrument (a ladder kind it lacks). PRESERVED stays clean in the record.
- `3` was wrong twice: re-running cannot produce a ladder kind, and "cannot be trusted" lands on a proven verdict.
- The 2026-09-05 intent ("cannot-determine must never render as determined", never `0`) is kept.
- `1` also carries CHANGED, which is acceptable: the question `--budget` puts to CI ("may I accept this rewrite on its
  claimed payoff?") is "no" in both cases, and the reason field tells them apart.

---

## 139. Detective `certify.behavior_status` (pinned · pinned_incomplete · refused · pinned_stale · pinned_unverified · unpinned; later measurement_invalid, floor_failing)

**Introduced:** Detective `1e201f0` 2026-09-05T11:37:44-04:00; reshaped by `f32b8ac` 2026-09-05T12:05:53-04:00 (DETERMINISTIC_SICP §14.1).

**Classification: correct, with one footprint observation.**
- Behaviour status per region is the ordering law's one static fact.
- Slice 1 read it off the generated suite. Running it found that converge certifies a well-tested function WITHOUT
  writing a suite, so those functions read `unpinned` forever. The founder's chosen fix is that the certificate is the
  ledger (converge records its own verdict per (func_key, function digest)).
- The demotion is stated: "a suite is evidence tests were written; a certificate is evidence of what they pin".
- **Footprint observation (entry 4's lesson):**
  - certificate currency is keyed on the function's OWN digest, so a certificate reads `pinned` after a callee it
    depends on changes;
  - the exposure is limited: `decompose --apply` re-runs the proof suite before writing, so a stale `pinned` can only
    misdirect `plan`'s (advisory) funding, never a source write;
  - B-cache's principle applies: validity is the observed footprint, not the function's own text.

---

## 140. Detective `controller.admission_reason` (admissible · fenced · judged_leave · escalated · silent · verdict_unknown · status_unknown · no_template · no_gate)

**Introduced:** Detective `f0daf18` 2026-09-05T11:47:41-04:00 (§14.4).

**Classification: correct.** Admission is extracted to a pure decision over literals, in the order the laws rank: verdict,
then behaviour status (the status code IS the reason), then template, then gate. An unknown verdict or status is named,
never admitted by fall-through. `RegionRead.status` has no default: a producer that never checked the contract must not
pass as admissible.

---

## 141. Detective `certificates.certificate_refusal`

**Introduced:** Detective `f32b8ac` 2026-09-05T12:05:53-04:00. **Correct:** a decline (needs a receiver, environment-gated) is
named apart from a gap.

---

## 142. Detective `plan.clean_disposition` → `clean | unread | not_clean`

**Introduced:** Detective `b5ad349` 2026-09-05T12:15:39-04:00 (§14.3, the plan assembly).

**Classification: correct.** One traversal is shared with `parsimony`, so the two cannot disagree about what a region IS.
Stated proxies stay stated, and every report says the fences are held at 0 (the form-censor spine is unbuilt).

---

## 143. Detective `plan.next_command`, `receipt_path`, `unexamined`

**Introduced:** Detective `3081510` 2026-09-05T14:13:46-04:00 (§14.6).

**Classification: correct.** Every report closes on "what this plan did not propose is UNEXAMINED, not approved": absence of a
proposal never reads as approval. The surface never points at a verb it lacks.

---

## 144. Detective `plan.plan_exit`

**Introduced:** Detective `18b1513` 2026-09-05T14:26:08-04:00.

**Classification: correct.** `0` for a completed read ("there is no gap on this layer, only a residual"); `2` for a
precondition (no such function; nothing to read, "unmeasured, not clean"); never `1`. Under B-exit those preconditions
are the world's: `2`.

---

## 145. Detective `emission.emission_disposition` (PRESERVED_PORTABLE · PRESERVED_MODULO_UNPORTABLE · CHANGED · VACUOUS · INVALID_MEASUREMENT); `value_portability`; `c_literal`

**Introduced:** Detective `da9a8e5` 2026-08-31 (DETERMINISTIC_SICP §8, §11 Q6; the cross-language gate).

**Classification: correct.**
- "PRESERVED always means 'over this family, at this codec, under this toolchain pin' — never more" (the observing set
  named).
- `VACUOUS` is first-class: an empty observing set never reads preserved.
- Exact float comparison makes the conservative failure a false CHANGED, never a false PRESERVED.
- It abstains without a toolchain.

---

## 146. Detective `controller.controller_verdict` (SILENT · AMBIGUOUS · CONSTRUCTIVE · DESTRUCTIVE); `orient_for_change`; `interference_isolation_cost`

**Introduced:** Detective `09a3571` 2026-08-31 (DETERMINISTIC_SICP §5; law 3).

**Classification: correct.** Interference, never weighted sums. A clean axis orients to ZERO, never opposition (opposition is
reserved for warrants). A fence colliding with full consensus escalates to the driver, never resolves silently. Every plan
exclusion carries a named reason.

---

## 147. Detective `budget.growth_class`, `budget_verdict`, `paired_disposition`, `ladder_value`

**Introduced:** Detective `fb784a0` 2026-08-31 (DETERMINISTIC_SICP §7).

**Classification: correct.**
- Countable budgets, never wall-clock. A degenerate input reads `unmeasurable`, never a fabricated class. "No payoff
  measured" is a real outcome.
- `paired_disposition` is the two-ledger law: a nonzero behaviour delta reads `inadmissible` and outranks every payoff.
- It caught its own instrument: on 3.14 the legacy opcode path silently delivered zero events, and the bank refused to
  classify.
- Its stated boundary ("Python-level instructions only; C work is invisible") is a budget-scope statement. B-effort's
  CPU-time measure addresses C work for liveness, not for budgets.

---

## 148. Detective `norms.split_of`, `weighted_median`, `norm_disposition` → `admissible | drifting | degenerate`; `verdict_isolation_cost`

**Introduced:** Detective `3ee6970` 2026-08-31 (DETERMINISTIC_SICP §4.2, law 5).

**Classification: correct.** `weighted_median` returns `None` on cannot-determine, "never a fabricated 0.0", and a drifting norm
is "REJECTED, never nudged toward agreement". The founder's targeted pinning exemption is written into the test module
docstring so it cannot silently widen.

---

## 149. Detective `parsimony.deviation_depth`; `parsimony._gamma_seam_vote`

**Introduced:** Detective `deca064` 2026-08-31 (DETERMINISTIC_SICP wave 0).

**Classification: correct.** One depth rule, whose three regimes are not collapsed into one formula. The γ-seam bank "says
'proxy', never claims γ measured". No candidates abstains. The unwired `purity_lens` was found and wired.

---

## 150. Detective `decompose_apply.decompose_exit`

**Introduced:** Detective `e8812d2` 2026-08-26.

**Classification: correct repair, with a collision B-exit resolves.**
- A refused `--apply` exited `0` ("a refusal laundered into clean"). That is fixed.
- It still gives `preservation_unproven` (the reader supplies the residual `--input`) the same `3` as `proof_cut` (re-run).
  That is exactly the row COMMUNICATING_DETERMINISM §3.1 lists as a collision to repair ("exit `3` (decompose) |
  `proof_cut` · `preservation_unproven`").
- B-exit separates them: `preservation_unproven` → `1` (the reader's remedy), `proof_cut` → `3`.

---

## 151. Detective `rewrite.verify_rewrite_exit`

**Introduced:** Detective `f61099f` 2026-08-26.

**Classification: correct repair; B-exit absorbs it.** Three states that had been folded into `1` were restored to the
four-valued contract. Its ABSTAIN causes now take their owners' codes under B-exit (entries 70, 136).

---

## 152. Detective `engine.domain_import_disposition` → `ok | collision`

**Introduced:** Detective `12b7cfe` 2026-08-25 (#68a). **Correct:** nested dataclass witnesses render as runnable constructors,
upgrading a candidate-equivalent to a proven kill, and it abstains on a non-expressible leaf.

---

## 153. Detective `engine.domain_variant_retry_gate` → `run | skip`; `engine.distinct_field_value`

**Introduced:** Detective `a4d03bf` 2026-08-25 (#67 B2). **Correct:** a differential over VALUE-bearing dataclass fields turns a
candidate-equivalent into a kill. It is positive-only, so it never manufactures an equivalence.

---

## 154. Detective `engine.guard_retry_gate` → `run | skip`; `engine.guard_comparison_target`

**Introduced:** Detective `b3e7842` 2026-08-25 (#67 B1). **Correct:** the branch's own guard names the reaching condition, and a
satisfying input is synthesized from it, positive-only. An unreached survivor is "a claim about the input POOL wearing the
costume of a claim about the CODE".

---

## 155. Wesker `engine.output_mode_applies`

**Introduced:** Wesker `5cd8c79` 2026-08-25 (μ⁻ Fork 2).

**Classification: correct.** The code now does what NEGATIVE_SPECIFICATION Def. 11.10 / Prop. 11.11 already claimed: a
type-conditional OUTPUT perturbation needs observed ⊆ applicable, not just an overlap. Otherwise `-'neg'` on a string
branch raised and certified a PHANTOM crash-only value gap.

---

## 156. Wesker `engine.form_b_equivalence` → `equivalent | distinguished | no_evidence`

**Introduced:** Wesker `e3ec27e` 2026-08-23 (§18 Q3).

**Classification: correct split; its code NAME claims more than its docstring.**
- `distinguished` (any input differs) is kept apart from `no_evidence` (every input raised: "equivalence unclaimable").
- `equivalent` is minted on "at least one `match` and no `differ`", which the docstring calls "a runtime
  CANDIDATE-equivalent". A single matching input suffices.
- This is the value that feeds Wesker's `total_equivalent` and the effective kill rate (entry 108). Under KNOWABILITY
  §10 it is an unresolved candidate, and its sign should say so.

---

## 157. Detective `equivalence.residual_disposition` → `killer_ready | value_residual | fixture_residual | structural_residual | genuine_equivalent`; `cli.candidate_equivalent_caveat` → `none | fixture | structural`

**Introduced:** Detective `b5b52ec` 2026-08-15; `1dc579b` 2026-08-24 (#67 door 3, RIP-R).

**Classification: correct routing; one code NAME overclaims.**
- A candidate-equivalent is not one thing. Reach (was the mutated line executed?) and expressibility (can an `--input`
  express the differentiator?) route it to a structural input, a fixture, or `flag`. The two signals complement each
  other.
- `genuine_equivalent` is minted for what the docstring calls "a true equivalence CANDIDATE; flag OK". The same docstring
  warns that "collapsing the kinds into a flag-eligible `genuine_equivalent` is a false specification claim". It is a
  §10 unresolved candidate, and the sign should say candidate.

**Build item:** folded into B-classes: candidate codes are named as candidates (Wesker's `form_b_equivalence`
`equivalent`, Detective's `genuine_equivalent`).

---

## 158. Detective `cli.exit_code_meaning`

**Introduced:** Detective `96c405e` 2026-08-24 (#16).

**Classification: correct.** One map: `0 clean`, `1 gap_or_refusal`, `2 conflict_or_precondition`,
`3 invalid_measurement_rerun`; out of range is `unknown`. Under B-exit, only the `_EXIT_CODES` epilog's per-verb
examples change ("`--check-strict` measurement-incomplete" under `2` and "a weak receipt baseline" under `3` split by
cause).

---

## 159. Detective `censor.censor_admissible`, `censor_disposition`, `call_site_absent_censors`, `rejected_rewrite_censors`, `learn_disposition`; `promotion_ledger.ledger_disposition`, `fixpoint_reached`, `self_teaching_fraction`

**Introduced:** Detective `ca7f595`, `b67cd5e`, `da799e7`, `be5f6b2` (2026-08-23) and `459ef35` (2026-08-24) (NEGATIVE_SPECIFICATION
§9, §14, §18 Q1).

**Classification: correct.**
- A censor is admissible only from an OBSERVED source (call-site absence, a rejected rewrite; Prop. 9.4 (i)): "the engine's
  own output never is", which blocks self-confirmation. It must also retain plurality (Prop. 9.4 (ii)).
- The ledger is κ-gated, and a vetoed censor is sticky.
- Only a CLEAN CHANGED is a rejection to learn from ("a difference under an unsound baseline is explicitly 'not a rejection
  to learn from'").

---

## 160. Detective `equivalents.contract_disposition` → `candidate | unclassified | killable | diverged | contradicted | equivalent | fence`

**Introduced:** Detective `202591b` 2026-08-23 (§18 Q8).

**Classification: correct.** A fence flag (an authored must-not, Def. 12.1) is kept apart from an equivalence flag, so a fenced
bug can never be suppressed as equivalent (Def. 9.5). Here `equivalent` is a HUMAN's recorded flag, which is what the
code says. Under B-diverged the `diverged` code is crash class.

---

## 161. Detective `engine.basis_membership` → `proof | routing | barred | disjoint | pending`; `basis_action` → `complete | gap | unresolved`; `has_open_obligations`; `certify.witness_origin` → `intent | characterization | unattributed`; `certify.content_edited`

**Introduced:** Detective `586c333`, `4c6dee7` (2026-08-14), `ed6f127`, `9c7465d` (2026-08-15) (TEST_BASIS; the function basis).

**Classification: correct.**
- Five named warrants, so "observed" and "admissible" never collapse; only `disjoint` (a fresh, outcome-qualified non-reach)
  may exclude.
- A truncated search is `unresolved`, "NEVER a gap".
- A candidate-equivalent is not an open obligation: it is the undischargeable residue, resolved by `flag`, never by
  grinding (KNOWABILITY §10).
- Evidence is typed by RECORDED authorship, never a path glob. Generated tests are characterization ("may already be WRONG").
  The content digest in the header (founder ruling §18 Q5) makes a human edit read as intent.

---

## 162. Detective `cli.hang_watchdog_seconds`

**Introduced:** Detective `e317f82` 2026-08-15.

**Classification: correct.** "NOT a budget — a DEADLOCK catcher": a C-level timer for a main thread stuck outside the
interpreter. That is exactly the role B-effort leaves for wall-clock.

---

## 163. Detective `decompose.decompose_terminal` → `residual | applied | ready | no_suite | rejected | blocked`

**Introduced:** Detective `b00a85f` 2026-08-17. **Correct:** an UNPROVEN extraction is no longer bannered as a disproof ("proves
this extraction changes behaviour").

---

## 164. Detective `engine.search_pool_admission`, `structural_retry_gate`; `equivalence.structural_residual_handback`, `structural_input_difficulty`

**Introduced:** Detective `9a247f7`, `49b6ae0`, `528aead` (2026-08-16), `c898e0e` (2026-08-13).

**Classification: correct.** "NOT mistaking a tool limit for a code fact": a warning before a false equivalence flag, never a
broken `--input` ask for an inexpressible structure, and an active structural search, positive-only. Deferring slow,
non-hermetic tests from the widen is the user's decision: disclosed, `--include-shaped`, keyed apart in the cache.

---

## 165. Routing soundness: Detective `reachability.reach_disposition`, `within_declared_testpaths`, `is_virtualenv_root`; `cli.reachable_disposition`; `engine._activate_target_first`, `rescue_disposition`; Wesker `engine.next_routing_action`, `ci._is_test_filename`

**Introduced:** 2026-08-12 to 2026-08-14 (`c9f732c`, `ecffa0a`, `eb384fa`, `96da171`, `a171809`, `18657bd`, `3280ebe`, `66f6f07`).

**Classification: correct.** It closes routing soundness holes in both directions:
- a test reaching the target only through a fixture was dropped;
- dependency suites under `.venv312/` were traced;
- a caller-only target never used its caller stratum;
- a bare `None` meant three things;
- the widen traced every unknown up front instead of stopping when obligations discharged;
- Wesker's own glob missed the tests pytest collects.

The module-side simple-name closure is B-route's subject (entry 43).

---

## 166. Detective `converge.owned_obligation_disposition` → `owned | unwitnessed | foreign_only`; `converge.admissible_line_owners`

**Introduced:** Detective `fc72b90`, `e5fa03c` (2026-08-11) (#62, #59).

**Classification: correct.** A receipt cannot rest solely on a sibling's generated test. A green line-only owner enters the
proof basis; a failing one never does.

---

## 167. Setup and remedy facts: Detective `cli.install_extra_target`, `execution_disposition`, `plugin_hint`; `regime._path_list`; `capabilities.env_token_disposition`; `decompose_apply.helper_generic_clause`

**Introduced:** 2026-08-11 to 2026-08-14 (`d7177f0`, `6ab3ec0`, `acd6016`, `fb867a2`, `44312ea`, `1a92d78`).

**Classification: correct.** Each names the real cause or the real remedy (the project's actual extra, the wrong interpreter, a
TOML string `testpaths` read as one path, the specific plugin, `--env` as a declared capability, PEP 695 type params).

---

## 168. Detective `verdict_cache.regime_keyed`; `verdict_cache._retyped_trace_row`

**Introduced:** Detective `af10934`, `6e3b15f` (2026-08-11/12) (#63).

**Classification: correct as far as they go.** The pytest regime joins the key, and a readback rebuilds the trace evidence so a
replayed verdict can answer its own admissibility question. The key's completeness is B-cache's subject (entry 4).

---

## 169. Wesker `ci.route_test_item` (candidate_observed · impossible_observed · candidate_static · candidate_fixture · caller_reaches · file_peer · unknown_dynamic · unknown_no_path); `ci.route_admits`

**Introduced:** Wesker `e860780` 2026-08-10 (#15).

**Classification: correct.** A one-sided selector: impossibility comes only from OBSERVATION ("a static miss cannot be promoted
to impossibility"). `file_peer` survives as a TAG, disclosed as "not consulted", per the founder's 2026-09-05 ruling.
`caller_reaches` is the simple-name signal, B-route's subject.

---

## 170. Wesker isolation foundations: `isolation.mutant_verdict`, `isolated_test_outcome`, `classify_kill_reason`, `aggregate_kill_reason`, `fast_mode_standing`, `baseline_determinism`, `execution_mode_standing` → `gateable | conditional | cut`, `entry_disposition` → `entered | not_entered | unobserved`, `hazards_from_names`, `scope_fast_mode_standing`, `should_recycle`

**Introduced:** Wesker `34a3a71`, `8d2ceaa`, `76b0b78`, `71d1742`, `7d69809`, `680c363`, `d5337ac`, `ee4f2ff` (2026-08-10) (#19, #18).

**Classification: correct as foundations, with refinements and one origin noted.**
- Kill reasons are NEGATIVE_SPECIFICATION Def. 1.4 in the engine: assertion/exception PIN the value, crash only ran
  differently. (`timeout` as a run kill was later corrected to `undetermined`; `decided_kill_reason` replaced the
  aggregation; entries 21, 49, 100.)
- In-process earns only a `conditional` tier (a runaway can only be ASKED to stop); hazards are refused to isolation and
  named.
- Entry is proven, and `unobserved` is never read as `not_entered`.
- **Origin of B-control's isolated-mode gap:** `d5337ac`'s persistent, recycled worker ("many mutants, one interpreter")
  carries state between mutants. That is why `--isolated` "does not help" with `shared_state` (entry 52), and why "every
  later mutant … is unscored until the worker recycles" (entry 56). B-control's per-evaluation authored state must hold
  inside a recycled worker.

---

## 171. Wesker `trace_evidence.trace_admissibility` (admissible · refuse_uncontained · refuse_truncated · refuse_error · refuse_skipped · refuse_xfailed · refuse_untyped · refuse_failed · refuse_replayed)

**Introduced:** Wesker `3087fe3` 2026-08-10 (#17).

**Classification: correct.** One typed per-test ledger that every coverage view derives from, "without loss through early
unioning". A second derivation "is how the two views drift".

---

## 172. Detective `adequacy.adequacy_bucket`, `bucket_is_finding`; `decompose.trial_verdict` → `proven | unproven | rejected | witnessed`; `interface_obligations`; `apply_disposition`

**Introduced:** Detective `e730818`, `6228dab` (2026-08-09) (#15, #16).

**Classification: correct.** An adversarial adequacy benchmark attacks the transform's witnessed dimensions, and an
extraction's interface obligations are NAMED instead of discharged by one green bit: `witnessed` is not `proven`.

---

## 173. Detective `cli.audit_headline_verdict`; `audit.audit_partition_sums`

**Introduced:** Detective `a90eb83` 2026-08-09 (#36), `ab047f0` 2026-08-08 (#55).

**Classification: correct goal; the ROOT of entry 18's conflation.**
- The headline stopped calling a crash-only gap "unproven-equivalent" (`complete_modulo_crash_only` /
  `complete_modulo_unproven` / both), and the headline is reconciled with the partition beneath it.
- But the partition `total = value_killed + killable + candidate_equivalent + manual + unclassified` made
  `crash_only_equivalent` "a SUB-COUNT of candidate_equivalent". That is where KNOWABILITY §10's observed-kill class was
  first filed inside its candidate class (2026-08-08). The headline was split later; the count was not.

**Build item:** B-classes' partition gives the crash class and the proven equivalences their own terms.

---

## 174. Detective foundations: `rewrite.rewrite_verdict` → `PRESERVED | ABSTAIN | CHANGED | UNREVIEWED`; `receipt_load_refusal`; `receipt_refusal`; `basis_freshness`; `converge.line_proof_basis`; `certificate_standing`; `regressed_obligations`; `certify.write_disposition`, `pytest_status`, `marker_disposition`, `verify_timeout_s`; `verdict_cache.proof_cache_admits`; `validity.measurement_cut_reasons`, `cut_reason_sentence`; `characterization.golden_capture_disposition`, `value_capture_coupling`, `open_is_write`

**Introduced:** Detective, 2026-08-08 to 2026-08-10 (`d955019`, `65bc289`, `97e2a56`, `47b92d1`, `bf744a8`, `c45ad65`, `53c640a`,
`3357fcd`, `38b9830`, `730d301`, `9ada0e8`, `fcf485b`, `9de5be5`, `fc4d213`, `829a48c`).

**Classification: correct as foundations; later refinements are audited at their entries.**
- The old-vs-new preservation gate.
- A moved basis cannot ground PRESERVED.
- Completeness reads ADMISSIBLE evidence and names its basis.
- Preservation compares obligation SETS, not kill counts.
- A generated suite never replaces a file it does not own (and `synth_filename` is pinned non-injective).
- The cache admits on gateability, not a budget proxy.
- One versioned validity object with reasons, instead of a reconstruction per caller.
- Golden capture refuses environment-coupled values. Its static detection is B-golden's subject; the write-blocking guard
  is the origin of B-sandbox.

---

## 175. Detective mechanics: `binding.classify_binding_kind`; `regime.reconcile_config_file`, `pytest_honors_bare_tool_pytest`; `parsimony_map._group_rank`; `audit.mutation_estimate_seconds`; `oracle_light.property_id`; `cli.parameter_scope` → `known | unknown | none`; `suite_edit.nodeid_kind`, `nodeid_function_name`; `_contain.budget_is_exhausted`

**Introduced:** Detective, 2026-08-08 to 2026-08-09.

**Classification: correct.**
- "No parameters is a fact, not a missing answer".
- One nodeid grammar for four consumers.
- One owner for "is the aggregate wall gone".
- The config file resolved the way pytest resolves it.
- Properties accumulated by semantic identity, not assertion text.
- `TargetBinding` (`e0c671f`) is the origin of B-receiver.

---

## 176. Wesker run-validity foundations: `memory_guard.memory_enforcement_standing`, `memory_budget_standing`; `session_manifest.manifest_admissibility`, `collection_identity_standing`, `conflicting_module_names`; `engine.baseline_probe_disposition`, `_adaptive_allowance`; `ci.is_truncated_measurement`

**Introduced:** Wesker, 2026-08-08 to 2026-08-10 (`ca41558`, `fd453d6`, `c231a1c`, `976e47a`, `1914524`, `fd592eb`, `cf3badd`, `dd51047`).

**Classification: correct.**
- A refused memory cap is `telemetry_only`, named, and a budget "must describe this run, not the process's history".
- A proof-facing manifest belongs to the exact live session that measured it.
- A containment failure before the first mutant is still a containment failure.
- The rollup consumes the containment signal, not a budget-only proxy.
- An adaptive allowance with a truthful CUT.

---

**THE AUDIT IS COMPLETE (2026-11-14).** Every declared decision in Detective and Wesker (399) is classified, entries 1–176,
newest first by author time. The result is the build list at the top of this ledger: one complete build, after the
audit, per the founder's method. The one question still open at this point (`--check-strict`) is ruled below.

---

**Founder's ruling on `--check-strict` (2026-11-14):** strict refuses UNFLAGGED candidate-equivalents.
- An unresolved candidate is an open condition (KNOWABILITY §10: "conditional on their equivalence"). The reader can always
  fix it, by flagging (a recorded, defeasible human claim that a later witness overturns) or by killing it (a
  distinguishing `--input`, a test).
- So the refusal never reddens for good: the class the 2026-10-25 rule lets strict fail on.
- It is DETERMINISTIC_SICP law 7: the intent residual stays human, and strict mode makes the judgment RECORDED rather than
  silent.
- **Outcomes:**
  - unflagged → `1` (typed refusal, naming each candidate and both remedies);
  - flagged → passes;
  - crash class → passes, named;
  - proven equivalences → pass;
  - plain `--check` → `0` with the condition named.
- Recorded in B-exit. No question raised by the audit remains open.
