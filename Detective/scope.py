"""Behavioral-scope reshaping of a Wesker profiling result.

Reads a mutant set *backwards*: not "what tests are missing" but "what
behavioral distinctions does this function make". Each killed mutant is a
distinction the tests pin; each survivor is an unspecified degree of freedom;
each equivalent mutant is behaviorally-null freedom. The load-bearing signal is
kill *quality* — killed by a value-assertion vs. killed only by a crash: an
all-crash kill pins that the code RUNS, not WHAT it returns.

Clean-room port of LintGate's reshaper, consuming Wesker's real ``ProfilingResult``
(and ``SamplingResult``) rather than an ad-hoc dict, and reading the engine's own
per-category ``killed_by_assertion``/``killed_by_crash`` aggregates directly.

References:
    §9, D3, G7, X1, X4  docs/TEST_BASIS.md
    D2                  docs/OPEN_ITEMS.md
    R3                  docs/CORRECTNESS_REPAIRS_2026-09-08.md
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from Wesker.engine import CategoryResult, ProfilingResult

if TYPE_CHECKING:
    from .engine import FunctionBasis
    from .parsimony import ParsimonySignals

_CRASH_DOMINATED = (
    "crash-dominated: every mutant dies by raising, not by a value assertion — the tests pin "
    "that the code RUNS, not WHAT it returns; the return-value behavior may be under-specified"
)
_CRASH_HEAVY = (
    "crash-heavy: most kills are exceptions rather than value assertions; verify return-value coverage"
)

# A survivor's category count of >= this many pushes a function into regime B
# (entangled — multiple interleaved responsibilities).
_ENTANGLED_CATEGORY_THRESHOLD = 2

# Crash kills outnumbering assertion kills by more than this factor is "crash-heavy".
_CRASH_HEAVY_FACTOR = 3

# Cap on the survivor descriptions surfaced in the map.
_MAX_UNSPECIFIED = 20


@dataclass(frozen=True)
class CategoryScope:
    """One mutation category's behavioral degrees of freedom.

    Each tally counts ONE kill reason, from `kill_tallies` (B-classes): ``by_value_assertion`` the
    assertion kills, ``by_crash_only`` the crash kills. The category's exception kills (a declared raise,
    a value kill too) are ``distinctions_pinned`` minus its assertion kills. ``inert`` is Wesker's
    probe-equivalent count: a CANDIDATE, not a proof (KNOWABILITY §10) — the field name is the reference
    implementation's, kept for the oracle conformance."""

    category: str
    distinctions_pinned: int
    unspecified: int
    inert: int
    by_value_assertion: int
    by_crash_only: int


@dataclass(frozen=True)
class KillQuality:
    """The value-kill vs. crash-kill split across all kills (B-classes: each tally named by the ONE kill
    reason it counts, from `kill_tallies`).

    ``by_value_assertion`` counts ASSERTION kills only; ``by_crash`` counts CRASH kills only (a run kill:
    the mutant executed differently, NEGATIVE_SPECIFICATION Def. 1.4). An EXCEPTION kill — a declared
    raise, which pins the error path's value as precisely as an assertion — is in neither: it is
    `ScopeMap.kill_tallies`' ``exception``. The value kills are assertion + exception (Wesker's
    ``value_killed``); ``warning`` is decided over those, not over assertion kills alone."""

    by_value_assertion: int
    by_crash: int
    warning: str | None


@dataclass(frozen=True)
class Specification:
    """Scalar summary of the function's behavioral specification."""

    behavioral_variants: int
    distinctions_pinned: int
    unspecified_dof: int
    inert_freedom: int
    sigma_proxy_teaching_set: int


