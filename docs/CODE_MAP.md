# Detective code map

Read-only survey against the shared-language / cassette architecture (Uroboros ▸ Detective ▸ Wesker). Written 2026-12-27 at `0c5e390`. Nothing else in the repository was changed.

**Size.** 64 files under `Detective/`, 50,844 lines, 1,580 functions/methods, 77 classes. `cli.py` is 14,307 lines (28%) with 352 functions. 51 functions exceed 100 lines; 27 of those are in `cli.py`.

**How to read the two axes.** They are independent.
- **Cov** (reachability) is `pytest-cov` line+branch over the full suite, run once: total **89%** (13,743 stmts, 1,332 missed). `cli.py`, `__main__.py` and `__init__.py` are **omitted by `pyproject.toml` (`[tool.coverage.run] omit`)**, so 28% of the code has no reachability measurement. The suite finished with no failures (5 skips, 1 xfail).
- **Verdict** (thesis alignment) is judged against the actual thesis (two papers, summarised below), never against the in-repo docs and never against tests. KEEP instantiates the thesis, RE-DO plays a thesis role in a way the thesis contradicts, RETIRE is something the thesis does not call for. Totals: **38 KEEP, 9 RE-DO, 17 RETIRE** over 64 files. RETIRE means "not part of the σ measurement"; where Uroboros calls it today the row says so and the decision is Rohan's.

## (a) Module map

Verdicts are against the actual thesis (section "Thesis alignment" below), not the in-repo docs.

