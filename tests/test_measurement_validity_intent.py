"""One authoritative answer to "may this measurement support a certificate?" (issue #60).

Detective reconstructed usability from whichever overlapping signal a given call site happened
to read — `budget_exhausted`, survivor counts, line completeness, `is_gateable`, coverage depth,
containment. So an upstream REFUSAL could be weakened at the integration seam: a result with
`is_gateable=False` and `budget_exhausted=False` was, at several boundaries, indistinguishable
from a clean one.

TWO RULES, and every test here is one of them.

GATEABILITY IS ABSORBING. Downstream may diagnose a refusal, never reconstruct it as a pass.

ABSENCE IS NOT FALSEHOOD. An engine that does not publish a field has not said the measurement
is invalid; it has said nothing. Refusing on that basis breaks every user on a released engine;
assuming support is the unnamed-capability assumption #60 forbids. So the decision is explicit,
recorded in `capability_flags`, and conservative toward preserving prior behaviour.
"""

from __future__ import annotations

from Detective.validity import (
    CUT_REASONS,
    MEASUREMENT_VALIDITY_SCHEMA,
    MeasurementValidity,
    measurement_cut_reasons,
    normalize_validity,
)


class _Result:
    """A stand-in Wesker result. Attributes are set only when the engine reports them, so an
    OLDER engine is modelled by ABSENCE rather than by a falsy value — the distinction the
    adapter exists to preserve."""

    def __init__(self, **fields):
        for key, value in fields.items():
            setattr(self, key, value)


# ── the reasons ──


def test_a_clean_measurement_has_no_reasons():
    assert measurement_cut_reasons(True, True, False, "profiled", "contained", False) == ()


def test_every_reason_is_reported_not_just_the_first():
    """A run cut for two reasons must say both. Reporting only the first makes the second
    invisible to whoever fixes the first: they re-run, hit the next refusal, and cannot tell it
    was there all along."""
    reasons = measurement_cut_reasons(True, False, True, "cut", "uncontained", True)
    assert set(reasons) == {
        "budget_exhausted",
        "uncontained_worker",
        "coverage_truncated",
        "ambiguous_module_identity",
    }


def test_an_unexplained_refusal_is_named_rather_than_returned_empty():
    """THE load-bearing state. The engine says not gateable and nothing we understand explains
    it. An empty reason list beside a refusal reads as 'no problems found' — which is precisely
    how a refusal gets talked past, and the shape this whole issue is about."""
    assert measurement_cut_reasons(True, False, False, "profiled", "contained", False) == (
        "engine_refused_unspecified",
    )


def test_a_future_reason_degrades_to_a_named_unknown_not_a_pass():
    """A Wesker that refuses for a cause this version has never heard of must not read as
    clean."""
    reasons = measurement_cut_reasons(True, False, False, "some_future_depth", "contained", False)
    assert reasons == ("engine_refused_unspecified",)


def test_unspecified_is_not_added_when_a_real_reason_is_known():
    """It is the fallback for an unexplained refusal, not noise on every cut."""
    assert measurement_cut_reasons(True, False, True, "profiled", "contained", False) == ("budget_exhausted",)


def test_an_engine_that_does_not_report_gateability_is_not_treated_as_refusing():
    """Absence is not falsehood. An older engine says nothing, and nothing is not a refusal."""
    assert measurement_cut_reasons(False, True, False, "profiled", "contained", False) == ()


def test_reason_order_is_stable_so_every_surface_agrees():
    """CLI, --json, MCP and receipts must render identical reasons; discovery order would make
    two identically-cut runs differ."""
    a = measurement_cut_reasons(True, False, True, "cut", "uncontained", True)
    b = measurement_cut_reasons(True, False, True, "cut", "uncontained", True)
    assert a == b
    assert list(a) == [r for r in CUT_REASONS if r in set(a)]


