"""Intent: KNOWABILITY §10's three classes are recorded separately everywhere (B-classes, task 1.3).

THE THEORY. KNOWABILITY §10: "the honest operational result records observed kills, proven equivalences,
and unresolved candidate-equivalents separately. A certificate modulo those candidates is conditional on
their equivalence." NEGATIVE_SPECIFICATION Def. 1.4: a crash is a RUN kill; it pins only that the mutant
executed differently, and banks nothing toward value-completeness.

THE DEFECTS (ledger entries 18, 39, 42, 54, 67, 108, 157, 173; grounding 0.14 and 0.16):

- the audit partition filed the crash class (an observed difference) and the identical mutants (a
  proof) INSIDE `candidate_equivalent` (`crash_only_equivalent` was a sub-count), so one audit page
  printed three different "unproven" counts, and FINAL read "modulo 1 identical to the original";
- a crash-only residual closed on `flag_equivalents` — an equivalence claim about mutants an execution
  distinguishes — and its ids were serialized as `flaggable_ids`;
- `equivalent_flag_admission` ADMITTED any fact it did not recognise, and a mutant classification never
  reached (`verdict=None`) admitted;
- a human flag rendered as "oracle — PROVEN"; the crash class rendered as "value-equivalent" and
  "crash-only-equiv", diagnose's as "run-only", and Wesker's probe candidates as "inert — no test could
  ever tell the difference";
- the empty denominator had five spellings (100.0, `nothing_measured`, "n/a", 1.0, `none_scored`);
- `has_open_obligations` subtracted Detective's equivalent set from Wesker's `total_survived`: two
  populations (crash kills are in one and not the other);
- PRESERVED and `decompose --apply` ignored the crash class, and the certificate carried no modulo set;
- the audit classification fallback labelled every survivor `killable` with no search behind it (0.16);
- `residual_disposition`'s `genuine_equivalent` named a candidate as if proven (now `candidate_equivalent`).

THE RULING (the founder, 2026-11-14): `total = value_killed + killable + crash_class + candidate_equivalent
+ proven_equivalent + manual + fence + unclassified` (the search's `diverged` term stays its own until
B-diverged); the crash class's terminal is `done_crash_class`; `none_scored` is the empty denominator's one
spelling; identical mutants are proven, never a modulo condition.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from Detective import audit as audit_mod
from Detective.audit import SuiteAudit, audit_partition_sums, audit_suite
from Detective.certificates import load_certificate, record_certificate
from Detective.certify import PytestVerification
from Detective.cli import (
    _FLAG_REFUSAL_CAUSE,
    _FLAG_REFUSAL_REMEDY,
    _audit_action,
    _audit_decision,
    _blocked_action,
    _completeness_verdict,
    _decision_payload,
    _final_banner_status,
    _format_audit,
    _format_scope,
    _format_survivor_report,
    _score,
    audit_headline_verdict,
    audit_next_action,
    audit_page_ending,
    audit_step,
    equivalent_flag_admission,
    equivalents_route,
    residual_ids_key,
)
from Detective.converge import ConvergeResult, zero_survivor_standing
from Detective.decompose_apply import preservation_admissible
from Detective.engine import function_basis, has_open_obligations
from Detective.equivalence import MutantVerdict, SurvivorReport, residual_disposition
from Detective.exits import EXIT_TABLE, exit_code
from Detective.minimize import needed_candidates, redundant_2axis
from Detective.rewrite import residual_abstentions, rewrite_verdict
from Detective.scope import kill_tallies, scope_from_profiling
from Detective.validity import MeasurementValidity, denominator_standing


def _v(mutant_id: str, **kw) -> MutantVerdict:
    base = dict(category="VALUE", diff_summary=f"d-{mutant_id}", killable=False, witness=None, searched=3)
    return MutantVerdict(mutant_id=mutant_id, **{**base, **kw})


# One survivor of every class: a candidate, a stale-return candidate, a crash-class mutant (a current test
# crashes under it), an identical (proven) one, and a step-budget divergent one.
CANDIDATE = _v("VALUE_cand")
HISTORY = _v("OUTPUT_hist", history="needs_second_call")
CRASH = _v("BOUNDARY_crash", crash_only=True, suite_detected=True, detecting_test="tests/test_m.py::t")
IDENTICAL = _v("SWAP_same", identical=True, searched=0)
DIVERGED = _v("LOOP_div", diverged=True)
REPORT = SurvivorReport(
    verdicts=(CANDIDATE, HISTORY, CRASH, IDENTICAL, DIVERGED), unclassified=(), boundary_probe="run"
)


# ── the classes are three populations, never one nested in another ─────────────────────────────────────


def test_a_crash_only_mutant_is_never_a_candidate_equivalent():
    assert CRASH not in REPORT.candidate_equivalent
    assert REPORT.crash_class == (CRASH,)
    assert CRASH.label == "crash class" and "equivalent" not in CRASH.label


def test_an_identical_mutant_is_proven_never_a_candidate():
    assert IDENTICAL not in REPORT.candidate_equivalent
    assert REPORT.proven_equivalent == (IDENTICAL,) == REPORT.identical_to_original


def test_the_classes_are_disjoint_and_the_candidates_are_the_unresolved_ones():
    classes = [
        set(REPORT.candidate_equivalent),
        set(REPORT.crash_class),
        set(REPORT.proven_equivalent),
        set(REPORT.step_budget_divergent),
    ]
    assert REPORT.candidate_equivalent == (CANDIDATE, HISTORY)
    assert REPORT.plain_candidate_equivalent == (CANDIDATE,) and REPORT.history_dependent == (HISTORY,)
    for i, a in enumerate(classes):
        for b in classes[i + 1 :]:
            assert not (a & b)


def test_the_partition_has_a_term_for_each_class():
    """The ruled partition, perturbed term by term (hand-written truth table; the function sits on
    `audit_suite`'s path, whose covering set is the audit suite)."""
    terms = dict(
        total=12,
        value_killed=3,
        killable=1,
        candidate_equivalent=2,
        manual=1,
        fence=1,
        unclassified=1,
        diverged=1,
        crash_class=1,
        proven_equivalent=1,
    )
    assert audit_partition_sums(**terms) is True
    for name in terms:
        if name == "total":
            continue
        assert audit_partition_sums(**{**terms, name: terms[name] + 1}) is False, name
    # A caller that files the crash class inside the candidates double-counts it: the sum refuses.
    assert audit_partition_sums(**{**terms, "candidate_equivalent": 3}) is False


def test_residual_disposition_names_a_candidate_a_candidate():
    assert residual_disposition(False, False, "flat") == "candidate_equivalent"
    assert residual_disposition(False, True, "flat") == "value_residual"


# ── the audit page: one derivation of every count ──────────────────────────────────────────────────────


def _audit(**fields) -> SuiteAudit:
    base = {
        "function": "m.py::f",
        "test_count": 2,
        "kill_pct": 75.0,
        "mutant_complete": True,
        "line_complete": True,
        "line_basis": "admissible",
        "redundant_tests": (),
        "failing_tests": (),
        "errored_tests": (),
        "killable_gaps": (),
        "missing_lines": (),
        "candidate_equivalent": 0,
        "unclassified": 0,
        "value_killed": 6,
        "total_mutants": 10,
        "minimal_test_count": 1,
        "boundary_probe": "run",
        "takes_arguments": True,
        "gap_evidence": "searched",
    }
    base.update(fields)
    return SuiteAudit(**base)


CRASH_ONLY_AUDIT = _audit(
    crash_class=2,
    crash_only_ids=("BOUNDARY_a", "BOUNDARY_b"),
    crash_detected_by=(("BOUNDARY_a", "tests/t.py::t"), ("BOUNDARY_b", "tests/t.py::t")),
)


def test_a_crash_only_residual_closes_on_done_crash_class_and_never_offers_flag():
    decision = _audit_decision(CRASH_ONLY_AUDIT)
    assert decision.code == "done_crash_class" and decision.kind == "done"
    page = "\n".join(_audit_action(CRASH_ONLY_AUDIT, decision=decision))
    assert page.startswith("DONE:") and "detective flag" not in page
    assert "crash class" in page.lower() and "BOUNDARY_a" in page
    assert "equivalent" not in page.split("· Crash class", 1)[1].split("\n")[0]


def test_crash_class_ids_are_never_serialized_as_flaggable():
    payload = _decision_payload(_audit_decision(CRASH_ONLY_AUDIT))
    residual = payload["residual"]
    assert "flaggable_ids" not in residual and residual["crash_class_ids"] == ["BOUNDARY_a", "BOUNDARY_b"]
    assert residual_ids_key("crash_only") == residual_ids_key("crash_only_unreached") == "crash_class_ids"
    assert residual_ids_key("probed") == "flaggable_ids"
    assert residual_ids_key("step_budget_divergent") == "divergent_ids"


@pytest.mark.parametrize(
    ("flaggable", "candidate", "crash", "proven", "history", "route"),
    [
        (0, 0, 0, 0, 0, "none"),
        (0, 0, 2, 0, 0, "crash_class"),  # the crash class alone: never "flag", never "unflaggable"
        (0, 0, 2, 1, 0, "crash_class"),  # an open value question outranks a proof that owes nothing
        (0, 0, 0, 1, 0, "identical_only"),
        (1, 1, 2, 1, 0, "flag"),  # a candidate remains: the crash class is named beside it
        (0, 1, 0, 0, 1, "history_only"),
        (0, 2, 0, 0, 1, "unflaggable"),
        (0, 1, 1, 0, 0, "unflaggable"),
    ],
)
def test_the_route_reads_the_three_classes(flaggable, candidate, crash, proven, history, route):
    assert equivalents_route(flaggable, candidate, crash, proven, history) == route


def _ladder(**kw) -> str:
    base = dict(
        block="",
        has_failing_tests=False,
        killable_gaps=0,
        missing_lines=0,
        redundant_tests=0,
        removing=False,
        candidate_equivalent=0,
        has_equivalent_ids=False,
        unclassified=0,
    )
    return audit_next_action(**{**base, **kw})


def test_the_ladder_gives_the_crash_class_its_own_terminal():
    assert _ladder(equivalents="crash_class") == "done_crash_class"
    assert _ladder(equivalents="crash_class", killable_gaps=1) == "close_the_gap"
    assert _ladder(equivalents="identical_only") == "done_identical"
    assert _ladder(equivalents="flag", candidate_equivalent=1, has_equivalent_ids=True) == "flag_equivalents"
    assert audit_step("done_crash_class", False) == ("done", "")
    assert audit_step("done_crash_class", True) == ("run", "")
    # A DONE ending over a non-zero gate exit is replaced by the gate's block, as every DONE ending is.
    assert audit_page_ending("done_crash_class", 1) == "gate"


def test_one_audit_page_prints_one_count_per_class():
    """Measured: the headline said "modulo N unproven" with N = candidates − crash, the body N = candidates
    − crash − history − identical, and the closing block the union. Each class is now one field."""
    a = _audit(
        candidate_equivalent=2,
        candidate_equivalent_ids=("VALUE_c", "OUTPUT_h"),
        history_dependent_ids=("OUTPUT_h",),
        crash_class=1,
        crash_only_ids=("BOUNDARY_x",),
        crash_detected_by=(("BOUNDARY_x", "tests/t.py::t"),),
        proven_equivalent=1,
        identical_ids=("SWAP_i",),
    )
    page = _format_audit(a)
    assert "complete, modulo 2 unproven-equivalent and 1 crash-only value gap" in page, page
    assert "· unproven-equiv     1 survivor(s)" in page and "· history-dep        1" in page, page
    assert "· identical          1" in page and "· crash class        1" in page, page
    assert "· What remains       2 survivor(s)" in page, page
    assert "crash-only-equiv" not in page and "identical to the original" not in page.split("\n")[1]


@pytest.mark.parametrize(
    ("complete", "candidate", "crash", "total", "shape"),
    [
        (False, 3, 3, 10, "incomplete"),
        (True, 0, 0, 0, "none_scored"),
        (True, 3, 0, 10, "complete_modulo_unproven"),
        (True, 0, 3, 10, "complete_modulo_crash_only"),
        (True, 3, 3, 10, "complete_modulo_both"),
        (True, 0, 0, 10, "complete"),
    ],
)
def test_the_headline_reads_separate_populations(complete, candidate, crash, total, shape):
    assert audit_headline_verdict(complete, candidate, crash, total) == shape


def test_an_identical_mutant_is_never_a_modulo_condition():
    proven_only = _audit(proven_equivalent=1, identical_ids=("SWAP_i",))
    assert audit_headline_verdict(proven_only.complete, 0, 0, 10) == "complete"
    page = _format_audit(proven_only)
    assert "modulo" not in page.split("\n")[1], page
    assert _audit_decision(proven_only).code == "done_identical"
    # The certificate's modulo set holds candidates and the crash class, never a proof.
    result = ConvergeResult(
        function="m.py::f",
        converged=True,
        at_ceiling=True,
        initial_survivors=0,
        final_survivors=0,
        iterations=(),
        written_path=None,
        survivor_report=REPORT,
    )
    assert result.certificate_modulo == {
        "candidate_equivalent": ["VALUE_cand", "OUTPUT_hist"],
        "crash_class": ["BOUNDARY_crash"],
    }
    assert "SWAP_same" not in str(result.certificate_modulo)
    # verify-rewrite: a proof never abstains.
    assert residual_abstentions([], [], []) == []


def _complete(rep) -> ConvergeResult:
    return ConvergeResult(
        function="m.py::f",
        converged=True,
        at_ceiling=True,
        initial_survivors=0,
        final_survivors=0,
        iterations=(),
        written_path=None,
        functionally_complete=True,
        survivor_report=rep,
        verification=PytestVerification("passed", 0, 1, 1, 0, 0, (), "target-complete"),
    )


def test_final_never_puts_an_identical_mutant_under_modulo():
    status = _final_banner_status(_complete(SurvivorReport(verdicts=(IDENTICAL,), unclassified=())))
    assert status.startswith("FINAL m.py::f: ✓ COMPLETE (operator universe · 1 identical"), status
    assert "modulo" not in status, status


def test_the_certificate_records_its_modulo_set(tmp_path):
    record_certificate(
        str(tmp_path),
        "m.py::f",
        "d1",
        "complete",
        "",
        modulo={"candidate_equivalent": ["A"], "crash_class": ["B"]},
    )
    assert load_certificate(str(tmp_path), "m.py::f")["modulo"] == {
        "candidate_equivalent": ["A"],
        "crash_class": ["B"],
    }
    record_certificate(str(tmp_path), "m.py::g", "d2", "complete", "")
    assert "modulo" not in load_certificate(str(tmp_path), "m.py::g"), "absent is unrecorded, never empty"
    assert _complete(None).certificate_modulo == {"candidate_equivalent": [], "crash_class": []}, (
        "no value survivor: known empty"
    )
    unread = ConvergeResult(
        function="m.py::f",
        converged=False,
        at_ceiling=True,
        initial_survivors=2,
        final_survivors=2,
        iterations=(),
        written_path=None,
    )
    assert unread.certificate_modulo is None, "survivors no classification read: unrecorded, never empty"


# ── nothing downstream treats the crash class as value-pinned ──────────────────────────────────────────


def test_preserved_refuses_over_a_crash_class_mutant_naming_it():
    abstentions = residual_abstentions([], [], ["BOUNDARY_crash"])
    assert abstentions == ["crash-class:BOUNDARY_crash"]
    assert rewrite_verdict(True, True, True, 0, 0, len(abstentions)) == "ABSTAIN"
    assert rewrite_verdict(True, True, True, 0, 0, 0) == "PRESERVED"
    assert residual_abstentions(["u"], ["c"], ["x"]) == [
        "unclassified:u",
        "candidate-equivalent:c",
        "crash-class:x",
    ]


def test_decompose_apply_refuses_over_a_crash_class_mutant_naming_it():
    assert preservation_admissible(True, False, 0, crash_class=1) is False
    assert preservation_admissible(True, False, 0, crash_class=0) is True
    page = "\n".join(_blocked_action(SurvivorReport(verdicts=(CRASH, IDENTICAL), unclassified=()), "m.py::f"))
    assert "1 crash class: BOUNDARY_crash" in page, page
    assert "SWAP_same" not in page, "a proven equivalence blocks nothing"
    assert "flag" not in page.split("1 crash class", 1)[1], "never `flag` for the crash class"


def test_a_sole_crash_detector_is_never_proposed_for_removal():
    """The cover is over the FULL kill relation, crash kills included: a test that alone crash-detects a
    crash-class mutant discharges an obligation no other test does, so it is in the cover and needed."""
    relation = {"BOUNDARY_crash": ["tests/t.py::only_crasher"], "VALUE_v": ["tests/t.py::a", "tests/t.py::b"]}
    lines = {"tests/t.py::a": [1], "tests/t.py::b": [1], "tests/t.py::only_crasher": [1]}
    assert "tests/t.py::only_crasher" not in redundant_2axis(relation, lines)
    assert "tests/t.py::only_crasher" in needed_candidates(relation, lines, {"tests/t.py::only_crasher"})


# ── has_open_obligations subtracts within one population ───────────────────────────────────────────────


def test_open_obligations_subtract_within_the_value_survivor_population():
    assert has_open_obligations(value_survivors=2, settled_survivors=2, uncovered_lines=0) is False
    assert has_open_obligations(value_survivors=3, settled_survivors=2, uncovered_lines=0) is True
    assert has_open_obligations(value_survivors=0, settled_survivors=0, uncovered_lines=1) is True
    # A crash-killed mutant is a value survivor: Wesker's `total_survived` (0 here) never counted it, and
    # the classification's crash class (1) settles it. Across populations this read 0 − 1.
    result = SimpleNamespace(
        function_key="m.py::f",
        executable_lines=[1],
        admissible_line_coverage={"t": [1]},
        killed_records=[{"mutant_id": "m_crash", "killed_by": "crash"}],
        survivor_records=[],
        total_survived=0,
        value_survivor_records=[{"mutant_id": "m_crash", "killed_by": "crash"}],
    )
    gateable = MeasurementValidity(gateable=True, cut_reasons=())
    assert function_basis(result, gateable).action == "gap", "unclassified at profile time: open"
    assert function_basis(result, gateable, settled_survivors=1).action == "complete"


# ── flag admits only `none` (or a fence) ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("fact", "fence", "code"),
    [
        ("none", False, "admit"),
        ("none", True, "admit"),
        ("classification_failed", False, "refuse_classification_failed"),
        ("blocked", False, "refuse_blocked"),
        ("diverged", False, "refuse_diverged"),
        ("identical", False, "refuse_identical"),
        ("suite_crash", False, "refuse_suite_crash"),
        ("search_crash", False, "refuse_search_crash"),
        ("value_witness", False, "refuse_value_witness"),
        ("a_fact_from_the_future", False, "refuse_unrecognized"),
        ("", False, "refuse_unrecognized"),
        ("classification_failed", True, "admit"),
    ],
)
def test_flag_admits_only_none_or_a_fence(fact, fence, code):
    assert equivalent_flag_admission(fact, fence) == code


