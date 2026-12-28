"""Classify a surviving mutant as *killable* or *equivalent-candidate* — by
EXECUTION, never inference.

A survivor is a mutant no current test distinguishes. Two very different things
hide behind that: a mutant a *better test would kill* (killable), and a mutant
*no test can kill* because it computes the same thing (equivalent). Detective must
not conflate them — a killable survivor is a specification gap; an equivalent one
is noise to document and retain.

General mutant equivalence is undecidable, so the classification is asymmetric and
honest:
  * a **distinguishing input** — one where the original and the mutant observably
    differ — is a *proof of killability*: it is a concrete test that kills it.
  * **no distinguishing input found** across the witness search is *evidence* of
    equivalence, documented as "no distinguishing input in N tried", never claimed
    as proof.

This module is input-agnostic: the caller supplies the candidate inputs (which
should include boundary values from the mutation diff, since that is exactly where
a killable-but-surviving mutant hides).

References:
    §6, B0, Q8  docs/theory/NEGATIVE_SPECIFICATION.md
    F2          docs/F2_RESIDUAL_TYPING.md
"""

from __future__ import annotations

import ast
import copy
import itertools
import math
import re
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, NamedTuple

from Wesker.interrupt import JoinedWorker
from Wesker.interrupt import bounded_join as _bounded_join

# Step budget from Wesker.monitoring for deterministic loop divergence detection. The declared floor
# (wesker>=1.2.2) always provides it; a Wesker without it fails at import, as an unmet floor should.
from Wesker.monitoring import (
    STEP_BUDGET_FACTOR,
    STEP_BUDGET_FLOOR,
    STEP_PROBE_CAP,
    StepBudgetExceeded,
    is_budget_active,
    step_budget,
    step_cap,
)
from Wesker.mu_minus import CALL_MODES as _WESKER_CALL_MODES
from Wesker.mu_minus import YIELD_MODES as _WESKER_YIELD_MODES

# What the tracers below may swallow. `Abandoned` derives from BaseException in Wesker BY DESIGN,
# so a test's own `except Exception` cannot swallow the stop — which is why tracing has to reach
# below Exception to catch it, and why this is a TUPLE rather than a bare `except BaseException`:
# a genuine KeyboardInterrupt/SystemExit must still end the run. Feature-detected, not a hard
# import, because the checker resolves against the FLOOR Wesker, which may predate the signal.
try:
    from Wesker.interrupt import Abandoned as _Abandoned

    _TRACE_SWALLOWS: tuple[type[BaseException], ...] = (Exception, _Abandoned)
except ImportError:  # pragma: no cover - an engine without the thread-abandon signal
    _TRACE_SWALLOWS = (Exception,)


def _type_of(ann) -> str | None:
    """Base type name of an annotation node: ``int``, ``str``, ``list`` (from
    ``list[...]``), a dotted ``ast.FunctionDef`` (from an ``Attribute``), or the
    non-None side of ``X | None`` / ``Optional[X]``. None when unannotated or too
    complex to pick inputs for."""
    if isinstance(ann, ast.Name):
        return ann.id
    if isinstance(ann, ast.Attribute) and isinstance(ann.value, ast.Name):
        return f"{ann.value.id}.{ann.attr}"  # ast.FunctionDef, typing.Any, …
    if isinstance(ann, ast.Subscript) and isinstance(ann.value, ast.Name):
        if ann.value.id == "Optional":  # Optional[X] -> X
            return _type_of(ann.slice)
        return ann.value.id  # list[...], dict[...] -> the container
    if isinstance(ann, ast.BinOp) and isinstance(ann.op, ast.BitOr):
        for side in (ann.left, ann.right):  # X | None -> X
            name = _type_of(side)
            if name and name != "None":
                return name
    return None


@dataclass(frozen=True, repr=False)
class SourceExpr:
    """A synthesized input that is NOT a plain literal (an AST node, a constructed
    object): it carries the source that reconstructs it *and* the live value.

    The pipeline is literal-only by default — inputs round-trip through ``repr`` and
    ``ast.literal_eval``. A ``SourceExpr`` bridges the non-literal case in one type:
      * ``repr(self)`` IS the constructor source, so every render seam that already
        does ``repr(arg)`` emits round-trippable code with no change;
      * ``value`` is the pre-built live object, so call sites run the real input via
        :func:`unwrap` (no ``eval`` in the hot path);
      * ``imports`` are the module imports that source needs, surfaced so the
        generated test header can include them.
    """

    value: Any
    expr: str
    imports: tuple[str, ...] = ()
    copy_on_use: bool = False  # internally constructed mutable witnesses need independent trials

    def __repr__(self) -> str:  # the source seam: repr(arg) -> constructor code
        return self.expr


def unwrap(arg: Any) -> Any:
    """The live value of an argument — a :class:`SourceExpr`'s built object, or the
    argument itself. Applied at call sites so a synthesized non-literal input runs
    as its real value while still rendering as source.

    Recurses into containers: a grid row like ``[SourceExpr(<ast.stmt>)]`` renders
    correctly (list repr calls element reprs) but used to EXECUTE with the carrier
    still inside — the target then crashed on the carrier (``'SourceExpr' object
    has no attribute '_fields'`` inside ``ast.walk``), and that crash became a
    bogus "killable" witness pinning a harness artifact, not behavior. A container
    with no carriers anywhere is returned as-is, identity intact.
    """
    if isinstance(arg, SourceExpr):
        if arg.copy_on_use:
            import copy

            return copy.deepcopy(arg.value)
        return unwrap(arg.value)
    if isinstance(arg, (list, tuple, set, frozenset)):
        items = [unwrap(a) for a in arg]
        if all(new is old for new, old in zip(items, arg, strict=True)):
            return arg
        if isinstance(arg, list):
            return items
        if isinstance(arg, tuple):
            return tuple(items)
        return type(arg)(items)
    if isinstance(arg, dict):
        pairs = {unwrap(k): unwrap(v) for k, v in arg.items()}
        same = len(pairs) == len(arg) and all(k in arg and arg[k] is v for k, v in pairs.items())
        return arg if same else pairs
    return arg


# Modules an input EXPRESSION may reference. An allowlist, not a sandbox: it is what makes
# "no arbitrary code execution" a checkable property rather than a hope. ``ast`` is here
# because AST nodes are the inputs with no literal form — the reason the expression path
# exists at all. Add a module only when its constructors are the only way to express some
# parameter, and never one that touches the filesystem, network, or process table.
INPUT_MODULES: dict[str, Any] = {"ast": ast}

# The node types an input expression may contain. A WHITELIST, because a blacklist of
# "dangerous" forms is unbounded and this is not.
_INPUT_SAFE_NODES: tuple[type, ...] = (
    ast.Expression,
    ast.Call,
    ast.Attribute,
    ast.Subscript,
    ast.Name,
    ast.Load,
    ast.Constant,
    ast.Tuple,
    ast.List,
    ast.Dict,
    ast.Set,
    ast.Slice,
    ast.keyword,
    ast.Starred,
    ast.UnaryOp,
    ast.USub,
    ast.UAdd,
)


class InputExpressionError(ValueError):
    """An input expression that is not a permitted constructor over :data:`INPUT_MODULES`."""


def reject_unsafe_expression(node: ast.AST, src: str, names: dict[str, Any] | None = None) -> None:
    """Raise :class:`InputExpressionError` unless ``node`` is a plain constructor call.

    EMPTYING ``__builtins__`` IS NOT A SANDBOX, and treating it as one is the bug this
    exists to prevent. Python's object graph is reachable from any literal:
    ``().__class__.__mro__[1].__subclasses__()`` walks tuple -> type -> object -> every
    loaded class, ``subprocess.Popen`` among them. No name lookup is involved, so no
    namespace restriction can see it coming — it is ordinary attribute access. Verified:
    with builtins emptied and only ``ast`` in scope, that expression still evaluated.

    So the GRAMMAR is restricted, not just the namespace: every node must be in
    ``_INPUT_SAFE_NODES`` (no lambda, comprehension, walrus, f-string, await); every free
    name must be allowlisted; and no dunder attribute may be touched, which is what severs
    the escape above. Both layers are load-bearing; neither suffices alone.

    ``names`` is the TARGET MODULE's own namespace, and it is what makes the residual
    fillable for a domain object. Without it the allowlist is ``{ast}``, so ``Account(...)``
    is rejected — and the tool then prints ``supply --input "(<account>, ...)"`` for a slot
    no ``--input`` could ever fill, which is precisely the dead end this function's sibling
    docstring already names for ``ast.FunctionDef``. Nothing is loosened that matters: the
    class comes from the module under test, the same module the caller's own tests import
    and the same one the engine already seeds every mutant's namespace from. The grammar
    gate and the dunder ban are untouched, and they are the two that sever the escape —
    the name layer never could.

    This is a usage gate for a developer's own inputs, not a defence against someone who
    already has shell access to the same machine — but it does make "an input cannot run
    arbitrary code" a property that is CHECKED rather than asserted.
    """
    allowed = {**INPUT_MODULES, **(names or {})}
    for sub in ast.walk(node):
        if not isinstance(sub, _INPUT_SAFE_NODES):
            raise InputExpressionError(
                f"only constructor expressions and literals are allowed — "
                f"{type(sub).__name__} is not permitted in {src!r}"
            )
        if isinstance(sub, ast.Attribute) and sub.attr.startswith("__"):
            raise InputExpressionError(
                f"dunder attributes may not be touched ({sub.attr!r} in {src!r}) — "
                "that is the object-graph escape, not an input"
            )
        if isinstance(sub, ast.Name) and sub.id not in allowed:
            raise InputExpressionError(
                f"{sub.id!r} is not available in {src!r} — use a literal, `ast.*`, or a name "
                f"defined in the module under test ({', '.join(sorted(allowed)) or 'none'})"
            )


# The values the reserved non-finite spellings denote (#78), keyed by `nonfinite_float_spelling`'s
# codes. Constants, never names: nothing here is ever looked up in a namespace or called.
_NONFINITE_VALUE: dict[str, float] = {"nan": math.nan, "inf": math.inf, "-inf": -math.inf}


def nonfinite_float_spelling(token: str, via_float_call: bool) -> str:
    """Which non-finite float an ``--input`` spelling denotes, if any (#78, pure — pinned).

    ``nan`` / ``inf`` have no Python LITERAL, so before #78 the parser accepted them only when the
    TARGET module happened to bind the name: ``(0.1, np.nan, 0.087)`` parsed beside ``import numpy as
    np`` and ``(0.1, nan, 0.087)`` was refused everywhere — while the tool's own witnesses printed
    ``nan`` bare, a spelling its own parser rejected. The input language now RESERVES the spellings
    and this decides each one, from text alone, so the answer cannot depend on any namespace.

    ``token`` is the identifier of a bare NAME (``via_float_call`` False), or the string argument of a
    one-argument ``float(...)`` call (``via_float_call`` True). The two grammars differ on purpose:

      * a NAME is reserved only as exactly ``nan`` or ``inf`` — the spellings ``repr`` writes, so what
        ``samples.remember`` stores reloads. ``-inf`` needs nothing more: it is unary minus on ``inf``.
      * a ``float()`` string follows ``float()`` itself for the non-finite words: optional sign,
        any case, surrounding whitespace, ``inf`` or ``infinity`` or ``nan``.

    Codes:
      "nan"           a NaN (a sign on a NaN is not observable through ``repr``, so ``-nan`` is ``nan``)
      "inf"           positive infinity
      "-inf"          negative infinity (``float("-inf")``; the NAME form arrives as ``-`` + ``inf``)
      "not_reserved"  anything else — the token is NOT a non-finite spelling and passes through to the
                      unchanged grammar gate, which judges it exactly as before (``float("1.5")``
                      therefore stays refused: ``float`` is not an input name)
    """
    if not via_float_call:
        return token if token in ("nan", "inf") else "not_reserved"
    text = token.strip().lower()
    negative = text.startswith("-")
    if text[:1] in ("+", "-"):
        text = text[1:]
    if text == "nan":
        return "nan"
    if text in ("inf", "infinity"):
        return "-inf" if negative else "inf"
    return "not_reserved"


