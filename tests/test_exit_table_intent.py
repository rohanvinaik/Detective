"""B-exit: one per-cause exit table, by the owner of the remedy — intent tests.

THE DEFECT. Every verb computed its exit on its own, from whatever field it happened to hold, so one fact
had several codes and several facts shared one code (ledger entries 31, 34, 66, 70, 77, 136, 150, 151, 158):

  - a module that will not import: converge 3, `audit --check` 1, bare audit 0, diagnose 0;
  - a test file that failed to collect (`collection_incomplete`): `audit --check-strict` 0 ("clean"),
    converge 3 — the strict gate never read the measurement's validity (0.18);
  - converge's `incomplete` exited 0 over witnessed gaps whose remedy is the reader's;
  - a refused survivor: converge 0, `--check-strict` 2;
  - decompose's `preservation_unproven` (supply an input) shared 3 with `proof_cut` (re-run);
  - an unmeasurable `verify-rewrite --budget` payoff exited 3; a weak receipt 3 for every cause;
  - `flag` with an unknown id and an unreadable store exited 1 without reading the store (0.2's note);
  - "DONE: no gaps found" printed while `--check-strict` exited 2 (0.9).

THE WARRANT. COMMUNICATING_DETERMINISM §4: "`0` clean · `1` a measured gap or a typed refusal · `2` the
world is wrong, fix that and not the code · `3` the measurement cannot be trusted, re-run", and "a verb may
exit 0 only because it names the cause". The founder's rulings (build-to-the-thesis design.md §6, B-exit):
one code per CAUSE by the owner of the remedy; precedence 2 > a WITNESSED 1 > 3 > an UNWITNESSED 1 > 0;
`--check-strict` additionally refuses an unflagged candidate-equivalent (1) and plain `--check` passes it,
named (0).

These are written from that intent, not from the code: `exits.exit_code` is pinned by Detective's own
converge (a characterization), and only tests like these can catch a table pinned wrong.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from Detective import equivalents
from Detective.audit import audit_exit_causes
from Detective.cli import (
    _EXIT_CODES,
    audit_page_ending,
    converge_exit_causes,
    main,
    page_at_exit,
)
from Detective.decompose_apply import decompose_exit, decompose_outcome
from Detective.equivalence import BLOCKED_CAUSES
from Detective.exits import (
    EXIT_TABLE,
    Refusal,
    blocked_exit_cause,
    cut_reason_cause,
    exit_code,
    exit_meaning,
    rewrite_exit_cause,
)
from Detective.validity import CUT_REASONS, UNSCORED_DISPOSITION_REASONS

# ---------------------------------------------------------------- every ruled row, by its code
#
# The design row's cause list, verbatim in intent. Converge mutates `exit_code`'s body, never this data, so
# THIS is what pins the table's rows.

_RULED: dict[int, tuple[str, ...]] = {
    2: (
        "target_load_failed",  # the target will not import
        "target_unparseable",  # ... or will not parse (was 1)
        "target_not_found",
        "usage_error",  # argparse, a malformed target or --input, flag with no id, flag-line with no line
        "regime_conflict",
        "wrong_interpreter",
        "monitoring_unavailable",
        "collection_errors",  # no test collected
        "store_refuse_unreadable",
        "store_refuse_unmoved",
        "setup_fault",  # on a signposted verb, both channels
        "errored_test",
        "untyped_test",
        "memory_cap_below_need",  # B-memory
        "uncopyable_input",
        "receipt_invalid",
        "receipt_stale",
        "receipt_basis_moved",
        "receipt_policy_moved",
    ),
    3: (
        "budget_exhausted",
        "collection_incomplete",
        # held at 3 until their items attribute them (grounding measured the test attribution false)
        "write_outside_authority",  # B-write
        "original_also_fails_shared_state",  # B-control
        "uncontained_worker",
        "ambiguous_module_identity",
        "nondeterministic_baseline",
        "nested_measurement",
        "mutant_construction_failed",
        "coverage_truncated",
        "sampled_universe",
        "verification_failed",
        "stale_target",
        "execution_lock_unavailable",
        "hang_backstop",
        "mutant_wall_undetermined",  # while the wall is machine-relative (B-effort)
        "proof_cut",
    ),
    1: (
        "killable_witnessed",
        "floor_failing",
        "original_also_fails_failing_test",  # IS the failing floor
        "killable_unwitnessed",
        "uncovered_line_unwitnessed",
        "refused_survivor",  # until B-sandbox
        "instrument_limit",
        "budget_unmeasurable",
        "preservation_unproven",
        "blocked_unsafe",
        "flag_unknown_mutant",
        "flag_unscored_mutant",
        "flag_distinguished_mutant",
        "rewrite_changed",
        "rewrite_unreviewed",
        "candidate_unflagged_strict",
    ),
    0: (
        "clean",
        "candidate_unflagged",  # COMPLETE modulo candidates
        "crash_class",
        "step_budget_exceeded",  # a per-mutant effort exceedance: the ruled crash class
        "memory_cap_exceeded",
        "effort_exceeded",
        "reported",  # a reporting verb over a world fault
        "candidate_flagged",
        "proven_equivalent",
    ),
}


@pytest.mark.parametrize(("cause", "code"), [(c, code) for code, causes in _RULED.items() for c in causes])
def test_every_ruled_cause_takes_its_ruled_code(cause, code):
    assert cause in EXIT_TABLE, f"{cause} has no row"
    assert exit_code([cause]) == code


# ---------------------------------------------------------------- precedence, one case per adjacent pair


def test_the_world_outranks_a_witnessed_gap():
    assert exit_code(["killable_witnessed", "target_load_failed"]) == 2


def test_a_witnessed_gap_outranks_a_run_cut():
    """Its evidence survives any cut."""
    assert exit_code(["collection_incomplete", "killable_witnessed"]) == 1


def test_a_run_cut_outranks_an_unwitnessed_gap():
    """It may be the cut, not a hole."""
    assert exit_code(["killable_unwitnessed", "collection_incomplete"]) == 3


def test_an_unwitnessed_gap_outranks_a_named_zero():
    assert exit_code(["candidate_unflagged", "refused_survivor"]) == 1


def test_the_whole_chain_and_the_empty_case():
    every_tier = ["crash_class", "refused_survivor", "budget_exhausted", "floor_failing", "errored_test"]
    assert exit_code(every_tier) == 2
    assert exit_code(every_tier[:-1]) == 1
    assert exit_code(every_tier[:-2]) == 3
    assert exit_code(every_tier[:-3]) == 1
    assert exit_code(every_tier[:-4]) == 0
    assert exit_code([]) == 0


def test_an_unknown_cause_is_never_success_and_never_outranks_a_known_fact():
    assert exit_code(["a_cause_from_the_future"]) == 3
    assert exit_code(["a_cause_from_the_future", "killable_witnessed"]) == 1
    assert exit_code(["a_cause_from_the_future", "regime_conflict"]) == 2


# ---------------------------------------------------------------- the table covers every code a verb emits


def test_every_cut_reason_has_a_row_on_both_pages():
    for reason in CUT_REASONS:
        for page in ("ungateable", "named"):
            assert cut_reason_cause(reason, page) in EXIT_TABLE, (reason, page)


def test_every_unscored_disposition_reason_has_a_row():
    for reason in UNSCORED_DISPOSITION_REASONS.values():
        assert reason in EXIT_TABLE, reason


def test_every_blocked_cause_has_a_row():
    for blocked in BLOCKED_CAUSES:
        cause = blocked_exit_cause(blocked)
        assert cause in EXIT_TABLE and cause != "unclassified_survivor", blocked


def test_every_decompose_outcome_and_rewrite_ending_has_a_row():
    for facts in [
        (a, n, p, b, u)
        for a in (True, False)
        for n in (0, 1)
        for p in (True, False)
        for b in (True, False)
        for u in (0, 1)
    ]:
        assert decompose_outcome(*facts) in EXIT_TABLE
    for verdict in (
        "PRESERVED",
        "CHANGED",
        "UNREVIEWED",
        "INVALID_RECEIPT",
        "STALE_RECEIPT",
        "BASIS_MOVED",
        "POLICY_MOVED",
    ):
        assert rewrite_exit_cause(verdict, "") in EXIT_TABLE, verdict
    for reason in (
        "receipt_floor_failing",
        "receipt_incomplete",
        "receipt_proof_not_passed",
        "receipt_unfrozen",
        "receipt_policy_unestablished",
        "classification_unavailable",
        "classification_load_failed",
        "classification_invalid_measurement",
        "baseline_order_withheld",
        "order_census_unavailable",
        "unrecorded",
        "",
    ):
        assert rewrite_exit_cause("ABSTAIN", reason) in EXIT_TABLE, reason


def test_every_abstain_cause_takes_its_owners_code_not_a_blanket_3():
    """Entries 70, 151: a receipt over a failing floor is the suite's or the code's (1); a rewritten source
    that will not load is the world's (2); a classification that did not run is a re-run (3)."""
    assert exit_code([rewrite_exit_cause("ABSTAIN", "receipt_floor_failing")]) == 1
    assert exit_code([rewrite_exit_cause("ABSTAIN", "classification_load_failed")]) == 2
    assert exit_code([rewrite_exit_cause("ABSTAIN", "classification_unavailable")]) == 3


