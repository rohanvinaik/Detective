"""audit attaches a FunctionBasis with the REAL equivalent count (X4 tail).

TEST_BASIS §16 X4. profile() attaches a basis with candidate_equivalent=0 (it has no SurvivorReport),
so an all-equivalent survivor set reads `gap` there. audit runs classify_survivors, so it KNOWS the
true undischargeable-equivalent count and attaches a basis whose `action` is accurate — `complete`
when every remaining survivor is candidate-equivalent (no distinguishing input), not a false `gap`.
A crash-only survivor is NOT counted equivalent: a crash input distinguishes it, so it stays a
killable open obligation.
"""

from __future__ import annotations

from _support import make_pr

from Detective import audit as audit_mod
from Detective.audit import audit_suite
from Detective.equivalence import MutantVerdict, SurvivorReport


def _verdict(mutant_id, *, crash_only):
    return MutantVerdict(
        mutant_id=mutant_id,
        category="VALUE",
        diff_summary="",
        killable=False,
        witness=None,
        searched=1,
        crash_only=crash_only,
    )


def _report(equivalent):
    # A real SurvivorReport (B-classes): audit reads its named classes (`candidate_equivalent`,
    # `crash_class`, `proven_equivalent`), which a hand-built double carrying only `.equivalent` lacked —
    # it reached the classification fallback with the old counts left set.
    return SurvivorReport(verdicts=tuple(equivalent), unclassified=(), inputs_expressible=True)


def test_audit_basis_reads_complete_when_every_survivor_is_candidate_equivalent(monkeypatch, tmp_path):
    # Two survivors, both candidate-equivalent (no distinguishing input, not crash-only).
    pr = make_pr(
        survivor_records=[{"mutant_id": "m1"}, {"mutant_id": "m2"}],
        mutants=2,
    )
    monkeypatch.setattr(audit_mod, "profile", lambda *a, **k: pr)
    monkeypatch.setattr(
        audit_mod,
        "classify_survivors",
        lambda *a, **k: _report([_verdict("m1", crash_only=False), _verdict("m2", crash_only=False)]),
    )
    a = audit_suite("mod.py", "f", str(tmp_path))
    assert a.function_basis is not None
    assert a.candidate_equivalent == 2
    # No OPEN obligation: all survivors are undischargeable equivalents, all lines covered → complete.
    # A profile-time basis (equivalent=0) would read `gap`; the audit basis uses the real count.
    assert a.function_basis.action == "complete"


def test_a_crash_only_survivor_is_a_modulo_residual_not_a_gap(monkeypatch, tmp_path):
    # One true candidate-equivalent + one crash-only. BOTH are VALUE-undischargeable (no input pins
    # their value), so both are modulo residuals in U_t — the basis reads complete, agreeing with
    # converge's `functionally_complete` (open = killable + unclassified only). Review reconciliation:
    # the earlier "crash-only is killable → gap" made the basis disagree with converge's verdict.
    pr = make_pr(
        survivor_records=[{"mutant_id": "m1"}, {"mutant_id": "m2"}],
        mutants=2,
    )
    monkeypatch.setattr(audit_mod, "profile", lambda *a, **k: pr)
    monkeypatch.setattr(
        audit_mod,
        "classify_survivors",
        lambda *a, **k: _report([_verdict("m1", crash_only=False), _verdict("m2", crash_only=True)]),
    )
    a = audit_suite("mod.py", "f", str(tmp_path))
    assert a.crash_class == 1  # B-classes: the crash class's own term
    assert a.function_basis.action == "complete"
