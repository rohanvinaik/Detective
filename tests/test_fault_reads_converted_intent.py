"""B-faults: no fault flag is read through a default that means "no problem" (#95).

THE DEFECT (Detective#95; build-to-the-thesis B-faults, ledger entry 26). COMMUNICATING_DETERMINISM §9
invariant 7: "An unmeasured input votes zero, and no `getattr(obj, name, default)` stands where a renamed
field could be absorbed into a silent clean verdict." `faults.py` made the rule executable and converted
no site: 76 reads like ``getattr(result, "floor_failing_tests", ())`` stood registered in the guard's
`FAULT_OPEN`. Each one turns a producer's rename, or an object that never carried the flag, into a page,
a `--json` field or an exit code that reads clean.

Each site was converted one of two ways, decided by reading its producers:

* DIRECT, where the object's type declares the flag and every producer carries it (`ConvergeResult`,
  `SuiteAudit`, `SurvivorReport`, `ScopeMap`, and the `ProfilingResult` fields Wesker's floor declares).
  A rename now raises at the read.
* THREE-VALUED, where the object can legitimately lack it. `validity.normalize_validity` is the engine
  adapter (its docstring: "THE ADAPTER IS THE CAPABILITY MATRIX"), so an absent `shape_hazards`,
  `unscored_records` or `failing_tests` is named `absent:<field>` in `capability_flags`, the precedent
  `budget_exhausted` set. The verdict cache stores the `not_consulted_dynamic` stash as it stores the
  codomain: a result that never carried it writes no key and restores as ABSENT, not as "none".

Found on the way: converge's `· Affected` rows read `shape_hazards` off a `ConvergeResult`, which declares
no such field, so the defaulted read was ALWAYS empty and the rows never rendered. They now read the
measurement's validity, where the hazards live.

NOT closed here, and still carried in `FAULT_OPEN`: five reads of Detective-side stashes on Wesker's
`ProfilingResult` (`not_consulted_dynamic` x4, `routing_error` x1). The type does not declare them, so a
direct read is not permitted, and their absence has no named state to land in yet (a missing-line
standing for "the unconsulted set is unknown", a `SuiteAudit` channel to name it, or a word for
"routing evidence not recorded"). Inventing one needs a ruling (design.md §2, invariant 2).
"""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import pathlib
import types

import pytest
from Wesker.engine import ProfilingResult

from Detective import verdict_cache
from Detective.absorption import getattr_reads
from Detective.faults import ABSENT, reading
from Detective.validity import MeasurementValidity, normalize_validity

# ---------------------------------------------------------------- the guard, run on a planted read


def _guard():
    """The standing guard module itself, loaded by path: a planted read is judged by the SAME function the
    suite runs, never by a re-statement of it."""
    path = pathlib.Path(__file__).with_name("test_absorbed_rename_intent.py")
    spec = importlib.util.spec_from_file_location("_b_faults_standing_guard", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _planted(tmp_path, source: str) -> list:
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "m.py").write_text(source, encoding="utf-8")
    return getattr_reads(str(pkg))


def test_a_planted_clean_default_fault_read_fails_the_guard(tmp_path) -> None:
    """The acceptance line: one new `getattr(obj, <fault flag>, <clean default>)` and the guard fails,
    naming the flag. `floor_failing_tests` carries no open registry entry, so nothing absorbs it."""
    guard = _guard()
    reads = _planted(
        tmp_path,
        "def render(r):\n    return 'FAILING NOW' if getattr(r, 'floor_failing_tests', ()) else 'ok'\n",
    )
    with pytest.raises(AssertionError, match="floor_failing_tests"):
        guard.test_no_new_fault_flag_is_read_with_a_clean_default((reads, frozenset(), frozenset()))


def test_the_two_permitted_spellings_pass_the_guard(tmp_path) -> None:
    """Direct, `getattr(..., ABSENT)` and `faults.reading` are what a conversion may write."""
    guard = _guard()
    reads = _planted(
        tmp_path,
        "from Detective.faults import ABSENT, reading\n\n\n"
        "def render(r):\n"
        "    return r.floor_failing_tests, getattr(r, 'floor_failing_tests', ABSENT), "
        "reading(r, 'floor_failing_tests')\n",
    )
    guard.test_no_new_fault_flag_is_read_with_a_clean_default((reads, frozenset(), frozenset()))


def test_what_stays_open_is_only_a_stash_the_engine_type_does_not_declare() -> None:
    """B-faults left five reads registered, each a Detective-side stash on `ProfilingResult`. Whatever the
    registry carries later, it must never again be a flag a type DECLARES: that is a direct read owed."""
    open_flags = {name for name, count in _guard().FAULT_OPEN.items() if count}
    assert open_flags <= {"not_consulted_dynamic", "routing_error"}
    assert not open_flags & {f.name for f in dataclasses.fields(ProfilingResult)}


