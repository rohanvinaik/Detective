"""Intent tests for the exact two-axis certificate cover (slice 3, Task D).

The spec is Uroboros docs/slices/03-sigma-and-selection.md. The defect: `minimal_test_count` was the
GREEDY two-axis cover size. A greedy cover is an upper bound on the certificate cost sigma(R), not
that cost (thesis section 5). The section 5 table makes the gap concrete: A detects {1,2,3,4}, B
{1,2,5}, C {3,4,6}. Greedy takes A first and lands on {A,B,C} (3); the minimum certificate is {B,C}
(sigma = 2). The honest universe (section 13) also excludes a kill obligation whose mutant Wesker
proved statically subsumed. Line obligations are unchanged by that exclusion.

Hand-written from the spec, not converged: `exact_minimal_cover_2axis` returns a collection (ruling K5).
"""

from __future__ import annotations

from dataclasses import asdict

from Detective.converge import ConvergeResult
from Detective.minimize import exact_minimal_cover_2axis, minimal_cover_2axis

# The section 5 relation as the spec states it: obligation -> the tests that kill it.
SECTION_5 = {
    "1": ["A", "B"],
    "2": ["A", "B"],
    "3": ["A", "C"],
    "4": ["A", "C"],
    "5": ["B"],
    "6": ["C"],
}
NO_LINES: dict[str, list[int]] = {}
NONE_SUBSUMED: frozenset[str] = frozenset()

# Kill-matrix keys are Wesker descriptions, "mutant_id: desc", so the id bridge is exercised on real keys.
HONEST = {
    "M1_aaa: a -> b": ["A", "B"],
    "M2_bbb: c -> d": ["A", "B"],
    "M3_ccc: e -> f": ["A", "C"],
    "M4_ddd: g -> h": ["A", "C"],
    "M5_eee: i -> j": ["B"],
    "M6_fff: k -> l": ["C"],
}
# A mutant only test D kills. Left as an obligation, it forces D into the cover.
DEAD = {"M7_ggg: m -> n": ["D"]}


def _covers_every_kill_and_line(cover, kill_matrix, line_coverage):
    every_kill_hit = all(any(test in cover for test in tests) for tests in kill_matrix.values())
    needed_lines = {line for lines in line_coverage.values() for line in lines}
    hit_lines = {line for test in cover for line in line_coverage.get(test, [])}
    return every_kill_hit and needed_lines <= hit_lines


# ── the section 5 pin ─────────────────────────────────────────────


def test_section_5_exact_certificate_is_B_and_C_of_size_two():
    cover, standing = exact_minimal_cover_2axis(SECTION_5, NO_LINES, NONE_SUBSUMED)
    assert cover == {"B", "C"}
    assert len(cover) == 2
    assert standing == "exact"


def test_section_5_greedy_cover_is_three_the_gap_task_d_closes():
    assert minimal_cover_2axis(SECTION_5, NO_LINES) == {"A", "B", "C"}
    assert len(minimal_cover_2axis(SECTION_5, NO_LINES)) == 3


def test_exact_cover_does_not_depend_on_the_order_the_matrix_lists_things():
    reordered = {key: list(reversed(tests)) for key, tests in reversed(list(SECTION_5.items()))}
    assert exact_minimal_cover_2axis(reordered, NO_LINES, NONE_SUBSUMED) == ({"B", "C"}, "exact")


# ── both axes: kills and lines together ───────────────────────────


def test_both_axes_a_line_forces_a_test_the_kill_axis_alone_would_not_pick():
    kills = {"m1": ["T1", "T2"], "m2": ["T1"]}
    # The kill axis alone: T1 kills both mutants, so the minimum is {T1}.
    assert exact_minimal_cover_2axis(kills, NO_LINES, NONE_SUBSUMED) == ({"T1"}, "exact")
    # Line 10 is covered only by T2, so the two-axis certificate must add T2.
    lines = {"T2": [10]}
    cover, standing = exact_minimal_cover_2axis(kills, lines, NONE_SUBSUMED)
    assert cover == {"T1", "T2"}
    assert standing == "exact"
    assert _covers_every_kill_and_line(cover, kills, lines)


# ── the honest universe (section 13) ──────────────────────────────


