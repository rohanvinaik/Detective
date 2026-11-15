"""Intent tests for the audit headline's residual accounting (Detective #36).

The defect, reproduced in ONE session with both surfaces side by side on the same target:

    converge: ✓ COMPLETE (operator universe · modulo 3 crash-only value gaps)
    audit:    complete, modulo 3 unproven-equivalent
              · crash-only-equiv   3 survivor(s) — detected by crash; no value pins them

Zero of them were unproven-equivalent. The audit headline contradicted the itemised body two
lines beneath it, and contradicted converge's banner on the identical measurement — because
converge's banner had been taught the distinction and audit's had not.

WHY THE DISTINCTION IS LOAD-BEARING, not vocabulary. "Unproven-equivalent" means NO input
distinguishes the mutant, so there is nothing to go find and `detective flag` is the right
next action. "Crash-only" means an input DOES distinguish it, by crash — it is a value-
specification gap with a concrete witness. Labelling the second as the first sends the reader
hunting for an input that already exists, and tells them to flag a mutant that is not equivalent.

THE ARITHMETIC WAS THE TRAP. `crash_only_equivalent` was a SUB-COUNT of `candidate_equivalent`, so the
truly-unproven residual was their DIFFERENCE. Since B-classes (KNOWABILITY §10: observed kills, proven
equivalences and unresolved candidates are recorded separately; the founder's partition, 2026-11-14) the
crash class is its OWN term (`crash_class`) and the audit's `candidate_equivalent` holds the unresolved
candidates alone, so the headline reads two populations and subtracts nothing. The expectations below were
re-stated in those terms by B-classes; the `inconsistent` state, which only a sub-count could reach, is gone.
"""

from __future__ import annotations

from Detective.cli import audit_headline_verdict


def test_all_survivors_crash_only_is_never_called_unproven():
    """The exact field case: no candidate, 3 in the crash class."""
    assert audit_headline_verdict(True, 0, 3) == "complete_modulo_crash_only"


def test_all_survivors_unproven_keeps_the_original_wording():
    """The fix must not overcorrect: a genuinely unproven residual is still unproven."""
    assert audit_headline_verdict(True, 3, 0) == "complete_modulo_unproven"


def test_a_mixed_population_names_both():
    """3 candidates beside 2 in the crash class: two populations, both named, nothing subtracted."""
    assert audit_headline_verdict(True, 3, 2) == "complete_modulo_both"


def test_no_survivors_is_plainly_complete():
    """The default universe keeps existing callers complete until emptiness is established."""
    assert audit_headline_verdict(True, 0, 0) == "complete"


def test_an_incomplete_suite_is_incomplete_whatever_the_residuals():
    """Residual accounting must not promote a suite with real gaps."""
    assert audit_headline_verdict(False, 0, 0) == "incomplete"
    assert audit_headline_verdict(False, 3, 2) == "incomplete"


def test_a_crash_count_larger_than_the_candidates_is_no_longer_inconsistent():
    """Separate populations (B-classes): more crash-class mutants than candidates is an ordinary residual,
    never the "modulo -2 unproven-equivalent" a sub-count's subtraction could render."""
    assert audit_headline_verdict(True, 1, 3) == "complete_modulo_both"


def test_each_shape_stays_distinguishable():
    """Six meanings, six codes. Collapsing any two puts the wrong next action in the report."""
    shapes = {
        audit_headline_verdict(False, 0, 0),
        audit_headline_verdict(True, 0, 0),
        audit_headline_verdict(True, 3, 0),
        audit_headline_verdict(True, 0, 3),
        audit_headline_verdict(True, 3, 2),
        audit_headline_verdict(True, 0, 0, 0),
    }
    assert len(shapes) == 6


# --------------------------------------------------------------------------------------
# An empty universe certifies nothing (Wesker #13, cut-result invariant)
# --------------------------------------------------------------------------------------


def test_zero_mutants_is_not_a_certificate():
    """MEASURED: `noop()` — no mutable behaviour, one test covering it — printed

        src/z.py::noop — audit · 1 test(s) · 0/0 value-pinned · 100.0% killed · complete

    the strongest headline the tool emits, over a measurement that never happened.
    `mutant_complete` is vacuously true on an empty universe and `kill_pct` was an explicit
    `else 100.0`. Its code is the empty denominator's one spelling, `none_scored` (B-classes).
    """
    assert audit_headline_verdict(True, 0, 0, 0) == "none_scored"


def test_a_line_gap_still_outranks_an_empty_universe():
    """A zero-mutant function can still have an uncovered line — a real gap on a DIFFERENT
    axis, which must keep its own name rather than be absorbed into "nothing measured"."""
    assert audit_headline_verdict(False, 0, 0, 0) == "incomplete"


def test_a_real_universe_is_unaffected():
    """The guard must key on the universe being EMPTY, not on any count being zero — a
    function with 27 mutants and no residuals is plainly complete."""
    assert audit_headline_verdict(True, 0, 0, 27) == "complete"
    assert audit_headline_verdict(True, 0, 3, 27) == "complete_modulo_crash_only"


def test_the_default_keeps_existing_callers_honest():
    """The parameter defaults to a NON-empty universe: a caller that does not thread the
    count must not silently acquire the refusal, because it has not established the fact."""
    assert audit_headline_verdict(True, 0, 0) == "complete"