def test_sampled_and_truncated_are_different_facts():
    """A sampled universe was never enumerated; a cut one was and stopped. Both bar a
    certificate, for different reasons a reader acts on differently."""
    assert measurement_cut_reasons(True, False, False, "sampled", "contained", False) == ("sampled_universe",)
    assert measurement_cut_reasons(True, False, False, "cut", "contained", False) == ("coverage_truncated",)


def test_every_emitted_reason_is_in_the_declared_vocabulary():
    """A reason outside `CUT_REASONS` cannot be rendered consistently across surfaces."""
    for depth in ("profiled", "cut", "sampled", "unreported"):
        for containment in ("contained", "uncontained", "unknown", "unreported"):
            for gateable in (True, False):
                got = measurement_cut_reasons(True, gateable, True, depth, containment, True)
                assert set(got) <= set(CUT_REASONS), got


# ── the absorbing rule ──


def test_any_reason_at_all_refuses_a_certificate():
    assert MeasurementValidity(gateable=True, cut_reasons=()).admits_certificate is True
    assert MeasurementValidity(gateable=True, cut_reasons=("budget_exhausted",)).admits_certificate is False
    assert MeasurementValidity(gateable=False, cut_reasons=()).admits_certificate is False


def test_the_object_is_frozen_so_a_refusal_cannot_be_relaxed():
    """The absorbing rule only means something if nothing downstream can edit the verdict."""
    import dataclasses

    import pytest

    validity = MeasurementValidity(gateable=False, cut_reasons=("uncontained_worker",))
    with pytest.raises(dataclasses.FrozenInstanceError):
        validity.gateable = True  # type: ignore[misc]


# ── the adapter / capability matrix ──


def test_a_current_engine_normalizes_to_a_clean_validity():
    # A truly CLEAN (no-flags) validity is an ISOLATED run: it reports every field AND its
    # mutant-universe count is exact. An in_process run reports everything too but carries the
    # honest `approximate:mutant_universe` flag (its own test below), so "clean" means isolated.
    validity = normalize_validity(
        _Result(
            is_gateable=True,
            budget_exhausted=False,
            coverage_depth="profiled",
            collection_conflicts=(),
            all_contained=True,
            execution_mode="isolated",
            collection_errors=(),
            shared_arguments=(),
            # B-faults (#95): the three the adapter now reads three-valued, reported as none.
            shape_hazards=(),
            unscored_records=[],
            failing_tests=[],
        )
    )
    assert validity.admits_certificate is True
    assert validity.capability_flags == ()
    assert validity.schema_version == MEASUREMENT_VALIDITY_SCHEMA


def test_an_engine_refusal_survives_normalization_with_its_reason():
    validity = normalize_validity(
        _Result(
            is_gateable=False,
            budget_exhausted=False,
            coverage_depth="cut",
            collection_conflicts=(),
            all_contained=False,
        )
    )
    assert validity.admits_certificate is False
    assert set(validity.cut_reasons) == {"uncontained_worker", "coverage_truncated"}


def test_the_regression_requirement_verbatim():
    """`is_gateable=False`, `budget_exhausted=False` cannot produce a usable measurement — the
    exact combination the old proxy admitted."""
    validity = normalize_validity(_Result(is_gateable=False, budget_exhausted=False))
    assert validity.admits_certificate is False
    assert validity.cut_reasons  # and it says why, rather than refusing mutely


def test_an_older_engine_names_every_field_it_could_not_supply():
    """The compatibility decision is EXPLICIT: absent capabilities are recorded, so a certificate
    can state which parts of its validity were observed and which were merely not contradicted."""
    validity = normalize_validity(_Result(budget_exhausted=False))
    assert validity.engine_reports_gateable is False
    assert set(validity.capability_flags) == {
        "absent:is_gateable",
        "absent:coverage_depth",
        "absent:collection_conflicts",
        "absent:all_contained",
        "absent:collection_errors",
        "absent:execution_mode",
        # an engine that reports no `shared_arguments` is a NAMED state, never "nothing was shared"
        "absent:shared_arguments",
        # B-faults (#95): nor is one that reports no hazards, no unscored records or no failing tests
        "absent:shape_hazards",
        "absent:unscored_records",
        "absent:failing_tests",
        # execution_mode absent -> defaults to in_process -> the count is an in-process estimate
        "approximate:mutant_universe",
    }