def test_every_flag_refusal_is_named_with_a_remedy_and_a_ruled_exit():
    for fact in ("classification_failed", "blocked", "diverged", "identical", "x", "suite_crash"):
        code = equivalent_flag_admission(fact, False)
        assert _FLAG_REFUSAL_REMEDY[code]
        cause, _reason = _FLAG_REFUSAL_CAUSE[code]
        assert cause in EXIT_TABLE and exit_code([cause]) == 1


def test_flag_refuses_a_classification_failure_end_to_end(monkeypatch, tmp_path, capsys):
    """`verdict=None` from a classification that raised ADMITTED before B-classes: the flag was recorded."""
    import Detective.audit
    import Detective.engine
    from Detective.cli import main

    (tmp_path / "m.py").write_text("def f(x):\n    return x + 1\n")
    record = {"mutant_id": "VALUE_x", "mutant": "VALUE_x: x + 1 -> x + 2", "diff_summary": "x+2"}
    profile = SimpleNamespace(
        function_key="m.py::f", unscored_records=[], value_survivor_records=[record], failing_tests=[]
    )
    monkeypatch.setattr(Detective.audit, "audit_profile", lambda *a, **k: profile)

    def raises(*_a, **_k):
        raise RuntimeError("the search could not start")

    monkeypatch.setattr(Detective.engine, "classify_survivors", raises)
    status = main(["flag", "m.py::f", "VALUE_x", "--project-root", str(tmp_path)])
    err = capsys.readouterr().err
    assert status == 1, err
    assert "cannot flag mutant 'VALUE_x' as equivalent" in err and "classification failed" in err, err
    assert not (tmp_path / ".detective" / "equivalents.json").exists(), "nothing was recorded"


