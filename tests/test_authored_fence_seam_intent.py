"""The authored seam's pure decision: an authored fence or equivalence, keyed by operator (Uroboros 5.1-U2a).

A person-authored resolution of a witness-less μ⁻ survivor crosses from the contract to Detective's converge
as a declaration: the operator the survivor carries, listed under the function's ``authored_fences`` or
``equivalences``. It is keyed by OPERATOR, not by the mutation diff, so it stays in force when the code is
re-written and the diff changes, where a diff-keyed flag would stop applying. :func:`authored_verdict` is the
one decision that reads the two lists. These tests state the intent, not the current branches: a fence is a
must-not and is never suppressed into an equivalence, even when the same operator is also listed as an
equivalence; an operator that neither list names carries no authored verdict, and a μ⁺ survivor (operator
``""``) is named by no list.

The function is called BY NAME here on purpose: converge consults only the tests that reference the target by
name, and the equivalence-only branch is reached by no other test it consults. Authored from intent, not
characterization.
"""

from __future__ import annotations

import json

import pytest

from Detective.audit import audit_suite
from Detective.cli import _parse_authored, main
from Detective.engine import classify_survivors, profile
from Detective.equivalents import add_flag, authored_verdict
from Detective.exits import Refusal
from Detective.ledger import file_digest, read_recent


def test_an_authored_fence_operator_is_a_fence():
    assert authored_verdict("neg", ("neg",), ()) == "fence"


def test_an_authored_equivalence_operator_is_an_equivalence():
    assert authored_verdict("abs", (), ("abs",)) == "equivalent"
    # The equivalence-only branch, with a fence present that does not name this operator.
    assert authored_verdict("y", ("x",), ("y",)) == "equivalent"


def test_an_operator_listed_in_both_is_a_fence_never_an_equivalence():
    assert authored_verdict("abs", ("abs",), ("abs",)) == "fence"


def test_an_operator_no_authored_list_names_carries_no_authored_verdict():
    assert authored_verdict("neg", ("abs",), ("round",)) == ""
    assert authored_verdict("neg", (), ()) == ""
    # A μ⁺ survivor carries the empty operator, which no authored list names.
    assert authored_verdict("", ("abs",), ("round",)) == ""


# ── the seam through the classifier: a witness-less μ⁻ survivor, keyed by its operator ──
# `square` returns x*x. Its →abs mutant, abs(x*x), equals x*x for every input, so no distinguishing witness
# exists and the survivor is candidate-equivalent. Its →neg, →const, →id, →type and →scale mutants are
# killable. The module name is unique to this file (the return-type harvest keys on the code object).
_SQUARE = "def square(x):\n    return x * x\n"


def _square_repo(tmp_path):
    (tmp_path / "auseam.py").write_text(_SQUARE)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_auseam.py").write_text(
        "from auseam import square\n\n\ndef test_zero():\n    assert square(0) == 0\n"
    )
    (tmp_path / "pyproject.toml").write_text(
        "[tool.pytest.ini_options]\ntestpaths = ['tests']\nmarkers = ['detective: generated']\n"
    )
    return str(tmp_path), "auseam.py"


def _survivor(profiled, operator):
    return next(rec for rec in profiled.value_survivor_records if rec.get("operator") == operator)


def test_a_witness_less_survivor_whose_operator_is_an_authored_fence_is_an_authored_fence(tmp_path):
    root, f = _square_repo(tmp_path)
    r = profile(f, "square", root, use_cache=False, two_sign=True)
    abs_diff = _survivor(r, "abs")["diff_summary"]
    rep = classify_survivors(
        f,
        "square",
        root,
        profile_result=r,
        two_sign=True,
        authored={"square": {"authored_fences": ("abs",), "equivalences": ()}},
    )
    assert abs_diff in rep.authored_fence
    assert abs_diff not in rep.manual_equivalent
    assert not [v for v in rep.verdicts if v.operator == "abs"]