def test_held_rows_name_the_item_that_reclassifies_them():
    held = {cause: row[2] for cause, row in EXIT_TABLE.items() if row[2]}
    assert held["ungateable_step_budget_exceeded"] == "B-diverged"
    assert held["ungateable_memory_cut"] == "B-memory"
    assert held["memory_cut"] == "B-memory"
    assert held["write_outside_authority"] == "B-write"
    assert held["original_also_fails_shared_state"] == "B-control"
    assert held["refused_survivor"] == "B-sandbox"
    assert held["mutant_wall_undetermined"] == "B-effort"
    # converge's UNGATEABLE page keeps both stops at 3 until their items land; the ruled future causes exist
    assert exit_code(["ungateable_step_budget_exceeded"]) == exit_code(["ungateable_memory_cut"]) == 3
    assert exit_code(["step_budget_exceeded"]) == exit_code(["memory_cap_exceeded"]) == 0
    assert exit_code(["memory_cap_below_need"]) == 2
    # the ruled 2 for a test writing outside its authority, or failing on the original in the control, applies
    # only once B-write / B-control attribute it to the TEST; today's attribution is unmeasured: 3
    assert exit_code(["write_outside_authority"]) == exit_code(["original_also_fails_shared_state"]) == 3


# ---------------------------------------------------------------- the meaning and the epilog derive from it


