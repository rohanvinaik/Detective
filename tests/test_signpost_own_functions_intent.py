"""Intent tests for #148 (D1): a recorded cut reason blocks a static verb only for the target's own functions.

THE DEFECT. The static-verb signpost (`_signpost_rows`) read `recorded_cut_reasons(root)` with no
function key: the union of every certificate in `tests/detective/certificates.json`. So one function's
past `collection_incomplete` or `target_load_failed`, recorded by any run under any interpreter,
refused `plan` / `survey` / `extract` / `parsimony` / `censor` (exit 2) on EVERY file in the repo.

THE FOUNDER'S RULINGS, 2026-12-02 (`docs/DOCTOR.md` §4): "D1 should only block for the target's own
functions"; a function renamed or deleted since its record: "No: only functions present now"; a record
whose `function_digest` no longer matches: "No: current digest only"; a signposted verb with no target
file: "Nothing: no block". Regime conflicts and missing imports are unaffected.
"""

from __future__ import annotations

import ast
import json

import pytest

from Detective.cli import main
from Detective.doctor import own_recorded_cut_reasons, target_recorded_cut_reasons
from Detective.pins import function_digest

_A = "def clamp(x, lo, hi):\n    if x < lo:\n        return lo\n    return min(x, hi)\n"
_B = "def double(x):\n    if x < 0:\n        return 0\n    return x * 2\n"


def _digest(src: str, index: int = 0) -> str:
    return function_digest(ast.parse(src).body[index])


def _project(tmp_path, a_src: str = _A):
    # the verbs resolve a relative target against the cwd, so the tmp project is the cwd
    (tmp_path / "pyproject.toml").write_text(
        '[tool.pytest.ini_options]\ntestpaths = ["tests"]\npythonpath = ["src"]\n'
    )
    pkg = tmp_path / "src" / "pkg"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "a.py").write_text(a_src)
    (pkg / "b.py").write_text(_B)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_b.py").write_text(
        "from pkg.b import double\n\n\ndef test_d():\n    assert double(2) == 4\n"
    )
    return tmp_path


def _ledger(tmp_path, entries: dict) -> None:
    d = tmp_path / "tests" / "detective"
    d.mkdir(parents=True, exist_ok=True)
    (d / "certificates.json").write_text(json.dumps(entries))


def _record(reason: str, digest: str) -> dict:
    return {
        "src/pkg/a.py::clamp": {"function_digest": digest, "standing": "ungateable", "cut_reasons": [reason]}
    }


@pytest.fixture(autouse=True)
def _cwd(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)


def _run(capsys, *args) -> tuple[int, str]:
    code = main(list(args))
    return code, capsys.readouterr().out


@pytest.mark.parametrize("reason", ["collection_incomplete", "target_load_failed"])
def test_a_record_on_one_function_blocks_its_own_file_only(tmp_path, capsys, reason) -> None:
    root = _project(tmp_path)
    _ledger(root, _record(reason, _digest(_A)))
    code_b, out_b = _run(capsys, "plan", "src/pkg/b.py", "--project-root", str(root))
    assert code_b == 0, out_b
    assert "SETUP FAULT" not in out_b
    code_a, out_a = _run(capsys, "plan", "src/pkg/a.py", "--project-root", str(root))
    assert code_a == 2
    assert "SETUP FAULT" in out_a
    assert reason in out_a


def test_a_renamed_function_retires_its_record(tmp_path, capsys) -> None:
    root = _project(tmp_path, _A.replace("clamp", "clip"))
    _ledger(root, _record("collection_incomplete", _digest(_A)))
    code, out = _run(capsys, "plan", "src/pkg/a.py", "--project-root", str(root))
    assert "SETUP FAULT" not in out
    assert code != 2


def test_an_edited_function_retires_its_record(tmp_path, capsys) -> None:
    root = _project(tmp_path, _A.replace("return lo", "return lo + 0"))
    _ledger(root, _record("collection_incomplete", _digest(_A)))
    code, out = _run(capsys, "plan", "src/pkg/a.py", "--project-root", str(root))
    assert "SETUP FAULT" not in out
    assert code != 2


def test_a_verb_with_no_target_file_reads_no_recorded_fault(tmp_path, capsys) -> None:
    root = _project(tmp_path)
    # `survey` requires a path, so "no target file" is a directory: `_signpost_target` gives "" for it
    _ledger(root, _record("collection_incomplete", _digest(_A)))
    _code, out = _run(capsys, "survey", "src/pkg", "--project-root", str(root))
    assert "SETUP FAULT" not in out


