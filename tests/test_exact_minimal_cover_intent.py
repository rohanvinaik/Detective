"""Intent tests for the exact two-axis certificate cover (slice 3, Task D).

The spec is Uroboros docs/slices/03-sigma-and-selection.md. The defect: `minimal_test_count` was the
GREEDY two-axis cover size. A greedy cover is an upper bound on the certificate cost sigma(R), not
that cost (thesis section 5). The section 5 table makes the gap concrete: A detects {1,2,3,4}, B
{1,2,5}, C {3,4,6}. Greedy takes A first and lands on {A,B,C} (3); the minimum certificate is {B,C}
(sigma = 2). The honest universe (section 13) also excludes a kill obligation whose mutant Wesker
proved statically subsumed. Line obligations are unchanged by that exclusion.

Hand-written from the spec, not converged: `exact_minimal_cover_2axis` and `redundant_2axis` return
collections (ruling K5). The deletion proposal reads the same honest universe as the cover (slice 3
completion; the last section).
"""

from __future__ import annotations

import random
from dataclasses import asdict

from Detective.converge import ConvergeResult
from Detective.minimize import (
    exact_minimal_cover_2axis,
    minimal_cover_2axis,
    needed_candidates,
    redundant_2axis,
)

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


# ── the deletion proposal reads the same honest universe (slice 3 completion) ─────


def _tests_with_an_obligation(kill_matrix, line_coverage):
    """Every test the FULL relation names with a kill, or with at least one covered line."""
    killers = {test for tests in kill_matrix.values() for test in tests}
    owners = {test for test, lines in line_coverage.items() if lines}
    return killers | owners


def test_a_test_whose_only_kill_is_a_subsumed_mutant_is_proposed_for_deletion():
    cover, _ = exact_minimal_cover_2axis({**HONEST, **DEAD}, NO_LINES, frozenset({"M7_ggg"}))
    assert "D" not in cover  # sigma(R) never counted that obligation, and does not now
    assert redundant_2axis({**HONEST, **DEAD}, NO_LINES, frozenset({"M7_ggg"})) == {"D"}


def test_without_the_subsumed_marking_that_test_is_kept_for_its_mutant():
    assert redundant_2axis({**HONEST, **DEAD}, NO_LINES, NONE_SUBSUMED) == set()
    assert redundant_2axis({**HONEST, **DEAD}, NO_LINES) == set()


def test_a_subsumed_only_test_covering_a_line_no_kept_test_covers_is_not_redundant():
    assert redundant_2axis({**HONEST, **DEAD}, {"D": [9]}, frozenset({"M7_ggg"})) == set()


def test_a_subsumed_only_test_is_redundant_once_a_kept_test_covers_its_line():
    assert redundant_2axis({**HONEST, **DEAD}, {"A": [9], "D": [9]}, frozenset({"M7_ggg"})) == {"D"}


def test_the_subsumed_id_matches_the_whole_id_never_a_prefix():
    assert redundant_2axis({**HONEST, **DEAD}, NO_LINES, frozenset({"M7"})) == set()


def test_a_subsumed_id_that_names_no_mutant_changes_nothing():
    km = {"M1_aaa: a": ["A", "B"], "M2_bbb: c": ["A", "B"], "M3_ccc: e": ["B"]}
    assert redundant_2axis(km, NO_LINES) == {"A"}
    assert redundant_2axis(km, NO_LINES, frozenset({"ZZZ"})) == {"A"}


def test_an_empty_subsumed_set_gives_the_redundant_set_of_the_whole_matrix_as_before():
    """The regression guard: over random relations, with the empty set passed or not, the proposal is the
    universe minus the cover of the whole matrix, the formula it has always been."""
    rng = random.Random(54)
    for _ in range(300):
        tests = [f"t{j}" for j in range(rng.randint(1, 4))]
        mutants = [f"M{i}: d{i}" for i in range(rng.randint(0, 5))]
        matrix = {m: rng.sample(tests, rng.randint(0, len(tests))) for m in mutants}
        lines = {t: sorted(rng.sample([1, 2, 3], rng.randint(0, 3))) for t in tests}
        before = _tests_with_an_obligation(matrix, lines) - minimal_cover_2axis(matrix, lines)
        assert redundant_2axis(matrix, lines) == before
        assert redundant_2axis(matrix, lines, NONE_SUBSUMED) == before


