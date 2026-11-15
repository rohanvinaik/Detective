# Build plan: Detective and Wesker, built to the thesis, once

*The plan of record for both repositories, brought into Detective at the founder's direction on 2026-11-14. Why the
build exists: [`proposal.md`](proposal.md). Progress: [`tasks.md`](tasks.md). The asks in §11 are open.*

**What it derives from:**
- the warrant audit (`LEDGER.md`, entries 1–176), in which every declared decision in both repositories is classified;
- the founder's rulings recorded there.

No code is changed by this document.

**Method (founder, 2026-11-13).**
- Audit first: classify every state against the thesis (correct / incorrect / not built to the thesis).
- Then build once, as one complete system: no stopgaps, deprecations or partial fixes along the way.

**Warrant.** Only these carry warrant:
- the founder's theory documents;
- the founder's own statements;
- the founder's rulings.

Engineering documents (ARCHITECTURE, AGENTS, TEST_BASIS, the openspec plans) are subjects, never warrant. Every row
below quotes its warrant verbatim. The **source abbreviations** are:
- **K**: `operator_completeness/KNOWABILITY.md`;
- **NS**: `NEGATIVE_SPECIFICATION.md`;
- **CD**: `COMMUNICATING_DETERMINISM.md`;
- **DS**: `deterministic_sicp/DETERMINISTIC_SICP.md`;
- **ST**: the founder's sandwich-thesis statement
  (`~/.claude/projects/-Users-rohanvinaik-tools-Detective/memory/feedback_sandwich_thesis.md`);
- **R**: a ruling, with its date and ledger entry, as recorded there. The founder's own words appear only after "the
  founder:", in quotation marks. Recorded wording that is the ledger's, not his, is given without quotation marks.

The entry↔row mapping is mechanical, not declared: `python3 crosscheck.py LEDGER.md design.md ../../../docs/REPAIR_QUEUE_2026-10-24.json` (run
here) reports every ledger entry that names a build item but is missing from that item's row, and every open issue
whose queue placement and Issues line disagree; it exits `1` on drift.

---

## 1. Relation to the existing plans

**`complete-paired-repair`: superseded where it overlaps**, row by row (§9).
- The audit tested its checked rows:
  - one is refuted (14.3a C3, the floor);
  - one is contested by argument, pending its §7 reproduction (3.5a / A1);
  - the rest are verified or untouched.
- Its open rows are each: superseded by a named item here; or left open there, untouched.
- Its own proposal says a new promise needs its own proposal. B-effort, B-sandbox and B-control are new promises.
- Its unlanded handoff patches (`handoff/patches/detective/1-cleanup/`) and the sole-detector WIP diff were written on
  the reverted floor: **superseded, not applied**.

**Knowability II (`implement-knowability-ii`, 0 of 57): after this build.** Its constraint 9 ("nothing changes with the
features off") is relative to a baseline, and that baseline should be the corrected system. Three contact points are for
the founder (§10). Its constraint block ("carry VERBATIM") is not edited here.

**`declare-construction-contracts` (0 of 19, a future capability):** untouched.

---

## 2. Invariants the build keeps

1. **One function's operators and one function's tests.**
   - ST: "If the operators are `<x>`, and the tests that are able to pin it are `<y>`, then a mutant testing regime that
     satisfies both is complete, no matter what noise is around it."
   - ST: "I don't care about a mutant profile of the codebase."

   Nothing in the build scales with the suite or the repository.
2. **No sign without warrant.** CD §3: "The map from epistemic state to emitted sign must be injective. Two states whose
   remedies differ must not share a signifier."
   - Every code this build introduces or renames is listed in §4 with a quoted warrant, or is marked for the founder's
     ruling.
   - An existing code is reused wherever one already names the state.
3. **One derivation per fact.** CD §9.8: "One derivation, N renderers. A second reading of the same facts is drift with a
   delay fuse." A fact both repositories report has one owner.
4. **Observed, not declared.** R 2026-11-13 (entry 4), as recorded: a cache hit claims the stored verdict is what
   measuring now would produce, which is sound only if the key holds every input of the measurement; the defects came
   from declaring dependencies instead of observing them. The founder: "Precisely."
   - Wherever the system already runs the code, a dependency, reach, environment read, effect or identity is observed.
   - A static declaration survives only where nothing ran, and says so.
5. **Absence is not emptiness.** CD §9.5: "Absence and emptiness never render identically — at any layer."
6. **Exit per cause, by the owner of the remedy.** CD §4: "`0` clean · `1` a measured gap or a typed refusal · `2` the
   world is wrong, fix that and not the code · `3` the measurement cannot be trusted, re-run." R 2026-11-13 (entries
   31/34) and R 2026-11-14 (entries 136, 176).
7. **Nothing promoted by assertion.** K §10: "equivalence proof can resolve it negatively; unsuccessful search alone
   cannot."
8. **Zero new dependencies** in either repository.
9. **The per-issue loop** for every item: ground the defect on current code → extract the pure decision → pin it → wire
   it → hand-written intent test → the full gate.
10. **Ground first.** An item or lead whose finding was argued or read, not measured, is reproduced on current code before
    any building (§7).

---

## 3. The four substrates

Twenty-seven items built separately would rebuild the same machinery several times, and the copies would drift. Four
shared substrates carry most of them; each is built once, and the items consume it.

### S1. One owned execution observation

One subscriber, owned by Wesker's monitoring, observes ALL the code a call executes:
- steps: bytecode events, every code object;
- CPU time;
- environment reads: clock, env, filesystem, entropy, process state, numeric backend;
- effects (the existing audit hook);
- the code objects and files executed (the footprint);
- the test outcome **of the same execution** whose lines are credited;
- the **setup basis**: the import-time execution of every module in the footprint and the test's fixture setup, with
  their own environment reads, observed when they ran.

**The observation boundary, stated (2026-11-14 review).**
- The audit hook is not the source of environment reads. It emits no event for `time.time()` or `os.environ.get()`.
- Reads are observed as calls: `sys.monitoring` call events fire for calls into C functions such as `time.time`, and
  Python-level readers (the `os.environ` mapping) are code the call executes.
- A result can depend on state built before the call. A module that captures an environment value at import returns
  it later with no read during the call and identical bytecode. That is why the setup basis is part of the
  observation.
- What S1 cannot see is named `unobserved`, never read as clean (CD §9.5):
  - reads made inside C extensions without a Python-visible call;
  - modules imported before observation began.

**Consumed by:** B-effort, B-golden, B-cache, B-route, B-memory; the entry-3 lead (§7).

**Precedent it extends:**
- the effect side already observes through an audit hook (entry 62);
- the step budget's owned monitoring (entries 88, 100), verified correct.

**CPU time and the instrument (ruled, the founder, 2026-11-14: "Yup, these all seem fine to me").**
- Process-wide CPU time charges the instrument's own threads (watchdogs, the monitoring callbacks) to the mutant.
- **The bound is relative:** original and mutant run under the same instrument on the same test, so per-event
  instrument cost appears in both arms.
- **What is not cancelled:** instrument work unrelated to the call.
- **The ruling:**
  - ground it first (G-effort, §7);
  - where the OS reports CPU time per thread, the instrument's own threads are left out;
  - where it does not, the verdict names the instrument's share as included.
- **The "calibrated reference" is not new:** it is the calibration Wesker #27 already landed (entry 21,
  `harness_slowdown`), consumed, not rebuilt.
- **Acceptance from grounding (2026-11-14; fixtures in `LEDGER.md`):**
  - 0.20: with only test_b (`@lru_cache started()` over `time.time()`), the test is recorded failing, as plain pytest
    says, never green or admissible. A test whose outcome from the authored state differs from its suite-order outcome
    is named order-dependent and is never part of the floor;
  - 0.29: reads are recognised by the callable called, against a stated table of reader callables (`time.*`,
    `datetime.now` / `utcnow` / `today`, `os.getpid`, `os.urandom`, the `random` module, …), plus `os.environ` access
    as Python code. `from os import environ` is caught like `os.environ`, and a C call outside the table is `unobserved`;
  - 0.12: the worker thread reads its own CPU time (`thread_time()` around the call). The step counter's per-step cost
    appears in both arms, and the bound is relative.
### S2. One owned-process primitive

A process the measurement owns. It establishes two things separately.

**Authored state at entry.**
- A fresh process, or a fork of a process that imported the target but never ran a mutant. The fork option is
  grounded first, because forking with live threads is unsafe on macOS.