# ---------------------------------------------------------------- three-valued: the engine adapter

# Every field `normalize_validity` adapts, reported, from an isolated engine run: the clean control.
_REPORTING: dict = {
    "is_gateable": True,
    "coverage_depth": "profiled",
    "collection_conflicts": (),
    "all_contained": True,
    "collection_errors": (),
    "execution_mode": "isolated",
    "shared_arguments": (),
    "budget_exhausted": False,
    "shape_hazards": (),
    "unscored_records": [],
    "failing_tests": [],
}


def test_the_adapted_names_are_the_engines_own_fields() -> None:
    """The three reads moved into `_ADAPTED_FIELDS`, a tuple of STRINGS the absorption guard cannot see. A
    typo there, or a Wesker rename, would name every real run `absent:<field>`: so the names are checked
    against the type that declares them."""
    from Detective.validity import _ADAPTED_FIELDS

    converted = {"shape_hazards", "unscored_records", "failing_tests"}
    assert converted <= set(_ADAPTED_FIELDS)
    assert converted <= {f.name for f in dataclasses.fields(ProfilingResult)}


def test_the_control_is_clean_when_every_field_is_reported() -> None:
    validity = normalize_validity(types.SimpleNamespace(**_REPORTING))
    assert validity.capability_flags == ()
    assert validity.admits_certificate is True


@pytest.mark.parametrize("field", ["shape_hazards", "unscored_records", "failing_tests"])
def test_an_engine_result_lacking_the_field_is_named_absent_never_clean(field) -> None:
    """The old read was `getattr(result, field, ()/None)`: a result without the field produced the clean
    validity, identical to one that reported none. Now the absence is named where certificates read it."""
    lacking = {k: v for k, v in _REPORTING.items() if k != field}
    validity = normalize_validity(types.SimpleNamespace(**lacking))
    assert f"absent:{field}" in validity.capability_flags
    assert validity.capability_flags != (), (
        "an unreported fault field must not normalize to the clean validity"
    )


def test_a_reported_hazard_still_cuts_and_a_reported_empty_is_not_absent() -> None:
    hazard = ({"hazard": "signal_main_thread", "test_id": "tests/t.py::test_sig", "provenance": "detected"},)
    cut = normalize_validity(types.SimpleNamespace(**{**_REPORTING, "shape_hazards": hazard}))
    assert "refuse_signal" in cut.cut_reasons
    assert "absent:shape_hazards" not in cut.capability_flags
    assert cut.shape_hazards == hazard


def test_absent_unscored_records_name_their_absence_and_do_not_erase_the_cut() -> None:
    """The disposition is counted from `per_category`; the records only name causes. Without them the cut
    still stands, under the cause-free reason, and the missing records are named rather than read as none."""
    category = types.SimpleNamespace(unscored_by={"original_also_fails": 1})
    lacking = {k: v for k, v in _REPORTING.items() if k != "unscored_records"}
    validity = normalize_validity(types.SimpleNamespace(**lacking, per_category=(category,)))
    assert "absent:unscored_records" in validity.capability_flags
    assert "original_also_fails" in validity.cut_reasons
    assert validity.admits_certificate is False


# ---------------------------------------------------------------- three-valued: the verdict cache row


def _round_trip(result: ProfilingResult) -> tuple[dict, ProfilingResult]:
    row = json.loads(json.dumps(verdict_cache._to_json(result)))
    return row, verdict_cache._from_json(row)


def test_a_profile_without_the_dynamic_stash_round_trips_absent_not_empty() -> None:
    """`ProfilingResult` does not declare `not_consulted_dynamic` (`engine.profile` stashes it). A result that
    never carried it used to be written as `[]` and restored as `()`, "no test was left unconsulted"."""
    row, warm = _round_trip(ProfilingResult(function_key="m.py::f"))
    assert "not_consulted_dynamic" not in row
    assert reading(warm, "not_consulted_dynamic") is ABSENT


def test_a_carried_stash_round_trips_as_itself_including_empty() -> None:
    empty = ProfilingResult(function_key="m.py::f")
    empty.not_consulted_dynamic = ()  # ty: ignore[unresolved-attribute]
    row, warm = _round_trip(empty)
    assert row["not_consulted_dynamic"] == []
    assert reading(warm, "not_consulted_dynamic") == ()

    named = ProfilingResult(function_key="m.py::f")
    named.not_consulted_dynamic = ("tests/t.py::test_dyn",)  # ty: ignore[unresolved-attribute]
    _, warm = _round_trip(named)
    assert reading(warm, "not_consulted_dynamic") == ("tests/t.py::test_dyn",)


