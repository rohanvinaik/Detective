"""Detective's core converge/measure dataflow, modelled as an Apache Hamilton module.

READ-ONLY MODEL. Nothing here executes Detective: each function body is a placeholder (``...``-style
stand-in) and exists only so the DAG is derived from signatures. A node's NAME is the value it
produces; its PARAMETERS are the values it consumes. Names that match the real Detective symbols are
cited in each docstring as ``file:line`` (line numbers read at HEAD on 2026-12-28; they drift).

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
def profiling_result(
    target_file: str, target_function: str, project_root: str, two_sign: bool
) -> Any:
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
    survivors do NOT block it (an unproven 'no distinguishing input found' counts as done)."""
    raise NotImplementedError


@tag(seam="crosses", role="derive")
def redundant_tests(kill_relation: Any, proof_coverage: dict) -> tuple:
    """``minimize.redundant_2axis`` = all tests minus ``minimal_cover_2axis`` (minimize.py:198;
    converge.py:3128). Empty when kill_relation.standing != "full_matrix". CROSSES as
    ``ConvergeResult.redundant_tests`` (converge.py:3262). Consumer in Uroboros: none found."""
    raise NotImplementedError


@tag(seam="internal", role="derive")
def minimal_cover(kill_relation: Any, proof_coverage: dict) -> set:
    """``minimize.minimal_cover_2axis`` (minimize.py:173; converge.py:3129, audit.py:1266). GREEDY set
    cover, largest immediate gain, ties to smallest test id. Its own docstring: 'It is NOT the smallest
    such set'. The SET stays in-process; only its LENGTH crosses."""
    raise NotImplementedError


@tag(seam="crosses", role="derive")
def minimal_test_count(minimal_cover: set) -> int:
    """``len(minimal_cover_2axis(...))`` or None (converge.py:3264). A GREEDY cardinality, not a
    minimum. CROSSES. Uroboros reads it as σ (uroboros/harness/sigma.py:189, 325)."""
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
    cover_standing: str,
    function_basis: Any,
) -> Any:
    """``converge.ConvergeResult`` (converge.py:416; built converge.py:3231). ``cli._run_converge`` emits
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


@tag(seam="internal", role="orphan", orphan="true")
def coverage_by_test(kill_relation: Any) -> dict:
    """``minimize.coverage_by_test`` (minimize.py:27). Production callers: ``minimal_cover`` and
    ``redundant_tests`` (1-axis), both unused in production. Live consumers: tests only."""
    raise NotImplementedError


@tag(seam="internal", role="orphan", orphan="true")
def minimal_cover_1axis(coverage_by_test: dict) -> set:
    """``minimize.minimal_cover`` (minimize.py:36; GREEDY). Zero production callers (Serena: references
    are ``redundant_tests`` in minimize.py and tests/test_minimize_native.py only). Superseded by
    ``minimal_cover_2axis``. A spec that assumed this was the live exact minimum named a dead greedy."""
    raise NotImplementedError


@tag(seam="internal", role="orphan", orphan="true")
def redundant_tests_1axis(coverage_by_test: dict, minimal_cover_1axis: set) -> set:
    """``minimize.redundant_tests`` (minimize.py:146). Zero production callers."""
    raise NotImplementedError


@tag(seam="internal", role="derive")
def needed_candidates(kill_relation: Any, proof_coverage: dict, redundant_tests: tuple) -> set:
    """``minimize.needed_candidates`` (minimize.py:208; greedy over the candidates only). Called from
    audit.py:1478 (``_removal_needs``), i.e. the ``audit``/suite-edit verb, not converge. Not part of the
    converge seam."""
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
        used_by = sorted(m for m, x in nodes.items() if name in (x.required_dependencies | x.optional_dependencies))
        print(f"{name:28} {t.get('seam','-'):9} {t.get('role','-'):8} {used_by}")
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