def test_an_older_engine_is_not_refused_merely_for_being_older():
    """Refusing on absence would break every user on a released engine."""
    validity = normalize_validity(_Result(budget_exhausted=False))
    assert validity.admits_certificate is True


def test_an_older_engine_that_blew_its_budget_is_still_refused():
    """Conservative compatibility is not blanket trust: the signals an old engine DOES report
    are still consumed."""
    validity = normalize_validity(_Result(budget_exhausted=True))
    assert validity.admits_certificate is False
    assert "budget_exhausted" in validity.cut_reasons


def test_an_ambiguous_collection_identity_refuses_even_when_counts_are_clean():
    """#58's shadowed-collection condition: the counts may be perfectly measured and still be
    about the wrong copy of the code."""
    validity = normalize_validity(
        _Result(
            is_gateable=False,
            budget_exhausted=False,
            coverage_depth="profiled",
            collection_conflicts=("pkg.mod",),
            all_contained=True,
        )
    )
    assert validity.admits_certificate is False
    assert "ambiguous_module_identity" in validity.cut_reasons


# ── execution mode: how the measurement ran, described honestly, never assumed ──


def test_a_reported_isolated_run_is_recorded_as_isolated_not_the_default():
    """The #7 defect: ``MeasurementValidity.execution_mode`` defaults to ``"in_process"`` and the
    adapter never read it — so an ISOLATED measurement was silently described as in-process, a false
    claim about how it ran. A reported mode must reach the validity object. Fails before the fix
    (the default stood)."""
    validity = normalize_validity(_Result(is_gateable=True, execution_mode="isolated"))
    assert validity.execution_mode == "isolated"
    assert "absent:execution_mode" not in validity.capability_flags


def test_a_reported_in_process_run_is_a_positive_observation_not_the_default():
    """Reported ``"in_process"`` and UNREPORTED both surface as the string ``"in_process"``; only
    ``capability_flags`` tells them apart, which is the whole point of the absent-sentinel. A
    reported mode is observed, so it is NOT flagged absent."""
    validity = normalize_validity(_Result(is_gateable=True, execution_mode="in_process"))
    assert validity.execution_mode == "in_process"
    assert "absent:execution_mode" not in validity.capability_flags


def test_an_engine_that_omits_execution_mode_keeps_the_default_and_is_flagged():
    """Absence is not falsehood: an engine that does not publish ``execution_mode`` keeps the
    conservative ``"in_process"`` default AND is named in ``capability_flags``, so a certificate can
    state the mode was not observed rather than fabricated as in-process."""
    validity = normalize_validity(_Result(is_gateable=True))
    assert validity.execution_mode == "in_process"
    assert "absent:execution_mode" in validity.capability_flags


# ── the count is an in-process ESTIMATE; the PROOF the certificate rests on is exact (A2) ──


def test_an_in_process_run_flags_the_count_approximate_but_still_admits_the_certificate():
    """In-process mutant evaluation shares module state across mutants, so the mutant-universe COUNT
    is not reproducible run-to-run (found dogfooding python-slugify: 133 vs 140 at a fixed seed). The
    validity object says so — `approximate:mutant_universe` — but it is NOT a cut reason: the value-
    kill proof the certificate rests on is exact, so the certificate is still admitted. The label is
    about the NUMBER, never the specification."""
    validity = normalize_validity(
        _Result(
            is_gateable=True,
            budget_exhausted=False,
            coverage_depth="profiled",
            collection_conflicts=(),
            all_contained=True,
            execution_mode="in_process",
        )
    )
    assert "approximate:mutant_universe" in validity.capability_flags
    assert "approximate:mutant_universe" not in validity.cut_reasons
    assert validity.admits_certificate is True  # the proof is gateable; only the count is an estimate


