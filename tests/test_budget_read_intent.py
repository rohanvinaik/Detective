"""Intent tests for the paired budget read on `verify-rewrite --budget` (DETERMINISTIC_SICP §7 /
§14.3 slice 7).

What the read is FOR, stated from intent:

- efficiency is a DETERMINISTIC budget in OPCODES, never wall-clock, and every number says so;
- the two-ledger law holds twice: the preservation verdict owns validity (a rewrite the gate did
  not pass is INADMISSIBLE whatever its counts), and every ladder input is compared arm-to-arm —
  a disagreement there is a distinguishing input the gate missed, reported, never averaged away;
- a shape the instrument cannot ladder honestly — an unannotated parameter, a bare `list`, no
  parameters, a method, an interpreter without sys.monitoring — reads UNMEASURABLE with the reason,
  never a guessed number; and a PRESERVED rewrite whose payoff could not be measured exits 3;
- through the real command path, the `--budget` block rides beneath the verdict and the JSON
  carries the same read.
"""

from __future__ import annotations

import argparse
import json
import sys
import textwrap

import pytest

from Detective.budget import (
    LADDER,
    PairedBudgetRead,
    budget_exit_cause,
    ladder_kinds,
    paired_budget_read,
)
from Detective.cli import _format_budget_block, _run_verify_rewrite
from Detective.exits import exit_code, rewrite_exit_cause
from Detective.rewrite import make_receipt, verify_rewrite_exit

HAS_MONITORING = hasattr(sys, "monitoring")

# ---------------------------------------------------------------- ladder_kinds (pure)


@pytest.mark.parametrize(
    "annotations, expected",
    [
        (("list[int]",), ("list[int]",)),
        (("int", "str"), ("int", "str")),
        (("dict[str, int]",), ("dict[str,int]",)),  # spaces are not a different annotation
        (("set[int]", "list[str]"), ("set[int]", "list[str]")),
        (("list",), None),  # a bare list has no element kind — never guessed
        (("Foo",), None),
        (("",), None),  # unannotated
        (("list[int]", ""), None),  # one unannotated parameter refuses the whole ladder
        ((), None),  # nothing to scale
    ],
)
def test_ladder_kinds_exact_or_refuse(annotations, expected) -> None:
    assert ladder_kinds(annotations) == expected


# ---------------------------------------------------------------- budget_exit_cause (pure)
#
# B-exit (build-to-the-thesis design.md §6, the `1` row "an unmeasurable --budget payoff"; ledger entry
# 136, founder 2026-11-14: "Correct"): an unmeasurable payoff under a PRESERVED verdict is a typed refusal
# of the budget claim, 1 — it used to move the 0 to 3. Every other verdict's own cause decides.

_VERDICTS = ("PRESERVED", "CHANGED", "UNREVIEWED", "INVALID_RECEIPT", "STALE_RECEIPT", "ABSTAIN")


@pytest.mark.parametrize("verdict", _VERDICTS)
@pytest.mark.parametrize("disposition", ["refund", "parity", "regression", "unmeasurable", "inadmissible"])
def test_budget_cause_only_moves_a_preserved_zero_to_one(verdict, disposition) -> None:
    causes = [rewrite_exit_cause(verdict, "")]
    if cause := budget_exit_cause(verdict, disposition):
        causes.append(cause)
    expected = (
        1 if (verdict == "PRESERVED" and disposition == "unmeasurable") else verify_rewrite_exit(verdict)
    )
    assert exit_code(causes) == expected


def test_budget_cause_never_invents_a_pass_or_a_gap() -> None:
    for disposition in ("refund", "parity", "regression", "inadmissible", "junk"):
        assert budget_exit_cause("PRESERVED", disposition) == ""
        assert budget_exit_cause("CHANGED", disposition) == ""
    # a determined negative or a precondition outranks the budget's silence: no cause is added under it
    assert budget_exit_cause("CHANGED", "unmeasurable") == ""
    assert budget_exit_cause("INVALID_RECEIPT", "unmeasurable") == ""
    assert budget_exit_cause("PRESERVED", "unmeasurable") == "budget_unmeasurable"


# ---------------------------------------------------------------- paired_budget_read (the instrument)


def _dupes_naive(xs: list) -> list:
    out = []
    for i, a in enumerate(xs):
        for b in xs[i + 1 :]:
            if a == b and a not in out:
                out.append(a)
    return out


def _dupes_seen(xs: list) -> list:
    seen: set = set()
    dup: set = set()
    out = []
    for a in xs:
        if a in seen and a not in dup:
            dup.add(a)
            out.append(a)
        seen.add(a)
    return out


def _dupes_wrong(xs: list) -> list:
    # A different answer on every ladder input with ≥2 duplicates: the same duplicates, reversed.
    # (A first draft used `sorted(set(...))`, which on the ladder's `i % 7` inputs is IDENTICAL to
    # the honest answer — measured while writing this fixture, not assumed.)
    return _dupes_seen(xs)[::-1]