class _NonFiniteFold(ast.NodeTransformer):
    """Rewrite the reserved non-finite spellings (#78) — and NOTHING else — before the grammar gate.

    ``as_constants`` True folds each to an ``ast.Constant`` (what the gate and the evaluator see: a
    float constant, which the grammar already admits). False normalises each to the canonical
    ``float('nan')`` call instead, which is what a SOURCE must carry: a generated test executes that
    source, where a bare ``nan`` is a NameError, and ``ast.unparse`` renders a NaN constant as
    ``(1e309-1e309)`` — a BinOp the parser refuses. Only a ``Load`` NAME and a one-positional-string
    ``float(...)`` call are touched; every other node, ``float`` itself included, passes through to
    the gate unchanged.
    """

    def __init__(self, *, as_constants: bool) -> None:
        self.as_constants = as_constants

    def _replacement(self, code: str, at: ast.AST) -> ast.AST:
        if self.as_constants:
            node: ast.AST = ast.Constant(value=_NONFINITE_VALUE[code])
        else:
            node = ast.Call(
                func=ast.Name(id="float", ctx=ast.Load()), args=[ast.Constant(value=code)], keywords=[]
            )
        return ast.copy_location(node, at)

    def visit_Name(self, node: ast.Name) -> ast.AST:
        code = nonfinite_float_spelling(node.id, False) if isinstance(node.ctx, ast.Load) else "not_reserved"
        return node if code == "not_reserved" else self._replacement(code, node)

    def visit_Call(self, node: ast.Call) -> ast.AST:
        self.generic_visit(node)
        if (
            isinstance(node.func, ast.Name)
            and node.func.id == "float"
            and len(node.args) == 1
            and not node.keywords
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            code = nonfinite_float_spelling(node.args[0].value, True)
            if code != "not_reserved":
                return self._replacement(code, node)
        return node


def float_spelling(value: float) -> str:
    """The ``nonfinite_float_spelling`` code of a float VALUE — ``"nan"`` / ``"inf"`` / ``"-inf"``, or
    ``"finite"`` (#78, pure — pinned). The writer's half of the one input grammar: :func:`literal_source`
    renders a non-finite float as ``float('<code>')``, which the parser folds back to the same value —
    so the codes here and the parser's are one vocabulary, and a finite float keeps ``repr``."""
    if math.isnan(value):
        return "nan"
    if value == math.inf:
        return "inf"
    if value == -math.inf:
        return "-inf"
    return "finite"


_LITERAL_CONTAINERS = (list, tuple, set, frozenset, dict)


def _has_nonfinite(value: Any, _seen: set[int] | None = None) -> bool:
    """Whether ``value`` is, or nests (through the exact literal containers), a non-finite float or a
    complex with a non-finite part. Cycle-safe — a self-containing list is walked once."""
    kind = type(value)
    if kind is float:
        return not math.isfinite(value)
    if kind is complex:
        return not (math.isfinite(value.real) and math.isfinite(value.imag))
    if kind not in _LITERAL_CONTAINERS:
        return False
    seen = _seen if _seen is not None else set()
    if id(value) in seen:
        return False
    seen.add(id(value))
    items = [x for kv in value.items() for x in kv] if kind is dict else list(value)
    return any(_has_nonfinite(item, seen) for item in items)


def literal_source(value: Any) -> str:
    """The source a person TYPES for ``value`` — ``repr``, except where ``repr`` is not an input (#78).

    Every printed witness, suggested input, and generated call renders through here, so what Detective
    prints is a spelling its own parser accepts AND valid Python in a test file. ``repr`` was both
    until a NaN appeared: ``repr(float("nan"))`` is ``nan``, a NameError in a generated test (so the
    witness test was judged unsound by ``property_holds`` and never written — the killable survivor
    then came back, with the same suggestion, every run) and, before #78, refused by ``--input`` too.

    A non-finite float renders ``float('nan')`` / ``float('inf')`` / ``float('-inf')`` — valid Python
    everywhere, and folded back to the same value by :func:`parse_input_expression`. A complex with a
    non-finite REAL part renders ``(float('inf')+1.0j)`` (literal arithmetic the parser accepts); one
    with a non-finite IMAGINARY part has no input spelling at all and renders ``complex(...)`` — valid
    Python for a test, refused as ``--input``, matching :func:`is_expressible`. Everything without a
    non-finite float — the overwhelming case — is byte-identical to ``repr``, so no existing rendering
    moves. A :class:`SourceExpr` keeps its constructor source.
    """
    if isinstance(value, SourceExpr) or not _has_nonfinite(value):
        return repr(value)
    return _nonfinite_source(value, set())


# The canonical spelling of each non-finite `float_spelling` code — one entry per code, so the writer
# names every code it renders and the parser's `_NONFINITE_VALUE` maps each straight back.
_NONFINITE_SOURCE: dict[str, str] = {"nan": "float('nan')", "inf": "float('inf')", "-inf": "float('-inf')"}


def _nonfinite_source(value: Any, seen: set[int]) -> str:
    """:func:`literal_source` below the gate: ``value`` nests a non-finite float somewhere."""
    kind = type(value)
    if kind is float:
        code = float_spelling(value)
        return repr(value) if code == "finite" else _NONFINITE_SOURCE[code]
    if kind is complex:
        real = _nonfinite_source(value.real, seen)
        if not math.isfinite(value.imag):
            return f"complex({real}, {_nonfinite_source(value.imag, seen)})"
        sign = "-" if math.copysign(1.0, value.imag) < 0 else "+"
        return f"({real}{sign}{abs(value.imag)!r}j)"
    if kind not in _LITERAL_CONTAINERS:
        return literal_source(value)
    if id(value) in seen:
        return {list: "[...]", dict: "{...}"}.get(kind, "...")
    seen = seen | {id(value)}
    if kind is dict:
        return (
            "{"
            + ", ".join(
                f"{_nonfinite_source(k, seen)}: {_nonfinite_source(v, seen)}" for k, v in value.items()
            )
            + "}"
        )
    parts = ", ".join(_nonfinite_source(item, seen) for item in value)
    if kind is list:
        return f"[{parts}]"
    if kind is tuple:
        return f"({parts}{',' if len(value) == 1 else ''})"
    if kind is set:
        return "{" + parts + "}"
    return "frozenset({" + parts + "})"


def parse_input_expression(s: str, ns: dict[str, Any] | None = None) -> tuple:
    """One positional-argument tuple from a literal OR a constructor expression.

    THE SINGLE DEFINITION OF WHAT AN INPUT MAY BE. Both ends of the input lifecycle must
    agree, or the store becomes write-only: ``samples.remember`` records ``repr(args)`` —
    for a non-literal that is its CONSTRUCTOR SOURCE — and a literal-only reader then
    drops on reload exactly what the writer just saved, so a supplied ``--input`` works
    once and silently evaporates on the next run. Parsing lives here, imported by the CLI
    (which accepts inputs) and by ``samples`` (which reloads them), so the two cannot
    drift apart on what is expressible.

    ``ns`` is the TARGET MODULE's namespace, and it is what makes the documented interface
    true. The README promises ``--input`` carries "a plan name, a lookup key, a valid domain
    object" — but with the allowlist at ``{ast}`` a domain object was rejected, so the tool
    printed ``supply --input "(<account>, ...)"`` for a slot no input could fill: the exact
    dead end this docstring already describes for ``ast.FunctionDef``, one type wider.
    Passing the module under test closes it, and nothing weakens: the class is from the same
    module the caller's own tests import and the engine already seeds every mutant from, while
    the grammar gate and dunder ban — the two layers that actually sever the object-graph
    escape — are untouched.

    Non-literal arguments come back as :class:`SourceExpr`, carrying both the live value
    and the source that rebuilds it, so a generated test reads ``Account('gold', 500.0, [])``
    and not an un-round-trippable ``<billing.Account object at 0x...>``.

    Raises :class:`InputExpressionError` for anything unparseable or not permitted; see
    :func:`reject_unsafe_expression` for the boundary and what it is not.

    THE NON-FINITE FLOATS (#78) have no Python literal — ``nan`` and ``inf`` are NAMES and
    ``float("nan")`` is a CALL — so the literal grammar alone cannot carry them, and the accepted
    spelling used to depend on whether the target module happened to bind one (``np.nan`` parsed
    only beside ``import numpy as np``). The input language therefore reserves ``nan``, ``inf``,
    ``-inf`` and ``float("nan" | "inf" | "-inf" | …)`` and folds them to constants BEFORE the
    gate (:func:`nonfinite_float_spelling` decides each spelling). Nothing is opened: no name is
    added to the evaluator's namespace and no call is made — the gate and the dunder ban only ever
    see ``Constant`` nodes, which they already admit, and a float constant reaches nothing a
    ``1.5`` literal did not. The reserved spellings mean the same value whatever the target binds
    (a module's own ``nan``/``float`` cannot change them), so what ``samples.remember`` writes —
    ``repr`` of a float is ``nan`` / ``inf`` — reloads to the value it wrote.
    """
    try:
        return _literal_tuple(ast.literal_eval(s))
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        pass
    try:
        tree = ast.parse(s, mode="eval")
        # Two folds of the reserved non-finite spellings (#78), each on its own copy: `folded` makes
        # them constants — what the gate and the evaluator see; `canonical` normalises them to the
        # Python-valid `float('nan')`, the SOURCE a SourceExpr carries into generated tests, where a
        # bare `nan` is a NameError (and `ast.unparse` writes a NaN constant as `(1e309-1e309)`, a
        # BinOp this parser refuses). `tree` itself stays as typed, for the messages.
        folded = _NonFiniteFold(as_constants=True).visit(copy.deepcopy(tree))
        canonical = _NonFiniteFold(as_constants=False).visit(copy.deepcopy(tree))
    except SyntaxError as exc:
        raise InputExpressionError(f"not a valid literal or expression: {s!r} ({exc})") from None
    except (MemoryError, RecursionError):
        raise InputExpressionError(f"input too large or too deeply nested: {s[:60]!r}") from None
    # With the non-finite spellings folded, a plain tuple of numbers (`(0.1, nan, 0.087)`) is a
    # literal again — take the literal path, so it needs no carrier.
    try:
        return _literal_tuple(ast.literal_eval(folded))
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        pass

    target_ns = {k: v for k, v in (ns or {}).items() if not k.startswith("_")}
    module = (ns or {}).get("__name__", "")

    def _elements(expr: ast.Expression) -> list[ast.expr]:
        return expr.body.elts if isinstance(expr.body, ast.Tuple) else [expr.body]

    args: list[Any] = []
    for elt, source_elt, typed_elt in zip(
        _elements(folded), _elements(canonical), _elements(tree), strict=True
    ):
        src = ast.unparse(typed_elt)
        reject_unsafe_expression(elt, src, target_ns)
        try:
            # Grammar checked above, builtins emptied here: BOTH are required.
            # S307: grammar-checked and allowlisted with no builtins
            value = eval(  # noqa: S307
                compile(ast.Expression(body=elt), "<input>", "eval"),
                {"__builtins__": {}, **INPUT_MODULES, **target_ns},
            )
        # BLE001: a bad input is a usage error rather than a crash
        except Exception as exc:  # noqa: BLE001
            raise InputExpressionError(f"failed to evaluate {src!r}: {exc}") from None
        try:
            ast.literal_eval(elt)
            args.append(value)  # a literal needs no carrier
        except (ValueError, SyntaxError):
            # The CANONICAL source, not the typed one: it is what a generated test executes, so a
            # reserved `nan` inside a constructor must arrive as `float('nan')` (#78).
            source = ast.unparse(source_elt)
            imports = [f"import {m}" for m in sorted(INPUT_MODULES) if f"{m}." in source]
            # A target-module name needs `from <module> import <Name>`, or the generated test
            # renders `Account(...)` and NameErrors — which `property_holds` then rejects, and
            # the killing test silently never gets written.
            names = sorted({n.id for n in ast.walk(elt) if isinstance(n, ast.Name) and n.id in target_ns})
            if module and names:
                imports.append(f"from {module} import {', '.join(names)}")
            args.append(SourceExpr(value=value, expr=source, imports=tuple(imports)))
    return tuple(args)


def _literal_tuple(value: Any) -> tuple:
    """A parsed literal as an argument tuple; a bare value is one positional argument."""
    return value if isinstance(value, tuple) else (value,)


def parse_literal_value(s: str) -> Any:
    """ONE literal value in the input language — ``ast.literal_eval`` plus the reserved non-finite
    spellings (#78). Raises ``ValueError`` / ``SyntaxError`` for anything else, exactly as
    ``literal_eval`` does, so a caller's existing ``except`` keeps working.

    The single-VALUE twin of :func:`parse_input_expression` (which parses an argument TUPLE and also
    admits constructors). Converge hands a supplied input to the golden-capture pass as ``repr``
    strings that the capture reads back with ``literal_eval`` — and ``repr`` of a NaN is ``nan``,
    which ``literal_eval`` refuses, so a supplied NaN input was silently DROPPED from golden capture
    while the witness search, which takes the live values, used it. Reading through here, the writer
    (``repr``) and the reader agree on every float.
    """
    tree = ast.parse(s.lstrip(" \t"), mode="eval")
    return ast.literal_eval(_NonFiniteFold(as_constants=True).visit(tree))


# The representative source for an AST-typed parameter: a snippet to parse and the
# accessor onto the node the annotation names. Keyed by the dotted type name from
# ``_type_of``. The value is built by eval-ing the very expr that will be rendered,
# so the live input and its emitted source are guaranteed identical.
# The FunctionDef sample must be RICH, not minimal. A consumer of an ``ast.FunctionDef``
# is almost always looking FOR something — an assignment, a comparison, a call, a raise —
# and ``def _f(x): return x`` contains none of them. Against that input the interesting
# branches are unreachable, every mutant in them survives, and converge reports them as
# "look equivalent but UNPROVEN": not because the code is unspecified, but because no
# input ever reached it. Measured on Wesker's ``_deletable_stmt_ids``: 64 of 68 behaviors
# unreachable against the trivial sample, and the one golden capture that could be pinned
# asserted ``== set()``.
#
# So the sample carries one of each construct the AST-analysis functions dispatch on:
# arithmetic, a REBINDING (bound name reassigned), a comparison, a raise, a call, string
# and numeric constants, and a return value. Bigger is not better — every extra statement
# widens the rendered source in each generated test — but reachable beats small.
_RICH_FUNC = (
    "def _f(x, y):\n"
    "    total = x + y\n"
    "    total = abs(total)\n"
    "    if total > 10:\n"
    "        raise ValueError('big')\n"
    "    return round(total, 2)"
)

_AST_SAMPLE: dict[str, tuple[str, str]] = {
    "ast.FunctionDef": (_RICH_FUNC, "body[0]"),
    "ast.AsyncFunctionDef": ("async def _f(x, y):\n" + _RICH_FUNC.split("\n", 1)[1], "body[0]"),
    "ast.Module": (_RICH_FUNC, ""),
    "ast.stmt": ("total = abs(total)", "body[0]"),
    "ast.expr": ("1 + 1", "body[0].value"),
    "ast.AST": (_RICH_FUNC, "body[0]"),
}


def synth_ast_input(type_name: str | None) -> SourceExpr | None:
    """A representative input for an ``ast.*``-typed parameter, or None if the type
    is not an AST node type. Constructs the node by parsing a small snippet — the
    natural synthesizer for AST inputs — and pairs it with the source that rebuilds
    it so the generated test reads ``ast.parse('def _f(x): ...').body[0]``, not an
    opaque ``<ast.FunctionDef object>`` repr that cannot round-trip."""
    if not type_name or not type_name.startswith("ast."):
        return None
    snippet, accessor = _AST_SAMPLE.get(type_name, _AST_SAMPLE["ast.AST"])
    expr = f"ast.parse({snippet!r})" + (f".{accessor}" if accessor else "")
    # S307: Detective-synthesized expr rather than user input
    value = eval(expr, {"ast": ast})  # noqa: S307
    return SourceExpr(value=value, expr=expr, imports=("import ast",))


# A GRID of AST inputs, not one sample. ``_AST_SAMPLE`` answers "give me a
# representative" (for a golden capture); this answers "give me inputs that DISTINGUISH"
# (for the witness search), and those are different jobs. One input can never separate a
# mutant from its original unless that input happens to reach the mutated line — so a
# lone sample proves nothing about the mutants it does not reach, and they are reported
# "equivalent but UNPROVEN". The grid spans the constructs AST-analysis functions
# dispatch on, so a mutant of any one branch has an input that reaches it.
#
# Ordered cheap-to-rich: ``bounded_product`` truncates at ``cap``, so the first entries
# must be the ones most likely to separate. Kept small for the same reason — the product
# across several AST params grows fast, and every entry costs a full mutant evaluation.
_AST_GRID: dict[str, list[tuple[str, str]]] = {
    "ast.FunctionDef": [
        (_RICH_FUNC, "body[0]"),
        # No statements to delete, nothing to compare, nothing raised: the "empty"
        # end of every analysis, which is where off-by-one and always-true bugs show.
        ("def _f():\n    pass", "body[0]"),
        # Aliased argument mutation + a discarded-value call: the STMT/purity surface.
        ("def _f(items, x):\n    items.append(x)\n    return len(items)", "body[0]"),
        # Exception handling: the try/except surface, with a non-trivial handler body.
        (
            "def _f(x):\n    try:\n        return int(x)\n    except ValueError:\n        return 0",
            "body[0]",
        ),
        # A method: exercises is_method / self-state paths that a bare function cannot.
        ("class C:\n    def _f(self, v):\n        self.v = v\n        return self.v", "body[0].body[0]"),
        # Assignment TARGET shapes: tuple unpack, starred, annotated. An analyser that
        # walks targets branches on each of these, and a Name-only sample reaches none of
        # them — the branches are then unreachable, so their mutants survive and get
        # reported "equivalent but UNPROVEN".
        (
            "def _f(xs, n):\n    a, b = 1, 2\n    a, b = b, a\n    *rest, last = xs\n"
            "    c: int = n\n    c: int = n + 1\n    return (a, b, rest, last, c)",
            "body[0]",
        ),
        # Nested blocks: else / finally / handler bodies are separate statement lists, and
        # a function that only walks `body` silently skips all three.
        (
            "def _f(x):\n    try:\n        y = int(x)\n    except (TypeError, ValueError):\n"
            "        y = 0\n    else:\n        y = y + 1\n    finally:\n        pass\n"
            "    for i in range(2):\n        y = y + i\n    else:\n        y = y * 2\n"
            "    while y > 100:\n        y = y - 1\n    return y",
            "body[0]",
        ),
        # Parameter KINDS: positional-only, defaults, *args, keyword-only, **kwargs. A
        # signature reader that only walks `args.args` misses posonlyargs/vararg/kwarg.
        (
            "def _f(p, /, q=1, *args, r=2, **kwargs):\n    q = abs(q)\n    return (p, q, args, r, kwargs)",
            "body[0]",
        ),
    ],
    "ast.AsyncFunctionDef": [
        ("async def _f(x, y):\n" + _RICH_FUNC.split("\n", 1)[1], "body[0]"),
        ("async def _f():\n    pass", "body[0]"),
    ],
    "ast.Module": [(_RICH_FUNC, ""), ("x = 1", "")],
    "ast.stmt": [
        ("total = abs(total)", "body[0]"),  # rebinding
        ("items.append(x)", "body[0]"),  # discarded-value call
        ("cfg[k] = v", "body[0]"),  # aliased write
        ("return x", "body[0]"),
    ],
    "ast.expr": [("1 + 1", "body[0].value"), ("a < b", "body[0].value"), ("f(x)", "body[0].value")],
}


def _ast_source_expr(snippet: str, accessor: str) -> SourceExpr:
    """Build one AST input paired with the source that rebuilds it.

    The value is produced by eval-ing the very expression that will be rendered, so the
    live input and its emitted source cannot disagree.
    """
    expr = f"ast.parse({snippet!r})" + (f".{accessor}" if accessor else "")
    # S307: Detective-synthesized expr rather than user input
    value = eval(expr, {"ast": ast})  # noqa: S307
    return SourceExpr(value=value, expr=expr, imports=("import ast",))


def ast_grid(type_name: str | None) -> list[SourceExpr]:
    """Candidate inputs for an ``ast.*``-typed parameter — the witness search's grid.

    Falls back to the ``ast.AST`` entry for an AST type with no explicit grid, so a new
    node type degrades to "a few real nodes" rather than to the integer grid.
    """
    if not type_name or not type_name.startswith("ast."):
        return []
    entries = _AST_GRID.get(type_name) or _AST_GRID["ast.FunctionDef"]
    out: list[SourceExpr] = []
    for snippet, accessor in entries:
        try:
            out.append(_ast_source_expr(snippet, accessor))
        # BLE001,S112: a bad entry must not sink the whole grid
        except Exception:  # noqa: BLE001,S112
            continue
    return out


def param_type_names(node) -> list[str | None]:
    """The base type name of each positional parameter (excluding self/cls), from
    its annotation — the shared bridge from a function's AST to typed inputs."""
    return [_type_of(a.annotation) for a in node.args.args if a.arg not in ("self", "cls")]


def structural_shape(node) -> dict:
    """The structural facts that decide whether the deterministic witness search can REACH a
    target's distinguishing inputs (feeds :func:`structural_input_difficulty`).

    Impure only in that it walks an ``ast`` node, so it is hand-tested, not pinnable — an AST is
    not an ``--input`` literal. It reduces the node to three booleans the pure decision consumes:

    * ``has_worklist_loop`` — a ``while`` whose controlling collection is BOTH ``.append``-ed and
      ``.pop``-ed inside it (a fixpoint / worklist). This is the shape that makes the reachable
      input space RECURSIVE: how many times the loop turns, and what it visits, depends on values
      pulled out of the input, so a flat scalar grid cannot drive it to its distinguishing states.
    * ``indexes_into_element`` — a chained subscript ``x[i][j]``: indexing INTO an element pulled
      out of a collection, the value cross-reference synthesis does not construct.
    * ``nested_container_param`` — a positional parameter annotated with a nested container
      (``list[list[...]]`` / ``list[tuple[...]]`` / ``dict[..., list[...]]``): the same recursive
      shape, declared in the signature.
    """
    positional = [*getattr(node.args, "posonlyargs", []), *node.args.args]
    worklist = False
    for while_node in (n for n in ast.walk(node) if isinstance(n, ast.While)):
        test_names = {x.id for x in ast.walk(while_node.test) if isinstance(x, ast.Name)}
        appended: set[str] = set()
        popped: set[str] = set()
        for call in ast.walk(while_node):
            if (
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Attribute)
                and isinstance(call.func.value, ast.Name)
            ):
                if call.func.attr == "append":
                    appended.add(call.func.value.id)
                elif call.func.attr == "pop":
                    popped.add(call.func.value.id)
        # The SAME name must drive the loop test and be both grown and drained — a plain
        # accumulator (append only) or an unrelated list is not a worklist.
        if appended & popped & test_names:
            worklist = True
            break
    # Indexing INTO an element pulled out of a collection — two spellings (#67). (a) a chained
    # subscript ``x[i][j]``; (b) a subscript on a NAME that is a for-/comprehension iteration target
    # (``for it in items: … it[0]`` or ``{it[0]: it for it in items}``), i.e. an element bound to a
    # variable and then indexed as a record. The record-worklist shape (helper_generic_clause's
    # ``[name, source, deps]`` triples) uses (b), which the chained-subscript test alone misses — so a
    # reached-but-undistinguished record survivor (an index-swap invisible on a name==source sample)
    # would mis-read ``flat`` and mis-class as flag-eligible ``candidate_equivalent``. (b) closes that.
    _iter_targets: set[str] = set()
    for _n in ast.walk(node):
        if isinstance(_n, (ast.For, ast.AsyncFor)) and isinstance(_n.target, ast.Name):
            _iter_targets.add(_n.target.id)
        elif isinstance(_n, ast.comprehension) and isinstance(_n.target, ast.Name):
            _iter_targets.add(_n.target.id)
    indexes_into_element = any(
        isinstance(n, ast.Subscript)
        and (
            isinstance(n.value, ast.Subscript)
            or (isinstance(n.value, ast.Name) and n.value.id in _iter_targets)
        )
        for n in ast.walk(node)
    )
    nested_container_param = any(
        isinstance(a.annotation, ast.Subscript)
        and any(isinstance(s, ast.Subscript) for s in ast.walk(a.annotation.slice))
        for a in positional
        if a.annotation is not None
    )
    return {
        "has_worklist_loop": worklist,
        "indexes_into_element": indexes_into_element,
        "nested_container_param": nested_container_param,
    }