def test_an_isolated_run_count_is_exact_and_not_flagged_approximate():
    """The isolated worker (#19) gives each mutant a fresh process — no cross-mutant state leakage —
    so its count IS exact and carries no approximate flag."""
    validity = normalize_validity(
        _Result(
            is_gateable=True,
            budget_exhausted=False,
            coverage_depth="profiled",
            collection_conflicts=(),
            all_contained=True,
            execution_mode="isolated",
        )
    )
    assert "approximate:mutant_universe" not in validity.capability_flags
    assert validity.admits_certificate is True


# ── explicit containment unknown and shape hazard refusals (B04/B05/Spec 1, 2, 5) ──


def test_all_contained_none_is_unknown_and_refuses_certificate():
    """Spec 2: an explicitly present None is unknown containment, not uncontained or unreported.
    It must not silently become an admissible certificate."""
    from Detective.validity import _containment_status

    assert _containment_status(None) == "unknown"
    validity = normalize_validity(
        _Result(
            is_gateable=True,
            budget_exhausted=False,
            coverage_depth="profiled",
            collection_conflicts=(),
            all_contained=None,
            execution_mode="isolated",
        )
    )
    assert validity.containment_status == "unknown"
    assert "containment_unknown" in validity.cut_reasons
    assert validity.admits_certificate is False


def test_shape_hazard_signal_refusal_survives_normalization():
    """Spec 1: fast_mode='refuse_signal' names the signal hazard, not an uncontained failure."""
    validity = normalize_validity(
        _Result(
            is_gateable=False,
            budget_exhausted=False,
            coverage_depth="profiled",
            collection_conflicts=(),
            all_contained=True,
            execution_mode="in_process",
            fast_mode="refuse_signal",
            shape_hazards=(
                {
                    "hazard": "signal_main_thread",
                    "test_id": "tests/test_foo.py::test_sig",
                    "execution_mode": "in_process",
                    "provenance": "detected",
                },
            ),
        )
    )
    assert "refuse_signal" in validity.cut_reasons
    assert "engine_refused_unspecified" not in validity.cut_reasons
    assert validity.admits_certificate is False
    assert len(validity.shape_hazards) == 1
    assert validity.shape_hazards[0]["hazard"] == "signal_main_thread"
    assert validity.shape_hazards[0]["provenance"] == "detected"


def test_shape_hazard_other_modes_survive_normalization():
    """Spec 5: cover every supported hazard, keeping engine_refused_unspecified for unexplained cases."""
    for mode in ("refuse_subprocess", "refuse_thread", "refuse_collector", "refuse_fixture"):
        validity = normalize_validity(
            _Result(
                is_gateable=False,
                budget_exhausted=False,
                coverage_depth="profiled",
                collection_conflicts=(),
                all_contained=True,
                execution_mode="in_process",
                fast_mode=mode,
            )
        )
        assert mode in validity.cut_reasons
        assert "engine_refused_unspecified" not in validity.cut_reasons
        assert validity.admits_certificate is False


def test_multiple_simultaneous_blockers_preserved():
    """Spec 5: preserve simultaneous blockers across the gate."""
    validity = normalize_validity(
        _Result(
            is_gateable=False,
            budget_exhausted=True,
            coverage_depth="cut",
            collection_conflicts=(),
            all_contained=False,
            execution_mode="in_process",
            fast_mode="refuse_signal",
        )
    )
    assert set(validity.cut_reasons) == {
        "budget_exhausted",
        "uncontained_worker",
        "coverage_truncated",
        "refuse_signal",
    }
    assert "engine_refused_unspecified" not in validity.cut_reasons