def test_dropping_the_proposal_never_unkills_an_honest_mutant_or_uncovers_a_line():
    """Exhaustive over 3 tests x 3 mutants (the last one subsumed) and every line ownership of 2 lines: the
    proposed set, dropped, leaves every honest killed mutant killed and every covered line covered."""
    tests = ["t.py::a", "t.py::b", "t.py::c"]
    mutants = ["M0_x: d", "M1_y: d", "M2_z: d"]
    subsumed = frozenset({"M2_z"})
    checked = 0
    for bits in range(2 ** (len(tests) * len(mutants))):
        matrix = {
            m: [t for ti, t in enumerate(tests) if bits >> (mi * len(tests) + ti) & 1]
            for mi, m in enumerate(mutants)
        }
        for owners in range(4 ** len(tests)):
            lines = {
                t: [ln for li, ln in enumerate((1, 2)) if owners >> (2 * ti + li) & 1]
                for ti, t in enumerate(tests)
            }
            dropped = redundant_2axis(matrix, lines, subsumed)
            for mutant, killers in matrix.items():
                if mutant.split(": ", 1)[0] not in subsumed and killers:
                    assert set(killers) - dropped, (matrix, lines, dropped)
            for line in {ln for lns in lines.values() for ln in lns}:
                assert {t for t, lns in lines.items() if line in lns} - dropped, (matrix, lines, dropped)
            checked += 1
    assert checked == 512 * 64


def _random_relation(rng):
    """A seeded random kill matrix over keys "M<i>_x: d<i>" and random line ownership of up to three lines."""
    tests = [f"t{j}" for j in range(rng.randint(1, 4))]
    matrix = {
        f"M{i}_x: d{i}": rng.sample(tests, rng.randint(0, len(tests))) for i in range(rng.randint(0, 5))
    }
    lines = {t: sorted(rng.sample([1, 2, 3], rng.randint(0, 3))) for t in tests}
    return matrix, lines


def _random_subsumed(rng, matrix):
    return frozenset(key.split(": ", 1)[0] for key in matrix if rng.random() < 0.4)


def _honest(matrix, subsumed):
    return {key: tests for key, tests in matrix.items() if key.split(": ", 1)[0] not in subsumed}


def test_the_greedy_count_and_the_proposal_never_name_one_test_twice_over_the_honest_universe():
    rng = random.Random(29)
    for _ in range(300):
        matrix, lines = _random_relation(rng)
        subsumed = _random_subsumed(rng, matrix)
        honest = _honest(matrix, subsumed)
        cover = minimal_cover_2axis(honest, lines)
        assert cover.isdisjoint(redundant_2axis(matrix, lines, subsumed))
        assert cover <= _tests_with_an_obligation(honest, lines)


def test_deleting_the_whole_proposal_or_any_one_of_it_needs_nothing_over_the_honest_universe():
    rng = random.Random(30)
    for _ in range(300):
        matrix, lines = _random_relation(rng)
        subsumed = _random_subsumed(rng, matrix)
        honest = _honest(matrix, subsumed)
        proposed = redundant_2axis(matrix, lines, subsumed)
        assert needed_candidates(honest, lines, proposed) == set()
        for test in proposed:
            assert needed_candidates(honest, lines, {test}) == set()


def test_an_empty_subsumed_set_changes_neither_the_greedy_count_nor_the_need():
    rng = random.Random(31)
    for _ in range(300):
        matrix, lines = _random_relation(rng)
        candidates = {t for t in _tests_with_an_obligation(matrix, lines) if rng.random() < 0.5}
        honest = _honest(matrix, NONE_SUBSUMED)
        assert minimal_cover_2axis(honest, lines) == minimal_cover_2axis(matrix, lines)
        assert needed_candidates(honest, lines, candidates) == needed_candidates(matrix, lines, candidates)


def test_a_candidate_that_kills_only_a_subsumed_mutant_is_needed_only_over_the_full_matrix():
    full = {**HONEST, **DEAD}
    assert needed_candidates(full, NO_LINES, {"D"}) == {"D"}
    assert needed_candidates(_honest(full, frozenset({"M7_ggg"})), NO_LINES, {"D"}) == set()