def structural_input_difficulty(
    has_worklist_loop: bool, indexes_into_element: bool, nested_container_param: bool
) -> str:
    """Pure (#67 detector — pinned): does this target have the shape whose distinguishing inputs
    the deterministic witness search does NOT synthesize?

    Returns ``"deep_structural"`` when it does — the caller should then caution that a persisting
    survivor may be KILLABLE with a nested / cross-referential input rather than equivalent, so a
    ``flag`` needs a differential check first — and ``"flat"`` otherwise.

    Fires only on a worklist/fixpoint loop (the recursive-reachability signal) COMBINED with either
    indexing into collection elements or a nested-container parameter. The worklist is REQUIRED: a
    nested parameter iterated flatly is within synthesis's reach, and a chained subscript in a
    straight-line function does not by itself defeat the scalar grid. Conservative on purpose — a
    false ``"deep_structural"`` only adds an advisory, but it must not fire on ordinary functions.
    """
    if has_worklist_loop and (indexes_into_element or nested_container_param):
        return "deep_structural"
    return "flat"


def _const_index(sl: ast.AST) -> int | None:
    """The integer of a constant subscript index ``x[0]`` (not ``x[True]``); else ``None``."""
    if isinstance(sl, ast.Constant) and isinstance(sl.value, int) and not isinstance(sl.value, bool):
        return sl.value
    return None


def _iter_origin(node: ast.AST, origin: dict[str, str]) -> str | None:
    """The parameter an iterable expression draws its ELEMENTS from — ``A`` / ``list(A)`` /
    ``sorted(A)`` — through the origin map; ``None`` when it is not a traced parameter."""
    if isinstance(node, ast.Name):
        return origin.get(node.id)
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in ("list", "set", "tuple", "sorted", "reversed")
        and node.args
    ):
        return _iter_origin(node.args[0], origin)
    return None


def _traces_to(value: ast.AST, origin: dict[str, str]) -> str | None:
    """The parameter a value expression originates from, through a BOUNDED def-use grammar:
    a name; a view constructor over a traced value (``list(x)``); an element pulled from a
    traced collection (``x.pop()``); or a comprehension whose element IS its iteration target
    (``{y for y in A ...}`` — a re-collection of ``A``'s elements). ``None`` otherwise —
    conservative, so a value the grammar cannot trace induces no coupling edge."""
    if isinstance(value, ast.Name):
        return origin.get(value.id)
    if isinstance(value, ast.Call):
        f = value.func
        if isinstance(f, ast.Name) and f.id in ("list", "set", "tuple", "sorted", "reversed") and value.args:
            return _traces_to(value.args[0], origin)
        if isinstance(f, ast.Attribute) and f.attr == "pop" and isinstance(f.value, ast.Name):
            return origin.get(f.value.id)  # an element of the popped list shares its origin
    if isinstance(value, (ast.SetComp, ast.ListComp, ast.GeneratorExp)) and len(value.generators) == 1:
        g = value.generators[0]
        if isinstance(value.elt, ast.Name) and isinstance(g.target, ast.Name) and value.elt.id == g.target.id:
            return _iter_origin(g.iter, origin)
    return None


def _key_origin(expr: ast.AST, origin: dict[str, str]) -> str | None:
    """The parameter a KEY expression traces to — a name ``n`` or a popped element
    ``frontier.pop()`` — for a subscript slice or a membership left operand."""
    if isinstance(expr, ast.Name):
        return origin.get(expr.id)
    if (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Attribute)
        and expr.func.attr == "pop"
        and isinstance(expr.func.value, ast.Name)
    ):
        return origin.get(expr.func.value.id)
    return None


def _param_origins(node: ast.FunctionDef | ast.AsyncFunctionDef, params: set[str]) -> dict[str, str]:
    """Map each local name to the PARAMETER its value originates from, by a bounded fixpoint over
    the function's assignments and for-targets (``frontier = list(need)`` ← ``need`` ← ``referenced``).
    Over-approximate and conservative: a mis-trace only feeds the positive-only coupling search a
    candidate that fails to distinguish, never a false kill."""
    origin: dict[str, str] = {p: p for p in params}
    stmts = list(ast.walk(node))
    for _ in range(len(stmts) + 1):  # bounded — converges in ≤ (chain length) passes
        changed = False
        for n in stmts:
            tgt = src = None
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                tgt, src = n.targets[0].id, _traces_to(n.value, origin)
            elif isinstance(n, (ast.For, ast.AsyncFor)) and isinstance(n.target, ast.Name):
                tgt, src = n.target.id, _iter_origin(n.iter, origin)
            if tgt and src and origin.get(tgt) != src:
                origin[tgt] = src
                changed = True
        if not changed:
            break
    return origin


def conditioning_edge(node: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[int, int, int] | None:
    """Extract a value-referential CONDITIONING EDGE between two parameters (#67, decidable for this
    bounded grammar). Returns ``(collection_idx, key_field, ref_idx)`` — positional indices in the
    ``self``/``cls``-skipped order :func:`engine._input_grids` builds grids in — when a dict is
    comprehended from a collection parameter keyed on its elements' field ``key_field``
    (``{e[k]: ... for e in A}``) and a value derived from a SECOND parameter is used as a key into,
    or membership-tested against, that dict. ``None`` when no such edge is present.

    This is the surface form of inter-parameter coupling. To reach the conditioned path, the
    referencing parameter's values must be drawn from the collection's key field — a relation
    independent-sampling synthesis cannot construct, and the reason a coupled survivor reads as an
    unreached candidate-equivalent. It is a dataflow fact on the AST, not an inference: extractable
    exactly because the program committed the relation to structure (a dict comprehension and a key
    lookup), never to an implicit register. Conservative throughout — an untraceable key yields
    ``None`` — so the coupling-aware synthesis it gates stays positive-only (a wrong extraction feeds
    a candidate that fails to distinguish, never a false COMPLETE).
    """
    params = [a.arg for a in node.args.args if a.arg not in ("self", "cls")]
    if len(params) < 2:
        return None  # coupling is BETWEEN parameters
    idx = {p: i for i, p in enumerate(params)}
    origin = _param_origins(node, set(params))

    keyed: dict[str, tuple[str, int]] = {}  # dict-var -> (collection param, key field)
    for n in ast.walk(node):
        if not (
            isinstance(n, ast.Assign)
            and len(n.targets) == 1
            and isinstance(n.targets[0], ast.Name)
            and isinstance(n.value, ast.DictComp)
            and len(n.value.generators) == 1
        ):
            continue
        g = n.value.generators[0]
        key = n.value.key
        coll = _iter_origin(g.iter, origin)
        key_field = _const_index(key.slice) if isinstance(key, ast.Subscript) else None
        if (
            isinstance(g.target, ast.Name)
            and coll is not None
            and key_field is not None
            and isinstance(key, ast.Subscript)
            and isinstance(key.value, ast.Name)
            and key.value.id == g.target.id
        ):
            keyed[n.targets[0].id] = (coll, key_field)
    if not keyed:
        return None

    for n in ast.walk(node):
        if isinstance(n, ast.Subscript) and isinstance(n.value, ast.Name) and n.value.id in keyed:
            dname, kexpr = n.value.id, n.slice
        elif (
            isinstance(n, ast.Compare)
            and len(n.ops) == 1
            and isinstance(n.ops[0], (ast.In, ast.NotIn))
            and isinstance(n.comparators[0], ast.Name)
            and n.comparators[0].id in keyed
        ):
            dname, kexpr = n.comparators[0].id, n.left
        else:
            continue
        coll, key_field = keyed[dname]
        ref = _key_origin(kexpr, origin)
        if ref is not None and ref != coll and ref in idx and coll in idx:
            return (idx[coll], key_field, idx[ref])
    return None


def _dep_field(node: ast.FunctionDef | ast.AsyncFunctionDef) -> int | None:
    """The record field iterated as a cross-reference list — the ``j`` in a lookup's ``[j]`` when it
    is the iterable of a ``for``/comprehension — in BOTH spellings: the chained ``by_name[n][2]`` and
    the intermediate-variable ``it = by_name[n]`` … ``for d in it[2]``. This is the field a coupled
    worklist follows, so filling it (and only it) with a multi-hop graph both drives the fixpoint and
    keeps the other fields well-typed (a deps list in a string field just makes the body raise).
    ``None`` when the shape is absent."""
    lookup_vars = {  # names bound to a dict/collection subscript: it = by_name[n]
        n.targets[0].id
        for n in ast.walk(node)
        if isinstance(n, ast.Assign)
        and len(n.targets) == 1
        and isinstance(n.targets[0], ast.Name)
        and isinstance(n.value, ast.Subscript)
        and isinstance(n.value.value, ast.Name)
    }
    for n in ast.walk(node):
        it = n.iter if isinstance(n, (ast.For, ast.AsyncFor, ast.comprehension)) else None
        if not isinstance(it, ast.Subscript):
            continue
        j = _const_index(it.slice)
        if j is None:
            continue
        base = it.value
        if isinstance(base, ast.Subscript):  # chained  D[key][j]
            return j
        if isinstance(base, ast.Name) and base.id in lookup_vars:  # it = D[key]; it[j]
            return j
    return None


def _record_arity(node: ast.FunctionDef | ast.AsyncFunctionDef) -> int:
    """One past the largest constant field index the body reads off an element (``e[0]``, ``e[2]``)
    — the record width a coupling-aware witness must build. ``0`` when nothing is indexed."""
    mx = -1
    for n in ast.walk(node):
        if isinstance(n, ast.Subscript):
            j = _const_index(n.slice)
            if j is not None and j > mx:
                mx = j
    return mx + 1 if mx >= 0 else 0


def coupled_topologies(arity: int, key_field: int, dep_field: int | None) -> list[tuple[list, list]]:
    """A fixed library of ``(records, seeds)`` pairs realizing the conditioning edge (#67, pure).

    Each record is a length-``arity`` list whose ``key_field`` carries a DISTINCT name ``n{i}`` (so a
    field-index swap is observable — the sample that hides it has ``name == source``), whose
    ``dep_field`` carries the names of other records (so a transitive-closure loop iterates), and
    whose other fields carry distinct fillers. ``seeds`` names INTO the records, the tie an
    independent grid cannot build. The topologies — chain, 2-cycle, branch, and a seed naming a
    MISSING record — mirror ``engine._ADJACENCY_TOPOLOGIES`` for the string-keyed, cross-parameter
    case. All values are ``--input``-expressible (str / list[str]), so a kill renders as a literal.
    Empty when the shape is degenerate (``arity < 1`` or an out-of-range key field)."""
    if arity < 1 or not (0 <= key_field < arity):
        return []
    df = dep_field if (dep_field is not None and 0 <= dep_field < arity and dep_field != key_field) else None
    if df is None and arity >= 2:
        df = (key_field + 1) % arity  # a distinct field to carry deps when the body's is unknown

    def rec(i: int, deps: list[str]) -> list:
        row: list = [f"f{i}_{k}" for k in range(arity)]  # distinct filler per (record, field)
        row[key_field] = f"n{i}"
        if df is not None:
            row[df] = list(deps)
        return row

    return [
        ([rec(0, ["n1"]), rec(1, ["n2"]), rec(2, [])], ["n0"]),  # chain n0→n1→n2
        ([rec(0, ["n1"]), rec(1, ["n0"])], ["n0"]),  # 2-cycle n0⇄n1
        ([rec(0, ["n1", "n2"]), rec(1, []), rec(2, [])], ["n0"]),  # branch, shared frontier
        ([rec(0, [])], ["n0", "absent"]),  # a seed naming a MISSING record (the not-in-dict branch)
    ]


def residual_disposition(
    is_killable: bool,
    is_crash_only: bool,
    structural_difficulty: str,
    reached: bool = True,
    inputs_expressible: bool = True,
) -> str:
    """The KIND of residual a surviving mutant is, and thus its one next action (F2/#67 — pure, pinned).

    A candidate-equivalent (no distinguishing input found) is NOT one thing, and collapsing the kinds
    into one flag-eligible code is a false specification claim. Two negative-entropy
    signals the search ALREADY computes — and used to discard here — tell them apart (§6, the
    expressibility boundary; Def. 1.4's RIP: Reachability–Infection–Propagation):

      * ``reached``            — was the mutant's mutated line EXECUTED by any tried input? A survivor
                                whose mutation never ran (R fails) is categorically NOT an equivalent;
                                a reaching literal exists, the search just did not construct it.
      * ``inputs_expressible`` — does the value that EXERCISES the function have an ``--input`` literal
                                form? False ⇒ a domain-object function: no ``--input`` can supply a
                                differentiator, so a candidate-equivalent here needs a hand-built FIXTURE,
                                and telling the reader to ``--input`` it is the broken ask that loops.

      "killer_ready"        a witness exists — synthesize the test (not really a residual)
      "value_residual"      crash-only: a crash input distinguishes it, no value PINS it
      "fixture_residual"    inputs are inexpressible (a domain object) — likely KILLABLE with a hand-built
                            differential fixture, NEVER an ``--input``; NEVER flag (§6 door 3, serialize_rule)
      "structural_residual" a reaching literal exists but the search did not construct it — deep_structural
                            (nested/cross-referential, B0) OR simply unreached; ``--input``, NEVER flag
      "candidate_equivalent" REACHED ∧ expressible ∧ no input found — an UNRESOLVED candidate
                            (KNOWABILITY §10), not a proven equivalence; flag OK. Named a candidate
                            (B-classes): it was ``genuine_equivalent``, a name that claimed the proof
                            no search supplies

    Order is the point: a killer outranks everything; crash-only is a value_residual with a known
    distinguishing input; inexpressibility (the domain-object door) outranks the structural gate because
    no ``--input`` helps there; ``candidate_equivalent`` is minted ONLY when the mutation was actually
    reached over expressible inputs — the RIP condition a flag-safe equivalence requires. Defaults are
    the flag-safe identity (reached, expressible), so a caller that supplies neither signal keeps the
    prior deep_structural/flat behaviour exactly.
    """
    if is_killable:
        return "killer_ready"
    if is_crash_only:
        return "value_residual"
    if not inputs_expressible:
        return "fixture_residual"
    if structural_difficulty == "deep_structural":
        return "structural_residual"
    if not reached:
        return "structural_residual"
    return "candidate_equivalent"


def structural_residual_handback(inputs_expressible: bool) -> str:
    """How to resolve a ``structural_residual`` — the escalation dispatch (F2 — pure, pinned).

    A structural residual is likely KILLABLE with a nested / cross-referential input the deterministic
    witness search does not reach. WHICH hand-back is honest depends on whether that input has a
    literal form:

      "structural_input"    ``inputs_expressible`` — the input CAN be typed, so ``--input`` (a nested
                            literal) or a differential check is the ask
      "structural_fixture"  NOT expressible — no ``--input`` can express it (a domain object / built
                            state), so a hand-written test with a real value is the ask, NOT ``--input``

    Splitting them is the same discipline as ``converge_next_action``: never send a reader to
    ``--input`` for a residual whose distinguishing input has no literal form — that is the broken ask
    that loops.
    """
    return "structural_input" if inputs_expressible else "structural_fixture"


_TYPE_GRID: dict[str, list] = {
    "int": [-1, 0, 1, 2, 3],
    # 1.0625 = 1 + 1/16: exactly representable, four decimal digits. Every other
    # float here has ≤1, so no grid input could EVER witness a precision-class
    # mutant — round(x, 2) vs round(x, 3) vs "the call is gone" all agree on
    # halves. Measured: both `return round(cost, 3)` and `return cost` sat
    # unprovable ("no distinguishing input in 35 tried") until this value.
    "float": [-1.0, 0.0, 1.0, 2.5, 1.0625],
    "bool": [False, True],
    "str": ["", "a", "abc"],
}


def _grid_for(type_name: str | None) -> list:
    """Candidate values for a parameter of the given annotation.

    AST-typed parameters get the AST grid (see :func:`ast_grid`). Everything else falls
    back to the integer grid, which is right for unannotated numeric code and WRONG for
    any type the grid does not know: the witness search then feeds ``-1`` to a function
    expecting a node, every candidate dies on AttributeError, no witness is ever found,
    and every survivor is reported "equivalent but UNPROVEN" — a claim about the
    synthesizer wearing the costume of a claim about the code. Measured on Wesker's
    ``_deletable_stmt_ids`` (one ``ast.FunctionDef`` param): 64 of 68 behaviors
    unprovable, purely because the grid handed it integers.
    """
    if type_name and type_name.startswith("ast."):
        return list(ast_grid(type_name))
    return _TYPE_GRID.get(type_name or "", _TYPE_GRID["int"])


def is_scalar_type(type_name: str | None) -> bool:
    """True when the type has a built-in value grid (so it needs no synthesis)."""
    return type_name in _TYPE_GRID


def bounded_product(grids: list[list], cap: int = 32) -> list[tuple]:
    """Candidate arg tuples from per-parameter value lists: full cartesian product
    when small, else rotated rows so wide signatures stay bounded.

    The fallback gives every grid value up to THREE companion contexts, not one. A single
    zip pairing can accidentally sabotage exactly the value it exists to try: the one
    ``quantity == 0`` row draws the one companion that makes the original raise (no witness
    is measurable there), the one ``quantity == 50`` row draws the price that zeroes out the
    discount difference (original and mutant agree there). Rotating the LATER parameters per
    repeat — ``grids[j][(i + r*j) % len]`` — keeps each lead value while varying its
    companions, so one poisoned pairing no longer decides a mutant's whole verdict. Still
    bounded: at most ``cap`` rows, deduplicated, richest-first (each value's rotations sit
    adjacent, so truncation costs the tail values their variety, not the lead values theirs).
    """
    if not grids:
        return [()]
    total = 1
    for grid in grids:
        total *= max(1, len(grid))
    if total <= cap:
        return [tuple(combo) for combo in itertools.product(*grids)]
    longest = max(len(grid) for grid in grids)
    rows: list[tuple] = []
    for i in range(longest):
        for r in range(3):
            row = tuple(grid[(i + r * j) % len(grid)] for j, grid in enumerate(grids))
            try:
                duplicate = row in rows
            # BLE001: opaque equality cannot justify dropping a candidate
            except Exception:  # noqa: BLE001
                duplicate = False
            if not duplicate:
                rows.append(row)
            if len(rows) >= cap:
                return rows
    return rows


def typed_inputs(param_types: list[str | None], cap: int = 32) -> list[tuple]:
    """Type-appropriate candidate arg tuples from parameter annotations, so the
    witness search exercises non-numeric functions (a str function gets strings,
    not ints)."""
    if not param_types:
        return [()]
    return bounded_product([_grid_for(t) for t in param_types], cap)


def candidate_inputs(arity: int, max_int: int = 3) -> list[tuple]:
    """Candidate positional-arg tuples for the witness search.

    Richer inputs distinguish more killable-but-surviving mutants (fewer false
    'equivalent' verdicts), so for ≤2 params take the full small-integer product
    (boundary values like 0 and -1 included); for wider signatures fall back to
    diagonals plus a few varied orderings to stay bounded.
    """
    if arity <= 0:
        return [()]
    # 1.0625 for the same reason as _TYPE_GRID's: unannotated numeric code needs
    # one decimal-rich value or precision mutants have no witness in the pool.
    base = [-1, 0, 1, 2, max_int, 1.0625]
    if arity <= 2:
        return [tuple(combo) for combo in itertools.product(base, repeat=arity)]
    diagonals = [tuple([v] * arity) for v in base]
    varied = [
        tuple(range(1, arity + 1)),
        tuple(range(arity, 0, -1)),
        tuple(i % 3 for i in range(arity)),
    ]
    return diagonals + varied


# The boundary-probe pool's bound (#71): how many rows the probe pass may add. The FULL product of
# the per-parameter probes is taken whenever it fits — every pure decision measured in #71 does
# (18, 27, 100, 12 rows) — and a pairwise covering array stands in above it, so every pair of
# probe values still meets in some row. Each row costs two direct calls per RESIDUAL mutant only.
PROBE_CAP = 256

# Values a dict probe stores under each key the body reads, by the mapping's declared value type.
# Two distinct values and the falsy one, because the reads that decide are `==` between two
# records (needs two different values) and `bool(d.get(k, ""))` (needs the empty one).
_PROBE_MAPPING_VALUES: dict[str, list] = {
    "int": [0, 1],
    "float": [0.0, 1.0],
    "bool": [False, True],
    "str": ["x", "y", ""],
}


def _dedupe_typed(values: list) -> list:
    """Order-preserving dedupe that keeps ``1``, ``1.0`` and ``True`` apart (they hash equal)."""
    out: list = []
    seen: set[tuple[type, Any]] = set()
    for v in values:
        key = (type(v), repr(v))
        if key not in seen:
            seen.add(key)
            out.append(v)
    return out


def sign_mirror(value: Any) -> Any:
    """``value`` with the sign of every number in it flipped (D#140 item 5, pure — pinned). An int or float
    is negated (``0`` and ``nan`` stay: they have no mirror), a list, tuple, set, frozenset or dict
    (values only) is mirrored element-wise, and anything else, ``bool`` and ``str`` included, is itself.
    The mirror of a positive input is the one that tells ``abs`` and a sign-dropping rewrite from the
    original: every positive input the grid and the covering tests supply leaves ``abs(x) == x``."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return -value if value == value and value != 0 else value
    if isinstance(value, (list, tuple, set, frozenset)):
        return type(value)(sign_mirror(v) for v in value)
    if isinstance(value, dict):
        return {k: sign_mirror(v) for k, v in value.items()}
    return value


def mirrored_inputs(pool: list[tuple], limit: int = 12) -> list[tuple]:
    """The sign mirrors of a pool's inputs that differ from them and can be typed as ``--input`` (D#140
    item 5): an all-negative list for a list of positives, a negated scalar for a scalar. Order follows
    the pool, repeats and inputs the mirror leaves unchanged are dropped, and at most ``limit`` are
    returned, so the probe stays one function's bounded work."""
    out: list[tuple] = []
    for args in pool:
        try:
            mirror = tuple(sign_mirror(a) for a in args)
        except TypeError:
            continue
        if mirror == args or not is_expressible(mirror) or any(mirror == m for m in out):
            continue
        out.append(mirror)
        if len(out) >= limit:
            break
    return out


