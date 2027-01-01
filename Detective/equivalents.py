"""Manual equivalence flags — the oracle the execution search cannot be.

``classify_survivors`` decides killable / equivalent / uncertain BY EXECUTION. But a
real distinguishing input can need a domain value the synthesizer cannot produce (a
lookup key, a specific object), so a genuinely-equivalent mutant may read as
``uncertain`` or as a false ``equivalent``. A user who KNOWS a survivor is
equivalent records it here; the flag persists per project and classification honors
it — UNLESS execution later finds a real distinguishing witness, because a witness
is proof that the mutant is killable and proof outranks an opinion (the flag is then
ignored and the contradiction surfaced).

The store is USER DATA — manual judgments, not regeneratable analysis — so ``purge``
must never delete it. It is keyed by ``func_key`` plus a hash of the mutation diff,
so a flag applies exactly as long as that mutation still exists on the code.

References:
    §18, Q8  docs/theory/NEGATIVE_SPECIFICATION.md
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass

_REL_PATH = os.path.join(".detective", "equivalents.json")


@dataclass(frozen=True)
class EquivalenceFlag:
    """A manual assertion that one mutation of one function is truly equivalent."""

    func_key: str
    diff: str  # the mutation's diff_summary — its stable identity
    verdict: str = "equivalent"
    note: str = ""  # optional rationale


def flag_key(func_key: str, diff: str) -> str:
    """Stable, compact identity for a (function, mutation) pair: the func_key plus a
    hash of the mutation diff. Survives exactly as long as that mutation exists — if
    the code changes so the mutation differs, the key no longer matches (the flag
    simply stops applying rather than silently mis-applying to different code)."""
    digest = hashlib.sha256(diff.encode("utf-8")).hexdigest()[:16]
    return f"{func_key}::{digest}"


def _store_path(project_root: str) -> str:
    return os.path.join(project_root, _REL_PATH)


def load_flags(project_root: str) -> dict[str, EquivalenceFlag]:
    """Every persisted flag, keyed by :func:`flag_key`. Empty (never an error) when
    the store is absent or unreadable — a missing oracle is simply no oracle. A CORRUPT store is
    set aside rather than read as empty (EP-A3), so the next flag cannot overwrite the judgments in
    it; an entry this version cannot parse is skipped here and carried by :func:`save_flags`."""
    from .atomic_store import read_json_store

    raw, _found, _set_aside = read_json_store(_store_path(project_root))
    flags: dict[str, EquivalenceFlag] = {}
    for key, value in raw.items():
        flag = _parsed_flag(value)
        if flag is not None:
            flags[key] = flag
    return flags


def _parsed_flag(value: object) -> EquivalenceFlag | None:
    """One stored entry as a flag, or None when this version cannot read it (EP-A3b)."""
    from .atomic_store import parsed_entry

    return parsed_entry(value, lambda entry: EquivalenceFlag(**entry))


def save_flags(project_root: str, flags: dict[str, EquivalenceFlag]) -> None:
    """Persist the flag store, creating ``.detective/`` if needed."""
    from .atomic_store import require_usable, write_json_store

    payload = {key: asdict(flag) for key, flag in flags.items()}
    # Atomic replace (#63): an equivalence declaration is irreducible human input; a mid-write crash
    # must not clobber the store into an empty file the next load silently accepts and overwrites.
    # Guarded (EP-A3): never written over bytes that could not be read; and an entry this version
    # cannot parse (malformed, or from a newer schema) is carried through, not dropped (EP-A3b).
    # A refusal RAISES (EP-A3c): recording a flag is the whole of `flag`, so it must not read as saved.
    path = _store_path(project_root)
    require_usable(
        path,
        write_json_store(
            path,
            payload,
            dumps=lambda p: json.dumps(p, indent=2),
            parses=lambda value: _parsed_flag(value) is not None,
        ),
    )


def add_flag(
    project_root: str, func_key: str, diff: str, note: str = "", verdict: str = "equivalent"
) -> EquivalenceFlag:
    """Record (or replace) a manual flag for one mutation and persist it.

    ``verdict`` is ``"equivalent"`` (the survivor computes the intended function — suppress it) or
    ``"fence"`` (an authored MUST-NOT: this survival is a bug, Def. 12.1 ``invalid`` — reported as an
    unenforced negative DOF, never suppressed). Default stays ``"equivalent"`` for back-compat.
    """
    flags = load_flags(project_root)
    flag = EquivalenceFlag(func_key=func_key, diff=diff, verdict=verdict, note=note)
    flags[flag_key(func_key, diff)] = flag
    save_flags(project_root, flags)
    return flag


def is_flagged_equivalent(flags: dict[str, EquivalenceFlag], func_key: str, diff: str) -> bool:
    """True when a user has flagged this exact mutation equivalent.

    Verdict-BLIND on purpose (back-compat): ``True`` for ANY flag whose key matches. The
    two-sign contract must instead branch on the flag's ``verdict`` — use :func:`flag_verdict`
    and :func:`contract_disposition`, which do not collapse ``fence`` into ``equivalent``.
    """
    return flag_key(func_key, diff) in flags


def flag_verdict(flags: dict[str, EquivalenceFlag], func_key: str, diff: str) -> str:
    """The verdict a user recorded for this exact mutation, or ``""`` when unflagged.

    The verdict-AWARE accessor :func:`contract_disposition` consumes: ``"equivalent"`` (the
    survivor computes the intended function) or ``"fence"`` (an authored MUST-NOT — this
    survival is a bug, Def. 12.1 ``invalid``). Object handling only; it holds no decision.
    """
    flag = flags.get(flag_key(func_key, diff))
    return flag.verdict if flag is not None else ""


def authored_verdict(
    operator: str, authored_fence_ops: tuple[str, ...], equivalence_ops: tuple[str, ...]
) -> str:
    """The verdict a contract's AUTHORED declaration gives a survivor, by operator (5.1-U2a, pure — pinned).

    The authored set is keyed by the mutation OPERATOR (the catalog key on the survivor record), not by the
    mutation diff, so a declared fence or equivalence stays in force when the code is re-written and the diff
    changes. ``operator`` is the survivor's ``operator``; a μ⁺ survivor carries ``""``. Returns a named code,
    never a bool:

    * ``"fence"``      — the operator is an authored fence (an authored must-not, as :func:`flag_verdict`'s
      ``fence``). An operator listed in both tuples resolves here: a must-not is never suppressed.
    * ``"equivalent"`` — the operator is an authored equivalence and no fence names it (as
      :func:`flag_verdict`'s ``equivalent``).
    * ``""``           — no authored declaration names the operator.

    Precedence against :func:`flag_verdict` belongs to the caller, which tries this first. A killable survivor
    is unaffected: :func:`contract_disposition` returns ``killable`` before it reads any verdict.
    """
    if operator in authored_fence_ops:
        return "fence"
    if operator in equivalence_ops:
        return "equivalent"
    return ""


def contract_disposition(
    buildable: bool,
    killable: bool,
    blocked: bool,
    flag_verdict: str,
    diverged: bool = False,
    distinguished: bool = False,
) -> str:
    """The two-sign contract's per-survivor disposition (§18 Q8, pure — pinned).

    ``classify_survivors`` combines a mutant's execution verdict with any manual flag. The
    one-sign predecessor, :func:`is_flagged_equivalent`, was verdict-BLIND: it read a flag as
    "equivalent" regardless of its ``verdict`` field. A two-sign contract also carries
    ``fence`` flags (an authored MUST-NOT), and collapsing the two into one truthy check would
    route a fenced bug into the ``equivalent`` bucket — silently marking a must-not as valid,
    the exact soundness inversion Def. 9.5 forbids. This is that split, made total over the
    states the classifier actually distinguishes.

    ``flag_verdict`` is ``""`` (no flag), ``"equivalent"``, or ``"fence"``. Returns a named
    code, never a bool (two conditions that mean different things must not fuse):

    * ``"killable"``     — a distinguishing witness exists; PROOF outranks any flag.
    * ``"diverged"``     — deterministic step budget exceeded (#80/#126); unresolved under that
      bound, so it cannot be flagged equivalent. This is not a proof of non-termination.
    * ``"unclassified"`` — no verdict to trust (the search was ``blocked``/timed out, or the
      mutant was un-buildable and no flag speaks for it): honest uncertainty.
    * ``"contradicted"`` — flagged ``equivalent`` but ``distinguished`` (D#110): an execution on record
      tells the mutant from the original without being a value witness (a current test fails by crash
      under it, or the search crashed it). The flag is a judgement and the execution is proof, so the
      mutant is NOT suppressed as equivalent: it keeps the state its observation gives it, and the flag
      stays on disk, named contradicted. A ``fence`` is not contradicted — a crash-detected mutant whose
      value nothing pins is exactly the gap a fence declares.
    * ``"equivalent"``   — flagged valid, no witness: the survivor computes the intended
      function; suppress it (the ``manual_equivalent`` bucket).
    * ``"fence"``        — flagged a must-not, no witness: the authored negative fence is
      UNENFORCED by the suite — report it as an unpinned negative degree of freedom, never
      suppress it as equivalent.
    * ``"candidate"``    — no flag, no witness, buildable, not blocked: the plain
      candidate-equivalent / crash-only verdict stands.
    """
    if not buildable:
        # No execution verdict exists; the flag is the only signal we have.
        if flag_verdict == "equivalent":
            return "equivalent"
        if flag_verdict == "fence":
            return "fence"
        return "unclassified"
    if killable:
        return "killable"  # a real witness — proof outranks the flag
    if diverged:
        return "diverged"  # established budget exceedance, not an equivalence verdict
    if blocked:
        return "unclassified"  # the witness search timed out: honest uncertainty, not equivalence
    if flag_verdict == "equivalent":
        return "contradicted" if distinguished else "equivalent"
    if flag_verdict == "fence":
        return "fence"
    return "candidate"


def contradicting_fact(flag_verdict: str, fact: str) -> str:
    """The execution that contradicts a recorded ``equivalent`` flag, or ``""`` (D#110, pure — pinned).

    ``fact`` is `equivalence.distinguishing_fact`'s code. Only an ``equivalent`` flag can be contradicted:
    it claims no execution tells the mutant from the original, and any recorded one (value witness, a
    test's crash, the search's crash) refutes that claim. A ``fence`` claims the opposite and a missing
    flag claims nothing. Returned as the fact's own code so the page names what contradicts the flag
    instead of re-deriving it."""
    return fact if flag_verdict == "equivalent" and fact != "none" else ""
