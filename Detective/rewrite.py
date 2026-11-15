"""Old-vs-new preservation gate for ARBITRARY rewrites (issue #37).

Detective's ``decompose`` transform has a built-in old-vs-new proof: converge the original, trial-
write the extraction, rerun the target-specific proof suite. An arbitrary external/model rewrite has
no such gate — converging the rewritten source characterizes what it NOW does, never whether that
matches the original, and the pre-existing pytest file stays green precisely because no witness
exercised the newly introduced predicate. This module closes that gap with a two-step protocol:

  1. ``receipt`` records the ORIGINAL — its proof basis, its source (so the old implementation can be
     RUN), its policy and operator-universe size — into a JSON file, before the rewrite.
  2. ``verify-rewrite`` checks a rewrite against that receipt: it replays the old obligations on the
     new source, profiles the new source for dimensions the old proof never covered, and for each new
     distinguishing input evaluates OLD and NEW at the same value — reporting equality / difference /
     abstention rather than silently learning the new behaviour.

The verdict never upgrades "no witness found" to "preserved": a new dimension or an old/new
difference refuses automatic preservation, and replacing the receipt requires explicit acceptance.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any

from Wesker.monitoring import MonitoringUnavailable

from .process_state import declared_roots, restores_process_state

_RECEIPT_SCHEMA = "detective-rewrite-receipt/1"


@dataclass(frozen=True)
class RewriteReceipt:
    """A signed-in-spirit snapshot of a function's specification BEFORE an arbitrary rewrite (#37).

    Carries the original SOURCE — not just a digest — so ``verify-rewrite`` can execute the old
    implementation and compare it to the new one at a distinguishing input. Everything else binds the
    claim: which proof suite discharged the obligations, under which Wesker policy, over how large an
    operator universe, and whether that basis actually verified green when the receipt was taken.
    """

    function: str  # "file.py::fn", relative to project root
    original_source: str  # the function's exact source text — the OLD implementation, runnable
    source_digest: str  # sha256 of original_source — detects an unchanged/again-rewritten target
    function_digest: str  # AST digest (pins.function_digest) — position-independent identity
    policy_id: str | None  # Wesker mutation policy the obligations were measured under
    universe_size: int  # operator-universe size the original spanned
    proof_suite: tuple[str, ...]  # proof-basis paths (relative) that discharged the obligations
    proof_status: str  # the verification status when recorded (should be "passed")
    functionally_complete: bool  # was the original mutation-complete when the receipt was taken
    # (relpath, sha256) of each proof file's CONTENT at receipt time (#37). Freezes the basis so
    # verify-rewrite can refuse when a proof file changed since the receipt — otherwise a
    # post-receipt edit that suppresses a new dimension could help produce a false PRESERVED.
    # Defaulted () for pre-#37 receipts, which read as `unfrozen` (a weaker claim, never PRESERVED).
    proof_digests: tuple[tuple[str, str], ...] = ()
    # The runner's OWN node-ID proof basis (#58): each test the FINAL verification collected as
    # (node_id, content digest) — the complete proof suite (generated + hand-written) at pytest's own
    # granularity, from the `Wesker.verification_manifest` plugin in the verification subprocess.
    # Freezes the basis by TEST IDENTITY across ALL obligation classes, so a rewrite that suppresses a
    # line/arc-only owner (invisible to the kill-matrix-derived `proof_digests`) is caught. Empty when
    # the run had no green verification to collect under; verify-rewrite then rests on `proof_digests`.
    node_basis: tuple[tuple[str, str], ...] = ()
    # The argument-order BUDGET's standing when the baseline was measured (Wesker policy 7).
    # ``None`` is load-bearing and must stay the default: a receipt taken before this field existed
    # does not know whether questions were withheld, and defaulting it to "nothing withheld" would
    # rebuild — at the serialization boundary — the very blur this pair of fields exists to remove.
    # Absent here means UNKNOWN, exactly as an absent ``proof_digests`` means `unfrozen` and never
    # "the basis is intact".
    swap_budget: str | None = None
    swap_withheld: int | None = None
    schema: str = _RECEIPT_SCHEMA

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2, default=str)

    @staticmethod
    def from_json(text: str) -> RewriteReceipt:
        """Load a receipt AND validate its integrity at the load boundary (#37).

        The old loader silently *coerced* ``schema`` to the current value and never recomputed the
        source digest, so a foreign or hand-tampered JSON loaded as a trusted receipt. Now the
        schema is read (not forced) and the self-consistent gates (schema + source-digest) run via
        the pinned :func:`receipt_refusal`; an integrity failure raises rather than loading a receipt
        ``verify-rewrite`` would later trust.
        """
        d = json.loads(text)
        schema = d.pop("schema", None)
        d["proof_suite"] = tuple(d.get("proof_suite", ()))
        # JSON stores tuples as lists; restore (path, digest) PAIRS. Absent on a pre-#37 receipt →
        # () → `unfrozen` downstream, never silently trusted as a frozen basis.
        d["proof_digests"] = tuple(tuple(x) for x in d.get("proof_digests", ()))
        rec = RewriteReceipt(**d, schema=schema if isinstance(schema, str) else "")
        # requested_key == receipt.function: identity is trivially satisfied here (we have no target
        # yet), so only the self-contained schema/digest gates can fire at load time.
        reason = receipt_refusal(
            rec.schema, rec.original_source, rec.source_digest, rec.function, rec.function
        )
        if reason is not None:
            raise ValueError(f"invalid rewrite receipt: {reason}")
        return rec


def receipt_refusal(
    schema: str,
    original_source: str,
    source_digest: str,
    receipt_function: str,
    requested_key: str,
) -> str | None:
    """Reasons a receipt must be REFUSED for a target BEFORE any verification runs (#37, pure — pinned).

    A receipt is a claim about exactly ONE function. Nothing bound the receipt to the requested
    target, so a receipt for ``a.py::a`` could be replayed against ``b.py::b`` and reported
    ``PRESERVED`` for ``a.py::a`` — a preservation certificate about a function that was never
    examined. Three self-checking gates close that hole, in order of how fundamental the breach is:

    * ``schema`` — the JSON is not a receipt this version understands (a foreign/newer artifact).
    * ``source_digest`` — the recorded source does not hash to its recorded digest: the receipt is
      corrupt or was hand-edited, so its ``original_source`` (which the old implementation is RUN
      from) cannot be trusted.
    * identity — ``receipt_function`` is not the ``requested_key`` under verification: the receipt
      describes a different function entirely.

    Returns the human-readable reason to refuse, or ``None`` when the receipt is well-formed AND
    bound to exactly this target. Every gate is 'refuse', never 'measure' — absence of a match can
    never become a silent pass.
    """
    if schema != _RECEIPT_SCHEMA:
        return f"unrecognized receipt schema {schema!r} (expected {_RECEIPT_SCHEMA!r})"
    if hashlib.sha256(original_source.encode("utf-8")).hexdigest() != source_digest:
        return "receipt source digest does not match its recorded source — corrupt or tampered receipt"
    if receipt_function != requested_key:
        return (
            f"receipt is for {receipt_function!r}, but verification was requested for "
            f"{requested_key!r} — a receipt binds to exactly one function"
        )
    return None


def receipt_load_refusal(text: str, expected_schema: str) -> str:
    """Why a receipt FILE cannot be loaded at all, "" when it can (#57, pure — pinned).

    :func:`receipt_refusal` gates a receipt that already exists as an object. Everything that
    goes wrong BEFORE that — unparseable JSON, a JSON array where an object belongs, a foreign
    schema, a digest that does not match its own recorded source — reached the CLI as a raised
    exception, so `verify-rewrite` printed a traceback and, under ``--json``, printed NOTHING at
    all. A caller cannot consume a refusal state the tool never emitted, and a traceback is not
    a verdict: the whole point of a typed-outcome contract is that every ending is one of the
    named ones.

    Returns a STABLE CODE, not prose. These are consumed by callers deciding what to do next,
    and a message that reads well is worth nothing if it changes between versions:

    * ``malformed_json``  — not JSON at all.
    * ``not_an_object``   — valid JSON of the wrong shape (a list, a bare string, null).
    * ``missing_schema``  — no ``schema`` key, or one that is not a non-empty string.
    * ``unknown_schema``  — a receipt some other version wrote.
    * ``bad_fields``      — required fields absent or of the wrong type.
    * ``digest_mismatch`` — the recorded source does not hash to its recorded digest, so the
      original implementation this receipt would be REPLAYED from cannot be trusted.

    Ordered from the most fundamental breach outward, because a later check cannot be meaningful
    once an earlier one has failed: there is no schema to read in a file that is not JSON, and no
    digest to compare without a source field to hash.

    ``expected_schema`` is a parameter rather than a module read so the whole contract sits
    inside a literal grammar and can be pinned — the same split as `resolve_test_id` upstream.
    """
    try:
        parsed = json.loads(text)
    except ValueError:
        return "malformed_json"
    if not isinstance(parsed, dict):
        return "not_an_object"
    schema = parsed.get("schema")
    if not isinstance(schema, str) or not schema:
        return "missing_schema"
    if schema != expected_schema:
        return "unknown_schema"
    source = parsed.get("original_source")
    digest = parsed.get("source_digest")
    if not isinstance(source, str) or not isinstance(digest, str):
        return "bad_fields"
    if hashlib.sha256(source.encode("utf-8")).hexdigest() != digest:
        return "digest_mismatch"
    return ""


@dataclass(frozen=True)
class RewriteVerification:
    """The typed outcome of verifying a rewrite against a receipt (#37)."""

    # PRESERVED | CHANGED | UNREVIEWED | ABSTAIN
    # | STALE_RECEIPT | BASIS_MOVED | POLICY_MOVED | INVALID_RECEIPT
    verdict: str
    function: str
    proof_replayed: str  # the pytest status of replaying the old proof suite on the NEW source
    new_dimensions: tuple[str, ...]  # killable mutants the old proof does not kill on the new source
    differences: tuple[str, ...]  # inputs where OLD and NEW implementations produced different results
    abstentions: tuple[str, ...]  # inputs where old-vs-new could not be safely compared
    note: str = ""
    # WHY a verdict was reached, as a machine-readable code, when the verdict alone under-determines
    # it. ABSTAIN has several causes with different remedies ("baseline_order_withheld" cannot be
    # fixed by re-running; "order_census_unavailable" needs a newer engine), and injectivity applies
    # to the WHOLE reported assessment — so the cause travels as its own field rather than forcing
    # each one into a separate top-level verdict, and a `--json` consumer can branch on it.
    reason: str = ""

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2, default=str)


def residual_abstentions(
    unclassified: list[str], candidate_ids: list[str], crash_class_ids: list[str]
) -> list[str]:
    """The residual survivors that withhold PRESERVED, each named by what it is (B-classes, pure — pinned).

    A PRESERVED verdict claims the rewrite keeps every pinned value, so every survivor whose value no
    proof pins abstains, by id: an UNCLASSIFIED one (the search could not run on it), an unresolved
    CANDIDATE-equivalent (KNOWABILITY §10: a certificate modulo it is conditional on its equivalence),
    and — since B-classes — the CRASH CLASS (NEGATIVE_SPECIFICATION Def. 1.4: a crash pins only that the
    mutant executed differently, never what it computes). A PROVEN equivalence (identical to the
    original) is not a condition and never abstains. Order: unclassified, candidates, crash class.
    """
    return (
        [f"unclassified:{u}" for u in unclassified]
        + [f"candidate-equivalent:{m}" for m in candidate_ids]
        + [f"crash-class:{m}" for m in crash_class_ids]
    )


def rewrite_verdict(
    receipt_valid: bool,
    classification_ran: bool,
    proof_replayed_ok: bool,
    new_dimensions: int,
    differences: int,
    abstentions: int,
    order_clear: bool = True,
) -> str:
    """The rewrite-preservation verdict (issue #37, pure — Detective-pinned).

    PRESERVED is the STRONGEST claim and the hardest to earn: it requires POSITIVE evidence on EVERY
    axis, so absence of evidence can never masquerade as it. In order of severity —

    * ABSTAIN when the check could not be MADE: the receipt is not a valid baseline (the original was
      not itself a complete, green-verified proof, so replaying its obligations proves nothing), OR
      survivor classification could not run (a raised/None report is 'we did not look', never 'we
      looked and found zero new dimensions'). This is the soundness gate: no measurement, no verdict.
    * CHANGED when a difference is PROVEN: the old proof suite fails on the new source, or old and new
      disagree at a distinguishing input.
    * UNREVIEWED when the new source added a behavioural dimension the receipt never covered.
    * ABSTAIN again for any residual that could not be compared (unclassified / candidate-equivalent
      survivors fold into ``abstentions``).
    * PRESERVED only when ALL hold: valid baseline, classification ran, proof replays green, no new
      dimension, no difference, no abstention, and the baseline's argument-order evidence is clear.

    ``order_clear=False`` says the BASELINE had unasked argument-order questions, or could not
    report whether it did (see :func:`order_evidence_standing`). It withholds PRESERVED and nothing
    more — the "unverified but not failing" grade.

    ITS POSITION IS THE POINT, and getting it wrong would be worse than the hole it closes. It sits
    BELOW the ``CHANGED`` branch and is never folded into ``receipt_valid``: a difference there is a
    DIRECT OBSERVATION — both implementations executed at a concrete input — not an inference from
    baseline quality, so a weak baseline must not be able to suppress it. Folded in above, a rewrite
    that provably broke something would report ABSTAIN, hiding the very difference the supplied
    input was requested to expose. (The same argument arguably applies to the existing
    ``receipt_valid`` causes above; that is pinned behaviour, left alone deliberately and recorded
    as an open question in the intent tests rather than quietly changed here.)
    """
    if not receipt_valid or not classification_ran:
        return "ABSTAIN"
    if not proof_replayed_ok or differences > 0:
        return "CHANGED"
    if new_dimensions > 0:
        return "UNREVIEWED"
    if abstentions > 0:
        return "ABSTAIN"
    if not order_clear:
        return "ABSTAIN"
    return "PRESERVED"


def verify_rewrite_replay_row_shown(proof_replayed: str) -> str:
    """Whether the "· proof replay" row describes a replay that actually RAN (#C, pure — pinned).

    Split out because `_format_rewrite` printed the row UNCONDITIONALLY — so an early-return verdict,
    which never replays anything, rendered "the original suite ran skipped on the rewritten source":
    misleading on both counts (no replay ran, and on a STALE_RECEIPT there is no rewritten source).

    Named code, not a bool:
      * ``ran``     — a replay produced a status ("passed" / "failed" / "no_tests"): show the row.
      * ``skipped`` — no replay ran: an early-return verdict (STALE_RECEIPT / BASIS_MOVED carry
                      ``proof_replayed="skipped"``) or a pre-replay refusal (INVALID_RECEIPT carries
                      ``proof_replayed=""``). The row would describe a replay that did not happen.
    """
    return "ran" if proof_replayed and proof_replayed != "skipped" else "skipped"


def verify_rewrite_note_shown(verdict: str) -> str:
    """Whether the trailing note LINE adds information beyond the verdict message (#C, pure — pinned).

    STALE_RECEIPT set BOTH a verdict message ("nothing was rewritten — the current source is identical
    to the receipt's original") AND a note that is the same fact reversed ("the current source is
    identical to the receipt's original — nothing was rewritten"), so `_format_rewrite` printed the
    claim twice. The note stays in the data (it is real, and `--json` carries it); this gates only the
    rendered line.

    Named code, not a bool:
      * ``show``      — the note carries information the verdict message defers to (INVALID_RECEIPT's
                        message ends "see the reason below") or IS the only message (BASIS_MOVED has no
                        verdict-message entry), so it must print.
      * ``redundant`` — STALE_RECEIPT: the verdict message already states the note's fact; printing the
                        note repeats it. Suppress the rendered line.
    """
    return "redundant" if verdict == "STALE_RECEIPT" else "show"


def verify_rewrite_exit(verdict: str, reason: str = "") -> int:
    """The ``detective verify-rewrite`` exit code from its verdict and, for an ABSTAIN, the cause that
    decided it (B-exit; pure — pinned). The code is the exit table's (`exits.rewrite_exit_cause`), never a
    map kept here:

      * ``0`` — ``PRESERVED``: preservation established on every axis.
      * ``1`` — ``CHANGED`` / ``UNREVIEWED``: a DETERMINED negative. A real gap CI must catch.
      * ``2`` — ``INVALID_RECEIPT`` / ``STALE_RECEIPT`` / ``BASIS_MOVED`` / ``POLICY_MOVED``: the receipt is
        unusable as given; regenerate it (CD §3.1, row 2).
      * ``ABSTAIN`` — each cause takes its OWNER's code (entries 70, 136, 151), where it used to be ``3``
        for every one: a receipt taken over a failing floor is ``1`` (fix the test or the code, then
        re-take); one not completely pinned ``1``; a proof that did not verify green ``3``; an unfrozen
        basis, an unestablished policy or an unrecorded order census ``2`` (re-take the receipt); a
        rewritten source that will not load ``2``; a classification that did not run or was not valid
        ``3``; withheld argument-order questions ``1`` (supply the distinguishing input). An ABSTAIN no
        `abstain_reason` code decided (unresolved residuals) has no ruling and keeps its ``3``.

    An unrecognized verdict is never a pass: the table reads an unknown cause as never-success.
    """
    from .exits import exit_code, rewrite_exit_cause

    return exit_code([rewrite_exit_cause(verdict, reason)])


def basis_freshness(frozen: dict[str, str], current: dict[str, str]) -> str:
    """Whether the proof basis a receipt froze still describes the files on disk (#37, pure — pinned).

    The receipt's obligations were discharged by a specific proof SUITE. Storing only its file
    PATHS let ``verify-rewrite`` replay whatever those paths contain NOW — so a test added or edited
    AFTER the receipt could suppress a newly introduced dimension and help produce a false
    ``PRESERVED``. Freezing each proof file's content digest lets a consumer refuse when the basis
    has moved out from under the claim.

    Three states, because "the receipt did not freeze the basis", "it froze it and the basis moved",
    and "it froze it and the basis is intact" are different facts a verdict must keep apart:

    * ``unfrozen`` — the receipt carries no digests (a pre-#37 receipt). The basis cannot be
      confirmed unchanged, so a caller must not let it reach PRESERVED — but this is a MISSING
      capability, not a detected change, and is named so rather than conflated with a real move.
    * ``moved`` — a frozen file's current digest differs, or the file is gone. The obligations no
      longer describe what would be replayed; preservation is unprovable against a basis that
      changed.
    * ``fresh`` — every frozen file is present with its recorded digest. The basis a caller is
      about to replay is exactly the one the receipt's obligations were measured against.
    """
    if not frozen:
        return "unfrozen"
    for path, digest in frozen.items():
        if current.get(path) != digest:
            return "moved"
    return "fresh"


# What each non-clear argument-order standing MEANS to a reader, and what to do about it. The
# remedy is cause-specific on purpose: ABSTAIN's generic advice is "re-run", and for a withheld
# baseline re-running is futile — the budget withholds identically every time. Printing "re-run"
# there would be the same defect as a remedy that cannot be followed.
_ORDER_STANDING_SAID = {
    "baseline_order_withheld": (
        "the baseline left argument-order questions unasked (a per-call-site budget) — preservation "
        "cannot be established over questions nobody asked. Re-running will not change this: supply "
        "a distinguishing --input and re-take the receipt, or narrow the call's interface"
    ),
    "order_census_unavailable": (
        "the baseline's engine could not report whether argument-order questions were withheld — "
        "that is unknown, not zero, so preservation cannot rest on it. Re-take the receipt under an "
        "engine that reports the census"
    ),
    "unrecorded": (
        "this receipt predates argument-order budget recording, so what it left unasked is unknown "
        "— re-take the receipt to establish it"
    ),
}


def order_evidence_standing(receipt_swap_budget: str | None) -> str:
    """What the baseline's argument-order evidence permits a rewrite verdict to CLAIM
    (pure — pinned).

    A receipt records that the engine asked every pair of positional arguments it could — or that a
    per-call-site budget declined some. Until now nothing carried that into the verdict, so a
    baseline with KNOWN unasked questions could still ground ``PRESERVED``. Measured: a six-argument
    wrapper whose suite is degenerate across the withheld pair returns ``PRESERVED`` for a rewrite
    that computes 66 where the original computes 91. Worse, whether that rewrite is caught at all
    depends on whether some unrelated test's input happens to separate those positions — so the
    verdict was decided by luck, and said so nowhere.

    Four codes. Only the first may support preservation; the rest are causes for ABSTAIN, and they
    stay apart because a reader acts differently on each:

    * ``clear`` — every pair was asked. Nothing is owed on this axis.
    * ``baseline_order_withheld`` — the budget declined pairs the baseline therefore never pinned.
      Remedy: supply a distinguishing input and re-take the receipt. RE-RUNNING CHANGES NOTHING —
      the budget withholds identically every time — so a renderer must not print "re-run" here.
    * ``order_census_unavailable`` — the engine could not report whether anything was withheld.
      The absence of a measurement, not a measurement of zero. Remedy: a newer engine.
    * ``unrecorded`` — the receipt predates the field. Remedy: re-take the receipt.

    None of these is a failure, and none may be read as one: they are the honest "unverified" grade
    for a question the policy declined to ask, which is a different fact from a rewrite that broke
    something. Nothing here may outrank a DIRECTLY OBSERVED difference — that is the caller's
    ordering obligation, not this decision's.
    """
    if receipt_swap_budget is None:
        return "unrecorded"
    if receipt_swap_budget == "unavailable":
        return "order_census_unavailable"
    if receipt_swap_budget in ("budgeted_partial", "budgeted_none"):
        return "baseline_order_withheld"
    return "clear"


def policy_identity(receipt_policy_id: str | None, current_policy_id: str | None) -> str:
    """Whether the receipt's obligations were measured under the questions THIS run asks
    (#37, pure — pinned).

    A receipt records ``policy_id`` (issue #14: "complete" means specified under THIS versioned
    Wesker mutation policy, never universality beyond it) — and until now NOTHING read it back.
    So a receipt taken under policy 6 could be verified after a policy bump, and the new-dimension
    scan would run the NEW question set while the verdict spoke for the old one. The failure is
    asymmetric and silent in the dangerous direction: the engine that grows a question cannot find
    what the receipt never asked, and the engine that drops one reports a completeness the receipt
    did not have. This is the same defect class as :func:`receipt_refusal` and
    :func:`basis_freshness` — binding a claim to the conditions it was actually measured under.

    Four states, because the ways to be unable to compare are not one fact and do not share a
    remedy — checked most-fundamental first, as ``receipt_refusal`` orders its gates:

    * ``unversioned`` — the INSTALLED engine publishes no policy id (``wesker_policy_id()`` returns
      ``None`` on a pre-policy Wesker). This run cannot name the question set it is about to measure
      under, so no comparison is possible at all, whatever the receipt holds. A missing capability
      here, not a detected change; the remedy is the engine, not the receipt.
    * ``unrecorded`` — the RECEIPT names no policy (a pre-#14 receipt). The engine can name its
      own; there is simply nothing to check it against. The remedy is to re-take the receipt.
    * ``moved`` — both name a policy and they differ. The obligations were measured against a
      different set of questions than this verification will ask. Preservation is unprovable
      across that gap, exactly as it is across a proof basis that moved.
    * ``match`` — the recorded policy is the one this run measures under.

    An empty id is no id: it reads as absent rather than as a value that could coincidentally
    compare equal. Nothing here is 'measure anyway' — absence never becomes a silent pass.
    """
    if not current_policy_id:
        return "unversioned"
    if not receipt_policy_id:
        return "unrecorded"
    if receipt_policy_id != current_policy_id:
        return "moved"
    return "match"


def _node_file_digest(root: str, node_id: str) -> str:
    """The current content digest of the file a pytest node id addresses, matching how Wesker's
    manifest froze it (#58): realpath + a 16-char sha256 of content, "" when unreadable.

    The node-ID basis stores each item's ORIGIN digest (the proof FILE's content), so a node whose
    file no longer reads that way has MOVED — the ``""`` for an unreadable/gone file matches no frozen
    digest, which :func:`basis_freshness` reads as ``moved``, exactly as the file-level gate does.
    """
    rel = node_id.rsplit("::", 1)[0]
    try:
        with open(os.path.realpath(os.path.join(root, rel)), "rb") as fh:
            return hashlib.sha256(fh.read(), usedforsecurity=False).hexdigest()[:16]
    except OSError:
        return ""


def _function_source(file_full: str, function: str) -> tuple[str, Any, str] | None:
    """(source_text, node, qualname) for ``function`` in the file, or None if not found.

    ``qualname`` is the resolver's own name for the target (``Class.method`` for methods) — the same
    string ``converge`` stamps into a receipt's ``function`` key, so a caller can reconstruct that
    key and bind a receipt to exactly this target.
    """
    from .engine import _resolve

    with open(file_full, encoding="utf-8") as fh:
        text = fh.read()
    tree = ast.parse(text, filename=file_full)
    qualname, node = _resolve(tree, function)
    if node is None or qualname is None:
        return None
    seg = ast.get_source_segment(text, node)
    return (seg or "", node, qualname)


def receipt_proof_status(floor_failing: bool, verification_status: str, functionally_complete: bool) -> str:
    """The ``proof_status`` a receipt records for its baseline (#114, pure — pinned).

    Split out because three facts decide it and their order is the point. A failing floor is named
    FIRST and never folded into "passed": converge skips verification over it, so a mutation-complete
    run with no verification would otherwise read as a sound baseline that verify-rewrite could
    PRESERVE against while the code fails its intent test.

      "floor_failing"   a test that is this function's business fails on current code
      <the status>      the final verification's own status (``passed``, ``tests_failed``, ...)
      "passed"          no verification ran (``verification_status`` is "") and the run is complete
      "unverified"      no verification ran and the run is not complete
    """
    if floor_failing:
        return "floor_failing"
    if verification_status:
        return verification_status
    return "passed" if functionally_complete else "unverified"


def make_receipt(
    file: str,
    function: str,
    project_root: str = ".",
    *,
    notify: Callable[[str], None] | None = None,
    proof_out: list[Any] | None = None,
) -> RewriteReceipt:
    """Record the CURRENT function as the baseline a later rewrite is checked against (#37).

    Converges the target first, so the receipt's proof basis is the mutation-complete suite (the same
    obligations ``decompose`` would prove against) and the verification status is real, not assumed.

    ``proof_out`` (B-exit), when given, receives the converge result the receipt was taken over, so the
    ``receipt`` verb can name the causes of a weak baseline by their owners without the artifact carrying
    a field it does not need.
    """
    from . import pins
    from .converge import converge
    from .decompose_apply import _covering_test_files, _kill_matrix

    root = os.path.abspath(project_root)
    full = file if os.path.isabs(file) else os.path.join(root, file)
    fs = _function_source(full, function)
    if fs is None:
        raise LookupError(f"function {function!r} not found in {file}")
    original_source, node, _qualname = fs

    conv = converge(file, function, project_root, notify=notify)
    if proof_out is not None:
        proof_out.append(conv)
    proof: list[str] = []
    if conv.written_path:
        proof.append(os.path.relpath(conv.written_path, root))
    proof.extend(_covering_test_files(root, _kill_matrix(file, function, project_root), conv.line_owner_ids))
    proof_paths = tuple(dict.fromkeys(proof))

    def _content_digest(rel: str) -> str:
        try:
            with open(os.path.join(root, rel), "rb") as fh:
                return hashlib.sha256(fh.read()).hexdigest()
        except OSError:
            return ""  # unreadable now -> a digest nothing matches -> `moved` if it reappears

    # Freeze the basis (#37): each proof file's content digest, so verify-rewrite can refuse a
    # basis that changed since the receipt rather than replay whatever the paths hold later.
    proof_digests = tuple((p, _content_digest(p)) for p in proof_paths)
    ver = conv.verification
    return RewriteReceipt(
        function=conv.function,
        original_source=original_source,
        source_digest=hashlib.sha256(original_source.encode("utf-8")).hexdigest(),
        function_digest=pins.function_digest(node),
        policy_id=conv.policy_id,
        universe_size=conv.universe_size,
        proof_suite=proof_paths,
        # A failing floor (#114) is named, never folded into "passed": converge skips verification over
        # it, and a mutation-complete run with no verification would otherwise read as a sound
        # baseline that verify-rewrite could PRESERVE against while the code fails its intent test.
        proof_status=receipt_proof_status(
            bool(conv.floor_failing_tests),
            ver.status if ver is not None else "",
            conv.functionally_complete,
        ),
        functionally_complete=conv.functionally_complete,
        proof_digests=proof_digests,
        # The argument-order budget's standing AT MEASUREMENT TIME. Recorded rather than re-derived
        # at verification: the budget is a property of the run that produced this baseline, and a
        # later engine could answer differently. `getattr` defaults to None (UNKNOWN), never to a
        # state — an older converge that did not compute it must not be read as "nothing withheld".
        swap_budget=getattr(conv, "swap_budget", None),
        swap_withheld=getattr(conv, "swap_withheld", None),
        # The runner's node-ID basis, from the FINAL verification's real collection (#58) — the
        # complete proof suite under the consumer's regime. Empty when no verification ran (an
        # incomplete run, or an older Wesker without the plugin), where `proof_digests` stands alone.
        node_basis=ver.node_basis if ver is not None else (),
    )


def _load_old_callable(
    receipt: RewriteReceipt, new_globals: dict[str, Any], function: str
) -> Callable[..., Any] | None:
    """Exec the receipt's original source in a namespace seeded from the NEW module's globals, so the
    old implementation's free names (imports, module helpers) resolve. Returns the old callable."""
    name = function.split(".")[-1]
    ns: dict[str, Any] = dict(new_globals)
    try:
        # S102: the receipt's own recorded source under the user's control
        exec(compile(receipt.original_source, "<receipt-original>", "exec"), ns)  # noqa: S102
    except Exception:  # noqa: BLE001
        return None
    fn = ns.get(name)
    return fn if callable(fn) else None


def rewrite_classification_status(report_present: bool, load_failed: bool, measurement_valid: bool) -> str:
    """Preserve the classifier prerequisites across rewrite verification (#E/#37, pure — pinned)."""
    if not report_present:
        return "unavailable"
    if load_failed:
        return "load_failed"
    if not measurement_valid:
        return "invalid_measurement"
    return "observed"


# (#93) What each reason classification could not run MEANS for the reader, phrased as the remedy: the
# three differ (a load failure is fixed in the environment, an invalid measurement by re-running).
_CLASSIFICATION_SAID = {
    "unavailable": (
        "survivor classification produced no report on the rewritten source — re-run; if it repeats, "
        "the classifier itself failed on this source"
    ),
    "load_failed": (
        "the rewritten source could not be loaded for classification — fix the import or syntax error "
        "or the environment; re-running will not help"
    ),
    "invalid_measurement": (
        "the classification measurement on the rewritten source was not valid (cut, or its harvest not "
        "contained) — re-run it; the source itself loaded"
    ),
}


def replay_selection(node_ids: list[str], proof_suite: list[str]) -> str:
    """Which frozen basis verify-rewrite REPLAYS against the rewritten source (#114, pure — pinned).

      "nodes"  the receipt froze its verification's real node-ID collection (#58): replay exactly
               those tests, the basis its ``passed`` was established on
      "files"  no node basis (a pre-#58 receipt, or an engine without the plugin): the proof FILES,
               as before
      "none"   nothing was frozen, so there is nothing to replay

    Why the split was needed. Since #114 converge verifies the EXACT basis, so a receipt over a function
    whose killer shares a file with a test that is not its business (one failing before it reaches the
    function, or another function's) reads ``passed``. Replaying ``proof_suite`` — files found by a
    killer's bare name — re-ran that other test, and a behaviour-PRESERVING rewrite (``x * 2`` ->
    ``x + x``) came back ✗ CHANGED, exit 1. Main refused the same receipt (``tests_failed``) and abstained.
    ``proof_suite`` stays file-level as the freeze gate, where freezing more files is only conservative.
    """
    if node_ids:
        return "nodes"
    if proof_suite:
        return "files"
    return "none"


# What each non-valid `receipt_baseline_standing` code says on verify-rewrite's progress channel:
# one sentence per cause, so the progress line, the page (`_format_rewrite`) and `--json`'s `reason`
# all tell the causes apart. Phrased as the CONSEQUENCE: the freeze and policy facts already have
# their own lines above the verdict, and printing them twice would say one thing as two.
_BASELINE_STANDING_SAID = {
    "floor_failing": (
        "the receipt was taken while a test that reaches this function failed on current code — it "
        "is no baseline, and re-running will not make it one"
    ),
    "incomplete": (
        "the receipt's original was not completely pinned — preservation cannot rest on obligations "
        "that do not cover the function"
    ),
    "proof_not_passed": (
        "the receipt's proof suite did not verify green when it was taken — replaying it proves nothing"
    ),
    "unfrozen": "a basis that was never frozen cannot ground preservation — re-take the receipt",
    "policy_unestablished": (
        "without an established policy the receipt cannot ground preservation — re-take it under an "
        "engine that publishes one"
    ),
}


def receipt_baseline_standing(
    functionally_complete: bool, proof_status: str, freshness: str, policy_state: str
) -> str:
    """Why a receipt can, or cannot, ground a preservation verdict (#114, pure — pinned).

    Why the split was needed. ``verify_rewrite`` folded these conditions into one ``receipt_valid``
    bool, so every cause rendered as the same generic ABSTAIN, whose exit code promises "re-run".
    That held while the causes shared a remedy. #114 added one that does not: a receipt taken while
    a test that reaches the function FAILS records ``proof_status`` ``floor_failing``. Re-running
    cannot repair it, because converge stops at the same floor every time, so the promised re-run
    loops. Two states whose remedies differ must not share a sign (COMMUNICATING_DETERMINISM §3).

      "valid"                 complete, verified green, basis frozen, policy matched
      "floor_failing"         a test that is this function's business failed when the receipt was
                              taken: fix the test or the code, then re-take the receipt
      "incomplete"            the original was not fully pinned: converge it, then re-take
      "proof_not_passed"      the proof suite did not verify green under pytest
      "unfrozen"              an older receipt that froze no proof basis: re-take it
      "policy_unestablished"  no policy recorded, or this engine publishes none

    Ordered by which remedy must come FIRST: a failing floor blocks every other repair, and a
    complete, green baseline is the precondition the freeze and policy checks refine. A ``moved``
    basis or policy never reaches here; ``verify_rewrite`` returns BASIS_MOVED or POLICY_MOVED
    before it asks.
    """
    if proof_status == "floor_failing":
        return "floor_failing"
    if not functionally_complete:
        return "incomplete"
    if proof_status != "passed":
        return "proof_not_passed"
    if freshness != "fresh":
        return "unfrozen"
    if policy_state != "match":
        return "policy_unestablished"
    return "valid"


def abstain_reason(verdict: str, baseline: str, order_standing: str, classification: str = "observed") -> str:
    """The machine-readable cause an ABSTAIN carries on ``reason``, or "" (#114, pure — pinned).

    The cause rides only when it actually DECIDED the verdict: on a CHANGED result the baseline's
    unasked questions are true but not why the answer came out that way, and stamping them there
    would invite a reader to treat a proven difference as an evidence gap. An invalid receipt decides
    an ABSTAIN before argument order is consulted (`rewrite_verdict` checks it first), so its standing
    outranks an order cause.

      "receipt_<code>"   the receipt cannot be a baseline (`receipt_baseline_standing`)
      "classification_<code>"  survivor classification did not run on the rewritten source
                         (`rewrite_classification_status`: unavailable / load_failed /
                         invalid_measurement — #93: three causes with different remedies, an
                         environment fix against a re-run, which one sentence used to merge)
      <order standing>   the baseline's argument-order evidence (`order_evidence_standing`)
      ""                 not an ABSTAIN, or one none of those decided
    """
    if verdict != "ABSTAIN":
        return ""
    if baseline != "valid":
        return f"receipt_{baseline}"
    if classification != "observed":
        return f"classification_{classification}"
    if order_standing != "clear":
        return order_standing
    return ""


@restores_process_state(declared_roots)
def verify_rewrite(
    receipt: RewriteReceipt,
    file: str,
    function: str,
    project_root: str = ".",
    *,
    notify: Callable[[str], None] | None = None,
) -> RewriteVerification:
    """Check a rewrite against its receipt (issue #37) — replay, new-dimension scan, old-vs-new compare.

    Reports rather than learns: a distinguishing input is EVALUATED against both implementations and
    surfaced as equal / different / abstained, never captured as the new golden.
    """
    from . import pins
    from .certify import run_pytest_verification
    from .engine import _load_original, classify_survivors
    from .equivalence import _outcome
    from .verdict_cache import wesker_policy_id

    say = notify or (lambda _m: None)
    root = os.path.abspath(project_root)
    full = file if os.path.isabs(file) else os.path.join(root, file)

    fs = _function_source(full, function)
    if fs is None:
        raise LookupError(f"function {function!r} not found in {file}")
    _new_source, new_node, qualname = fs

    # BIND the receipt to the requested target BEFORE anything is measured (#37, reopened). The
    # requested key is built exactly as ``converge`` builds a receipt's ``function`` (relpath::qualname,
    # see converge.func_key), so a receipt for a DIFFERENT function — or a corrupt/foreign one — is
    # refused here rather than replayed and reported PRESERVED for a function nobody examined. The
    # report is stamped with ``requested_key``, never the receipt's own identity, so it can never
    # mislabel which function was checked.
    requested_key = f"{os.path.relpath(full, root)}::{qualname}"
    refusal = receipt_refusal(
        receipt.schema, receipt.original_source, receipt.source_digest, receipt.function, requested_key
    )
    if refusal is not None:
        say(f"⚠ {refusal}")
        return RewriteVerification("INVALID_RECEIPT", requested_key, "skipped", (), (), (), note=refusal)

    # A receipt whose recorded source equals the current source is not describing a REWRITE — there is
    # nothing to verify, and "PRESERVED" would be a vacuous pass. Say so distinctly.
    if pins.function_digest(new_node) == receipt.function_digest:
        return RewriteVerification(
            "STALE_RECEIPT",
            receipt.function,
            "skipped",
            (),
            (),
            (),
            note="the current source is identical to the receipt's original — nothing was rewritten",
        )

    # POLICY GATE (#37, closing #14's open end): the receipt's obligations were measured under a
    # specific set of QUESTIONS — Wesker's versioned mutation policy. The receipt has always RECORDED
    # that id and nothing ever read it back, so a receipt taken under policy 6 could be verified after
    # a bump while the new-dimension scan below asked policy 7's questions — a verdict speaking for a
    # universe it was not measured over. `classify_survivors` is called one-sign below (no
    # `two_sign=`), so the id this run actually measures under is the one-sign id, and that is what
    # the receipt is held against. `unrecorded`/`unversioned` do NOT refuse — they cannot establish a
    # match either, so they bar PRESERVED through `receipt_valid`, exactly as `unfrozen` does.
    current_policy = wesker_policy_id()
    policy_state = policy_identity(receipt.policy_id, current_policy)
    if policy_state == "moved":
        say("⚠ the mutation policy moved since the receipt — preservation cannot be established")
        return RewriteVerification(
            "POLICY_MOVED",
            requested_key,
            "skipped",
            (),
            (),
            (),
            note=(
                f"the receipt's obligations were measured under mutation policy "
                f"{receipt.policy_id!r}, but this engine asks {current_policy!r} — a different set "
                f"of questions, so the receipt's completeness does not transfer"
            ),
        )

    # FREEZE GATE (#37): the receipt's obligations were measured against a specific proof suite.
    # If a proof file changed since — a test added or edited that could SUPPRESS a newly introduced
    # dimension — then replaying "the proof suite" replays something else, and preservation is
    # unprovable against a basis that moved. `unfrozen` (a pre-#37 receipt with no digests) is not a
    # detected move but cannot be trusted either, so it is barred from PRESERVED below.
    current_digests: dict[str, str] = {}
    for rel in receipt.proof_suite:
        try:
            with open(os.path.join(root, rel), "rb") as _fh:
                current_digests[rel] = hashlib.sha256(_fh.read()).hexdigest()
        except OSError:
            current_digests[rel] = ""  # gone -> matches no frozen digest -> `moved`
    freshness = basis_freshness(dict(receipt.proof_digests), current_digests)
    if freshness == "moved":
        say("⚠ the proof basis changed since the receipt — preservation cannot be established")
        return RewriteVerification(
            "BASIS_MOVED",
            requested_key,
            "skipped",
            (),
            (),
            (),
            note="a proof file's content differs from the digest the receipt froze",
        )

    # NODE-LEVEL FREEZE GATE (#58): the file gate above covers only `proof_suite` — the kill-matrix-
    # covering files. The receipt ALSO froze the runner's COMPLETE node-ID basis (every obligation
    # class's owner, from the verification's real collection), which names files the kill matrix omits
    # — a line/arc-only owner among them. Re-digest each frozen node's file exactly as Wesker captured
    # it and refuse a MOVED basis, so a rewrite that edits such an owner invisible to the file gate is
    # still caught by identity. Empty `node_basis` (a pre-#58 receipt) skips this — the file gate stands.
    if receipt.node_basis:
        node_current = {nid: _node_file_digest(root, nid) for nid, _d in receipt.node_basis}
        if basis_freshness(dict(receipt.node_basis), node_current) == "moved":
            say("⚠ the node-ID proof basis changed since the receipt — preservation cannot be established")
            return RewriteVerification(
                "BASIS_MOVED",
                requested_key,
                "skipped",
                (),
                (),
                (),
                note="a frozen proof test's file differs from the node-ID basis the receipt froze",
            )

    # 1. REPLAY the original obligations on the new source — the basis the receipt's verification
    # established them on (`replay_selection`), each id made a pytest argument exactly as converge's
    # verification makes it.
    say("replaying the original proof suite against the rewritten source…")
    node_ids = [nid for nid, _digest in receipt.node_basis]
    selection = replay_selection(node_ids, list(receipt.proof_suite))
    if selection == "nodes":
        targets = node_ids
    elif selection == "files":
        targets = list(receipt.proof_suite)
    else:  # "none": nothing was frozen, so nothing is replayed (`proof_replayed` reads no_tests)
        targets = []
    abspaths = [p if os.path.isabs(p) else os.path.join(root, p) for p in targets]
    replay = run_pytest_verification(root, abspaths, basis="target-complete") if abspaths else None
    proof_replayed = replay.status if replay is not None else "no_tests"
    proof_ok = replay is not None and replay.ok

    # 2. NEW DIMENSIONS + witnesses: classify the new source's survivors against the old proof basis.
    #    A killable survivor is a behaviour the new source has and the old proof never pinned.
    say("profiling the rewritten source for behaviours the original proof never covered…")
    new_dimensions: list[str] = []
    differences: list[str] = []
    abstentions: list[str] = []
    try:
        report = classify_survivors(file, function, project_root, deadline_s=120.0)
    except MonitoringUnavailable:
        # Withhold the rewrite verdict and retain the observation's own refusal cause.
        raise
    except Exception:  # noqa: BLE001
        report = None

    new_fn = _load_original(full, function)
    old_fn = (
        _load_old_callable(receipt, getattr(new_fn, "__globals__", {}) or {}, function) if new_fn else None
    )

    if report is not None:
        for verdict in report.killable:
            new_dimensions.append(verdict.diff_summary or verdict.mutant_id)
            # 3. OLD-vs-NEW at the witness input: does the rewrite actually change behaviour there?
            w = verdict.witness
            if w is None or old_fn is None or new_fn is None:
                abstentions.append(verdict.mutant_id)
                continue
            old_out = _outcome(old_fn, w.args)
            new_out = _outcome(new_fn, w.args)
            if old_out.startswith("<classifier-timeout") or new_out.startswith("<classifier-timeout"):
                abstentions.append(f"{verdict.mutant_id} @ {w.args!r}")
            elif old_out != new_out:
                differences.append(f"{w.args!r}: old={old_out} new={new_out}")
        # Survivors the search could not classify, mutants no input distinguished, and the crash class
        # are behaviours the old proof did not pin and this run could not resolve — they must forbid
        # PRESERVED, not be silently ignored (they were). `residual_abstentions` names each.
        abstentions.extend(
            residual_abstentions(
                list(report.unclassified),
                [v.mutant_id for v in report.candidate_equivalent],
                [v.mutant_id for v in report.crash_class],
            )
        )

    # SOUNDNESS GATES (issue #37, reopened): PRESERVED is impossible unless the baseline itself was a
    # complete, green-verified proof (else replaying its obligations proves nothing), and unless the
    # classification actually ran (a None report is 'we did not look'). Both feed the pure verdict.
    # A `fresh` frozen basis is now part of a valid baseline (#37): an `unfrozen` receipt cannot
    # ground PRESERVED (its basis may have moved unseen), so it abstains via this gate. A `moved`
    # basis already returned BASIS_MOVED above.
    baseline = receipt_baseline_standing(
        receipt.functionally_complete, receipt.proof_status, freshness, policy_state
    )
    receipt_valid = baseline == "valid"
    if freshness == "unfrozen":
        say("⚠ this older receipt did not freeze its proof basis — cannot establish preservation")
    if policy_state == "unrecorded":
        say("⚠ this receipt records no mutation policy — cannot establish which questions it answered")
    elif policy_state == "unversioned":
        say("⚠ this engine publishes no mutation policy id — cannot establish which questions it asks")
    classification_status = rewrite_classification_status(
        report is not None,
        report.load_failed if report is not None else False,
        bool(getattr(report, "measurement_valid", False)),
    )
    classification_ran = classification_status == "observed"
    if baseline != "valid":
        say(f"⚠ {_BASELINE_STANDING_SAID[baseline]}")
    if classification_status != "observed":
        say(f"⚠ {_CLASSIFICATION_SAID[classification_status]} — abstaining")
    # The baseline's argument-order standing. NOT folded into `receipt_valid` — see
    # `rewrite_verdict`: a directly observed difference must still read CHANGED, never be hidden
    # behind an abstention about what the baseline failed to ask.
    order_standing = order_evidence_standing(receipt.swap_budget)
    if order_standing != "clear":
        say(f"⚠ {_ORDER_STANDING_SAID[order_standing]}")
    verdict_str = rewrite_verdict(
        receipt_valid,
        classification_ran,
        proof_ok,
        len(new_dimensions),
        len(differences),
        len(abstentions),
        order_standing == "clear",
    )
    return RewriteVerification(
        verdict=verdict_str,
        function=receipt.function,
        proof_replayed=proof_replayed,
        new_dimensions=tuple(dict.fromkeys(new_dimensions)),
        differences=tuple(dict.fromkeys(differences)),  # many mutants share one witness input
        abstentions=tuple(dict.fromkeys(abstentions)),
        note=getattr(report, "note", None)
        or ("" if classification_ran else f"classification: {classification_status}"),
        # The cause rides only when it actually DECIDED the verdict. On a CHANGED result the
        # baseline's unasked questions are true but not why the answer came out that way, and
        # stamping them there would invite a reader to treat a proven difference as an evidence gap.
        # An invalid receipt decides an ABSTAIN before argument order is consulted (`rewrite_verdict`
        # checks it first), so its standing is the cause whenever it is not `valid` (#114).
        reason=abstain_reason(verdict_str, baseline, order_standing, classification_status),
    )
