"""The converge loop — drive a function toward its mutation ceiling.

Each pass: diagnose → synthesize oracle-light properties → keep only those that
*hold on the unmutated function* (a property that fails on the baseline is a
broken test, never written) → write → re-profile. Stops at the ceiling (0
survivors) or when a pass makes no further progress — the oracle-light-addressable
floor. The needs-oracle survivors that remain are, by definition, the ones that
require an expected value a human or an LLM proposer must supply.

References:
    §        docs/theory/deterministic_sicp/DETERMINISTIC_SICP.md
    Q8       docs/theory/NEGATIVE_SPECIFICATION.md §18
    S-codes  docs/CORRECTNESS_REPAIRS_2026-09-08.md
    W-codes  docs/OPEN_ITEMS.md
"""

from __future__ import annotations

import ast
import contextlib
import hashlib
import math
import os
import re
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Any

from Wesker.ci import relevant_test_files, walk_functions
from Wesker.engine import ProfilingResult, estimate_universe_size, greedy_coverage_guarantee
from Wesker.filter import filter_categories
from Wesker.monitoring import MonitoringUnavailable

from ._contain import budget_is_exhausted, contained_stdout, remaining_budget_ms
from .binding import ReceiverFactory, parse_receiver_factory, resolve_execution, wrap_callable
from .capabilities import capability_identity, render_clock_freeze, render_env
from .certificates import (
    MUTANTS_DIVERGED,
    MUTANTS_DIVERGED_AND_UNDETERMINED,
    MUTANTS_MEMORY_CUT,
    MUTANTS_UNDETERMINED,
)
from .certify import (
    PytestVerification,
    PytestWiring,
    _write,
    origins_of_tests,
    run_pytest_verification,
    synth_filename,
    wire_pytest,
)
from .engine import (
    ROUTING_FAILED,
    FunctionBasis,
    _load_original,
    _resolve,
    classify_survivors,
    function_basis,
    profile,
    representative_site,
    worker_mem_limit_mb,
)
from .equivalence import (
    SourceExpr,
    SurvivorReport,
    _stretched_wall,
    literal_source,
    structural_input_difficulty,
    structural_shape,
)
from .line_flags import classify_missing_lines
from .minimize import exact_minimal_cover_2axis, missing_lines, redundant_2axis, strip_foreign_evidence
from .process_state import declared_roots, restores_process_state
from .purity import environment_reads, is_pure, uncovered_env_reads, world_effects
from .suite_edit import nodeid_function_name
from .synthesis.characterization import (
    GoldenCapture,
    capture_golden,
    corroborate_captures,
    distinction_pin_lines,
    golden_assert_line,
    golden_capture_disposition,
    machine_probes,
    machine_specific_probe_hit,
    value_capture_coupling,
)
from .synthesis.oracle_light import (
    ExecutableProperty,
    _import_line,
    generate_executable_property,
    property_identity,
)
from .synthesis.writer import (
    foreign_generated_test_names,
    golden_row_properties,
    individual_test_names,
    render_module,
)
from .validity import (
    MeasurementValidity,
    denominator_standing,
    floor_cause_standing,
    measurement_cut_kind,
    normalize_validity,
    unresolved_mutant_records,
)
from .verdict_cache import wesker_policy_id

# Fast mode tests this many greedily-selected mutants per category per pass. Greedy
# (1−1/e)-optimal coverage means a small budget kills nearly every killable mutant on the
# first pass, and the multi-pass windows finish the rest. ≤5 is often already exhaustive
# for well-decomposed code (Wesker README); 8 gives margin. Empirically tunable.
_FAST_MAX_PER_CATEGORY = 8


@dataclass(frozen=True)
class ConvergeIteration:
    """One pass: survivors observed, and sound properties written afterward."""

    survivors: int
    written: int


def swap_budget_disclosure(withheld: int, generated: int, census_available: bool = True) -> str:
    """Whether the argument-order BUDGET narrowed this run, and how (pure — pinned).

    Wesker policy 7 asks about every PAIR of positional arguments at a call site, selected greedily
    under a hard budget. What the budget does not reach is WITHHELD: the engine counts it, and until
    something renders that count no user can tell a narrowed measurement from a complete one — which
    is the exact shape this project refuses, absence of evidence wearing the costume of evidence of
    absence. The census carries the number; this decides what it OBLIGES the report to say.

    FOUR states, because they ask the reader for different things — and the fourth is the one this
    decision originally got WRONG. It returned ``not_budgeted`` when the engine published no census
    at all, which made "the engine measured, and withheld nothing" and "no engine told us anything"
    share a signifier, and an intent test pinned that blur as though it were the design. The README
    is unambiguous: *measured and clean, measured and wrong, not measurable this run, not measurable
    by anyone* are four different facts, and a tool that blurs them has opinions, not knowledge.
    Defaulting an absent measurement to zero is assuming what was not established.

    * ``unavailable`` — the engine reported no argument-order census (an older Wesker, or a row
      without the count). Checked FIRST, because it is not a fact about the call site at all: it is
      the absence of the measurement, and nothing about withholding can be concluded either way.
    * ``not_budgeted`` — the engine measured and withheld nothing. The report stays SILENT: a
      withholding line on a run that withheld nothing teaches readers to ignore it on the runs
      that matter.
    * ``budgeted_partial`` — some pairs asked, some not. The certificate stands for what it
      measured; the count rides alongside as its evidence, and the reader is owed a way to close
      the rest (a distinguishing ``--input``, or a narrower interface).
    * ``budgeted_none`` — candidate pairs exist and NOT ONE was asked. Distinct from partial
      because no argument-order evidence was gathered, so there is nothing to be partially
      confident about.

    Note what this never returns: a failure. A withheld question is not a gap the suite left open —
    it is a question the POLICY declined to ask, and the two have different remedies. Spending the
    budget changes the recorded evidence state; it never changes what "verified" means.
    """
    if not census_available:
        return "unavailable"
    if withheld <= 0:
        return "not_budgeted"
    if generated > 0:
        return "budgeted_partial"
    return "budgeted_none"


def _swap_census_counts(profile) -> tuple[int, int, bool]:
    """(withheld, generated, AVAILABLE) argument-order questions, off the engine's operator census.

    The census is keyed by Wesker's ``MutationCategory`` enum in-process, so match on the member's
    ``value`` rather than importing the enum — Detective resolves against a FLOOR Wesker.

    The third element is the whole point, and its absence was a defect. This used to return
    ``(0, 0)`` when no census existed, which an older engine and a genuinely unwithheld call site
    reported IDENTICALLY. "We asked and nothing was withheld" is a measurement; "no engine told us"
    is the absence of one, and a zero standing in for the second is an assumption, not a reading.
    Every way of failing to learn the count reports ``available=False``: no census attribute at
    all, an empty one, no SWAP row, or a row that does not carry the key.
    """
    census = getattr(profile, "operator_census", None) or {}
    row = next((r for cat, r in census.items() if getattr(cat, "value", cat) == "SWAP"), None)
    if not isinstance(row, dict):
        return 0, 0, False  # no census, or no SWAP row: nothing was reported
    generated = int(row.get("generated", 0) or 0)
    if "withheld" not in row:
        return 0, generated, False  # a policy-6 row: it never answered this question
    return int(row.get("withheld", 0) or 0), generated, True


def ungateable_standing(cut_reasons: tuple[str, ...]) -> str:
    """The standing of a measurement that cannot support a certificate, from WHY (Wesker#27, pure — pinned).

    ``ungateable`` is the umbrella and the default: it is the standing whenever any reason beyond the
    two per-mutant ones is present, or none is recorded (a refusal with no reason is not narrowed by
    inventing one). Only when every cut reason is a mutant that reached no verdict does the standing
    name which:

    * ``mutants_diverged``      — only ``step_budget_exceeded``: the loop budget stopped a mutant.
    * ``mutants_undetermined``  — only ``mutant_wall_undetermined``: a liveness wall fired.
    * ``mutants_diverged_and_undetermined`` — both, and nothing else.
    * ``mutants_memory_cut``    — only ``memory_cut`` (Wesker #45): the isolated worker's memory cap stopped
      a mutant. Its remedy (raise ``--mem-limit-mb`` only if the tests need more, else nothing) is neither
      of the others', so it never shares their sign; beside either of them the standing is the umbrella
      ``ungateable``, whose ``cut_reasons`` name each.

    No state is a kill or a survivor, and they never share a sign: the remedies differ.
    """
    reasons = set(cut_reasons)
    if reasons == {"memory_cut"}:
        return MUTANTS_MEMORY_CUT
    diverged = "step_budget_exceeded" in reasons
    undetermined = "mutant_wall_undetermined" in reasons
    if not (diverged or undetermined) or reasons - {
        "step_budget_exceeded",
        "mutant_wall_undetermined",
    }:
        return "ungateable"
    if diverged and undetermined:
        return MUTANTS_DIVERGED_AND_UNDETERMINED
    return MUTANTS_DIVERGED if diverged else MUTANTS_UNDETERMINED


def certificate_standing(
    functionally_complete: bool,
    line_complete: bool,
    stale_target: bool,
    verification_ran: bool,
    verification_ok: bool,
    admits_certificate: bool = True,
    floor_failing: bool = False,
    floor_caused: bool = False,
    cut_reasons: tuple[str, ...] = (),
) -> str:
    """What a converge result is entitled to CLAIM — one code, read by every surface (#17/#38).

    (pure — pinned; since B-exit by a hand-written truth table over its whole input space,
    `tests/test_exit_table_intent.py`, because its covering set is codebase-scale and converge on it is CUT.)
    Extracted because the same question was being answered in three places and
    they disagreed. The engine computed ``stale_target`` and a typed ``verification``; the CLI
    consumed both; ``ConvergeResult.complete`` consulted only the verification; and the MCP
    renderer consulted NEITHER, going straight to "DONE: every killable mutant is killed".
    Measured, a result with ``stale_target=True`` and nothing else wrong returned
    ``complete == True`` — a verdict over a source that moved under the run, presented as a
    certificate. Each surface re-deriving its own narrower proxy of the same signal is the
    failure this splits out: there is now one derivation, and consuming it is not optional.

    ``stale`` — the target file changed during the run, so the measurement describes a source
    that no longer exists. Checked FIRST and reported as its own state rather than folded into
    ``incomplete``: a stale run's kill-count and line gap are not small, they are MEANINGLESS,
    and "incomplete" invites the reader to go close a gap computed against moved lines.

    ``floor_failing`` — a test that is this function's business (it killed a mutant or executed a
    line, `audit.function_failing_tests`) FAILS on current code (#114). The suite is the floor of the
    sandwich: a squeeze to the ceiling over a floor that does not hold certifies nothing, and a
    characterization written over it pins behaviour the intent test says is wrong. Ranked below
    ``stale`` and ``ungateable`` (a measurement that cannot be trusted outranks what it observed, as
    audit's own ladder ranks a blocked measurement above a failing test) and above ``unverified``,
    whose remedy — fix the proof basis and re-run — is the wrong one here: whether the TEST or the
    CODE is wrong is a call only a person may make.

    ``floor_caused`` — the measurement is refused ONLY for reasons the failing floor itself caused
    (`validity.floor_cause_standing`): a mutant whose every failing test fails the same way against the
    original because that test fails at baseline. That refusal must not outrank the floor it comes from,
    so it does not displace ``floor_failing`` below. A measurement that could not RUN (any other reason)
    still outranks a failing suite, as it always has.

    ``cut_reasons`` — why the measurement does not admit a certificate (`validity` reasons). Read to NAME
    an ``ungateable`` standing (`ungateable_standing`): a refusal whose every reason is a mutant that
    reached no verdict is ``mutants_diverged`` / ``mutants_undetermined`` (Wesker#27), not the generic
    ``ungateable``. Defaults empty, which keeps the umbrella. And read for a REACH GAP (B-exit;
    `validity.measurement_cut_kind` reads ``reach_gap``): when every reason is a mutant no test reached,
    the measurement is sound and the suite has no test that calls the function — a gap the reader closes
    with a test, so the standing is ``incomplete``, never ``ungateable``. The certificate stays withheld
    (``complete`` still requires admission), and the page agrees with the exit's ``1``.

    ``unverified`` — the proof basis ran under real pytest and did not come back green
    (tests_failed / collection_failed / runner_missing / timed_out / no_tests). A mutation score
    can be perfect while the file Detective wrote does not run in the consumer's own pytest.

    ``incomplete`` — an honest, well-measured gap. This is the only state that means "do more work".

    ``complete`` — every axis discharged. Note what the gate does NOT require: that a
    verification RAN. A None verification (the run was already incomplete on another axis, so
    the subprocess was never paid for) falls through, exactly as before, so nothing that never
    had a verification changes meaning.
    """
    if stale_target:
        return "stale"
    # WESKER'S OWN VALIDITY VERDICT, consumed rather than re-derived (#60). Wesker returns
    # `is_gateable=False` for a cut or UNCONTAINED measurement — including a baseline trace worker
    # that could not be stopped (#19) — and that is independent of `budget_exhausted`, which is
    # the proxy Detective keyed on. Measured, with a test blocked in `time.sleep` where an async
    # exception cannot land:
    #
    #     Wesker:    is_gateable=False  coverage_depth='cut'  trace_truncated=[...]
    #     Detective: ✓ COMPLETE · 11/11 killed   budget_exhausted=False  cut_phase=''
    #
    # An upstream refusal weakened at the integration seam is the purest form of the
    # measurement/decision gap: the engine computed the fact and the consumer asked a narrower
    # question. Ranked above `unverified` and `incomplete` because a measurement that is not
    # valid cannot support EITHER claim — "incomplete" would send the reader to close a gap the
    # numbers never established.
    #
    # ABSORBING (#60): the consumed value is `admits_certificate` (gateable AND no cut reason), not
    # the raw `gateable` this used to read. They differ exactly when the engine reports gateable
    # while a cut / uncontained-worker / ambiguous-module-identity reason is present — and reading
    # the narrower boolean let such a run stand COMPLETE. The caller (`ConvergeResult.complete`)
    # now passes `self.admits_certificate`, sourced from the single normalized `MeasurementValidity`.
    #
    # Defaults True: a caller that has not established validity must not silently acquire the
    # refusal, exactly as with `verification_ran`.
    reach_gap = not admits_certificate and measurement_cut_kind(list(cut_reasons)) == "reach_gap"
    if not admits_certificate and not (floor_failing and floor_caused) and not reach_gap:
        return ungateable_standing(cut_reasons)
    if floor_failing:
        return "floor_failing"
    if verification_ran and not verification_ok:
        return "unverified"
    # A reach gap is never `complete`, whatever the axes say: the certificate is withheld (B-exit).
    if reach_gap or not (functionally_complete and line_complete):
        return "incomplete"
    return "complete"


def should_verify_reproducibility(
    execution_mode: str,
    functionally_complete: bool,
) -> bool:
    """Require isolated verification before shared-state evidence certifies (#B, pure — pinned).

    Even a fully killed profile can hide an unstable disposition. Every would-be
    certificate measured outside isolation therefore needs the check. An incomplete
    result already refuses; an isolated result already used the required execution
    mode, although isolation alone does not establish universal determinism.

    A third parameter, ``has_candidate_equivalent``, was once passed here and never read — kept
    "for compatibility" with nothing, since both callers are in this repo. A parameter a decision
    does not consult is a claim that it might, which is exactly the kind of thing a reader has to
    disprove by reading the body; it is gone rather than documented.
    """
    return execution_mode != "isolated" and functionally_complete


def reproducibility_verdict(survivors_a: tuple[str, ...], survivors_b: tuple[str, ...]) -> str:
    """Whether two profiles of the same target agree on the value-survivor SET (#B, pure — pinned).

    A named code, not a bool: ``reproducible`` when the two runs' survivor mutant-ids are the same set,
    ``nonreproducible`` when they differ — a borderline mutant flipped crash-kill <-> value-survivor
    between the runs, so the killable/equivalent boundary this run's COMPLETE rests on is not stable.
    Set equality, order-independent, because the survivor ORDER is never load-bearing.
    """
    return "reproducible" if set(survivors_a) == set(survivors_b) else "nonreproducible"


def verification_disposition(
    measurement_valid: bool,
    cached: bool,
    basis_known: bool,
    basis_equal: bool,
    survivors_equal: bool,
    universe_equal: bool,
) -> str:
    """Decide what observed verification facts warrant (#B/#60, pure — pinned).

    The adapter supplies observations; identity and collection objects never enter this
    decision. Each failed prerequisite has its own refusal. Agreement describes the
    measured pair, not universal determinism or semantic equivalence.
    """
    if not measurement_valid:
        return "invalid_verification"
    if cached:
        return "cached_verification"
    if not basis_known:
        return "unknown_verification_basis"
    if not basis_equal:
        return "verification_basis_changed"
    if not universe_equal:
        return "verification_universe_changed"
    if not survivors_equal:
        return "nonreproducible"
    return "reproducible"


def _measured_mutant_ids(result: object) -> frozenset[str]:
    """Read the scored obligation universe, including killed mutants."""
    records = (
        *(getattr(result, "killed_records", ()) or ()),
        *(getattr(result, "survivor_records", ()) or ()),
    )
    return frozenset(record.get("mutant_id", "") for record in records)


def _survivor_ids(result: object) -> tuple[str, ...]:
    """The value-survivor mutant-ids of a profile — the SET a reproducibility check compares."""
    records = getattr(result, "value_survivor_records", ()) or ()
    return tuple(sorted(r.get("mutant_id", "") for r in records))


def _routing_evidence(*sources: object) -> str:
    """The errors behind a ``routing_failed`` cut (#91), from every measurement a result rests on, in
    the order given and each once — ``""`` when none carries one.

    Read off the sources rather than threaded through, because a routing failure is discovered in three
    places — `profile` stamps ``routing_error`` on its result, the isolated verification is a second
    profile, and the capture harvest puts its own on the `SurvivorReport` — and the cut reason names
    only the CLASS. "report it with the error" is unactionable without the error. A ``None`` source (a
    verification that never ran, a classification that did not) contributes nothing.
    """
    found = (str(getattr(source, "routing_error", "") or "") for source in sources)
    return "; ".join(dict.fromkeys(error for error in found if error))