# ── a flag is a recorded, defeasible judgement, never PROVEN ───────────────────────────────────────────


def test_no_page_calls_a_flag_proven():
    flagged = SurvivorReport(verdicts=(), unclassified=(), manual_equivalent=("d",))
    report = "\n".join(_format_survivor_report(flagged))
    assert "PROVEN" not in report and "oracle" not in report and "judgement" in report, report
    verdict = _completeness_verdict(_complete(flagged))
    assert "proven-equivalent" not in verdict and "oracle" not in verdict, verdict
    page = _format_audit(_audit(manual_equivalent=1, value_killed=9))
    assert "PROVEN" not in page and "oracle" not in page and "judgement" in page, page


# ── the crash class is never named "equivalent" or "run-only"; a candidate never "inert" ───────────────


def test_no_surface_names_the_crash_class_equivalent_or_run_only():
    report = "\n".join(_format_survivor_report(SurvivorReport(verdicts=(CRASH,), unclassified=())))
    assert "value-equivalent" not in report and "crash class" in report, report
    page = _format_audit(CRASH_ONLY_AUDIT)
    assert "crash-only-equiv" not in page and "· crash class" in page, page


def _profiling(killed_by: list[str], equivalent: int = 0):
    from Wesker.engine import CategoryResult, MutationCategory, ProfilingResult

    return ProfilingResult(
        function_key="m.py::f",
        per_category=[
            CategoryResult(
                category=MutationCategory("VALUE"),
                total=len(killed_by) + equivalent,
                killed=len(killed_by),
                survived=equivalent,
                equivalent=equivalent,
                killed_by_assertion=killed_by.count("assertion"),
                killed_by_exception=killed_by.count("exception"),
                killed_by_crash=killed_by.count("crash"),
            )
        ],
        killed_records=[
            {"mutant_id": f"m{i}", "category": "VALUE", "killed_by": k, "test": "t"}
            for i, k in enumerate(killed_by)
        ],
        total_killed=len(killed_by),
        total_survived=equivalent,
        total_equivalent=equivalent,
        universe_size=len(killed_by) + equivalent,
        total_mutants=len(killed_by) + equivalent,
    )