def test_zero_reads_clean_or_the_cause_named():
    assert exit_meaning(0) == "clean_or_cause_named"
    assert exit_meaning(7) == "unknown"


def test_the_epilog_is_the_table():
    flat = " ".join(_EXIT_CODES.split())
    for cause in EXIT_TABLE:
        assert cause in flat, cause
    assert "2 > a witnessed 1 > 3 > an unwitnessed 1 > 0" in flat


# ---------------------------------------------------------------- acceptance (design.md §6, B-exit)


def _audit(strict: bool, **facts) -> list[str]:
    base = dict(
        cut_reasons=[],
        gap_evidence="searched",
        killable=0,
        line_standings=[],
        failing=0,
        fence=0,
        errored=0,
        untyped=0,
        unclassified=0,
        blocked=[],
        plain_candidates=0,
        crash_only=0,
        identical=0,
        history=0,
        flagged=0,
        diverged=0,
        redundant=0,
    )
    base.update(facts)
    return audit_exit_causes(strict, **base)


def _converge(cut_reasons=(), gaps=(), *, admits=None) -> list[str]:
    admits = not cut_reasons if admits is None else admits
    return converge_exit_causes(False, admits, list(cut_reasons), False, False, list(gaps))


def test_a_module_that_will_not_import_exits_2_on_every_gating_verb():
    assert exit_code(_converge(["target_load_failed"], ["uncovered_line_unwitnessed"])) == 2
    for strict in (False, True):
        assert (
            exit_code(_audit(strict, cut_reasons=["target_load_failed"], line_standings=["unexecuted"] * 3))
            == 2
        )
    proof = converge_exit_causes(False, False, ["target_load_failed"], False, False, [])
    assert exit_code(["preservation_unproven", *proof]) == 2  # decompose --apply over the proof
    assert exit_code([rewrite_exit_cause("ABSTAIN", "classification_load_failed")]) == 2  # verify-rewrite