- Restoring the target module's bindings in place is NOT authored state. An alias to the old object held elsewhere
  (another module, a fixture) keeps the mutant's state. The 2026-11-14 review measured this.

**Containment, enforced in its own right.**
- Write authority refuses a write outside the disposable root before it lands, in children too.
- The whole process group is reaped.
- Memory is capped by the run's cap. A limit the platform cannot enforce is named on the verdict, never assumed.

It must hold inside the recycled isolated worker (`d5337ac`, entry 170).

**Acceptance:**
- a fixture holding an alias to a module-level mutable object sees the authored object in the next evaluation;
- a child process writing outside the disposable root is refused and reaped;
- on a platform that cannot enforce the cap, the verdict names the cap as unenforced.

**Consumed by:** B-control, B-sandbox, B-write, B-memory, B-instrument, B-reach-score's subprocess case.

- **Acceptance from grounding (2026-11-14; fixtures in `LEDGER.md`):**
  - 0.10: the cap is set relative to the process's measured size, read correctly on each platform (on macOS, not
    from `/proc`). A capped run says it was capped, in both modes;
  - 0.11: the instrument's own thread is started outside the capped window;
  - 0.25: the mutant count does not depend on worker recycling (today, 7 vs 5 on the same function).
- **From the read-only survey of every cross-repo code (2026-11-14):**
  - containment is an emitted fact. Wesker never sets `all_contained` today, so every measurement carries
    `absent:all_contained`, and an uncontained worker is unreachable from a real run;
  - baseline determinism is checked, or named `unchecked` on the verdict. Detective never requests the check today,
    so a nondeterministic baseline is unreachable.
### S3. One identity-and-universe record

The record holds:
- observed module identity (the session's `module_origins`);
- observed test identity (collected node ids);
- the interpreter;
- the pytest regime digest;
- plugins (declared or not);
- the isolation mode;
- the memory cap and its enforcement;
- the budgets;
- the engine identity as a digest of the engine's code.

**Consumed by:** B-identity, B-universe, B-load, B-cache, B-merge, and every verdict surface.

### S4. One sign derivation

- K §10's three classes, separate everywhere (B-classes), with the crash class (B-diverged).
- NS Def. 1.4's value question, kept apart from them. A crash, or a bound exceeded where the original fit, is an
  observed difference, so the mutant is never a candidate-equivalent. It is also never a value kill.
  - A certificate is value-complete only modulo such mutants, each named with what it exceeded.
  - Nothing downstream treats them as value-pinned: not `decompose --apply`, not a PRESERVED verdict, not a removal.
- One per-cause exit table (B-exit), built early. Every later item registers its causes in it; none computes its own
  exit code.
- One cross-repo code pairing (B-pairing).

---

## 4. Signs this build introduces or renames

Most items reuse an existing code. The new or renamed spellings were ruled by the founder, 2026-11-14: "Yup, these all seem fine to me":
- the partition's two new terms: `crash_class`, `proven_equivalent`, beside the existing `candidate_equivalent`;
- Wesker's candidate spelling: `candidate_equivalent`;
- the crash-class terminal: `done_crash_class`;
- the two memory-stop states: `memory_cap_below_need`, `memory_cap_exceeded`.

| Sign | Item | Status | Warrant |
|---|---|---|---|
| **Crash class**: crash-only, or a step, effort or memory bound exceeded where the original fit, each named with its bound. An observed difference whose value question stays open. | B-diverged, B-classes, B-memory, B-effort | The founder's term. The founder: "Yes, crash class" (2026-11-13), in the reading narrowed on 2026-11-14 (ledger entry 16's correction). | NS Def. 1.4: "a kill by crash or timeout is a *run* kill and pins only that the mutant *executed differently*". A bounded stop does not establish NS's *run-only* ("no finite witness"). |
| **Candidate spelling** for Wesker `form_b_equivalence`'s `equivalent` and Detective's `genuine_equivalent` | B-classes | **Ruled 2026-11-14: `candidate_equivalent` in both repositories.** Detective's `genuine_equivalent` is renamed in B-classes, and the one line of Knowability II's constraint block that names it changes in the same commit (§10.1). Detective's partition field `candidate_equivalent` already carries K §10's word and is kept. | K §10: "records observed kills, proven equivalences, and unresolved candidate-equivalents separately". |
| **The crash class's terminal action.** Today it is `flag_equivalents`, which is wrong (entry 18). | B-classes | **Ruled 2026-11-14: `done_crash_class`.** It names the observed difference, owes no fix, and leaves the value question open. (`done_run_only` was withdrawn: it claims no finite value witness exists, which neither a crash nor an exceeded bound establishes.) | R 2026-11-14 (entry 176), as recorded: under `--check-strict` the crash class passes, named, with no fix owed. The founder: "Good. Yes, correct." |
| **Memory stop split by the original's run:** cap below need (`2`) · a cap the original fit under and the mutant exceeded (crash class) | B-memory | **Ruled 2026-11-14: `memory_cap_below_need`, `memory_cap_exceeded`** (the latter named with the cap and the original's peak). (`memory_runaway` was withdrawn: a finite allocation above the cap may still return.) | R 2026-11-13 (entry 34), as recorded: a cap below legitimate need is the world's (`2`); a runaway stop is crash class. |
| "Nothing measured" (empty denominator) | B-classes | Reuses Detective's `none_scored` (entry 67) as the one spelling. Wesker's rate derivation owns the fact; engine, rollup, merge and converge read it. | CD §9.5, §9.8 |
| Three-valued fault reads | B-faults | Reuses the existing `three_valued` disposition (entry 26). | CD §9.7 |
| `unconstructible` as its own reason | B-load | An existing Wesker code (entry 8), carried instead of `harness_error`. | CD §3.1, row 1 |
| `process_state` as a remedy kind | B-golden | An existing `environment_gate_kind` code (entry 45) gains its remedy. | CD §3 |
| `tests_run == 0` split | B-reach-score | Reuses `no_test_ran` (entry 27), `barred` (entry 95) and `incomplete_subprocess` (entry 36). | CD §3.1, row 1 |
| Unknown contribution of a test | B-redundant | Reuses `retained_for` / `reach_unobserved` (entry 91). | CD §9.5; DS law 4 |
| `result_kept` as a validity reason | B-crash | An existing Wesker code (entry 10). | CD §3.1, last row |
| Unresolvable test id | B-identity | Reuses `proof_basis_selector`'s `none`, named. `by_name` is removed. | CD §3 |
| Universe disagreement at merge | B-merge | A typed refusal inside the existing `merge_standing`. | CD §4: "Refusal as output." |
| Removed: `not_proven` (rendered installed) | B-install | Removed. | CD §3 |
| Removed: `single_valued` from a zero-argument premise | B-history | Narrowed to the proof. | K §10 |

---

## 5. Phases, in dependency order

| Phase | Builds | Needs |
|---|---|---|
| **P0 Preconditions and ground-first** | §8; the §7 reproductions | — |
| **P1 Signs (S4)** | B-faults, B-exit (the table and its registration, first, so later items register into it), B-classes, B-diverged, B-history, B-pairing | P0 |
| **P2 Identity and universe (S3)** | B-identity, B-universe, B-load | P1 |
| **P3 Observation (S1)** | the owned observation; B-effort; B-golden | P1, P2 |
| **P4 Owned process (S2)** | the primitive; B-control, B-sandbox, B-instrument, B-write, B-memory, B-crash | P2, P3 |
| **P5 Engine mechanics** | B-install, B-bind, B-robust, B-receiver | P2, P4 |
| **P6 Routing and evidence** | B-route, B-consult, B-reach-score, B-redundant | P2, P3, P4 |
| **P7 Cross-run** | B-cache, B-merge | P2, P3 |
| **P8 Records** | the #143 records; the boundary docs; READMEs and surfaces brought to the rulings | all |

Items land on `main` one at a time, in this order. A conditional item (§7) is built in the phase of its home only if
grounding reproduces it.

---

## 6. The items

Each item lists:
- **Warrant:** a verbatim quotation;
- **Entries:** in the ledger (defects, plus the correct states the item moves);
- **Issues:** existing (to update) or **new** (filed when the item starts, and recorded in the queue then; ruled
  2026-11-14). Placement's owner is the issue queue
  (`docs/REPAIR_QUEUE_2026-10-24.json`: `build_disposition`, `build_items`, `acceptance_owner` on every open issue).
  These lines mirror it, and `crosscheck.py` checks the mirror;
- **Decision:** the pure decision and its codes;
- **Acceptance:** the recorded defect no longer reproduces, measured.

### P1: Signs