def test_diagnose_names_each_tally_by_what_it_counts_from_one_derivation():
    assert kill_tallies(["assertion", "exception", "crash", "crash", "timeout"]) == {
        "assertion": 1,
        "exception": 1,
        "crash": 2,
    }
    scope = scope_from_profiling(_profiling(["assertion", "exception", "crash"], equivalent=2))
    assert scope.kill_tallies == {"assertion": 1, "exception": 1, "crash": 1}
    # The value-pinned row counts a declared raise, as Wesker's `value_killed` does.
    assert (
        scope.kill_tallies["assertion"] + scope.kill_tallies["exception"]
        == scope.specification.distinctions_pinned
    )
    page = _format_scope(scope)
    assert "2 pin the RETURN VALUE (1 by assertion, 1 by a declared raise)" in page, page
    assert "run-only" not in page and "· crash class" in page, page
    assert "no test could ever tell the difference" not in page and "inert" not in page, page
    # Wesker's `total_equivalent` counts PROVEN equivalents only since B-classes (a bytecode-identity
    # warrant; its probe and Form B results are `total_candidate_equivalent`), so the row names a proof.
    assert "· proven-equiv       2 — bytecode-identical to the original (proven equivalent" in page, page


def test_a_raise_only_suite_is_not_crash_dominated():
    """An error path is pinned only by `pytest.raises`: an exception kill is a value kill, so the warning
    reads value kills, never assertion kills alone."""
    assert scope_from_profiling(_profiling(["exception", "crash"])).kill_quality.warning is None