@dataclass(frozen=True)
class ConvergeResult:
    """Outcome of the convergence loop."""

    function: str
    converged: bool
    at_ceiling: bool
    initial_survivors: int
    final_survivors: int
    iterations: tuple[ConvergeIteration, ...]
    written_path: str | None
    total_mutants: int = 0
    killed: int = 0  # TOTAL kills — the standard mutation score (assertion + crash/timeout)
    # Assertion kills only. NOT interchangeable with ``killed``: a crash/timeout kill proves
    # the code RUNS, not what it computes, so it is an unspecified value-DOF. Anything the
    # UI words as "specified" must read this one — "N killed" and "N specified" are
    # different claims and legitimately differ by the crash kills.
    value_killed: int = 0
    remaining: tuple[str, ...] = ()  # e.g. ("2 VALUE", "1 STATE") — the survivors and why
    wiring: PytestWiring | None = None  # how the written suite was wired to run under pytest
    survivor_report: SurvivorReport | None = None  # killable/equivalent/uncertain for leftovers
    # Each survivor a file write or a process effect kept the search from, as
    # `(mutant_id, change, standing, killer, cause)` (`audit.write_refused_survivors`, #105, D#141):
    # only an `open` one is a residual a written test closes.
    write_refused_survivors: tuple[tuple[str, str, str, str, str], ...] = ()
    # `(mutant_id, cause)` for each unclassified survivor whose search names why it could not run
    # (`equivalence.BLOCKED_CAUSES`, Detective#80): the remedies differ, so the page names each.
    blocked_causes: tuple[tuple[str, str], ...] = ()
    functionally_complete: bool = False  # every KILLABLE mutant killed (equivalents may remain)
    # The three-valued verdict read from `functionally_complete` (slice 4 Task D, `completion_state`):
    # "incomplete" when it is False, "unknown" when a candidate-equivalent survivor remains (UNPROVEN,
    # never complete), else "complete". Report-only: the gate reads `standing`, not this field. "" when
    # it was not computed (an older or directly-built result).
    completion_state: str = ""
    # Second completeness axis + minimality (from Wesker's baseline line-coverage pass).
    line_complete: bool = True  # every executable target line covered by some test
    missing_lines: tuple[int, ...] = ()  # executable lines no test covers (the gap)
    # Each of `missing_lines` with WHY it has no admissible coverage (`audit.missing_line_standing`,
    # #139): `(line, standing)`. A line only a failing test runs is unproven, never "uncovered".
    missing_line_standings: tuple[tuple[int, str], ...] = ()
    # Tests not consulted because they dispatch by a name the static route cannot follow (#107, #77), named.
    not_consulted_dynamic: tuple[str, ...] = ()
    # Tests whose reach the tracer could not fully observe, `(test id, reach code)` (Wesker#17).
    unobserved_reach: tuple[tuple[str, str], ...] = ()
    # WHICH evidence the line axis rested on (#59): "admissible" when the engine supplied an
    # outcome-qualified view, "observed" when it could not and the weaker union was used. A
    # certificate that cannot say which one it stood on implies the stronger, and the difference
    # is precisely whether a baseline-FAILING test was allowed to close the ledger.
    line_basis: str = "observed"
    # The admissible line-coverage OWNERS (test ids) that must enter the certificate's proof basis
    # (#59): a line-only test — covers an admissible target line, kills no mutant — that the kill
    # matrix alone omits, so a green line obligation would otherwise rest on a test never rerun.
    # Gated to the ``admissible`` basis by :func:`admissible_line_owners`, so an ``observed`` union's
    # baseline-failing owners never enter. Empty on any non-admissible basis or an older engine.
    line_owner_ids: tuple[str, ...] = ()
    manually_unreachable: int = 0  # lines closed by a manual unreachability flag (issue #9)
    contradicted_line_flags: tuple[str, ...] = ()  # flags overridden by observed execution
    # (line, guard) for each uncovered line that sits inside a branch: the condition that must hold to
    # REACH it. Distinct from a mutant's kill requirement — `if total < 0:` yields the boundary mutant's
    # `total == 0` (to KILL it) AND this `total < 0` (to COVER the body); naming only the first left the
    # line gap un-closable by the guidance. Empty for unconditional lines (no branch to satisfy).
    missing_line_guards: tuple[tuple[int, str], ...] = ()
    redundant_tests: tuple[str, ...] = ()  # redundant for BOTH kills and lines -> deletion PROPOSALS
    # ``(test id, origin)`` for each (U5, #89): intent (hand-written) / characterization (generated).
    redundant_origins: tuple[tuple[str, str], ...] = ()
    # Size of the two-axis cover over the honest universe: the exact minimum when `cover_exactness` is
    # "exact", the greedy upper bound when it is "bounded" (see `cover_exactness`). None when no cover is
    # established (`cover_standing` is not `full_matrix`) — "not measured", never 0 (#145).
    minimal_test_count: int | None = 0
    # `minimize.cover_standing`: whether `redundant_tests` / `minimal_test_count` are claims at all. Any
    # code but `full_matrix` names why the per-test kill relation is unavailable and no set is claimed.
    cover_standing: str = "full_matrix"
    # How `minimal_test_count` was established (`minimize.exact_minimal_cover_2axis`, slice 3 Task D): "exact"
    # when the search proved the minimum within its budget; "bounded" when it is the greedy upper bound, sound
    # but unproven; "" when no cover was attempted (`cover_standing` is not `full_matrix`).
    cover_exactness: str = ""
    universe_size: int = 0  # operator mutants the measured policy admits — the completeness denominator
    # What `universe_size` is (D#134, `universe_standing`): "measured_census" (a comprehensive run: the
    # mutants scored plus the ones that reached no verdict), "estimate" (a sampled run: the static count
    # under the measured policy and codomain), "estimate_below_measured" (the estimate fell under what was
    # measured, so the census stands in and the page says so), "" (an older result: unlabelled).
    universe_basis: str = ""
    fast: bool = False  # greedy-sampled per pass (vs comprehensive/exhaustive)
    # A-priori PROVEN lower bound on the fraction of the DOF space the greedy run
    # reaches (Wesker.greedy_coverage_guarantee): exhaustive categories contribute
    # 1.0, sampled ones >= 1-(1/e)**passes. Comprehensive runs = 1.0. The measured
    # kill rate meets or beats it — surfaced as the "statistical guarantee" flex.
    coverage_guarantee: float = 1.0
    # The target's parameter shape — carried so the CLI can emit a PRECISE residual: a
    # copy-pasteable `--input "(…)"` a user fills to reach an un-exercised branch/line
    # (the Zone-2 hand-back), instead of prose. `signature` is for display, `param_names`
    # for building the input template. Both are cheap AST reads (node.args), no execution.
    signature: str = ""  # e.g. "minimal_cover_2axis(kill_matrix: dict, line_coverage: dict)"
    param_names: tuple[str, ...] = ()  # positional param names -> --input slot placeholders
    # The target's structural class for input synthesis (#67 detector): "deep_structural" when the
    # function has the nested / worklist-driven shape whose distinguishing inputs deterministic
    # synthesis does not reach, else "flat" (or "" on an older result). A survivor on a
    # deep_structural target may be killable-with-harder-input rather than equivalent, so the CLI
    # cautions against flagging it equivalent without a differential check. A cheap AST read (like
    # signature/param_names), computed once from the node — never gates a certificate, only advises.
    structural_difficulty: str = ""
    # Shape-hazardous tests DEFERRED from the speculative widen search (shaped-defer): a
    # non-hermetic test (subprocess/thread/signal/custom-collector) forces the expensive isolation
    # path and is almost never the minimal witness for a unit mutant, so it is held out by default.
    # DISCLOSED here — never a silent exclusion — so the reader knows a residual MAY be killable by a
    # deferred test; ``--include-shaped`` re-includes them. 0 when none were deferred (the common
    # hermetic case), so the caveat only ever renders when it is real.
    deferred_shaped: int = 0
    # Collected tests with NO static path to this target — neither their own body, a fixture in their
    # closure, nor a same-module caller names it; or only a file-sibling does — that the speculative
    # widen and the capture harvest therefore did not run (`engine.widen_admission`, founder ruling
    # 2026-09-05). The discovery device finds the tests applicable to ONE function; it does not prove a
    # negative by tracing the suite. DISCLOSED here as the boundary of the floor measurement: a missed
    # dynamic reacher under-counts the floor (one redundant synthesized test), never the ceiling.
    not_consulted: int = 0
    # No pre-existing test file named this target or any function in its file, so discovery
    # returned the empty suite and every test below is one we synthesized. Reported because
    # the two ways to reach "COMPLETE" are not the same claim: converging a suite the user
    # already had says their tests now pin the behaviour; this one says there were none and
    # here is a first suite to review. Same number, different thing to do next.
    synthesized_only: bool = False
    # The claim's scope (issue #14): "complete" means specified under THIS versioned
    # Wesker mutation policy — never universality beyond it. None = the installed
    # engine predates policy versioning (policy unversioned, not unchanged).
    policy_id: str | None = None
    # What the argument-order BUDGET declined to ask (Wesker policy 7). The engine has counted
    # this in its operator census since policy 7; nothing READ it, so a narrowed measurement and a
    # complete one reached the user identically. Both fields are carried rather than derived by
    # each renderer: `swap_budget` is the single decision (`swap_budget_disclosure`) and
    # `swap_withheld` the evidence behind it, so `--json` hands a consumer the conclusion instead
    # of inviting it to rebuild a narrower one. 0 / "not_budgeted" is also what an older Wesker
    # yields, which reads as "nothing withheld" — the safe direction, since it claims no narrowing.
    swap_withheld: int = 0
    swap_budget: str = "not_budgeted"
    # Golden captures refused because the invocation opened default-path files
    # (issue #23) — each entry names the call and the touched path(s). The
    # capture would have pinned the ENVIRONMENT, so it was not emitted; these
    # notes are the typed hand-back ("supply inputs or a tmp fixture").
    environment_coupled: tuple[str, ...] = ()
    # The target file changed while the run was measuring it (issue #17). The
    # verdict was computed against the START-of-run snapshot while the suite
    # imported the edited module from disk — an incoherent measurement, not a
    # verdict. Formatters stamp the FINAL line STALE; the CLI exits non-zero;
    # decompose refuses to treat a stale converge as proof. Scope: the TARGET
    # file only — converge legitimately rewrites test files mid-run (its own
    # synth suite), so test-file staleness needs the write ledger to separate
    # our edits from the user's and is deliberately not claimed here.
    stale_target: bool = False
    # Wesker's OWN validity verdict for the measurement this result rests on (#60), carried
    # verbatim rather than reconstructed. False means the profile was cut or ran against an
    # uncontained worker, which `budget_exhausted` does not capture — the two are independent,
    # and keying on the latter let an upstream refusal evaporate at the seam.
    measurement_gateable: bool = True
    # Wesker's coverage depth for the same measurement: "exhaustive" / "profiled" / "sampled" /
    # "cut". Carried for the report; the GATE reads `measurement_gateable`, never this string.
    coverage_depth: str = ""
    # `engine.engine_ownership`'s code for the target ("engine_owned": measured isolated because the target
    # is part of the engine doing the measuring; "unresolved": no decision was made).
    engine_ownership: str = "unresolved"
    # Module names the live collection resolved to MORE THAN ONE FILE (#58). A distinct reason
    # for ungateability from a cut or an uncontained worker: the run finished cleanly and the
    # counts may be exact — they are simply about an ambiguous copy of the code. Named so the
    # refusal does not misattribute itself to a timeout the user then goes looking for.
    collection_conflicts: tuple[str, ...] = ()
    # EVERY typed reason this measurement cannot support a certificate (#60), from the single
    # normalizer at the adapter boundary — not re-derived per surface. Plural because a run can
    # be cut for several reasons at once, and reporting only the first makes the second invisible
    # to whoever fixes the first. Travels on the result so `--json` and the banner render the
    # SAME vocabulary; `dataclasses.asdict` carries it to the JSON surface for free.
    cut_reasons: tuple[str, ...] = ()
    # The EVIDENCE behind a `routing_failed` cut (#91): the error routing raised — type and first
    # line — from whichever measurement this result rests on (the final or verification profile, or
    # the capture harvest). "" unless routing failed. The reason names the class and its remedy; this
    # is what the remedy acts on ("report it with the error"), carried for the report and `--json`.
    routing_error: str = ""
    # The single normalized MeasurementValidity (#60) — one absorbing answer to "may this
    # measurement support a certificate?". The flattened `measurement_gateable` / `cut_reasons` /
    # `coverage_depth` / `collection_conflicts` above are its projection for rendering; the DECISION
    # (`complete`) consumes `admits_certificate`, never the raw `gateable`. None only on a result
    # built WITHOUT a live measurement (older callers, direct test construction), where the
    # `admits_certificate` property falls back to the absorbing rule over the flattened fields.
    validity: MeasurementValidity | None = None
    # Reads of clock / filesystem / process-env / entropy the target performs (issue: the
    # impure-line trap). These gate reachability by STATE A CALLER'S ARGUMENT CANNOT SET, so a
    # line behind one cannot be reached by any `--input` value — the residual is a fixture or a
    # hand-written test, not an input to author. Computed statically from the AST (not empirical
    # like `environment_coupled`, which only fires on lines that actually executed), so it flags
    # the trap even when the impure branch was never reached. Empty for a pure function. The CLI
    # turns a non-empty value + a live line gap into an honest "supply a fixture" hand-back
    # instead of an impossible `--input` ask; the harness reads it to skip these, not spin.
    environment_gated: tuple[str, ...] = ()
    # The aggregate command deadline (issue #31) was exhausted mid-run: some phase
    # was CUT before it finished, so the measurement is PARTIAL. Like ``stale_target``
    # this is an invalid-measurement stamp, not a verdict — the formatter withholds
    # counts, the CLI exits non-zero, ``functionally_complete`` is forced False, and
    # decompose refuses to treat a cut converge as proof. A run that completes inside
    # the wall never sets it. (A per-phase timeout that resets each pass is NOT this;
    # this is one wall drawn down across every phase.)
    budget_exhausted: bool = False
    # Which phase the deadline was exhausted in ("mutant profiling" / "finalization" /
    # "minimization" / "regression-check") — named so the CUT diagnosis says where the
    # budget went, not merely that it ran out.
    cut_phase: str = ""
    # The typed final pytest verification of the target proof basis (issue #38): a certificate
    # requires a GREEN run of the exact generated + hand-written proof suite under real pytest,
    # not just Wesker's direct-call runner. Computed only for an otherwise-complete run (the only
    # case it changes the verdict); None means the run was already incomplete on another axis. A
    # non-``ok`` verification — red, uncollectable, unverified — blocks ``complete`` with its status.
    verification: PytestVerification | None = None
    # The tests that are this function's business AND fail on current code, measured on the suite on
    # disk before anything was synthesized (#114, `audit.function_failing_tests` — the derivation audit's
    # FAILING NOW reads). Non-empty means the floor does not hold: converge stopped before writing, and
    # `standing` is ``floor_failing`` on every surface. Empty is "the floor holds", never "unmeasured":
    # a run that could not measure the floor is ungateable and says so through its validity instead.
    floor_failing_tests: tuple[str, ...] = ()
    # Bytes the consumer target emitted to stdout while it was being measured, all
    # contained off the report/JSON channel (issue #31 output contract). Nonzero names
    # an integration/side-effecting target honestly ("N bytes emitted, contained")
    # WITHOUT gating completeness on volume — the deadline and survivor logic decide
    # gateability, this only reports what was silenced.
    stdout_bytes: int = 0
    # Method-target receiver binding (issue #25). ``needs_receiver`` is the NAMED refusal when a
    # method cannot be synthesized without help — a property (needs-fixture) or a constructor that
    # needs arguments (needs-receiver: supply --receiver-factory) — surfaced instead of a silent
    # ``0/N killed``. ``receiver_identity`` scopes an honest certificate to the receiver population
    # explored (``zero-arg:Basket`` / ``class:Basket`` / ``factory:make()``): a COMPLETE on a method
    # holds UNDER that receiver, not for every possible instance state.
    needs_receiver: str | None = None
    receiver_identity: str | None = None
    # Environment capability the certificate is scoped to (issue #24): a ``--clock EPOCH`` makes a
    # wall-clock-reading function pinnable, but its ``✓ COMPLETE`` holds only UNDER that frozen clock,
    # never unconditionally. ``clock=<epoch>`` today; the #24 remainder folds a compound capability
    # set (env / files) into a digest. None when no capability was supplied.
    capability_identity: str | None = None
    # Accounting separation: mutation killing vs value pinning (Spec 3, 4).
    initial_total_mutants: int | None = None
    initial_scored_mutants: int | None = None
    final_total_mutants: int | None = None
    final_scored_mutants: int | None = None
    initial_killed: int | None = None
    initial_mutation_survivors: int | None = None
    final_mutation_survivors: int | None = None
    initial_value_killed: int | None = None
    initial_value_survivors: int | None = None
    final_value_survivors: int | None = None
    scored_mutants: int | None = None
    # The FunctionBasis this converge REBUILT with the real classified count (review: converge is now a
    # basis producer, not just profile()'s advisory equivalent=0 object). U_t folds every VALUE-
    # undischargeable survivor (candidate-equivalent + crash-only + manual-equivalent), so `action`
    # reads complete-modulo exactly where `functionally_complete` does — the object AGREES with this
    # result's verdict by construction. converge's verdict stays `certificate_standing` (it adds the
    # orthogonal validity gates: stale / verification / gateable the sandwich basis does not carry).
    # None on an older/directly-built result. `asdict` carries it to `converge --json` for free.
    # The mutants that reached NO verdict — `(mutant_id, disposition)` for each Wesker `undetermined`
    # (a wall-clock bound fired) or `diverged` (a step budget was exceeded) record (#80/#126). Not
    # survivors and not kills: carried by id so the page names them, instead of a cut reason saying
    # "one or more mutants", and so no ask or flag offer is ever derived from them.
    unresolved_mutants: tuple[tuple[str, str], ...] = ()
    # Which test left each `original_also_fails` mutant without a verdict, and whether it fails at
    # baseline or leaks state a mutant left behind (`validity.original_also_fails`); `unresolved_mutants`
    # names the mutants, this names the cause.
    original_also_fails: tuple[dict, ...] = ()
    # Test arguments the engine could not hand out as fresh copies (`validity.shared_arguments`): a mutant
    # that writes into them is guarded only by the original control. `()` is "none were shared"; an
    # engine that does not report it is `absent:shared_arguments` in `validity.capability_flags`.
    shared_arguments: tuple[str, ...] = ()
    # Whether the memory cap isolated workers were started under was applied by the OS (Wesker
    # `memory_standing`: enforced / telemetry_only / cut / n/a; "" when the engine does not report
    # it), and the cap requested in MB (0: none). A requested cap that was not enforced is a page row.
    memory_standing: str = ""
    memory_limit_mb: int = 0
    function_basis: FunctionBasis | None = None
    # The target's content identity (`pins.function_digest`) at the time of THIS run (§14.1): the
    # key under which the certificate ledger records `standing`, so a later static reader can tell
    # a verdict about this definition from one about an earlier one. "" on a result built without
    # the node (older callers, direct construction) — and a "" identity is never recorded.
    function_digest: str = ""

    @property
    def mutation_score(self) -> float | None:
        """Fraction of mutants killed (0.0–1.0), or None when nothing was scored (B-classes): the empty
        denominator is `validity.denominator_standing`'s ``none_scored``, never a rate (it read 1.0)."""
        if denominator_standing(self.total_mutants) == "none_scored":
            return None
        return self.killed / self.total_mutants

    @property
    def certificate_modulo(self) -> dict[str, list[str]] | None:
        """The ids this result's certificate is CONDITIONAL on (KNOWABILITY §10; B-classes), or None when
        no classification ran (unrecorded, never empty): ``candidate_equivalent`` — the unresolved
        candidates, "conditional on their equivalence" — and ``crash_class`` — mutants an execution
        distinguishes by a crash, whose value question stays open (NEGATIVE_SPECIFICATION Def. 1.4).
        Neither is value-pinned, so a reader of the certificate (decompose, verify-rewrite, removal)
        must not treat them as pinned. A proven equivalence (identical to the original) is never in it:
        it is a proof, not a condition. With no value survivor and no report the set is known empty."""
        rep = self.survivor_report
        if rep is None:
            # No value survivor at all leaves nothing to condition on: recorded, none. Survivors that no
            # classification read stay unrecorded — an unknown set is never written as an empty one.
            return {"candidate_equivalent": [], "crash_class": []} if self.final_survivors == 0 else None
        return {
            "candidate_equivalent": [v.mutant_id for v in rep.candidate_equivalent],
            "crash_class": [v.mutant_id for v in rep.crash_class],
        }

    @property
    def verified(self) -> bool:
        """The proof basis was CONFIRMED green under real pytest (issue #38) — true only when a
        verification ran and passed. Distinct from ``complete``'s gate: this is the positive fact
        for the report, while ``complete`` merely refuses to stand on a FAILED verification."""
        return self.verification is not None and self.verification.ok

    @property
    def admits_certificate(self) -> bool:
        """The ONE absorbing answer this result's certificate decision rests on (#60): gateable AND
        no cut reason. Sourced from the normalized ``validity`` when present; otherwise reconstructed
        from the flattened projection so a directly-built result (tests, older callers) still obeys
        the absorbing rule. ``complete`` consumes THIS, never the raw ``measurement_gateable`` — the
        two differ exactly when the engine reports gateable while a cut / uncontained / ambiguous-
        identity reason is present, which is the seam #60 exists to close: an upstream refusal must
        not evaporate because the standing logic read the narrower boolean."""
        if self.validity is not None:
            return self.validity.admits_certificate
        return self.measurement_gateable and not self.cut_reasons

    @property
    def validity_cut_reasons(self) -> tuple[str, ...]:
        """The cut reasons from the SAME source :attr:`admits_certificate` consulted (§14.1).

        Exists so the certificate ledger records the tuple that actually produced its ``standing``,
        rather than a second selection written at the call site. The two fields agree today — one
        construction site sets both from ``_validity`` — but ``admits_certificate`` was written to
        tolerate their parting (a result built without a live measurement has ``validity is None``
        and only the flattened field), and a consumer that picks its own source is exactly the
        sibling that drifts once that case is real. One derivation, mirrored, not re-chosen.
        """
        if self.validity is not None:
            return self.validity.cut_reasons
        return self.cut_reasons

    @property
    def complete(self) -> bool:
        """The full acceptance bar: mutant-complete AND line-complete AND not proof-basis-red (#38).

        The verification conjunct stops a red or uncollectable generated suite from printing ✓
        COMPLETE — the mutation score can be perfect while the file Detective wrote does not run
        green in the consumer's own pytest. It gates ONLY when a verification actually RAN: a
        computed-but-non-``ok`` result (tests_failed / collection_failed / runner_missing /
        timed_out / no_tests) blocks; a None verification (not computed — the run was already
        incomplete on another axis, or the result was built without a proof run) falls back to the
        mutation+line axes, so nothing that never had a verification changes meaning. converge sets
        it for every otherwise-complete run — to ``no_tests`` when there is no proof basis at all —
        so an absent basis still refuses.

        Also refuses a STALE measurement (#17). That conjunct used to be missing here while the
        CLI checked it in four places: a run whose target changed under it returned
        ``complete == True``, because staleness SKIPS the verification (there is nothing worth
        verifying against a moved source), which left ``verification is None`` and fell straight
        through to the mutation and line axes. The delegation below is what stops the two from
        drifting again."""
        return self.standing == "complete"

    @property
    def standing(self) -> str:
        """The ONE code this result is entitled to claim — `certificate_standing`, consumed with this
        result's own fields (#17/#38/#60). Exposed as data so the certificate ledger (§14.1) records
        it VERBATIM and `complete` reduces it to a boolean; a third caller re-deriving the arguments
        is the drift these two seams exist to prevent."""
        return certificate_standing(
            self.functionally_complete,
            self.line_complete,
            self.stale_target,
            self.verification is not None,
            self.verification is not None and self.verification.ok,
            self.admits_certificate,
            floor_failing=bool(self.floor_failing_tests),
            floor_caused=floor_cause_standing(list(self.validity_cut_reasons), bool(self.floor_failing_tests))
            == "floor_caused",
            cut_reasons=self.validity_cut_reasons,
        )