@dataclass(frozen=True)
class ScopeMap:
    """A function's behavioral scope, read backwards out of its mutant set."""

    function: str
    regime: str
    surviving_categories: list[str]
    specification: Specification
    kill_quality: KillQuality
    behavioral_dof: list[CategoryScope]
    load_bearing_tests: list[str] = field(default_factory=list)
    unspecified_behaviors: list[str] = field(default_factory=list)
    # Every kill reason's count (`kill_tallies`, B-classes): ``assertion`` and ``exception`` are the
    # VALUE kills (their sum is ``specification.distinctions_pinned`` on a consistent result), ``crash``
    # the run kills. The one field that counts the exception kills the `kill_quality` split leaves out.
    kill_tallies: dict[str, int] = field(default_factory=dict)
    # Test callables discovered for this function. 0 means the 0% kill rate is because
    # there is NOTHING to kill with — a "write a test" signal, not weak tests. -1 = the
    # profiler did not report it (backward-compatible).
    tests_discovered: int = -1
    # Function-local routing census from Wesker #15. Empty means the profiler did not route. When
    # present, the three route buckets PARTITION every discovered test — candidate + unknown +
    # impossible = the full discovered set — while ``tests_discovered`` counts only the pool actually
    # PROFILED, which is that set MINUS ``impossible`` (a proof-grade non-reacher leaves the pool
    # before profiling, #D3; ``tests_discovered = len(test_functions)`` at Wesker/engine.py). So the
    # identity is ``candidate + unknown == tests_discovered``, and ``impossible`` is the count that
    # LEFT the pool — NOT a third addend to it (the old docstring's false invariant, G7). Since X1
    # made a replayed cache negative non-excluding, ``impossible`` is 0 on a normal run, but the
    # arithmetic holds either way. ``observed`` names how many routes came from an exact prior
    # positive trace rather than a static positive prior.
    test_routing: dict[str, int] = field(default_factory=dict)
    # Structural decomposition seams: the count of clean single-exit, small-interface
    # extraction candidates the deterministic clustering finds (independent of tests). It is
    # the STRUCTURAL half of the "is this two things?" question; regime B is the BEHAVIORAL
    # (mutation) half. When BOTH fire, two independent methods agree — a high-value target.
    decompose_seams: int = 0
    # Tests whose TRACED baseline pass hit the engine's `trace_budget_s` and was CUT (Wesker
    # >=0.5.0). Their line coverage is under-counted, so a line gap this run reports MAY be an
    # artifact of the budget rather than a real hole — and the two are indistinguishable from the
    # numbers alone. Surfaced so the reader can tell; a completeness verdict that quietly rests on
    # a truncated measurement is the one failure this tool cannot afford.
    trace_truncated: list[str] = field(default_factory=list)
    # Whether this verdict was REPLAYED from the on-disk cache rather than measured by this run.
    # Only meaningful next to `trace_truncated`, and it is what makes that field reportable: a cut
    # is a fact about the run that traced the suite, and a cache hit traces nothing. Replaying
    # "152 tests were CUT" in the present tense describes a measurement this call never made, taken
    # under a machine load that is gone — the budgets are WALL-CLOCK, so what got cut depends on
    # what else was running at the time. The reader cannot act on that the way they can act on a
    # fresh cut, so the two must not render identically.
    served_from_cache: bool = False
    # The SICP parsimony advisory read (Detective-native, never a proof) — attached by
    # ``engine.diagnose`` AFTER the seam count is set, so its structural lenses see the final scope.
    # None on any path that did not compute it (older callers, or a best-effort read that failed).
    parsimony: ParsimonySignals | None = None
    # The FunctionBasis this profile earned (#X4/§9): the per-function obligations (L_t, M_t), the
    # undischargeable residue U_t, and the terminal action (complete | gap | unresolved | trace_next).
    # Attached by ``engine.profile`` and carried here so ``diagnose --json`` reports the D-phase's ONE
    # authoritative object, not only the derived counts. ``getattr``-defaulted: an older result/engine
    # simply omits it, and ``None`` must read as "not attached", never as an empty basis.
    function_basis: FunctionBasis | None = None
    # WHY the live original could not be imported, verbatim from the interpreter, or "" when it
    # loaded. Attached by ``engine.diagnose``; see there for why it is probed rather than read off
    # the profiling result.
    #
    # It exists because a renderer cannot consume a field the type does not define — the defect R3
    # found on ``RewriteVerification`` and, before it, on ``SuiteAudit``. Without it `_format_scope`
    # attributed a 0-pin run to ABSENT TESTS ("the counts above reflect ABSENT tests, not weak
    # ones") on a module that never imported, and routed to a `converge` that then exits 3 for the
    # import. A false CAUSE is worse than silence: it sends the reader to write tests for a module
    # no test can run.
    load_failure: str = ""
    # The measurement's own cut reasons, normalised (`validity.normalize_validity`). Empty means
    # nothing was cut, which is what lets a verdict be STORED: `engine.profile` gates the cache
    # insert on `proof_cache_admits`, and `admits_certificate` is absorbing.
    #
    # Carried for the same reason `load_failure` is: a consumer cannot report a fact the type does
    # not define. The D2 cache guard skips when a read was not served from the cache and names TWO
    # possible causes — "nothing was stored" or "the regime was unobservable" — because it had no
    # way to tell them apart. A skip that cannot say which of two things happened is a dot in the
    # log, and S10b's whole finding was that such a dot hid the guard not running at all.
    cut_reasons: tuple[str, ...] = ()
    # `engine.engine_ownership`'s code for the target: "engine_owned" means the target is part of the
    # engine doing the measuring and the profile was measured isolated for that reason. "unresolved" is
    # the absence of a decision (an older result), never "ordinary".
    engine_ownership: str = "unresolved"