| File | Lines | Cov | Thesis role | Verdict | Why |
|---|---|---|---|---|---|
| `Detective/__init__.py` | 35 | omitted | outside-thesis | **KEEP** | Package. |
| `Detective/__main__.py` | 10 | omitted | outside-thesis | **KEEP** | Entry point. |
| `Detective/_contain.py` | 98 | 84% | σ-measure | **KEEP** | Deadline arithmetic: a cut is named, not a verdict. |
| `Detective/absorption.py` | 171 | 97% | sign-channel | **KEEP** | Guards "unknown never zero" in the code itself. |
| `Detective/adequacy.py` | 259 | 66% | outside-thesis | **RETIRE** | Adversarial benchmark of the decomposition transform; goes with decompose. Not called by Uroboros. |
| `Detective/array_inputs.py` | 86 | 88% | witness-search | **KEEP** | NumPy witness candidates (Python edition). |
| `Detective/atomic_store.py` | 302 | 99% | σ-measure | **KEEP** | Durable store hygiene. |
| `Detective/audit.py` | 2046 | 94% | certificate | **RE-DO** | Reports redundant tests from the kill relation through `minimize`, so it inherits the greedy-gain account; 2,046 lines. |
| `Detective/binding.py` | 456 | 70% | witness-search | **KEEP** | How a target is called (Python edition). |
| `Detective/budget.py` | 419 | 91% | outside-thesis | **RETIRE** | Efficiency axis (opcode counts, size ladder); the thesis calls for no efficiency measure. Uroboros does not call it (its `budget` is its own harness). |
| `Detective/call_sites.py` | 349 | 93% | witness-search | **KEEP** | Harvests call-site inputs as candidates. |
| `Detective/capabilities.py` | 245 | 100% | witness-search | **KEEP** | Declared environment preconditions: a stated premise, not a guess. |
| `Detective/capture.py` | 596 | 77% | witness-search | **KEEP** | Harvests real argument tuples as witness candidates (Python edition). |
| `Detective/censor.py` | 248 | 94% | learned-rule | **RE-DO** | Learned negative rule with a retained-plurality guard (σ̂ > 0): the right idea. But ’sigma_hat_after` is a hard-coded default of 1 (`promotion_ledger.py:220`), so the guard is not driven by a measured σ̂. |
| `Detective/certificates.py` | 196 | 96% | certificate | **KEEP** | Recorded terminal verdict per (target, definition). |
| `Detective/certify.py` | 1040 | 90% | certificate | **KEEP** | The loop that drives a function to a certificate. |
| `Detective/cli.py` | 14307 | omitted | sign-channel | **RE-DO** | The sign channel’s emitter and its renderer in 14,307 lines. `--json` is `asdict(result)` + `decision`; decisions are computed inside the renderer. The channel is right; its location and the missing survivor-level concept are wrong. |
| `Detective/cognitive_complexity.py` | 97 | 64% | outside-thesis | **RETIRE** | Sonar-style metric; no test module imports it. |
| `Detective/consumption.py` | 170 | 94% | sign-channel | **KEEP** | Every pinned decision is consumed. |
| `Detective/controller.py` | 228 | 98% | outside-thesis | **RETIRE** | Style-attention controller (SILENT/CONSTRUCTIVE/AMBIGUOUS/DESTRUCTIVE); not σ. |
| `Detective/converge.py` | 3339 | 83% | certificate / state-classify | **RE-DO** | The loop to the ceiling. `functionally_complete` (`converge.py:2948`) is True with candidate-equivalent survivors outstanding: an unproven "no distinguishing input found" does not block COMPLETE, and `decompose` consumes it as a proof. The thesis keeps UNKNOWN distinct from the substantive 0 (proven orthogonality). |
| `Detective/decompose.py` | 1164 | 71% | outside-thesis | **RETIRE** | Dependency-clustering refactor: a consumer of the proof (Uroboros calls `decompose --apply`), not the σ measurement. Move out of the core; Rohan decides. |
| `Detective/decompose_apply.py` | 1133 | 70% | outside-thesis | **RETIRE** | Applies the refactor. Same. |
| `Detective/distinction.py` | 604 | 96% | sign-channel | **KEEP** | Checks every consumer distinguishes every code. |
| `Detective/doctor.py` | 845 | 97% | sign-channel | **KEEP** | Names what blocks correct use; Uroboros reads it. |
| `Detective/emission.py` | 306 | 94% | outside-thesis | **RETIRE** | Cross-language emission gate. It emits code; it is not the cassette seam (a value language). Not called by Uroboros. |
| `Detective/engine.py` | 4409 | 83% | σ-measure / state-classify | **RE-DO** | Runs the perturbation universe and classifies survivors, but reads untyped Wesker dicts, imports Wesker privates, decodes `dimension`, and carries no operator concept up. `classify_survivors` (847 lines) mixes measuring with deciding. |
| `Detective/equivalence.py` | 3054 | 94% | state-classify / witness-search | **KEEP** | The resolution-state classification: killable / candidate-equivalent (UNPROVEN, never promoted) / crash class / blocked (with cause) / identical / history. Unknown stays distinct from resolved. Defects to fix inside: decodes `dimension` (`form_b_mode`), surfaces no operator concept, duplicates a history table. |
| `Detective/equivalents.py` | 203 | 99% | learned-rule | **KEEP** | The human oracle: `equivalent` is a substantive 0, `fence` a recorded must-not; a signed, scoped judgment with provenance. |
| `Detective/exits.py` | 423 | 99% | sign-channel | **KEEP** | One exit table by cause. |
| `Detective/extract.py` | 354 | 93% | outside-thesis | **RETIRE** | Proposes the pure decision to pull out; same. |
| `Detective/faults.py` | 96 | 95% | sign-channel | **KEEP** | Unmeasured never reads as clean. |
| `Detective/field_consumption.py` | 306 | 94% | sign-channel | **KEEP** | Every computed field is read or declared reflected-only. |
| `Detective/judgments.py` | 241 | 97% | outside-thesis | **RETIRE** | Style-judgment ledger for the taste plan; not the σ measurement. Goes with the plan layer. |
| `Detective/kappa.py` | 210 | 96% | learned-rule | **RE-DO** | Role fits (§7b κ), but it is a verbatim copy of Regenesis ’significance.py` run over a static call graph with promotion deferred. Nothing re-flows κ as rules are learned, and a call graph is not the rule graph the paper defines. Duplicates another project’s engine. |
| `Detective/ledger.py` | 547 | 95% | sign-channel | **KEEP** | Invocation record that makes the process axis decidable. |
| `Detective/line_flags.py` | 307 | 92% | learned-rule | **KEEP** | The same for the line axis. |
| `Detective/minimize.py` | — | — | certificate | **DONE (slice 3 Task D)** | `exact_minimal_cover_2axis` computes σ(R) as the EXACT minimum two-axis cover (kills ∪ lines) over the honest universe (Wesker's `static_subsumed` excluded), replacing the greedy count that crossed as `minimal_test_count`; the §5 case now reports 2, not 3. The dead 1-axis `minimal_cover`/`redundant_tests`/`coverage_by_test` are removed. `needed_candidates` stays greedy for the `audit`/suite-edit path (not the certificate). |
| `Detective/module_identity.py` | 234 | 96% | witness-search | **KEEP** | Resolves a file name so the measurement is about the right module. |
| `Detective/norms.py` | 90 | 96% | outside-thesis | **RETIRE** | Norms mining for style banks. |
| `Detective/parsimony.py` | 533 | 96% | outside-thesis | **RETIRE** | SICP advisory (its own docstring: never a proof). Uroboros calls `parsimony`. |
| `Detective/parsimony_map.py` | 225 | 83% | outside-thesis | **RETIRE** | Repo-scale SICP map. |
| `Detective/pins.py` | 184 | 100% | certificate | **KEEP** | Remembered tests: committed observations that keep earlier resolutions. |
| `Detective/plan.py` | 553 | 99% | outside-thesis | **RETIRE** | Assembly of that controller. Uroboros `--taste` calls `plan`, so retirement needs Rohan. |
| `Detective/plugins.py` | 295 | 99% | sign-channel | **KEEP** | Names a world fault (undeclared plugins). |
| `Detective/process_state.py` | 271 | 94% | σ-measure | **KEEP** | A measurement leaves the process as found: repeatability. |
| `Detective/promotion_ledger.py` | 290 | 99% | learned-rule | **RE-DO** | Same: the promotion loop runs on a conservative σ̂ default and a static κ. |
| `Detective/purity.py` | 496 | 94% | witness-search | **KEEP** | Decides whether a witness search is sound to run. |
| `Detective/reachability.py` | 761 | 91% | σ-measure | **KEEP** | Which tests could execute the target: the access side of the obligation. |
| `Detective/regime.py` | 710 | 84% | sign-channel | **KEEP** | Names how the repo runs its tests; Uroboros reads `regime --json`. |
| `Detective/rewrite.py` | 1011 | 92% | outside-thesis | **RETIRE** | Old-vs-new rewrite gate: uses the measurement as a proof, is not the measurement. |
| `Detective/samples.py` | 117 | 89% | witness-search | **KEEP** | Remembers supplied inputs. |
| `Detective/scope.py` | — | — | σ-measure | **SUPERSEDED (slice 3 Task D); field retirement deferred** | `sigma_proxy_teaching_set = len(load_bearing)` is no longer the σ source — the real σ(R) is `minimize.exact_minimal_cover_2axis`, and nothing reads this proxy as σ. It survives only as a Detective↔LintGate scope-map conformance field (the generated `test_scope_oracle.py` pins it via string keys; LintGate still emits it), so its removal is deferred to a LintGate-scope slice (Rohan, 2026-12-29). |
| `Detective/suite_edit.py` | 499 | 94% | certificate | **KEEP** | Applies confirmed deletions of redundant tests. |
| `Detective/survey.py` | 360 | 94% | outside-thesis | **RETIRE** | Finds pure decisions behind impure shells; Uroboros calls it, so Rohan decides. |
| `Detective/synthesis/__init__.py` | 12 | 100% | outside-thesis | **KEEP** | Package. |
| `Detective/synthesis/characterization.py` | 1121 | 87% | certificate | **KEEP** | Golden captures: tests that pin an observed behavior (a committed observation). |
| `Detective/synthesis/oracle_light.py` | 785 | 98% | certificate | **KEEP** | Executable properties from survivors: the test that resolves an obligation. |
| `Detective/synthesis/typed_synthesis.py` | 206 | 91% | witness-search | **KEEP** | Builds typed witnesses. |
| `Detective/synthesis/writer.py` | 512 | 94% | certificate | **KEEP** | Renders them (pytest, Python edition). |
| `Detective/templates.py` | 238 | 95% | outside-thesis | **RETIRE** | Computation-shape templates for performance taste. |
| `Detective/trial_journal.py` | 200 | 82% | outside-thesis | **RETIRE** | Journals decompose’s trial rewrite; goes with decompose. |
| `Detective/validity.py` | 1025 | 99% | sign-channel | **KEEP** | One normalizer of "may this measurement support a certificate?" into typed cut reasons. The model of the sign channel. |
| `Detective/verdict_cache.py` | 626 | 96% | σ-measure | **KEEP** | Content-keyed cache of the measurement; serves repeatability. Python-object coupling to Wesker dataclasses is the defect, not the role. |


Symbol-level navigation: `aider-map . | awk '/^Detective\//{p=1}/^tests\//{p=0}p'` (1,023 lines) or Serena `get_symbols_overview`. Largest functions (lines): `converge._converge_impl` 1274, `engine.classify_survivors` 847, `cli._build_parser` 699, `cli._converge_action` 418, `engine.profile` 415, `audit.audit_suite` 385, `cli._format_converge` 321, `decompose_apply._apply_decomposition_impl` 317, `cli._format_converge_terse` 281, `cli._derived_input` 255, `rewrite.verify_rewrite` 244. Hamilton does not apply (Detective is not a Hamilton dataflow project); skipped.

## (b) The two seams

### Below: Wesker → Detective (consumed)

| What crosses | Kind | Form today | Verdict |
|---|---|---|---|
| Kill/survivor records: `mutant_id`, `mutant`, `category`, `diff_summary`, `killed_by`, `mutated_line`, `dimension`, `change`, `killed_records` | VALUE | untyped `dict`, read with `rec.get("...")` in `engine.classify_survivors` | Values, but no declared schema on this side; Detective trusts key names. |
| `CategoryResult`, `ProfilingResult`, `MutationCategory`, `TraceEvidence` | VALUE (aggregates) | Python dataclasses imported by `engine`, `scope`, `verdict_cache`, `converge` | Language-specific: a Rust/C++ Wesker would have to emit Python objects. |
| Harness calls: `Wesker.ci` (24 imports), `Wesker.engine` (18), `Wesker.monitoring` (11), `interrupt`, `memory_guard`, `filter`, `trace_cache`, `line_coverage`, `isolation`, `pytest_discovery` | neither (in-process API) | 75 import statements; includes private names `_SESSION_BASELINE`, `_PROJECT_ROOT`, and Wesker's `_executable_lines`/`_trace_line_coverage` re-exported | The deepest cassette obstacle: the seam is Python module imports, not a language of values. |
| `CALL_MODES`, `YIELD_MODES` (`Wesker.mu_minus`) | VALUE (vocabulary) | imported in `equivalence.py` only to recognise a string | Used to **decode** `dimension`, not to receive a concept. |

Correction to the brief: Detective does **not** import `MU_MINUS_CATALOG` or `MuMinusOperator`. It imports only `CALL_MODES` and `YIELD_MODES`. Wesker has no function that maps a dimension or mode to a catalog key (`none`, `const`, …); the catalog's `modes` tuples (e.g. `("OUTPUT:return_none",)`) are the only link, and nothing reads them.

### Above: Detective → Uroboros (produced)

The channel is `converge --json` = `{**asdict(ConvergeResult), "decision": _decision_payload(Decision), exit_code, exit_meaning, exit_causes}` (`cli.py:12133`, `_emit_json` `cli.py:8843`).

| What crosses | Kind | Note |
|---|---|---|
| `survivor_report.verdicts[*]` = `asdict(MutantVerdict)`: `mutant_id`, `diff_summary`, `witness`, `killable`, `blocked_cause`, `history`, `dimension`, … | VALUE | `diff_summary` is a rendered source diff. Uroboros parses it today (`uroboros/nextstep.py:_boundary_hint`, `harness/line.py` reads it). That is re-derivation of a concept from raw data. |
| `dimension` (new, `0c5e390`) | VALUE | Objective truth, recorded once. Correct as a value. |
| `decision`: `code`, `route`, `step.{kind,remedy,argv}`, `plan`, `residual`, `state`, `final`, `universe`, `withheld` | CONCEPT | Detective's existing concept channel. The `Decision` docstring states the principle: JSON "carried the raw result and never the decision, so a consumer ... had to re-derive what the page routes on" (COMMUNICATING_DETERMINISM §9.8). |
| `cut_reasons`, `validity`, `exit_causes` | CONCEPT (typed codes) | Good shape, minted once at the adapter boundary (#60). |
| Per-survivor concept (is this a `none` fence?) | **absent** | No concept crosses at the survivor grain. Uroboros must decode `dimension` or parse `diff_summary`. |

## (c) Violations, ranked by cassette / shared-language harm

1. **Seam below is Python imports, not a value language.** 75 `from Wesker…` imports, pytest-specific `Wesker.ci`, private-name imports, and Python dataclasses as the aggregate carrier. A non-Python Wesker cannot be swapped in. Highest harm; structurally the largest change.
2. **No per-survivor concept above; `dimension` is decoded in two places.** Detective itself decodes it (`equivalence.form_b_mode`, `engine.py:4040`, `engine.py:4237` all parse `OUTPUT:<mode>:<line>`), and Uroboros is left to do the same or to parse `diff_summary`. `form_b_mode`'s own docstring admits "a dedicated sub_mode field on Wesker's mutant record would replace the parse" (D#140). Its docstring also says a Form A dimension "carries … no line", but Wesker mints `OUTPUT:{mode}:{lineno}` for return-site rewrites too (`Wesker/engine.py:2216`), so the comment and the `len(parts) < 3` guard look stale (review; not changed).
3. **Decision logic lives in the CLI.** `converge_next_action`, `_converge_decision`, `_final_banner_status`, `repair_measurement_route`, `_derive_input_plan` (each 150–195 lines) are decisions in a 14k-line renderer file. The `Decision` record is the right object, but computing it is entangled with presentation, and `--json` is the only machine path.
4. **Duplicated vocabularies.** `cli._HISTORY_CODES` vs `equivalence._HISTORY_DEPENDENT` (same two codes, two tables). Also `cli.py:12470` tests `text.startswith("OUTPUT_")`, a third spelling of the category prefix. Other `_*_CODES` tuples in `cli.py` (`_TASTE_CODES`, `_STORE_CAUSES`, `_UNOBSERVED_STANDINGS`) should be checked for an owner elsewhere. Candidates only; not each verified.
5. **`asdict` as the contract.** `--json` is whatever the dataclasses reflect. Governance (`field_consumption.py`, `tests/test_field_consumption_intent.py`) makes reflected-only fields deliberate, which is good, but the schema is implicit: no versioned, language-neutral declaration of the payload. A cassette needs one.
6. **Fat modules/functions (non-SICP shape).** `cli.py` (14,307), `engine.py` (4,409), `converge.py` (3,339), `equivalence.py` (3,054), `audit.py` (2,046). `_converge_impl` 1,274 lines and `classify_survivors` 847 lines each do many things and re-compute per-mutant facts inline (`_fact`, `_detecting_test`, `contradicting_fact`). 51 functions over 100 lines.
7. **Python-edition code mixed with seam-level code in one package.** `purity`, `binding`, `decompose*`, `synthesis/*`, `array_inputs`, `regime`, `plugins`, `capture` are Python/pytest specific. They are legitimate as the Python cassette, but nothing separates them from the language-neutral decision/vocabulary layer.
8. **Reachability gap.** `cli.py` is excluded from coverage by config, so its dead code is not detectable by this measurement. Lowest-coverage measured modules: `adequacy` 66%, `cognitive_complexity` 64%, `binding` 70%, `decompose_apply` 70%, `decompose` 71%, `capture` 77%, `trial_journal` 82%, `converge`/`engine` 83%, `parsimony_map` 83%, `regime` 84%. Missed-line lists are in the run log; none is a confirmed dead symbol.

## Thesis alignment

**Thesis (Semantic Specification Learning §§1–5 and joint-space phase; Significance Weighting §§1–9).** A finite space of admissible readings is resolved by committed observations; a learned, signed, scoped rule with a recorded derivation enables further resolutions. 0 is a substantive result (orthogonality) and UNKNOWN is never 0. Significance picks the next question by (a) what must be distinguished, (b) certificate cost σ(R), the minimum cost of a feasible test set detecting every member of the residual, choosing the query that drops residual cost and not the one with the largest immediate coverage, and (c) budgeted access, never one uncalibrated score. κ re-flows as rules are learned. In the program domain the three projects instantiate σ(P, μ±): Wesker generates the perturbations, Detective measures the space, Uroboros runs the learning conversation. A surviving mutant is an unresolved obligation; the suite is the certificate.

**Detective's role is the σ(P, μ) measurement**, in four parts: the σ measurement (the perturbation universe and the survivors), witness search (candidate resolving inputs), the certificate (the tests that detect, and their cost), the resolution-state classification, and the epistemic sign channel to Uroboros.

### What fits
- **Resolution-state classification is the strongest fit.** `equivalence.py` keeps killable, candidate-equivalent (labelled UNPROVEN, "never promoted to equivalent"), crash class, blocked (with a named cause), identical and history-dependent as separate states. Unknown is not resolved. The human `flag` oracle (`equivalents.py`) records a substantive 0 (`equivalent`) or a must-not (`fence`) with provenance: the paper's signed, scoped, recorded judgment.
- **The sign channel is built and guarded.** `validity.py` (typed cut reasons), `exits.py`, `faults.py`, `absorption.py` ("an unmeasured input votes zero" is forbidden), `distinction.py`, `consumption.py`, `field_consumption.py`, and the `Decision` record in `converge --json`. This is the epistemic-sign machinery of COMMUNICATING_DETERMINISM, and it works: Uroboros consumes `decision` (`harness/decisions.py`).
- **Two-sign σ(P, μ ∪ μ⁻)** is in the universe (`--two-sign`).

### What does not fit (the RE-DO findings)
1. **σ(R) is now computed exactly (slice 3 Task D).** `minimize.exact_minimal_cover_2axis` is the EXACT minimum two-axis cover over the honest universe (Wesker's `static_subsumed` excluded) — the σ(R) SIGNIFICANCE_WEIGHTING §5 defines, replacing the greedy `minimal_cover` that could pick a test (A) the minimum certificate ({B,C}) omits; on the §5 case it reports 2, not 3, and it is what crosses as `minimal_test_count` for Uroboros's budget-routing σ. The dead 1-axis `minimal_cover` is removed. `scope.sigma_proxy_teaching_set` is no longer read as σ (kept only as a LintGate-conformance field; retirement deferred). Not addressed here: the Δσ **selection** over teacher questions (binding (b)) — it needs a survivor→answer detection relation that does not exist yet.
2. **UNKNOWN is absorbed into COMPLETE.** `converge.py:2948` `functionally_complete` ignores `candidate_equivalent`, and `decompose` and the receipt baseline consume that boolean as a proof. The page says "modulo N unproven-equivalent", but the machine value is True. The thesis keeps unknown apart from the proven 0.
3. **No operator concept crosses up** (the original finding). The per-survivor sign Uroboros needs is decoded from `dimension` in two layers.
4. **Learned rules and κ are not live.** `kappa.py` is a verbatim copy of another project's engine over a static call graph, with promotion deferred. `censor`/`promotion_ledger` run on a default σ̂ of 1 rather than a measured one, so the retained-plurality guard (σ̂ > 0) does not see the real space. Nothing re-flows κ as a rule is learned.
5. **The seam below is Python imports and the seam above also leaks.** Uroboros imports Detective privates (`harness/junction_observer.py`: `_suite_path`, `_outcome`, `_bounded_work`, `_import_line`) and keeps a second parser of `diff_summary` (`nextstep.py`). Both mean the shared language is incomplete on Detective's side.

### What the thesis does not call for (the RETIRE group)
17 files: `budget`, `judgments`, `decompose`, `decompose_apply`, `trial_journal`, `adequacy`, `rewrite`, `emission`, `controller`, `plan`, `norms`, `templates`, `survey`, `extract`, `parsimony`, `parsimony_map`, `cognitive_complexity`. These are the style/refactor/performance layers (DETERMINISTIC_SICP) and the refactor proof consumers. They use the measurement; they are not it. Uroboros calls `decompose`, `plan`, `survey`, `parsimony`, `extract` today, so retire means "move out of the σ core", not delete, and it is Rohan's call. `budget`, `adequacy`, `emission`, `norms`, `templates`, `cognitive_complexity` are not called by Uroboros.

### Tests to delete or revise (stale pins; candidates, not ground truth)
Tests that pin wrong-per-thesis behavior should die with it, not be kept to protect it. Counts are test modules importing the module by name.
- Pin the greedy rule: tests of `minimize` (6 modules), `needed_candidates` use in `audit` tests, `scope` sigma-proxy tests (10 scope modules). Replace with tests of σ(R) / residual-cost drop, including the A/B/C example.
- Pin `functionally_complete` ignoring candidate-equivalents: among the 57 modules importing `converge`; locate by grepping `functionally_complete` and `candidate_equivalent`.
- Pin the `dimension` decode and the Python-object coupling: `test_stale_history_intent.py`, `test_field_consumption_intent.py:210`, `test_removal_reach_intent.py`, `test_routing_failure_is_named_intent.py`.
- Pin RETIRE modules (die with the code or move with it): decompose 8 + decompose_apply 25, rewrite 30, parsimony 16 + parsimony_map 3, plan 10, survey 5, extract 3, controller 6, adequacy 3, budget 3, norms 3, emission 3, trial_journal 2, templates 1.
- Pin `kappa` (4), `censor` (4), `promotion_ledger` (7) as they stand: revise when κ is made to re-flow.

## (d) Work needed ("new process")

Ordered; each is Detective-side unless it says Wesker.

1. **(Wesker) Mint the operator concept with the record.** Add `operator` (the catalog `key`, e.g. `none`) to the mutant record, or a pure `operator_of(dimension) -> key | ""` over `MU_MINUS_CATALOG`. Detective then passes it through. One owner for the mode→key table.
2. **Add `operator` to `MutantVerdict`** (appended last, additive-default `""`, like `dimension`), populated in `engine.classify_survivors` from the record, and register it in the field-consumption governance test. Keep `dimension` as the value.
3. **Delete the decode.** Replace `form_b_mode(rec["dimension"])` by the concept (Form B mode or operator from Wesker); remove `_FORM_B_MODES` and the `CALL_MODES`/`YIELD_MODES` imports. Fix or remove the stale "Form A has no line" docstring. Revise the tests listed above.
4. **Declare the payload schema.** A versioned, language-neutral description of `converge --json` (values vs concepts), so a Rust/C++ edition can emit it and Uroboros can pin it. Replace `asdict` as the implicit contract at the seam, keeping the reflected-only governance.
5. **Define the Wesker→Detective value language** and read through it: a typed record schema instead of `rec.get`, plus a small interface for the harness operations now taken by `Wesker.ci`/`monitoring`/`engine` imports (75 sites). Stop importing Wesker private names.
6. **Extract decisions from `cli.py`** into library modules that compute `Decision` once; leave `cli.py` rendering and argument parsing. Break up `_converge_impl`, `classify_survivors`, `_build_parser`, and the other >150-line functions. Merge `_HISTORY_CODES`/`_HISTORY_DEPENDENT` into one owner.
7. **Separate the Python edition** (`purity`, `binding`, `decompose*`, `synthesis/*`, `regime`, `plugins`, `capture`, …) from the language-neutral core so the cassette boundary is a package boundary.
8. **Compute the certificate the thesis defines.** Replace greedy-by-gain with σ(R) (exact on the small matrices Detective sees, or a stated bound otherwise), and order the next question by residual-cost drop (§5's `Δσ(e | R)`). Delete the tests that pin the greedy choice.
9. **Make completion three-valued.** `functionally_complete` must not be True while candidate-equivalent survivors are unresolved without saying so in the value; `decompose` and receipts must consume that distinction.
10. **Drive σ̂ and κ from the measurement, or remove them.** Feed `censor`/`promotion_ledger` the real σ̂, and re-flow κ as rules are learned, or retire them with the rest of the unwired learning layer.
11. **Move the RETIRE group out of the σ core** (Rohan decides per row, since Uroboros calls five of them).
12. **Close the reachability gap**: include `cli.py` in coverage (or measure it separately) so dead code there is visible.

## (e) Recommendation: surface the operator concept

**Yes. Detective should hand the operator concept up on the verdict, and it should not be the one that derives it.**

- `dimension` is a VALUE and is correctly recorded. It stays.
- The thing Uroboros needs (a `none` fence) is a CONCEPT, and the architecture makes the lower layer produce it. The correct producer is **Wesker**, which owns both the mode generation and `MU_MINUS_CATALOG`. Detective does not currently hold the catalog (it imports only the mode tuples), so the lead's premise that Detective can map via a catalog it "already imports" is not true; mapping inside Detective would mean importing the catalog and writing a lookup that Wesker should own.
- Concretely: Wesker emits the catalog key with each record (work item 1); Detective adds a `MutantVerdict.operator` field that carries it through the asdict `--json` (item 2) and uses it in place of its own `dimension` parse (item 3). Uroboros then reads `verdict["operator"]` as a clean operation and never decodes `dimension` or `diff_summary`.
- If Wesker cannot change first, an interim Detective-side lookup is possible but keeps the duplicated table; label it as temporary.
- Detective already has a concept channel for decisions (`decision` in `--json`); the survivor-grain concept belongs on the verdict, not in `decision.state`, because it is per mutant.
