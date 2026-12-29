# Detective dataflow

What Detective is, what it does, and what flows where, as a checkable fact. Made 2026-12-29, refreshed to HEAD `bd3c5d8` (slice 3 complete, slice 4 `completion_state`), read-only against the
code (nothing in `Detective/` was changed; this file and `docs/dataflow/detective_dataflow.py` are the only
additions). Traced with three tools per `~/Projects/SquishOS/ops/agents/reference/project-composition.md`: **aider-map**
(the PageRank symbol map), **Serena** (the real reference graph), **Apache Hamilton** (the DAG model —
`docs/dataflow/detective_dataflow.py`, ~37 nodes, each tagged by whether its value crosses the `converge --json`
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
- **The cover cardinality that crosses is EXACT (or a named bound).** `minimal_test_count` is the size of
  `minimize.exact_minimal_cover_2axis(matrix, lines, subsumed_ids)` (converge.py:3184), the exact minimum two-axis
  cover over the HONEST universe (Wesker `static_subsumed` excluded from the kill obligations). `cover_exactness`
  (`exact` | `bounded` | `""`, converge.py:490) crosses beside it; `bounded` means the search budget was spent and
  the count is the greedy upper bound. Uroboros reads σ̂ only when `cover_standing == "full_matrix"` AND
  `cover_exactness == "exact"` (sigma.py:296-341). The cover SET stays in-process. `minimal_cover_2axis` (greedy,
  "NOT the smallest such set") now backs only the exact cover's upper bound, `redundant_2axis`, `needed_candidates`
  and the audit cover.
- **`static_subsumed` is the honest-universe input.** `redundant_2axis(..., subsumed_ids=)` (minimize.py:204;
  converge.py:3176), the audit cover (audit.py:1269-1273) and `needed_candidates` (audit.py:1486-1491, `_removal_needs`)
  all read the honest matrix since `daefd0b`. Still open (logged slice-6 item): `redundant_tests` is the complement of
  the GREEDY honest cover while `minimal_test_count` is the EXACT cover, so the two can disagree on a matrix where
  greedy is not minimum.
- **`completion_state` is report-only.** `completion_state(functionally_complete, candidate_equivalent)` (converge.py:2076,
  pure) gives `incomplete | unknown | complete`; it crosses as `ConvergeResult.completion_state` (3317). Its only
  in-Detective readers are the two banner functions, `_completeness_verdict` (cli.py:2125) and
  `_final_banner_status` (cli.py:2389), each under `result.complete`. `complete`, `standing`, `basis_action`,
  `has_open_obligations` and admission do not read it. `unknown` renders as the calm residue-first `◦` banner.
- `obligations.mutation_dims` is the mutant-id universe (killed ∪ survived), 1:1 with mutants — not a reduced basis.

## C. Orphans (the reveal)

- **`sigma_proxy_teaching_set` (scope.py:258) is dead** — `len(load_bearing_tests)`, a count of killers, not a cover;
  emitted only by `diagnose --json`, read by no renderer, no Uroboros reader, no converge reader (tests only).
  `load_bearing_tests` likewise.
- The dead 1-axis cover trio (`minimal_cover`, `redundant_tests`, `coverage_by_test`) was removed in slice 3 Task D; the model no longer carries them.
- `needed_candidates` (minimize.py:222) is greedy and used only by `audit` (suite-edit, audit.py:1491), not converge; it reads the honest matrix.

## D. Where the measurement role stands

σ(P,μ) is realized as the EXACT minimum two-axis cover over the honest universe (`minimal_test_count`), with `cover_exactness`
naming whether the minimum was proven. The per-test relation still stays in-process (and crosses transposed via
`function_basis.admitted[]`). Kappa, censor and the promotion ledger (`kappa.py`, `censor.py`, `promotion_ledger.py`)
run over a STATIC call graph with a hard-coded σ̂ (`sigma_hat_after=1`) and are off the converge path.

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