def test_preservation_unproven_exits_1_and_proof_cut_3():
    assert decompose_exit(True, 0, False, False, 0) == 1
    assert decompose_exit(True, 0, False, True, 0) == 3


def test_an_unmeasurable_budget_payoff_exits_1():
    assert exit_code([rewrite_exit_cause("PRESERVED", ""), "budget_unmeasurable"]) == 1


def test_a_fired_run_level_deadline_exits_3_audit_too():
    assert exit_code(_converge(["budget_exhausted"])) == 3
    assert exit_code(_audit(False, cut_reasons=["budget_exhausted"])) == 3
    assert exit_code(_audit(True, cut_reasons=["budget_exhausted"])) == 3


def test_a_per_mutant_effort_exceedance_exits_0_named():
    """On audit, whose page names a step-budget stop and never gates on it. Converge's standing still
    classifies it UNGATEABLE, so converge is held at 3 for B-diverged (named in the table)."""
    causes = _audit(True, cut_reasons=["step_budget_exceeded"])
    assert exit_code(causes) == 0 and "step_budget_exceeded" in causes
    assert exit_code(["effort_exceeded"]) == 0
    assert exit_code(_converge(["step_budget_exceeded"])) == 3  # held: B-diverged


def test_plain_and_strict_differ_only_on_an_unflagged_candidate():
    facts = dict(
        cut_reasons=["memory_cut"],
        killable=1,
        errored=1,
        unclassified=2,
        blocked=["write-refused"],
        plain_candidates=2,
        history=1,
        crash_only=1,
        flagged=1,
        redundant=1,
    )
    plain, strict = _audit(False, **facts), _audit(True, **facts)
    assert set(plain) ^ set(strict) == {
        "candidate_unflagged",
        "candidate_unflagged_strict",
        "history_dependent",
        "history_unflagged_strict",
    }
    assert exit_code(_audit(False, plain_candidates=3)) == 0
    assert exit_code(_audit(True, plain_candidates=3)) == 1
    # a stale-return candidate is unflagged too: strict refuses it (its remedy is two inputs, never `flag`)
    assert exit_code(_audit(False, history=1)) == 0
    assert exit_code(_audit(True, history=1)) == 1
    # flagged ones, the crash class and proven equivalences pass under strict too
    assert exit_code(_audit(True, flagged=2, crash_only=1, diverged=1, identical=1)) == 0


def test_a_removal_proposal_is_a_named_zero_never_silent():
    """`--check` over redundant tests prints the `--remove` ask; its 0 names that cause."""
    causes = _audit(False, redundant=2)
    assert causes == ["redundant_tests"] and exit_code(causes) == 0


def test_witnessed_versus_unwitnessed_is_a_field_the_table_reads():
    """0.16: the classification fallback labelled candidate-equivalents killable with no search behind
    them. A searched gap survives a cut; a fallback label does not."""
    cut = ["collection_incomplete"]
    assert exit_code(_audit(False, cut_reasons=cut, killable=2, gap_evidence="searched")) == 1
    assert exit_code(_audit(False, cut_reasons=cut, killable=2, gap_evidence="fallback")) == 3
    assert exit_code(_audit(False, cut_reasons=cut, killable=2, gap_evidence="unrecorded")) == 3
    # an uncovered line is witnessed unless a run-level cut stands beside it
    assert _audit(False, line_standings=["unexecuted"]) == ["uncovered_line"]
    assert "uncovered_line_unwitnessed" in _audit(False, cut_reasons=cut, line_standings=["unexecuted"])
    assert exit_code(_audit(False, cut_reasons=cut, line_standings=["unexecuted"])) == 3