def test_adding_a_subsumed_mutant_does_not_change_the_cover():
    base = exact_minimal_cover_2axis(HONEST, NO_LINES, NONE_SUBSUMED)
    with_dead = exact_minimal_cover_2axis({**HONEST, **DEAD}, NO_LINES, frozenset({"M7_ggg"}))
    assert base == ({"B", "C"}, "exact")
    assert with_dead == base


def test_without_the_subsumed_marking_the_dead_mutant_forces_its_test_in():
    cover, standing = exact_minimal_cover_2axis({**HONEST, **DEAD}, NO_LINES, NONE_SUBSUMED)
    assert cover == {"B", "C", "D"}
    assert standing == "exact"


def test_excluding_a_subsumed_mutant_drops_the_cover_size_it_forced():
    assert len(exact_minimal_cover_2axis({**HONEST, **DEAD}, NO_LINES, NONE_SUBSUMED)[0]) == 3
    assert len(exact_minimal_cover_2axis({**HONEST, **DEAD}, NO_LINES, frozenset({"M7_ggg"}))[0]) == 2


def test_the_id_bridge_matches_the_whole_id_never_a_prefix():
    # "M1" is a prefix of "M1_aaa", not its id, so the obligation is not excluded and A stays needed.
    cover, _ = exact_minimal_cover_2axis({"M1_aaa: a": ["A"]}, NO_LINES, frozenset({"M1"}))
    assert cover == {"A"}


def test_subsumption_leaves_line_obligations_unchanged():
    km = {"M1_aaa: a": ["A"]}
    lines = {"B": [5]}
    assert exact_minimal_cover_2axis(km, lines, frozenset({"M1_aaa"})) == ({"B"}, "exact")
    assert exact_minimal_cover_2axis(km, lines, NONE_SUBSUMED) == ({"A", "B"}, "exact")


def test_when_every_kill_is_subsumed_and_no_line_is_covered_the_cover_is_empty():
    assert exact_minimal_cover_2axis({"M1_aaa: a": ["A"]}, NO_LINES, frozenset({"M1_aaa"})) == (
        set(),
        "exact",
    )


# ── exactness standing under the budget ───────────────────────────


def test_exact_when_the_search_settles_within_budget():
    # Subsets are examined in order (A,B), (A,C), (B,C): three of them settle it.
    assert exact_minimal_cover_2axis(SECTION_5, NO_LINES, NONE_SUBSUMED, budget=3) == ({"B", "C"}, "exact")


def test_bounded_when_the_budget_is_spent_before_the_minimum_is_proven():
    # Budget 2 covers (A,B) and (A,C); proving (B,C) needs a third subset, so the greedy bound returns.
    assert exact_minimal_cover_2axis(SECTION_5, NO_LINES, NONE_SUBSUMED, budget=2) == (
        {"A", "B", "C"},
        "bounded",
    )


def test_bounded_with_no_budget_returns_the_greedy_upper_bound():
    assert exact_minimal_cover_2axis(SECTION_5, NO_LINES, NONE_SUBSUMED, budget=0) == (
        {"A", "B", "C"},
        "bounded",
    )


def test_exact_without_examining_any_subset_when_the_counting_bound_meets_the_greedy_cover():
    # One test, one obligation: the greedy cover (1) equals the counting bound (1), so none is examined.
    assert exact_minimal_cover_2axis({"m1": ["ta"]}, NO_LINES, NONE_SUBSUMED, budget=0) == ({"ta"}, "exact")


def test_empty_relation_is_the_empty_exact_cover():
    assert exact_minimal_cover_2axis({}, {}, NONE_SUBSUMED) == (set(), "exact")
    assert exact_minimal_cover_2axis({}, {}, NONE_SUBSUMED, budget=0) == (set(), "exact")


# ── the declared field that carries the standing to the payload ───


def test_converge_result_declares_cover_exactness_empty_by_default_and_emits_it():
    base = {
        "function": "f",
        "converged": True,
        "at_ceiling": False,
        "initial_survivors": 0,
        "final_survivors": 0,
        "iterations": (),
        "written_path": None,
    }
    assert ConvergeResult(**base).cover_exactness == ""
    assert asdict(ConvergeResult(**base))["cover_exactness"] == ""
    assert asdict(ConvergeResult(**base, cover_exactness="bounded"))["cover_exactness"] == "bounded"
