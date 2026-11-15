"""The budget bank — deterministic cost reads for the efficiency axis (Wave 2 / EXP-DS-003).

Design: ``docs/theory/deterministic_sicp/DETERMINISTIC_SICP.md`` §7. Determinism is the product,
so the efficiency observable is never wall-clock: it is a **countable budget** — here, opcodes
executed at the Python frame level — read on fixed synthesized inputs and along a **size ladder**
whose fitted growth class is the bank's asymptotic read. Every efficiency claim is PAIRED
(candidate vs incumbent on identical inputs) under the two-ledger law: behavior-delta must be
exactly 0 before a budget number may mean anything (`paired_disposition` — the gate owns
validity; the budget is the payoff).

**The counter's stated boundary:** opcode counts measure PYTHON-level work. Work done inside C
(builtins, C-extension methods) executes no Python opcodes and is invisible to this counter —
so a read is comparable only between arms of the same language level, and the detail must say
"opcodes", never "cost". The allocation axis is deferred (recorded in the paper), not folded in.

Pure decisions (`growth_class`, `budget_verdict`, `paired_disposition`, `ladder_value`) are what
Detective pins; `count_opcodes` is the impure instrument shell (installs/restores a trace hook),
guarded by the unit suite — the sanctioned exemption class for instrumentation.
"""

from __future__ import annotations

import math
import sys
from collections.abc import Callable
from dataclasses import dataclass

# The growth-class boundaries — the measurement's stated parameters, not truths. Log-log tail
# slope m maps to a COARSE named band; n·log n sits in "linear" at these widths (stated, not
# hidden — a finer separation needs a wider ladder than this instrument runs).
_SLOPE_CONSTANT = 0.10
_SLOPE_SUBLINEAR = 0.75
_SLOPE_LINEAR = 1.25
_SLOPE_SUPERLINEAR = 1.75

# The paired-read parity band (stated): a same-class count ratio within ±10% is "parity" —
# below it a refund, above it a regression.
_RATIO_REFUND = 0.9
_RATIO_REGRESSION = 1.1


