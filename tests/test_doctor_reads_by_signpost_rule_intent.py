"""Intent tests for #151: `doctor` reads recorded faults by the signpost's rule (#148).

THE DEFECT. `_doctor_green` read `recorded_cut_reasons(root, func_key)`: with a file-only target the
key is "" so it unioned the WHOLE ledger, and with `file::func` it read one key, neither checking the
digest. So `doctor src/pkg/b.py` said `stale_collection_failure` over a record on `a.py::clamp`
while `plan src/pkg/b.py` ran, and a renamed or edited function's old record still read.

THE FOUNDER'S RULINGS, 2026-12-03 (`docs/DOCTOR.md` §4): "Yes, doctor should" follow the signpost's
rule; `doctor a.py::double` with a current record on sibling `clamp`: "Yes: whole file, like plan";
`doctor` with no target: "None, like the signpost". Of 2026-12-02: only the target's own functions,
only those present now, only at the current digest.
"""

from __future__ import annotations

import ast
import json

import pytest

from Detective.cli import main
from Detective.pins import function_digest

_CLAMP = "def clamp(x, lo, hi):\n    if x < lo:\n        return lo\n    return min(x, hi)\n"
_A = _CLAMP + "\n\ndef double(x):\n    return x * 2\n"
_B = "def inc(x):\n    return x + 1\n"


def _digest(src: str) -> str:
    return function_digest(ast.parse(src).body[0])


def _project(tmp_path, a_src: str = _A):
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
        "from pkg.b import inc\n\n\ndef test_i():\n    assert inc(1) == 2\n"
    )
    return tmp_path


def _ledger(tmp_path, reason: str, digest: str) -> None:
    d = tmp_path / "tests" / "detective"
    d.mkdir(parents=True, exist_ok=True)
    row = {"function_digest": digest, "standing": "ungateable", "cut_reasons": [reason]}
    (d / "certificates.json").write_text(json.dumps({"src/pkg/a.py::clamp": row}))


@pytest.fixture(autouse=True)
def _cwd(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)


def _run(capsys, *args) -> tuple[int, str]:
    code = main(list(args))
    return code, capsys.readouterr().out


def _doctor(capsys, root, *target) -> tuple[int, str]:
    return _run(capsys, "doctor", "--green", *target, "--project-root", str(root))


_CASES = [
    ("collection_incomplete", "stale_collection_failure"),
    ("target_load_failed", "stale_load_failure"),
]


@pytest.mark.parametrize(("reason", "code"), _CASES)
def test_a_record_on_one_file_is_read_for_that_file_only_and_plan_agrees(
    tmp_path, capsys, reason, code
) -> None:
    root = _project(tmp_path)
    _ledger(root, reason, _digest(_CLAMP))
    doc_b, out_b = _doctor(capsys, root, "src/pkg/b.py")
    plan_b, _ = _run(capsys, "plan", "src/pkg/b.py", "--project-root", str(root))
    assert code not in out_b
    assert "clean" in out_b
    assert plan_b == 0
    doc_a, out_a = _doctor(capsys, root, "src/pkg/a.py")
    plan_a, _ = _run(capsys, "plan", "src/pkg/a.py", "--project-root", str(root))
    assert code in out_a
    assert doc_a == 2
    assert plan_a == 2
    assert doc_b == 0


@pytest.mark.parametrize(("reason", "code"), _CASES)
def test_a_sibling_function_target_reads_the_whole_file(tmp_path, capsys, reason, code) -> None:
    root = _project(tmp_path)
    _ledger(root, reason, _digest(_CLAMP))
    _doc_code, out = _doctor(capsys, root, "src/pkg/a.py::double")
    assert code in out


@pytest.mark.parametrize(("reason", "code"), _CASES)
def test_a_renamed_function_retires_its_record(tmp_path, capsys, reason, code) -> None:
    root = _project(tmp_path, _A.replace("clamp", "clip"))
    _ledger(root, reason, _digest(_CLAMP))
    _c, out = _doctor(capsys, root, "src/pkg/a.py")
    assert code not in out


@pytest.mark.parametrize(("reason", "code"), _CASES)
def test_an_edited_function_retires_its_record(tmp_path, capsys, reason, code) -> None:
    root = _project(tmp_path, _A.replace("return lo", "return lo + 0"))
    _ledger(root, reason, _digest(_CLAMP))
    _c, out = _doctor(capsys, root, "src/pkg/a.py")
    assert code not in out


@pytest.mark.parametrize(("reason", "code"), _CASES)
def test_no_target_reads_no_recorded_fault(tmp_path, capsys, reason, code) -> None:
    root = _project(tmp_path)
    _ledger(root, reason, _digest(_CLAMP))
    _c, out = _doctor(capsys, root)
    assert code not in out