**B-faults: no clean-default fault-flag reads.**
- **Warrant:** CD §9.7: "no `getattr(obj, name, default)` stands where a renamed field could be absorbed into a silent
  clean verdict."
- **Entries:** 26, 101, 35 (lead, §7).
- **Issues:** D#95.
- **Decision:**
  - each of the 76 registered reads becomes a direct read, where the producer always sets the field, or `three_valued`;
  - `count_basis` reads `exact` only from a positive fact, if grounding reproduces entry 35.
- **Acceptance:** `FAULT_OPEN` is empty, and a planted clean-default read fails the guard.
- **Built 2026-11-14 (71 of 76):** 66 direct, 5 three-valued (`absent:<field>` in `capability_flags`, the
  `budget_exhausted` precedent).
  - It fixed a real silent clean: `shape_hazards` was read off `ConvergeResult`, which never declared it.
  - The 5 left registered are reads of facts Detective stashes on Wesker's `ProfilingResult`, which no type declares.
    Converting them would need a sign for their absence; their declared home is the S3 record (task 2.1), and the
    cache-hit case is B-cache's revalidated basis (task 7.1).

**B-classes: KNOWABILITY §10's three classes, recorded separately everywhere.**
- **Warrant:** K §10: "records observed kills, proven equivalences, and unresolved candidate-equivalents separately. A
  certificate modulo those candidates is conditional on their equivalence".
- **Entries:** 18, 39, 42, 46, 54, 108, 121, 156, 157, 173.
- **Issues:** W#53, D#110 (part), D#140 (part), **new** (the partition and Wesker's kill rate).
- **Decision:**
  - the partition `total = value_killed + killable + crash_class + candidate_equivalent + proven_equivalent + manual +
    unclassified` (entry 173: today `crash_only_equivalent` is a sub-count of `candidate_equivalent`). The two new terms
    were ruled on 2026-11-14 (§4). It holds in both repositories: the audit partition and Wesker's kill rate, which excludes ONLY proven
    equivalences; a candidate exclusion is named "modulo N candidates";
  - candidate codes are named as candidates (§4);
  - `equivalent_flag_admission` admits only `none` (or a fence) and refuses any other or unknown fact, named;
  - an empty denominator reads "nothing measured", by one derivation (engine, rollup, merge);
  - a survivor no search ran on is `unclassified`, never `killable` (the 592de1f lead, §7);
  - the crash class gets its own terminal (§4), never `flag_equivalents`;
  - its ids are never serialized as `flaggable_ids` (entry 42).
- **Acceptance:**
  - a crash-only mutant is never counted in `candidate_equivalent` and never offered `flag`;
  - an identical mutant is never a "modulo" condition;
  - the engine's rate and the merge's agree on every input, including an empty denominator.
- **Acceptance from grounding (2026-11-14; fixtures in `LEDGER.md`):**
  - 0.14: `flag(x)` (returns 1 at 12345) reads 6/11 with 5 candidates named, never 100%. A probe-only equivalence is
    a candidate; a bytecode-proven one is proven;
  - 0.16: when classification fails, the survivors are `unclassified`, and the page names the failure;
  - 0.22: a run kill never ends a mutant's value search; the remaining tests still run for a value killer.
- **From the read-only survey of every class field (2026-11-14):**
  - **the partition keeps the existing `fence` term.** A fence is an authored must-not (Def. 12.1), not an equivalence
    class, so the sum is `value_killed + killable + crash_class + candidate_equivalent + proven_equivalent + manual +
    fence + unclassified`;
  - **the certificate carries its modulo set** (candidates, crash class). Every downstream reader treats those mutants
    as not value-pinned: `decompose --apply`, verify-rewrite's PRESERVED, removal, and the style gate's `pinned`. Today
    `functionally_complete` ignores both sets, the certificate stores plain `complete`, and `complete` arms the style
    gate;
  - **Wesker serializes each equivalence's warrant on every record.** Only a bytecode warrant is `proven_equivalent`;
    a probe or `form_b_equivalence` result is a candidate. Every reader reads the warrant: rollup, merge, SARIF, the
    Action, metrics, Detective. Today `equivalence_warrant` is written once and never emitted;
  - **identical mutants are proven:** never in `candidate_equivalent`, never a modulo condition. One derivation of
    each count per page; today one audit page prints three different counts;
  - **each field means one thing by "killed".** `kill_pct` names what it counts (today assertion + exception + crash),
    beside `value_killed` and `dof_pinned`;
  - **a crash kill never ends a mutant's value search,** a crash-killed seed mutant included. Today it never enters
    the widen;
  - **`has_open_obligations` subtracts within one population.** Today Wesker's `total_survived` minus Detective's
    equivalent set;
  - **flag admission refuses, named:** a classification failure, a search-diverged or blocked verdict, an identical
    mutant, and an unrecognised stored verdict. Only `none` (or a fence) admits;
  - **a human flag renders as a recorded, defeasible judgement, never "PROVEN"** (R 2026-11-14, entry 176);
  - **SARIF and the Action never publish a proven equivalent or a crash kill as "no test distinguishes".** "Every
    test still passed" is said only of survivors;
  - **one empty-denominator spelling, `none_scored`,** across every derivation in both repositories: the kill rate,
    `spec_pct`, `dof_pct`, MC/DC, audit, converge, the Action;
  - **MC/DC never counts a compiling survivor as equivalent, or a timeout as killed**;
  - **diagnose never renders a candidate as "inert, no test could ever tell the difference"**.