# ---------------------------------------------------------------- direct: a renamed producer field is loud


def _diagnose_action(obj):
    from Detective.cli import _diagnose_action

    return _diagnose_action(obj, types.SimpleNamespace(unspecified_dof=0), False, 0)


def _floor_caused(obj):
    from Detective.cli import _floor_caused

    return _floor_caused(obj)


def _missing_line_report(obj):
    from Detective.cli import _missing_line_report

    return _missing_line_report(obj)


def _redundant_kept(obj):
    from Detective.cli import _redundant_kept

    return _redundant_kept(obj)


def _audit_measurement_block(obj):
    from Detective.cli import _audit_measurement_block

    return _audit_measurement_block(obj)


def _contradicted_flag_lines(obj):
    from Detective.cli import _contradicted_flag_lines

    return _contradicted_flag_lines(obj)


def _missing_line_standings(obj):
    from Detective.converge import _missing_line_standings

    return _missing_line_standings(obj, [3])


def _declares(owner: str, field: str) -> bool:
    """Whether the PRODUCER's type declares the field the read names (a dataclass field or a property)."""
    from Detective.audit import SuiteAudit
    from Detective.converge import ConvergeResult
    from Detective.equivalence import SurvivorReport
    from Detective.scope import ScopeMap

    cls = {
        "ConvergeResult": ConvergeResult,
        "SuiteAudit": SuiteAudit,
        "SurvivorReport": SurvivorReport,
        "ScopeMap": ScopeMap,
        "ProfilingResult": ProfilingResult,
    }[owner]
    return field in {f.name for f in dataclasses.fields(cls)} or isinstance(
        getattr(cls, field, None), property
    )


# (reader, producer type, the flag it reads, the other fields it reads before the flag)
_DIRECT_SITES = [
    (_diagnose_action, "ScopeMap", "load_failure", {"function": "f"}),
    (_floor_caused, "ConvergeResult", "floor_failing_tests", {"cut_reasons": ()}),
    (
        _missing_line_report,
        "ConvergeResult",
        "missing_line_standings",
        {"missing_lines": (3,), "signature": "", "param_names": ()},
    ),
    (_redundant_kept, "SuiteAudit", "redundant_dispositions", {}),
    (_audit_measurement_block, "SuiteAudit", "cut_reasons", {"load_failed": False, "failing_tests": ()}),
    (_contradicted_flag_lines, "SurvivorReport", "contradicted_flags", {}),
    (_missing_line_standings, "ProfilingResult", "failing_tests", {"kill_matrix": {}, "line_coverage": {}}),
]


@pytest.mark.parametrize(
    ("reader", "owner", "flag", "others"), _DIRECT_SITES, ids=[f"{s[1]}.{s[2]}" for s in _DIRECT_SITES]
)
def test_a_renamed_producer_field_fails_loudly_at_the_direct_read(reader, owner, flag, others) -> None:
    """The producer moved the flag to a new name; the reader did not. The old default answered "no problem"
    forever. A direct read raises, naming the field, and the same object under the declared name reads."""
    assert _declares(owner, flag), f"{owner} no longer declares {flag}: follow the rename at the read"
    empty = "" if flag == "load_failure" else ()
    reader(types.SimpleNamespace(**others, **{flag: empty}))  # the control: declared name, reads clean
    renamed = types.SimpleNamespace(**others, **{f"{flag}_renamed": empty})
    with pytest.raises(AttributeError, match=flag):
        reader(renamed)


# ---------------------------------------------------------------- the dead read this conversion found


def test_converge_names_the_tests_behind_a_shape_hazard_cut() -> None:
    """`_converge_action` read `getattr(result, "shape_hazards", ())` off a `ConvergeResult`, which declares
    no such field: the read was always empty, so `· Affected` never named the hazardous test on converge's
    page. The hazards live on the measurement's validity, and the rows now read them there."""
    from Detective.cli import _converge_action
    from Detective.converge import ConvergeResult

    hazard = (
        {"hazard": "signal_main_thread", "test_id": "tests/test_t.py::test_sig", "provenance": "detected"},
    )
    validity = MeasurementValidity(gateable=False, cut_reasons=("refuse_signal",), shape_hazards=hazard)
    result = ConvergeResult(
        function="m.py::f",
        converged=False,
        at_ceiling=False,
        initial_survivors=1,
        final_survivors=1,
        iterations=(),
        written_path=None,
        total_mutants=3,
        cut_reasons=("refuse_signal",),
        measurement_gateable=False,
        validity=validity,
    )
    assert not hasattr(result, "shape_hazards"), "the field the old read named does not exist on this type"
    page = "\n".join(_converge_action(result, None))
    assert "--isolated" in page
    assert "signal_main_thread: tests/test_t.py::test_sig" in page