def boundary_probe_values(
    type_name: str, optional: bool, constants: list, keys: list, value_type: str = ""
) -> list | None:
    """The boundary probes for ONE parameter (#71, pure — pinned), or None when its type has no
    literal probe domain (the caller then uses the ordinary grid, or declines the probe pass).

    The witness search under-searched domains it could fully express (§R5b): on
    ``outcome_disposition(int, int, bool)`` four candidate-equivalents fell to the obvious inputs
    ``(1,0,False)``…, and on ``step_budget_verdict(iterations, cap: int | None)`` the ``None`` half of
    ``cap`` was never tried at all. A probe is a value AT or JUST INSIDE an edge the function's own
    body draws, plus the members of the type a guard tests for:

      * the ``None`` of an Optional parameter — FIRST, because a guard on it (``if cap is None``) is
        the one boundary no value of the other member can reach;
      * ``bool``: both members;
      * ``int``: each constant the body compares the parameter against, with its neighbours
        ``c-1, c, c+1`` (one on each side of every edge), then ``0, 1, -1``;
      * ``float``: each constant ``c`` with ``c±1`` and the INTERIORS ``c±0.5`` — a VALUE mutant that
        moves ``<= 0`` to ``<= -1`` differs only strictly inside ``(-1, 0)``, where no integer lands
        (#76's ``spread_ratio``), then ``0.0, ±0.5, ±1.0``;
      * ``str``: the literals the body compares against, then ``""``, the whitespace-only ``" "`` (the
        ``.strip()`` edge) and a non-matching ``"x"``;
      * ``dict``: ``{}``, then each key the body reads with two distinct values and the falsy one
        (typed by ``value_type``, strings when undeclared), all keys at once, and an unread key.

    ``constants`` are the literals the body compares THIS parameter against (``==``/``in`` and the
    orderings), in source order; ``keys`` the string keys the body reads off any mapping.
    """
    head: list = [None] if optional else []
    if type_name == "bool":
        return head + [False, True]
    # Finite and float-representable only: a `1e309` literal is `inf`, and an int past 1e308 has no
    # float — neither is an edge a neighbour can be taken of.
    numeric = [
        c
        for c in constants
        if isinstance(c, (int, float)) and not isinstance(c, bool) and abs(c) < 1e300 and math.isfinite(c)
    ]
    floaty = type_name == "float" or (type_name == "" and any(isinstance(c, float) for c in numeric))
    if floaty:
        around = [float(n) for c in numeric for n in (c - 1, c - 0.5, c, c + 0.5, c + 1)]
        return head + _dedupe_typed(around + [0.0, 0.5, -0.5, 1.0, -1.0])
    if type_name == "int" or (type_name == "" and numeric):
        around = [n for c in numeric for n in (int(c) - 1, int(c), int(c) + 1)]
        return head + _dedupe_typed(around + [0, 1, -1])
    if type_name == "str":
        literals = [c for c in constants if isinstance(c, str)]
        return head + _dedupe_typed(literals + ["", " ", "x"])
    if type_name in ("dict", "Dict", "Mapping"):
        fills = _PROBE_MAPPING_VALUES.get(value_type, _PROBE_MAPPING_VALUES["str"])
        read = [k for k in dict.fromkeys(keys) if isinstance(k, str)]
        probes: list = [{}]
        probes += [{k: v} for k in read for v in fills]
        if len(read) > 1:
            probes.append(dict.fromkeys(read, fills[0]))
        probes.append({"_unread": fills[0]})
        return head + probes
    if type_name == "None":
        return [None]
    return None


def probe_rows(grids: list[list], cap: int = PROBE_CAP) -> list[tuple]:
    """Probe rows from per-parameter probe lists (#71): the FULL product when it fits under ``cap``,
    else a deterministic pairwise covering array — every pair of values of every two parameters meets
    in at least one row (until ``cap``), which is what a two-parameter boundary such as ``(1, 0, False)``
    needs and what ``bounded_product``'s three rotations per lead value do not guarantee. Rows are
    ordered from each list's head, so the ``None`` of an Optional is probed first."""
    if not grids:
        return [()]
    total = 1
    for grid in grids:
        total *= max(1, len(grid))
    if total <= cap:
        return [tuple(combo) for combo in itertools.product(*grids)]
    return [
        tuple(grids[k][i] for k, i in enumerate(row))
        for row in _pairwise_indices([len(g) for g in grids], cap)
    ]


def _pairwise_indices(sizes: list[int], cap: int) -> list[tuple[int, ...]]:
    """Greedy all-pairs over value INDICES (values may be unhashable): seed each row with the first
    uncovered pair, fill every other position with the index covering the most uncovered pairs
    against the positions already fixed (ties to the lowest index), until all pairs are covered or
    ``cap`` rows exist. Deterministic."""
    n = len(sizes)
    if n == 1:
        return [(i,) for i in range(min(sizes[0], cap))]
    uncovered = {
        (p, a, q, b)
        for p in range(n)
        for q in range(p + 1, n)
        for a in range(sizes[p])
        for b in range(sizes[q])
    }
    rows: list[tuple[int, ...]] = []
    while uncovered and len(rows) < cap:
        p, a, q, b = min(uncovered)
        row: list[int | None] = [None] * n
        row[p], row[q] = a, b
        for k in range(n):
            if row[k] is None:
                gains = [(_pair_gain(row, k, c, uncovered), -c) for c in range(sizes[k])]
                row[k] = -max(gains)[1]
        done = tuple(int(i) for i in row if i is not None)
        for x in range(n):
            for y in range(x + 1, n):
                uncovered.discard((x, done[x], y, done[y]))
        rows.append(done)
    return rows


def _pair_gain(row: list[int | None], k: int, c: int, uncovered: set[tuple[int, int, int, int]]) -> int:
    """How many still-uncovered pairs value ``c`` at position ``k`` would cover against the
    positions of ``row`` already fixed."""
    return sum(
        1
        for m, fixed in enumerate(row)
        if fixed is not None and ((m, fixed, k, c) if m < k else (k, c, m, fixed)) in uncovered
    )


@dataclass(frozen=True)
class Witness:
    """A concrete input on which the original and the mutant observably differ."""

    args: tuple
    original: str  # repr of the original's outcome
    mutant: str  # repr of the mutant's outcome
    # The original's outcome ITSELF (None when it raised — the raises-witness path pins
    # that instead). A repr cannot answer "is this a set", and that question decides
    # whether pinning the outcome by repr is sound or hash-seed flaky
    # (`characterization.golden_assert_line`). Carried, never rendered.
    #
    # ``compare=False``: a witness IS (args, original repr, mutant repr) — the live value is
    # a payload for rendering, not identity, and it is already summarised by ``original``.
    # Including it would also hand __eq__ a value that may not compare cleanly (an array).
    original_value: Any = field(default=None, compare=False)
    # The MUTANT's outcome value itself (None when it raised or the search did not capture it) —
    # symmetric to ``original_value``. A repr cannot answer "is this a frozenset or a set", and
    # that leaf type distinction is what ``distinction_pin_lines`` must pin when ``==`` cannot see
    # it: the channel-isolation case (value-``==``-equal, type-distinct — μ⁻'s p_type/p_ctype
    # surfacing in the positive path). Without the live value, an object/dataclass mutant repr is
    # not ``literal_eval``-able, the pin silently degrades to empty, and the distinction is
    # mis-reported as a sound-but-non-killing witness. Carried, never rendered; ``compare=False``
    # for the same reason as ``original_value``.
    mutant_value: Any = field(default=None, compare=False)
    # A receiver-STATE witness (#25 fallback): the (attribute, literal-repr) pairs the emitted test
    # asserts on the receiver AFTER the call, for a method whose mutation changed only instance state
    # and left the return identical (a visitor appending to ``self.reasons`` returns None either way,
    # so no return observation can pin it). None for an ordinary value witness; its presence routes
    # rendering to the state form (``recv = make(); recv.m(args); assert recv.attr == <lit>``).
    # ``compare=False`` — a rendering payload, like the live values, not part of witness identity.
    state_pins: tuple[tuple[str, str], ...] | None = field(default=None, compare=False)


# A memory address inside an exception message ("<Foo object at 0x10a3f2b50>") differs every
# run, so an outcome carrying one is not a fact about the code — it is a fact about this
# process. Comparing two invents differences; asserting one writes a test that fails tomorrow.
_VOLATILE_IN_MESSAGE = re.compile(r"0x[0-9a-fA-F]{4,}")


# Bounded classification (#42): the witness/equivalence search re-executes surviving mutants
# DIRECTLY, and a non-terminating mutant here hung Detective forever — past Wesker's profile bound,
# which this path never crosses. Each direct execution is capped; a timeout is a distinct, non-
# witness outcome, and interrupt.abandon (the same primitive the engine uses) stops the runaway.
_CLASSIFY_TIMEOUT_S = 5.0
_CLASSIFY_UNWIND_S = 0.25
_OUTCOME_TIMEOUT = "<classifier-timeout>"
_OUTCOME_WALL_UNDETERMINED = _OUTCOME_TIMEOUT
_OUTCOME_DIVERGED = "<step-budget-divergent>"
_OUTCOME_UNCOPYABLE = "<uncopyable-input>"
# An input whose speculative run tried to write a file (#105, #30): `block_fs_writes` prevented the
# write, so the run is no observation of the function. A FIXED marker, never the blocked path: two
# sides refusing different paths must not read as a distinguishing outcome.
_OUTCOME_WRITE_REFUSED = "<write-refused>"
# An input whose speculative run attempted a process effect (D#141): a spawn, a signal, a resource limit,
# the working directory or the environment, refused before it ran. Its own sign, never the write
# marker: a page naming it must not say "the function writes files" of a function that spawns.
_OUTCOME_EFFECT_REFUSED = "<effect-refused>"

# WHY an input (or a whole search) left a mutant UNCLASSIFIED: the named causes of a `blocked` pair
# (Detective#80). They all used to read `blocked` and render `wall-undetermined`, but the remedies
# differ: a wall that fired is the machine's; an input that cannot be copied wants a different input;
# a refused write or effect wants a test that stubs it; an equal truncated iterator wants a longer
# look; a distinction whose payload was lost wants a re-run; a spent aggregate deadline wants a longer
# one. An original that runs past the probe cap is NOT a cause: the count cannot decide that input, so
# the pair is compared unarmed under the wall, as the engine does (`_observe_pair`).
BLOCKED_WALL = "wall-undetermined"
BLOCKED_UNCOPYABLE = "uncopyable-input"
BLOCKED_WRITE = "write-refused"
BLOCKED_EFFECT = "effect-refused"
BLOCKED_TRUNCATED = "truncated-iterator"
BLOCKED_PAYLOAD = "payload-missing"
BLOCKED_DEADLINE = "deadline-exhausted"
BLOCKED_CAUSES: tuple[str, ...] = (
    BLOCKED_WALL,
    BLOCKED_UNCOPYABLE,
    BLOCKED_WRITE,
    BLOCKED_EFFECT,
    BLOCKED_TRUNCATED,
    BLOCKED_PAYLOAD,
    BLOCKED_DEADLINE,
)
# The outcome a side produced -> the cause it blocks the pair with. The MUTANT's divergence is a finding,
# `step-budget-divergent`, not a block. An ORIGINAL the count stopped is undecided by count and only the
# wall can bound it: `_observe_pair` runs it again unarmed, so the arm in `blocked_cause` guards a caller
# that hands it such an outcome directly, and names it by the one bound that can still decide it.
_BLOCKING_OUTCOME_CAUSE: dict[str, str] = {
    _OUTCOME_TIMEOUT: BLOCKED_WALL,
    _OUTCOME_UNCOPYABLE: BLOCKED_UNCOPYABLE,
    _OUTCOME_WRITE_REFUSED: BLOCKED_WRITE,
    _OUTCOME_EFFECT_REFUSED: BLOCKED_EFFECT,
}


class UncopyableInputError(ValueError):
    """Raised when candidate inputs cannot be defensively deepcopied (#127)."""


def _extract_code(fn: Any) -> Any:
    """Extract the underlying code object, unwrapping wrappers (ReceiverBound, entry probe, etc.)."""
    cur = fn
    while hasattr(cur, "__wrapped__"):
        cur = cur.__wrapped__
    if hasattr(cur, "_fn"):
        cur = cur._fn
    while hasattr(cur, "__wrapped__"):
        cur = cur.__wrapped__
    return getattr(cur, "__code__", None)


# Elements observed before an iterator outcome is TRUNCATED (its suffix left unknown).
_ITER_PREFIX_MAX = 64