def test_a_known_refund_is_rederived_or_the_counter_declines_honestly() -> None:
    read = paired_budget_read(_dupes_naive, _dupes_seen, ("list[int]",), gate_preserved=True)
    assert read.unit == "opcodes"
    if HAS_MONITORING:
        assert read.sizes == LADDER
        assert (read.incumbent_class, read.candidate_class) == ("quadratic_plus", "linear")
        assert read.verdict == "refund" and read.disposition == "refund" and read.delta_zero
        assert 0 < read.ratio_at_top < 1
    else:
        assert read.sizes == ()
        assert read.disposition == "unmeasurable" and "sys.monitoring" in read.note


def test_the_gate_owns_validity_a_failed_gate_is_inadmissible_whatever_the_counts() -> None:
    read = paired_budget_read(_dupes_naive, _dupes_seen, ("list[int]",), gate_preserved=False)
    assert read.delta_zero is False and read.disposition == "inadmissible"


def test_a_ladder_disagreement_is_reported_not_averaged_away() -> None:
    read = paired_budget_read(_dupes_seen, _dupes_wrong, ("list[int]",), gate_preserved=True)
    if HAS_MONITORING:
        assert read.delta_zero is False and read.disposition == "inadmissible"
        assert "old ≠ new at ladder size" in read.note
    else:
        assert read.disposition in ("inadmissible", "unmeasurable")


def test_no_honest_ladder_reads_unmeasurable_with_the_remedy() -> None:
    read = paired_budget_read(_dupes_naive, _dupes_seen, None, gate_preserved=True)
    assert read.sizes == () and read.disposition == "unmeasurable"
    assert "annotate" in read.note and "--budget" in read.note


def test_the_block_prints_opcodes_never_cost() -> None:
    read = PairedBudgetRead(
        (16, 32), (100, 400), (50, 100), "quadratic_plus", "linear", 0.25, True, "refund", "refund"
    )
    text = _format_budget_block(read)
    assert "opcodes" in text and "cost" not in text.lower()
    assert "refund" in text and "0.250" in text and "quadratic_plus" in text
    unmeasurable = PairedBudgetRead(
        (), (), (), "unmeasurable", "unmeasurable", 0.0, True, "unmeasurable", "unmeasurable", note="why"
    )
    assert "exits 3" in _format_budget_block(unmeasurable) and "why" in _format_budget_block(unmeasurable)


# ---------------------------------------------------------------- through the command path

_NAIVE = textwrap.dedent(
    """
    def dupes(xs: list[int]) -> list:
        out = []
        for i, a in enumerate(xs):
            for b in xs[i + 1:]:
                if a == b and a not in out:
                    out.append(a)
        return out
    """
)
_SEEN = textwrap.dedent(
    """
    def dupes(xs: list[int]) -> list:
        seen = set()
        dup = set()
        out = []
        for a in xs:
            if a in seen and a not in dup:
                dup.add(a)
                out.append(a)
            seen.add(a)
        return out
    """
)


def test_verify_rewrite_budget_rides_beneath_the_verdict(tmp_path, capsys) -> None:
    root = tmp_path
    (root / "calc.py").write_text(_NAIVE, encoding="utf-8")
    receipt = make_receipt("calc.py", "dupes", str(root))
    receipt_path = root / "dupes.receipt.json"
    receipt_path.write_text(receipt.to_json(), encoding="utf-8")
    (root / "calc.py").write_text(_SEEN, encoding="utf-8")

    args = argparse.Namespace(
        receipt_path=str(receipt_path),
        target="calc.py::dupes",
        project_root=str(root),
        json=True,
        learn=False,
        budget=True,
    )
    code = _run_verify_rewrite(args, "calc.py", "dupes")
    payload = json.loads(capsys.readouterr().out)
    assert "budget" in payload and payload["budget"]["unit"] == "opcodes"
    # The exit is the verify verdict's own cause, joined by `budget_unmeasurable` (1) only for PRESERVED +
    # unmeasurable (B-exit, entry 136).
    causes = [rewrite_exit_cause(payload["verdict"], payload.get("reason", ""))]
    if cause := budget_exit_cause(payload["verdict"], payload["budget"]["disposition"]):
        causes.append(cause)
    assert payload["exit_code"] == code == exit_code(causes)
    if HAS_MONITORING and payload["verdict"] == "PRESERVED":
        assert payload["budget"]["disposition"] == "refund"
        assert (payload["budget"]["incumbent_class"], payload["budget"]["candidate_class"]) == (
            "quadratic_plus",
            "linear",
        )
    if not HAS_MONITORING and payload["verdict"] == "PRESERVED":
        assert payload["exit_code"] == 1 and payload["budget"]["disposition"] == "unmeasurable"