def passes_to_complete(trajectory: tuple[int, ...]) -> int:
    """Additional converge passes to drive value-survivors to zero, extrapolated from the
    OBSERVED per-pass decay — a spec-completeness ETA in *passes*, not seconds.

    ``trajectory`` is the value-survivor count at each pass (last = current). Grounded in
    the SSL Semantic Completeness Equation ``dH/dt = -(N + C(H))``: in the greedy bulk each
    pass contracts survivors geometrically (LintGate Thm 3.2 / ``resolution_greedy_decay``),
    so the geometric-mean per-pass survival ratio over the passes already run extrapolates
    how many more reach < 1 survivor.

    Returns 0 when already complete, and -1 when the trajectory has STALLED (no measured
    contraction) — structure is exhausted, so the residual is the I_solve external
    information (supplied inputs), not a pass count.
    """
    seq = tuple(s for s in trajectory if s >= 0)
    if not seq or seq[-1] <= 0:
        return 0
    current = seq[-1]
    positive = tuple(s for s in seq if s > 0)
    if len(positive) < 2 or positive[-1] >= positive[0]:
        return -1  # no contraction observed -> structure exhausted (I_solve residual)
    ratio = (positive[-1] / positive[0]) ** (1.0 / (len(positive) - 1))
    if not 0.0 < ratio < 1.0:
        return -1
    return max(1, math.ceil(math.log(current) / math.log(1.0 / ratio)))


def _signature(
    qualname: str, node: ast.AST, inferred: dict[str, str] | None = None
) -> tuple[str, tuple[str, ...]]:
    """Render the target's parameter shape for precise residual hints.

    Returns ``(display, param_names)`` where ``display`` is ``fn(p1: ann, p2, …)`` (the
    human-readable signature, annotations preserved via ``ast.unparse``) and ``param_names``
    are the positional parameter names (``self`` dropped) used to build the ``--input``
    template. ``inferred`` maps un-annotated parameters to a best-effort type recovered from
    call sites (see ``infer_param_types``); those render as ``p: ~Type`` — the ``~`` marks
    the type as inferred, not declared. A cheap AST read of ``node.args`` — no execution.
    """
    inferred = inferred or {}
    name = qualname.split(".")[-1]
    args = getattr(node, "args", None)
    if args is None:
        return f"{name}()", ()
    display: list[str] = []
    names: list[str] = []
    positional = list(getattr(args, "posonlyargs", [])) + list(args.args)
    for arg in positional:
        if arg.arg == "self":
            continue
        names.append(arg.arg)
        if arg.annotation is not None:
            display.append(f"{arg.arg}: {ast.unparse(arg.annotation)}")
        elif arg.arg in inferred:
            display.append(f"{arg.arg}: ~{inferred[arg.arg]}")
        else:
            display.append(arg.arg)
    return f"{name}({', '.join(display)})", tuple(names)


def _kwargs_names(node: ast.AST, qualname: str) -> tuple[str, ...]:
    """Parameter names a generated call may pass by KEYWORD, or () when it may not.

    ``f(1, 2, 3, 4)`` throws away the one thing that makes a golden test readable — which
    value is which — and the names are already on the node. This decides whether it is
    LEGAL to use them. It is not when the signature has positional-only parameters (a
    keyword call is a TypeError), when it has ``*args`` (values do not map 1:1 to names),
    or for a method (the receiver is not a parameter the call site supplies). In those
    cases the caller keeps the positional form; nothing is guessed.
    """
    args = getattr(node, "args", None)
    if args is None or "." in qualname:
        return ()
    if args.posonlyargs or args.vararg:
        return ()
    return tuple(a.arg for a in args.args if a.arg != "self")


def _render_call(fname: str, values: Sequence, kw_names: Sequence[str] = ()) -> str:
    """``f(weight_kg=1, distance_km=2)`` when the names are usable and cover the values
    exactly, else ``f(1, 2)``. The VALUES are identical either way — the witness that was
    found is the witness that is written; only its presentation changes.

    Each value in ``literal_source``'s spelling (#78): byte-identical to ``repr`` unless a
    non-finite float is inside, which renders ``float('nan')`` — ``repr``'s bare ``nan`` is a
    NameError in the generated test, so ``property_holds`` rejected it and the killing test at a
    NaN input was never written, leaving the survivor to be re-witnessed every run."""
    if kw_names and len(kw_names) == len(values):
        pairs = zip(kw_names, values, strict=True)  # lengths equal — guarded above
        return f"{fname}({', '.join(f'{n}={literal_source(v)}' for n, v in pairs)})"
    return f"{fname}({', '.join(literal_source(v) for v in values)})"


def _remaining_summary(survivor_records: list[dict]) -> tuple[str, ...]:
    """Group remaining survivors by category, e.g. ('2 VALUE', '1 BOUNDARY')."""
    from collections import Counter

    counts = Counter(r.get("category", "?") for r in survivor_records)
    return tuple(f"{n} {cat}" for cat, n in sorted(counts.items()))


def _rendered_properties(
    survivors: list[dict], func_key: str, node: Any, call_site_inputs: Any, root: str
) -> list:
    """The executable properties for ``survivors``, each rendered under its OWN write guard (#105).

    Rendering may run the function on an input it invented. For a function that writes files, the
    guard prevents the write and the observation is void, so that survivor gets no property here
    and stays a survivor: the witness search then names it unclassified, write-refused. One guard
    over the whole list turned one survivor's refused write into the end of the run.
    """
    from .capture import ObservationIncomplete
    from .equivalence import speculative_refusal
    from .synthesis.characterization import block_fs_writes

    rendered = []
    for survivor in survivors:
        try:
            with block_fs_writes():
                rendered.append(
                    generate_executable_property(survivor, func_key, node, call_site_inputs, root)
                )
        except ObservationIncomplete as exc:
            if speculative_refusal(exc.code) == "abort":
                raise
    return rendered


def _bounded_work[T](
    work: Callable[[], T], timeout_s: float | None, *, phase: str, guard_writes: bool = True
) -> T:
    """Run speculative synthesis work under its remaining wall and write guard (#108).

    A timeout or failed observation is a named refusal, never a false property.
    Native blocking that cannot be unwound is reported as uncontained.
    """
    from Wesker.interrupt import JoinedWorker, bounded_join

    from .capture import ObservationIncomplete
    from .synthesis.characterization import block_fs_writes

    if timeout_s is not None and timeout_s <= 0:
        raise ObservationIncomplete(f"{phase}_timeout", "the remaining execution deadline is exhausted")
    values: list[T] = []
    errors: list[BaseException] = []

    def run() -> None:
        try:
            with block_fs_writes() if guard_writes else contextlib.nullcontext():
                value = work()
            values.append(value)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    worker = JoinedWorker(target=run, daemon=True)
    worker.start()
    timed_out, contained = bounded_join(worker, timeout_s, unwind_s=0.05)
    if not contained:
        raise ObservationIncomplete(f"{phase}_uncontained", "execution left a live worker", contained=False)
    if timed_out:
        raise ObservationIncomplete(f"{phase}_timeout", "execution exceeded its remaining deadline")
    if worker.refusal:
        raise ObservationIncomplete("execution_refused", worker.refusal)
    if errors:
        raise errors[0]
    if not values:
        raise ObservationIncomplete(f"{phase}_incomplete", "execution produced no completed observation")
    return values[0]


def property_holds(
    setup_code: str, assertion_code: str, project_root: str, *, timeout_s: float | None = 5.0
) -> bool:
    """True if the property's assertion passes on the unmutated module.

    Executes ``setup_code`` + ``assertion_code`` with the SUITE's import path — not merely
    ``project_root``. The generated setup imports the target the way the rest of the repo does
    (`importable_module`), so on a src-layout it says ``from pkg.mod import f`` while `pkg` lives
    under ``src/``. Root alone cannot resolve that: every property then raised ImportError, was
    judged unsound, and was silently dropped — converge wrote ZERO tests and reported 0/12
    killed, which reads as "this code is unkillable" rather than "the gate could not import it".
    ``_suite_path`` is what pytest itself will use, so a property that passes here passes there.

    A failed assertion or unresolved import means the property must not be written.
    Observation failures, blocked writes and timeouts refuse by name. Compilation,
    imports and execution share the worker's timeout; converge supplies its remaining wall.
    """
    from .engine import _suite_path

    def check() -> bool:
        root = os.path.abspath(project_root)
        added = [p for p in _suite_path(root) if p not in sys.path]
        sys.path[:0] = added
        bytecode_writes = sys.dont_write_bytecode
        sys.dont_write_bytecode = True
        try:
            exec(compile(f"{setup_code}\n{assertion_code}", "<verify>", "exec"), {})  # noqa: S102
            return True
        finally:
            sys.dont_write_bytecode = bytecode_writes
            for p in added:
                if p in sys.path:
                    sys.path.remove(p)

    from .capture import ObservationIncomplete
    from .equivalence import speculative_refusal

    try:
        return _bounded_work(check, timeout_s, phase="property")
    except ObservationIncomplete as exc:
        # A generated test whose check writes a file (#105) or makes a process effect (D#141) is NOT
        # verified: the effect was refused, so the check observed nothing, and a test that does either
        # from the project's cwd is not one to write. Any other incomplete observation still refuses
        # the run.
        if speculative_refusal(exc.code) != "abort":
            return False
        raise
    except (KeyboardInterrupt, SystemExit, MonitoringUnavailable):
        raise
    # BLE001: pytest's Failed inherits BaseException rather than Exception
    except BaseException:  # noqa: BLE001
        return False


def _numeric_inputs(params: list[str]) -> list[dict]:
    """Candidate call sites: ``(1, 2, ..., n)`` — enough to pin most pure numeric
    functions' output. capture_golden also tries zero-arg."""
    if not params:
        return [{"positional_args": []}]
    return [{"positional_args": [str(i) for i in range(1, len(params) + 1)]}]


def _setup_with_imports(
    mod: str, fname: str, args, root: str | None = None, import_stmt: str | None = None
) -> str:
    """The target's import line, plus any imports the arguments need to be *constructed*
    in the test: a ``SourceExpr`` carries its own imports (e.g. ``import ast`` for an
    AST-node input), and a synthesized DATACLASS instance renders (via repr) as
    ``ClassName(...)`` — which NameErrors unless ``ClassName`` is imported. Without these
    a golden or witness test is judged unsound under ``property_holds`` and never written,
    even though it is a valid killing test. Deduped, target import first."""
    # A `--receiver-factory` supplies its OWN import (the factory lives outside the target module),
    # which replaces the default owner import; otherwise `_import_line` derives it from the target.
    lines = [import_stmt if import_stmt is not None else _import_line(mod, fname, root)]
    seen: set[str] = set()
    for arg in args:
        imps: list[str] = []
        if isinstance(arg, SourceExpr):
            imps.extend(arg.imports)
        imps.extend(_dataclass_imports(arg))
        for imp in imps:
            if imp not in seen:
                seen.add(imp)
                lines.append(imp)
    return "\n".join(lines)


def _dataclass_imports(value: object) -> list[str]:
    """Import lines for every dataclass TYPE referenced by ``value`` — recursively through
    lists/tuples/sets/dicts and nested dataclass fields — so a golden test whose args
    contain synthesized dataclass instances can actually construct them from their repr."""
    import dataclasses

    imports: list[str] = []

    def walk(v: object) -> None:
        if isinstance(v, SourceExpr):
            # The transport, not the payload: ``repr`` renders a SourceExpr as its
            # own ``expr`` (the constructor source), so the wrapper TYPE never
            # appears in the emitted test and importing it is not just redundant but
            # wrong — it makes the generated suite depend on Detective, which a
            # target that Detective itself builds on (Wesker) cannot import without
            # inverting the dependency. The imports its source genuinely needs are
            # carried in ``.imports`` and collected by ``_setup_with_imports``.
            return
        if dataclasses.is_dataclass(v) and not isinstance(v, type):
            t = type(v)
            imports.append(f"from {t.__module__} import {t.__name__}")
            for f in dataclasses.fields(v):
                walk(getattr(v, f.name))
        elif isinstance(v, (list, tuple, set, frozenset)):
            for e in v:
                walk(e)
        elif isinstance(v, dict):
            for k, val in v.items():
                walk(k)
                walk(val)

    walk(value)
    return imports


def _golden_property(
    func_key: str,
    capture,
    root: str | None = None,
    kw_names: Sequence[str] = (),
    call_expr: str | None = None,
    import_stmt: str | None = None,
) -> ExecutableProperty | None:
    """A golden-capture property: pin the exact return value. Sound by
    construction (asserts the real output) and kills any mutant that changes it.

    When the capture was taken under a FROZEN clock (`capture.clock`), the assertion is
    wrapped so ``time.time`` is pinned to that value and restored in a ``finally`` — the same
    self-contained form runs in ``property_holds``'s exec AND in the emitted pytest, with no
    fixture and no leak. Such a property is never folded into a parametrized row (each carries
    its own freeze), so ``golden_case`` is None for it."""
    mod, fname = func_key.rsplit("::", 1) if "::" in func_key else ("", func_key)
    call = _render_call(call_expr or fname, capture.inputs, kw_names)
    assertion = golden_assert_line(capture.output, capture.value)
    # `_golden_properties` already refuses these captures with a user-facing message, so this
    # is the structural backstop rather than the primary gate — but it is here so the rule has
    # ONE owner. A second place deciding "is this pinnable" is how the two producers diverged.
    if assertion is None:
        return None
    frozen = getattr(capture, "clock", None)
    env = tuple(getattr(capture, "env", ()) or ())
    if frozen is not None or env:
        # Wrap the assertion so the SAME capabilities the value was captured under are re-applied
        # and restored in the emitted test (#24/#48): the time-module clock family via
        # `render_clock_freeze`, the declared environment via `render_env`, composed (env outermost)
        # when both are declared. Each is self-contained stdlib-only, the SAME plan `apply_clock` /
        # `apply_env` used at capture, so the pin holds with no fixture and no leak.
        def _indent(code: str) -> str:
            return "\n".join(f"    {ln}" if ln else "" for ln in code.split("\n"))

        assertion_code = f"result = {call}\n{assertion}"
        caps: list[str] = []
        if frozen is not None:
            assertion_code = render_clock_freeze(frozen, _indent(assertion_code))
            caps.append(f"a frozen clock == {frozen!r}")
        if env:
            assertion_code = render_env(env, _indent(assertion_code))
            caps.append(f"a declared environment {env!r}")
        preconditions = [f"golden capture (deterministic under {' and '.join(caps)})"]
        golden_case = None  # a capability-wrapped test is standalone — not a parametrizable row
    else:
        assertion_code = f"result = {call}\n{assertion}"
        preconditions = ["golden capture (pure + deterministic)"]
        # Parametrizable only when the assertion is idiomatic value-equality (a literal
        # output); methods (dotted qualname) need a receiver, so they are not folded.
        golden_case = (
            # The row is pasted into a module-level `parametrize` list, so a bare `nan` here would
            # NameError at IMPORT and take every test in the file down with it (#78).
            (literal_source(tuple(capture.inputs)), capture.output)
            if assertion.startswith("assert result == ") and "." not in fname
            else None
        )
    return ExecutableProperty(
        category="VALUE",
        inputs={},
        setup_code=_setup_with_imports(mod, fname, capture.inputs, root, import_stmt=import_stmt),
        assertion_code=assertion_code,
        preconditions=preconditions,
        confidence=0.9,
        source_lenses=["golden_capture"],
        needs_oracle=False,
        golden_case=golden_case,
    )


def _witness_property(
    func_key: str,
    witness,
    root: str | None = None,
    kw_names: Sequence[str] = (),
    call_expr: str | None = None,
    import_stmt: str | None = None,
) -> ExecutableProperty | None:
    """A golden test at a distinguishing input the equivalence search found. The
    witness proves original(args) != mutant(args), so pinning the original's real
    output there deterministically kills that mutant — an input the single golden
    capture missed. (For value-returning witnesses; a raising original gets the
    pytest.raises form from :func:`_raises_witness_property`.)

    When the two outcomes are ``==``-equal and differ only in type or repr (``1`` vs
    ``1.0``), the golden ``==`` line cannot kill — ``distinction_pin_lines`` appends the
    ``type()``/``repr`` pins that can, so the witness's kill power survives rendering."""
    mod, fname = func_key.rsplit("::", 1) if "::" in func_key else ("", func_key)
    # None = the witness's own value cannot be pinned by equality (machine-specific, #30). A
    # witness is only worth emitting for the assertion it makes, so there is nothing to salvage:
    # decline it rather than ship a test that passes on this checkout alone. The raises form is
    # unaffected — it pins an exception, not a value.
    # Call line FIRST, so the attribute-access order on `witness` is unchanged. Reading
    # `.original` before `.args` altered which AttributeError a malformed witness raises, and a
    # generated golden had pinned the old wording — a real behaviour change, in an error path
    # nobody meant to touch, introduced by reordering two lines.
    call_line = f"result = {_render_call(call_expr or fname, witness.args, kw_names)}"
    assert_line = golden_assert_line(witness.original, witness.original_value)
    if assert_line is None:
        return None
    lines = [call_line, assert_line]
    # Pass the mutant's LIVE value when the witness captured one, so an object / dataclass
    # distinction ``==`` cannot see is pinned by type at the leaf (its repr is not literal_eval-able).
    # ``is not None`` is the boundary: a genuine None-return reproduces identically through the
    # repr path (``literal_eval("None") is None``), and a test-built witness with no value keeps
    # the existing repr behaviour.
    pins = (
        distinction_pin_lines(witness.original_value, witness.mutant, witness.mutant_value)
        if witness.mutant_value is not None
        else distinction_pin_lines(witness.original_value, witness.mutant)
    )
    lines += pins
    preconditions = ["distinguishing witness (equivalence search)"]
    if pins:
        preconditions.append("outcomes ==-equal; distinction pinned by type/repr")
    return ExecutableProperty(
        category="VALUE",
        inputs={},
        setup_code=_setup_with_imports(mod, fname, witness.args, root, import_stmt=import_stmt),
        assertion_code="\n".join(lines),
        preconditions=preconditions,
        confidence=0.95,
        source_lenses=["witness"],
        needs_oracle=False,
    )


def _history_pair_property(
    func_key: str,
    pair,
    root: str | None = None,
    kw_names: Sequence[str] = (),
    call_expr: str | None = None,
    import_stmt: str | None = None,
) -> ExecutableProperty | None:
    """The ONE test that kills a stale mutant (D#140 item 1): the function called twice, in order, on two
    inputs whose results differ, each result asserted. A stale mutant answers the second call with the
    first call's value, so the second assertion fails by ASSERTION in-process and isolated alike. Neither
    call alone distinguishes it, which is why a one-call witness test never did. None when either value
    cannot be pinned by equality (machine-specific, #30): there is nothing to salvage."""
    first, second = pair
    mod, fname = func_key.rsplit("::", 1) if "::" in func_key else ("", func_key)
    lines: list[str] = []
    for call in (first, second):
        assert_line = golden_assert_line(call.original, call.original_value)
        if assert_line is None:
            return None
        lines.append(f"result = {_render_call(call_expr or fname, call.args, kw_names)}")
        lines.append(assert_line)
    return ExecutableProperty(
        category="VALUE",
        inputs={},
        setup_code=_setup_with_imports(
            mod, fname, (*first.args, *second.args), root, import_stmt=import_stmt
        ),
        assertion_code="\n".join(lines),
        preconditions=["history-dependent witness: two calls with different results (equivalence search)"],
        confidence=0.95,
        source_lenses=["witness", "history"],
        needs_oracle=False,
    )


def _state_witness_property(
    func_key: str,
    witness,
    root: str | None = None,
    *,
    receiver_render: str | None = None,
    method_attr: str | None = None,
    owner: str | None = None,
    factory_import: str | None = None,
) -> ExecutableProperty | None:
    """A test that pins a receiver-STATE witness (#25 fallback): construct a fresh receiver, call the
    method (its return the mutation does NOT change, so ``result is None`` pins nothing), then assert
    on the instance attributes the mutation DOES change —
    ``recv = Owner(); recv.m(args); assert recv.attr == <literal>``.

    None when the receiver cannot be rendered (no owner/render, or the search found no
    literal-renderable differing attribute) — a needs-fixture residual, never a test green only on
    the run that captured it. ``witness.state_pins`` carries the (attribute, literal-repr) pairs,
    already filtered to values that round-trip (:func:`equivalence._renderable_repr`).

    The import is the factory's when explicit (``--receiver-factory``), else the OWNER class from the
    target module — so ``_setup_with_imports`` receives ``owner`` as the name to import and adds any
    argument imports (e.g. ``import ast``) on top."""
    if not receiver_render or not method_attr or not owner or not witness.state_pins:
        return None
    mod, _fname = func_key.rsplit("::", 1) if "::" in func_key else ("", func_key)
    call_line = _render_call(f"recv.{method_attr}", witness.args, ())
    lines = [f"recv = {receiver_render}", call_line]
    lines += [f"assert recv.{attr} == {rendered}" for attr, rendered in witness.state_pins]
    return ExecutableProperty(
        category="STATE",
        inputs={},
        setup_code=_setup_with_imports(mod, owner, witness.args, root, import_stmt=factory_import),
        assertion_code="\n".join(lines),
        preconditions=["receiver-state witness (equivalence search, fallback)"],
        confidence=0.95,
        source_lenses=["witness", "receiver-state"],
        needs_oracle=False,
    )