def test_a_witness_less_survivor_whose_operator_is_an_authored_equivalence_is_suppressed(tmp_path):
    root, f = _square_repo(tmp_path)
    r = profile(f, "square", root, use_cache=False, two_sign=True)
    abs_diff = _survivor(r, "abs")["diff_summary"]
    rep = classify_survivors(
        f,
        "square",
        root,
        profile_result=r,
        two_sign=True,
        authored={"square": {"authored_fences": (), "equivalences": ("abs",)}},
    )
    assert abs_diff in rep.manual_equivalent
    assert abs_diff not in rep.authored_fence
    assert not [v for v in rep.verdicts if v.operator == "abs"]


def test_a_killable_survivor_keeps_its_witness_when_its_operator_is_authored(tmp_path):
    # Proof outranks a declaration: a demonstrated violation is a gap, never a fence or a suppression.
    root, f = _square_repo(tmp_path)
    r = profile(f, "square", root, use_cache=False, two_sign=True)
    neg_diff = _survivor(r, "neg")["diff_summary"]
    rep = classify_survivors(
        f,
        "square",
        root,
        profile_result=r,
        two_sign=True,
        authored={"square": {"authored_fences": ("neg",), "equivalences": ("neg",)}},
    )
    neg_verdicts = [v for v in rep.verdicts if v.operator == "neg"]
    assert neg_verdicts and all(v.killable for v in neg_verdicts)
    assert neg_diff not in rep.authored_fence
    assert neg_diff not in rep.manual_equivalent


def test_with_no_authored_declaration_the_classification_is_unchanged(tmp_path):
    # An authored set that names other functions, or none at all, reads the same as no set: the lookup is
    # by qualname, and an entry for another function is not this function's declaration.
    root, f = _square_repo(tmp_path)
    r = profile(f, "square", root, use_cache=False, two_sign=True)

    def shape(rep):
        return (
            sorted((v.mutant_id, v.killable) for v in rep.verdicts),
            rep.unclassified,
            rep.manual_equivalent,
            rep.authored_fence,
        )

    bare_report = classify_survivors(f, "square", root, profile_result=r, two_sign=True)
    bare = shape(bare_report)
    elsewhere = shape(
        classify_survivors(
            f,
            "square",
            root,
            profile_result=r,
            two_sign=True,
            authored={"some_other_function": {"authored_fences": ("abs",), "equivalences": ("neg",)}},
        )
    )
    assert bare == elsewhere
    assert not bare[2] and not bare[3]  # nothing suppressed, nothing fenced
    # the abs survivor is the unflagged candidate it was before the seam existed
    assert [v for v in bare_report.verdicts if v.operator == "abs" and not v.killable]


def test_a_recorded_flag_still_routes_when_no_authored_declaration_names_the_survivor(tmp_path):
    root, f = _square_repo(tmp_path)
    r = profile(f, "square", root, use_cache=False, two_sign=True)
    abs_diff = _survivor(r, "abs")["diff_summary"]
    add_flag(root, r.function_key, abs_diff, verdict="fence")
    rep = classify_survivors(f, "square", root, profile_result=r, two_sign=True)
    assert abs_diff in rep.authored_fence


def test_an_authored_equivalence_outranks_a_recorded_fence_flag_on_the_same_survivor(tmp_path):
    # The contract is the source: the authored declaration is tried first, then the flag store.
    root, f = _square_repo(tmp_path)
    r = profile(f, "square", root, use_cache=False, two_sign=True)
    abs_diff = _survivor(r, "abs")["diff_summary"]
    add_flag(root, r.function_key, abs_diff, verdict="fence")
    rep = classify_survivors(
        f,
        "square",
        root,
        profile_result=r,
        two_sign=True,
        authored={"square": {"authored_fences": (), "equivalences": ("abs",)}},
    )
    assert abs_diff in rep.manual_equivalent
    assert abs_diff not in rep.authored_fence


def test_audit_counts_the_authored_fence_and_the_authored_equivalence(tmp_path):
    root, f = _square_repo(tmp_path)
    fenced = audit_suite(
        f,
        "square",
        root,
        two_sign=True,
        authored={"square": {"authored_fences": ("abs",), "equivalences": ()}},
    )
    assert fenced.authored_fence == 1
    assert fenced.manual_equivalent == 0
    suppressed = audit_suite(
        f,
        "square",
        root,
        two_sign=True,
        authored={"square": {"authored_fences": (), "equivalences": ("abs",)}},
    )
    assert suppressed.authored_fence == 0
    assert suppressed.manual_equivalent == 1


