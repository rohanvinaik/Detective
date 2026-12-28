"""Intent: the declared survivor_report contract (Slice 2, Tasks D1-D2 — the cassette contract in
Uroboros, docs/slices/02-cassette-contract.md).

THE DEFECT: converge's ``--json`` emitted ``survivor_report`` by reflection (``asdict``). A survivor's
witness therefore crossed as Detective's internal dataclass, live pin-soundness payloads included
(``original_value``, ``mutant_value``), and a consumer could not tell the distinguishing fact from the
mechanism that found it.

THE CONTRACT: a survivor's witness crosses as the fact ``{args, original, mutant, state_pins}``, never the
live values. Each verdict carries its sign (``polarity``, ``operator``, ``mode``) and its ``killable`` flag.
The unclassified ids and their aligned signs pass through unchanged. No other SurvivorReport field crosses.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

from Detective.cli import _survivor_report_payload, witness_fact
from Detective.engine import classify_survivors, profile
from Detective.equivalence import MutantVerdict, SurvivorReport, Witness

_FACT_KEYS = {"args", "original", "mutant", "state_pins"}
_VERDICT_KEYS = {"mutant_id", "polarity", "operator", "mode", "killable", "witness"}
_REPORT_KEYS = {"verdicts", "unclassified", "unclassified_signs"}


def test_a_witness_crosses_as_the_fact_with_the_live_values_absent():
    w = Witness(
        args=(1, 2),
        original="3",
        mutant="4",
        original_value=3,
        mutant_value=4,
        state_pins=(("n", "2"),),
    )
    fact = witness_fact(w)
    assert fact == {"args": [1, 2], "original": "3", "mutant": "4", "state_pins": [["n", "2"]]}
    assert set(fact) == _FACT_KEYS
    assert "original_value" not in fact and "mutant_value" not in fact


def test_a_witness_without_state_pins_declares_them_null():
    w = Witness(args=("bob",), original="'hello bob'", mutant="'x'")
    assert witness_fact(w)["state_pins"] is None


def test_the_survivor_report_declares_its_verdicts_signs_and_unclassified_carrier_unchanged():
    killable = MutantVerdict(
        mutant_id="OUTPUT_a",
        category="OUTPUT",
        diff_summary="- return x\n+ return None",
        killable=True,
        witness=Witness(args=(2,), original="4", mutant="None", original_value=4, mutant_value=None),
        searched=3,
        polarity="negative",
        operator="none",
        mode="return_none",
    )
    equivalent = MutantVerdict(
        mutant_id="ARITHMETIC_b",
        category="ARITHMETIC",
        diff_summary="",
        killable=False,
        witness=None,
        searched=5,
        polarity="positive",
        operator="",
        mode="",
    )
    sign = {"mutant_id": "OUTPUT_c", "polarity": "negative", "operator": "const", "mode": "return_const"}
    report = SurvivorReport(
        verdicts=(killable, equivalent),
        unclassified=("OUTPUT_c: return value -> 0",),
        unclassified_signs=(sign,),
    )
    payload = _survivor_report_payload(report)
    assert set(payload) == _REPORT_KEYS
    assert [set(v) for v in payload["verdicts"]] == [_VERDICT_KEYS, _VERDICT_KEYS]
    first, second = payload["verdicts"]
    assert (first["mutant_id"], first["polarity"], first["operator"], first["mode"], first["killable"]) == (
        "OUTPUT_a",
        "negative",
        "none",
        "return_none",
        True,
    )
    assert first["witness"] == {"args": [2], "original": "4", "mutant": "None", "state_pins": None}
    assert second["witness"] is None and second["polarity"] == "positive"
    assert payload["unclassified"] == ["OUTPUT_c: return value -> 0"]
    assert payload["unclassified_signs"] == [sign]
    assert json.loads(json.dumps(payload)) == payload


def test_no_survivor_report_declares_null():
    assert _survivor_report_payload(None) is None


# ── the converge --json, end to end (Slice 2, Task D3: converge only) ─────────────────────────

_CALC = "def f(x):\n    return x * 2\n"
_CALC_TEST = "from calc import f\n\n\ndef test_f():\n    assert f(0) == 0\n"
_FAILING_TEST = "from calc import f\n\n\ndef test_f():\n    assert f(1) == 3\n"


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


def _project(root, test):
    (root / "tests").mkdir(parents=True)
    (root / "calc.py").write_text(_CALC)
    (root / "tests" / "test_calc.py").write_text(test)
    assert _detective(root, "regime", "--migrate", "--project-root", str(root)).returncode == 0
    return root


_GREETING = 'def greet(name):\n    return "hello " + name\n'
_GREETING_TEST = 'from greeting import greet\n\n\ndef test_greet():\n    assert greet("bob") == "hello bob"\n'


def test_converge_json_emits_the_declared_survivor_report(tmp_path):
    root = tmp_path / "proj"
    (root / "tests").mkdir(parents=True)
    (root / "greeting.py").write_text(_GREETING)
    (root / "tests" / "test_greeting.py").write_text(_GREETING_TEST)
    assert _detective(root, "regime", "--migrate", "--project-root", str(root)).returncode == 0
    record = json.loads(_detective(root, "converge", "greeting.py::greet", "--two-sign", "--json").stdout)
    report = record["survivor_report"]
    assert set(report) == _REPORT_KEYS, sorted(report)
    verdicts = report["verdicts"]
    assert verdicts and all(set(v) == _VERDICT_KEYS for v in verdicts), verdicts
    stale = [v for v in verdicts if v["mode"] == "return_stale"]
    assert len(stale) == 1, verdicts
    assert (stale[0]["polarity"], stale[0]["operator"], stale[0]["killable"], stale[0]["witness"]) == (
        "negative",
        "stale",
        False,
        None,
    ), stale
    assert len(report["unclassified_signs"]) == len(report["unclassified"]), report


def test_a_killable_verdicts_witness_crosses_as_the_fact_with_the_live_values_absent(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[tool.pytest.ini_options]\ntestpaths = ["tests"]\n')
    (tmp_path / "calc.py").write_text(_CALC)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_calc.py").write_text(_CALC_TEST)
    root = str(tmp_path)
    result = profile("calc.py", "f", root, use_cache=False, two_sign=True)
    report = classify_survivors("calc.py", "f", root, profile_result=result, two_sign=True)
    payload = _survivor_report_payload(report)
    killable = [v for v in payload["verdicts"] if v["killable"]]
    assert killable, payload
    for verdict in killable:
        assert set(verdict["witness"]) == _FACT_KEYS, verdict
        assert verdict["witness"]["args"] and verdict["witness"]["original"] != verdict["witness"]["mutant"]
    assert json.loads(json.dumps(payload)) == payload


def test_converge_json_declares_no_survivor_report_as_null(tmp_path):
    root = _project(tmp_path / "proj", _FAILING_TEST)
    record = json.loads(_detective(root, "converge", "calc.py::f", "--json").stdout)
    assert record["survivor_report"] is None