def _raises_witness_property(
    func_key: str,
    witness,
    root: str | None = None,
    kw_names: Sequence[str] = (),
    call_expr: str | None = None,
    import_stmt: str | None = None,
) -> ExecutableProperty | None:
    """The killing test for a witness whose ORIGINAL raises: an explicit try/except form.

    The witness proves original(args) != mutant(args) where the original raised
    ``<raised ExcType>``. A mutant can differ in TWO ways, and they need different handling:

    * it RETURNS instead of raising -> the ``else:`` branch fails the test;
    * it raises a DIFFERENT type -> the ``except BaseException`` branch fails the test.

    ``with pytest.raises(ExcType)`` only covers the first. It does not catch the wrong type
    — a mutant swapping ``raise ValueError`` for ``raise TypeError`` lets the TypeError
    propagate out of the test, and the engine reads a propagating exception as a CRASH kill,
    not a value kill. Crash kills are re-listed by ``value_survivor_records`` as unpinned, so
    the mutant returned as a survivor, was re-classified killable off this same witness, and
    the residual asked for an input that would rebuild this same test — a loop with no exit,
    on a mutant that was in fact being killed the whole time.

    Both branches call ``pytest.fail``, so both raise pytest's ``Failed``, which the engine
    classifies ``killed_by="exception"``: a DECLARED failure, a pin, not a crash. Raising IS
    the return behaviour of an error path, and this is the only form that can state it.

    When the witness carries the exception's MESSAGE (`<raised KeyError: unknown slot x>`), the
    handler asserts it rather than passing. That is the only form that kills a mutant which
    raises the RIGHT type with the WRONG message — `raise KeyError("")`, or a deleted guard
    whose fall-through raises `KeyError` on its own. `except KeyError: pass` catches those
    happily and pins nothing. `_outcome` decides whether a message is stable enough to pin; this
    function must honour that decision exactly, because a test that pins less than the witness
    distinguishes cannot kill the mutant the witness was found on — and the survivor comes back
    with the same witness, forever.

    None if the exception type can't be parsed (then it stays a suggestion). The exec-time
    soundness gate still applies: if the original does NOT actually raise ExcType with that
    message, ``property_holds`` rejects it.
    """
    # The message group is optional: `_outcome` omits it when it is empty or carries a memory
    # address. DOTALL because a message may span lines; the trailing `>` anchors the greedy tail.
    match = re.fullmatch(r"<raised (\w+)(?:: (.*))?>", witness.original, re.DOTALL)
    if match is None:
        return None
    exc, message = match.group(1), match.group(2)
    mod, fname = func_key.rsplit("::", 1) if "::" in func_key else ("", func_key)
    setup = _setup_with_imports(mod, fname, witness.args, root, import_stmt=import_stmt) + "\nimport pytest"
    # `_exc`/`_result` are underscore-prefixed so they cannot collide with a parameter name
    # that `_setup_with_imports` bound into the same scope.
    # Pin the message when the witness carries one. `str(_exc)` is the SAME form `_outcome`
    # captured — not `_exc.args` or `repr` — because a test that pins a different form than the
    # witness recorded does not pin the witness (`str(KeyError('x'))` is `"'x'"`, not `x`).
    handler = (
        f"except {exc}:\n    pass\n"
        if message is None
        else f"except {exc} as _exc:\n    assert str(_exc) == {message!r}\n"
    )
    assertion = (
        "try:\n"
        f"    _result = {_render_call(call_expr or fname, witness.args, kw_names)}\n"
        f"{handler}"
        "except BaseException as _exc:\n"
        f'    pytest.fail(f"expected {exc}, got {{type(_exc).__name__}}: {{_exc!r}}")\n'
        "else:\n"
        f'    pytest.fail(f"expected {exc}, but the call returned {{_result!r}}")'
    )
    raises = exc if message is None else f"{exc}: {message}"
    return ExecutableProperty(
        category="VALUE",
        inputs={},
        setup_code=setup,
        assertion_code=assertion,
        preconditions=[f"distinguishing witness (original raises {raises})"],
        confidence=0.95,
        source_lenses=["witness"],
        needs_oracle=False,
    )


def _discovered_sites(qualname: str, project_root: str) -> list[dict]:
    """Real call-sites (from the repo) rendered as golden call-site dicts — positional
    args as repr-strings that eval back at capture time."""
    from .call_sites import discover_call_site_inputs

    return [
        {"positional_args": [repr(v) for v in args]}
        for args in discover_call_site_inputs(qualname, project_root)
    ]


def _golden_properties(
    func_key: str,
    node,
    full_path: str,
    qualname: str,
    project_root: str,
    supplied_inputs: list[tuple] | None = None,
    clock: float | None = None,
    env: tuple[tuple[str, str | None], ...] = (),
    receiver_factory: ReceiverFactory | None = None,
    coupled: list[str] | None = None,
) -> tuple[list[ExecutableProperty], tuple[str, ...]]:
    """Golden-capture properties for a pure function plus the typed refusals
    for captures that touched default-path I/O (issue #23), or ([], ()) if it
    can't be run deterministically. Real call-sites are captured FIRST (they exercise structured /
    unannotated arguments the synthesized single site cannot); a synthesized site that
    crashes on those inputs simply yields no capture and is dropped.

    ``supplied_inputs`` are the Zone-2 residual filled through the CLI (`--input`). They are
    captured golden FIRST — a golden test at a supplied input pins the return value AND
    covers whatever lines that input executes, which is how a supplied input closes a
    *line* residual (not only a kill residual). Rendered into the same golden call-site
    dict form as discovered sites (positional args as reprs that eval back at capture time).
    """
    live_raw = _load_original(full_path, qualname)
    if live_raw is None:
        return [], ()
    # METHOD BINDING (issue #25): `_load_original` returns the UNBOUND method, which the capture
    # path would call with `self` fed a grid value. `resolve_execution` binds a FRESH receiver per
    # call so the existing capture code invokes it exactly like a free function; the arguments stay
    # receiver-free (`representative_site` already skips `self`/`cls`). A property or a constructor
    # that needs arguments is a NAMED refusal (needs-fixture / needs-receiver), surfaced as the
    # refusal note — never the silent `0/N killed` this issue is about.
    exb = resolve_execution(node, qualname, live_raw, factory=receiver_factory)
    if exb.refusal is not None:
        return [], (exb.refusal,)
    live = wrap_callable(exb.underlying, exb.make_receiver)
    # CAPTURABILITY gate (issue #39), BEFORE any sampling. A golden pins the return VALUE, so a
    # return that depends on an uncontrolled environment read (the clock without --clock, the
    # calendar date, the PID, the process env, entropy) is not deterministic — it merely repeats
    # within the sampling interval, then diverges (green at capture, red a second/day/host later).
    # `environment_reads` already names those dependencies; consult it here and DECLINE with the
    # exact reason instead of guessing "now". --clock is the one capability that covers time.time();
    # everything else waits for its fixture (#24). Declining leaves the value survivor un-pinned, so
    # the function reads Incomplete — the honest verdict the README promises, not a false COMPLETE.
    uncovered = uncovered_env_reads(environment_reads(node), clock is not None, bool(env))
    if uncovered:
        return [], tuple(
            f"golden refused — {reason}; not capturable without an explicit fixture/capability"
            + (" (supply --clock <epoch> to freeze it)" if "time.time()" in reason else "")
            for reason in uncovered
        )
    namespace = getattr(exb.underlying, "__globals__", {}) or {}
    supplied_sites = [{"positional_args": [repr(v) for v in args]} for args in (supplied_inputs or [])]
    sites = supplied_sites + _discovered_sites(qualname, project_root) + representative_site(node, namespace)
    captures = corroborate_captures(
        capture_golden(live, sites, clock=clock, env=env, namespace=namespace), is_pure=True
    )
    kw_names = _kwargs_names(node, qualname)
    # A capture that opened a default-path file pinned the ENVIRONMENT, not
    # the function (issue #23): green until the data file legitimately
    # changes, then a phantom regression. Refuse the golden and say exactly
    # why — the static purity gate above let this through because the open()
    # sat behind nested calls, which is why the watch is runtime.
    refusals: list[str] = []
    emitted: list[GoldenCapture] = []
    for c in captures:
        probe = machine_specific_probe_hit(c.output, machine_probes())
        disposition = golden_capture_disposition(
            c.filesystem_writes,
            c.environment_paths,
            c.environment_reads,
            probe,
            c.clock_dependent,
            c.deterministic,
            c.process_effects,
        )
        # Out-channel to the witness pass (#39), mirroring the `truncated` idiom: a reason
        # established HERE, by running the function, is the only evidence that pass can have —
        # its own gate is a local AST scan whose docstring already concedes it cannot see a read
        # one helper down. Without this link the two passes disagree, and the one that emits
        # last wins.
        if coupled is not None and value_capture_coupling(disposition) == "function_coupled":
            coupled.append(disposition)
        if disposition == "refuse_process_effect":
            # D#141: the function spawned, signalled, set a limit or changed the working directory or
            # environment, and Detective refused it before it ran: the capture observed nothing.
            rendered = ", ".join(repr(a) for a in c.inputs)
            refusals.append(
                f"golden at ({rendered}) refused — the function calls {', '.join(c.process_effects)}, "
                "which Detective never lets a speculative run do; a test that stubs the call is needed, "
                "not a golden"
            )
        elif disposition == "refuse_writes":
            # The function mutates the tree — transitively, past AST-local purity (issue #30). The
            # write was BLOCKED during capture (no litter); a golden of its return would pin nothing
            # portable regardless. Refuse and name the paths, like the #23 default-path-read case.
            paths = ", ".join(c.filesystem_writes)
            rendered = ", ".join(repr(a) for a in c.inputs)
            refusals.append(
                f"golden at ({rendered}) refused — the function writes the filesystem "
                f"({paths}) transitively; a tmp fixture or explicit sandbox is needed, not a golden"
            )
        elif disposition == "refuse_default_path_read":
            rendered = ", ".join(repr(a) for a in c.inputs)
            paths = ", ".join(c.environment_paths)
            refusals.append(
                f"golden at ({rendered}) refused — default-path I/O would pin the "
                f"environment ({paths}); supply inputs or a tmp fixture"
            )
        elif disposition == "refuse_environment_read":
            # The value is a function of this machine's ENVIRONMENT VARIABLES, which the two
            # capture calls agree on precisely because nothing varied between them. Measured,
            # `getenv("APP_MODE", default).upper()` under `APP_MODE=staging` certified
            # "✓ COMPLETE" with `assert mode() == "STAGING"` — and pinned the SAME answer for an
            # explicit argument, because a set variable makes `getenv`'s default dead. So the
            # golden hid the parameter's entire role, then failed on any machine without the var.
            rendered = ", ".join(repr(a) for a in c.inputs)
            names = ", ".join(f"${n}" for n in c.environment_reads)
            refusals.append(
                f"golden at ({rendered}) refused — the value depends on the environment "
                f"({names}); it would pass here and fail wherever those differ. Take the value as "
                f"an argument, or pin a property of the result instead"
            )
        elif disposition == "refuse_clock_dependent":
            # The value MOVED when the call was replayed under a different epoch, and no clock
            # freeze is planned for the emitted test — so the golden pins a moment, not a
            # behaviour. Measured, `f"{label}:{date.today().isoformat()}"` certified "✓ COMPLETE"
            # with `assert result == "abc:2026-08-09"`: a suite that starts failing the next
            # morning, from a clock read one helper below the function under test.
            rendered = ", ".join(repr(a) for a in c.inputs)
            refusals.append(
                f"golden at ({rendered}) refused — the value changes with the clock and no freeze "
                f"pins it here; it would pass today and fail tomorrow. Take the timestamp as an "
                f"argument, or pin a property of the result instead"
            )
        elif disposition == "refuse_machine_path":
            # The captured VALUE carries this checkout's paths, and no I/O had to happen for
            # that to be true — `Path(x).resolve()`, `os.getcwd()`, `__file__` in a returned
            # string. Both branches above key on OBSERVED EFFECTS, so this case walked straight
            # past them: measured, `data_root()` returning `str(Path("data").resolve())` was
            # certified "✓ COMPLETE" with `assert result == "/private/tmp/ms/data"` — green on
            # the machine that wrote it, red on every other. The guard for exactly this existed
            # (`_is_machine_specific`, #30) but was reachable only from `_stable_expr`, which
            # `golden_assert_line` consults only for NON-LITERAL reprs; a plain string is a
            # literal, so it took the fast path and never met it.
            rendered = ", ".join(repr(a) for a in c.inputs)
            refusals.append(
                f"golden at ({rendered}) refused — the captured value carries this machine's "
                f"path ({probe}); it would pass here and fail everywhere else. Return a value "
                f"derived from the arguments, or pin a property of the result instead"
            )
        elif disposition == "pin":
            emitted.append(c)
    built = [
        _golden_property(
            func_key, c, project_root, kw_names, call_expr=exb.call_expr, import_stmt=exb.import_stmt
        )
        for c in emitted
    ]
    return [p for p in built if p is not None], tuple(refusals)


def regressed_obligations(before: list[str], after: list[str]) -> list[str]:
    """Obligations killed BEFORE and no longer killed after, sorted (#62, pure — pinned).

    The cold-start guard compared kill COUNTS: a run whose total dropped had destroyed
    evidence, so the suite already on disk was kept. Equal counts passed. They should not:

        before: {mutant_A, mutant_B}   count = 2
        after:  {mutant_B, mutant_C}   count = 2

    `mutant_A` regressed and the guard saw nothing, because a scalar cannot express which
    behaviours are pinned — only how many. Shipping that suite trades one obligation for
    another and reports convergence.

    The invariant is CONTAINMENT, not magnitude: for an unchanged target, policy, capability
    set and pytest manifest, ``old admissible obligations ⊆ new``. That is strictly stronger
    than the count rule and subsumes it — containment forbids a drop in size — so this replaces
    the comparison rather than joining it.

    Returns the LOST ids, not a bool. A guard that can only say "worse" sends the reader to
    diff two suites by hand; naming what stopped being pinned is the difference between a
    refusal and a usable one. Sorted, so two identical runs cannot report differently.

    ``mutant_id`` is the id to pass: `_content_mutant_id` hashes the mutated AST dump, so it is
    invocation-stable and survives regeneration — which is what makes set comparison meaningful
    across the two profiles at all. An ordinal or a description would compare positions.
    """
    return sorted(set(before) - set(after))


def _contract_obligation_ids(killed_records: list[dict] | None) -> list[str]:
    """Mutant ids killed by a DECLARED CONTRACT — an assertion or an explicit exception (#62).

    A SUBSET of the killed set, and the reason the whole-killed-set comparison is not enough: a
    mutant still 'killed' but now only by CRASH/timeout has lost its VALUE pin, and the killed set —
    which still contains its id either way — cannot see that. Comparing the contract set apart names
    exactly that regression. Wesker's `killed_by` is the source (assertion/exception = contract,
    crash/timeout = detection-only); a record without it contributes nothing.
    """
    return [
        mid
        for r in (killed_records or [])
        if r.get("killed_by") in ("assertion", "exception") and (mid := r.get("mutant_id"))
    ]


def _line_obligation_ids(proof_coverage: dict[str, list[int]]) -> list[str]:
    """Stable ids for each ADMISSIBLY-covered line (#62), so a lost proof line is named, not counted.

    Built from `admissible_proof_coverage` — the SAME baseline-green view the line ledger and audit
    rest on (#59) — so the preservation check and the certificate cannot disagree about which lines
    are proof. `file:line`, sorted, so two runs compare by identity and report stably.
    """
    return [f"line:{f}:{ln}" for f in sorted(proof_coverage) for ln in sorted(proof_coverage[f])]


def _arc_obligation_ids(arc_union: object) -> list[str]:
    """Stable ids for each ADMISSIBLY-covered branch edge (#62), or empty when arcs were not captured.

    Wesker exposes `admissible_arc_union` only when the trace ran with arc capture; absent or empty,
    this is `[]` and the arc comparison is a sound no-op (nothing was pinned, nothing can regress).
    """
    if not isinstance(arc_union, (set, frozenset, list, tuple)):
        return []
    try:
        return [f"arc:{a}-{b}" for (a, b) in sorted(arc_union)]
    except (TypeError, ValueError):
        return []


def owned_obligation_disposition(discharger_is_foreign: list[bool]) -> str:
    """Whether an obligation may enter a SELF-CONTAINED receipt (#62, pure — pinned).

    Policy 1 (self-contained receipts), the decided fork: a FOREIGN generated test — a sibling
    target's Detective-generated file — MAY accelerate this run but may NEVER be the SOLE owner
    discharging this target's obligation. That file is rewritten wholesale on the sibling's next
    converge, so an obligation resting only on it would silently regress when the sibling changes,
    and the certificate would depend on a mutable artifact this target does not own.

    ``discharger_is_foreign`` is one bool per test that discharges the obligation (True = a foreign
    generated test; False = a user test or THIS target's own generated test). Three answers, kept
    apart because they route differently and mean different things:

    * ``owned``        — at least one NON-foreign discharger. Self-contained; it enters the receipt.
    * ``foreign_only`` — has dischargers, and EVERY one is foreign. Excluded from the receipt; the
      fallback is the principled self-contained path (converge re-derives it with its own test).
    * ``unwitnessed``  — no discharger at all. Nothing pins it, and no witness is INVENTED for it:
      no discharger is attributed to it. This decision does not say whether the obligation is kept —
      its consumer keeps it, because an absent attribution is not a foreign dependency (#93).

    ``foreign_only`` and ``unwitnessed`` must not collapse into one falsy check: the first is a
    dependency this policy deliberately REFUSES to own, the second is a plain absence of evidence —
    different facts, and a reader (or a telemetry line naming the fallback) needs them apart.
    """
    if not discharger_is_foreign:
        return "unwitnessed"
    if all(discharger_is_foreign):
        return "foreign_only"
    return "owned"


def _self_owned_obligation_ids(
    result: Any, foreign: set[str]
) -> tuple[list[str], list[str], list[str], list[str]]:
    """The obligation-id sets a SELF-CONTAINED receipt may rest on (#62, policy 1 — the accessor).

    :func:`owned_obligation_disposition` is the decision; this resolves each obligation's
    dischargers against ``foreign`` (the bare test names of sibling targets' generated files, from
    :func:`foreign_generated_test_names`) and drops only the ``foreign_only`` ones — an obligation
    whose ONLY evidence is a foreign generated test, which that sibling rewrites wholesale on its
    next converge. KEPT: ``owned`` (a user test or this target's own) AND ``unwitnessed`` (a kill
    with no recorded killer is this target's kill, not a foreign dependency — never dropped for
    missing attribution). This is the ONE call site of the ``foreign_only`` vs ``unwitnessed``
    distinction: collapsing them would either drop an owned kill or keep a foreign-owned one.

    Killed / line / arc obligations carry per-test evidence (``kill_matrix``,
    ``admissible_proof_coverage`` keyed by test id, ``trace_evidence`` arcs) and are stripped
    exactly. CONTRACT is approximated by the mutant's ownership: Wesker reports the AGGREGATE
    ``killed_by``, not a per-test kill reason, so a value-pin owned SOLELY by a foreign assertion
    yet ALSO crash-killed by an owned test is (narrowly) kept — the residue named on #62, closable
    only by a per-test kill reason upstream. Returns ``(killed_ids, line_ids, arc_ids, contract_ids)``.
    """
    from .suite_edit import nodeid_function_name

    def _is_foreign(test_id: str) -> bool:
        return nodeid_function_name(test_id) in foreign

    kill_matrix = result.kill_matrix or {}

    def _mutant_kept(mid: str) -> bool:
        tests = kill_matrix.get(mid)
        if tests is None:  # killed but no recorded killer — unattributed, not a foreign dependency
            return True
        return owned_obligation_disposition([_is_foreign(t) for t in tests]) != "foreign_only"

    killed_ids = [
        mid for r in (result.killed_records or []) if (mid := r.get("mutant_id")) and _mutant_kept(mid)
    ]
    owned_records = [
        r for r in (result.killed_records or []) if (m := r.get("mutant_id")) and _mutant_kept(m)
    ]
    contract_ids = _contract_obligation_ids(owned_records)

    cov, _ = admissible_proof_coverage(result)
    own_cov = {tid: lines for tid, lines in cov.items() if not _is_foreign(tid)}
    # A line obligation is "target line L is covered by OWNED admissible evidence" — its identity is
    # the TARGET's source line, NEVER which test happens to cover it. `admissible_proof_coverage`
    # keys by test nodeid, and feeding that straight in made the id `line:{test}:{L}`, so a
    # regenerated suite that covers the SAME lines under different test names read as a mass
    # regression — the cold-start guard then reverted a strictly-BETTER suite (a run that reached
    # ✓ every-mutant-killed was rolled back to the incomplete one it improved on, so the
    # bare→`--input`→re-converge loop could not converge). Collapse owned coverage to the target
    # file's covered-line SET, the owner-independent model `_line_obligation_ids`'s own test uses.
    # (Kills key on `mutant_id` and arcs are a set — both already owner-independent; only lines,
    # dict-keyed by test, carried the owner.)
    target_file = result.function_key.split("::")[0]
    own_lines = sorted({ln for lines in own_cov.values() for ln in lines})
    line_ids = _line_obligation_ids({target_file: own_lines})

    own_arcs = {
        arc
        for ev in (result.trace_evidence or [])
        if getattr(ev, "admissible", False) and not _is_foreign(ev.test_id)
        for arc in ev.arcs
    }
    arc_ids = _arc_obligation_ids(own_arcs)
    return killed_ids, line_ids, arc_ids, contract_ids