def test_verify_rewrite_budget_on_an_unannotated_function_is_unmeasurable(tmp_path, capsys) -> None:
    root = tmp_path
    (root / "calc.py").write_text(_NAIVE.replace("xs: list[int]", "xs"), encoding="utf-8")
    receipt = make_receipt("calc.py", "dupes", str(root))
    receipt_path = root / "dupes.receipt.json"
    receipt_path.write_text(receipt.to_json(), encoding="utf-8")
    (root / "calc.py").write_text(_SEEN.replace("xs: list[int]", "xs"), encoding="utf-8")
    args = argparse.Namespace(
        receipt_path=str(receipt_path),
        target="calc.py::dupes",
        project_root=str(root),
        json=True,
        learn=False,
        budget=True,
    )
    code = _run_verify_rewrite(args, "calc.py", "dupes")
    payload = json.loads(capsys.readouterr().out)
    # The ladder's absence is always NAMED. The disposition is "unmeasurable" only when the gate
    # passed; under any other verdict the two-ledger law says INADMISSIBLE — the gate owns validity,
    # and a payoff that could not be read is moot beneath a rewrite that did not pass.
    assert "annotate" in payload["budget"]["note"]
    if payload["verdict"] == "PRESERVED":
        # B-exit (entry 136): an unmeasurable payoff is a typed refusal of the budget claim, 1 (was 3).
        assert payload["budget"]["disposition"] == "unmeasurable" and code == 1
    else:
        assert payload["budget"]["disposition"] == "inadmissible"
        assert code == verify_rewrite_exit(payload["verdict"], payload.get("reason", ""))


def test_count_opcodes_thread_attribution() -> None:
    """B01/W#32: count_opcodes monitors only the calling thread, ignoring background threads."""
    import threading

    from Detective.budget import count_opcodes

    def busy_worker(stop_ev):
        while not stop_ev.is_set():
            _ = 1 + 1

    def target(n):
        s = 0
        for i in range(n):
            s += i
        return s

    stop_event = threading.Event()
    bg_thread = threading.Thread(target=busy_worker, args=(stop_event,))
    bg_thread.start()
    try:
        c1 = count_opcodes(target, (100,))
        c2 = count_opcodes(target, (100,))
        assert c1 is not None and c2 is not None
        # In a deterministic loop without background contamination, opcode counts match exactly
        assert c1 == c2
    finally:
        stop_event.set()
        bg_thread.join()


def test_paired_budget_read_failed_outcome_markers_do_not_equal_zero_delta() -> None:
    """B01/D#80: two failing/blocked outcomes are never evidence of zero behavior delta."""

    def crash_a(xs: list[int]) -> int:
        raise ValueError("failure A")

    def crash_b(xs: list[int]) -> int:
        raise ValueError("failure B")

    read = paired_budget_read(crash_a, crash_b, ("list[int]",), gate_preserved=True, ladder=(16, 32, 64))
    # Two raising functions must not be accepted as delta_zero=True
    assert not read.delta_zero
    assert read.disposition == "inadmissible"
    assert "unresolved or raised outcome" in read.note or "old ≠ new" in read.note


def test_paired_budget_read_distinguishes_arm_failure_from_counter_unavailable() -> None:
    """B01/D#80: arm failure note is distinct from counter unavailable."""

    def raising_arm(xs: list[int]) -> int:
        raise RuntimeError("boom")

    def working_arm(xs: list[int]) -> int:
        return len(xs)

    read = paired_budget_read(
        raising_arm, working_arm, ("list[int]",), gate_preserved=True, ladder=(16, 32, 64)
    )
    assert not read.delta_zero
    assert read.verdict == "unmeasurable"
    assert "arm raised or could not be monitored" in read.note


def test_count_opcodes_helper_call_boundary() -> None:
    """B01/EXP-DS-003: count_opcodes includes helper instructions when include_helpers=True."""
    from Detective.budget import count_opcodes

    def helper(x: int) -> int:
        y = x * 2
        z = y + 1
        return z

    def caller_with_helper(n: int) -> int:
        total = 0
        for i in range(n):
            total += helper(i)
        return total

    def caller_standalone(n: int) -> int:
        total = 0
        for i in range(n):
            total += i
        return total

    c_standalone = count_opcodes(caller_standalone, (10,), include_helpers=False)
    c_helpers = count_opcodes(caller_with_helper, (10,), include_helpers=True)
    if HAS_MONITORING:
        assert c_standalone is not None
        assert c_helpers is not None
        assert c_helpers > c_standalone


def test_count_opcodes_crashed_arm_returns_none() -> None:
    """B01/EXP-DS-003: arm exception returns None rather than an invalid count."""
    from Detective.budget import count_opcodes

    def crashing_arm() -> None:
        raise ValueError("error in target")

    assert count_opcodes(crashing_arm, ()) is None
