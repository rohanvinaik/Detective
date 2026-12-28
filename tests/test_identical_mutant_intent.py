"""Intent: a survivor whose mutant changed nothing is equivalent BY IDENTITY, named so, and never offered
to `flag` (Detective #142, item 2).

THE DEFECT, measured 2026-10-26 on `candidate_equivalent_caveat`: the SWAP operator transposed two
identical `False` arguments, so the mutant was the original. The report printed `→ mutant SWAP_...: `
with nothing after it, the DONE block offered `flag` for it, and the headline read
"modulo 1 unproven-equivalent". A reader was asked to prove equivalent a mutant that changed nothing.
Wesker should not generate it (Wesker #53, a later wave); Detective is right either way.

THE RULING: `mutant_identity` reads the two syntax trees. An identical mutant is never searched, never
killable, never a candidate for `flag`, and is counted under its own state in every surface. Since B-classes
it is a PROVEN equivalence (KNOWABILITY §10): never among the candidates, never a "modulo" condition.

TWO PURPOSES, kept apart once Wesker #53 landed (B-classes, Wesker half: an identical mutant is never
GENERATED, policy 9 → 10):

(a) End to end on the field fixture, the defect's acceptance — a reader is never asked to flag a mutant that
    changed nothing — is now met at generation: the SWAP of two identical `False` arguments is not built, so
    no identical mutant appears anywhere, nothing is offered to `flag`, and no page says "unproven" or
    "modulo" for it.
(b) Detective's rendering of an identical survivor stays covered in-process, for an older engine or a future
    operator that generates one: the verdict is built directly and the converge and audit renderers and
    decisions are read.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from Detective.equivalence import classify_survivor, mutant_identity


@pytest.mark.parametrize(
    ("original", "mutated", "code"),
    [
        ("Module(body=[Return()])", "Module(body=[Return()])", "identical"),
        ("Module(body=[Return()])", "Module(body=[Pass()])", "differs"),
        ("", "Module()", "unknown"),
        ("Module()", "", "unknown"),
        ("", "", "unknown"),  # two missing trees are not two equal ones
    ],
)
def test_identity_is_read_from_both_trees_and_absence_is_not_identity(original, mutated, code):
    assert mutant_identity(original, mutated) == code


def test_an_identical_mutant_is_never_searched_or_killable():
    def boom(*_args):
        raise AssertionError("an identical mutant must not be executed")

    verdict = classify_survivor("m", "SWAP", "", boom, boom, [(1,), (2,)], identical=True)
    assert verdict.identical is True
    assert verdict.killable is False and verdict.witness is None and verdict.crash_only is False
    assert verdict.searched == 0 and verdict.label == "identical-to-original"


_SOURCE = "def g(a, b, c):\n    return (a, b, c)\n\n\ndef f(x):\n    return g(False, False, x)\n"
_TEST = "from swp import f\n\n\ndef test_f():\n    assert f(3) == (False, False, 3)\n"


def _detective(cwd, *argv):
    return subprocess.run(  # noqa: S603 — the CLI under test
        [sys.executable, "-m", "Detective", *argv],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=900,
        check=False,
        env=dict(os.environ),
    )


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    (root / "tests").mkdir(parents=True)
    (root / "swp.py").write_text(_SOURCE)
    (root / "tests" / "test_swp.py").write_text(_TEST)
    assert _detective(root, "regime", "--migrate", "--project-root", str(root)).returncode == 0
    return root


# ── (a) end to end: Wesker #53 generates no identical mutant, so none reaches a page ───────────────────────


def test_converge_names_the_unchanged_mutant_and_never_offers_it_to_flag(project):
    """W#53: the identity-SWAP is never generated. The page has no identical row, no flag offer, nothing
    unproven, and FINAL is COMPLETE with no identical clause and no modulo."""
    run = _detective(project, "converge", "swp.py::f")
    assert run.returncode == 0, run.stdout + run.stderr
    page = run.stdout
    assert "· identical" not in page and "identical to the original" not in page, page
    assert "detective flag" not in page and "unproven" not in page, page
    final = next(line for line in page.splitlines() if line.startswith("FINAL"))
    assert final.startswith("FINAL swp.py::f: ✓ COMPLETE (operator universe)"), page
    assert "identical" not in final and "modulo" not in final, page
    report = (project / ".detective" / "reports" / "converge_f.txt").read_text()
    assert "identical to the original" not in report and "(no textual change)" not in report, report
    assert "candidate-equivalent — retained" not in report and "`flag` what you can" not in report, report


def test_the_record_counts_it_under_its_own_state(project):
    """W#53: the record's proven and candidate classes are both empty. The identical verdict is the verdict's
    own field, which the declared --json survivor_report does not carry (Slice 2, Task D); it is asserted in
    memory by test_converge_renders_an_identical_survivor_as_proven_and_never_offers_it_to_flag (below)."""
    record = json.loads(_detective(project, "converge", "swp.py::f", "--json").stdout)
    state = record["decision"]["state"]
    assert state["proven_equivalent"] == [] and state["candidate_equivalent"] == [], state


def test_audit_does_not_call_it_unproven(project):
    page = _detective(project, "audit", "swp.py::f").stdout
    assert "· identical" not in page and "unproven" not in page and "detective flag" not in page, page
    assert "modulo" not in page.splitlines()[1], page
    record = json.loads(_detective(project, "audit", "swp.py::f", "--json").stdout)
    assert record["identical_ids"] == [] and record["proven_equivalent"] == 0, record
    assert record["decision"]["code"] != "done_identical", record["decision"]


# ── (b) in-process: Detective's rendering of an identical survivor, for an engine that still generates one ──


def _identical_report():
    from Detective.equivalence import SurvivorReport

    def boom(*_args):
        raise AssertionError("an identical mutant must not be executed")

    verdict = classify_survivor("SWAP_same", "SWAP", "", boom, boom, [(1,)], identical=True)
    return SurvivorReport(verdicts=(verdict,), unclassified=(), boundary_probe="run")


def _complete_converge(rep):
    from Detective.certify import PytestVerification
    from Detective.converge import ConvergeResult

    return ConvergeResult(
        function="swp.py::f",
        converged=True,
        at_ceiling=True,
        initial_survivors=1,
        final_survivors=1,
        iterations=(),
        written_path=None,
        total_mutants=6,
        killed=5,
        value_killed=5,
        functionally_complete=True,
        line_complete=True,
        survivor_report=rep,
        verification=PytestVerification("passed", 0, 1, 1, 0, 0, (), "target-complete"),
    )


def test_converge_renders_an_identical_survivor_as_proven_and_never_offers_it_to_flag():
    from Detective.cli import (
        _converge_decision,
        _decision_payload,
        _final_banner_status,
        _format_converge_terse,
        _format_survivor_report,
    )

    rep = _identical_report()
    assert rep.proven_equivalent and not rep.candidate_equivalent
    result = _complete_converge(rep)
    decision = _converge_decision(result, rep, render_tests=False)
    page = _format_converge_terse(result, "", decision=decision)
    assert "· identical" in page and "equivalent by identity" in page, page
    assert "detective flag" not in page and "unproven" not in page, page
    final = _final_banner_status(result)
    assert "1 identical to the original (proven equivalent)" in final and "modulo" not in final, final
    report = "\n".join(_format_survivor_report(rep))
    assert "identical to the original (1: SWAP)" in report and "(no textual change)" in report, report
    assert "candidate-equivalent — retained" not in report and "`flag` what you can" not in report, report
    residual = _decision_payload(decision).get("residual") or {}
    assert residual.get("flaggable_ids", []) == [] and "SWAP_same" not in str(residual), residual


def test_audit_renders_an_identical_survivor_as_proven_and_closes_on_done_identical():
    from Detective.audit import SuiteAudit
    from Detective.cli import _audit_action, _audit_decision, _decision_payload, _format_audit

    audit = SuiteAudit(
        function="swp.py::f",
        test_count=1,
        kill_pct=83.3,
        mutant_complete=True,
        line_complete=True,
        redundant_tests=(),
        failing_tests=(),
        killable_gaps=(),
        missing_lines=(),
        minimal_test_count=1,
        proven_equivalent=1,
        identical_ids=("SWAP_same",),
        value_killed=5,
        total_mutants=6,
        gap_evidence="searched",
    )
    decision = _audit_decision(audit)
    assert decision.code == "done_identical"
    assert _decision_payload(decision)["residual"]["flaggable_ids"] == []
    page = _format_audit(audit)
    assert "· identical" in page and "equivalent by identity" in page, page
    assert "unproven" not in page and "detective flag" not in page, page
    assert "modulo" not in page.splitlines()[1], page
    closing = "\n".join(_audit_action(audit, decision=decision))
    assert closing.startswith("DONE:") and "nothing to prove, nothing to flag" in closing, closing