def _progressed(previous: int, current: int) -> bool:
    """True when the survivor count strictly decreased."""
    return current < previous


def _converged(at_ceiling: bool, hit_max_iterations: bool) -> bool:
    """Converged when the ceiling is reached, or the loop stabilized before the cap."""
    return at_ceiling or not hit_max_iterations


def line_proof_basis(has_admissible: bool, engine_reports_it: bool, is_mapping: bool) -> str:
    """Which evidence the line axis may stand on (#59, pure — pinned).

    Four states, and collapsing any two of them is the defect:

    * ``admissible``    — the engine supplied an outcome-qualified view and it has entries.
      Only baseline-green, contained, non-truncated observations closed the ledger.
    * ``observed``      — the engine does not report the view at all (an older Wesker). The
      weaker union was used, and the certificate must SAY so: silently reverting reproduces the
      original defect while printing the same verdict, which is the unnamed-capability
      assumption Detective #60 forbids.
    * ``none_admissible`` — the engine reports the view and it is EMPTY. Distinct from
      ``observed`` on purpose: this is not a missing capability, it is a measurement saying no
      test's evidence qualifies. Treating it as "absent, fall back" would hand the ledger back
      to exactly the failing tests #59 exists to exclude — the emptiness IS the answer.

    * ``malformed``     — the engine reports the view and it is NOT A LINE LEDGER. A third
      party supplies this attribute, so "present" and "usable" are different facts, and the
      one that reached `missing_lines` was never checked. Distinct from ``none_admissible``
      for the same reason that one is distinct from ``observed``: an empty view is a
      MEASUREMENT saying nothing qualified, whereas a non-mapping view is a broken engine
      contract. Both close the ledger with nothing — refusing conservatively is the only safe
      action either way — but a user who sees "nothing qualified" goes looking at their tests,
      and a user who sees "malformed" goes looking at their Wesker. Naming the action and
      calling that the reason is how a toolchain fault gets filed as a test problem.

    The three booleans are separate because "the engine cannot tell me", "the engine told me
    nothing qualifies", and "the engine told me something I cannot read" are different facts
    that a single truthy check conflates.
    """
    if not engine_reports_it:
        return "observed"
    if not is_mapping:
        return "malformed"
    return "admissible" if has_admissible else "none_admissible"


def admissible_proof_coverage(result: Any) -> tuple[dict[str, list[int]], str]:
    """The line coverage a certificate's line ledger MAY rest on, and its named basis (#59).

    Only baseline-green, contained, non-truncated observations may discharge a line obligation;
    a baseline-FAILING test's trace proves nothing. Wesker #17 exposes that filtered view as
    ``admissible_line_coverage``. This is the ONE place the choice between it and the raw observed
    union is made, so converge and audit cannot drift — and that drift WAS the #59 bug: audit
    judged line completeness from the observed union and reached line-complete on a failing test's
    coverage, while converge already rested on the admissible view.

    Returns ``(proof_coverage, line_basis)`` where ``line_basis`` is the :func:`line_proof_basis`
    code. The raw union is used ONLY for ``observed`` — an engine too old to report the view.
    ``none_admissible`` and ``malformed`` KEEP the reported (empty / non-ledger) map on purpose:
    an empty admissible view is a measurement saying nothing qualified, and a non-mapping one is a
    broken engine contract — falling back to the observed union in either case would hand the
    ledger straight back to the failing tests this exists to exclude.

    The sentinel's whole job is one bit — did the engine report the attribute at all — consumed
    by :func:`line_proof_basis` and never used as a ledger.
    """
    sentinel: Any = object()
    admissible = getattr(result, "admissible_line_coverage", sentinel)
    reported: dict[str, list[int]] = admissible if isinstance(admissible, dict) else {}
    basis = line_proof_basis(
        has_admissible=bool(reported),
        engine_reports_it=admissible is not sentinel,
        is_mapping=isinstance(admissible, dict),
    )
    proof_coverage = result.line_coverage if basis == "observed" else reported
    return proof_coverage, basis


def _named_write_refused(report: Any, result: Any) -> tuple[tuple[str, str, str, str, str], ...]:
    """`audit.write_refused_survivors` over a converge's survivor report and final profile (#105): the
    accessor unpacks the objects; the decision is audit's, so the two verbs name them alike."""
    from .audit import write_refused_survivors

    # Direct (#95, B-faults): `SurvivorReport` declares it and every producer carries it.
    records = report.write_refused_records if report is not None else ()
    return write_refused_survivors([list(r) for r in records], dict(getattr(result, "kill_matrix", {}) or {}))


def _unobserved_reach(result: Any) -> dict[str, str]:
    """`audit.baseline_unobserved_reach` over a converge result: the tests whose reach was not observed."""
    from .audit import baseline_unobserved_reach

    return baseline_unobserved_reach(result)


def _missing_line_standings(result: Any, missing: list[int]) -> tuple[tuple[int, str], ...]:
    """``(line, standing)`` for each missing line (#139), read off ``result``'s observed coverage and its
    typed failing and errored tests, the derivation audit's page reads. The decision is
    `audit.missing_line_standing`; this accessor only unpacks the engine's result."""
    from .audit import (
        baseline_typed_outcomes,
        function_errored_tests,
        function_failing_tests,
        missing_line_standing,
    )

    kill_matrix = dict(getattr(result, "kill_matrix", {}) or {})
    line_coverage = dict(getattr(result, "line_coverage", {}) or {})
    typed = baseline_typed_outcomes(result)
    # Direct (#95, B-faults): Wesker's `ProfilingResult` declares `failing_tests` (floor >=1.2.2).
    failing = function_failing_tests(list(result.failing_tests or ()), kill_matrix, line_coverage, typed)
    errored = function_errored_tests(kill_matrix, line_coverage, typed)
    return tuple(
        (
            ln,
            missing_line_standing(
                ln,
                line_coverage,
                list(failing),
                list(errored),
                list(getattr(result, "not_consulted_dynamic", ()) or ()),
                list(_unobserved_reach(result)),
            ),
        )
        for ln in missing
    )


def admissible_line_owners(owner_ids: list[str], line_basis: str) -> tuple[str, ...]:
    """The line-coverage owners that MAY enter a certificate's proof basis (#59, pure — pinned).

    A line-only test — one that covers an admissible target line but kills no mutant — must be
    rerun by the final verification and named in the receipt, or a green line obligation rests on
    a test the certificate never actually reruns. The kill-matrix owners alone omit it, which is
    the open half of #59.

    But a line owner is admitted ONLY when the line axis stood on the ``admissible`` basis. The
    three other :func:`line_proof_basis` codes each contribute nothing, and for different reasons
    that a single truthy check would conflate:

    * ``observed``       — the owner map is the RAW union, keyed by every test including the
      baseline-FAILING ones #59 exists to exclude; admitting its owners reintroduces the defect.
    * ``none_admissible`` — the engine reported the view and it is empty: nothing qualified.
    * ``malformed``      — the view is not a line ledger: a broken engine contract, not evidence.

    So exactly one of the four codes yields owners. Returns them deduplicated and ordered, so the
    proof basis is deterministic regardless of the map's iteration order.
    """
    if line_basis != "admissible":
        return ()
    return tuple(sorted(dict.fromkeys(owner_ids)))


def _line_guards(func_node: ast.AST, lineno: int) -> list[str]:
    """The branch conditions that must ALL hold to REACH ``lineno`` — the enclosing if/elif/while/for
    tests, outermost first, so an uncovered line names its OWN requirement instead of borrowing a
    mutant's. ``total = 0.0`` inside ``if total < 0:`` -> ``['total < 0']``; an ``elif`` body yields the
    negation of the prior test plus its own. Empty when the line is unconditional (already on the main
    path — 'uncovered' there means a test simply never ran the function, not a missed branch), so the
    caller states nothing rather than a vacuous guard. Best-effort and read-only: any node without line
    spans is skipped, never guessed.
    """

    def _spans(stmts: list, ln: int) -> bool:
        return any(
            getattr(s, "lineno", 1 << 30) <= ln <= getattr(s, "end_lineno", getattr(s, "lineno", -1))
            for s in stmts
        )

    guards: list[tuple[int, str]] = []
    for n in ast.walk(func_node):
        if isinstance(n, ast.If):
            if _spans(n.body, lineno):
                guards.append((n.lineno, ast.unparse(n.test)))
            elif _spans(n.orelse, lineno):
                guards.append((n.lineno, f"not ({ast.unparse(n.test)})"))
        elif isinstance(n, ast.While):
            if _spans(n.body, lineno):
                guards.append((n.lineno, ast.unparse(n.test)))
        elif isinstance(n, ast.For):
            if _spans(n.body, lineno):
                guards.append((n.lineno, f"{ast.unparse(n.target)} in {ast.unparse(n.iter)}"))
    guards.sort()  # outermost (lowest lineno) first — the path condition reads top-down
    return [g for _, g in guards]


def _target_changed(full_path: str, snapshot: str) -> bool:
    """True when the target file no longer matches the start-of-run snapshot —
    including when it can no longer be read at all (deleted or moved is the
    limit case of edited). Two hashes; cheap enough to run on every verdict."""
    try:
        with open(full_path, encoding="utf-8") as fh:
            current = hashlib.sha256(fh.read().encode("utf-8")).hexdigest()
    except OSError:
        return True
    return current != snapshot


SHIP = "ship"
RETRY_UNMINIMIZED = "retry_unminimized"
RESTORE_PRIOR = "restore_prior"


def regression_recovery(regressed: bool, minimized: bool, retried: bool) -> str:
    """What the regression guard ships (#62 — pure, pinned). The guard compares this run's suite to
    the one already on disk as obligation sets; `old ⊆ new` is the invariant. Named codes:

      "ship"               nothing regressed — ship what this run built
      "retry_unminimized"  the MINIMIZED suite regressed and the superset built before trimming has
                           not been tried: write that instead. It holds every test the prior suite
                           pinned plus this run's new witnesses, so a wrong redundancy call (a live-
                           session kill matrix is noisy) costs minimality, never the witnesses
      "restore_prior"      regressed with nothing left to try — keep the file already on disk

    Before this decision the guard restored the prior file on ANY regression, which discarded the
    witnesses a run had just found whenever minimization was the thing that regressed: the same
    "N killable — a witness exists for each" every run, forever (measured 2026-09-06).
    """
    if not regressed:
        return SHIP
    if minimized and not retried:
        return RETRY_UNMINIMIZED
    return RESTORE_PRIOR


@restores_process_state(declared_roots)
def converge(
    file: str,
    function: str,
    project_root: str = ".",
    *,
    write_dir: str | None = "tests/detective",
    max_iterations: int = 3,
    call_site_inputs: list[dict] | None = None,
    supplied_inputs: list[tuple] | None = None,
    clock: float | None = None,
    env: tuple[tuple[str, str | None], ...] = (),
    receiver_factory: str | None = None,
    fast: bool = False,
    deadline_s: float | None = 300.0,
    include_shaped: bool = True,
    two_sign: bool = False,
    isolated: bool = False,
    progress: Callable[[int, int, float], None] | None = None,
    notify: Callable[[str], None] | None = None,
    authored: dict[str, dict[str, tuple[str, ...]]] | None = None,
) -> ConvergeResult:
    """Converge, with the consumer target's stdout contained off the report channel.

    A thin shell over :func:`_converge_impl`. The impl re-executes the target throughout
    (every profile, the witness search, golden capture), so a target that prints — or that
    RETURNS a printing object Detective then reprs — would spray the human/JSON channel from
    outside any per-test redirect. One command-level ``sys.stdout`` redirect catches every
    such site (``print`` binds ``sys.stdout`` at call time); the byte count is stamped onto
    the result so the run can name an integration target without gating on volume. stderr —
    the phase narrative — is untouched. This is #31's output contract; ``deadline_s`` (the
    one aggregate wall) is its termination contract, threaded through the impl.
    """
    with contained_stdout() as _sink:
        result = _converge_impl(
            file,
            function,
            project_root,
            write_dir=write_dir,
            max_iterations=max_iterations,
            call_site_inputs=call_site_inputs,
            supplied_inputs=supplied_inputs,
            clock=clock,
            env=env,
            receiver_factory=receiver_factory,
            fast=fast,
            deadline_s=deadline_s,
            include_shaped=include_shaped,
            two_sign=two_sign,
            isolated=isolated,
            progress=progress,
            notify=notify,
            authored=authored,
        )
    result = replace(result, stdout_bytes=_sink.bytes_written) if _sink.bytes_written else result
    # §14.1 — record the terminal verdict per (target, definition): the certificate a static reader
    # (`certify.read_behavior_status`) consults. A run that finds the hand-written suite already
    # complete writes NO synth and would otherwise leave no artifact at all. Recorded HERE, after
    # every path through the impl, so the CLI, decompose, receipt and the MCP all leave the same
    # record. Best-effort like the report: a failed ledger write never fails the run.
    from .certificates import (
        DEFAULT_WRITE_DIR,
        certificate_cut_reasons,
        certificate_refusal,
        record_certificate,
    )

    record_certificate(
        project_root,
        result.function,
        result.function_digest,
        result.standing,
        certificate_refusal(result.needs_receiver or "", tuple(result.environment_gated)),
        write_dir=write_dir or DEFAULT_WRITE_DIR,  # beside the suite — versioned with it, never purged
        # `validity_cut_reasons`, not the flattened field: the same source `standing` consumed.
        cut_reasons=certificate_cut_reasons(result.standing, result.validity_cut_reasons),
        # The set the certificate is conditional on (B-classes): candidates and the crash class, by id.
        modulo=result.certificate_modulo,
    )
    return result


def universe_standing(sampled: bool, estimate: int, scored: int, unscored: int) -> tuple[int, str]:
    """``(universe size, basis)`` for a run's operator-mutant universe (D#134, pure — pinned).

    Every denominator of a report is a count of MUTANTS under the policy that was measured. The universe
    used to be a static estimate taken before profiling under the one-sign policy, so a two-sign page said
    ``universe: 2 operator mutants`` beside ``7/12`` and ``universe_size: 2`` beside ``total_mutants: 12``.
    A percentage is never clamped to hide that: the figure comes from the measured population.

      "measured_census"          a comprehensive run: every mutant the policy generated is either scored or
                                 reached no verdict, so ``scored + unscored`` IS the universe
      "estimate"                 a sampled (fast) or cut run measured a subset, so the static count under
                                 the measured policy and observed codomain is the universe it sampled from
      "estimate_below_measured"  a sampled run whose estimate fell UNDER what it measured: the estimate is
                                 wrong for this target, the measured census stands in as a lower bound, and
                                 the page names that
    """
    measured = max(scored, 0) + max(unscored, 0)
    if not sampled:
        return measured, "measured_census"
    if estimate >= measured:
        return estimate, "estimate"
    return measured, "estimate_below_measured"


def zero_survivor_standing(scored: int, unscored: int) -> str:
    """What a converge pass with no value-survivor left has established (pure — pinned).

    Split out because the progress line said "✓ every mutant killed" whenever no value-survivor
    remained. Measured: a pass where every mutant was kept out of the denominator (11 not entered, 0
    scored) printed it, and so did #105's fixture beside a mutant whose write was prevented. Neither
    killed what it claimed.

      "all_killed"     every mutant was scored, and every scored mutant was killed
      "some_unscored"  every scored mutant was killed; ``unscored`` reached no verdict
      "none_scored"    no mutant reached a verdict: nothing was killed. The empty denominator's one
                       spelling, read from `validity.denominator_standing` (B-classes), never re-decided
    """
    if denominator_standing(scored) == "none_scored":
        return "none_scored"
    if unscored > 0:
        return "some_unscored"
    return "all_killed"


def _zero_survivor_line(n: int, result: Any) -> str:
    """The progress line `zero_survivor_standing` decides, over the engine result's own counts."""
    unscored = len(result.unscored_records)
    return {
        "all_killed": f"pass {n}: ✓ every mutant killed",
        "some_unscored": f"pass {n}: ✓ every scored mutant killed; {unscored} reached no verdict",
        "none_scored": f"pass {n}: no mutant reached a verdict, so none was killed",
    }[zero_survivor_standing(result.total_mutants, unscored)]


def completion_state(functionally_complete: bool, candidate_equivalent: bool) -> str:
    """The three-valued verdict, refined from ``functionally_complete`` (slice 4 Task D; pure — pinned).

    ``functionally_complete`` already holds every gap that blocks completeness (a killable, unclassified,
    authored-fence or step-budget-divergent survivor) and every forced refusal (a budget cut, a failing floor,
    a verification or reproducibility refusal, a non-gateable measurement). Reading from it, and never
    re-deriving its conjunction, keeps this verdict cut-aware. Each named code is one state of what is known:

      "incomplete"  not functionally_complete: a gap is open, or a refusal forces it
      "unknown"     functionally_complete and candidate_equivalent: UNPROVEN, no input distinguished them
      "complete"    functionally_complete and no candidate_equivalent survivor remains

    A crash-only survivor does not block ``functionally_complete``, so it is not an input here either.
    """
    if not functionally_complete:
        return "incomplete"
    if candidate_equivalent:
        return "unknown"
    return "complete"