def test_a_regime_conflict_still_blocks_regardless(tmp_path, capsys, monkeypatch) -> None:
    import Detective.regime as regime

    root = _project(tmp_path)
    real = regime.resolve_regime

    class _Conflicted:
        conflicts = ("shadowed-target",)

    monkeypatch.setattr(regime, "resolve_regime", lambda *_a, **_k: _Conflicted())
    code, out = _run(capsys, "plan", "src/pkg/b.py", "--project-root", str(root))
    assert real is not regime.resolve_regime
    assert code == 2
    assert "regime_conflict" in out


def test_a_reader_failure_degrades_only_that_read_and_a_regime_conflict_still_blocks(
    tmp_path, capsys, monkeypatch
) -> None:
    import Detective.pins as pins
    import Detective.regime as regime

    root = _project(tmp_path)

    def _deep(*_a, **_k):
        raise RecursionError("deeply nested")

    class _Conflicted:
        conflicts = ("shadowed-target",)

    monkeypatch.setattr(pins, "function_digest", _deep)
    assert target_recorded_cut_reasons(str(root), str(root / "src/pkg/b.py")) == ()
    monkeypatch.setattr(regime, "resolve_regime", lambda *_a, **_k: _Conflicted())
    code, out = _run(capsys, "plan", "src/pkg/b.py", "--project-root", str(root))
    assert code == 2
    assert "regime_conflict" in out


# ---------------------------------------------------------------- the pure decision


_KEY = "a.py::f"


def test_pure_empty_ledger_and_empty_functions() -> None:
    assert own_recorded_cut_reasons({}, {_KEY: "d"}) == ()
    assert own_recorded_cut_reasons({_KEY: {"function_digest": "d", "cut_reasons": ["x"]}}, {}) == ()


def test_pure_matching_digest_yields_reasons_in_order_without_duplicates() -> None:
    entries = {
        "a.py::f": {"function_digest": "d1", "cut_reasons": ["x", "y"]},
        "a.py::g": {"function_digest": "d2", "cut_reasons": ["y", "z"]},
    }
    assert own_recorded_cut_reasons(entries, {"a.py::f": "d1", "a.py::g": "d2"}) == ("x", "y", "z")


def test_pure_digest_mismatch_and_missing_digest_contribute_nothing() -> None:
    assert (
        own_recorded_cut_reasons({_KEY: {"function_digest": "old", "cut_reasons": ["x"]}}, {_KEY: "new"})
        == ()
    )
    assert own_recorded_cut_reasons({_KEY: {"cut_reasons": ["x"]}}, {_KEY: "new"}) == ()


def test_pure_missing_cut_reasons_key_is_absent_not_empty() -> None:
    assert own_recorded_cut_reasons({_KEY: {"function_digest": "d"}}, {_KEY: "d"}) == ()
    assert own_recorded_cut_reasons({_KEY: {"function_digest": "d", "cut_reasons": None}}, {_KEY: "d"}) == ()


def test_pure_a_record_for_a_function_not_present_now_is_ignored() -> None:
    assert (
        own_recorded_cut_reasons({"a.py::gone": {"function_digest": "d", "cut_reasons": ["x"]}}, {_KEY: "d"})
        == ()
    )


@pytest.mark.parametrize("bad", [None, [], "x", 3, {_KEY: None}, {_KEY: "row"}, {_KEY: ["x"]}])
def test_pure_non_dict_input_never_raises(bad) -> None:
    assert own_recorded_cut_reasons(bad, {_KEY: "d"}) == ()
    assert own_recorded_cut_reasons({_KEY: {"function_digest": "d", "cut_reasons": ["x"]}}, bad) == ()


def test_pure_non_string_reasons_and_digests_are_skipped() -> None:
    assert own_recorded_cut_reasons(
        {_KEY: {"function_digest": "d", "cut_reasons": [1, None, "x"]}}, {_KEY: "d"}
    ) == ("x",)
    assert own_recorded_cut_reasons({_KEY: {"function_digest": 5, "cut_reasons": ["x"]}}, {_KEY: 5}) == ()


# ---------------------------------------------------------------- the accessor


def test_accessor_keys_methods_like_converge(tmp_path) -> None:
    src = "class C:\n    def m(self):\n        return 1\n"
    root = _project(tmp_path, src)
    node = ast.parse(src).body[0].body[0]
    _ledger(
        root,
        {
            "src/pkg/a.py::C.m": {
                "function_digest": function_digest(node),
                "cut_reasons": ["target_load_failed"],
            }
        },
    )
    assert target_recorded_cut_reasons(str(root), str(root / "src/pkg/a.py")) == ("target_load_failed",)


def test_accessor_no_target_or_unparsable_target_reads_nothing(tmp_path) -> None:
    root = _project(tmp_path, "def broken(:\n")
    _ledger(root, _record("collection_incomplete", "d"))
    assert target_recorded_cut_reasons(str(root), "") == ()
    assert target_recorded_cut_reasons(str(root), str(root / "src/pkg/a.py")) == ()
    assert target_recorded_cut_reasons(str(root), str(root / "nope.py")) == ()