def growth_class(sizes: list[float], counts: list[float]) -> str:
    """The size-ladder asymptotic read (pure — pinned): fit the log-log slope of counts against
    sizes and name the COARSE growth band. Named codes, never a number a caller re-bins:

      "unmeasurable"     fewer than 3 points, mismatched lengths, a non-increasing size, or a
                         non-positive count — cannot-determine, never a fabricated class
      "constant"         tail slope < 0.10   (the size does not buy work)
      "sublinear"        tail slope < 0.75
      "linear"           tail slope < 1.25   (n·log n lands here at this instrument's width — stated)
      "superlinear"      tail slope < 1.75
      "quadratic_plus"   tail slope ≥ 1.75

    The slope is the MEDIAN of consecutive log-log slopes over the ladder's TAIL (the last half,
    at least two slopes) — the asymptotic regime, so small-size warmup noise cannot name the band.
    """
    n = len(sizes)
    if n < 3 or len(counts) != n:
        return "unmeasurable"
    for i in range(n - 1):
        if sizes[i + 1] <= sizes[i]:
            return "unmeasurable"
    if any(c <= 0 for c in counts) or any(s <= 0 for s in sizes):
        return "unmeasurable"
    slopes = [math.log(counts[i + 1] / counts[i]) / math.log(sizes[i + 1] / sizes[i]) for i in range(n - 1)]
    tail = slopes[-max(2, len(slopes) // 2) :]
    m = sorted(tail)[len(tail) // 2]
    if m < _SLOPE_CONSTANT:
        return "constant"
    if m < _SLOPE_SUBLINEAR:
        return "sublinear"
    if m < _SLOPE_LINEAR:
        return "linear"
    if m < _SLOPE_SUPERLINEAR:
        return "superlinear"
    return "quadratic_plus"


_CLASS_ORDER = ("constant", "sublinear", "linear", "superlinear", "quadratic_plus")


def budget_verdict(incumbent_class: str, candidate_class: str, count_ratio_at_max: float) -> str:
    """The paired budget read (pure — pinned): candidate against incumbent. Named codes:

      "unmeasurable"  either growth class is unmeasurable, or the ratio is non-positive
      "refund"        a strictly better growth class — or the same class at a ratio below the
                      parity band (candidate/incumbent ≤ 0.9 at the ladder top)
      "regression"    a strictly worse class, or the same class above the band (≥ 1.1)
      "parity"        the same class inside the band — the honest "no payoff measured"

    Class dominates ratio on purpose: a better asymptotic band at a worse small-n constant is
    still a refund at scale, and the two must not blur into one number.
    """
    if incumbent_class not in _CLASS_ORDER or candidate_class not in _CLASS_ORDER or count_ratio_at_max <= 0:
        return "unmeasurable"
    inc, cand = _CLASS_ORDER.index(incumbent_class), _CLASS_ORDER.index(candidate_class)
    if cand < inc:
        return "refund"
    if cand > inc:
        return "regression"
    if count_ratio_at_max <= _RATIO_REFUND:
        return "refund"
    if count_ratio_at_max >= _RATIO_REGRESSION:
        return "regression"
    return "parity"


def paired_disposition(delta_zero: bool, verdict: str) -> str:
    """The two-ledger law as one pure decision (pinned): a budget verdict may mean something
    ONLY under a behavior-delta of exactly 0. ``delta_zero=False`` → "inadmissible" — an
    optimization that changes behavior is not an optimization, whatever its counts say (the
    proof gate owns validity; the budget is only ever the payoff). Otherwise the verdict passes
    through untouched — this function adds no opinion of its own."""
    return verdict if delta_zero else "inadmissible"


def ladder_value(kind: str, size: int):
    """A sized instance of an expressible input kind (pure — pinned): the size-ladder's input
    builder, deliberately covering only the `--input`-expressible scalar/container kinds (the
    same allowlist boundary the rest of the tool draws; a domain object has no mechanical
    ladder). Deterministic content — no randomness anywhere in a budget read. Returns ``None``
    for an unknown kind or a non-positive size (cannot-determine, never a guessed value).
    Kinds: "int" (magnitude), "str", "list[int]", "list[str]", "set[int]", "dict[str,int]".
    A future wave may consolidate this with the synthesis stack's typed grids; today that stack
    builds single representative values, not sized ladders, so this stays beside its consumer."""
    if size <= 0:
        return None
    if kind == "int":
        return 10**size
    if kind == "str":
        return "ab" * (size // 2) + "a" * (size % 2)
    if kind == "list[int]":
        return [i % 7 for i in range(size)]
    if kind == "list[str]":
        return [f"k{i % 11}" for i in range(size)]
    if kind == "set[int]":
        return set(range(size))
    if kind == "dict[str,int]":
        return {f"k{i}": i for i in range(size)}
    return None


# ─────────────────────────────────────────────────────────────────────────────
# The paired read as a library (§14.3 slice 7 — `verify-rewrite --budget`): EXP-DS-003's harness
# made a function the gate can call. Every claim it makes is in OPCODES and says so.
# ─────────────────────────────────────────────────────────────────────────────

# The size ladder the paired read climbs — EXP-DS-003's, stated. Six points, doubling: enough for
# a median tail slope; small enough that a quadratic arm finishes in seconds.
LADDER: tuple[int, ...] = (16, 32, 64, 128, 256, 512)

UNIT = "opcodes"

# Annotation text (as `ast.unparse` renders it, spaces removed) → the `ladder_value` kind it
# denotes. EXACT matches only: a bare `list` or an unknown class has no ladder — guessing an element
# type would price the wrong function (see `ladder_kinds`).
_ANNOTATION_KINDS = {
    "int": "int",
    "str": "str",
    "list[int]": "list[int]",
    "list[str]": "list[str]",
    "set[int]": "set[int]",
    "dict[str,int]": "dict[str,int]",
}


def ladder_kinds(annotations: tuple[str, ...]) -> tuple[str, ...] | None:
    """The size-ladder kind for each parameter, from its annotation text (pure — pinned), or
    ``None`` when the read cannot be built honestly:

      * a parameter with no supported annotation (``list`` bare, ``Foo``, ``""``): its size axis is
        not knowable here, and a guessed element type would price a different function — refuse;
      * no parameters at all: nothing to scale, a growth class would be meaningless — refuse.

    Spaces are ignored (``dict[str, int]`` and ``dict[str,int]`` are one annotation). The caller
    renders ``None`` as UNMEASURABLE with the remedy named — annotate, or skip ``--budget`` — never
    as a number.
    """
    if not annotations:
        return None
    kinds: list[str] = []
    for text in annotations:
        kind = _ANNOTATION_KINDS.get(text.replace(" ", ""))
        if kind is None:
            return None
        kinds.append(kind)
    return tuple(kinds)


def budget_exit_cause(verdict: str, disposition: str) -> str:
    """The cause `verify-rewrite --budget`'s paired read adds to the verb's exit (§14.7, B-exit — pure):
    ``budget_unmeasurable`` when the gate said PRESERVED and the paired read could not measure
    (``"unmeasurable"``), else ``""``.

    It replaced `budget_exit`, which moved a PRESERVED ``0`` to ``3``. Both rulings agree an unmeasurable
    payoff must never render as determined (founder, 2026-09-05); B-exit (founder, 2026-11-14, entry 136)
    rules WHICH non-zero: an instrument limit no re-run changes is a typed refusal of the budget claim,
    ``1``, while the PRESERVED verdict stays clean in the record (DETERMINISTIC_SICP §7's two-ledger rule).
    Under any other verdict the gate owns validity and the payoff is moot (``inadmissible``), so no cause
    is added: the verdict's own cause decides.
    """
    if verdict == "PRESERVED" and disposition == "unmeasurable":
        return "budget_unmeasurable"
    return ""


@dataclass(frozen=True)
class PairedBudgetRead:
    """One paired read: both arms' counts along the ladder, their growth classes, the ratio at the
    top, the delta gate, and the verdict the two-ledger law lets stand. ``unit`` is the instrument's
    stated boundary, printed with every number."""

    sizes: tuple[int, ...]
    incumbent_counts: tuple[int, ...]
    candidate_counts: tuple[int, ...]
    incumbent_class: str
    candidate_class: str
    ratio_at_top: float
    delta_zero: bool
    verdict: str  # budget_verdict: refund · parity · regression · unmeasurable
    disposition: str  # paired_disposition: the verdict, or "inadmissible" when delta ≠ 0
    unit: str = UNIT
    note: str = ""


def paired_budget_read(
    incumbent: Callable,
    candidate: Callable,
    kinds: tuple[str, ...] | None,
    gate_preserved: bool,
    ladder: tuple[int, ...] = LADDER,
) -> PairedBudgetRead:
    """Run both arms along the ladder and read the payoff (the I/O-free instrument shell — unit-
    guarded, not pinned). The two-ledger law holds twice: ``gate_preserved`` is the proof gate's
    word (a rewrite the gate did not pass is inadmissible whatever its counts), and every ladder
    input is ALSO compared arm-to-arm — a disagreement there is a distinguishing input the gate
    missed, and it is reported in ``note`` rather than averaged away. ``kinds=None`` (no honest
    ladder) and a counter that cannot run (no ``sys.monitoring``) both read UNMEASURABLE with the
    reason named; neither ever reads as a number."""
    from .equivalence import (
        _OUTCOME_DIVERGED,
        _OUTCOME_TIMEOUT,
        _OUTCOME_UNCOPYABLE,
        _OUTCOME_WALL_UNDETERMINED,
        _outcome,
        _pair_disposition,
    )

    if kinds is None:
        return PairedBudgetRead(
            (),
            (),
            (),
            "unmeasurable",
            "unmeasurable",
            0.0,
            gate_preserved,
            "unmeasurable",
            paired_disposition(gate_preserved, "unmeasurable"),
            note="no size ladder: a parameter lacks a supported annotation (int · str · list[int] · "
            "list[str] · set[int] · dict[str,int]) — annotate it, or skip --budget",
        )
    sizes: list[int] = []
    inc_counts: list[int] = []
    cand_counts: list[int] = []
    delta_zero = gate_preserved
    disagreement = ""
    counter_missing = False
    arm_failed = False
    for size in ladder:
        args_inc = tuple(ladder_value(kind, size) for kind in kinds)
        args_cand = tuple(ladder_value(kind, size) for kind in kinds)
        out_inc = _outcome(incumbent, args_inc)
        out_cand = _outcome(candidate, args_cand)
        disp = _pair_disposition(out_inc, out_cand)
        if (
            disp != "same"
            or out_inc
            in (
                _OUTCOME_TIMEOUT,
                _OUTCOME_WALL_UNDETERMINED,
                _OUTCOME_DIVERGED,
                _OUTCOME_UNCOPYABLE,
            )
            or out_inc.startswith("<raised ")
        ):
            # Never treat two failed-outcome markers or exceptions as evidence of zero behavior delta
            delta_zero = False
            if disp != "same":
                disagreement = disagreement or f"old ≠ new at ladder size {size}"
            else:
                disagreement = (
                    disagreement or f"unresolved or raised outcome at ladder size {size}: {out_inc}"
                )
        ci = count_opcodes(incumbent, args_inc)
        cc = count_opcodes(candidate, args_cand)
        if ci is None or cc is None:
            if getattr(sys, "monitoring", None) is None:
                counter_missing = True
            else:
                arm_failed = True
            continue
        sizes.append(size)
        inc_counts.append(ci)
        cand_counts.append(cc)
    inc_class = growth_class([float(s) for s in sizes], [float(c) for c in inc_counts])
    cand_class = growth_class([float(s) for s in sizes], [float(c) for c in cand_counts])
    ratio = cand_counts[-1] / inc_counts[-1] if inc_counts and inc_counts[-1] > 0 else 0.0
    verdict = budget_verdict(inc_class, cand_class, ratio)
    note = disagreement
    if not sizes:
        if counter_missing:
            note = (
                note + "; " if note else ""
            ) + "the opcode counter could not run (sys.monitoring unavailable)"
        elif arm_failed:
            note = (
                note + "; " if note else ""
            ) + "the arm raised or could not be monitored during ladder execution"
        else:
            note = (note + "; " if note else "") + "no ladder sizes could be counted"
    elif len(sizes) < len(ladder):
        note = (note + "; " if note else "") + "some ladder sizes could not be counted"
    return PairedBudgetRead(
        tuple(sizes),
        tuple(inc_counts),
        tuple(cand_counts),
        inc_class,
        cand_class,
        ratio,
        delta_zero,
        verdict,
        paired_disposition(delta_zero, verdict),
        note=note,
    )


def count_opcodes(
    fn: Callable,
    args: tuple,
    *,
    include_helpers: bool = True,
) -> int | None:
    """The deterministic operation counter (impure instrument shell — unit-guarded, not pinned):
    counts Python-level instructions executed by fn(*args) on the current thread, using
    Wesker.monitoring's owned subscription broker (W#32/B01).

    Boundary: counts Python instructions executed by fn and any helper called within fn's defining
    module/file (when include_helpers=True and a file origin exists), using bounded path selectors.
    Work inside C (builtins, C-extensions) executes no Python opcodes and is outside the counter.

    Honest failure modes, all None (cannot-determine): an interpreter without sys.monitoring,
    subscription unavailable (every tool slot taken), observer failure, or the arm raising — a crashed
    arm has no budget read, and the caller's delta gate is already red.
    """
    code = getattr(fn, "__code__", None)
    if code is None:
        return None

    import os
    import threading
    from types import CodeType

    from Wesker.monitoring import (
        ActiveSubscriptionsError,
        MonitoringUnavailable,
        allocate_run_token,
        retire_run_token,
        subscribe,
    )

    mon = getattr(sys, "monitoring", None)
    if mon is None:
        return None

    count = 0
    token = allocate_run_token()
    tid = threading.get_ident()

    def on_instruction(_code: CodeType, _offset: int) -> None:
        nonlocal count
        count += 1

    selectors: list[str] | None = None
    if include_helpers:
        filename = getattr(code, "co_filename", None)
        if filename and os.path.exists(filename):
            selectors = [filename]

    try:
        handle = subscribe(
            [code],
            mon.events.INSTRUCTION,
            on_instruction,
            thread_id=tid,
            run_token=token,
            selectors=selectors,
        )
    except (MonitoringUnavailable, ActiveSubscriptionsError, ValueError):
        retire_run_token(token)
        return None

    arm_exception = None
    try:
        fn(*args)
    except Exception as exc:  # noqa: BLE001
        arm_exception = exc
    finally:
        retire_run_token(token)
        handle.close()

    if arm_exception is not None:
        return None

    state = getattr(handle.sub, "observation", None)
    if state is not None and state.failure:
        return None

    return count