def _converge_impl(
    file: str,
    function: str,
    project_root: str = ".",
    *,
    write_dir: str | None = "tests/detective",
    max_iterations: int = 3,
    call_site_inputs: list[dict] | None = None,
    supplied_inputs: list[tuple] | None = None,
    clock: float | None = None,
    env: tuple[tuple[str, str | None], ...] = (),
    receiver_factory: str | None = None,
    fast: bool = False,
    deadline_s: float | None = 300.0,
    include_shaped: bool = True,
    two_sign: bool = False,
    isolated: bool = False,
    progress: Callable[[int, int, float], None] | None = None,
    notify: Callable[[str], None] | None = None,
    authored: dict[str, dict[str, tuple[str, ...]]] | None = None,
) -> ConvergeResult:
    """Iterate diagnose→synthesize-sound→write→re-profile until ceiling or floor.

    ``fast=True`` samples ``_FAST_MAX_PER_CATEGORY`` greedily-selected ((1−1/e)-optimal)
    mutants per category per pass instead of the full universe — faster, converging over
    passes; the final validation is always comprehensive so the reported kill rate stays
    honest. ``fast=False`` (default) is comprehensive: every mutant, first pass.

    ``notify`` streams a live phase narrative (survivors found, tests written, kills,
    the finalize/classify steps) so a long multi-pass run is legible as it runs, not a
    silent monolith that dumps everything at the end. It is independent of ``progress``
    (per-mutant counts) and fires even in parallel mode, where the long runs are.
    """
    max_per_cat = _FAST_MAX_PER_CATEGORY if fast else 0
    say = notify or (lambda _m: None)
    # The ONE aggregate wall (issue #31). Every profile below draws ``budget_ms`` from the
    # SAME remaining budget — a monotonic clock started here, drawn down, floored at zero by
    # ``remaining_budget_ms`` — so no phase can reset or exceed it. ``deadline_s`` None or
    # <=0 means unbounded (``_deadline_ms`` None), restoring pre-#31 behaviour for a caller
    # that opts out. A blown wall stamps ``budget_cut`` in the phase that hit it; the run is
    # then non-gateable and cannot read COMPLETE.
    _deadline_ms = deadline_s * 1000.0 if deadline_s and deadline_s > 0 else None
    _t0 = time.monotonic()

    def _budget_ms() -> float | None:
        return remaining_budget_ms(_deadline_ms, (time.monotonic() - _t0) * 1000.0)

    def _budget_s() -> float | None:
        _ms = _budget_ms()
        return None if _ms is None else _ms / 1000.0

    def _verified(setup_code: str, assertion_code: str, project_root: str) -> bool:
        remaining = _budget_s()
        # The property's own wall is a liveness bound in reference seconds, stretched by the machine's
        # calibrated slowdown (Wesker#27) like every other wall that can decide; the aggregate deadline
        # is a real one and is never stretched.
        wall = _stretched_wall(5.0)
        timeout = wall if remaining is None else min(wall, remaining)
        return property_holds(setup_code, assertion_code, project_root, timeout_s=timeout)

    budget_cut = False
    cut_phase = ""
    # Typed refusals for goldens that would have pinned the environment
    # (issue #23) — accumulated across passes, deduped, carried on the result.
    environment_coupled: list[str] = []
    # RUNTIME coupling evidence, kept separate from the user-facing notes above: those are prose,
    # and deciding a gate by matching message text is how the two drift apart. This holds
    # disposition CODES, accumulated across passes because a later pass may be the one that runs
    # the site where the read happens.
    _runtime_coupled: list[str] = []
    root = os.path.abspath(project_root)
    # When write_dir escapes the project tree (an absolute or ../ path), the
    # re-profile's project-tree test discovery cannot see the tests converge writes
    # there, so it would report a false 0% kill for mutants it actually killed. Feed
    # that dir to profile as an extra test root so the kill count reflects the tests
    # we wrote, wherever they landed. In-tree write_dirs need nothing (already scanned).
    extra_test_dirs: tuple[str, ...] = ()
    if write_dir:
        _wd = os.path.abspath(write_dir if os.path.isabs(write_dir) else os.path.join(root, write_dir))
        if _wd != root and not _wd.startswith(root + os.sep):
            extra_test_dirs = (_wd,)
    full = file if os.path.isabs(file) else os.path.join(root, file)
    with open(full, encoding="utf-8") as fh:
        source_text = fh.read()
    # The snapshot every verdict below is ABOUT. If the file changes under the
    # run, the mutants come from this parse while the suite imports the edited
    # module from disk — an incoherent measurement that used to print as a
    # clean verdict (issue #17: an edit mid-run produced `0/26 killed` with
    # line numbers pointing at moved lines). Re-checked at verdict time;
    # a mismatch stamps the result STALE instead of letting it stand.
    source_snapshot = hashlib.sha256(source_text.encode("utf-8")).hexdigest()
    tree = ast.parse(source_text, filename=full)
    qualname, node = _resolve(tree, function)
    # Both, though `_resolve` only ever returns them together (`None, None` or a real pair):
    # checking one leaves the other `... | None` for every reader below, and the twelve
    # unnarrowed uses that follow were each a type error a checker reports and a human skips.
    if qualname is None or node is None:
        raise LookupError(f"function {function!r} not found in {file}")
    func_key = f"{os.path.relpath(full, root)}::{qualname}"
    # Read once here, not per witness: every rendered call site in this run names its
    # arguments from the same signature (see `_kwargs_names`).
    kw_names = _kwargs_names(node, qualname)
    # Resolve an explicit --receiver-factory ONCE (issue #25). The parsed callable drives live
    # receiver construction (capture + witness search) and its import/render go into the emitted
    # test; a bad spec fails fast here. `_exec_binding` also carries the certificate-scoping identity
    # (`receiver_identity`) and any named receiver refusal (property / needs-receiver) for the result.
    _rf = parse_receiver_factory(receiver_factory) if receiver_factory else None
    _live_for_binding = _load_original(full, qualname)
    _exec_binding = (
        resolve_execution(node, qualname, _live_for_binding, factory=_rf)
        if _live_for_binding is not None
        else None
    )
    _receiver_identity = _exec_binding.plan.identity if (_exec_binding and _exec_binding.plan) else None
    _receiver_refusal = _exec_binding.refusal if _exec_binding else None
    # Two branches, no third: either test files name this target, or none do. Asked with
    # the SAME predicate discovery scopes by — a banner that decided this independently
    # could contradict the run it is describing. Said while it happens, because otherwise
    # the user watches a baseline of zero tests scroll past with no reason given.
    synthesized_only = not relevant_test_files(root, full, [qn for qn, _ in walk_functions(tree)])
    if synthesized_only:
        say("no existing test reaches this target — synthesizing its suite from scratch…")
    # A supplied input is the ONE thing here a human had to know — the semantic prior
    # synthesis provably could not build. Union it with anything remembered for this
    # function and record it, so it is asked for once, not once per command: `decompose`
    # runs its own converge and used to re-print a residual the user had just filled.
    from . import samples

    recalled = len(samples.load(root, func_key))
    supplied_inputs = samples.merge(root, func_key, supplied_inputs) or None
    if recalled and supplied_inputs:
        say(f"recalled {recalled} supplied input(s) from a previous run")
    # The mutant UNIVERSE (behavioral degrees of freedom) — a cheap AST count, the
    # denominator of specification completeness; reported so the user sees how much of the
    # space was covered. Comprehensive tests all of it; fast samples a greedy subset/pass.
    # The categories of the policy THIS run measures (two-sign adds the μ⁻ families): a one-sign count
    # beside a two-sign population is a denominator of another unit (D#134).
    _cats = filter_categories(node, is_pure(node, is_method="." in (qualname or "")), two_sign=two_sign)

    iterations: list[ConvergeIteration] = []
    written_path: str | None = None
    initial: int | None = None
    previous: int | None = None
    hit_max = True
    # Accumulate sound properties ACROSS passes, keyed by assertion (identical
    # assertions are the same test). Each pass re-renders the UNION — never just
    # the current pass — so a later pass cannot overwrite an earlier pass's killers.
    #
    # ...and across RUNS, for the same reason. This dict starting empty each invocation was
    # the same overwrite one scope up: the suite file is re-rendered wholesale from it, so a
    # pin the previous run wrote and this run's search did not re-derive was destroyed before
    # anything measured it. That is why a target could alternate forever — round A's tests
    # answered, then discarded by round B — and why re-converging silently shrank a suite.
    from . import pins

    fn_digest = pins.function_digest(node)

    def _render_suite(props: list[ExecutableProperty]) -> str:
        return _bounded_work(
            lambda: render_module(func_key, props, function_digest=fn_digest, numeric_backend=fn_backend),
            _budget_s(),
            phase="suite_render",
            # The renderer owns Ruff's subprocess pipes; property construction above
            # has already converted consumer values to source under its own guard.
            guard_writes=False,
        )

    # #70: whether THIS target's module reaches a platform-dependent numeric backend. Computed here,
    # once, because this is the layer that holds the target's source — the renderer must not sniff
    # the process, which answers "is numpy loaded anywhere" and stamps every float in any project
    # that uses numpy at all. Empty on any read failure, which renders exactly today's header.
    try:
        from .synthesis.writer import numeric_backend_for

        _full_target = file if os.path.isabs(file) else os.path.join(project_root, file)
        with open(_full_target, encoding="utf-8") as _fh:
            fn_backend = numeric_backend_for(_fh.read())
    # BLE001: a provenance stamp must never be what stops a suite being written
    except Exception:  # noqa: BLE001
        fn_backend = ""
    # Keyed by SEMANTIC identity, not assertion text (#61). Two properties whose assertion
    # reads the same but whose setup, inputs, preconditions or intended mutant differ are
    # different obligations; keying on the text dropped the second as a duplicate and silently
    # unpinned a real behaviour. Nor an ordinal: generated test names and pytest parameter ids
    # shift on every insertion, so anything positional makes two runs incomparable.
    # The suite as built BEFORE minimization trimmed it, kept only when trimming happened — the
    # regression guard's retry candidate (`regression_recovery`).
    pre_minimal: dict[str, ExecutableProperty] | None = None
    accumulated: dict[str, ExecutableProperty] = {
        property_identity(p): p for p in pins.load(root, func_key, fn_digest, verify=_verified)
    }
    if accumulated:
        say(f"recalled {len(accumulated)} pinned test(s) from a previous run")

    # COLD START. Pins protect the second run onward; the FIRST run after an upgrade — or any
    # run whose store was purged — still faces a suite file written by an older version, with
    # an accumulator that does not contain it, and re-renders it wholesale. So hold the bytes
    # and what they measured. A run that ends up killing LESS than the file it replaced has
    # not converged anything; it has destroyed evidence, and the honest artifact is the file
    # that was already there.
    prior_suite_source = ""
    prior_suite_path = ""
    if write_dir:
        _wdir = write_dir if os.path.isabs(write_dir) else os.path.join(root, write_dir)
        # Through `synth_filename`, not a second copy of the rule: the guard has to look at the
        # file `_write` will actually replace, and two spellings of "where does it live" drift.
        prior_suite_path = os.path.join(_wdir, synth_filename(func_key))
        with contextlib.suppress(OSError):
            with open(prior_suite_path, encoding="utf-8") as fh:
                prior_suite_source = fh.read()
    baseline_killed: int | None = None
    # The floor (#114): the tests that are this function's business and fail on current code, read
    # off the FIRST profile — the suite on disk, before anything is written. Non-empty stops the run.
    floor_failing_tests: tuple[str, ...] = ()
    # The same baseline as an obligation SET (#62). The count is retained only for the message
    # and for the fallback when the engine supplies no per-mutant records.
    baseline_killed_ids: list[str] = []
    # And the SAME baseline as line / arc / declared-CONTRACT obligation sets (#62), so a run that
    # keeps the killed set intact but drops a proof line, a branch edge, or downgrades a value pin to
    # a crash-only kill is still caught. Each is compared by stable id, never by count.
    baseline_line_ids: list[str] = []
    baseline_arc_ids: list[str] = []
    baseline_contract_ids: list[str] = []
    # #62 mechanism-2 (policy 1 — self-contained receipts): a sibling target's generated test may
    # ACCELERATE this run but must never be the SOLE owner of an obligation the certificate rests on,
    # because that file is rewritten wholesale on the sibling's next converge. Read the foreign names
    # once (a tree walk) and strip them from every obligation set below — baseline AND final.
    _foreign_names = foreign_generated_test_names(root, func_key)
    # A supplied `--input` is evidence the REPORT ASKED THE USER FOR, so it is owed a synthesis pass
    # even when the mutants selected this run are already dead. Tracked so that pass happens exactly
    # once — see the zero-survivor branch below for why it exists at all.
    _inputs_honoured = False
    initial: int | None = None
    initial_total_mutants: int | None = None
    initial_scored_mutants: int | None = None
    initial_killed_mutants: int | None = None
    initial_mut_survivors: int | None = None
    initial_val_killed: int | None = None

    for _pass in range(max_iterations):
        # Stop STARTING new work once the wall is gone (issue #31): a fresh pass would only
        # re-enter profiling with a zero budget and produce another cut. Break here so the
        # finalize/classify below run on what we have, cut-stamped.
        # One owner for "is the wall gone" (#31). This used to guard on `_deadline_ms` while
        # reading `_budget_ms()`, which is correct only via an invariant held in another name.
        if budget_is_exhausted(_budget_ms()):
            budget_cut, cut_phase = True, cut_phase or "mutant profiling"
            say("⚠ aggregate deadline exhausted — cutting the profiling loop")
            break
        result = profile(
            file,
            function,
            project_root,
            budget_ms=_budget_ms(),
            max_per_category=max_per_cat,
            pass_index=_pass,
            extra_test_dirs=extra_test_dirs,
            progress=progress,
            include_shaped=include_shaped,
            two_sign=two_sign,
            isolated=isolated,
        )
        if result.budget_exhausted and not budget_cut:
            budget_cut, cut_phase = True, "mutant profiling"
        if baseline_killed is None:
            # Measured BEFORE this run writes anything: what the suite already on disk kills.
            baseline_killed = result.total_killed
            # All four obligation classes of the prior suite (#62), from the SAME profile, so the
            # preservation check sees a lost proof line / branch edge / value pin, not only a lost
            # kill — and foreign-stripped (#62 mechanism-2): a prior obligation owned SOLELY by a
            # sibling's generated test is not one this target's certificate may claim, so it never
            # enters the baseline the guard restores toward.
            baseline_killed_ids, baseline_line_ids, baseline_arc_ids, baseline_contract_ids = (
                _self_owned_obligation_ids(result, _foreign_names)
            )
        if getattr(result, "routing_outcome", "") == ROUTING_FAILED:
            # #91: routing — the applicability bound — failed, so no test was authorised and every
            # mutant "survived" an empty observation. Synthesizing against that would WRITE tests for
            # behaviour the suite may already pin, from a measurement that observed nothing. Stop; the
            # final measurement carries the named cut and its remedy. `converged` stays False: a loop
            # stopped by blindness reached no fixed point.
            say("⚠ routing failed — no test was authorised for this function; nothing was synthesized")
            break
        if _pass == 0:
            # #114 — THE FLOOR COMES FIRST. A test that is this function's business (it killed a mutant
            # or executed a line) and fails on current code means the suite disagrees with the code right
            # now. Characterizing the code as it is would pin the behaviour that test says is wrong, and a
            # squeeze to the ceiling over a floor that does not hold certifies nothing. Audit's FAILING NOW
            # reads the same derivation, so the two verbs cannot answer differently for one suite. Stop
            # before synthesis, exactly as a routing failure does; `standing` reads `floor_failing`.
            # Typed outcomes too (#124): a test whose call raised fails as surely as one whose
            # assertion did, and the engine's own list carries only the second.
            from .audit import baseline_typed_outcomes, function_failing_tests

            floor_failing_tests = function_failing_tests(
                list(result.failing_tests or ()),
                dict(getattr(result, "kill_matrix", {}) or {}),
                dict(getattr(result, "line_coverage", {}) or {}),
                baseline_typed_outcomes(result),
            )
            if floor_failing_tests:
                say(
                    f"⚠ {len(floor_failing_tests)} test(s) that reach this function fail on current code — "
                    "nothing was synthesized"
                )
                break
        # Value-survivors: what the suite hasn't pinned the RETURN VALUE of — true
        # survivors plus crash/timeout kills. Converging drives THIS to zero, so a
        # crash-dominated "100%" no longer reads as done.
        survivors = result.value_survived
        if initial is None:
            initial = survivors
            initial_total_mutants = result.total_mutants
            initial_scored_mutants = getattr(result, "scored_mutants", result.total_mutants)
            initial_killed_mutants = result.total_killed
            initial_mut_survivors = result.total_survived
            initial_val_killed = result.value_killed

        # Zero survivors normally ENDS the run — but not while a user-supplied `--input` is still
        # unspent. Measured: a six-argument wrapper whose suite already killed every selected mutant
        # printed "supply a distinguishing --input", and supplying one wrote NO test and reprinted
        # the same line. The remedy was inert exactly where it was offered, because this branch
        # returns before golden capture ever sees the input. An instruction that cannot be followed
        # is worse than none: it spends the reader's trust and their time. Fall through ONCE.
        if survivors == 0 and not (supplied_inputs and not _inputs_honoured):
            iterations.append(ConvergeIteration(0, 0))
            hit_max = False
            say(_zero_survivor_line(_pass, result))
            break
        if survivors == 0:
            say(_zero_survivor_line(_pass, result) + "; pinning the supplied input(s)…")

        if previous is not None and not _progressed(previous, survivors):
            iterations.append(ConvergeIteration(survivors, 0))  # no progress -> floor
            hit_max = False
            say(f"pass {_pass}: {survivors} survivor(s) — no progress, at floor")
            break
        previous = survivors
        say(f"pass {_pass}: {survivors} value-survivor(s) — synthesizing killing tests…")

        props = _bounded_work(
            lambda _result=result: _rendered_properties(
                _result.value_survivor_records, func_key, node, call_site_inputs, root
            ),
            _budget_s(),
            phase="property_render",
            # Each survivor's rendering owns its write guard (#105), so one refused write skips that
            # survivor's property rather than ending the run.
            guard_writes=False,
        )
        # Pure functions also get golden-capture properties, which pin the exact
        # return value and kill the VALUE/ARITHMETIC survivors oracle-light can't.
        #
        # `world_effects` as well as `is_pure`, because `is_pure` answers a different question and
        # was measured saying `shutil.rmtree(p)` is PURE — it looks for observability, and rmtree
        # returns None and mutates nothing in-process. Capture then CALLS the target on a
        # `representative_site`, i.e. a path we invented. `is_pure` alone put "delete this
        # directory tree" one synthesized argument away from running.
        if is_pure(node, is_method="." in (qualname or "")) and not world_effects(node):
            golden_props, refused = _bounded_work(
                lambda: _golden_properties(
                    func_key,
                    node,
                    full,
                    qualname,
                    root,
                    supplied_inputs=supplied_inputs,
                    clock=clock,
                    env=env,
                    receiver_factory=_rf,
                    coupled=_runtime_coupled,
                ),
                _budget_s(),
                phase="golden_capture",
                # Golden capture owns its per-invocation write guard. Its loader also
                # performs legitimate bytecode-cache maintenance outside those calls.
                guard_writes=False,
            )
            props += golden_props
            # The supplied inputs have now had their synthesis pass, so the zero-survivor branch
            # above may end the run on the next lap rather than looping on the same evidence.
            _inputs_honoured = True
            for note in refused:
                if note not in environment_coupled:
                    environment_coupled.append(note)
                    say(f"⚠ {note}")
        sound = []
        for p in props:
            if budget_is_exhausted(_budget_ms()):
                budget_cut, cut_phase = True, "property verification"
                break
            if not p.needs_oracle and _verified(p.setup_code, p.assertion_code, root):
                sound.append(p)
        new_sound = [p for p in sound if property_identity(p) not in accumulated]
        for p in new_sound:
            accumulated[property_identity(p)] = p
        source = _render_suite(list(accumulated.values()))
        if source and write_dir:
            target = write_dir if os.path.isabs(write_dir) else os.path.join(root, write_dir)
            written_path = _write(source, target, func_key, root) or None
        iterations.append(ConvergeIteration(survivors, len(new_sound)))
        if new_sound:
            _wrote = f" [{os.path.basename(written_path)}]" if written_path else ""
            say(f"pass {_pass}: +{len(new_sound)} new killing test(s) written{_wrote}")

        if not new_sound:  # no NEW sound test this pass -> no further progress possible
            hit_max = False
            say(f"pass {_pass}: no new killing test for the remaining survivor(s) — at ceiling")
            break

    # Witness-driven kill pass: the equivalence search tries richer inputs than the
    # single golden capture, so it finds distinguishing inputs that kill survivors the
    # loop left standing. A witness is a PROOF of killability, so the golden test at
    # that input deterministically kills the mutant — auto-write it (auto-apply
    # principle: deterministically-guaranteed-correct → just do it).
    # #39: a return that reads the environment is not value-capturable by the witness pass — its
    # original-vs-mutant search pins the ORIGINAL's clock/pid/env value, green this second and red
    # the next. Unlike the golden-capture pass above, the witness pass CANNOT freeze the clock (it
    # does not thread `--clock` into its search or its emitted row), so even WITH --clock it would
    # emit an unfrozen witness row — violating "every emitted row uses that same value". So it skips
    # value goldens for ANY env-reading function; the `--clock`-aware golden-capture pass is the only
    # path that emits a frozen, deterministic row. Error-path (raises) witnesses stay allowed: a
    # raise is not an env-coupled value. The golden-capture pass already surfaced the reason.
    # The static scan is the FLOOR, not the answer: it reads this function's own body, and its own
    # docstring concedes "an environment read one helper down is not seen". `_runtime_coupled`
    # carries what actually running the function showed — an aliased `getenv`, a `date.today()`
    # below the target — so the gate consumes the measured signal instead of re-deriving a narrower
    # proxy of it. Either source alone leaves a door open; measured, both doors were open with only
    # the scan.
    _capturable = not environment_reads(node) and not _runtime_coupled
    # METHOD BINDING (#25): render witness rows for a method as `Owner().method(...)` / `Owner.method(...)`
    # (or `make().method(...)` under an explicit --receiver-factory). The witness `.args` are already
    # receiver-free (classify_survivors bound the receiver to FIND them); only the emitted call + import
    # need the receiver-aware form. Reuses `_exec_binding`; defaults to the function form.
    _render_call_expr = _exec_binding.call_expr if _exec_binding is not None else None
    _render_import_stmt = _exec_binding.import_stmt if _exec_binding is not None else None
    # For a receiver-STATE witness (#25 fallback), the emitted test keeps a HANDLE to the receiver
    # (`recv = <make>; recv.m(args); assert recv.attr == …`) rather than the throwaway `make().m(...)`
    # value form. The receiver's render is the plan's (`Owner()` / `make()`); its import is the
    # factory import when explicit, else the owner class from the target module.
    _receiver_render = (
        _exec_binding.plan.render if (_exec_binding is not None and _exec_binding.plan is not None) else None
    )
    _method_attr = _exec_binding.binding.attribute if _exec_binding is not None else None
    _owner = _exec_binding.binding.owner if _exec_binding is not None else None
    if write_dir and iterations and not budget_is_exhausted(_budget_ms()):
        say("witness pass: searching richer inputs for a distinguishing kill…")
        pre = classify_survivors(
            file,
            function,
            project_root,
            profile_result=result,
            call_site_inputs=supplied_inputs,
            extra_test_dirs=extra_test_dirs,
            deadline_s=_budget_s(),
            receiver_factory=_rf,
            include_shaped=include_shaped,
            two_sign=two_sign,
            authored=authored,
        )
        witnessed = False
        n_witnessed = 0
        for verdict in pre.killable:
            if budget_is_exhausted(_budget_ms()):
                budget_cut, cut_phase = True, "witness writing"
                break
            w = verdict.witness
            if w is None:
                continue
            # A raising original gets the pytest.raises form (error-path coverage);
            # a value-returning one gets the golden form. Both are auto-written when
            # they hold on the unmutated function — the raises form closes the line +
            # mutant gap that error paths otherwise leave open.
            is_raises = w.original.startswith("<raised")
            # An env-coupled value golden is declined (#39); the raises form is not a value.
            if not _capturable and not is_raises:
                continue

            def render_witness(w=w, is_raises=is_raises):
                if w.state_pins:
                    # A state witness pins the receiver after the same call.
                    return _state_witness_property(
                        func_key,
                        w,
                        root,
                        receiver_render=_receiver_render,
                        method_attr=_method_attr,
                        owner=_owner,
                        factory_import=_render_import_stmt,
                    )
                if is_raises:
                    return _raises_witness_property(
                        func_key,
                        w,
                        root,
                        kw_names,
                        call_expr=_render_call_expr,
                        import_stmt=_render_import_stmt,
                    )
                return _witness_property(
                    func_key, w, root, kw_names, call_expr=_render_call_expr, import_stmt=_render_import_stmt
                )

            prop = _bounded_work(render_witness, _budget_s(), phase="witness_render")
            if prop is None:
                continue
            if property_identity(prop) not in accumulated and _verified(
                prop.setup_code, prop.assertion_code, root
            ):
                accumulated[property_identity(prop)] = prop
                witnessed = True
                n_witnessed += 1
        # Crash-only survivors the CURRENT suite does not reach: no value-witness exists
        # (the mutant raises rather than returning a different value, so nothing can
        # value-pin it — the accounting stays honest about that), but the search DID find
        # the input where original and mutant part ways. A golden capture of the
        # ORIGINAL's value there is a sound test that fails-by-crash under the mutant: it
        # moves the mutant from "reached by no test at all" to "crash-detected", which is
        # the detection gap the old report papered over with "your suite already detects
        # them". Suite-detected ones are left alone — a test already covers them.
        n_crash_detect = 0
        for verdict in pre.equivalent:
            if budget_is_exhausted(_budget_ms()):
                budget_cut, cut_phase = True, "witness writing"
                break
            w = verdict.crash_witness
            # A crash-detection golden also captures the ORIGINAL's value — declined when the
            # return is env-coupled (#39), for the same straddle reason as the value witnesses.
            if w is None or verdict.suite_detected or not _capturable:
                continue
            prop = _bounded_work(
                lambda w=w: _witness_property(
                    func_key, w, root, kw_names, call_expr=_render_call_expr, import_stmt=_render_import_stmt
                ),
                _budget_s(),
                phase="witness_render",
            )
            # The value-witness loop above already declines a None; this one did not, and it is
            # the site that shipped the machine-specific golden (#30).
            if prop is None:
                continue
            if property_identity(prop) not in accumulated and _verified(
                prop.setup_code, prop.assertion_code, root
            ):
                accumulated[property_identity(prop)] = prop
                witnessed = True
                n_crash_detect += 1
        # A stale mutant is killed by a SEQUENCE: one test calling the function on two inputs with
        # different results (D#140 item 1). One test serves every stale mutant of the function.
        for verdict in pre.history_dependent:
            if verdict.history != "second_call_pair" or verdict.history_pair is None or not _capturable:
                continue
            if budget_is_exhausted(_budget_ms()):
                budget_cut, cut_phase = True, "witness writing"
                break
            prop = _bounded_work(
                lambda pair=verdict.history_pair: _history_pair_property(
                    func_key,
                    pair,
                    root,
                    kw_names,
                    call_expr=_render_call_expr,
                    import_stmt=_render_import_stmt,
                ),
                _budget_s(),
                phase="witness_render",
            )
            if prop is None:
                continue
            if property_identity(prop) not in accumulated and _verified(
                prop.setup_code, prop.assertion_code, root
            ):
                accumulated[property_identity(prop)] = prop
                witnessed = True
                n_witnessed += 1
        if n_crash_detect:
            say(
                f"witness pass: +{n_crash_detect} crash-detection test(s) auto-written "
                "(crash-only survivor reached by no existing test)"
            )
        if witnessed:
            source = _render_suite(list(accumulated.values()))
            target = write_dir if os.path.isabs(write_dir) else os.path.join(root, write_dir)
            written_path = _write(source, target, func_key, root) or None
            say(f"witness pass: +{n_witnessed} distinguishing kill test(s) auto-written")

    # Authoritative final measurement — reflects every written test, including
    # the last pass's, and is the validation of what converge actually achieved.
    # Named by what is TRUE this run: under a failing floor (#114), or when every generated test was
    # redundant, no test was written, and "against the written suite" claimed a suite that is not there.
    # "No test", never "nothing": the certificate ledger is still written, after this line.
    say(
        "finalizing — re-profiling the full mutant universe against the written suite…"
        if written_path
        else "finalizing — re-profiling the full mutant universe against the existing suite "
        "(no test written this run)…"
    )
    final_result = profile(
        file,
        function,
        project_root,
        budget_ms=_budget_ms(),
        extra_test_dirs=extra_test_dirs,
        progress=progress,
        include_shaped=include_shaped,
        two_sign=two_sign,
        isolated=isolated,
        full_matrix=True,
    )
    if final_result.budget_exhausted and not budget_cut:
        budget_cut, cut_phase = True, "finalization"
    # Don't SHIP a suite our own minimal-cover immediately flags as non-minimal: drop any test
    # WE generated that is redundant for BOTH kills AND lines (zero marginal contribution), then
    # re-profile so every reported number reflects what is actually on disk. Only individual
    # (non-parametrized) properties are droppable — golden captures fold into one parametrized
    # test and each case is already minimal-cover-selected. This is a NON-generation, not a
    # deletion of a user's own test, so it honors "deletion never auto".
    if written_path and write_dir:
        names = individual_test_names(func_key, list(accumulated.values()))
        # Issue #7: the redundancy decision must not count a SIBLING target's generated
        # tests as evidence — their file is rewritten wholesale on that target's next
        # converge, and a witness dropped on their support silently regresses this
        # target's certificate. User tests and this target's own tests remain evidence.
        # Weigh deletion on the SAME admissible ledger the certificate rests on (#59). A warm run
        # replays traces that are proof-inadmissible, so the raw `line_coverage` can show a test as
        # line-redundant while the admissible view still needs it — dropping it then deletes a test
        # the certificate requires. Strip foreign evidence from the ADMISSIBLE lines, not the raw
        # union. On a cold run the two coincide, so this is a no-op there.
        _own_admissible, _ = admissible_proof_coverage(final_result)
        # The FULL per-test kill relation, never the result's first-killer credit (#145): which test
        # Wesker credits with a mutant follows execution order, so a test it credits with nothing may
        # be the only one that kills it once its predecessor goes (Wesker#49), and a test it credits
        # with everything may be as redundant as any. Where the profile has no whole relation (a cut, an
        # unscored mutant, a scan the engine calls partial) the standing is named and NOTHING is
        # dropped — a redundancy call without the relation is a guess about what the suite pins.
        from .audit import kill_relation_of

        _relation = kill_relation_of(final_result, normalize_validity(final_result).admits_certificate)
        own_matrix, own_lines = strip_foreign_evidence(
            _relation.matrix,
            _own_admissible,
            foreign_generated_test_names(root, func_key),
        )
        # Resolve each redundant identifier to its function name before the lookup (#13). The
        # profile keys tests by pytest nodeid (Wesker #16) or Wesker's `legacy:` fallback;
        # `individual_test_names` keys by the BARE rendered name. `n in names` therefore never
        # matched and `drop` was ALWAYS empty — the minimization below existed, announced itself
        # in a `say(...)`, and had not run since the identity moved. Measured: converge shipped 23
        # tests where 8 carry the whole certificate, and its own audit flagged 16 one command later.
        # The HONEST universe, as the exact cover reads it (slice 3 completion): see minimize.redundant_2axis.
        _redundant = (
            redundant_2axis(
                own_matrix,
                own_lines,
                subsumed_ids=frozenset(getattr(final_result, "static_subsumed", None) or {}),
            )
            if _relation.standing == "full_matrix"
            else set()
        )
        # KEYED BY property_identity, because that is what `accumulated` is keyed by. It used to
        # collect `assertion_code`, which the filter below then looked up among identity keys —
        # two different key spaces, so the drop silently shrank to whatever coincided. Measured:
        # 16 redundant tests resolved and `names` held all 16, yet `drop` came out with 4 entries.
        # `assertion_code` was the identity until #61 moved accumulation to semantic identity;
        # this is the half of that change that did not follow.
        drop = {
            property_identity(names[_fn]) for n in _redundant if (_fn := nodeid_function_name(n)) in names
        }
        # Issue #13: parametrized golden ROWS are droppable too. A golden that merely
        # duplicates a stable hand-written test adds zero marginal obligation, and the
        # profile says so — by the row's rendered name (`test_x_golden[args2-…]`). Map
        # the row index back to its property and drop it like any other redundancy;
        # #5's no-AST-surgery posture is untouched because this re-renders Detective's
        # OWN file, it never edits a user's parametrize.
        golden_base, golden_rows = golden_row_properties(func_key, list(accumulated.values()))
        for n in _redundant:
            # Same resolution for the parametrized rows: `n` is a nodeid, so the raw `partition`
            # left `base` as the whole `path::test_x` and it never equalled the bare `golden_base`.
            base, _, case = nodeid_function_name(n), "", n.partition("[")[2]
            if base != golden_base or not case:
                continue
            row = re.match(r"args(\d+)", case)
            if row and int(row.group(1)) < len(golden_rows):
                drop.add(property_identity(golden_rows[int(row.group(1))]))
        if drop:
            # The superset this run built BEFORE trimming — the regression guard below retries it when
            # the trimmed suite turns out to pin less than the prior one did (a redundancy call made on
            # a live-session kill matrix can be wrong, and a wrong drop must cost minimality, never the
            # witnesses this run found).
            pre_minimal = dict(accumulated)
            accumulated = {k: v for k, v in accumulated.items() if k not in drop}
            target = write_dir if os.path.isabs(write_dir) else os.path.join(root, write_dir)
            if accumulated:
                source = _render_suite(list(accumulated.values()))
                written_path = _write(source, target, func_key, root) or None
            elif written_path:
                # Every generated property was redundant against stable user evidence:
                # the honest artifact is NO file, not an empty shell reporting itself
                # as a written suite. The live session must hear about the delete the
                # same way it hears about every write (see certify._write).
                from Wesker.ci import refresh_live_suite

                with contextlib.suppress(OSError):
                    os.remove(written_path)
                refresh_live_suite(root, written_path)
                written_path = None
            say(f"minimizing — dropped {len(drop)} redundant test(s) our own cover flagged")
            final_result = profile(
                file,
                function,
                project_root,
                budget_ms=_budget_ms(),
                extra_test_dirs=extra_test_dirs,
                progress=progress,
                include_shaped=include_shaped,
                two_sign=two_sign,
                isolated=isolated,
                full_matrix=True,
            )
            if final_result.budget_exhausted and not budget_cut:
                budget_cut, cut_phase = True, "minimization"

    # The check the accumulator cannot make on a cold start: is the suite we are about to ship
    # WORSE than the one we replaced? Compared as an obligation SET, not a count (#62). A count
    # cannot express WHICH behaviours are pinned, so {A,B} -> {B,C} held the total at 2 while A
    # regressed, and the guard saw nothing — a run that trades one obligation for another and
    # reports convergence. Containment is strictly stronger and subsumes the old rule, since
    # `old ⊆ new` forbids a drop in size; the count survives only for the message and for the
    # fallback below.
    # Foreign-stripped (#62 mechanism-2): the shipped suite's obligations, minus any owned SOLELY by
    # a sibling's generated test — those may have accelerated the run but cannot own the certificate.
    def _regression() -> tuple[bool, list[str]]:
        """This run's suite against the prior one, as obligation SETS (#62) — over whatever
        `final_result` currently is, so the same comparison serves the retry below."""
        final_killed_ids, final_line_ids, final_arc_ids, final_contract_ids = _self_owned_obligation_ids(
            final_result, _foreign_names
        )
        lost = regressed_obligations(baseline_killed_ids, final_killed_ids) if baseline_killed_ids else []
        # Every obligation CLASS compared apart, by stable id (#62). The killed set alone misses a value
        # pin downgraded to a crash-only kill (the mutant stays killed), a lost proof line, and a lost
        # branch edge — each of which is a real regression the theory invariant `old ⊆ new` forbids.
        lost_lines = regressed_obligations(baseline_line_ids, final_line_ids)
        lost_arcs = regressed_obligations(baseline_arc_ids, final_arc_ids)
        lost_contracts = regressed_obligations(baseline_contract_ids, final_contract_ids)
        # Named by class so the message says WHAT stopped being pinned; a `contract:` loss keeps the
        # mutant in the killed set, which is exactly why it is invisible to the kill comparison alone.
        named = (
            [f"kill:{m}" for m in lost]
            + [f"contract:{m}" for m in lost_contracts]
            + list(lost_lines)
            + list(lost_arcs)
        )
        worse = bool(prior_suite_source) and (
            bool(named)
            # No per-mutant records to compare — an engine that does not supply them has not said
            # the suite is equivalent, only that it cannot say. Falling back to the prior count rule
            # preserves the previous behaviour rather than silently dropping the guard entirely.
            or (
                not baseline_killed_ids
                and baseline_killed is not None
                and final_result.total_killed < baseline_killed
            )
        )
        return worse, named

    def _named(lost: list[str]) -> str:
        return ", ".join(lost[:3]) + (f" (+{len(lost) - 3} more)" if len(lost) > 3 else "")

    regressed, named_lost = _regression()
    # (#93) The retry is possible only when a pre-trim superset exists AND somewhere to write it; the
    # decision is asked with that fact, so RETRY_UNMINIMIZED is never returned for a run that cannot retry.
    recovery = regression_recovery(regressed, pre_minimal is not None and bool(write_dir), False)
    if recovery == RETRY_UNMINIMIZED and pre_minimal is not None:
        # The TRIMMED suite pins less than the prior one — but this run also found witnesses, and
        # restoring the prior file would throw them away with the bad trim. Measured 2026-09-06 on
        # `typed_synthesis._extract`: the witness pass wrote 4 distinguishing tests, minimization
        # dropped 3 as redundant, the guard saw `contract:LOGICAL_42de79ad` lost, kept the prior
        # suite — and the run ended "5 killable, a witness exists for each", identically, three
        # runs in a row: a loop with no exit. The superset built before trimming contains every
        # test the prior pinned AND the new witnesses; minimality is the price, never the proof.
        say(
            f"minimization would stop pinning {len(named_lost)} obligation(s) the suite on disk pins: "
            f"{_named(named_lost)} — retrying the un-minimized suite"
        )
        accumulated = pre_minimal
        target = write_dir if os.path.isabs(write_dir) else os.path.join(root, write_dir)
        source = _render_suite(list(accumulated.values()))
        written_path = _write(source, target, func_key, root) or None
        final_result = profile(
            file,
            function,
            project_root,
            budget_ms=_budget_ms(),
            extra_test_dirs=extra_test_dirs,
            progress=progress,
            include_shaped=include_shaped,
            two_sign=two_sign,
            isolated=isolated,
            full_matrix=True,
        )
        if final_result.budget_exhausted and not budget_cut:
            budget_cut, cut_phase = True, "regression-retry"
        regressed, named_lost = _regression()
        # (#93) Asked AGAIN after the retry, retried=True: ship versus restore is the decision's
        # code, not a second reading of `regressed`.
        recovery = regression_recovery(regressed, True, True)
    if recovery == RESTORE_PRIOR:
        if named_lost:
            say(
                f"kept the suite already on disk — this run's would stop pinning "
                f"{len(named_lost)} obligation(s) it currently pins: {_named(named_lost)}"
            )
        else:
            say(
                f"kept the suite already on disk — this run's would kill {final_result.total_killed} "
                f"where it kills {baseline_killed}"
            )
        with contextlib.suppress(OSError):
            from .atomic_store import atomic_write_text

            # Atomic (EP-A4): restoring the prior suite must never leave neither suite on disk.
            atomic_write_text(prior_suite_path, prior_suite_source)
            from Wesker.ci import refresh_live_suite

            refresh_live_suite(root, prior_suite_path)
        written_path = prior_suite_path
        final_result = profile(
            file,
            function,
            project_root,
            budget_ms=_budget_ms(),
            extra_test_dirs=extra_test_dirs,
            progress=progress,
            include_shaped=include_shaped,
            two_sign=two_sign,
            isolated=isolated,
            full_matrix=True,
        )
        if final_result.budget_exhausted and not budget_cut:
            budget_cut, cut_phase = True, "regression-check"

    # Remember what this run pinned, AFTER minimization, so the next run seeds from the suite
    # that actually shipped rather than the pre-minimal set. Saved even when empty: an empty
    # set is the true memory of "everything generated was redundant against your own tests",
    # and resurrecting those next run is the overwrite this store exists to stop.
    #
    # NOT after a restore: `accumulated` then describes the file we just threw away, and the
    # properties of the one we kept are exactly what this run could not recover.
    if recovery == SHIP:
        pins.save(root, func_key, fn_digest, list(accumulated.values()))

    final = final_result.value_survived
    at_ceiling = final == 0
    # Make the written suite actually runnable in the consumer and state how —
    # Wesker ran the tests by direct call; a real user runs `pytest`.
    wiring = wire_pytest(root, written_path) if written_path else None
    # Classify whatever converge could not kill: killable (a witness = a suggested
    # test), equivalent (retained), or uncertain — so "remaining" is never opaque.
    survivor_report: SurvivorReport | None = None
    # Not over a failing floor (#114): a survivor classified against a suite that does not pass is not
    # evidence about the function, and its residual would offer `flag` beside a contradicted intent test.
    if final > 0 and not floor_failing_tests:
        say(f"{final} survivor(s) remain — classifying (killable / equivalent / needs-input)…")
        try:
            # The SAME receiver axis as the witness pass above (#25): this is the classification whose
            # report becomes the verdict, and it ran WITHOUT `_rf` — so a method target converged with
            # an explicit --receiver-factory still ended "needs-receiver: <Owner>() could not be
            # constructed", every survivor unclassified, while the emitted test happily called the
            # factory (measured 2026-09-06 on purity._SideEffectVisitor.visit_Call: 47/47 unclassified).
            survivor_report = classify_survivors(
                file,
                function,
                project_root,
                profile_result=final_result,
                call_site_inputs=supplied_inputs,
                extra_test_dirs=extra_test_dirs,
                deadline_s=_budget_s(),
                receiver_factory=_rf,
                include_shaped=include_shaped,
                two_sign=two_sign,
                authored=authored,
            )
        except MonitoringUnavailable:
            # Observation refusals invalidate this run; the CLI owns their named outcomes.
            raise
        # BLE001: ordinary classification failures remain advisory
        except Exception:  # noqa: BLE001
            survivor_report = None
    # Functionally complete = every KILLABLE mutant killed. Equivalent survivors do
    # not count against it (no test can kill them); an uncertain survivor does, since
    # we can't prove it unkillable. An AUTHORED FENCE also counts against it (Q8): the
    # human declared this survival a must-not, and the suite does not enforce it — an
    # unpinned negative DOF is a gap, never silently COMPLETE. Step budget divergence
    # likewise blocks completeness (#80).
    # slice 4 Task D (D3): `completion_state` is the honest three-valued verdict over this boolean. It is read
    # from the FINAL value of `functionally_complete` below. Its "unknown" (a candidate-equivalent survivor,
    # UNPROVEN) resolves via slice 5's audit. This boolean, `standing` and `action` keep their "modulo
    # candidate-equivalent" meaning; they are not un-collapsed here.
    functionally_complete = final == 0 or (
        survivor_report is not None
        and not survivor_report.killable
        and not survivor_report.unclassified
        and not survivor_report.authored_fence
        and not survivor_report.step_budget_divergent
    )
    # A CUT run measured only PART of the universe (issue #31): its "every killable mutant
    # killed" is a claim about mutants that never ran. The wall makes the measurement
    # non-gateable, so completeness cannot stand on it — forced False here, which is also
    # what blocks decompose from treating a cut converge as a preservation proof and what
    # keeps ``✓ COMPLETE`` off a partial run. Belt: a final measurement that itself came back
    # budget-exhausted counts as cut even if no earlier phase flagged it.
    if final_result.budget_exhausted and not budget_cut:
        budget_cut, cut_phase = True, cut_phase or "finalization"
    # The wall can also be consumed by the classification phase (advisory, bounded per #31)
    # without any profile flagging it — its survivors come back unclassified, which already
    # blocks COMPLETE, but stamp the run CUT so the verdict SAYS the budget ran out rather
    # than reading as an ordinary "incomplete: N unclassified".
    if budget_is_exhausted(_budget_ms()) and not budget_cut:
        budget_cut, cut_phase = True, cut_phase or "classification"
    if budget_cut:
        functionally_complete = False
        say(f"⚠ aggregate deadline exhausted during {cut_phase} — result CUT, non-gateable")
    # A failing floor (#114) withholds completeness exactly as a cut does: every killable mutant killed
    # by a suite whose test of this function fails is no completeness claim, and no reader of this
    # field — decompose's preservation proof, a receipt's baseline — may take it for one. It also keeps
    # the certificate-facing reproducibility check below from running where there is no certificate to
    # establish. A refusal there outranks the floor: measured with passing killers pinning all 4 mutants
    # beside the failing test and the project root reached through a symlink, the check refused and the
    # run ended UNGATEABLE ("mutants could not be BUILT", exit 3) under its own FAILING NOW row.
    if floor_failing_tests:
        functionally_complete = False
    # Second completeness axis + minimality, from Wesker's baseline line-coverage
    # pass on the final suite: which executable lines remain uncovered, the smallest
    # test set that preserves both kills and line coverage, and the tests redundant
    # for BOTH (deletion proposals — never auto-removed).
    # THE PROOF AXIS READS ADMISSIBLE COVERAGE (#59). "A trace observed this line" and "this
    # line is pinned under the certificate regime" are different facts, and completeness was
    # judged from the first. A test that FAILS on the unmutated program is already barred from
    # kill attribution — it cannot distinguish a mutant from correct code — and its coverage
    # still closed the line ledger, so `✓ COMPLETE` could rest on evidence from a test that
    # proves nothing. Wesker #17 exposes the filtered view; this consumes it.
    #
    # The fallback is NAMED, not silent. `admissible_line_coverage` does not exist on older
    # Wesker, and quietly reverting to the observed union would reproduce exactly the defect
    # while reporting the same verdict — the unnamed-capability assumption Detective #60 exists
    # to forbid. `line_basis` travels with the result so a certificate states which evidence it
    # actually rested on rather than implying the stronger one.
    # ONE normalization of the engine's validity for this whole result (#60), built here so the
    # fields below and every surface downstream read the same answer instead of each re-deriving
    # a narrower one from raw attributes.
    # `load_failed` is Detective's own fact, discovered by classification, not Wesker's — the
    # profile succeeds (mutants come from the AST, which needs no import) and only the live load
    # fails. Passing it here is what stops a target that never imported from producing a clean
    # `certificate_standing`: without it, all three standing guards pass and routing asks the
    # operator to author inputs for a module that cannot load (conorheins `str2bool`, 0/27, exit 0).
    # `routing_failed` likewise (#91): the PROFILE's own routing failure rides on `final_result` and
    # the normalizer reads it there; the capture HARVEST's is classification's fact, supplied here —
    # a harvest that could not route ran no test, so its survivors were never offered a real input.
    _validity = normalize_validity(
        final_result,
        load_failed=survivor_report.load_failed if survivor_report is not None else False,
        routing_failed=bool(survivor_report.routing_error) if survivor_report is not None else False,
    )
    _verify_result: ProfilingResult | None = None
    # A certificate-facing check observes the SAME function/test basis in isolated
    # mutation workers. A replay, missing identity, invalid pass or disagreement refuses.
    # Classification above consumes final_result itself, never a separately measured set.
    if _validity.admits_certificate and should_verify_reproducibility(
        _validity.execution_mode, functionally_complete
    ):
        say("verifying reproducibility — fresh isolated observation of the function's proof basis…")
        try:
            _verify_result = profile(
                file,
                function,
                project_root,
                budget_ms=_budget_ms(),
                extra_test_dirs=extra_test_dirs,
                include_shaped=include_shaped,
                two_sign=two_sign,
                use_cache=False,
                isolated=True,
                full_matrix=True,
            )
        except MonitoringUnavailable:
            # Preserve the cause instead of collapsing it into generic verification failure.
            raise
        # BLE001: an ordinary failed required observation is a refusal
        except Exception:  # noqa: BLE001
            _validity = replace(_validity, cut_reasons=(*_validity.cut_reasons, "verification_failed"))
            functionally_complete = False
        else:
            _verify_validity = normalize_validity(_verify_result)
            if budget_is_exhausted(_budget_ms()):
                _verify_validity = replace(
                    _verify_validity,
                    cut_reasons=tuple(dict.fromkeys((*_verify_validity.cut_reasons, "budget_exhausted"))),
                )
            _before_basis = str(getattr(final_result, "measurement_basis", ""))
            _after_basis = str(getattr(_verify_result, "measurement_basis", ""))
            _check = verification_disposition(
                _verify_validity.admits_certificate,
                bool(getattr(_verify_result, "served_from_cache", False)),
                bool(_before_basis and _after_basis),
                _before_basis == _after_basis,
                # W4: this WAS an inline `set(a) == set(b)`, which made
                # `test_the_verdict_is_set_equality_over_the_survivor_ids` — the intent guard for
                # exactly this property — point at a function production never called. Order- or
                # duplicate-sensitivity could have been introduced here and that test stayed green.
                reproducibility_verdict(_survivor_ids(final_result), _survivor_ids(_verify_result))
                == "reproducible",
                _measured_mutant_ids(final_result) == _measured_mutant_ids(_verify_result),
            )
            if _check == "reproducible":
                # The proof, counts and line ledger now all rest on the isolated observation.
                final_result = _verify_result
                _validity = _verify_validity
                # SAY SO. This step announced itself above and then, on success, said nothing —
                # so an operator watched a check start and vanish, and the certificate quietly
                # came to rest on a DIFFERENT measurement than the progress lines had been
                # narrating. A verdict that only speaks when it fails teaches the reader that
                # silence means "not run" rather than "passed", which is the reading that makes
                # the next real failure easy to miss (S8). Progress channel, so no report row
                # moves and no consumer's parse changes.
                say("reproducibility confirmed — the certificate rests on the isolated observation")
            else:
                _reason = "nonreproducible_in_process" if _check == "nonreproducible" else _check
                _validity = replace(
                    _validity,
                    gateable=_validity.gateable and _verify_validity.gateable,
                    cut_reasons=tuple(
                        dict.fromkeys((*_validity.cut_reasons, *_verify_validity.cut_reasons, _reason))
                    ),
                )
                functionally_complete = False
                say(
                    "⚠ the required fresh measurement did not establish the certificate — result non-gateable"
                )
    functionally_complete = functionally_complete and _validity.admits_certificate
    if "budget_exhausted" in _validity.cut_reasons:
        budget_cut, cut_phase = True, cut_phase or "verification"
    # The line ledger rests on the ADMISSIBLE view (baseline-green evidence only), never the raw
    # observed union — the one place that choice is made, shared with audit so the two cannot drift
    # (#59). `line_basis` travels with the result so a certificate names which evidence it rested on.
    proof_coverage, line_basis = admissible_proof_coverage(final_result)
    # The admissible line owners that must join the proof basis (#59) — gated to the ``admissible``
    # basis, so an ``observed`` union's baseline-failing owners are never admitted. Used BOTH to
    # widen this run's verification collection (below) and carried on the result for make_receipt /
    # decompose, which re-derive the kill matrix but cannot re-derive this without the ledger.
    line_owner_ids = admissible_line_owners(list(proof_coverage), line_basis)
    missing = missing_lines(final_result.executable_lines, proof_coverage)
    # Issue #9: the line-unreachability oracle closes a flagged statement's residual on the
    # LINE ledger only — reported as "modulo", never silently as covered. A flag contradicted
    # by observed execution is surfaced as overridden; mutation-completeness never reads it.
    # The same basis the gap was computed from. A flag "contradicted by observed execution"
    # must be contradicted by execution that COUNTS: reading the observed union here would let
    # a baseline-failing test override a human's unreachability judgement (#59).
    covered_lines = {ln for lines in proof_coverage.values() for ln in lines}
    missing, manually_unreachable, contradicted_flags = classify_missing_lines(
        root, func_key, node, missing, covered_lines
    )
    # The branch each uncovered line sits behind — its OWN reach requirement, so the line gap is not
    # left to borrow a mutant's kill input (which targets the == edge, not the branch body).
    missing_guards = tuple((ln, " and ".join(g)) for ln in missing if (g := _line_guards(node, ln)))
    # WHY each missing line is unproven (#139), from the same observations audit reads: a line a
    # failing test runs has a remedy no `--input` supplies.
    missing_standings = _missing_line_standings(final_result, missing)
    # Minimize on the SAME admissible ledger completeness rests on (#59): reporting a test as
    # line-redundant from the raw union while the certificate uses the admissible one is the
    # self-contradiction a warm (replayed) run produced — "delete this test" above a gap that test
    # closes. `proof_coverage` is the admissible line ledger computed just above; on a cold run it
    # equals the raw union, so this is a no-op there.
    # ... and on the FULL per-test kill relation, never the first-killer credit (#145): the cover and the
    # redundant set are functions of which tests kill which mutants, and Wesker's own matrix names only
    # the first killer in run order. Not established (a named standing) is no redundant set and no cover.
    from .audit import kill_relation_of

    _relation = kill_relation_of(final_result, _validity.admits_certificate)
    cover_exactness = ""
    if _relation.standing == "full_matrix":
        # The deletion proposal reads the SAME honest universe as the exact cover below (slice 3 completion):
        # a test whose only kills are statically subsumed mutants is proposed for deletion.
        redundant = redundant_2axis(
            _relation.matrix,
            proof_coverage,
            subsumed_ids=frozenset(getattr(final_result, "static_subsumed", None) or {}),
        )
        # The minimum cover over the HONEST universe (slice 3 Task D, §13): Wesker's statically subsumed
        # mutant ids are not obligations. A missing or empty `static_subsumed` (an older engine) reads as
        # the empty set.
        _exact_cover, cover_exactness = exact_minimal_cover_2axis(
            _relation.matrix,
            proof_coverage,
            frozenset(getattr(final_result, "static_subsumed", None) or {}),
        )
        minimal: set[str] | None = _exact_cover
    else:
        redundant, minimal = set(), None
    # #38: the certificate's verification axis. COMPLETE requires a GREEN run of the exact target
    # proof basis under REAL pytest — the generated file PLUS the hand-written tests that supplied
    # target kills or admissible lines, not merely Wesker's direct-call runner. Run it only
    # when the run is OTHERWISE complete (the sole case it changes the verdict), so an already-
    # incomplete run never pays for a subprocess; a red / uncollectable / unverified basis then
    # blocks ✓ COMPLETE with its typed status. `basis` records generated-only vs target-complete so
    # verifying just our file is never presented as proof of the larger hand-written basis.
    #
    # EXACT ids (#114), never files found by a killer's bare name: the certificate is about ONE
    # function, and a by-file run let an unrelated failing test that merely shared a killer's file
    # withhold it. Not run over a failing floor either — that standing already outranks it.
    stale = _target_changed(full, source_snapshot)
    verification: PytestVerification | None = None
    if functionally_complete and not missing and not budget_cut and not stale and not floor_failing_tests:
        from .decompose_apply import exact_proof_basis
        from .engine import result_killers

        # EVERY test known to kill a mutant (#145), not the one the run order credited: a proof basis
        # that follows the trace cache's warmth is not a function of the suite.
        covering = exact_proof_basis(
            root, result_killers(final_result), line_owner_ids, exclude_file=written_path or ""
        )
        basis_paths = tuple(
            dict.fromkeys(
                ([written_path] if written_path else [])
                + [c if os.path.isabs(c) else os.path.join(root, c) for c in covering]
            )
        )
        if basis_paths:
            # This verification is one phase under the ONE aggregate wall (#31): pass the REMAINING
            # budget so its pytest timeout is clamped to it, never a fresh 120s that overruns the
            # deadline a run finishing mutation with milliseconds left would otherwise blow.
            verification = run_pytest_verification(
                root,
                list(basis_paths),
                basis="target-complete" if covering else "generated-only",
                deadline_s=_budget_s(),
            )
        else:
            # Otherwise-complete but NO proof suite on disk at all — an absent basis is a refusal,
            # not a silent pass (a certificate with nothing to verify is not a certificate).
            verification = PytestVerification("no_tests", None, 0, 0, 0, 0, (), "generated-only")
        if not verification.ok:
            say(f"⚠ proof basis did NOT verify under pytest ({verification.status}) — certificate withheld")
    sig, param_names = _signature(qualname, node)
    # For parameters the source leaves un-annotated, recover a best-effort type from how
    # the function is CALLED across the repo, so the residual's `target:` still names a
    # type to supply. Only walk the repo when there IS an un-annotated param (cost), and
    # only re-render when inference actually recovered something.
    _pos = list(getattr(node.args, "posonlyargs", [])) + list(getattr(node.args, "args", []))
    if any(a.annotation is None for a in _pos if a.arg != "self"):
        from .call_sites import infer_param_types

        inferred = infer_param_types(qualname or function, project_root, list(param_names))
        if inferred:
            sig, param_names = _signature(qualname, node, inferred=inferred)
    # #67 detector: does this target have the nested / worklist-driven shape whose distinguishing
    # inputs the witness search does not synthesize? Advisory only — the CLI uses it to caution
    # against a false `flag` on a survivor that may be killable-with-harder-input, never a gate.
    structural_difficulty = structural_input_difficulty(**structural_shape(node))
    # The universe, from the measured policy and count unit (D#134): the estimate is taken under the same
    # categories and the codomain the final profile observed, and a comprehensive run's own census is
    # the exact figure. Never the one-sign estimate computed before profiling.
    universe_size, universe_basis = universe_standing(
        # A cut run did not measure everything it generated, so its census is not the universe either.
        fast or bool(budget_cut),
        estimate_universe_size(node, _cats, getattr(final_result, "observed_return_types", None) or None),
        final_result.total_mutants,
        len(final_result.unscored_records or ()),
    )
    # The argument-order budget's disclosure, read off the FINAL profile's census (policy 7).
    _swap_withheld, _swap_generated, _swap_seen = _swap_census_counts(final_result)
    # Rebuild the FunctionBasis with the REAL classified count (review — converge governs its own
    # basis, not profile()'s settled=0 advisory object). The settled survivors are every member of the
    # value-survivor population classification closed without a gap: the crash class, the candidate-
    # equivalents, the proven equivalences and the manually flagged (B-classes), each from the report's
    # named partition, never the `.equivalent` union. So the basis's mutant-axis open set = killable +
    # unclassified + fence + divergent — the SAME set `functionally_complete` gates on. `action` then
    # unifies that with the LINE axis, so `action == "complete"` ⟺ gateable ∧ `functionally_complete`
    # ∧ `line_complete`: it is STRICTER than `functionally_complete` alone (mutant-only), never weaker —
    # an all-killed run with an open line is `gap` here. Reuses `_validity` — the ONE normalized validity
    # computed above — so the basis's action and the certificate rest on the same answer. 0 settled when
    # classification did not run.
    _settled = (
        len(survivor_report.crash_class)
        + len(survivor_report.candidate_equivalent)
        + len(survivor_report.proven_equivalent)
        + len(survivor_report.manual_equivalent)
        if survivor_report is not None
        else 0
    )
    _basis = function_basis(
        final_result,
        _validity,
        project_root,
        node,
        settled_survivors=_settled,
        kill_matrix=_relation.matrix,
        kill_attribution=_relation.standing,
    )
    # slice 4 Task D: the three-valued verdict, read from the FINAL `functionally_complete` above.
    # Every refusal forced into that boolean (a cut, a failing floor, a verification or reproducibility
    # refusal, a non-gateable measurement) is already in it. Only the candidate-equivalent member of the
    # partition is read beside it.
    _candidate_equivalent = bool(survivor_report is not None and survivor_report.candidate_equivalent)
    _completion = completion_state(functionally_complete, _candidate_equivalent)
    return ConvergeResult(
        function=func_key,
        # A cut run has not "converged" anything either — it stopped short, so the
        # ceiling/floor reasoning that ``_converged`` encodes never got to run.
        converged=_converged(at_ceiling, hit_max) and not budget_cut,
        at_ceiling=at_ceiling,
        initial_survivors=initial or 0,
        final_survivors=final,
        iterations=tuple(iterations),
        written_path=written_path,
        total_mutants=final_result.total_mutants,
        killed=final_result.total_killed,
        value_killed=final_result.value_killed,
        remaining=_remaining_summary(final_result.value_survivor_records),
        wiring=wiring,
        survivor_report=survivor_report,
        write_refused_survivors=_named_write_refused(survivor_report, final_result),
        blocked_causes=tuple(survivor_report.blocked_causes) if survivor_report is not None else (),
        functionally_complete=functionally_complete,
        completion_state=_completion,
        line_complete=not missing,
        missing_lines=tuple(missing),
        missing_line_standings=missing_standings,
        not_consulted_dynamic=tuple(getattr(final_result, "not_consulted_dynamic", ()) or ()),
        unobserved_reach=tuple(sorted(_unobserved_reach(final_result).items())),
        line_basis=line_basis,
        line_owner_ids=line_owner_ids,
        manually_unreachable=len(manually_unreachable),
        contradicted_line_flags=tuple(f"{f.source} (line {f.line})" for f in contradicted_flags),
        missing_line_guards=missing_guards,
        redundant_tests=tuple(sorted(redundant)),
        redundant_origins=origins_of_tests(os.path.abspath(project_root), sorted(redundant)),
        minimal_test_count=None if minimal is None else len(minimal),
        cover_standing=_relation.standing,
        cover_exactness=cover_exactness,
        universe_size=universe_size,
        universe_basis=universe_basis,
        fast=fast,
        initial_total_mutants=initial_total_mutants,
        initial_scored_mutants=initial_scored_mutants,
        final_total_mutants=final_result.total_mutants,
        final_scored_mutants=final_result.total_mutants,
        initial_killed=initial_killed_mutants,
        initial_mutation_survivors=initial_mut_survivors,
        final_mutation_survivors=final_result.total_survived,
        initial_value_killed=initial_val_killed,
        initial_value_survivors=initial,
        final_value_survivors=final,
        scored_mutants=final_result.total_mutants,
        coverage_guarantee=greedy_coverage_guarantee(node, _cats, max_per_cat, len(iterations)),
        signature=sig,
        param_names=param_names,
        structural_difficulty=structural_difficulty,
        deferred_shaped=max(
            getattr(final_result, "test_routing", {}).get("deferred_shaped", 0),
            getattr(survivor_report, "deferred_shaped", 0) if survivor_report is not None else 0,
        ),
        # The applicability bound's disclosure (`engine.widen_admission`): the widen's count rides on
        # the final profile's routing census, the harvest's on the survivor report; same partition,
        # so the larger is the whole boundary.
        not_consulted=max(
            getattr(final_result, "test_routing", {}).get("not_consulted", 0),
            survivor_report.not_consulted if survivor_report is not None else 0,
        ),
        function_basis=_basis,
        unresolved_mutants=unresolved_mutant_records(final_result.unscored_records or ()),
        original_also_fails=_validity.original_also_fails,
        shared_arguments=_validity.shared_arguments,
        memory_standing=_validity.memory_standing,
        memory_limit_mb=worker_mem_limit_mb(),
        synthesized_only=synthesized_only,
        policy_id=wesker_policy_id(two_sign=two_sign),
        # Consumed from the engine's census, never re-derived — and DECIDED once here, so every
        # renderer reads the same conclusion instead of rebuilding a narrower one from the count.
        swap_withheld=_swap_withheld,
        swap_budget=swap_budget_disclosure(_swap_withheld, _swap_generated, _swap_seen),
        stale_target=stale,
        # Consumed from the profile, never re-derived (#60). `getattr` with a True default is the
        # release-skew guard the issue names: an older Wesker without the field must not be read
        # as ungateable, which would refuse every certificate rather than none.
        # `_validity` is the SINGLE normalization of the engine's answer (#60). These three used
        # to be three independent `getattr` reconstructions at this one site — the shape the
        # issue exists to remove, since a second derivation is where two answers drift.
        # `_validity.gateable` is provably identical to the old `getattr(..., True)`: the
        # normalizer defaults gateable to True precisely when the engine does not report it.
        # The FULL normalized object (#60) — the decision (`complete`) reads `admits_certificate`
        # off it, so an engine-reported `gateable=True` carrying a cut/containment/identity reason
        # can no longer stand COMPLETE. The three flattened fields below remain its projection for
        # rendering (`--json`, the banner), never the gate.
        validity=_validity,
        measurement_gateable=_validity.gateable,
        coverage_depth=str(getattr(final_result, "coverage_depth", "") or ""),
        engine_ownership=getattr(final_result, "engine_ownership", "unresolved"),
        collection_conflicts=tuple(final_result.collection_conflicts or ()),
        cut_reasons=_validity.cut_reasons,
        # The evidence for `routing_failed`, from every measurement `_validity` rests on (#91).
        routing_error=_routing_evidence(final_result, _verify_result, survivor_report),
        environment_coupled=tuple(environment_coupled),
        environment_gated=environment_reads(node),
        budget_exhausted=budget_cut,
        cut_phase=cut_phase,
        verification=verification,
        floor_failing_tests=floor_failing_tests,
        needs_receiver=_receiver_refusal,
        receiver_identity=_receiver_identity,
        capability_identity=capability_identity(clock, env),
        function_digest=fn_digest,
        # stdout_bytes is stamped by the ``converge`` containment shell, which owns the sink.
    )
