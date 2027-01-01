"""Detective's core converge/measure dataflow, modelled as an Apache Hamilton module.

READ-ONLY MODEL. Nothing here executes Detective: each function body is a placeholder (``...``-style
stand-in) and exists only so the DAG is derived from signatures. A node's NAME is the value it
produces; its PARAMETERS are the values it consumes. Names that match the real Detective symbols are
cited in each docstring as ``file:line`` (line numbers read at HEAD ``bd3c5d8`` on 2026-12-29; they drift).

Tags (``@tag``):
  seam     "crosses"   the value is reachable in ``converge --json`` (``asdict(ConvergeResult)`` plus the
                       declared ``survivor_report`` and ``decision`` keys, cli.py:12170-12176)
           "internal"  stays inside Detective's process
           "other"     a different verb's output (``diagnose --json``), not the converge seam
  role     "input" | "measure" | "derive" | "emit" | "consume" (Uroboros) | "orphan"
  orphan   "true" when the node has NO production consumer (only tests, or only an unread emission)

Run ``python detective_dataflow.py`` (with apache-hamilton installed) to print the node table, the
terminals and the orphans, and to write ``detective_dataflow.dot``.
"""

from __future__ import annotations

from typing import Any

from hamilton.function_modifiers import tag

# ---------------------------------------------------------------------------------------------
# INPUTS (external: Hamilton treats an unproduced parameter as an input)
#   target_file, target_function, project_root, two_sign, supplied_inputs
# ---------------------------------------------------------------------------------------------


# ===== MEASURE: Wesker runs the mutation universe against the suite ===========================


@tag(seam="internal", role="measure")
def profiling_result(target_file: str, target_function: str, project_root: str, two_sign: bool) -> Any:
    """Wesker ``ProfilingResult`` from ``engine.profile(..., full_matrix=True)`` (engine.py:1116; called
    from converge.py ``_converge_impl`` and audit.py:``audit_profile``). Carries the first-killer
    ``kill_matrix``, the per-test ``kill_relation`` (Wesker engine.py:711), line coverage, the mutant
    records and the cut flags. Never crosses the seam as such; derived values do."""
    raise NotImplementedError


@tag(seam="internal", role="measure")
def kill_matrix_first_killer(profiling_result: Any) -> dict:
    """``mutant -> [FIRST killing test]``: execution-order dependent, never read for who-kills-what
    (audit.py:924 docstring; minimize.py:70)."""
    raise NotImplementedError


@tag(seam="internal", role="measure")
def kill_relation_raw(profiling_result: Any) -> dict:
    """The engine's per-test relation, ``mutant -> {test: ...}`` (Wesker engine.py:711; read by
    engine.py:2825 and audit.py:924). Present only when profiled with ``full_matrix=True``."""
    raise NotImplementedError


@tag(seam="internal", role="measure")
def kill_relation_engine_standing(profiling_result: Any) -> str:
    """``kill_relation_standing`` as the engine names it ("complete"/partial/"absent"/...)."""
    raise NotImplementedError


@tag(seam="internal", role="measure")
def static_subsumed(profiling_result: Any) -> frozenset:
    """Wesker's ``static_subsumed`` mutant ids (``getattr(final_result, "static_subsumed", None) or {}``;
    an older engine reads as empty). A mutant statically subsumed by another is not a kill OBLIGATION. The
    HONEST universe = the kill matrix minus these (key ``"id: desc"`` -> id = ``key.split(": ", 1)[0]``).
    Read at converge.py:3179, 3187, 2749 and audit.py:1269, 1486 (slice 3 + completion, daefd0b)."""
    raise NotImplementedError


@tag(seam="crosses", role="derive")
def validity(profiling_result: Any) -> Any:
    """``validity.normalize_validity`` -> ``MeasurementValidity`` (validity.py). ``admits_certificate`` gates
    every certificate claim. Crosses as ``validity`` / ``measurement_gateable`` / ``cut_reasons``."""
    raise NotImplementedError


@tag(seam="internal", role="measure")
def proof_coverage(profiling_result: Any, validity: Any) -> dict:
    """``test -> [target lines it covers]`` on the ADMISSIBLE line basis (converge.py ~3090)."""
    raise NotImplementedError


@tag(seam="internal", role="derive")
def kill_relation(
    kill_relation_raw: dict,
    kill_relation_engine_standing: str,
    kill_matrix_first_killer: dict,
    validity: Any,
) -> Any:
    """``audit.kill_relation_of(result, main_admits)`` -> ``KillRelation(standing, matrix)`` (audit.py:924;
    called converge.py:3126, converge.py:2700, audit.py:1256, audit.py:1470). ``matrix`` is
    ``mutant -> every test that kills it`` and is non-empty only when standing == "full_matrix".
    CONSUMED IN-PROCESS: no ConvergeResult field holds it. It reaches the seam only through
    ``redundant_tests`` / ``minimal_test_count`` / ``cover_standing`` and (transposed) through
    ``function_basis.admitted[].discharged.mutation_dims``."""
    raise NotImplementedError