def test_converge_incomplete_over_a_witnessed_gap_is_1_not_0():
    assert exit_code(_converge(gaps=["killable_witnessed"])) == 1
    assert exit_code(_converge(gaps=["candidate_unflagged", "crash_class"])) == 0
    # a stale run's gaps describe a source that no longer exists: never carried as witnessed
    assert converge_exit_causes(True, True, [], False, False, ["killable_witnessed"]) == ["stale_target"]


def test_a_stale_run_keeps_every_other_cause_and_precedence_picks():
    """A stale target is one cause among the others, never a reason to drop them: a load failure beside it
    is still the world's 2, and a cut beside it is a 3 either way."""
    causes = converge_exit_causes(True, False, ["target_load_failed"], False, False, ["killable_witnessed"])
    assert causes == ["stale_target", "target_load_failed"] and exit_code(causes) == 2
    assert exit_code(converge_exit_causes(True, False, ["budget_exhausted"], False, False, [])) == 3


def test_a_reach_gap_reads_as_a_gap_on_the_page_and_the_exit():
    """A run whose only cut is mutants no test reached measured soundly: the suite has no test that calls
    the function. The exit is the suite's 1, so the page must not read UNGATEABLE (a measurement to repair):
    `certificate_standing` reads it `incomplete`, the FINAL banner falls through to Incomplete, and the next
    action is the gap's, never `repair_measurement`. Any other reason beside it keeps the refusal."""
    from Detective.cli import _final_banner_status, converge_next_action
    from Detective.converge import certificate_standing

    gap = ("mutant_not_entered_not_reached",)
    assert certificate_standing(False, False, False, False, False, False, cut_reasons=gap) == "incomplete"
    assert certificate_standing(
        False, False, False, False, False, False, cut_reasons=(*gap, "budget_exhausted")
    ) == ("ungateable")
    assert converge_next_action("incomplete", "", True, True) != "repair_measurement"
    assert exit_code(_converge(gap)) == 1
    from Detective.converge import ConvergeResult

    result = ConvergeResult(
        function="m.py::f",
        converged=False,
        at_ceiling=True,
        initial_survivors=2,
        final_survivors=2,
        iterations=(),
        written_path=None,
        total_mutants=2,
        missing_lines=(2, 3),
        line_complete=False,
        measurement_gateable=False,
        cut_reasons=gap,
    )
    assert result.standing == "incomplete"
    banner = _final_banner_status(result)
    assert banner.startswith("FINAL m.py::f: Incomplete"), banner
    assert "UNGATEABLE" not in banner, banner


def test_a_refused_survivor_is_1_on_both_verbs():
    assert exit_code(_converge(gaps=[blocked_exit_cause("write-refused")])) == 1
    assert exit_code(_audit(True, unclassified=1, blocked=["write-refused"])) == 1


def test_no_page_says_done_while_the_gate_exits_non_zero():
    for code in ("done_complete", "done_identical", "done_unclassified", "flag_equivalents"):
        assert audit_page_ending(code, 1) == "gate"
        assert audit_page_ending(code, 0) == "ladder"
    # a non-DONE ending already names its repair
    assert audit_page_ending("close_the_gap", 1) == "ladder"
    assert audit_page_ending("repair_measurement", 3) == "ladder"
    # ... unless strict refuses a candidate that ending does not name: the gate's block follows it
    assert audit_page_ending("remove_redundant", 1, strict_refusal=True) == "ladder_then_gate"
    assert audit_page_ending("supply_second_call", 1, strict_refusal=True) == "ladder"


def test_any_done_line_over_a_non_zero_exit_is_demoted_and_the_causes_named():
    """verify-rewrite's PRESERVED over an unmeasurable `--budget` payoff (1), a STALE receipt's "nothing
    was rewritten" (2), decompose's applied page under a proof cause: the fact stands, the DONE does not."""
    page = ["m.py::f — verify-rewrite", "", "DONE:  behaviour preserved — the rewrite passes."]
    out = page_at_exit(page, 1, ["rewrite_preserved", "budget_unmeasurable"])
    assert not any(line.startswith("DONE:") for line in out)
    assert "NOTE:  behaviour preserved — the rewrite passes." in out
    assert out[-1] == "REFUSED (exit 1):  budget_unmeasurable — gap_or_refusal"
    assert page_at_exit(page, 0, ["rewrite_preserved"]) == page