def _observe(value: Any) -> str:
    """A comparable, address-free observation of a value — the SHARED outcome the equivalence and
    characterization paths both read.

    ``repr`` is unsound for a ONE-SHOT iterator: ``filter`` / ``map`` / a generator repr as
    ``<... object at 0xADDR>``, so two EQUAL results differ only by address and a mutant manufactures
    a witness no test can ever pin (the funcy ``where`` / ``pluck`` failure). A one-shot iterator
    (``iter(x) is x`` — a list/str/dict returns a NEW iterator and is untouched) is observed by
    CONTENT, bounded:

      * ``<iter T exhausted [...]>`` — StopIteration within N: the whole result, pinnable exactly.
      * ``<iter~trunc T [...]>`` — more than N elements: a prefix only. Equal-truncated is UNKNOWN,
        never ``same`` (a suffix past N could still differ — proving equivalence there is a false
        certificate on a long/infinite generator); a DIFFERING prefix is a real kill.
      * ``<iter T raised@k E>`` — iteration itself raised at element k.

    Element reprs are address-scrubbed for the same reason the whole is. Consumes ``value`` — safe
    because the caller produced it FRESH for this one observation.
    """
    try:
        one_shot = iter(value) is value
    except TypeError:  # not iterable at all — a plain value
        return repr(value)
    if not one_shot:  # a re-iterable container: its repr is stable and address-free
        return repr(value)
    name = type(value).__name__
    prefix: list[str] = []
    try:
        for element in value:
            if len(prefix) >= _ITER_PREFIX_MAX:
                return f"<iter~trunc {name} {prefix}>"
            prefix.append(_VOLATILE_IN_MESSAGE.sub("0x_", repr(element)))
    except (KeyboardInterrupt, SystemExit):
        raise
    # BLE001: an iterator raising IS an observable outcome
    except BaseException as exc:  # noqa: BLE001
        return f"<iter {name} raised@{len(prefix)} {type(exc).__name__}>"
    return f"<iter {name} exhausted {prefix}>"


def _raised_marker(exc: BaseException) -> str:
    """The observable outcome of a raise — ``<raised Type: message>``, or ``<raised Type>`` when the
    message is empty or carries a memory address (an unstable message fabricates a witness that then
    fails ``property_holds``; a coarse type-only marker still earns the type-level kill). One
    definition, so ``_outcome``'s two raising branches (a blocked speculative write, and any other
    exception) render identically — the equality that makes a writing function yield no false
    value-witness."""
    message = str(exc)
    if not message or _VOLATILE_IN_MESSAGE.search(message):
        return f"<raised {type(exc).__name__}>"
    return f"<raised {type(exc).__name__}: {message}>"


def _with_receiver_state(fn: Callable[..., Any], obs: str) -> str:
    """Append the receiver's post-call state to an observed outcome (#25 fallback), when ``fn`` built
    one — a no-op for a plain function / static method (no receiver). Kept out of ``_outcome``'s
    worker so the observed-outcome path stays a single expression."""
    receiver = getattr(fn, "last_receiver", None)
    return obs if receiver is None else f"{obs} · state={_observe_receiver_state(receiver)}"


def _observe_receiver_state(receiver: Any) -> str:
    """An address-free observation of a receiver's instance state — the fallback outcome for a
    receiver-bound target whose RETURN the mutation does not change (#25 void/state methods). Sorted
    attributes, each value through :func:`_observe`, so an addressed repr or a one-shot iterator does
    not manufacture a phantom difference. ``<no __dict__>`` for a ``__slots__`` receiver — no
    observable instance state, so the fallback simply finds nothing there."""
    try:
        state = vars(receiver)
    except TypeError:
        return "<no __dict__>"
    return "{" + ", ".join(f"{k!r}: {_observe(state[k])}" for k in sorted(state)) + "}"


def blocked_cause(original_outcome: str, mutant_outcome: str, payload_present: bool) -> str:
    """Why one input's pair is `blocked`, as a named code, or "" when it is not (Detective#80, pure — pinned).

    The original's outcome is read first, as the pair has always been read: a side that could not run
    decides before the comparison. Then the mutant's. ``payload_present`` is whether the observations
    that would render a witness survived: a pair that differs without them has no evidence to show.

    * ``wall-undetermined`` — a side reached the per-call wall (a liveness bound, never a verdict), or
      the original was stopped by a count and never re-run unarmed (only the wall can bound it).
    * ``uncopyable-input`` — the input cannot be copied to run twice.
    * ``write-refused`` / ``effect-refused`` — the speculative run tried to write or spawn.
    * ``truncated-iterator`` — both sides agree on an iterator only up to the observed prefix.
    * ``payload-missing`` — the outcomes differ but the observation that would show it did not survive.
    """
    if original_outcome == _OUTCOME_DIVERGED:
        return BLOCKED_WALL
    original_cause = _BLOCKING_OUTCOME_CAUSE.get(original_outcome, "")
    if original_cause:
        return original_cause
    if mutant_outcome == _OUTCOME_DIVERGED:
        return ""
    mutant_cause = _BLOCKING_OUTCOME_CAUSE.get(mutant_outcome, "")
    if mutant_cause:
        return mutant_cause
    # An equal TRUNCATED iterator prefix is UNKNOWN, not equivalent: a suffix past the observed bound
    # could still differ, so declaring it 'same' would be a false certificate on a long or infinite
    # generator. A DIFFERING prefix is a real difference and falls through.
    if original_outcome == mutant_outcome and original_outcome.startswith("<iter~trunc"):
        return BLOCKED_TRUNCATED
    if original_outcome != mutant_outcome and not payload_present:
        return BLOCKED_PAYLOAD
    return ""


def _pair_disposition(original_outcome: str, mutant_outcome: str) -> str:
    """How one input distinguishes a mutant, from the ORIGINAL's and the MUTANT's outcomes.

    ``step-budget-divergent`` — mutant exceeded deterministic loop budget relative to original.
    ``blocked`` — the pair could not be classified (`blocked_cause` names why, #42): the mutant is left
    UNCLASSIFIED, never silently ``equivalent``. ``same`` — no observable
    difference. ``crash-only`` — the mutant NEWLY raises where the original returns (a crash-kill,
    which value-specification accounting does not credit). ``witness`` — a value-killable difference.
    """
    if blocked_cause(original_outcome, mutant_outcome, True):
        return "blocked"
    if mutant_outcome == _OUTCOME_DIVERGED:
        return "step-budget-divergent"
    if original_outcome == mutant_outcome:
        return "same"
    if mutant_outcome.startswith("<raised ") and not original_outcome.startswith("<raised "):
        return "crash-only"
    # An iterator that RAISES during iteration where the original EXHAUSTS (or truncates) produces no
    # value to pin — a crash distinction, not a value one, exactly like a top-level raise (funcy
    # `pluck`: a mutant whose `map` raises `TypeError` on the first element).
    if "raised@" in mutant_outcome and "raised@" not in original_outcome:
        return "crash-only"
    return "witness"


def _outcome_budget_s(deadline: float | None) -> float:
    """How long a single ``_outcome`` may run — ``min(the per-call cap, the remaining aggregate
    wall)`` (issue #31, reopened). The per-input search checked the wall only BEFORE each call, so a
    single ``_outcome`` still ran its fixed 5s even with 100ms of budget left; the classifier's wall
    was bounded but not truly AGGREGATE. Clamped at 0 so a blown deadline abandons the call at once
    rather than granting it a full cap. ``None`` = no aggregate wall → the per-call cap stands."""
    import time as _t

    wall = _stretched_wall(_CLASSIFY_TIMEOUT_S)
    if deadline is None:
        return wall
    return max(0.0, min(wall, deadline - _t.monotonic()))


def _stretched_wall(seconds: float) -> float:
    """A reference-time wall, stretched by this machine's calibrated slowdown (Wesker#27).

    The per-call wall is a liveness bound: a call that reaches it is `wall-undetermined`, no verdict.
    A fixed 5 s there was a different answer on every machine for the same function, so it follows the
    calibration Wesker's walls follow (`Wesker.monitoring.machine_slowdown`). Never a shrink, and the
    aggregate deadline above it is a real one that is never stretched."""
    from Wesker.monitoring import machine_slowdown

    return seconds * max(machine_slowdown()[0], 1.0)


def _deadline_passed(deadline: float | None) -> bool:
    """Whether the aggregate wall (#31) is gone: the check each witness search makes before every
    input. ``None`` = no aggregate wall, which never passes."""
    return deadline is not None and time.monotonic() >= deadline


def _deep_unwrapped(args: tuple | list) -> list:
    """Live candidate argument values, defensively deepcopied to prevent in-place mutation

    of input values from altering subsequent mutant evaluations or corrupting candidate inputs (#127).
    """
    unwrapped = [unwrap(a) for a in args]
    try:
        return copy.deepcopy(unwrapped)
    except Exception as exc:
        raise UncopyableInputError(f"Candidate inputs cannot be safely copied: {exc}") from exc


def _deep_args(args: tuple) -> tuple:
    """Defensively deepcopy candidate argument tuple for safe retention in Witness (#127)."""
    try:
        return copy.deepcopy(args)
    except Exception as exc:
        raise UncopyableInputError(f"Candidate inputs cannot be safely copied: {exc}") from exc


@dataclass(frozen=True)
class _ObservedOutcome:
    """Rendering payload retained from one admissible, bounded invocation (#108)."""

    args: tuple
    outcome: str
    value: Any = None
    receiver_state: dict[str, Any] | None = None


def speculative_refusal(code: str) -> str:
    """Whether an incomplete observation of a SPECULATIVE run is that input's own outcome, and which one
    (D#141, pure — pinned).

    Detective runs a function on inputs it invented or replayed under `block_fs_writes`, which refuses
    a file write (#105) and a process effect (D#141) before either happens. Each refusal means THIS
    input observed nothing of the function; the measurement itself is sound. Every other incomplete
    observation (an uncontained worker, a failed snapshot, monitoring that could not be owned)
    invalidates the whole measurement. Four sites act on the answer, and four inline comparisons of the
    code would drift apart:

      "write_refused"   a file write was prevented: the input's outcome is `_OUTCOME_WRITE_REFUSED`
      "effect_refused"  a process effect was refused: the outcome is `_OUTCOME_EFFECT_REFUSED`, never the
                        write marker, whose page reads "the function writes files"
      "abort"           anything else: the measurement stops, under its own name
    """
    if code == "filesystem_write_blocked":
        return "write_refused"
    if code == "process_effect_blocked":
        return "effect_refused"
    return "abort"


def _record_unavailable(exc: Exception, box: dict[str, Any], observation_errors: list[Exception]) -> None:
    """File one worker's unavailable observation for :func:`_outcome` (#105, D#141).

    ONLY a refused write or process effect is this input's own outcome (`speculative_refusal`): the hook
    stopped it before it happened, and the run is no observation of the function. An uncontained or
    refused worker, a failed snapshot, or monitoring that could not be owned is kept, and still
    invalidates the whole measurement.
    """
    refusal = speculative_refusal(str(getattr(exc, "code", "") or ""))
    if refusal == "write_refused":
        box["v"] = _OUTCOME_WRITE_REFUSED
    elif refusal == "effect_refused":
        box["v"] = _OUTCOME_EFFECT_REFUSED
        box["effects"] = tuple(exc.effects)  # type: ignore[attr-defined]  # EffectRefused alone carries the code
    else:
        observation_errors.append(exc)


def _outcome(
    fn: Callable[..., Any],
    args: tuple,
    timeout_s: float = _CLASSIFY_TIMEOUT_S,
    *,
    observe_state: bool = False,
    cap: int | None = None,
    step_count: list[int] | None = None,
    observations: list[_ObservedOutcome] | None = None,
    refused_effects: list[str] | None = None,
) -> str:
    """The repr of ``fn(*args)``, or a raised-marker — so a mutant that starts
    raising (or stops raising) counts as an observable difference, not a crash.

    ``observe_state`` (the #25 fallback) appends an address-free observation of the receiver's
    post-call instance state (``· state={…}``) when ``fn`` is receiver-bound — so a method whose
    mutation changes only ``self`` and returns the same value is still distinguishable. Off in the
    ordinary value search; the fallback pass in :func:`_search_witness` is the only caller that sets
    it, so a return-distinguishable method never pays the extra observation.

    ``timeout_s`` bounds this single call (default the per-call cap); the witness search passes the
    remaining aggregate wall so one classification cannot overrun the command deadline by a full cap.

    ``cap`` is the deterministic loop iteration budget (EP-B3 / EP-H1): when set, loop back-edges
    in ``fn``'s code object are monitored via ``sys.monitoring``. Exceeding it returns
    ``_OUTCOME_DIVERGED`` in ~1ms without waiting out the wall-clock timeout.
    ``step_count``, when supplied, receives the executed loop iteration count.

    ``refused_effects``, when supplied, receives the process effects this call attempted and Detective
    refused (D#141), whose outcome is `_OUTCOME_EFFECT_REFUSED`: what a page needs to name them.

    ``observations`` retains independent entry arguments, the observed value and optional receiver
    state from this SAME invocation, after the worker finishes admissibly. Copying and rendering
    stay inside the call's wall. Consumed iterators retain their bounded marker instead of a fresh
    iterator payload; no execution is repeated to reconstruct a witness.

    The marker carries the exception's MESSAGE as well as its type, because the type alone is
    not the behaviour. Given `if key not in slots: raise KeyError(f"unknown slot {key}")`, both
    deleting the guard (the bare `slots[key]` raises `KeyError` too) and blanking the message
    still raise `KeyError` — so a type-only marker made mutant and original compare EQUAL,
    `find_witness` skipped them, and they were filed candidate-equivalent. They are killable.
    The distinction was in the message, and this function had it and threw it away. No input
    could ever recover it, which is why supplying more inputs looped forever.

    Falls back to the type alone when the message is empty or carries a memory address: an
    unstable outcome is worse than a coarse one — it fabricates a witness `property_holds` then
    rejects, losing even the type-level kill that a coarse marker still earns.

    Arguments are unwrapped so a synthesized non-literal input (a ``SourceExpr``
    wrapping an AST node) runs as its live value, not as the carrier.

    The format is load-bearing: ``_raises_witness_property`` parses it back to build the killing
    test, so the two MUST agree on whether a message is pinned. Widening one alone would find a
    witness whose generated test cannot kill the mutant — re-listed as a survivor,
    re-classified killable off this same witness, rebuilt identically, forever.
    """
    box: dict[str, Any] = {}
    observation_errors: list[Exception] = []
    interrupts: list[BaseException] = []
    from Wesker.monitoring import MonitoringUnavailable

    from .capture import ObservationIncomplete
    from .synthesis.characterization import block_fs_writes

    def _run() -> None:
        try:
            with block_fs_writes():
                try:
                    if observations is not None:
                        box["args"] = _deep_args(args)
                    call_args = _deep_unwrapped(args)
                except UncopyableInputError:
                    box["v"] = _OUTCOME_UNCOPYABLE
                    return
            code = _extract_code(fn)
            with block_fs_writes():
                if code is not None and not is_budget_active():
                    with step_budget([code], cap=cap) as sc:
                        value = fn(*call_args)
                        obs = _observe(value)
                        if step_count is not None:
                            step_count.append(sc.iterations)
                else:
                    value = fn(*call_args)
                    obs = _observe(value)
                box["v"] = _with_receiver_state(fn, obs) if observe_state else obs
                if observations is not None:
                    receiver = getattr(fn, "last_receiver", None) if observe_state else None
                    try:
                        state = dict(vars(receiver)) if receiver is not None else None
                    except TypeError:  # a slots-only receiver has no dictionary state
                        state = None
                    # Iterator content already belongs to the bounded observation;
                    # a consumed iterator supplies no extra rendering evidence.
                    payload = None if obs.startswith(("<iter ", "<iter~trunc ")) else value
                    try:
                        box["value"], box["state"] = copy.deepcopy((payload, state))
                    except Exception as exc:
                        raise ObservationIncomplete(
                            "outcome_snapshot_failed",
                            f"observed value or state could not be retained ({type(exc).__name__})",
                        ) from exc
        except StepBudgetExceeded:
            box["v"] = _OUTCOME_DIVERGED
        except MonitoringUnavailable as exc:
            _record_unavailable(exc, box, observation_errors)
        except Exception as exc:  # noqa: BLE001
            box["v"] = _raised_marker(exc)
        except (KeyboardInterrupt, SystemExit) as exc:
            interrupts.append(exc)
        except BaseException:  # noqa: BLE001
            pass

    thread = JoinedWorker(target=_run, daemon=True)
    thread.start()
    timed_out, contained = _bounded_join(thread, timeout_s, unwind_s=_CLASSIFY_UNWIND_S)
    if not contained:
        raise ObservationIncomplete(
            "outcome_uncontained", "witness execution left a live worker", contained=False
        )
    if interrupts:
        raise interrupts[0]
    if thread.refusal:
        raise ObservationIncomplete("execution_refused", thread.refusal)
    if observation_errors:
        if isinstance(observation_errors[0], ObservationIncomplete):
            raise observation_errors[0]
        raise ObservationIncomplete("outcome_observation_failed", str(observation_errors[0])) from (
            observation_errors[0]
        )
    if timed_out:
        return _OUTCOME_WALL_UNDETERMINED
    outcome = box.get("v", _OUTCOME_WALL_UNDETERMINED)
    if refused_effects is not None and outcome == _OUTCOME_EFFECT_REFUSED:
        refused_effects.extend(box.get("effects", ()))
    if (
        observations is not None
        and "args" in box
        and outcome
        not in (
            _OUTCOME_UNCOPYABLE,
            _OUTCOME_DIVERGED,
            _OUTCOME_WALL_UNDETERMINED,
            _OUTCOME_WRITE_REFUSED,
            _OUTCOME_EFFECT_REFUSED,
        )
    ):
        observations.append(_ObservedOutcome(box["args"], outcome, box.get("value"), box.get("state")))
    return outcome


