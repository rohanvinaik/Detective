# Detective dataflow

What Detective is, what it does, and what flows where, as a checkable fact. Made 2026-12-29, read-only against the
code (nothing in `Detective/` was changed; this file and `docs/dataflow/detective_dataflow.py` are the only
additions). Traced with three tools per `~/Projects/SquishOS/ops/agents/reference/project-composition.md`: **aider-map**
(the PageRank symbol map), **Serena** (the real reference graph), **Apache Hamilton** (the DAG model —
`docs/dataflow/detective_dataflow.py`, ~35 nodes, each tagged by whether its value crosses the `converge --json`
seam; built and node-listed with `driver.Builder().with_modules(...).build()`).

Written up from the model and the live-run findings after the authoring session was compaction-locked to
read-and-report; the Hamilton model and the facts below are its product.

## A. The pipeline: input → output

**Takes:** a target file + function, the project root, the discovered test suite, and knobs (`two_sign`, supplied
`--input`s). **Measures** by driving Wesker (`engine.profile(..., full_matrix=True)` → a `ProfilingResult`),
**classifies** survivors (`engine.classify_survivors` → `equivalence.SurvivorReport`), **derives** the converge
verdicts, and **emits** `converge --json`: `{**asdict(ConvergeResult), "survivor_report": payload, "decision":
decision}` (cli.py:12170–12176). Uroboros consumes that payload.

## B. What crosses the `--json` seam, and what stays in-process (the σ(R)-relevant facts)

- **The kill relation is held in-process.** `audit.kill_relation_of(result, main_admits)` → `KillRelation(standing,
  matrix)` (audit.py:924), `matrix` = `mutant → every test that kills it`, non-empty only when `standing ==
  "full_matrix"`. No `ConvergeResult` field holds the raw relation. **But the per-test relation DOES cross,
  transposed:** `function_basis.admitted[].discharged.mutation_dims` is, per test, the mutants that test kills
  (engine.py:855–868, only under `kill_attribution == "full_matrix"`) — verified on a live `converge --json` run.
  Uroboros reads only `function_basis.obligations.mutation_dims` (residual.py:161) and **ignores `admitted[]`.**
- **The cover cardinality that crosses is GREEDY.** `minimal_test_count = len(minimal_cover_2axis(...))`
  (converge.py:3129, emitted 3264); `minimal_cover_2axis`'s own docstring: "It is NOT the smallest such set." It
  covers two axes — killed mutants AND covered lines. Uroboros reads it as σ̂ (`sigma.py:188, 325`), gated on
  `cover_standing == "full_matrix"`. The cover SET stays in-process; only the length crosses.
- `minimize.minimal_cover` (1-axis) and `redundant_tests`/`coverage_by_test` (1-axis) are **dead** — zero production
  callers (Serena: references are each other and tests only). The live path is the 2-axis cover. A spec that took
  `minimal_cover` for the live exact minimum named a dead greedy.
- `obligations.mutation_dims` is the mutant-id universe (killed ∪ survived), 1:1 with mutants — not a reduced basis.

## C. Orphans (the reveal)

- **`sigma_proxy_teaching_set` (scope.py:258) is dead** — `len(load_bearing_tests)`, a count of killers, not a cover;
  emitted only by `diagnose --json`, read by no renderer, no Uroboros reader, no converge reader (tests only).
  `load_bearing_tests` likewise.
- The dead 1-axis cover trio (`minimal_cover`, `redundant_tests`, `coverage_by_test`).
- `needed_candidates` (minimize.py) is greedy and used only by `audit` (suite-edit), not converge.

## D. Where the measurement role stands

σ(P,μ) is realized today as a **count of greedy-cover tests**. No minimum certificate or exact σ(R) is computed
anywhere on the converge path, though the per-test relation needed to compute one is in-process (and crosses,
transposed, via `function_basis.admitted[]`). Slice 3 Task D replaces the greedy count with the exact minimum over
the honest universe (excluding Wesker's `static_subsumed`), in place at the `minimal_test_count` site.

## E. Not covered

The Hamilton model is the core converge/measure path (~35 nodes), not every symbol. The trace cache, the isolated
worker boundary, SARIF/emission, and the `audit`/`diagnose`/`certify` verbs beyond their shared `function_basis` are
noted where they branch off but not modelled in full.

## Update — slice 3 Task D (landed in this commit)

This map above traced the pre-Task-D gap. Task D closes it: `minimize.exact_minimal_cover_2axis` now computes
`minimal_test_count` as the EXACT minimum two-axis cover over the honest universe (Wesker's `static_subsumed`
excluded, via the `"id: desc"` bridge), with a crossed `cover_exactness` (`exact`|`bounded`) standing. The dead
1-axis trio (`minimal_cover`, `redundant_tests`, `coverage_by_test`) is removed — the model's three tagged orphan
nodes for them (`detective_dataflow.py`) now document code that no longer exists. `sigma_proxy_teaching_set` /
`load_bearing_tests` remain as a Detective↔LintGate scope-map conformance field (σ nowhere); their retirement is
deferred to a LintGate-scope slice (Rohan, 2026-12-29). The Δσ selection over teacher questions (binding (b)) is a
later slice — the survivor→answer detection relation it would cover does not exist yet.
