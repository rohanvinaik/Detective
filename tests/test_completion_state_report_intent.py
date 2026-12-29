"""Slice 4 Tasks D2-D5: the three-valued verdict is REPORT-ONLY, and the banner reports its unknown.

THE WARRANT. Slice 4 spec, Tasks D2-D5 as refined by the coordinator on 2026-12-29 (Uroboros
``docs/slices/04-unknown-preserved.md``). ``ConvergeResult.completion_state`` carries the three-valued
verdict, default "". The gate reads ``standing``, ``complete`` and the basis action, and none of them
changes, so a candidate-equivalent-only run is still admittable-modulo. The banner
(``cli._completeness_verdict``) reads ``completion_state`` and prints the unknown headline for "unknown",
after the Incomplete check, so the "line-complete" wording it prints holds.

These cases are written from that intent. The unknown headline's text is the spec's own example.
"""

from dataclasses import asdict

from Detective.cli import _completeness_verdict
from Detective.converge import ConvergeResult
from Detective.engine import basis_action, has_open_obligations
from Detective.equivalence import MutantVerdict, SurvivorReport


def _candidate_only_result(state: str = "", line_complete: bool = True) -> ConvergeResult:
    """A converge whose one value survivor is candidate-equivalent: no input found, equivalence unproven."""
    verdict = MutantVerdict(
        mutant_id="m1",
        category="OUTPUT",
        diff_summary="return x -> return x + 0",
        killable=False,
        witness=None,
        searched=1,
    )
    return ConvergeResult(
        function="pkg/mod.py::f",
        converged=True,
        at_ceiling=True,
        initial_survivors=1,
        final_survivors=1,
        iterations=(),
        written_path=None,
        survivor_report=SurvivorReport(verdicts=(verdict,), unclassified=()),
        functionally_complete=True,
        line_complete=line_complete,
        completion_state=state,
    )


def test_completion_state_is_declared_empty_by_default_and_emitted_by_asdict() -> None:
    base = {
        "function": "m.py::f",
        "converged": True,
        "at_ceiling": True,
        "initial_survivors": 0,
        "final_survivors": 0,
        "iterations": (),
        "written_path": None,
    }
    assert ConvergeResult(**base).completion_state == ""
    assert asdict(ConvergeResult(**base))["completion_state"] == ""
    assert asdict(ConvergeResult(**base, completion_state="unknown"))["completion_state"] == "unknown"


def test_the_computed_verdict_changes_nothing_the_gate_reads() -> None:
    # Report-only (Task D3): the same candidate-only run stands the same way with or without the verdict.
    plain = _candidate_only_result()
    reported = _candidate_only_result(state="unknown")
    assert (reported.complete, reported.standing, reported.functionally_complete) == (
        plain.complete,
        plain.standing,
        plain.functionally_complete,
    )


def test_a_candidate_equivalent_only_run_stays_admittable_modulo() -> None:
    result = _candidate_only_result(state="unknown")
    assert result.completion_state == "unknown"
    assert result.functionally_complete is True
    assert result.standing == "complete"
    assert result.complete is True
    assert result.admits_certificate is True
    open_obligations = has_open_obligations(value_survivors=1, settled_survivors=1, uncovered_lines=0)
    assert open_obligations is False
    assert basis_action(admits_certificate=True, has_open_obligations=open_obligations) == "complete"


def test_the_banner_prints_the_unknown_headline_for_an_unknown_run() -> None:
    verdict = _completeness_verdict(_candidate_only_result(state="unknown"))
    assert verdict.startswith(
        "◦ 1 candidate-equivalent survivor(s) unproven (no distinguishing input found); "
        "every killable mutant killed and line-complete"
    )
    assert "no distinguishing input found" in verdict
    assert not verdict.startswith("✓")


def test_the_unknown_headline_waits_for_the_incomplete_check() -> None:
    # Not line-complete means not complete: the run diverts to the gap text before any unknown headline.
    assert _completeness_verdict(_candidate_only_result(state="unknown", line_complete=False)) == "Incomplete"


def test_a_complete_run_keeps_the_check_headline() -> None:
    result = ConvergeResult(
        function="m.py::f",
        converged=True,
        at_ceiling=True,
        initial_survivors=0,
        final_survivors=0,
        iterations=(),
        written_path=None,
        functionally_complete=True,
        line_complete=True,
        completion_state="complete",
    )
    assert _completeness_verdict(result).startswith("✓ COMPLETE")


def test_a_run_that_is_not_functionally_complete_keeps_its_gap_text() -> None:
    result = ConvergeResult(
        function="m.py::f",
        converged=True,
        at_ceiling=True,
        initial_survivors=1,
        final_survivors=1,
        iterations=(),
        written_path=None,
        functionally_complete=False,
        completion_state="incomplete",
    )
    assert _completeness_verdict(result) == "Incomplete"


def test_the_full_report_headline_leaves_crash_only_to_the_clauses() -> None:
    # Ruling (iii): the verdict surface adds no modulo suffix. The residual clauses already state the
    # crash-only gap, so it is stated once, there.
    candidate = MutantVerdict(
        mutant_id="m1",
        category="OUTPUT",
        diff_summary="return x -> return x + 0",
        killable=False,
        witness=None,
        searched=1,
    )
    crash = MutantVerdict(
        mutant_id="m2",
        category="VALUE",
        diff_summary="return x -> return x + 1",
        killable=False,
        witness=None,
        searched=1,
        crash_only=True,
    )
    result = ConvergeResult(
        function="pkg/mod.py::f",
        converged=True,
        at_ceiling=True,
        initial_survivors=2,
        final_survivors=2,
        iterations=(),
        written_path=None,
        survivor_report=SurvivorReport(verdicts=(candidate, crash), unclassified=()),
        functionally_complete=True,
        line_complete=True,
        completion_state="unknown",
    )
    verdict = _completeness_verdict(result)
    assert verdict.startswith(
        "◦ 1 candidate-equivalent survivor(s) unproven (no distinguishing input found); "
        "every killable mutant killed and line-complete — "
    )
    assert "· modulo" not in verdict
    assert verdict.count("crash-only value gap") == 1


def test_the_full_report_headline_counts_history_dependent_inside_the_unknown() -> None:
    # Ruling (c): a history-dependent survivor is a candidate-equivalent, so it is counted inside the
    # unknown. Its distinct remedy stays in the residual clauses, as a sub-kind.
    history = MutantVerdict(
        mutant_id="m3",
        category="OUTPUT",
        diff_summary="return x -> return x + 2",
        killable=False,
        witness=None,
        searched=1,
        history="needs_second_call",
    )
    result = ConvergeResult(
        function="pkg/mod.py::f",
        converged=True,
        at_ceiling=True,
        initial_survivors=1,
        final_survivors=1,
        iterations=(),
        written_path=None,
        survivor_report=SurvivorReport(verdicts=(history,), unclassified=()),
        functionally_complete=True,
        line_complete=True,
        completion_state="unknown",
    )
    assert _completeness_verdict(result).startswith(
        "◦ 1 candidate-equivalent survivor(s) unproven (no distinguishing input found); "
        "every killable mutant killed and line-complete — 1 history-dependent"
    )