def _reached_lines(
    call: Callable[..., Any],
    candidate_inputs: list[tuple],
    filename: str | None,
    target_lines: frozenset[int],
    budget_s: float,
) -> frozenset[int]:
    """Target lines the ORIGINAL was observed executing over independent trial inputs.

    This is the Reachability part of RIP, an additive diagnostic rather than an
    equivalence verdict. A contained timeout keeps its partial positive observations;
    absent lines only add a caveat. An uncopyable input or uncontained worker refuses
    the observation explicitly instead of corrupting the pool or continuing in a
    process with unbounded trial work. Owned monitoring preserves foreign hooks.
    """
    if not target_lines or filename is None:
        return frozenset()
    from .capture import ObservationIncomplete, _run_for_effects
    from .synthesis.characterization import block_fs_writes

    code = _extract_code(call)
    if code is None:
        return frozenset()
    hit: set[int] = set()
    want = set(target_lines)
    deadline = time.monotonic() + budget_s

    def observed(frame_code, lineno, **kwargs):
        if frame_code.co_filename == filename and lineno in want:
            hit.add(lineno)
            want.discard(lineno)

    for args in candidate_inputs:
        if not want or time.monotonic() >= deadline:
            break
        if not _binds(call, args):
            continue
        try:
            call_args = _deep_unwrapped(args)
        except UncopyableInputError as exc:
            raise ObservationIncomplete("reach_uncopyable_input", str(exc)) from exc

        def trial(_args=call_args):
            with block_fs_writes():
                call(*_args)

        per_call = max(0.0, min(_CLASSIFY_TIMEOUT_S, deadline - time.monotonic()))
        try:
            run = _run_for_effects(
                trial,
                timeout_s=per_call,
                code=code,
                event=sys.monitoring.events.LINE,
                observer=observed,
                deadline=deadline,
            )
        except ObservationIncomplete as exc:
            # A prevented write (#105) or a refused process effect (D#141) makes THIS trial no observation
            # of reach; the diagnostic only ever adds a caveat, so the input is skipped. Every other
            # incomplete observation still refuses.
            if speculative_refusal(exc.code) == "abort":
                raise
            continue
        if not run.contained:
            raise ObservationIncomplete(
                "reach_uncontained",
                "reach worker did not stop",
                contained=False,
            )
    return frozenset(hit)


def _is_receiver_bound(fn: Any) -> bool:
    """Whether ``fn`` is a :class:`binding.ReceiverBound` — i.e. calling it builds a receiver whose
    post-call state the #25 fallback can observe. Duck-typed on ``last_receiver`` to avoid an import
    cycle (binding imports nothing from here, but the check is one attribute either way)."""
    return hasattr(fn, "last_receiver")


def state_witness_attrs(original_post: dict[str, str], mutant_post: dict[str, str]) -> tuple[str, ...]:
    """Receiver attributes on which the original's and the mutant's post-call state DIFFER (#25 —
    pure, pinned). Both receivers start from the SAME fresh factory, so a differing post value is a
    behaviour the mutation caused; asserting the original's value there kills the mutant. Sorted for a
    deterministic emitted test; an attribute present on only one side counts as differing — a mutation
    that stops setting (or newly sets) an attribute is a real, pinnable change."""
    return tuple(
        sorted(k for k in set(original_post) | set(mutant_post) if original_post.get(k) != mutant_post.get(k))
    )


def _renderable_repr(value: Any) -> str | None:
    """``repr(value)`` when it round-trips as a literal (so an emitted ``== <repr>`` is sound), else
    None — a state attribute that is an object / AST node cannot be pinned by an equality literal and
    stays a fixture residual, never a test green only on the run that captured it."""
    try:
        rendered = repr(value)
        return rendered if ast.literal_eval(rendered) == value else None
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        return None


def _state_witness_pins(
    original_state: dict[str, Any] | None, mutant_state: dict[str, Any] | None
) -> tuple[tuple[str, str], ...]:
    """The ``(attribute, literal-repr)`` pins a state witness asserts (#25 fallback): the receiver
    attributes where original and mutant post-call state differ AND the original's value round-trips
    as a literal. Empty when nothing differs renderably — an object-valued state change is a real
    distinction the SEARCH sees but no literal assertion can pin, so it stays a fixture residual."""
    if original_state is None or mutant_state is None:
        return ()
    original_obs = {k: _observe(v) for k, v in original_state.items()}
    mutant_obs = {k: _observe(v) for k, v in mutant_state.items()}
    pins: list[tuple[str, str]] = []
    for attr in state_witness_attrs(original_obs, mutant_obs):
        rendered = _renderable_repr(original_state.get(attr))
        if rendered is not None:
            pins.append((attr, rendered))
    return tuple(pins)


def find_witness(
    original: Callable[..., Any], mutant: Callable[..., Any], candidate_inputs: list[tuple]
) -> Witness | None:
    """The first input on which original and mutant differ by a VALUE-killable
    outcome, or None if none does.

    A witness must ground a test that pins the return VALUE (crash-as-spec): a
    value-difference (``assert f(x) == v``) or an original-raises difference
    (``pytest.raises`` pins the original's raising behaviour). A difference that
    exists ONLY because the mutant *newly raises* while the original returns is
    skipped: killing via the mutant's crash is a crash-kill, which the
    value-specification accounting does not credit — suggesting it would write a
    value-assertion the mutant never reaches and loop forever. If every
    difference is of that crash-only kind, the mutant is in the crash class (an observed
    difference whose value question stays open) and None is returned.

    None does not prove equivalence — it means no value-killable input was found.
    """
    return _search_witness(original, mutant, candidate_inputs)[0]


def _binds(fn: Callable[..., Any], args: tuple) -> bool:
    """Do ``args`` actually FIT ``fn``'s signature? Asked before calling, not after.

    The distinction this draws is between a call that FAILS and a call that never HAPPENED. A
    TypeError raised while binding arguments is not the function's behaviour — the body never ran
    — but it arrives at `_outcome` looking exactly like one the body raised, and its message names
    the function, so two differently-named functions "differ" on it. `inspect.signature().bind`
    answers the question directly instead of inferring it from the wreckage.

    Unknown signature (a builtin, a C callable) → True: let the call decide. This is a guard
    against a provable mis-call, not a gate that must understand every callable — refusing what we
    cannot read would drop real witnesses to protect against a case we have no evidence of.
    """
    import inspect

    # TWO calls, two meanings, and chaining them conflated the two. `signature()` raises TypeError
    # for "not a callable object"; `bind()` raises TypeError for "these args do not fit". One
    # `except TypeError` around both answers "unreadable" with False — the docstring's exact
    # opposite, and the direction that DROPS witnesses. Detective found it: converging this
    # function wrote `assert _binds(1, (1,)) is False`, pinning a non-callable as a mis-call.
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return True  # no readable signature — not a provable mis-call
    try:
        sig.bind(*args)
    except TypeError:
        return False
    return True


class _WitnessSearch(NamedTuple):
    """What one witness search established: `_search_witness`'s four facts, plus whether a refused
    write (#105) is among the reasons it was ``blocked``, and which process effects were (D#141)."""

    witness: Witness | None
    crash_witness: Witness | None
    blocked: bool
    diverged: bool
    write_refused: bool
    refused_effects: tuple[str, ...] = ()
    #: WHY the search left the mutant unclassified (`dominant_blocked_cause` over every input's
    #: `blocked_cause`, and the fallback's), "" when it did not (Detective#80).
    blocked_cause: str = ""


def dominant_blocked_cause(causes: list[str]) -> str:
    """The one cause a search that was blocked on several inputs reports (Detective#80, pure — pinned).

    Causes are ranked by `BLOCKED_CAUSES` order: the ones with a remedy of the person's (a write or an
    effect to stub, an input to change, a wall to give room) before the ones that rest on the search
    itself, and a spent aggregate deadline last, since any other cause explains the same mutant better.
    "" when there is none. A cause this version does not name ranks after every named one, and is still
    reported: absence of a name is not the absence of a cause.
    """
    if not causes:
        return ""
    return min(
        causes,
        key=lambda cause: BLOCKED_CAUSES.index(cause) if cause in BLOCKED_CAUSES else len(BLOCKED_CAUSES),
    )


def _search_witness(
    original: Callable[..., Any],
    mutant: Callable[..., Any],
    candidate_inputs: list[tuple],
    *,
    deadline: float | None = None,
) -> tuple[Witness | None, Witness | None, bool, bool]:
    """``(witness, crash_witness, blocked, diverged)``: the four facts of `_search_witness_detail`."""
    search = _search_witness_detail(original, mutant, candidate_inputs, deadline=deadline)
    return search.witness, search.crash_witness, search.blocked, search.diverged


# What a pair carries where a side produced no observation (a timeout, a divergence, a refused write).
# Never read: only a `witness` or `crash-only` pair renders a Witness, and those carry real observations.
_NO_OBSERVATION = _ObservedOutcome((), "", None, None)


class _PairObservation(NamedTuple):
    """One input's paired observation: `_pair_disposition`'s code over the original's and the mutant's
    outcomes, the observations that established it, whether a refused write was one of them, and the
    process effects either side attempted and Detective refused (D#141)."""

    disposition: str
    original: _ObservedOutcome
    mutant: _ObservedOutcome
    write_refused: bool
    refused_effects: tuple[str, ...] = ()
    #: Why a `blocked` pair is blocked (`blocked_cause`); "" for every other disposition.
    cause: str = ""


def _observe_pair(
    original: Callable[..., Any], mutant: Callable[..., Any], args: tuple, deadline: float | None
) -> _PairObservation:
    """Run the original, then the mutant, on ``args`` and dispose of the pair (`_search_witness_detail`'s
    one step, split out so the search stays one loop over dispositions).

    Each run is bounded by the REMAINING aggregate wall, recomputed per call, so a single non-terminating
    `_outcome` cannot overrun the command deadline by a full 5s cap (#31). We count the original's
    iterations and bound the mutant by Wesker's calibrated factor-and-floor step budget, one derivation
    (#80): restating 10/100 here filed a terminating `//` -> `/` halving loop, 1,075 iterations from an
    original's 1, step-budget-divergent, the very case the calibration names (Wesker
    docs/STEP_BUDGET_CALIBRATION_2026-10-25.md). A distinction whose observation payload did not survive
    is `blocked`: no witness renders from evidence that is not there."""
    orig_steps: list[int] = []
    original_observations: list[_ObservedOutcome] = []
    mutant_observations: list[_ObservedOutcome] = []
    effects: list[str] = []
    # The ORIGINAL runs under Wesker's probe cap (#80), the budget it gives an original on an input no
    # test fixed a count for. One that runs past it is NOT refused: the count cannot decide that input,
    # so the comparison is UNARMED, as the engine leaves an observation whose original did not finish
    # inside the cap (`mutant_step_cap`): the original runs again under the calibrated wall alone and
    # the mutant runs uncapped by count (there is no original count to scale from). Only the wall can
    # then cut it, and `wall-undetermined` names that.
    original_outcome = _outcome(
        original,
        args,
        _outcome_budget_s(deadline),
        cap=STEP_PROBE_CAP,
        step_count=orig_steps,
        observations=original_observations,
        refused_effects=effects,
    )
    if original_outcome == _OUTCOME_DIVERGED:
        orig_steps.clear()
        original_observations.clear()
        effects.clear()
        original_outcome = _outcome(
            original,
            args,
            _outcome_budget_s(deadline),
            cap=None,
            observations=original_observations,
            refused_effects=effects,
        )
    orig_it = orig_steps[0] if orig_steps else None
    mut_cap = (
        step_cap(orig_it, factor=STEP_BUDGET_FACTOR, floor=STEP_BUDGET_FLOOR) if orig_it is not None else None
    )
    mutant_outcome = _outcome(
        mutant,
        args,
        _outcome_budget_s(deadline),
        cap=mut_cap,
        observations=mutant_observations,
        refused_effects=effects,
    )
    refused = _OUTCOME_WRITE_REFUSED in (original_outcome, mutant_outcome)
    refused_effects = tuple(dict.fromkeys(effects))
    disposition = _pair_disposition(original_outcome, mutant_outcome)
    if disposition == "blocked":
        cause = blocked_cause(original_outcome, mutant_outcome, True)
        return _PairObservation("blocked", _NO_OBSERVATION, _NO_OBSERVATION, refused, refused_effects, cause)
    if disposition in ("witness", "crash-only") and not (original_observations and mutant_observations):
        # A distinction whose observation payload did not survive: no witness renders from evidence that
        # is not there.
        cause = blocked_cause(original_outcome, mutant_outcome, False)
        return _PairObservation("blocked", _NO_OBSERVATION, _NO_OBSERVATION, refused, refused_effects, cause)
    return _PairObservation(
        disposition,
        original_observations[0] if original_observations else _NO_OBSERVATION,
        mutant_observations[0] if mutant_observations else _NO_OBSERVATION,
        refused,
        refused_effects,
    )


def _pair_witness(pair: _PairObservation) -> Witness:
    """The Witness a distinguishing pair renders. Its payloads belong to the calls that established the
    distinction, never to an unbounded re-execution of either arm. A ``crash-only`` pair carries no
    mutant value: only the mutant raised."""
    original, mutant = pair.original, pair.mutant
    if pair.disposition == "crash-only":
        return Witness(original.args, original.outcome, mutant.outcome, original.value)
    return Witness(original.args, original.outcome, mutant.outcome, original.value, mutant.value)


def _search_witness_detail(
    original: Callable[..., Any],
    mutant: Callable[..., Any],
    candidate_inputs: list[tuple],
    *,
    deadline: float | None = None,
) -> _WitnessSearch:
    """``(witness, crash_witness, blocked, diverged)`` — the search `find_witness` runs, plus the
    three facts it used to throw away: a crash-only distinguishing input, whether classification
    TIMED OUT (#42), and whether loop execution deterministically diverged from the step budget (#80/#126).

    ``crash_witness`` is set when NO value-witness exists but some input DID distinguish the mutant
    by newly raising. That is a real and reportable distinction: such a mutant is not "equivalent —
    no input distinguishes it" (an input does): it is in the crash class, its value question open.
    The search used to reduce this to a bool, so the caller knew the class but not the input — and a
    renderer, unable to check whether any existing test actually reaches it, printed "your suite
    already detects them" for mutants no test touched. Carrying the input lets converge WRITE the
    reaching test (a golden capture of the original's value there) instead of asserting one exists.
    Returned as data, not text, because the CLI and the MCP word it differently.
    """
    crash_witness: Witness | None = None
    blocked = False
    diverged = False
    write_refused = False
    refused_effects: dict[str, None] = {}
    causes: list[str] = []
    for args in candidate_inputs:
        # The aggregate wall (issue #31) is checked PER INPUT, not just per mutant: a
        # non-terminating mutant pays #42's 5s classifier timeout on EVERY candidate, so a
        # pool of ten inputs is 50s on one mutant alone. When the wall is gone, stop searching
        # and report ``blocked`` — honest uncertainty (the same signal a per-input timeout
        # gives), never a false "no input distinguishes it". ``deadline`` is absolute monotonic.
        if _deadline_passed(deadline):
            blocked = True
            causes.append(BLOCKED_DEADLINE)
            break
        if not _binds(original, args):
            # These args do not FIT the callable, so nothing below measures the function — it
            # measures Python's call protocol, and it fabricates a witness while doing it.
            #
            # An unbound method is the live case. `_load_original` returns `Class.method`, which
            # needs `self`; synthesis correctly strips `self` from the PARAMETERS, so the args are
            # one short and every call dies in argument binding. Both sides raise TypeError, so
            # the crash-only guard below cannot fire (it needs the ORIGINAL not to raise) — and
            # the two messages differ anyway, because `_outcome` carries the message and a missing
            # -argument message NAMES THE FUNCTION: "CachedFileInfo.is_valid_for() missing 1
            # required positional argument: 'file_path'" vs the mutant's own qualname. A witness
            # for a difference in the function's NAME. Measured on TailChasingFixer: converge
            # wrote `CachedFileInfo.is_valid_for("")` asserting that exact TypeError — a test that
            # pins Python's arity checking, passes `property_holds` (it IS stable), and counts as
            # a kill, taking 14/21 to 16/21 on behaviour it never touched.
            #
            # Skipping is the honest outcome, not a loss: with no input that fits, the mutant is
            # correctly left a survivor and surfaces as an `--input` residual — the I_solve ask,
            # where a human supplies the instance synthesis cannot build.
            continue
        pair = _observe_pair(original, mutant, args, deadline)
        # A refused write or process effect is `blocked`; each is recorded so the verdict can name the
        # one repair no longer search supplies (#105, D#141).
        write_refused = write_refused or pair.write_refused
        refused_effects.update(dict.fromkeys(pair.refused_effects))
        if pair.disposition not in ("witness", "crash-only"):
            # `step-budget-divergent` is recorded; `blocked` is #42's honest uncertainty (a timeout, an
            # uncopyable input, a refused write, a missing payload): unclassified, never
            # candidate-equivalent, and a value-witness on a LATER input still outranks it; `same`
            # records nothing.
            diverged = diverged or pair.disposition == "step-budget-divergent"
            blocked = blocked or pair.disposition == "blocked"
            if pair.disposition == "blocked":
                causes.append(pair.cause)
            continue
        if pair.disposition == "crash-only":
            # Crash-only kill — not a value-witness (see crash-as-spec), but not nothing
            # either: the input IS the fact that decides what a caller can do next (write a
            # golden capture at it, so a suite that never exercised the weakened guard at
            # least crash-detects the mutant). Keep the FIRST such input; a value-witness
            # found later still outranks it.
            crash_witness = crash_witness or _pair_witness(pair)
            continue
        return _WitnessSearch(
            _pair_witness(pair),
            None,
            blocked,
            diverged,
            write_refused,
            tuple(refused_effects),
            dominant_blocked_cause(causes),
        )
    # FALLBACK — receiver STATE (#25, "fallback only"): the value search found no witness, so retry
    # observing the receiver's post-call state. Extracted whole so this function's job (the value
    # search) stays one loop; see :func:`_state_fallback_witness`.
    state_witness, state_blocked = _state_fallback_witness(
        original, mutant, candidate_inputs, deadline=deadline
    )
    if state_blocked:
        # The fallback is blocked by the spent aggregate wall, or by a distinction whose observation
        # did not survive: the same two causes the value search names.
        causes.append(BLOCKED_DEADLINE if _deadline_passed(deadline) else BLOCKED_PAYLOAD)
    return _WitnessSearch(
        state_witness,
        crash_witness,
        (blocked or state_blocked) and not diverged,
        diverged,
        write_refused,
        tuple(refused_effects),
        dominant_blocked_cause(causes),
    )