**B-diverged: a mutant that exceeds the step bound the original fit under is crash class: an observed difference, its
value question open.**
- **Warrant:**
  - NS Def. 1.4: "a kill by crash or timeout is a *run* kill and pins only that the mutant *executed differently*, not
    what it computes";
  - R 2026-11-13 (entries 16, 67), as recorded, narrowed on 2026-11-14 (entry 16's correction). A bounded stop shows a
    difference under that bound. It does not show NS's *run-only*, a change with no finite witness.
- **Entries:** 16, 18, 31, 42, 54, 65, 66, 67, 77, 78, 79, 88, 121, 130, 160.
- **Issues:** **new**.
- **Decision:**
  - Wesker's `diverged` records the bound it exceeded: the original's count, the factor, the floor.
  - It is an observed difference: never a candidate, never offered `flag`. It passes `--check-strict` named (R
    2026-11-14).
  - Its value question is open. The certificate is value-complete modulo it, named, and it never counts as value-pinned
    for `decompose --apply`, a PRESERVED verdict or a removal.
  - The reader's lever is named beside it: a larger effort budget.
  - Every reader moves together:
  - converge's standing, exit and route (entries 16, 77, 130);
  - the strict gate's `budget_floor` (entry 66);
  - `ci.unresolved_causes`'s `diverged` row (entry 65);
  - `classify_beside_unresolved`, which issues the certificate modulo it (entry 78);
  - `distinguishing_fact`, which gains the diverged fact (entry 54);
  - `contract_disposition` (entry 160).

  `undetermined` (a wall) and an unattributed worker death stay could-not-measure.
- **Acceptance:**
  - `first_false`'s diverged mutants read COMPLETE modulo them, each named with its bound, exit `0`, never UNGATEABLE or
    `repair_measurement`;
  - the review's counterexample reads as a bound exceeded with the value open. The original returns `1`; the mutant
    loops 11 times and returns `2`; the bound is 10. With the budget raised, it is value-killable;
  - a COMPLETE modulo diverged mutants alone never authorizes `decompose --apply`, a PRESERVED verdict or a removal.
- **K-II contact:** `SCORED_DISPOSITIONS` (§10.2).
- **Acceptance from grounding (2026-11-14; fixtures in `LEDGER.md`):**
  - 0.27's LCG fixture: converge and strict audit agree (crash class, exit `0`, named with the bound).
    `"converged"`, `step_budget_divergent` and the report's every-killable line agree with the FINAL, and the diverged
    mutants' diffs and bound are printed.
- **From the read-only survey (2026-11-14):**
  - **one step-bound fact reads the same at every layer.** Wesker's engine bound (unscored `diverged`) and Detective's
    own search bound (`step_budget_divergent`) are both crash class with the value open. Today one gives UNGATEABLE
    and exit 3, the other `incomplete` and exit 0;
  - **Wesker's remedy text names the lever** (a larger effort budget). Today it says a larger budget "never" helps;
  - **a probe's own bound exceedance is recorded,** not discarded into a plain survivor.

**B-history: `single_valued` only from proof.**
- **Warrant:** K §10: "equivalence proof can resolve it negatively; unsuccessful search alone cannot."
- **Entries:** 46.
- **Issues:** D#140 (item-1 residue); **new** (Wesker `sub_mode`).
- **Decision:**
  - `history_standing`'s `single_valued` rests only on `returns_one_constant`, in the proven class, never offered to
    `flag`;
  - a zero-argument function is observed: called twice, differing results are a `second_call_pair` of `()` and `()`,
    and agreeing ones are a candidate;
  - Wesker exposes `sub_mode`.
- **Acceptance:**
  - `history_standing('return_stale', False, False, False)` no longer returns `single_valued`;
  - a zero-argument counter's stale mutant is killed by a two-call test.
- **From the read-only survey (2026-11-14):**
  - a found two-call witness (`second_call_pair`) is an observed difference: a killable value gap with its witness,
    never an equivalence residual or a modulo condition.

**B-exit: one per-cause exit table, by the owner of the remedy.**
- **Warrant:**
  - CD §4: "Exit codes are epistemics, not pass/fail … a verb may exit 0 **only because it names the cause**";
  - R 2026-11-13 (entries 31/34, as recorded: the alphabet per cause, the precedence). The founder: "Exactly.";
  - R 2026-11-14 (entry 136, as recorded: an unmeasurable `--budget` payoff is `1`; entry 176: `--check-strict`). The
    founder: "Correct" and "Good. Yes, correct."
- **Entries:** 31, 34, 42, 63, 66, 67, 70, 72, 77, 114, 116, 121, 136, 144, 150, 151, 158, 176.
- **Issues:** **new**.
- **Decision:** one table, cause → code, and every verb's exit and the `_EXIT_CODES` epilog derive from it:
  - `2` the world;
  - `3` a run-level cut or a re-run;
  - `1` the suite or the code, or a typed refusal;
  - `0` with the cause named.
  - Precedence: `2` > witnessed `1` > `3` > unwitnessed `1` > `0`.
  - `--check-strict`: refuses unflagged candidates (`1`), and passes flagged ones, the crash class and proven
    equivalences.
  - Audit's gate reads measurement validity (the entry-9 lead, §7).
- **The table** (derived 2026-11-14 from the rulings above and a read-only survey of every exit path).
  - **Where it applies.** The gating verbs: converge, `audit --check`, `audit --check-strict`, `audit --remove`,
    `decompose --apply`, `verify-rewrite`, `receipt`, `flag`, `flag-line`. The reporting verbs (bare `audit`,
    `diagnose`) exit `0` over a world fault, naming it.
  - **`2`, the world: fix that, not the code.**
    - the target will not import, or will not parse (today a parse error exits 1);
    - no test collected; a regime conflict; the wrong interpreter; monitoring unavailable;
    - an unreadable or unmovable store;
    - a setup fault on a signposted verb, in both channels (today `--json` hides it);
    - an errored fixture, or an untyped test;
    - a test writing outside its authority (after B-write attributes it);
    - a memory cap below need (B-memory);
    - an input the search cannot copy;
    - a usage error: argparse, a malformed target or `--input`, `flag` with no id, `flag-line` with no line, a bad
      `--env` or `--mem-limit-mb`. Today some exit 1: the remedy is the command, not the code;
    - verify-rewrite's receipt refusals (INVALID, STALE, BASIS_MOVED, POLICY_MOVED; CD §3.1, row 2).
  - **`3`, the measurement cannot be trusted: re-run.**
    - the run's deadline or budget spent;
    - every other run-level cut: `collection_incomplete`, an uncontained worker, ambiguous identity, a
      nondeterministic baseline, a nested measurement, a construction failure, a truncated universe, a failed or
      unverified verification, a stale target (decompose `--apply` included). This holds for audit too, plain and
      strict;
    - the execution lock unavailable;
    - the hang backstop (today `_exit(1)`, unrecorded);
    - a per-mutant wall (`undetermined`) or an unattributed worker death, while the wall is machine-relative. Once
      B-effort makes the wall a no-progress detector, a mutant it stops while the original progressed is crash class,
      by the same reasoning as a step bound.
  - **`1`, the suite or the code.**
    - **A witnessed gap:**
      - a killable mutant with its distinguishing input;
      - a failing floor (`floor_failing`). A test failing on the original from the authored state IS the failing
        floor (entries 70, 77). The ledger's "failing on the original" under `2` meant the control in the mutant-left
        state, which B-control removes;
      - converge's `incomplete` today exits `0` here.
    - **An unwitnessed gap:** a killable label with no search behind it, or an uncovered line under a cut.
    - **A typed refusal:**
      - a refused survivor, until B-sandbox;
      - an instrument limit (`truncated-iterator`, `payload-missing`);
      - an unmeasurable `--budget` payoff;
      - decompose's `preservation_unproven` and `blocked_unsafe`;
      - `flag` on an unscored, unknown or distinguished mutant;
      - verify-rewrite CHANGED and UNREVIEWED.
    - **Under `--check-strict` only:** an unflagged candidate-equivalent.
  - **`0`, the cause named:**
    - clean;
    - COMPLETE modulo candidates (plain `--check`, converge);
    - the crash class;
    - a reporting verb over a world fault.
  - **Every cause present is computed before the exit is chosen.** `flag` reads the store even when the mutant id is
    unknown, and precedence then picks.
  - **Witnessed vs unwitnessed is a field the table reads,** built here. Today nothing separates them:
    `killable_gaps` is a tuple of strings, and the classification fallback fills it without a witness.
  - **Plain `--check` and `--check-strict` read the same table.** They differ only on an unflagged
    candidate-equivalent (strict `1`; plain `0`, named).
  - **`exit_meaning` and `_EXIT_CODES` derive from the table.** `0` reads "clean, or the cause named", never "clean"
    over a named condition.
  - **The page agrees with the exit.** No DONE while the exit is non-zero. No repair page with exit `0` unless its
    cause is a named `0`.
  - **Wesker's CLI is unchanged.** Detective calls it in-process and reads no exit status from it.
- **Acceptance:**
  - a module that will not import exits `2` on every gating verb;
  - decompose's `preservation_unproven` exits `1` and `proof_cut` `3`;
  - an unmeasurable `--budget` payoff exits `1`;
  - a fired run-level deadline exits `3` (audit too);
  - a per-mutant effort exceedance exits `0`, named.
- **Acceptance from grounding (2026-11-14; fixtures in `LEDGER.md`):**
  - 0.18: a test file failing to collect gives the same exit from `audit --check-strict` and converge (`3`, a run-level
    cut). Every run-level cut reaches the strict gate;
  - 0.2's note: `flag` with an unknown mutant id and an unreadable store exits `2`;
  - 0.9: no page says DONE while the strict gate exits non-zero.

**B-pairing: every code one repository emits, the other can name.**
- **Warrant:**
  - CD §9.3: "Every consumer distinguishes all of a decision's codes";
  - CD §9.8.
- **Entries:** 12, 15, 37, 46.
- **Issues:** D#134. W#17 (Detective reading the reach codes) was accepted on 2026-11-13; this item keeps its
  cross-repo guard.
- **Decision:**
  - every reach code Wesker emits has Detective's cause and remedy sentence, with a cross-repo guard;
  - `universe_size` comes from the measured population (one derivation with `universe_standing`);
  - the verdict carries every observed blocked cause;
  - Detective reads only the `killed_by` codes Wesker emits in that field (the dead-`"exception"` lead, §7);
  - Wesker exposes `sub_mode` (with B-history).
- **Acceptance:**
  - `incomplete_observation` renders its own cause and remedy;
  - a new Wesker code without a Detective sentence fails the guard.
- **Acceptance from grounding (2026-11-14; fixtures in `LEDGER.md`):**
  - 0.19: `"exception"` is gone from `SUITE_DETECTION_KILLS`, and `cli.py:12053`'s second spelling reads the one
    constant.
- **From the read-only survey of every cross-repo code (2026-11-14):**
  - **the guard is by import, not by hand copy.** Wesker exports each code set Detective reads: reach, not-entered
    causes, admissibility, lock dispositions, holder scan, `kill_relation_standing`, session diagnostics, monitoring
    failure codes. Detective's tables (`NOT_ENTERED_CAUSE_REASONS`, `UNSCORED_DISPOSITION_REASONS`,
    `HOOK_REPAIRABLE_REASONS`, `_HAZARD_TO_CUT_REASON`, `LOCK_DISPOSITIONS`, `_REACH_CAUSES`) are checked against
    them. Today one guard imports, and the rest compare hand copies;
  - **each emitted code has its own sentence or a named collapse.** Today these have none: the 8 `refuse_*`
    admissibility codes, the sub-causes behind `incomplete_observation`, `MonitoringObservationFailed` codes (printed
    raw), `kill_relation_standing`'s `run_cut` / `scan_incomplete` / `row_missing` (collapsed into one), and the item
    statuses sharing one removal sentence;
  - **dead branches go:** `exception` in `SUITE_DETECTION_KILLS` and its second spelling (`cli.py` ~12046); the five
    values `_run_flag` tests that the profiling path never carries; `cut` in `_KNOWN_UNSCORED`;
  - **one derivation of the universe:** Wesker's profiling path sends `universe_size` 0, so `scope.py` reads scored
    mutants only and audit's `kill_pct` divides by scored. One owner, with the unscored mutants counted;
  - **`nested_measurement` reads the same in both repositories** (today it is harness in Wesker, run-level in
    Detective);
  - **the Form B mode is a field, not a string parsed back out of `dimension`** (with B-history's `sub_mode`);
  - **the verdict carries every observed blocked cause.** Today a cause that is never dominant on any mutant is named
    nowhere.

### P2: Identity and universe (S3)

**B-identity: observed module and test identity.**
- **Warrant:**
  - CD §9.8;
  - R 2026-11-13 (entry 4), as recorded: observed, not declared (invariant 4).
- **Entries:** 8, 75, 77, 81.
- **Issues:** W#48 (part), **new**.
- **Decision:**
  - a module's identity is the name the session observed it imported under; one static derivation replaces the four
    (routing, the regime and import line, the loader, the isolated worker's), and only where nothing imported it;
  - test ids resolve to collected node ids;
  - nothing is verified by bare name;
  - a pre-#58 receipt is named, not replayed by file.
- **Acceptance:** each of these resolves to the observed identity or is named:
  - a namespace module with relative imports;
  - a same-named module across projects;
  - a bare-name test id.
- **Acceptance from grounding (2026-11-14; fixtures in `LEDGER.md`):**
  - 0.21: the src-layout fixture with a root `conftest.py` and a lazy import builds the mutant under `pkg.lazy`, the
    name the session imported, and both modes reach the same verdict.

**B-universe: every verdict names the universe it was measured under, and the mutant population it speaks for.**
- **Warrant:**
  - NS Cor. 2.3: "A certificate `SC = 1 (operator universe, modulo N unproven-equivalent)` is exactly as strong as it
    states and no stronger";
  - R 2026-09-26 (entry 28), as recorded: "disclose, never disable".
- **Entries:** 28, 82.
- **Issues:** D#98, D#140 (item 3), W#37 (its reporting half), W#30, W#22 (part), **new**.
- **Decision:**
  - the S3 record rides every verdict surface and record;
  - the certificate and every verdict name, at that function, the mutant population it speaks for, with stable mutant
    ids and counts in mutants:
    - generated;
    - withheld, with the reason;
    - unsupported where the operator would apply (handler narrowing, W#37; `field`, `class`, `clamp`, `state-extra`,
      14.3a D3);
    - unresolved.
  - **The operators themselves are built by their owners**, where their closure conditions live: the missing boundary
    guards are Knowability II W1; handler narrowing is W#37; the rest are `complete-paired-repair` B06 (7.2–7.4). W1
    comes after this build (ruled 2026-11-14, §11).
- **Acceptance:**
  - converge's and audit's pages, `--json` and the certificate name the universe;
  - an undeclared plugin appears on the verdict page;
  - a two-sign COMPLETE over a function with a broad handler names handler narrowing as unsupported;
  - a comparison's verdict names the boundary guards not yet generated (Knowability II §3's `<` example).
- **Acceptance from grounding (2026-11-14; fixtures in `LEDGER.md`):**
  - 0.27: a run whose step bound was not enforced never certifies under the enforced policy's id. The record names
    the bound, and whether it was enforced.

**B-load: an unconstructible target is reach, and the worker reproduces the session's import regime.**
- **Warrant:** CD §3.1, row 1: "`0 pinned`, “⚠ NO tests” | tests are weak · **the module never imported** | write tests ·
  fix the interpreter".
- **Entries:** 8.
- **Issues:** **new**.
- **Decision:**
  - `unconstructible` is carried as its own reason, never `harness_error`;
  - the isolated worker's import path equals the session's.
- **Acceptance:** a src-layout target reads the same in both modes.

### P3: Observation (S1)

**B-effort: bounds and verdicts in units of computational effort.**
- **Warrant:**
  - DS §7: "Determinism is the product; wall-clock is noise. The efficiency bank reads **deterministic, countable
    budgets**";
  - the founder, 2026-11-13: "The 'killability' vs timeout of a mutant should be normalized against hardware and load
    of the running conditions. Each mutant should reflect the actual computational effort spent in trying to kill it,
    not arbitrary wall-clock on shifting resource baselines on different hardware";
  - NS Def. 1.4.
- **Entries:** 14, 16, 21, 66, 67, 68, 78, 88, 100, 130, 147, 162.
- **Issues:** W#27, D#80, D#130, W#29 (part).
- **Decision:**
  - effort is counted over all Python code a call executes, and is CPU time where C code or the target's threads run
    (scoped per S1's design point);
  - an original's unbounded re-run is counted, never capped (`STEP_PROBE_CAP`), and the mutant's cap scales from the
    count;
  - `armed_wall_ms`'s per-iteration constant is removed;
  - wall-clock survives only as a no-progress hang detector, named as that;
  - a per-mutant exceedance is crash class, its value question open (B-diverged), named with the bound and the lever (a
    larger effort budget); a run-level cut is `3`;
  - `verify-rewrite --budget` keeps countable Python-level budgets (entry 147, correct): CPU time serves liveness, not
    budget claims.
- **Acceptance:**
  - a helper loop's mutant that exceeds the bound is decided by count, with its value question open;
  - a 300,000-iteration original converges with its mutants bounded relative to it;
  - the same target reads the same verdict on a slow and a fast machine;
  - Wesker's `test_one_cut_item_does_not_erase_another_complete_positive_cell` gives a test a 0.02 s wall-clock trace
    budget, sleeps 0.1 s inside one C call, and asserts the cut. It failed on CI's macOS 3.13 runner for Wesker
    `be7ec95` (a docs-only commit) and passed on the other five cells. Under B-effort the per-test trace bound is
    effort-based, so the test's verdict no longer depends on the runner.
- **Acceptance from grounding (2026-11-14; fixtures in `LEDGER.md`):**
  - 0.27: the reader's lever exists: a larger effort budget, given as an option and recorded in the universe. With
    it, the LCG mutants are value-killed in both modes, and the verdict names the budget used.

**B-golden: environment dependence observed at capture.**
- **Warrant:**
  - R 2026-09-09 (entry 115), as recorded: "scope the claim, do not weaken it";
  - CD §3.
- **Entries:** 25, 34, 45, 62, 105, 115, 174.
- **Issues:** **new**.
- **Decision:**
  - refusal is decided per captured call, by whether THAT call executed an environment read (at any depth);
  - a call that reached a numeric backend is scoped platform-specific;
  - the ladder consumes the observed "goldens refused" fact: no `--input` ask a golden can never answer, the hand-back
    with the read's remedy instead;
  - a `repr` pin is admitted only if it is process-stable (the entry-38 lead, §7).
- **Acceptance:**
  - a helper reading the clock refuses the golden;
  - a function with an `os.getpid()` branch not taken on an input pins that input's golden;
  - a fixture-class read with a killable witness gets the hand-back.
- **Acceptance from grounding (2026-11-14; fixtures in `LEDGER.md`):**
  - 0.23: no suggested assertion or written pin depends on hash order (an object holding a frozenset; the suggested
    `repr`), checked under two `PYTHONHASHSEED`s;
  - 0.23: a written pin that fails in a fresh process is named that, never "could NOT collect" or "mutants left
    state", and the page's written-test count equals the file's;
  - 0.28, 0.29: a golden whose value came from an import-time environment read, or through `from os import
    environ`, is refused or scoped, never "pure + deterministic".

### P4: Owned process (S2)

**B-control: each mutant evaluation and its control start from the authored state.**
- **Warrant:** K Def. 2.3: "$T$ *kills* it iff $p(f(x)) \neq f(x)$ for some $x \in T$". A kill compares the mutant with
  the original on the same authored input, and the state the previous mutant left is not authored (entry 56).
- **Entries:** 52, 56, 60, 131 (lead), 170.
- **Issues:** **new**.
- **Decision:**
  - S2's authored state per evaluation (a fresh process or a never-mutated fork), inside the recycled worker too; restoring
    bindings in place is not accepted;
  - `control_same` then means what it says;
  - `shared_state` is never routed to the user's test.
- **Acceptance (ground first):**
  - an accumulating-module-list mutant whose own side effect is the difference is KILLED;
  - one mutant's corruption no longer unscores every later mutant until a recycle;
  - a fixture's alias to a module-level mutable object sees the authored object (S2's acceptance).
- **Acceptance from grounding (2026-11-14; fixtures in `LEDGER.md`):**
  - 0.7: the `EVENTS` fixture reads 3 kills and 2 survivors in both modes (Def. 2.3, from the authored state);
  - 0.8: the `_limit` fixture reads 1 kill and 3 survivors. No crash detection is credited from a previous mutant's
    state, no suggested test fails on the original, and no `shared_state` remedy is printed when only mutants write
    the state;
  - 0.30: the `STORE` fixture with aliases reads its 2 kills.

**B-sandbox: contained speculative runs.**
- **Warrant:**
  - the founder, 2026-11-13 (entry 1): "Yes to sandbox";
  - K §10: "unsuccessful search alone cannot" resolve, so the search must run, and results land in existing states.
- **Entries:** 1, 5, 9, 27, 32, 34, 62, 63, 69, 174.
- **Issues:** D#143.
- **Decision:**
  - the witness search for effectful functions runs in S2;
  - results land in the EXISTING states;
  - the refusal's boundary is written into `block_fs_writes`.
- **Acceptance:**
  - #105's c1 writer's always-raising mutants are classified;
  - nothing writes outside the disposable root.

**B-instrument: the target never shares module identity with the instrument.**
- **Warrant:**
  - R 2026-11-13 (entry 4), as recorded: observed, not declared (invariant 4); entry 7 finds "code the measurement runs"
    declared by package directory;
  - K Def. 2.3: a kill compares $p(f(x))$ with $f(x)$, so an instrument running the mutated module is not measuring $f$.
- **Entries:** 7, 11, 20, 27, 60, 61, 96, 113.
- **Issues:** W#28, W#29, W#52.
- **Decision:**
  - in-process only when the target's module is observed NOT loaded by the instrument;
  - otherwise S2, with a distinct copy;
  - `ordinary` is never asserted for unobserved modules.
- **Acceptance:**
  - a Wesker target the worker uses is measured with a distinct copy;
  - pytest and pluggy targets are measured isolated.

**B-write: a write refusal attributed by observation.**
- **Warrant:** CD §3: "Two states whose remedies differ must not share a signifier."
- **Entries:** 69.
- **Issues:** D#143 (part), **new**.
- **Decision:**
  - the original's writes on the same test are observed (record-only);
  - a refusal is the test's (`2`) only when the original also writes outside its authority;
  - otherwise it is the mutant's behaviour, measured in B-sandbox.
- **Acceptance:** `7c3d0d2`'s own fixture reads as the mutant's behaviour.
- **Acceptance from grounding (2026-11-14; fixtures in `LEDGER.md`):**
  - 0.9: 7c3d0d2's live-session fixture reads as the mutant's behaviour, with the original's writes observed under the
    basetemp.

**B-memory: a stopped mutant classified by its original's run.**
- **Warrant:**
  - R 2026-11-13 (entry 34), as recorded: a cap below legitimate need is `2`; a runaway stop is crash class, `0` with
    the cause named. Narrowed on 2026-11-14: what is measured is a cap exceeded, not a runaway;
  - NS Def. 1.4.
- **Entries:** 9, 11, 13, 16, 44.
- **Issues:** W#45, W#39, W#21.
- **Decision:**
  - the original runs under the same cap. If it is also stopped, the cap is below need (`2`). If it fits, the mutant
    exceeded a cap the original fit under: crash class with the value question open, named with the cap and the
    original's peak. It is never called a runaway, since a finite allocation above the cap may still return;
  - the rollup consumes each run's actual cap standing in both modes, keeping entry 176's correct `telemetry_only`;
  - a `MemoryError` is the cap's only when an allocation under the limit raised it;
  - fixture setup is watched.
- **Acceptance (ground first):**
  - an in-process capped run never prints "NOT bounded";
  - an explicit `raise MemoryError` is not a cap stop;
  - a cap below need and a cap only the mutant exceeded read differently;
  - a mutant that allocates past the cap and would return a different value reads value-open, never value-killed.
- **Acceptance from grounding (2026-11-14; fixtures in `LEDGER.md`):**
  - 0.11: a target's explicit, caught `raise MemoryError` costs no mutant its verdict, and a MemoryError in another
    thread or the engine's own is not the mutant's;
  - 0.10: the rollup and the warning name the cap that actually held (the budget in-process; `--mem-limit-mb` only
    where it applies), and the equivalence probe runs capped.

**B-crash: a report kept after a post-body crash is uncertifiable.**
- **Warrant:** CD §3.1, last row: "a green suite | measured no gap · could not measure | ship · do not ship".
- **Entries:** 10.
- **Issues:** W#29 (part).
- **Decision:** `result_kept` enters validity as a named, ungateable reason (with the exception and its origin), unless
  the crash is established as outside the measurement.
- **Acceptance:** the badge refuses a `result_kept` report, naming the exception.
- **From the read-only survey of every cross-repo code (2026-11-14):**
  - Wesker's `pytest_crashed_after_result` (a result returned after a crash) reaches Detective's validity. Today
    Detective never reads it, because only a `None` session reads the diagnostic.

### P5: Engine mechanics

**B-install: installation measured at all three sites.**
- **Warrant:** CD §3. Today `not_proven` is rendered installed: two states, one sign.
- **Entries:** 6.
- **Issues:** **new**.
- **Decision:**
  - installed iff a site took the mutant, otherwise `not_installed` with the holder-derived cause;
  - one reading in both modes;
  - `not_proven` removed.
- **Acceptance (ground first):** the decorator-wrapper shape reads `not_installed (decorator_wrapper)` in both modes.
- **Acceptance from grounding (2026-11-14; fixtures in `LEDGER.md`):**
  - 0.15: in-process the decorator fixture is not UNGATEABLE with `0% (0/0)`.

**B-bind: an install site holds the original, not merely its name.**
- **Warrant:** K Def. 2.3: the measured object is $p \circ f$. Replacing an unrelated binding that shares $f$'s name
  measures a different program.
- **Entries:** 6.
- **Issues:** **new**.
- **Decision:** a bare-name site is an install site only if it holds the original (identity, or its `__wrapped__`
  chain). This subsumes the reserved-name list.
- **Acceptance:** a test module's unrelated `get` is never replaced.

**B-robust: the import-hook second look for every not-entered cause except `not_reached`.**
- **Warrant:** ST: the ceiling is "a 100% non-unique mutant kill rate … in every living universe of the mutant
  profile". A mutant the hook can enter and the first look did not is unmeasured ceiling.
- **Entries:** 5.
- **Issues:** **new**.
- **Acceptance:** a `holder_not_found` mutant is measured by the hook.
- **Acceptance from grounding (2026-11-14; fixtures in `LEDGER.md`):**
  - 0.15: the hook's second look runs in-process too, so the decorator fixture reaches the same verdict in both modes.

**B-receiver: the receiver binding consumed, not re-derived by name.**
- **Warrant:** CD §9.8.
- **Entries:** 29, 175.
- **Issues:** D#94.
- **Acceptance:** `TargetBinding.receiver_params` leaves the field guard's OPEN list.

### P6: Routing and evidence

**B-route: routing by resolved definition and observed reach.**
- **Warrant:**
  - ST, invariant 1;
  - R 2026-09-05 (entry 132), as recorded: "The system should never be tracing 1500 tests naively … to discover tests that are directly
    applicable to a function"; routing is the applicability bound (entry 97).
- **Entries:** 43, 48, 165, 169.
- **Issues:** **new**.
- **Decision:**
  - the module side closes by import-resolved, qualified reference;
  - it uses observed reach from an exact prior trace where one exists.
- **Acceptance:** a pure function with generic callee names routes its own tests, not thousands (re-measured).
  Measured while building B-exit (2026-11-14): converge on `converge.certificate_standing` routed 584 tests and was
  CUT, and on `cli._final_banner_status` routed 433 and timed out. Both are now pinned by hand truth tables; after
  B-route, both converge within the default budget.

**B-consult: named-but-unconsulted tests are traced.**
- **Warrant:** R 2026-09-05, as B-route: tests "directly applicable to a function" are the ones to consult, so a named
  one is traced, not handed back.
- **Entries:** 30, 48.
- **Issues:** **new**.
- **Decision:** as stated; audit's line-gap fact is converge's own (the `has_line_gap` lead, §7).
- **Acceptance:** an `unconsulted` line becomes observed or unexecuted.
- **Acceptance from grounding (2026-11-14; fixtures in `LEDGER.md`):**
  - 0.17: with a named-but-unconsulted test, audit and converge route the same state the same way.

**B-reach-score: `tests_run == 0` split.**
- **Warrant:** CD §3.1, row 1.
- **Entries:** 27.
- **Issues:** W#22 (part).
- **Decision:** no test exists, a scored gap (`no_test_ran`) · tests barred, named and not a gap (`barred`) ·
  subprocess-only, measured in the child via S2 or `incomplete_subprocess`.
- **Acceptance:**
  - `pytest_discovery.py`'s barred tests no longer count as measured gaps;
  - `_isolated_worker.py`'s subprocess-only reach no longer counts as a measured gap.

**B-redundant: redundancy and removal only from complete evidence.**
- **Warrant:**
  - CD §9.5;
  - CD §9.7: "An unmeasured input votes zero".
- **Entries:** 22, 24, 40, 50, 87, 91.
- **Issues:** W#37 (the deleted test), **new**.
- **Decision:**
  - redundancy is relative to the operators measured. A test is never redundant or removable where an operator that
    applies to the function is unsupported or withheld (B-universe's population). W#37: a test that alone exercised a
    handler's breadth was deleted because no operator asked that question;
  - unobserved reach or an untyped outcome is an unknown contribution, never "redundant";
  - kills from untyped tests are excluded;
  - `removal_safety` consumes the probe trace's reach qualification.
- **Acceptance (ground first):**
  - a test whose thread outlives it is neither listed redundant nor removable;
  - W#37's breadth-exercising test is retained, with the unsupported operator named.
- **Acceptance from grounding (2026-11-14; fixtures in `LEDGER.md`):**
  - 0.13: a test with `incomplete_subprocess`, `incomplete_thread` or `incomplete_preexisting_thread` reach is never
    listed redundant and never removed. A kept test's stated reason is true, and a test using a pre-built pool is
    counted;
  - 0.24: kills from untyped tests carry no weight in `mutant_complete`, the cover or redundancy, and a line only an
    untyped test runs names that cause.

### P7: Cross-run

**B-cache: validity by the observed basis of the result.**
- **Warrant:**
  - DS: "do not tool around the cache keys, whose completeness is a soundness property";
  - DS §7: "Determinism is the product";
  - R 2026-11-13 (entry 4), as recorded (invariant 4).
- **Entries:** 4, 20, 28, 48, 108, 139, 168.
- **Issues:** D#100, D#83, W#20.
- **Decision:**
  - a row stores the result's basis: the S1 footprint of the call plus its setup basis (the import-time execution of each
    module in the footprint, and the test's fixture setup), with every environment read and the value it returned;
  - a hit is valid only if every part of that basis still hashes the same and every recorded read returns the same
    value;
  - where any part of the basis is `unobserved`, the row is never served as a verdict: the result is measured fresh, or
    the row is kept as routing evidence only;
  - the engine identity is a code digest;
  - the same check applies to certificate currency (entry 139).
- **Acceptance:**
  - the `/tmp/vcprobe` probe measures fresh;
  - a module that captures an environment value at import re-measures when that value changes, with identical bytecode
    across the runs;
  - Wesker #20's case: a cold, a warm and a partly warm run give identical verdicts, including the kill matrix,
    first-killer attribution and redundancy.
- **Acceptance from grounding (2026-11-14; fixtures in `LEDGER.md`):**
  - 0.28: the import-capture fixture re-measures when the variable changes, and no removal is ever proposed from a
    served verdict whose basis was not revalidated.
- **From the read-only survey of every cross-repo code (2026-11-14):**
  - a replayed trace row is never admissible as proof. Today the cache restamps `provenance="replayed"` and keeps the
    stored `admissible` reason, where Wesker derives `refuse_replayed`, and the two modules' comments contradict each
    other on whether a hit may prove.

**B-merge: a shard merge is the unsharded measurement, or nothing.**
- **Warrant:**
  - CD §9.8;
  - ST, invariant 1: a function's verdict depends on its own operators and tests, so shards are scheduled by function.
- **Entries:** 20, 28.
- **Issues:** W#29, W#33.
- **Decision:**
  - every shard record carries S3, and the merge refuses on any disagreement;
  - shards are scheduled by function, not file.
- **Acceptance:**
  - shards with different caps or regimes refuse to merge;
  - `engine.py` is no longer a single 88-minute shard.

### Conditional (built only if grounding reproduces it)

**B-confidence: a hand-set confidence never reaches a verdict.**
- **Warrant:** DS §9 law 4: "Statistical components rank, never fence, never emit content."
- **Entries:** 29 (lead).
- **Decision:** if `ExecutableProperty.confidence` (set by hand by about thirty producers, persisted in `pins.json`)
  reaches any verdict surface, it leaves that surface; ranking keeps it.

---

## 7. Ground first (reproduce on current code before building)

Every lead the ledger carries has a home here. A lead that does not reproduce is recorded as closed in the ledger.

| Finding | Entry | The reproduction | If reproduced |
|---|---|---|---|
| Control in the mutant-left state voids a real kill | 56 | an accumulating module-level list mutant vs an authored-state control | B-control |
| `shared_state` misattribution | 52 | `1da374b`'s fixture under the B-control repro | B-control |
| Write-refusal attribution | 69 | `7c3d0d2`'s fixture: a test under `tmp_path`, a SWAP writing to the root | B-write |
| Memory rollup "NOT bounded" on a capped in-process run | 44 | a Linux in-process run with the default budget | B-memory |
| Instrument allocations charged to the mutant | 11 | a tight cap, a large instrument allocation during a test | B-instrument, B-memory |
| CPU time charges the instrument's threads (G-effort) | 11, B-effort | a mutant-free run, with and without the watchdog threads, CPU compared | S1 scoping |
| Removal probe ignores reach qualification | 91 | a test whose thread outlives it, under `audit --remove` | B-redundant |
| Wesker's effective rate excludes candidates; empty case 100 vs 0 | 108 | a probe-equivalent survivor; an all-unscored function, engine vs merge | B-classes |
| `not_proven` rendered installed | 6 | the decorator-wrapper shape, in-process vs isolated | B-install |
| The fallback labels a survivor "killable" with no search | 2 (`592de1f`) | force the classification fallback, read the row | B-classes |
| `has_line_gap` differs between audit and converge | 2 | a fixture reaching `close_the_gap` with an unconsulted line | B-consult |
| Audit's `--check-strict` never reads validity | 9 | an ungateable audit with no other open item | B-exit |
| The `"exception"` disjunct is dead (carried into `SUITE_DETECTION_KILLS` by `a3eb46c`) | 2 | does Wesker ever put `exception` in a `value_survivor_record`'s `killed_by`? | B-pairing |
| Memo-transparency premise: lines credited from an unobserved cold-memo run | 3 | a memo over a clock read; a non-first test that fails cold | S1 (one execution for lines and outcome) |
| Isolated worker's `sys.path` differs from the session's | 8 | a src-layout target in both modes | B-load |
| A superset suite pins less | 131 | the `typed_synthesis._extract` region | B-control |
| `repr` pins are hash-order dependent | 38 | a `frozenset[str]` return captured, replayed under two `PYTHONHASHSEED`s | B-golden |
| Untyped tests credited with kills | 22 | a legacy-route test in the kill matrix | B-redundant |
| `count_basis` "exact" from absence | 35 | a validity without the approximation flag | B-faults |
| `ExecutableProperty.confidence` hand-set | 29 | trace its readers to any surface | B-confidence |
| A bounded stop with a value witness beyond the bound (2026-11-14 review) | 16 | original returns `1`, mutant loops 11 times and returns `2`, step bound 10 | B-diverged |
| A value captured at import changes the result with identical bytecode and no read in the call (review) | 4 | a module reads an environment variable at import; the target returns it | B-cache, S1 |
| The audit hook emits nothing for `time.time()` or `os.environ.get()` (review) | 62 | an audit hook over a call making both reads, on the project interpreter | S1 |
| Restoring a target binding leaves a fixture's alias contaminated (review) | 56 | a fixture aliasing a module-level list; the mutant mutates it; restore the binding | S2, B-control |

**Already measured, with acceptance probes ready:**
- the stale verdict (entry 4, `/tmp/vcprobe`);
- `single_valued` on zero arguments (entry 46);
- the golden-refusal table (entry 25);
- `FAULT_OPEN` = 76 (entry 26);
- routing over-promotion (entry 43, live);
- the Writes divergence (entry 2, fixed `a3eb46c`).

---

## 8. Preconditions (P0)

- **Wesker `main`'s unpushed `43f76fb`** and its unformatted `docs/local_guards_check.py`: format it, then push (the
  founder's call).
- **The order-dependent `test_flag_over_an_unreadable_store_exits_2`** (it fails in the full suite and passes alone):
  ground it and fix it first, so every phase's gate reads clean.
- **The #143 records:** `complete-paired-repair/tasks.md` 14.3a C3 and `docs/REPAIR_WORKFLOW_2026-10-26.md` row C3 are
  marked REFUTED (entry 1): done with this change. The `block_fs_writes` boundary lands with B-sandbox.
- **The ledger and this plan in Detective**, so a fresh agent can recover them: done, this change (2026-11-14).

---

## 9. Crosswalk with `complete-paired-repair`, row by row

**Dispositions:**
- **verified:** the audit classified what it built correct;
- **refuted:** the audit classified it incorrect;
- **→ B-x:** an open row (or residue) built by that item, which closes when the item's acceptance holds;
- **open:** the audit reached no declared decision in it, so it stays there, untouched;
- **record:** a dated execution record, kept as history.

| Row | Disposition |
|---|---|
| 1.1, 1.2 | record (release; the founder's domain) |
| 1.3 | open; its currency check is B-cache's (entry 139) |
| 1.4 | open |
| 2.1 | verified (entries 88, 100) |
| 2.2 | → S1 (the one owned observation is the inventory's subject) |
| 2.3 | open: both cleanup orders, startup cancellation, inflight delivery. The rest was tested in 2.4a. S1 must keep all of it. |
| 2.4 | Detective reading the reach codes (W#17) → B-pairing; capture equality and pyinstrument stay open |
| 2.4a | verified (entry 36) |
| 2.5 | → B-instrument (W#29 self-measurement), B-merge (sharding) |
| 2.5a, 2.5b | record. Residues: `_build_mutant` over budget → B-effort; "can 180 minutes hold the run" → B-merge |
| 2.5c | record. Residues: the sharded run → B-merge; 12 over-budget functions → B-effort; a worker blocked on anything but a child → B-effort's named hang detector; W#45's `contained=False` memory stop → B-memory |
| 2.6 | → B-effort (entry 68) |
| 2.6a | verified (entry 66). Residues → B-effort: `STEP_PROBE_CAP`, the W#27 wall split, D#80 (3) |
| 3.1 | verified (entry 56, the argument copy) |
| 3.2 | verified (entry 138, R 2026-09-06) |
| 3.3 | verified (entry 62) |
| 3.4 | verified as containment (entry 69); the remedy's attribution → B-write if §7 reproduces it |
| 3.4a | verified (entry 63); D#143 → B-sandbox |
| 3.4b | verified (entry 62); D#143 → B-sandbox |
| 3.5 | open (D#108's witness-writing loop and slow copy/repr/rendering; entry 89 verified the loop's ending) |
| 3.5a | **contested by argument** (entries 52, 56: the control runs in the mutant-left state); the disposition is set by the §7 reproduction, → B-control if it reproduces |
| 3.6 | verified in part (entry 98); the round trips stay open |
| 3.7 | verified as containment (entry 14); its wall-clock unit → B-effort |
| 4.1 | → B-install (if §7 reproduces entry 6), B-bind, B-robust (entries 5, 6) |
| 4.2 | → B-identity (entry 75) |
| 4.2a | record; residue → B-identity |
| 4.3 | → B-identity (entry 60 verified the between-profile eviction) |
| 4.4 | helper routing → B-route; collected identity → B-identity; "empty synthesis vs unknown entry" stays open |
| 5.1 | → B-classes, B-pairing (entry 37; entry 108's rate finding is grounded first, §7) |
| 5.2 | → B-universe (entries 82, 92); warm/cold → B-cache |
| 5.3 | open (site census overlaps K-II); invalidation of historical evidence → B-cache |
| 6.1 | → B-classes, B-diverged, B-exit, B-pairing, B-load |
| 6.1a | verified (entries 67, 72, 74, 77) |
| 6.1b | verified (entries 42, 46's correct codes) |
| 6.1c | verified in part. D#76 is verified (entry 38; its lead → §7). D#96 and D#101 → B-golden. D#107's module side → B-route. D#110 is verified (entry 54) and widened by B-classes. D#134 → B-pairing. D#140 item 3 and D#89 stay open |
| 6.2 | → B-pairing (every observed cause), B-universe |
| 6.3 | open (round trips); its universe context → B-universe |
| 6.4 | verified in part (entries 29, 103, 118, 128); plugin disclosure on verdicts → B-universe |
| 7.1–7.4, 7.2a | open (the operator catalog; D2–D4 consistent, entries 80, 155) |
| 8.1 | open (E1) |
| 8.2 | → B-cache (entries 4, 168) |
| 8.3 | open (entry 106 verified recovery) |
| 9.1 | collected identity → B-identity; the rest stays open |
| 9.2 | → B-redundant (entry 87) |
| 9.3, 9.4 | open (entry 53 verified the recheck) |
| 9.5 | verified (entries 49, 50) |
| 10.1–10.4 | open (performance). Any key 10.2 adds is held to B-cache's footprint rule |
| 11.1 | → B-merge (function scheduling) and B-effort (budget units); the spawn workers stay open |
| 11.2, 11.3 | open |
| 12.1–12.3 | open |
| 13.1–13.3, 13.8, 13.9 | record |
| 13.4–13.7 | open |
| 14.1, 14.2, 14.4, 14.5 | record |
| 14.3 | open (process) |
| 14.6 | record; its C3 row is marked REFUTED (§8) |
| 14.3a A1 | **contested by argument** (entry 56: Def. 2.3 needs the AUTHORED state, not the mutant-left one); set by the §7 reproduction, → B-control if it reproduces |
| 14.3a A2 | verified (entry 54); widened by B-classes |
| 14.3a A3 | verified (entries 49, 50) |
| 14.3a A4 | verified (entry 40) |
| 14.3a B1 | verified as construction (entry 20); B-merge adds universe agreement and function scheduling |
| 14.3a B2 | consistent: declared margins, named with the verdict; B-effort keeps them as the bound's definition |
| 14.3a B3 | verified (entry 96); its root is B-instrument |
| 14.3a B4 | verified and refined: B-memory classifies by the original's run; B-exit codes each case |
| 14.3a C1 | verified (entry 47) |
| 14.3a C2 | verified (entry 95) |
| 14.3a C3 | **refuted** (entry 1); reverted `9edb5b4` → B-sandbox |
| 14.3a D1 | open (no declared decision reached) |
| 14.3a D2–D4 | consistent (entries 80, 155); open there as operator work |
| 14.3a E1 | open |
| 14.3a E2 | consistent (entry 87); B-redundant extends it |
| 14.3a E3 | superseded for the sandbox by the founder, 2026-11-13: "Yes to sandbox" |
| 14.3a E4 | the founder's |

---

## 10. Contact points with Knowability II (ruled, the founder, 2026-11-14: "Yup, these all seem fine to me")

1. **Constraint 1 vs B-classes' rename.** Constraint 1 builds K-II's survivor states "beside today's … `genuine_equivalent`".
   Ruled: B-classes renames it now, and the one constraint-block line that names it changes in the same commit.
2. **Constraint 9 ("`SCORED_DISPOSITIONS` is unchanged") vs B-diverged.** Ruled: constraint 9 is read against the
   corrected system, the baseline K-II builds on.
3. **D3 (the survivor state) vs B-classes.** B-classes lands the three-class structure, and D3 extends the candidate
   class (`dead_site · reachable_if · local_equivalent · masked · …`). Nothing to decide.

---

## 11. Rulings, and what stays open

Ruled by the founder, 2026-11-14: "Yup, these all seem fine to me":
- the spellings in §4;
- S1's CPU time and the instrument (§3);
- the Knowability II contact points (§10);
- **W1 (the missing boundary guards) comes after this build.** Until then, B-universe makes every verdict over a
  comparison name the guards not yet generated (Knowability II §3's `<` example);
- **new issues are filed one at a time**, when each item starts, and recorded in the queue then.

Still open: push timing per phase (asked per wave).