@tag(seam="crosses", role="derive")
def cover_standing(kill_relation: Any) -> str:
    """``KillRelation.standing`` -> ``ConvergeResult.cover_standing`` (converge.py:3265). Uroboros
    ``harness/sigma.py:324`` gates σ on it."""
    raise NotImplementedError


# ===== CLASSIFY: survivors -> verdicts (equivalence.py) =======================================


@tag(seam="internal", role="derive")
def survivor_report(profiling_result: Any, supplied_inputs: tuple, two_sign: bool) -> Any:
    """``engine.classify_survivors`` -> ``equivalence.SurvivorReport`` (engine.py:3563; called
    converge.py:2924, only when final survivors > 0 and the floor passes, else None). Rich internal
    object (killable/crash_class/candidate_equivalent/proven_equivalent/... partitions, search counts,
    notes). Only the declared projection ``survivor_report_payload`` crosses."""
    raise NotImplementedError


@tag(seam="crosses", role="emit")
def survivor_report_payload(survivor_report: Any) -> dict:
    """``cli._survivor_report_payload`` (cli.py:6133): {verdicts[{mutant_id, polarity, operator, mode,
    killable, witness{args, original, mutant, state_pins}}], unclassified, unclassified_signs}. NO other
    SurvivorReport field crosses. ``None`` when no report was produced."""
    raise NotImplementedError


# ===== DERIVE: the converge verdicts ==========================================================


@tag(seam="internal", role="derive")
def missing_lines(proof_coverage: dict, profiling_result: Any) -> tuple:
    """``minimize.missing_lines`` (minimize.py:272): executable target lines no test covers."""
    raise NotImplementedError


@tag(seam="crosses", role="derive")
def line_complete(missing_lines: tuple) -> bool:
    """``ConvergeResult.line_complete`` (converge.py:3240)."""
    raise NotImplementedError


@tag(seam="crosses", role="derive")
def functionally_complete(survivor_report: Any, profiling_result: Any, validity: Any) -> bool:
    """converge.py:2948. TRUE when no survivor is killable/unclassified/fenced; candidate-equivalent
    survivors do NOT block it (an unproven 'no distinguishing input found' counts as done). The FINAL value
    (converge.py:3132) also folds in ``validity.admits_certificate``."""
    raise NotImplementedError


@tag(seam="internal", role="derive")
def candidate_equivalent_present(survivor_report: Any) -> bool:
    """``bool(survivor_report is not None and survivor_report.candidate_equivalent)`` (converge.py:3296)."""
    raise NotImplementedError


@tag(seam="crosses", role="derive")
def completion_state(functionally_complete: bool, candidate_equivalent_present: bool) -> str:
    """``converge.completion_state`` (converge.py:2076; pure, pinned; slice 4 Task D). ``incomplete`` /
    ``unknown`` / ``complete``, read FROM ``functionally_complete`` (never re-derived). CROSSES as
    ``ConvergeResult.completion_state`` (converge.py:3317). REPORT-ONLY: its sole in-Detective consumer is
    ``banner_headline`` (cli.py:2125 ``_completeness_verdict``, cli.py:2389 ``_final_banner_status``), both
    guarded by ``result.complete``. ``complete`` / ``standing`` / ``basis_action`` / admission do NOT read it.
    ``unknown`` renders as the calm residue-first ``◦`` banner (bd3c5d8)."""
    raise NotImplementedError


@tag(seam="other", role="emit")
def banner_headline(converge_result: Any, completion_state: str) -> str:
    """The terminal consumer of ``completion_state``: ``cli._completeness_verdict`` (cli.py:2087, via
    ``_format_converge`` cli.py:2829) and ``cli._final_banner_status`` (cli.py:2258, via ``_final_banner``
    cli.py:2232). Text only; no gate, no exit code, no admission reads this."""
    raise NotImplementedError


@tag(seam="crosses", role="derive")
def redundant_tests(kill_relation: Any, proof_coverage: dict, static_subsumed: frozenset) -> tuple:
    """``minimize.redundant_2axis(matrix, lines, subsumed_ids=...)`` (minimize.py:204; converge.py:3176,
    2746; audit.py:1273). Daefd0b: every test with an obligation in the FULL matrix, minus the GREEDY
    two-axis cover (``minimal_cover_2axis``) taken over the HONEST matrix (``static_subsumed`` excluded), so
    a test whose only kills are subsumed mutants is redundant. Empty when kill_relation.standing !=
    "full_matrix". CROSSES as ``ConvergeResult.redundant_tests`` (converge.py:3328). It is the complement of
    the GREEDY cover, while ``minimal_test_count`` is the EXACT cover: they can still disagree (a logged
    slice-6 item). Consumer in Uroboros: none found."""
    raise NotImplementedError