# The kill reasons Wesker records (`engine._KILL_REASONS`): a value kill by assertion or by a declared
# raise, and a run kill by crash. Every tally below is one of them, by name.
KILL_REASONS: tuple[str, ...] = ("assertion", "exception", "crash")


def kill_tallies(killed_by: list[str]) -> dict[str, int]:
    """How many kills each reason accounts for (B-classes, pure — pinned): ``{reason: count}`` over
    `KILL_REASONS`, every reason present (a zero is a count, not an absence).

    The ONE derivation every scope tally reads, so each names exactly what it counts. The tallies
    counted ``assertion`` and ``crash`` by two separate filters and an ``exception`` kill — a declared
    raise, which Wesker counts as a VALUE kill — nowhere, so "value-pinned" undercounted every
    error-path pin and a function pinned only by `pytest.raises` read crash-dominated. A reason Wesker
    does not record (an older or a newer one) is counted under none, never folded into a known one."""
    return {reason: sum(1 for k in killed_by if k == reason) for reason in KILL_REASONS}


def _kill_quality_warning(by_value: int, by_crash: int, total_killed: int) -> str | None:
    if not total_killed:
        return None
    if by_value == 0 and by_crash:
        return _CRASH_DOMINATED
    if by_crash > by_value * _CRASH_HEAVY_FACTOR:
        return _CRASH_HEAVY
    return None


def _cut_reasons(result: ProfilingResult) -> tuple[str, ...]:
    """The measurement's normalised cut reasons — never raises.

    Wrapped because a scope map is a REPORT: it must not acquire a new way to fail in order to carry
    a diagnostic field. An older engine, or a result shape the normaliser does not model, costs the
    field and nothing else — which is the same contract every `getattr`-defaulted field above keeps.
    """
    try:
        from .validity import normalize_validity

        return tuple(normalize_validity(result).cut_reasons)
    # BLE001: a diagnostic field must never be what breaks the report carrying it
    except Exception:  # noqa: BLE001
        return ()