def _state_fallback_witness(
    original: Callable[..., Any],
    mutant: Callable[..., Any],
    candidate_inputs: list[tuple],
    *,
    deadline: float | None,
) -> tuple[Witness | None, bool]:
    """The receiver-STATE witness search (#25, "fallback only" per the founder) — the second pass
    :func:`_search_witness` runs ONLY when the value search found nothing and the target is
    receiver-bound. A method whose mutation changes only ``self`` returns the same value either way,
    so no return observation can distinguish it (a visitor that appends to ``self.reasons`` returns
    None under original and mutant alike); this observes post-call state instead.

    Returns ``(witness, blocked)``. ``witness`` is a state Witness when an input distinguishes the
    receivers on a literal-renderable attribute, else None — a state change no literal can assert (an
    object-valued attribute) yields no pins and stays a fixture residual, never a false
    candidate-equivalent. ``blocked`` is True when the aggregate wall (#31) cut the search short."""
    if not (_is_receiver_bound(original) and _is_receiver_bound(mutant)):
        return None, False
    for args in candidate_inputs:
        if _deadline_passed(deadline):
            return None, True
        if not _binds(original, args):
            continue
        original_observations: list[_ObservedOutcome] = []
        mutant_observations: list[_ObservedOutcome] = []
        original_outcome = _outcome(
            original,
            args,
            _outcome_budget_s(deadline),
            observe_state=True,
            observations=original_observations,
        )
        mutant_outcome = _outcome(
            mutant, args, _outcome_budget_s(deadline), observe_state=True, observations=mutant_observations
        )
        if _pair_disposition(original_outcome, mutant_outcome) != "witness":
            continue
        if not original_observations or not mutant_observations:
            return None, True
        state_pins = _state_witness_pins(
            original_observations[0].receiver_state, mutant_observations[0].receiver_state
        )
        if state_pins:
            return Witness(
                original_observations[0].args,
                original_observations[0].outcome,
                mutant_observations[0].outcome,
                state_pins=state_pins,
            ), False
    return None, False


@dataclass(frozen=True)
class MutantVerdict:
    """The classification of one surviving mutant."""

    mutant_id: str
    category: str
    diff_summary: str
    killable: bool  # True iff a distinguishing input was found
    witness: Witness | None  # the distinguishing input, present iff killable
    searched: int  # how many candidate inputs were tried (context for 'equivalent')
    # No VALUE-witness, but an execution DID distinguish it by raising (D#110): the search's own input
    # (`crash_witness`) or a current test that fails by crash under it (`suite_detected`). Never true when
    # `killable`. Defaulted so the field is additive for anyone constructing a verdict directly.
    crash_only: bool = False
    # The crash-distinguishing input itself (original returns, mutant raises), present iff the SEARCH
    # found one. It is what converge writes a golden capture AT, so a suite that never
    # exercised the weakened guard at least crash-detects the mutant afterwards. A `crash_only` verdict a
    # test detects and the search cannot crash carries none.
    crash_witness: Witness | None = None
    # Does some CURRENT test already fail under this mutant (a crash/timeout kill in the
    # profile)? Decides the honest sentence: "your suite already detects this by crash" is
    # true exactly when this is True, and was previously claimed for the whole bucket.
    suite_detected: bool = False
    # The witness search TIMED OUT on this mutant before it could be classified (#42). Distinct from
    # candidate-equivalent (no input distinguishes it): honest uncertainty, routed to the report's
    # ``unclassified`` bucket rather than counted as an equivalence claim. Never true when killable.
    blocked: bool = False
    # Was the mutant's mutated line EXECUTED by any tried input (RIP-R; Def. 1.4)? A candidate-equivalent
    # whose mutation never ran is NOT an equivalence — a reaching input exists the search did not build,
    # so it must not be flagged. Defaulted True (the flag-safe identity): a verdict built without the
    # reachability pass reads as reached, so the signal only ever ADDS a caveat, never removes one.
    # Meaningful only for a candidate-equivalent — a killable/crash-only survivor carries its own input.
    reached: bool = True
    # Mutant loop execution deterministically diverged from the step budget (#80/#126).
    # Never true when killable. Distinct from blocked (wall timeout): this records an established
    # exceedance of the declared step bound, not a proof of infinite execution.
    diverged: bool = False
    # The search could not run on this mutant because the function WRITES FILES (#105): every input it
    # tried made a speculative run write, which `block_fs_writes` prevented, so the run observed nothing.
    # Set with ``blocked`` (the verdict stays unclassified), never alone, and never when killable. It
    # is what lets a page name the repair a longer search cannot supply: a test that writes under
    # tmp_path.
    write_refused: bool = False
    # The process effects whose refusal kept the search from this mutant (D#141), set exactly as
    # ``write_refused`` is: with ``blocked``, never when killable. A spawn, a signal or a limit is no
    # write, so it is named by its own event, and its repair is a test that stubs the call.
    refused_effects: tuple[str, ...] = ()
    # The current test that detects this mutant by crash (D#110, D#113): the first, in sorted order, of
    # the profile's kill matrix for it. "" when no test does, or when the caller had no matrix. Set by
    # `engine.classify_survivors` beside `suite_detected`; it names WHICH test, the fact `suite_detected`
    # only asserts.
    detecting_test: str = ""
    # The `distinguishing_fact` code that contradicts a recorded `equivalent` flag on this mutant (D#110),
    # "" when none does. A flag is a judgement and an execution that tells the mutant from the original is
    # proof, so the flag stays on disk but the mutant no longer reads as flagged-equivalent: it takes the
    # state its observation gives it, and the page says the flag is contradicted, and by what.
    flag_contradicted_by: str = ""
    # The `history_standing` code of a Form B mutant whose kill is a SEQUENCE of calls (D#140 item 1), ""
    # for every other mutant. A stale mutant answers each call with the previous call's result, so no
    # single input distinguishes it: it is neither killable by a witness nor a candidate-equivalent.
    history: str = ""
    # The killable witness's input is one a current test already calls (D#140 item 6): asking the reader to
    # supply it as `--input` is asking for what the suite has, and the run that follows returns the same
    # residual. The ask is a test to write, not an input to supply. Meaningful only when ``killable``.
    witness_in_suite: bool = False
    # The mutant's source IS the original's (D#142 item 2): `mutant_identity` read "identical" from the two
    # syntax trees. It is equivalent BY IDENTITY, so no proof is owed and `flag` is never offered; it is
    # never searched, never killable, and counts under its own named state.
    identical: bool = False
    # ``(first, second)``: two calls of the ORIGINAL that return different values, the evidence behind
    # ``second_call_pair``. One test making both calls and asserting both results kills the stale
    # mutant, whose second answer is the first call's value. None for every other state.
    history_pair: tuple[Witness, Witness] | None = None
    # WHY the search left this mutant unclassified (Detective#80): one of `BLOCKED_CAUSES`, set exactly
    # when ``blocked`` is. The remedies differ (a wall that fired is the machine's, an input that cannot
    # be copied wants another input, a refused write wants a test that stubs it), so the cause is the
    # fact a page must name; ``blocked`` alone said only "could not run".
    blocked_cause: str = ""
    # The Wesker behavioral dimension this mutant pins (e.g. ``OUTPUT:return_none:<n>``,
    # ``VALUE:int``), from the kill/survivor record. Surfaced per survivor so a consumer reads
    # the operator sign (the μ⁻ fence kind) off the typed record instead of re-parsing
    # ``diff_summary``. Appended LAST and additive-defaulted: positional construction is
    # unaffected and a verdict built without it reads as "".
    dimension: str = ""
    # The sign the Wesker record carries (Slice 1 / Task W), passed through and derived nowhere here.
    # ``polarity`` is "positive" for a μ⁺ mutant and "negative" for a μ⁻ one; ``operator`` is the
    # μ⁻ catalog key ("" for μ⁺); ``mode`` is the raw μ⁻ sub-mode ("" for μ⁺). Appended LAST and
    # additive-defaulted: a verdict built without them reads as "", which is no sign carried,
    # never a guessed value.
    polarity: str = ""
    operator: str = ""
    mode: str = ""

    @property
    def label(self) -> str:
        """One-word disposition for reports."""
        if self.killable:
            return "killable"
        if self.identical:
            return "identical-to-original"
        if self.history in _HISTORY_DEPENDENT:
            return "history-dependent"
        if self.diverged:
            return "step-budget-divergent"
        if self.blocked:
            return self.blocked_cause or "unclassified"
        # Not "equivalent-candidate": an execution DOES distinguish this one, by crash. Saying none
        # does is simply false, and it is what sent callers hunting for an input that
        # cannot exist. The founder's term for the class is "crash class" (B-classes): an observed
        # difference whose value question stays open, never named "equivalent".
        return "crash class" if self.crash_only else "equivalent-candidate"


# Types `--input` can actually carry. Deliberately mirrors `_INPUT_SAFE_NODES`/`INPUT_MODULES`
# above rather than restating a guess: an input is expressible iff the parser would accept the
# source you'd have to type for it.
_LITERAL_TYPES: tuple[type, ...] = (bool, int, float, complex, str, bytes, type(None))


def is_expressible(value: Any) -> bool:
    """Could a user TYPE this value into `--input`?

    Answered against the real value, not inferred from the signature, because the signature
    is frequently unannotated — the case this matters most for. A container is expressible
    only if everything inside it is, so `[{'id': 'a', 'amount': 1.0}]` passes and
    `[Account(...)]` does not.

    A `SourceExpr` is NOT expressible even though it renders as source: it is how synthesis
    builds a domain object (a dataclass constructor), and that constructor names a class the
    `--input` allowlist refuses. Answering True there is the failure this exists to prevent —
    a next action that looks typed-out and correct and is rejected the moment it is run.
    """
    if isinstance(value, SourceExpr):
        return False
    if isinstance(value, ast.AST):  # the reason the expression path exists at all
        return True
    if type(value) is complex and not math.isfinite(value.imag):
        # #78: a non-finite IMAGINARY part has no input spelling (`repr` writes `infj`, a name the
        # language does not reserve), so `literal_source` renders it `complex(...)`, which `--input`
        # refuses. Every other float — `nan` and `inf` included — now has one.
        return False
    if isinstance(value, _LITERAL_TYPES):
        return True
    if isinstance(value, (list, tuple, set, frozenset)):
        return all(is_expressible(v) for v in value)
    if isinstance(value, dict):
        return all(is_expressible(k) and is_expressible(v) for k, v in value.items())
    return False


def form_b_mode(mode: str) -> str:
    """The μ⁻ Form B mode a mutant carries, or ``""`` (D#140 item 1, pure — pinned).

    A Form B mutant is the target's own definition wrapped at runtime, so its diff is a decorator's
    source and says nothing a renderer should parse. Wesker mints the mode on the mutant's record
    (``mode``, with ``operator`` and ``polarity``, Slice 1 / Task W), so this reads the field and
    parses nothing: a mode in the Form B set (``_FORM_B_MODES``: the call modes and the yield modes
    Wesker generates as Form B wrappers) is the Form B mode, and any other mode, including the empty
    mode of a μ⁺ mutant, reads ``""``.
    """
    return mode if mode in _FORM_B_MODES else ""


#: The Form B modes Wesker generates (its own constants, so a mode it adds is recognised here).
_FORM_B_MODES = frozenset(_WESKER_CALL_MODES) | frozenset(_WESKER_YIELD_MODES)

#: The `history_standing` codes whose kill is a sequence of calls: the class a stale mutant has of its own.
_HISTORY_DEPENDENT = ("second_call_pair", "needs_second_call")


def history_standing(mode: str, takes_arguments: bool, constant_return: bool, pair_found: bool) -> str:
    """What a surviving Form B mutant's history dependence leaves open (D#140 item 1, pure — pinned).

    A ``return_stale`` mutant answers each call with the previous call's result within one test (Wesker
    #49: the memory ends with the test). A test detects it only by calling the function twice and seeing
    two results, so a witness search that runs the mutant once per input finds no distinguishing input,
    and a "witness" it does find on a later input is the stale value of an earlier call, which a
    one-call test never reproduces. Four states, each with its own remedy:

      ""                  not a history-dependent mutant (another mode, or Form A): nothing here
      "single_valued"     the function provably returns one value (it takes no argument, or every
                          return is the same constant): the previous call's result IS this call's,
                          so the mutant is equivalent and `flag` is honest
      "second_call_pair"  two inputs with different results were run on the original: ONE test making
                          both calls kills the mutant by assertion, and converge writes it
      "needs_second_call" no such pair is known: the remedy is a second call whose result differs
                          (two inputs with different outputs, called in one test), and `flag` is not
                          offered, because the function is not known to return one value
    """
    if mode != "return_stale":
        return ""
    if not takes_arguments or constant_return:
        return "single_valued"
    return "second_call_pair" if pair_found else "needs_second_call"


def returns_one_constant(node: ast.AST) -> bool:
    """Whether a function provably returns ONE value on every call (D#140 item 1): it is no generator and
    every way out of it is the same literal (a bare ``return``, falling off the end, and ``return None``
    are one value). A conservative syntactic proof: any non-literal return, any ``yield``, or two
    different literals reads False, and False only withholds the `flag` offer."""
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    values: list[Any] = []
    stack: list[ast.AST] = list(node.body)
    while stack:
        cur = stack.pop()
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue  # a nested definition's returns are its own
        if isinstance(cur, (ast.Yield, ast.YieldFrom)):
            return False
        if isinstance(cur, ast.Return):
            if cur.value is None:
                values.append(("c", None))
            elif isinstance(cur.value, ast.Constant):
                values.append(("c", type(cur.value.value), cur.value.value))
            else:
                return False
        stack.extend(ast.iter_child_nodes(cur))
    if not node.body or not isinstance(node.body[-1], (ast.Return, ast.Raise)):
        values.append(("c", None))  # falling off the end returns None
    normalised = {("c", type(None), None) if v == ("c", None) else v for v in values}
    return len(normalised) == 1


def entry_statement_line(node: ast.AST) -> int | None:
    """The line of the first statement a call to ``node`` executes (D#140 item 1): its body's first
    statement, past a leading docstring when there is more than one. None for a node without a body."""
    body = getattr(node, "body", None)
    if not isinstance(body, list) or not body:
        return None
    first = body[0]
    if (
        len(body) > 1
        and isinstance(first, ast.Expr)
        and isinstance(first.value, ast.Constant)
        and isinstance(first.value.value, str)
    ):
        first = body[1]
    return getattr(first, "lineno", None)


def mutant_identity(original_dump: str, mutated_dump: str) -> str:
    """Whether a mutant's syntax tree is its original's (D#142 item 2, pure — pinned): ``identical`` when
    both dumps exist and are equal, ``differs`` when both exist and are not, ``unknown`` when either is
    missing. Absence is not a value: a tree that could not be dumped says nothing, and an empty diff
    summary alone (Wesker also leaves it empty when a node cannot be unparsed) is not identity."""
    if not original_dump or not mutated_dump:
        return "unknown"
    return "identical" if original_dump == mutated_dump else "differs"


def returned_value_outcome(outcome: str) -> bool:
    """Whether ``_outcome``'s string is a VALUE the function returned, one a test can assert (D#140 item 1,
    pure — pinned). A raise, a timeout, a divergence, a refused effect, a truncated iterator and an
    address-bearing repr are observations of something else, and none can be the previous call's result
    a stale mutant repeats."""
    if not isinstance(outcome, str) or not outcome:
        return False
    if outcome.startswith("<raised") or "raised@" in outcome or outcome.startswith("<iter~trunc"):
        return False
    if outcome in (
        _OUTCOME_TIMEOUT,
        _OUTCOME_WALL_UNDETERMINED,
        _OUTCOME_DIVERGED,
        _OUTCOME_UNCOPYABLE,
        _OUTCOME_WRITE_REFUSED,
        _OUTCOME_EFFECT_REFUSED,
    ):
        return False
    return _VOLATILE_IN_MESSAGE.search(outcome) is None


def search_history_pair(
    original: Callable[..., Any],
    candidate_inputs: list[tuple],
    *,
    deadline: float | None = None,
    limit: int = 40,
) -> tuple[Witness, Witness] | None:
    """Two calls of ``original`` whose returned values differ (D#140 item 1): the first input that returns
    a value, and the next that returns a different one. None when no two of the first ``limit`` inputs
    do (they raised, repeated one value, or the wall ran out). Each run is bounded as the witness search
    bounds its own, and each pair member carries the arguments, outcome and value of the ONE invocation
    that produced it, so a test written from it asserts what was observed."""
    first: _ObservedOutcome | None = None
    for args in candidate_inputs[:limit]:
        if _deadline_passed(deadline):
            return None
        observations: list[_ObservedOutcome] = []
        outcome = _outcome(original, args, _outcome_budget_s(deadline), cap=None, observations=observations)
        if not returned_value_outcome(outcome) or not observations:
            continue
        seen = observations[0]
        if first is None:
            first = seen
            continue
        if seen.outcome != first.outcome:
            return (
                Witness(first.args, first.outcome, first.outcome, first.value, first.value),
                Witness(seen.args, seen.outcome, first.outcome, seen.value, first.value),
            )
    return None


def crash_only_status(verdicts) -> tuple[int, int]:
    """``(detected, undetected)`` for a set of crash-only verdicts: how many some CURRENT test
    already fails under, vs. how many NO test reaches at all.

    The one split every renderer must make before saying "your suite already detects this".
    The claim is per mutant — `suite_detected` comes from the profile's own kill records — and
    single-sourced here so the CLI and the MCP surface cannot drift back to asserting it for
    the whole bucket (which was false exactly for the undetected ones)."""
    detected = sum(1 for v in verdicts if v.suite_detected)
    return detected, len(verdicts) - detected