@tag(seam="internal", role="derive")
def exact_cover(kill_relation: Any, proof_coverage: dict, static_subsumed: frozenset) -> tuple:
    """``minimize.exact_minimal_cover_2axis(matrix, lines, subsumed_ids, budget=20_000)`` -> ``(cover, exactness)``
    (minimize.py:159; converge.py:3184). The EXACT minimum two-axis cover over the honest universe (slice 3
    Task D). Its upper bound is the greedy ``minimal_cover_2axis`` over the honest matrix. ``exactness`` is
    ``"exact"`` or ``"bounded"`` (budget spent: the cover returned is the greedy upper bound). The cover SET stays
    in-process; only its length and the exactness cross. ``minimal_cover_2axis`` (minimize.py:133, GREEDY, "NOT
    the smallest such set") now backs only this upper bound, ``redundant_2axis``, ``needed_candidates`` and
    audit (audit.py:1273). Not run when kill_relation.standing != "full_matrix"."""
    raise NotImplementedError


@tag(seam="crosses", role="derive")
def minimal_test_count(exact_cover: tuple) -> int:
    """``None if minimal is None else len(minimal)`` (converge.py:3330): the EXACT minimum (or the greedy upper
    bound when bounded) cover size. CROSSES. Uroboros reads it as sigma-hat (harness/sigma.py), gated on
    ``cover_standing == "full_matrix"`` AND ``cover_exactness == "exact"`` (sigma.py:296-341)."""
    raise NotImplementedError


@tag(seam="crosses", role="derive")
def cover_exactness(exact_cover: tuple) -> str:
    """``ConvergeResult.cover_exactness`` (converge.py:490, set at 3333): ``"exact"`` | ``"bounded"`` | ``""``
    (no full-matrix cover). CROSSES. Uroboros reads it at sigma.py:196, 305-314, 341: ``bounded``/absent is
    ``bounded_cover``, not sigma."""
    raise NotImplementedError


@tag(seam="crosses", role="derive")
def function_basis(
    profiling_result: Any,
    validity: Any,
    survivor_report: Any,
    kill_relation: Any,
    proof_coverage: dict,
) -> Any:
    """``engine.function_basis(...)`` (engine.py:764; called converge.py:3224 with
    ``kill_matrix=_relation.matrix``). ``obligations.mutation_dims`` = the mutant universe;
    ``admitted[]`` = one BasisWitness per test with ``discharged.lines`` and ``discharged.mutation_dims``
    = THE MUTANTS THAT TEST KILLS (engine.py:855-868, only when kill_attribution == "full_matrix").
    So the per-test kill relation DOES cross the seam, transposed (test -> mutants), inside
    ``ConvergeResult.function_basis`` (converge.py:3295) -> ``asdict`` -> ``--json``. Verified on a live
    ``converge --json`` run. Uroboros reads only ``function_basis.obligations.mutation_dims``
    (uroboros/harness/residual.py:161); ``admitted[]`` has no consumer found."""
    raise NotImplementedError


@tag(seam="crosses", role="emit")
def converge_result(
    profiling_result: Any,
    validity: Any,
    survivor_report: Any,
    functionally_complete: bool,
    line_complete: bool,
    missing_lines: tuple,
    redundant_tests: tuple,
    minimal_test_count: int,
    cover_exactness: str,
    completion_state: str,
    cover_standing: str,
    function_basis: Any,
) -> Any:
    """``converge.ConvergeResult`` (converge.py:416; built converge.py:~3300). ``cli._run_converge`` emits
    ``asdict(result)`` (cli.py:12172)."""
    raise NotImplementedError


@tag(seam="crosses", role="emit")
def decision(converge_result: Any, survivor_report: Any) -> dict:
    """``cli._converge_decision`` -> ``_decision_payload`` (cli.py:12130; computed in the renderer layer,
    not in converge.py). Carries ``decision.state`` lists Uroboros reads."""
    raise NotImplementedError


@tag(seam="crosses", role="emit")
def json_payload(converge_result: Any, survivor_report_payload: dict, decision: dict) -> dict:
    """The ``--json`` object: ``{**asdict(result), "survivor_report": payload, "decision": decision}``
    (cli.py:12170-12176) via ``_emit_causes``."""
    raise NotImplementedError


