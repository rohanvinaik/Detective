"""Intent: a surviving stale (μ⁻ Form B ``return_stale``) is a class of its own, killed by a SECOND call
(Detective #140, item 1).

THE DEFECT, measured 2026-10-25 and again after Wesker #49: a stale mutant answers each call with the
previous call's result, within one test. Wesker's mutant memory now ends with each test, so only a test
that calls the function twice and sees two results detects it. Detective's search and its generated tests
call once per input, so under ``--two-sign`` every surviving stale printed:

- "candidate-equivalent ... supply an input reaching a mutated branch" and an offer of `flag`;
- the structural caveat "a branch no tried input reached", because Wesker files a Form B mutant on the
  def line, which no call executes (``reached: false``);
- or, when the pool held two inputs with different results, a "killable" ONE-call witness
  (``assert f('') == 'hello '  (mutant gives 'hello bob')``) that a one-call test never kills: converge
  wrote it, the stale survived, and the page asked for the same input again.

THE RULING:
- ``form_b_mode`` reads the mode from the record's ``mode`` field, which Wesker mints, never from the
  dimension string or the diff's prose.
- ``history_standing`` names four states: "" / single_valued (flag is honest) / second_call_pair (converge
  writes ONE two-call test) / needs_second_call (supply two inputs with different results; no flag).
- A Form B mutant's reach is its function's ENTRY, not its def line.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from dataclasses import asdict
from types import SimpleNamespace

import pytest
from Wesker.engine import ProfilingResult

from Detective.engine import classify_survivors, profile
from Detective.equivalence import (
    BLOCKED_DEADLINE,
    classify_survivor,
    entry_statement_line,
    form_b_mode,
    history_standing,
    returned_value_outcome,
    returns_one_constant,
)

# ── pure decisions ──────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("return_stale", "return_stale"),
        ("raise_swallow", "raise_swallow"),
        ("yield_empty", "yield_empty"),
        ("return_none", ""),  # Form A: a return-site rewrite is no Form B mode
        ("", ""),  # a μ⁺ mutant carries no mode
        ("OUTPUT:return_stale:12", ""),  # the old dimension string is not parsed any more
    ],
)
def test_the_mode_is_read_from_the_record_field(mode, expected):
    assert form_b_mode(mode) == expected


@pytest.mark.parametrize(
    ("args", "code"),
    [
        (("return_stale", True, False, True), "second_call_pair"),
        (("return_stale", True, False, False), "needs_second_call"),
        (("return_stale", False, False, False), "single_valued"),  # takes no argument
        (("return_stale", True, True, False), "single_valued"),  # a constant return
        (("return_stale", False, False, True), "single_valued"),
        (("raise_swallow", True, False, True), ""),
        (("yield_empty", True, False, True), ""),
        (("", True, False, True), ""),
    ],
)
def test_history_standing_names_each_state(args, code):
    assert history_standing(*args) == code


@pytest.mark.parametrize(
    ("source", "one"),
    [
        ("def f(x):\n    return 1\n", True),
        ("def f(x):\n    if x:\n        return None\n    return None\n", True),
        ("def f(x):\n    pass\n", True),
        ("def f(x):\n    return\n", True),
        ("def f(x):\n    if x:\n        return 1\n    return 2\n", False),
        ("def f(x):\n    return x\n", False),
        ("def f(x):\n    if x:\n        return 1\n", False),  # falls off the end: 1 or None
        ("def f(x):\n    yield 1\n", False),
        ("def f(x):\n    def g():\n        return x\n    return 1\n", True),
        ("def f(x):\n    return 1\n    return True\n", False),  # 1 and True are different values
    ],
)
def test_a_provably_single_valued_return_is_syntactic_and_conservative(source, one):
    assert returns_one_constant(ast.parse(source).body[0]) is one


def test_the_entry_line_is_the_first_statement_a_call_runs():
    fn = ast.parse('def f(x):\n    """doc"""\n    y = x\n    return y\n').body[0]
    assert entry_statement_line(fn) == 3
    only_doc = ast.parse('def f(x):\n    """doc"""\n').body[0]
    assert entry_statement_line(only_doc) == 2
    assert entry_statement_line(ast.parse("x = 1").body[0]) is None


@pytest.mark.parametrize(
    ("outcome", "value"),
    [
        ("'hello'", True),
        ("None", True),
        ("<raised TypeError: boom>", False),
        ("<classifier-timeout>", False),
        ("<step-budget-divergent>", False),
        ("<iter~trunc [1, 2]>", False),
        ("<Foo object at 0x10a3f2b50>", False),
        ("", False),
    ],
)
def test_only_a_returned_value_can_be_the_previous_calls_result(outcome, value):
    assert returned_value_outcome(outcome) is value


# ── the classifier ──────────────────────────────────────────────────────────────────────────────


def _greet(name):
    return "hello " + name


def test_a_stale_mutant_is_never_killable_by_one_input():
    verdict = classify_survivor(
        "m",
        "OUTPUT",
        "stale",
        _greet,
        _greet,  # the mutant callable must not be consulted: a per-input search cannot see history
        [("bob",), ("",)],
        form_b="return_stale",
    )
    assert verdict.killable is False and verdict.witness is None
    assert verdict.history == "second_call_pair"
    first, second = verdict.history_pair
    assert (first.args, first.original) == (("bob",), "'hello bob'")
    assert (second.args, second.original) == (("",), "'hello '")


def test_a_pool_without_two_different_results_needs_a_second_call():
    only_one_result = classify_survivor(
        "m", "OUTPUT", "s", _greet, _greet, [("bob",), ("bob",)], form_b="return_stale"
    )
    assert only_one_result.history == "needs_second_call" and only_one_result.history_pair is None
    raising = classify_survivor("m", "OUTPUT", "s", _greet, _greet, [(1,), (2,)], form_b="return_stale")
    assert raising.history == "needs_second_call"
    empty = classify_survivor("m", "OUTPUT", "s", _greet, _greet, [], form_b="return_stale")
    assert empty.history == "needs_second_call"


def test_a_function_known_to_return_one_value_keeps_the_flag_offer():
    assert (
        classify_survivor(
            "m", "OUTPUT", "s", _greet, _greet, [("a",)], form_b="return_stale", takes_arguments=False
        ).history
        == "single_valued"
    )
    assert (
        classify_survivor(
            "m", "OUTPUT", "s", _greet, _greet, [("a",), ("b",)], form_b="return_stale", constant_return=True
        ).history
        == "single_valued"
    )


def test_another_form_b_mode_takes_the_ordinary_search():
    verdict = classify_survivor("m", "OUTPUT", "s", _greet, lambda n: "x", [("bob",)], form_b="raise_swallow")
    assert verdict.history == "" and verdict.killable is True


# ── end to end, through the real CLI ────────────────────────────────────────────────────────────

_ANNOTATED = 'def greet(name: str) -> str:\n    return "hello " + name\n'
_ANNOTATED_TEST = 'from grs import greet\n\n\ndef test_greet():\n    assert greet("bob") == "hello bob"\n'
_UNANNOTATED = 'def greet(name):\n    return "hello " + name\n'
_UNANNOTATED_TEST = (
    'from greeting import greet\n\n\ndef test_greet():\n    assert greet("bob") == "hello bob"\n'
)
_CONSTANT = 'def version():\n    return "1.0"\n'
_CONSTANT_TEST = 'from versioning import version\n\n\ndef test_version():\n    assert version() == "1.0"\n'


def _detective(cwd, *argv):
    return subprocess.run(  # noqa: S603 — the CLI under test
        [sys.executable, "-m", "Detective", *argv],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=900,
        check=False,
        env=dict(os.environ),
    )


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    (root / "tests").mkdir(parents=True)
    for name, source, test in (
        ("grs", _ANNOTATED, _ANNOTATED_TEST),
        ("greeting", _UNANNOTATED, _UNANNOTATED_TEST),
        ("versioning", _CONSTANT, _CONSTANT_TEST),
    ):
        (root / f"{name}.py").write_text(source)
        (root / "tests" / f"test_{name}.py").write_text(test)
    assert _detective(root, "regime", "--migrate", "--project-root", str(root)).returncode == 0
    return root


def _history_mutants(root, function):
    record = json.loads(_detective(root, "converge", function, "--two-sign", "--json").stdout)
    return [v for v in record["survivor_report"]["verdicts"] if v["mode"] == "return_stale"], record


def test_converge_writes_one_two_call_test_that_kills_the_stale_mutant(project):
    page = _detective(project, "converge", "grs.py::greet", "--two-sign")
    assert page.returncode == 0, page.stdout + page.stderr
    assert "13/13 killed" in page.stdout, page.stdout
    assert "history-dep" not in page.stdout and "detective flag" not in page.stdout, page.stdout
    written = next((project / "tests" / "detective").glob("test_grs_greet_*_synth.py")).read_text()
    # ONE test, two calls, two results asserted: neither call alone distinguishes a stale mutant.
    assert written.count("greet(name=") == 2 and written.count("assert result ==") == 2, written


def test_a_stale_that_needs_a_second_call_is_its_own_row_and_never_offered_to_flag(project):
    page = _detective(project, "converge", "greeting.py::greet", "--two-sign").stdout
    assert "· history-dep" in page and "second call" in page, page
    assert "· unproven-equiv" not in page and "⚠ structural" not in page, page
    assert "detective flag" not in page, page
    report = (project / ".detective" / "reports" / "converge_greet.txt").read_text()
    assert "history-dependent — retained, NOT a candidate for `flag`" in report, report
    assert "supply two inputs whose results differ" in report, report
    assert "candidate-equivalent — retained, UNPROVEN" not in report, report
    # The history standing and the reach are the page's and the report's to state (asserted above); the
    # declared --json verdict carries the sign and the killable flag (Slice 2, Task D), not those fields.
    stale, record = _history_mutants(project, "greeting.py::greet")
    assert len(stale) == 1 and stale[0]["killable"] is False
    # The sign Wesker minted on this record reaches the verdict and its --json unchanged (Slice 1 / Task D).
    sign = (stale[0]["polarity"], stale[0]["operator"], stale[0]["mode"])
    assert sign == ("negative", "stale", "return_stale"), sign


def test_two_supplied_inputs_with_different_results_kill_it(project):
    page = _detective(
        project, "converge", "greeting.py::greet", "--two-sign", "--input", "('a',)", "--input", "('bb',)"
    ).stdout
    assert "13/13 killed" in page, page
    assert "history-dep" not in page, page


def test_a_constant_function_keeps_the_flag_and_no_second_call_is_asked(project):
    page = _detective(project, "converge", "versioning.py::version", "--two-sign").stdout
    assert "history-dep" not in page and "second call" not in page, page


# ── the sign crosses the classifier unchanged (Slice 1 / Task D) ────────────────────────────────

_STALE_MODULE = 'def f(name):\n    return "hello " + name\n'
_STALE_TEST = 'from m import f\n\n\ndef test_f():\n    assert f("bob") == "hello bob"\n'


def test_the_sign_on_a_wesker_record_reaches_the_verdict_and_its_json(tmp_path, monkeypatch):
    """Polarity, operator and mode pass through `classify_survivors` onto the verdict and its `asdict`
    (the `--json` form) unchanged. The crafted operator names no catalog row, so no derivation from the
    mode could have produced it: the three fields are read off the record and nothing else."""
    (tmp_path / "pyproject.toml").write_text('[tool.pytest.ini_options]\ntestpaths = ["tests"]\n')
    (tmp_path / "m.py").write_text(_STALE_MODULE)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_m.py").write_text(_STALE_TEST)
    root = str(tmp_path)
    result = profile("m.py", "f", root, use_cache=False, two_sign=True)
    records = list(result.value_survivor_records)
    real = next(rec for rec in records if rec.get("mode") == "return_stale")
    crafted = {**real, "polarity": "negative", "operator": "crafted", "mode": "return_stale"}
    records = [crafted if rec is real else rec for rec in records]
    monkeypatch.setattr(ProfilingResult, "value_survivor_records", property(lambda self: records))
    report = classify_survivors("m.py", "f", root, profile_result=result, two_sign=True)
    verdict = next(v for v in report.verdicts if v.mutant_id == crafted["mutant_id"])
    assert (verdict.polarity, verdict.operator, verdict.mode) == ("negative", "crafted", "return_stale")
    as_json = asdict(verdict)
    assert (as_json["polarity"], as_json["operator"], as_json["mode"]) == (
        "negative",
        "crafted",
        "return_stale",
    )


_UNPINNED_MODULE = "def f(x):\n    return x * 2\n"
_UNPINNED_TEST = "from m import f\n\n\ndef test_f():\n    f(3)\n"


def test_a_value_survivor_carries_its_sign_through_the_main_verdict_path(tmp_path):
    """A μ⁻ value survivor (a return-site mutant, not a stale one) takes `classify_survivor`'s main return.
    Each of its verdicts carries the sign its record minted, unchanged, and `return_none` reads ``negative``
    with its catalog key ``none``."""
    (tmp_path / "pyproject.toml").write_text('[tool.pytest.ini_options]\ntestpaths = ["tests"]\n')
    (tmp_path / "m.py").write_text(_UNPINNED_MODULE)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_m.py").write_text(_UNPINNED_TEST)
    root = str(tmp_path)
    result = profile("m.py", "f", root, use_cache=False, two_sign=True)
    report = classify_survivors("m.py", "f", root, profile_result=result, two_sign=True)
    minted = {rec["mutant_id"]: rec for rec in result.value_survivor_records}
    mu_minus = [v for v in report.verdicts if minted.get(v.mutant_id, {}).get("polarity") == "negative"]
    assert any(v.mode == "return_none" for v in mu_minus), [v.mode for v in mu_minus]
    for v in mu_minus:
        rec = minted[v.mutant_id]
        assert (v.polarity, v.operator, v.mode) == (rec["polarity"], rec["operator"], rec["mode"]), v
    none_verdict = next(v for v in mu_minus if v.mode == "return_none")
    assert (none_verdict.polarity, none_verdict.operator) == ("negative", "none"), none_verdict


# ── the unclassified sign carrier (Slice 1, the Task D amendment) ───────────────────────────────


def _project_with(tmp_path, module, test):
    (tmp_path / "pyproject.toml").write_text('[tool.pytest.ini_options]\ntestpaths = ["tests"]\n')
    (tmp_path / "m.py").write_text(module)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_m.py").write_text(test)
    return str(tmp_path)


def _unpinned_project(tmp_path):
    return _project_with(tmp_path, _UNPINNED_MODULE, _UNPINNED_TEST)


def _record_sign(rec):
    return {
        "mutant_id": rec["mutant_id"],
        "polarity": rec["polarity"],
        "operator": rec["operator"],
        "mode": rec["mode"],
    }


def test_an_unclassified_mu_minus_survivor_carries_its_sign_in_step_with_unclassified(tmp_path, monkeypatch):
    """A zero wall leaves every survivor unclassified at the cutoff. Each one carries its record's sign: one
    entry per member of `unclassified`, in its order. The prose `unclassified`, `blocked_causes` and
    `write_refused_records` are the same as the same payload gives with the sign keys stripped, which carries
    empty signs: the sign changes nothing but the carrier."""
    root = _unpinned_project(tmp_path)
    result = profile("m.py", "f", root, use_cache=False, two_sign=True)
    records = list(result.value_survivor_records)
    report = classify_survivors("m.py", "f", root, profile_result=result, two_sign=True, deadline_s=0.0)
    assert report.unclassified == tuple(rec.get("mutant", rec.get("mutant_id", "?")) for rec in records)
    assert report.unclassified_signs == tuple(_record_sign(rec) for rec in records)
    outputs = [rec for rec in records if rec["polarity"] == "negative"]
    assert outputs and all(rec["operator"] and rec["mode"] for rec in outputs), outputs
    assert report.blocked_causes == tuple((rec["mutant_id"], BLOCKED_DEADLINE) for rec in records)
    assert report.write_refused == () and report.write_refused_records == ()
    stripped = [
        {k: v for k, v in rec.items() if k not in ("polarity", "operator", "mode")} for rec in records
    ]
    monkeypatch.setattr(ProfilingResult, "value_survivor_records", property(lambda self: stripped))
    bare = classify_survivors("m.py", "f", root, profile_result=result, two_sign=True, deadline_s=0.0)
    assert (bare.unclassified, bare.blocked_causes, bare.write_refused_records) == (
        report.unclassified,
        report.blocked_causes,
        report.write_refused_records,
    )
    assert bare.unclassified_signs == tuple(
        {"mutant_id": rec["mutant_id"], "polarity": "", "operator": "", "mode": ""} for rec in records
    )


def test_an_unbuildable_mu_minus_survivor_carries_its_sign_through_the_route(tmp_path, monkeypatch):
    """A μ⁻ survivor whose mutant cannot be rebuilt is unclassified at the route, not at the
    cutoff. Its sign sits at its place in `unclassified`, and it names no blocked cause: the search
    never ran on it."""
    root = _unpinned_project(tmp_path)
    result = profile("m.py", "f", root, use_cache=False, two_sign=True)
    records = list(result.value_survivor_records)
    real = next(rec for rec in records if rec["polarity"] == "negative")
    fake = "OUTPUT_unbuildable_probe"
    crafted = {**real, "mutant_id": fake, "mutant": fake}
    records = [crafted if rec is real else rec for rec in records]
    monkeypatch.setattr(ProfilingResult, "value_survivor_records", property(lambda self: records))
    report = classify_survivors("m.py", "f", root, profile_result=result, two_sign=True)
    assert fake in report.unclassified, report.unclassified
    assert len(report.unclassified_signs) == len(report.unclassified)
    i = report.unclassified.index(fake)
    assert report.unclassified_signs[i] == _record_sign(crafted), report.unclassified_signs[i]
    assert fake not in [cause[0] for cause in report.blocked_causes]


_ALWAYS_RAISES_MODULE = 'def f(x):\n    raise ValueError("no input works")\n'
_ALWAYS_RAISES_TEST = (
    "import pytest\nfrom m import f\n\n\ndef test_f():\n    with pytest.raises(ValueError):\n        f(1)\n"
)


@pytest.mark.parametrize("path", ["blocked", "load_failed", "refused", "nothing_exercised"])
def test_every_early_return_carries_the_sign_of_each_unclassified_survivor(tmp_path, monkeypatch, path):
    """An early return builds `unclassified` from the survivors without a classify pass, and carries
    the same carrier: one sign per unclassified survivor, in its order, read off the record. Each path
    is reached by its own condition: the validity standing is blocked, the original will not load, its
    execution is refused, or no input exercises it."""
    if path == "nothing_exercised":
        root = _project_with(tmp_path, _ALWAYS_RAISES_MODULE, _ALWAYS_RAISES_TEST)
    else:
        root = _unpinned_project(tmp_path)
    if path == "blocked":
        monkeypatch.setattr("Detective.validity.classification_standing", lambda reasons: "blocked")
    elif path == "load_failed":
        monkeypatch.setattr("Detective.engine._load_original", lambda *a, **k: None)
    elif path == "refused":
        monkeypatch.setattr(
            "Detective.engine.resolve_execution",
            lambda *a, **k: SimpleNamespace(refusal="refused", underlying=None, make_receiver=None),
        )
    result = profile("m.py", "f", root, use_cache=False, two_sign=True)
    records = list(result.value_survivor_records)
    report = classify_survivors("m.py", "f", root, profile_result=result, two_sign=True)
    assert report.unclassified, path
    assert len(report.unclassified_signs) == len(report.unclassified), path
    assert report.unclassified_signs == tuple(_record_sign(rec) for rec in records), path