@dataclass(frozen=True)
class SurvivorReport:
    """Per-function classification of every surviving mutant — three grounded
    dispositions plus an optional function-level reason.

    * ``killable``     — a witness exists; the witness *is* a suggested killing test.
    * ``equivalent``   — no distinguishing input found; retained and documented.
    * ``unclassified`` — the mutant could not be built or the search could not run;
      honest uncertainty, named per mutant, never silently dropped.
    """

    verdicts: tuple[MutantVerdict, ...]
    unclassified: tuple[str, ...]  # survivor descriptions with no verdict
    note: str | None = None  # function-level reason when the search could not run at all
    # The members of ``unclassified`` whose search could not run because the function WRITES FILES
    # (#105) or makes a process effect (D#141): every input made a speculative run do one, which was
    # refused, so nothing was observed. Named apart because their repair is not a longer search: a test
    # the person writes. The record below names which (``cause``).
    write_refused: tuple[str, ...] = ()
    # ``(mutant_id, mutant, change, killed_by, cause)`` for each of ``write_refused``, in the same order
    # (#105). The one-line change is what a person needs to write the test that pins it; ``killed_by``
    # (the suite's own kill reason, "" for none) says whether the suite already detects it, and
    # ``mutant`` (the description, the kill matrix's key) finds the test that does. ``cause`` is what
    # the speculative run was refused: "write", the process effects' audit events (D#141), or both.
    write_refused_records: tuple[tuple[str, str, str, str, str], ...] = ()
    # ``(mutant_id, cause)`` for each member of ``unclassified`` whose search says WHY it could not run
    # (Detective#80): one of `BLOCKED_CAUSES`. A member without a row here is unclassified for a reason
    # the search does not name (an unbuildable mutant), which a page must not dress as one of them.
    blocked_causes: tuple[tuple[str, str], ...] = ()
    # The μ⁻ sign of each member of ``unclassified``, in the same order (Slice 1, the unclassified sign
    # carrier): ``{mutant_id, polarity, operator, mode}`` read off that survivor's record, "" where the record
    # carried no sign (unknown, never guessed). Gathered like ``blocked_causes``, so a consumer reads an
    # unclassified survivor's sign from the report and never decodes its prose. A report built by an early
    # return, before any classify pass ran, carries ``()``.
    unclassified_signs: tuple[dict, ...] = ()
    # The tests the capture harvest's loop budget could not bound (Detective#80): each loops past the probe
    # cap inside the target, so it ran again under the wall alone and the harvest was taken from that run.
    # A fact about the measurement, not a cut.
    unarmed_harvest: tuple[str, ...] = ()
    manual_equivalent: tuple[str, ...] = ()  # mutations manually flagged equivalent (the oracle)
    # Mutations manually flagged a FENCE — an authored MUST-NOT (Def. 12.1 `invalid`: this survival
    # is a bug). A fence with no distinguishing witness is an UNENFORCED negative degree of freedom,
    # a GAP like `killable`/`unclassified` — never suppressed as `manual_equivalent`, never folded
    # into the modulo-equivalent count (Q8, the two-sign contract; verdict split by contract_disposition).
    authored_fence: tuple[str, ...] = ()
    # Can a HUMAN type the input that exercises this function, as `--input`?
    #
    # This is the difference between a next action that works and one that cannot. `--input`
    # parses an allowlisted expression — literals plus `ast.*` — which is what makes "no
    # arbitrary code execution" checkable rather than hoped-for. So for a function taking a
    # domain object there is no string the user can pass, and telling them to `supply --input
    # "(<account>, ...)"` sends them to a command that rejects `Account(...)` by design. They
    # then reasonably conclude the tool is broken. The real move is the other one the engine
    # already supports: write ONE test that calls the function with a real object, and the
    # arguments are captured from it.
    #
    # False means exactly that: something in the exercising input has no literal form. None
    # means nothing exercised the function at all (see ``note``).
    inputs_expressible: bool | None = None
    # How many shape-hazardous tests were held out of the CAPTURE harvest (shaped-defer), so a
    # residual is never silently attributed to the code when a deferred slow test might have supplied
    # the distinguishing input. Disclosed by converge; restored by --include-shaped.
    deferred_shaped: int = 0
    # How many collected tests the capture harvest did NOT consult because nothing ties them to this
    # function — no static path, or only a file-sibling's name (the applicability bound the widen
    # obeys too, `engine.widen_admission`). Only a test that reaches the function can capture its
    # inputs, so these were zero-yield by construction; disclosed so the boundary of the search is
    # stated, never implied complete.
    not_consulted: int = 0
    # The search could not run because the target MODULE would not import (a missing dependency, a
    # broken sibling, a syntax error in the import chain) — distinct from "ran but the input has no
    # literal form" (`inputs_expressible is False`) and from "ran and a real gap remains". A load
    # failure is NOT fixed by `regime --migrate` (a migrate writes a pythonpath for pytest, not for
    # the loader) nor by any `--input`; the one useful move is to name WHY the import failed (see
    # `note`) so the reader runs under an interpreter that has the deps. Kept structured so the
    # next-action decision routes on the fact, never by matching the note's prose.
    load_failed: bool = False
    # The exact measurement being classified must admit a certificate; a report alone
    # is not evidence that profiling succeeded (audit B/E).
    measurement_valid: bool = True
    # Whether the boundary-probe pass ran over the residual (#71) — `engine.boundary_probe_gate`'s code
    # ("run" / "skip_no_residual" / "skip_effects" / "skip_inexpressible" / "skip_wall"), "" from a path
    # that never reached the gate. A candidate-equivalent that survived "run" was tried at every edge of
    # a fully-expressible signature; one that did not was never probed, and the DONE block must say
    # which before it offers `flag` — "no input FOUND" is a fact about a search, not a frontier.
    boundary_probe: str = ""
    # How many probe inputs that pass tried (the residual's own pool, beyond `searched`'s first pass).
    boundary_probes: int = 0
    # The capture harvest's routing failure (#91): the error, or "" when routing ran (or the harvest
    # never did). Non-empty means the harvest ran NO test — routing is the applicability bound, and an
    # unknown bound authorises nothing — so a survivor no synthesized input discriminated was never
    # offered a real one. Like `load_failed`, it is classification's fact, not the profile's: the caller
    # supplies it to `normalize_validity(routing_failed=...)`, which cuts the run `routing_failed`, so a
    # starved search can never stand as an equivalence claim about the code.
    routing_error: str = ""

    # Whether the function takes any argument, a method's receiver included (D#140): False means its one
    # call is every input there is, so no page may ask for an --input; None, not established.
    takes_arguments: bool | None = None

    @property
    def killable(self) -> tuple[MutantVerdict, ...]:
        return tuple(v for v in self.verdicts if v.killable)

    @property
    def equivalent(self) -> tuple[MutantVerdict, ...]:
        """Every non-killable, settled verdict: the UNION of the candidate-equivalents, the proven ones and
        the crash class. NOT a count of anything (B-classes): KNOWABILITY §10 keeps observed kills, proven
        equivalences and unresolved candidates apart, so a reader that counts consumes the named classes
        below (`candidate_equivalent`, `proven_equivalent`, `crash_class`). Kept for the readers that
        iterate the verdicts and filter them by their own flags."""
        return tuple(v for v in self.verdicts if not v.killable and not v.diverged and not v.blocked)

    @property
    def candidate_equivalent(self) -> tuple[MutantVerdict, ...]:
        """The UNRESOLVED candidate-equivalents (KNOWABILITY §10; B-classes): non-killable, no execution
        distinguishes them, and they are not identical to the original. Excludes the crash class, which a
        concrete execution DOES distinguish, and the proven equivalences (`proven_equivalent`), which are
        not a condition on anything. Only these condition a certificate ("modulo N candidates")."""
        return tuple(
            v
            for v in self.verdicts
            if not v.killable and not v.crash_only and not v.diverged and not v.blocked and not v.identical
        )

    @property
    def history_dependent(self) -> tuple[MutantVerdict, ...]:
        """The candidate-equivalents whose kill is a SEQUENCE of calls (D#140 item 1): a stale mutant that
        a second call returning a different value kills. A subset of ``candidate_equivalent`` (it keeps
        the total and the modulo count), rendered as a class of its own because its remedy is not an
        input and not a `flag`."""
        return tuple(v for v in self.candidate_equivalent if v.history in _HISTORY_DEPENDENT)

    @property
    def proven_equivalent(self) -> tuple[MutantVerdict, ...]:
        """The PROVEN equivalences (KNOWABILITY §10; B-classes): survivors whose mutant IS the original
        (`mutant_identity` read ``identical``, D#142 item 2). A proof, so never a candidate, never a
        "modulo" condition and never offered to `flag`: a class of its own in the partition."""
        return tuple(
            v for v in self.verdicts if not v.killable and not v.blocked and not v.diverged and v.identical
        )

    @property
    def identical_to_original(self) -> tuple[MutantVerdict, ...]:
        """The survivors whose mutant IS the original (D#142 item 2): ``proven_equivalent``, under the name
        the pages that print "identical to the original" read it by."""
        return self.proven_equivalent

    @property
    def plain_candidate_equivalent(self) -> tuple[MutantVerdict, ...]:
        """``candidate_equivalent`` without the history-dependent ones: the survivors whose remedy is an
        input reaching a mutated branch, or a `flag` once proven."""
        return tuple(v for v in self.candidate_equivalent if v.history not in _HISTORY_DEPENDENT)

    @property
    def crash_only(self) -> tuple[MutantVerdict, ...]:
        """The crash class (NEGATIVE_SPECIFICATION Def. 1.4; B-classes): non-killable by VALUE but
        distinguished by a crash on record (the search's input, or a current test that fails by crash) —
        an observed difference whose value question stays open. Never a candidate-equivalent, never named
        equivalent, never offered to `flag`."""
        return tuple(
            v for v in self.verdicts if not v.killable and v.crash_only and not v.diverged and not v.blocked
        )

    @property
    def crash_class(self) -> tuple[MutantVerdict, ...]:
        """``crash_only`` under the partition's name for it (B-classes)."""
        return self.crash_only

    @property
    def contradicted_flags(self) -> tuple[MutantVerdict, ...]:
        """Mutants whose recorded ``equivalent`` flag an execution on record contradicts (D#110): they are
        in the partition their observation gives them (killable or crash-only), never in the flagged
        count, and a page names the flag and the fact that overrides it. The store keeps the flag."""
        return tuple(v for v in self.verdicts if v.flag_contradicted_by)

    @property
    def step_budget_divergent(self) -> tuple[MutantVerdict, ...]:
        """Survivors whose loop execution deterministically diverged from the step budget (#80/#126)."""
        return tuple(v for v in self.verdicts if v.diverged)

    @property
    def wall_undetermined(self) -> tuple[MutantVerdict, ...]:
        """Survivors whose evaluation timed out on wall-clock bound without diverging."""
        return tuple(v for v in self.verdicts if v.blocked)


def distinguishing_fact(killable: bool, has_crash_witness: bool, suite_detected: bool) -> str:
    """Which recorded execution tells a mutant from the original, or ``none`` (D#110, pure — pinned).

    A mutant is either equivalent or reachable-but-unobserved (KNOWABILITY §10): a witnessed execution
    resolves the ambiguity positively, and an unsuccessful search never resolves it negatively. The
    partition used to read only the search's OWN crash witness, so a mutant a current test already
    detects by crash, which the search could not crash, stayed a candidate-equivalent and was offered to
    `flag`. This is the one reading of the three facts every surface now consumes; the ranking is the
    order the reader can act on them.

    * ``value_witness`` — an input makes the mutant return a different value: a test can pin it.
    * ``suite_crash``   — a current test fails by crash under the mutant (assertion kills never reach
      here: a killed mutant is not a survivor). Names the test; the value is still unspecified.
    * ``search_crash``  — the search found an input where the mutant raises and the original returns,
      and no current test is known to run it.
    * ``none``          — nothing distinguishes it: the only state that is a candidate-equivalent.

    A named code, never a bool: each distinguished state has its own remedy, and all of them are
    different from "none".
    """
    if killable:
        return "value_witness"
    if suite_detected:
        return "suite_crash"
    if has_crash_witness:
        return "search_crash"
    return "none"


# Which `distinguishing_fact` codes are the crash-only class: a crash on record with no value witness (D#110).
# Every code is spelled, so a code the decision gains is a KeyError here, never a silent fall-through.
_FACT_IS_CRASH_ONLY: dict[str, bool] = {
    "none": False,
    "value_witness": False,
    "suite_crash": True,
    "search_crash": True,
}


def distinction_clause(fact: str, test: str, call: str) -> str:
    """The clause that names the execution a ``distinguishing_fact`` code stands for (D#110, pure —
    pinned), or ``""`` for ``none``.

    One sentence per fact, read by `flag`'s refusal and by every page that says a flag is contradicted
    or a crash-detected mutant is not a candidate, so they cannot word the same fact two ways. ``test``
    is the detecting test's id ("" when the matrix named none) and ``call`` the input as source
    (``f(...)``'s arguments, "" when none is recorded): an absent name is left out, never invented."""
    if fact == "value_witness":
        return (
            f"the input ({call}) makes it return a different value"
            if call
            else ("an input makes it return a different value")
        )
    if fact == "suite_crash":
        return (
            f"the test {test} fails by crash under it" if test else "a current test fails by crash under it"
        )
    if fact == "search_crash":
        return (
            f"the input ({call}) makes it raise where the original returns"
            if call
            else "an input makes it raise where the original returns"
        )
    return ""


def verdict_distinction(v: MutantVerdict) -> tuple[str, str]:
    """``(fact, clause)`` for one verdict: `distinguishing_fact` over its recorded facts and the clause
    that names them (D#110). Object handling only; the decisions are the two pure functions it calls.
    A suite-detected verdict that the search also crashed names the TEST (the fact a person can act
    on); the input is on the verdict's ``crash_witness`` for a page that wants it."""
    fact = distinguishing_fact(v.killable, v.crash_witness is not None, v.suite_detected)
    witness = v.witness if v.killable else v.crash_witness
    call = ", ".join(literal_source(a) for a in witness.args) if witness is not None else ""
    return fact, distinction_clause(fact, v.detecting_test, call)


def _history_verdict(
    mutant_id: str,
    category: str,
    diff_summary: str,
    original: Callable[..., Any],
    candidate_inputs: list[tuple],
    suite_detected: bool,
    deadline: float | None,
    takes_arguments: bool,
    constant_return: bool,
    dimension: str = "",
    polarity: str = "",
    operator: str = "",
    mode: str = "",
) -> MutantVerdict:
    """The verdict of a stale mutant (D#140 item 1): object handling around `history_standing`. A pair is
    searched only where the function is not known to return one value, and a wall that ran out before
    a pair was found leaves the mutant UNCLASSIFIED (blocked), never "needs a second call"."""
    single = not takes_arguments or constant_return
    pair = None if single else search_history_pair(original, candidate_inputs, deadline=deadline)
    cut = pair is None and not single and _deadline_passed(deadline)
    fact = distinguishing_fact(False, False, suite_detected)
    crash_only = _FACT_IS_CRASH_ONLY[fact]
    standing = (
        ""
        if (crash_only or cut)
        else history_standing("return_stale", takes_arguments, constant_return, pair is not None)
    )
    return MutantVerdict(
        mutant_id=mutant_id,
        category=category,
        diff_summary=diff_summary,
        killable=False,
        witness=None,
        searched=len(candidate_inputs),
        crash_only=crash_only,
        suite_detected=suite_detected,
        blocked=cut,
        history=standing,
        history_pair=pair if standing == "second_call_pair" else None,
        dimension=dimension,
        polarity=polarity,
        operator=operator,
        mode=mode,
    )


def classify_survivor(
    mutant_id: str,
    category: str,
    diff_summary: str,
    original: Callable[..., Any],
    mutant: Callable[..., Any],
    candidate_inputs: list[tuple],
    suite_detected: bool = False,
    *,
    deadline: float | None = None,
    form_b: str = "",
    takes_arguments: bool = True,
    constant_return: bool = False,
    identical: bool = False,
    dimension: str = "",
    polarity: str = "",
    operator: str = "",
    mode: str = "",
) -> MutantVerdict:
    """Killable (with a witness) if any input distinguishes the mutant, else an
    equivalent-candidate documented with how many inputs were tried.

    ``form_b`` (D#140 item 1) is the mutant's Form B mode (`form_b_mode`). A ``return_stale`` mutant is
    distinguished by a SEQUENCE of calls, so the per-input search below would hand back the stale value
    of an earlier call as a "witness" that a one-call test never reproduces: it takes the history path
    instead (`history_standing`), and is never killable by a single input.

    ``suite_detected`` is the caller's knowledge, not the search's: whether some current
    test already fails under this mutant (a crash/timeout kill in the profile). Carried on
    the verdict so a renderer states it per mutant instead of assuming it for the bucket.

    ``deadline`` (absolute monotonic seconds) is the aggregate command wall (issue #31): the
    witness search stops when it passes, and the verdict comes back ``blocked`` — never a
    false candidate-equivalent from a search the budget cut short."""
    if identical:
        # D#142 item 2: a mutant that IS the original has nothing to search and nothing to prove.
        return MutantVerdict(
            mutant_id=mutant_id,
            category=category,
            diff_summary=diff_summary,
            killable=False,
            witness=None,
            searched=0,
            identical=True,
            dimension=dimension,
            polarity=polarity,
            operator=operator,
            mode=mode,
        )
    if form_b == "return_stale":
        return _history_verdict(
            mutant_id,
            category,
            diff_summary,
            original,
            candidate_inputs,
            suite_detected,
            deadline,
            takes_arguments,
            constant_return,
            dimension,
            polarity=polarity,
            operator=operator,
            mode=mode,
        )
    search = _search_witness_detail(original, mutant, candidate_inputs, deadline=deadline)
    witness, crash_witness, blocked = search.witness, search.crash_witness, search.blocked
    diverged, write_refused, refused_effects = search.diverged, search.write_refused, search.refused_effects
    unsearched = blocked and witness is None and not diverged
    fact = distinguishing_fact(witness is not None, crash_witness is not None, suite_detected)
    return MutantVerdict(
        mutant_id=mutant_id,
        category=category,
        diff_summary=diff_summary,
        dimension=dimension,
        polarity=polarity,
        operator=operator,
        mode=mode,
        killable=witness is not None,
        witness=witness,
        searched=len(candidate_inputs),
        # D#110: distinguished by a crash on record, the search's input OR a current test's. The class
        # every renderer reads as "not a candidate-equivalent"; `crash_witness` stays the SEARCH's input
        # (None when only a test detects it), so a page naming an input checks it, not this flag.
        crash_only=_FACT_IS_CRASH_ONLY[fact],
        crash_witness=crash_witness,
        suite_detected=suite_detected,
        blocked=blocked and witness is None and not diverged,
        diverged=diverged and witness is None,
        write_refused=write_refused and unsearched,
        refused_effects=refused_effects if unsearched else (),
        blocked_cause=search.blocked_cause if unsearched else "",
    )