def scope_from_profiling(result: ProfilingResult) -> ScopeMap:
    """Reshape a Wesker profiling result into a behavioral-scope map."""
    killed = result.killed_records
    # Specification-relevant survivors: true survivors PLUS crash/timeout kills (the
    # value-unspecified DOF). A crash-dominated function is under-specified, not pinned.
    survivors = result.value_survivor_records
    total_killed = result.total_killed
    universe = result.universe_size or result.total_mutants or total_killed

    # One derivation (B-classes): every tally on this map is `kill_tallies` over the kill records.
    tallies = kill_tallies([str(k.get("killed_by") or "") for k in killed])
    by_assertion, by_crash = tallies["assertion"], tallies["crash"]

    behavioral_dof = [_category_scope(cr, killed) for cr in result.per_category]
    surviving_categories = [c.category for c in behavioral_dof if c.unspecified > 0]
    regime = "B" if len(surviving_categories) >= _ENTANGLED_CATEGORY_THRESHOLD else "A"

    tests: set[str] = set()
    for k in killed:
        t = k.get("test")
        if isinstance(t, str):
            tests.add(t)
    load_bearing = sorted(tests)

    return ScopeMap(
        function=result.function_key,
        regime=regime,
        surviving_categories=surviving_categories,
        specification=Specification(
            behavioral_variants=universe,
            distinctions_pinned=result.value_killed,
            unspecified_dof=result.value_survived,
            inert_freedom=result.total_equivalent,
            sigma_proxy_teaching_set=len(load_bearing),
        ),
        kill_quality=KillQuality(
            by_value_assertion=by_assertion,
            by_crash=by_crash,
            # Over the VALUE kills (assertion + declared raise), never assertion kills alone.
            warning=_kill_quality_warning(by_assertion + tallies["exception"], by_crash, total_killed),
        ),
        kill_tallies=tallies,
        behavioral_dof=behavioral_dof,
        load_bearing_tests=load_bearing,
        unspecified_behaviors=[_survivor_desc(s) for s in survivors[:_MAX_UNSPECIFIED]],
        tests_discovered=getattr(result, "tests_discovered", -1),
        test_routing=dict(getattr(result, "test_routing", {}) or {}),
        # Read DIRECTLY (#95): every engine at or above the dependency floor (Wesker 1.2.2) declares
        # the field, so a rename fails here, at the read, instead of reading as "nothing was cut".
        trace_truncated=list(result.trace_truncated),
        # Tagged by `verdict_cache.get` on a hit; absent (False) on a fresh measurement. Same
        # getattr contract as above, and for the same reason: unset must read as "this run
        # measured it", which is the claim the renderer can safely make in the present tense.
        served_from_cache=bool(getattr(result, "served_from_cache", False)),
        # The FunctionBasis engine.profile attached to the result (#X4). getattr-defaulted like the
        # fields above: an older engine that does not attach one leaves it None (not an empty basis).
        function_basis=getattr(result, "function_basis", None),
        # The ONE normalisation, consumed rather than a second reading of the same result fields.
        # `load_failed` is deliberately NOT passed: it is not a Wesker fact and this path never ran
        # `classify_survivors` (see `engine.diagnose`), so claiming it here would fabricate a reason
        # from a question nobody asked. Every other cut reason IS derivable from the result.
        cut_reasons=_cut_reasons(result),
        engine_ownership=getattr(result, "engine_ownership", "unresolved"),
    )


def _category_scope(cr: CategoryResult, killed: list[dict]) -> CategoryScope:
    cat = cr.category.value
    cat_killed = [k for k in killed if k.get("category") == cat]
    tallies = kill_tallies([str(k.get("killed_by") or "") for k in cat_killed])
    return CategoryScope(
        category=cat,
        # Specification counts only value-assertion kills; a crash/timeout kill leaves
        # the return value unspecified, so it counts as unspecified DOF, not pinned.
        distinctions_pinned=cr.value_killed,
        unspecified=cr.value_survived,
        inert=cr.equivalent,
        by_value_assertion=tallies["assertion"],
        by_crash_only=tallies["crash"],
    )


def _survivor_desc(record: dict) -> str:
    return record.get("mutant") or record.get("mutant_id") or ""
