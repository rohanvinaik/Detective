"""Slice 4 Task D: the three-valued verdict keeps the candidate-equivalent residue UNKNOWN.

THE DEFECT. ``converge.functionally_complete`` is a boolean whose conjunction leaves candidate-equivalent
survivors out. A run whose only survivors are candidate-equivalent (no input distinguishes them,
equivalence not proven) therefore reads as complete. The unknown collapses into "done".

THE WARRANT. Slice 4 spec, Task D1 as refined by the coordinator on 2026-12-29 (Uroboros
``docs/slices/04-unknown-preserved.md``): ``completion_state`` is read from ``functionally_complete``
and ``candidate_equivalent``. It returns ``"incomplete"`` when not functionally_complete; otherwise
``"unknown"`` when a candidate-equivalent survivor remains; otherwise ``"complete"``.

These cases are written from that intent, not read off the function body. The converged pin is a
characterization: only tests written from intent catch a wrong decision pinned wrong.
"""

import inspect
from itertools import product

from Detective.converge import completion_state


def test_a_run_that_is_not_functionally_complete_is_incomplete() -> None:
    assert completion_state(functionally_complete=False, candidate_equivalent=False) == "incomplete"


def test_an_open_gap_outranks_the_candidate_equivalent_residue() -> None:
    # A gap or a forced refusal is the stronger claim: "incomplete" wins over "unknown".
    assert completion_state(functionally_complete=False, candidate_equivalent=True) == "incomplete"


def test_candidate_equivalent_only_is_unknown_never_complete() -> None:
    # The defect itself: functionally_complete holds, and the only survivors left are candidate-equivalent.
    assert completion_state(functionally_complete=True, candidate_equivalent=True) == "unknown"


def test_functionally_complete_with_no_candidate_equivalent_is_complete() -> None:
    assert completion_state(functionally_complete=True, candidate_equivalent=False) == "complete"


def test_the_verdict_is_total_over_all_four_combinations() -> None:
    expected = {
        (False, False): "incomplete",
        (False, True): "incomplete",
        (True, False): "complete",
        (True, True): "unknown",
    }
    for functionally, candidate in product((False, True), repeat=2):
        assert completion_state(functionally, candidate) == expected[(functionally, candidate)]


def test_only_the_two_refinement_inputs_exist() -> None:
    # Crash-only and the other partition members are not inputs: functionally_complete already reads them.
    assert list(inspect.signature(completion_state).parameters) == [
        "functionally_complete",
        "candidate_equivalent",
    ]