# ── one empty-denominator spelling ─────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("scored", "unscored", "code"),
    [
        (0, 0, "none_scored"),
        (0, 3, "none_scored"),
        (-1, 0, "none_scored"),
        (1, 0, "all_killed"),
        (2, 1, "some_unscored"),
    ],
)
def test_converge_progress_reads_the_one_empty_denominator(scored, unscored, code):
    """Hand-written truth table (house fallback: `converge` on this converge.py function routed 204 tests
    and was CUT by the wall): the empty case is `validity.denominator_standing`'s, never re-decided."""
    assert zero_survivor_standing(scored, unscored) == code


def test_the_empty_denominator_has_one_spelling():
    assert denominator_standing(0) == "none_scored" and denominator_standing(-1) == "none_scored"
    assert denominator_standing(1) == "scored"
    assert zero_survivor_standing(0, 0) == "none_scored"
    assert audit_headline_verdict(True, 0, 0, 0) == "none_scored"
    assert _score(0, 0) == "none_scored" and _score(1, 2) == "50%"
    empty = ConvergeResult(
        function="m.py::f",
        converged=True,
        at_ceiling=True,
        initial_survivors=0,
        final_survivors=0,
        iterations=(),
        written_path=None,
    )
    assert empty.mutation_score is None
    page = _format_audit(_audit(kill_pct=None, value_killed=0, total_mutants=0))
    assert "none_scored" in page.split("\n")[1] and "% killed" not in page and "n/a" not in page, page