# ---------------------------------------------------------------- refusals leave with the table's code


def test_a_refusal_is_a_system_exit_carrying_the_tables_code_and_its_message():
    refusal = Refusal("detective: target must be 'file.py::function', got 'x'", "usage_error")
    assert isinstance(refusal, SystemExit) and refusal.code == 2
    assert str(refusal).startswith("detective: target must be")


def _run(argv) -> int:
    try:
        return main(argv)
    except SystemExit as exc:
        return int(exc.code or 0)


def test_usage_errors_are_the_worlds_2(tmp_path, capsys):
    (tmp_path / "m.py").write_text("def f(x):\n    return x\n", encoding="utf-8")
    root = str(tmp_path)
    assert _run(["converge", "m.py", "--project-root", root]) == 2  # no `::` (was 1)
    assert _run(["converge", "m.py::f", "--input", "(open('x'),)", "--project-root", root]) == 2  # was 1
    assert _run(["flag-line", "m.py::f", "--project-root", root]) == 2  # no line (was 1)
    assert _run(["converge", "--no-such-flag", "m.py::f"]) == 2  # argparse
    assert "target must be" in capsys.readouterr().err


def test_a_target_that_will_not_parse_is_2_not_1(tmp_path, capsys):
    (tmp_path / "m.py").write_text("def f(x:\n", encoding="utf-8")
    assert _run(["flag-line", "m.py::f", "3", "--project-root", str(tmp_path)]) == 2
    capsys.readouterr()


# ---------------------------------------------------------------- acceptance from grounding (LEDGER.md)