# ── the file: parsed like --input, a malformed one is a usage refusal, never an empty declaration ──
def test_the_authored_file_parses_to_the_declared_lists(tmp_path):
    path = tmp_path / "authored.json"
    path.write_text(json.dumps({"square": {"authored_fences": ["abs"], "equivalences": ["neg"]}}))
    assert _parse_authored(str(path)) == {"square": {"authored_fences": ("abs",), "equivalences": ("neg",)}}


def test_a_key_an_entry_leaves_out_declares_nothing(tmp_path):
    path = tmp_path / "authored.json"
    path.write_text(json.dumps({"square": {"equivalences": ["abs"]}}))
    assert _parse_authored(str(path)) == {"square": {"equivalences": ("abs",)}}


@pytest.mark.parametrize(
    "body",
    [
        "not json at all",
        "[]",  # the top level is not an object keyed by qualname
        '{"square": ["abs"]}',  # an entry that is not an object
        '{"square": {"authored_fences": "abs"}}',  # a bare string, which `in` would match by character
        '{"square": {"equivalences": [1]}}',  # an operator that is not a string
    ],
)
def test_a_malformed_authored_file_is_a_usage_refusal(tmp_path, body):
    path = tmp_path / "authored.json"
    path.write_text(body)
    with pytest.raises(Refusal) as exc:
        _parse_authored(str(path))
    assert exc.value.cause == "usage_error"
    assert exc.value.code == 2


def test_an_unreadable_authored_file_is_a_usage_refusal(tmp_path):
    with pytest.raises(Refusal) as exc:
        _parse_authored(str(tmp_path / "missing.json"))
    assert exc.value.cause == "usage_error"


@pytest.mark.parametrize(
    "body",
    [
        '{"square": {"authored_fences": [""]}}',  # a blank fence
        '{"square": {"equivalences": [""]}}',  # a blank equivalence would suppress every μ⁺ survivor
    ],
)
def test_a_blank_operator_is_a_usage_refusal(tmp_path, body):
    # A μ⁺ survivor carries the empty operator, so a blank declared operator would match every such survivor.
    path = tmp_path / "authored.json"
    path.write_text(body)
    with pytest.raises(Refusal) as exc:
        _parse_authored(str(path))
    assert exc.value.cause == "usage_error"
    assert exc.value.code == 2
    assert "non-empty operator strings" in exc.value.message


def test_the_audit_verb_refuses_a_malformed_authored_file_with_exit_two(tmp_path, capsys):
    root, f = _square_repo(tmp_path)
    bad = tmp_path / "bad.json"
    bad.write_text('{"square": "abs"}')
    with pytest.raises(SystemExit) as exc:
        main(["audit", f"{f}::square", "--two-sign", "--authored", str(bad), "--project-root", root])
    assert exc.value.code == 2
    # The refusal is the authored file's, not a target error that happened to share the exit code.
    assert "--authored" in capsys.readouterr().err


# ── the run-state ledger: a changed authored file reads as changed ground, and only when it was given ──
def test_the_ledger_digests_the_authored_file_when_given_and_not_otherwise(tmp_path):
    root, f = _square_repo(tmp_path)
    auth = tmp_path / "authored.json"
    target = f"{f}::square"
    auth.write_text(json.dumps({"square": {"authored_fences": ["abs"], "equivalences": []}}))
    main(["audit", target, "--two-sign", "--authored", str(auth), "--project-root", root])
    first = read_recent(root)[-1]["state"]
    assert first["authored"] == file_digest(str(auth))
    auth.write_text(json.dumps({"square": {"authored_fences": [], "equivalences": ["abs"]}}))
    main(["audit", target, "--two-sign", "--authored", str(auth), "--project-root", root])
    second = read_recent(root)[-1]["state"]
    assert second["authored"] == file_digest(str(auth))
    assert second["authored"] != first["authored"]
    main(["audit", target, "--two-sign", "--project-root", root])
    assert "authored" not in read_recent(root)[-1]["state"]