# ── the classification fallback names unclassified, never killable ─────────────────────────────────────


def test_a_classification_failure_leaves_every_survivor_unclassified_and_named(monkeypatch, tmp_path):
    from _support import with_full_relation

    records = [
        {"mutant_id": "m_survives", "category": "VALUE"},
        {"mutant_id": "m_crash", "killed_by": "crash"},
    ]
    profile = with_full_relation(
        SimpleNamespace(
            function_key="mod.py::f",
            kill_matrix={},
            executable_lines=[1],
            line_coverage={"t": [1]},
            admissible_line_coverage={"t": [1]},
            total_mutants=2,
            total_killed=1,
            value_killed=0,
            value_survived=2,
            total_equivalent=0,
            value_survivor_records=records,
            killed_records=[records[1]],
            per_category=[],
            universe_size=0,
            failing_tests=[],
            trace_truncated=[],
            served_from_cache=False,
            unscored_records=[],
        )
    )

    def fails(*_a, **_k):
        raise RuntimeError("the witness search could not run")

    monkeypatch.setattr(audit_mod, "profile", lambda *a, **k: profile)
    monkeypatch.setattr(audit_mod, "classify_survivors", fails)
    a = audit_suite("mod.py", "f", str(tmp_path))
    assert a.killable_gaps == () and a.unclassified == 2
    assert (
        a.gap_evidence == "fallback"
        and a.classification_error == "RuntimeError: the witness search could not run"
    )
    assert a.candidate_equivalent == a.crash_class == a.proven_equivalent == 0
    assert not a.mutant_complete
    page = _format_audit(a)
    assert "classification failed: RuntimeError" in page and "real gaps" not in page, page