class _Unreadable:
    def __init__(self, path: str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("{}", encoding="utf-8")

    def __enter__(self):
        self.path.chmod(0)
        return self

    def __exit__(self, *exc):
        self.path.chmod(0o644)


def test_flag_with_an_unknown_id_and_an_unreadable_store_exits_2(tmp_path, capsys, monkeypatch):
    """0.2's note: the store is READ before the refusal is chosen, and the world's 2 outranks the unknown
    id's 1. Both are named."""

    class _Profiled:
        function_key = "m.py::f"
        value_survivor_records = [{"mutant_id": "BOUNDARY_x", "diff_summary": "x > 0 -> x >= 0"}]
        unscored_records = []

    monkeypatch.setattr("Detective.audit.profile", lambda *a, **k: _Profiled())
    (tmp_path / "m.py").write_text("def f(x):\n    return x > 0\n", encoding="utf-8")
    root = str(tmp_path)
    with _Unreadable(equivalents._store_path(root)):
        code = main(["flag", "m.py::f", "NO_SUCH_MUTANT", "--project-root", root])
        out, err = capsys.readouterr()
        assert code == 2
        assert "no surviving mutant 'NO_SUCH_MUTANT'" in out
        assert "could not be used safely (refuse_unreadable)" in err
        payload_code = main(["flag", "m.py::f", "NO_SUCH_MUTANT", "--project-root", root, "--json"])
        payload = json.loads(capsys.readouterr().out)
    assert payload_code == 2 and payload["exit_code"] == 2
    assert payload["exit_causes"] == ["flag_unknown_mutant", "store_refuse_unreadable"]
    # a readable store leaves the id's own refusal: 1
    assert main(["flag", "m.py::f", "NO_SUCH_MUTANT", "--project-root", root]) == 1
    capsys.readouterr()


_LIB = "def f(x):\n    return x + 1\n"
_GOOD = "from m import f\n\n\ndef test_f():\n    assert f(1) == 2\n"
_BROKEN = (
    "from m import f\nimport a_module_that_surely_does_not_exist_xyz\n\n\n"
    + "def test_g():\n    assert f(2) == 3\n"
)


def test_a_test_file_that_fails_to_collect_gives_3_from_strict_audit_and_converge(tmp_path, capsys):
    """0.18: `collection_incomplete` gave `audit --check-strict` 0 ("clean") and converge 3. Every run-level
    cut now reaches the strict gate, and both verbs read the same table."""
    (tmp_path / "m.py").write_text(_LIB, encoding="utf-8")
    (tmp_path / "test_ok.py").write_text(_GOOD, encoding="utf-8")
    (tmp_path / "test_broken.py").write_text(_BROKEN, encoding="utf-8")
    root = str(tmp_path)
    strict = _run(["audit", "m.py::f", "--check-strict", "--project-root", root, "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert "collection_incomplete" in payload["cut_reasons"], payload["cut_reasons"]
    assert strict == 3 and "collection_incomplete" in payload["exit_causes"]
    converge = _run(["converge", "m.py::f", "--project-root", root, "--json", "--write-dir", "gen"])
    payload = json.loads(capsys.readouterr().out)
    assert converge == strict == 3, payload["exit_causes"]


# A dead assignment: every mutant of `x + 1` survives and no input distinguishes it (candidate-equivalent).
_CANDIDATE = "def flag(x):\n    unused = x + 1\n    return x\n"
_CANDIDATE_TEST = "from m import flag\n\n\ndef test_flag():\n    assert flag(1) == 1\n"


def test_strict_refuses_an_unflagged_candidate_and_no_page_says_done(tmp_path, capsys):
    """0.9's shape and the founder's 2026-11-14 strict ruling: a candidate-equivalent residue is refused
    under `--check-strict` (1) with each candidate and both remedies named, and passes plain `--check`
    (0) with the condition named. No DONE over the non-zero exit."""
    (tmp_path / "m.py").write_text(_CANDIDATE, encoding="utf-8")
    (tmp_path / "test_m.py").write_text(_CANDIDATE_TEST, encoding="utf-8")
    root = str(tmp_path)
    plain = _run(["audit", "m.py::flag", "--check", "--project-root", root, "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["exit_causes"] == ["candidate_unflagged"], payload["exit_causes"]
    assert plain == 0 and payload["exit_meaning"] == "clean_or_cause_named"
    strict = _run(["audit", "m.py::flag", "--check-strict", "--project-root", root])
    out = capsys.readouterr().out
    assert strict == 1
    assert "DONE" not in out, out
    assert "REFUSED (exit 1)" in out and "If you can PROVE" in out and "Or kill it" in out, out


# LEDGER 0.9's shape (7c3d0d2's live-session fixture): `save(path, text)` stages `f'{path}.tmp-{pid}'` and
# `os.replace`s it; the test writes under `tmp_path`; the SWAP mutant of the staging call writes into the
# project root, and the prevented write leaves it with no verdict.
_STORE = (
    "import os\n\n\n"
    "def _stage(path, text):\n"
    "    staged = f'{path}.tmp-{os.getpid()}'\n"
    "    with open(staged, 'w', encoding='utf-8') as fh:\n"
    "        fh.write(text)\n"
    "    return staged\n\n\n"
    "def save(path, text):\n"
    "    staged = _stage(path, text)\n"
    "    os.replace(staged, path)\n"
    "    return path\n"
)
_STORE_TEST = (
    "from store import save\n\n\n"
    "def test_save_writes_the_text(tmp_path):\n"
    "    target = tmp_path / 'out.json'\n"
    "    assert save(str(target), '{\"a\": 1}') == str(target)\n"
    "    assert target.read_text(encoding='utf-8') == '{\"a\": 1}'\n"
)


def test_the_09_fixture_gives_one_code_on_both_verbs_and_no_done(tmp_path, capsys):
    """0.9: converge exited 3 and strict audit 2 on the same prevented write. One cause, one code: 3
    (`write_outside_authority`, held for B-write: grounding measured the test attribution false, so the
    world's 2 would be a false cause), and no page says DONE."""
    (tmp_path / "tests").mkdir()
    (tmp_path / "store.py").write_text(_STORE, encoding="utf-8")
    (tmp_path / "tests" / "test_store.py").write_text(_STORE_TEST, encoding="utf-8")
    root = str(tmp_path)
    strict = _run(["audit", "store.py::save", "--check-strict", "--project-root", root])
    page = capsys.readouterr().out
    if "write_outside_authority" not in page:
        pytest.skip("this environment prevented no write outside the test's authority")
    assert strict == 3 and "DONE" not in page, page
    converge = _run(["converge", "store.py::save", "--project-root", root, "--write-dir", "gen"])
    page = capsys.readouterr().out
    assert converge == strict == 3 and "DONE" not in page, page


# ---------------------------------------------------------------- truth-table pins (the house fallback)
#
# `converge.certificate_standing` and `cli._final_banner_status` are reached from a codebase-scale covering
# set (584 and 482 routed tests), so their converges were CUT and timed out (the category error
# `feedback_converge_before_wiring` names). Their changed branch (B-exit: a reach gap reads as a gap) is
# pinned here instead, as a property of each function over its WHOLE input space, with the oracle written
# from the docstring's ladder rather than read off the code.

_NR = "mutant_not_entered_not_reached"
_REASON_SETS = (
    (),
    (_NR,),
    (_NR, _NR),
    (_NR, "budget_exhausted"),
    ("step_budget_exceeded",),
    ("memory_cut",),
    ("collection_incomplete",),
    ("original_also_fails_failing_test",),
)


def _standing_oracle(fc, lc, stale, vran, vok, admits, floor, fcaused, reasons):
    from Detective.converge import ungateable_standing

    if stale:
        return "stale"
    reach_gap = not admits and bool(reasons) and all(r == _NR for r in reasons)
    if not admits and not (floor and fcaused) and not reach_gap:
        return ungateable_standing(reasons)
    if floor:
        return "floor_failing"
    if vran and not vok:
        return "unverified"
    if reach_gap or not (fc and lc):
        return "incomplete"
    return "complete"


def test_certificate_standing_over_its_whole_truth_table():
    import itertools

    from Detective.converge import certificate_standing

    for bits in itertools.product((False, True), repeat=8):
        fc, lc, stale, vran, vok, admits, floor, fcaused = bits
        for reasons in _REASON_SETS:
            got = certificate_standing(
                fc,
                lc,
                stale,
                vran,
                vok,
                admits,
                floor_failing=floor,
                floor_caused=fcaused,
                cut_reasons=reasons,
            )
            assert got == _standing_oracle(*bits, reasons), (bits, reasons, got)


def test_final_banner_status_heads_over_its_branch_table():
    """The banner's head word for every branch the standing can take, a reach gap included."""
    import itertools
    import types

    from Detective.cli import _final_banner_status
    from Detective.converge import ConvergeResult

    failed = types.SimpleNamespace(ok=False, status="tests_failed", passed=0, failed=1, errors=0)
    for stale, cut, (gateable, reasons), floor, ver, axes in itertools.product(
        (False, True),
        (False, True),
        (
            (True, ()),
            (False, (_NR,)),
            (False, ("collection_incomplete",)),
            (False, (_NR, "budget_exhausted")),
        ),
        ((), ("t::x",)),
        (None, failed),
        (True, False),
    ):
        result = ConvergeResult(
            function="m.py::f",
            converged=axes,
            at_ceiling=True,
            initial_survivors=0,
            final_survivors=0,
            iterations=(),
            written_path=None,
            total_mutants=2,
            functionally_complete=axes,
            line_complete=axes,
            missing_lines=() if axes else (2,),
            stale_target=stale,
            budget_exhausted=cut,
            measurement_gateable=gateable,
            cut_reasons=reasons,
            floor_failing_tests=floor,
            verification=ver,
        )
        head = _final_banner_status(result).removeprefix("FINAL m.py::f: ")
        reach_gap = bool(reasons) and all(r == _NR for r in reasons)
        if stale:
            want = "⚠ STALE"
        elif cut:
            want = "⚠ CUT"
        elif not gateable and not reach_gap:
            want = "⚠ UNGATEABLE"
        elif floor:
            want = "⚠ FAILING NOW"
        elif ver is not None:
            want = "⚠ UNVERIFIED"
        elif axes and not reach_gap:
            want = "✓ COMPLETE"
        else:
            want = "Incomplete"
        assert head.startswith(want), (stale, cut, reasons, floor, ver, axes, head)