def test_multiple_simultaneous_shape_hazards_preserved():
    """Finding 2: simultaneous shape hazards both become named blockers."""
    validity = normalize_validity(
        _Result(
            is_gateable=False,
            budget_exhausted=False,
            coverage_depth="profiled",
            collection_conflicts=(),
            all_contained=True,
            execution_mode="in_process",
            fast_mode="refuse_signal",
            shape_hazards=(
                {
                    "hazard": "signal_main_thread",
                    "test_id": "tests/test_foo.py::test_sig",
                    "execution_mode": "in_process",
                    "provenance": "detected",
                },
                {
                    "hazard": "starts_background_thread",
                    "test_id": "tests/test_foo.py::test_thread",
                    "execution_mode": "in_process",
                    "provenance": "declared_override",
                },
            ),
        )
    )
    assert "refuse_signal" in validity.cut_reasons
    assert "refuse_thread" in validity.cut_reasons
    assert len(validity.shape_hazards) == 2


def test_banner_warranted_floor_vs_diagnostic_counts():
    """Finding 4: unknown refusals and shape hazards do not claim counts are a floor."""
    from Detective.cli import _final_banner_status

    class DummyResult:
        def __init__(self, cut_reasons):
            self.function = "mod.py::fn"
            self.cut_reasons = cut_reasons
            self.admits_certificate = False
            self.measurement_gateable = False
            self.stale_target = False
            self.routing_error = ""
            self.not_consulted_dynamic = ()
            self.missing_line_standings = ()
            self.unresolved_mutants = ()
            self.not_consulted = 0
            self.environment_gated = ()
            self.collection_conflicts = ()
            self.floor_failing_tests = ()
            self.budget_exhausted = False

    # Clean partiality has warranted floor
    clean_partial = DummyResult(("budget_exhausted",))
    assert "counts are a floor, not a verdict" in _final_banner_status(clean_partial)

    # Shape hazard refusal has diagnostic counts, no certified bound
    hazard = DummyResult(("refuse_signal",))
    assert "diagnostic counts; no certified bound or verdict established" in _final_banner_status(hazard)
    assert "counts are a floor" not in _final_banner_status(hazard)

    # Unknown engine refusal has diagnostic counts
    unknown = DummyResult(("engine_refused_unspecified",))
    assert "diagnostic counts; no certified bound or verdict established" in _final_banner_status(unknown)


def test_isolate_action_identifies_affected_tests():
    """Finding 2: route isolate discloses affected test IDs in human diagnostics."""
    from Detective.cli import _converge_action

    class DummyResult:
        def __init__(self):
            self.function = "mod.py::fn"
            self.cut_reasons = ("refuse_signal", "refuse_thread")
            self.admits_certificate = False
            self.measurement_gateable = False
            self.stale_target = False
            self.routing_error = ""
            self.unresolved_mutants = ()
            self.not_consulted = 0
            self.environment_gated = ()
            self.collection_conflicts = ()
            self.floor_failing_tests = ()
            self.budget_exhausted = False
            self.missing_line_standings = ()
            self.engine_ownership = "ordinary"
            self.not_consulted_dynamic = ()
            self.functionally_complete = False
            self.line_complete = True
            self.missing_lines = ()
            # The hazards ride on the measurement's validity, as on a real ConvergeResult (B-faults, #95):
            # this double used to carry `shape_hazards` on the result itself, a field ConvergeResult never
            # declared, so the page read it here and never on a real run.
            self.validity = MeasurementValidity(
                gateable=False,
                cut_reasons=self.cut_reasons,
                shape_hazards=(
                    {"hazard": "signal_main_thread", "test_id": "test_m.py::test_sig"},
                    {"hazard": "starts_background_thread", "test_id": "test_m.py::test_bg"},
                ),
            )

    res = DummyResult()
    action = _converge_action(res, None)
    rendered = "\n".join(action)
    assert "signal_main_thread: test_m.py::test_sig" in rendered
    assert "starts_background_thread: test_m.py::test_bg" in rendered