# ===== CONSUME: Uroboros reads the seam =======================================================


@tag(seam="crosses", role="consume")
def sigma_reading(json_payload: dict) -> Any:
    """uroboros/harness/sigma.py:317 ``SigmaReading``: σ̂ = ``minimal_test_count`` iff
    ``cover_standing`` == "full_matrix" (``_sigma_gate``, sigma.py:296)."""
    raise NotImplementedError


@tag(seam="crosses", role="consume")
def two_sign_residual(json_payload: dict) -> Any:
    """uroboros/harness/residual.py: typed survivors from ``survivor_report`` + ``decision.state`` +
    ``function_basis.obligations.mutation_dims`` + ``policy_id``."""
    raise NotImplementedError


@tag(seam="crosses", role="consume")
def witness_facts(json_payload: dict) -> Any:
    """Slice 2 Task U: ``survivor_report.verdicts[].witness`` as the distinguishing fact."""
    raise NotImplementedError


# ===== ORPHAN BRANCHES: computed, but nothing on the converge path consumes them ==============


@tag(seam="other", role="derive")
def scope_map(profiling_result: Any) -> Any:
    """``scope.scope_from_profiling`` (scope.py:225). Called by ``engine.diagnose`` (engine.py:1693) and
    ``certify`` (certify.py:478). NOT on the converge path."""
    raise NotImplementedError


@tag(seam="other", role="orphan", orphan="true")
def sigma_proxy_teaching_set(scope_map: Any) -> int:
    """``len(load_bearing_tests)`` = number of DISTINCT TESTS that have killed anything (scope.py:258) -
    a count of killers, not a distinguishing-test cost. Emitted only by ``diagnose --json``
    (``asdict(scope)``, cli.py:13216). No renderer (``cli._format_scope`` prints distinctions_pinned and
    unspecified_dof, not this), no Uroboros reader, no converge reader. Live consumers: tests only
    (tests/test_scope_oracle.py, tests/test_scope_native.py)."""
    raise NotImplementedError


@tag(seam="other", role="orphan", orphan="true")
def load_bearing_tests(scope_map: Any) -> tuple:
    """``ScopeMap.load_bearing_tests`` (scope.py:268): emitted by ``diagnose --json``; no reader found."""
    raise NotImplementedError


@tag(seam="internal", role="derive")
def needed_candidates(
    kill_relation: Any, proof_coverage: dict, redundant_tests: tuple, static_subsumed: frozenset
) -> set:
    """``minimize.needed_candidates`` (minimize.py:222; greedy over the candidates only). Called from
    audit.py:1491 (``_removal_needs``) over the HONEST matrix (audit.py:1486-1488, daefd0b), i.e. the
    ``audit``/suite-edit verb, not converge. Not part of the converge seam."""
    raise NotImplementedError


if __name__ == "__main__":
    import sys
    import types

    from hamilton import driver

    module = sys.modules[__name__]
    dr = driver.Builder().with_modules(module).build()
    nodes = {n.name: n for n in dr.list_available_variables()}
    consumed = {d for n in nodes.values() for d in n.required_dependencies | n.optional_dependencies}
    print(f"{'node':28} {'seam':9} {'role':8} consumers")
    for name, n in sorted(nodes.items()):
        t = n.tags
        used_by = sorted(
            m for m, x in nodes.items() if name in (x.required_dependencies | x.optional_dependencies)
        )
        print(f"{name:28} {t.get('seam', '-'):9} {t.get('role', '-'):8} {used_by}")
    print("\nTERMINALS (no in-graph consumer):", sorted(n for n in nodes if n not in consumed))
    print("TAGGED ORPHANS:", sorted(n for n, x in nodes.items() if x.tags.get("orphan") == "true"))
    print("INPUTS:", sorted(d for d in consumed if d not in nodes))
    # DOT written directly from the derived edges (display_all_functions hung on this machine).
    colour = {"crosses": "lightblue", "internal": "white", "other": "khaki"}
    lines = ["digraph detective_dataflow {", "  rankdir=LR; node [shape=box, style=filled];"]
    for name, n in sorted(nodes.items()):
        if name not in {d for d in consumed if d not in nodes} and "seam" not in n.tags:
            continue
        orphan = n.tags.get("orphan") == "true"
        fill = "salmon" if orphan else colour.get(n.tags.get("seam", ""), "lightgrey")
        lines.append(f'  "{name}" [fillcolor={fill}];')
    for name, n in sorted(nodes.items()):
        for d in sorted(n.required_dependencies | n.optional_dependencies):
            lines.append(f'  "{d}" -> "{name}";')
    lines.append("}")
    open("detective_dataflow.dot", "w").write("\n".join(lines) + "\n")
