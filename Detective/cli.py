"""``detective`` command — a thin dispatcher over the library API.

Parse args, call the library, format the result. Example:

    detective converge ./module.py::function [--json]

References:
    §1.4, §2.3, §14, §15.4 · B2, C1, D5, G6, X1      docs/TEST_BASIS.md
    §7, §14.2, §14.3, §14.5, §14.6, §14.7            docs/theory/deterministic_sicp/DETERMINISTIC_SICP.md
    §2, §3, §4, §7.2, §7.4                           docs/DOCTOR.md
    §7.1                                             docs/INVOCATION_LEDGER.md
    §6 (doors, the expressibility boundary), §9, Q8  docs/theory/NEGATIVE_SPECIFICATION.md
    §0                                               ARCHITECTURE.md
    F2                                               docs/F2_RESIDUAL_TYPING.md
    R- and S-codes                                   docs/CORRECTNESS_REPAIRS_2026-09-08.md
    W1                                               docs/OPEN_ITEMS.md
    Finding A, D, E, F                               docs/dogfood/revalidation_2026-09-06.md
"""

from __future__ import annotations

import argparse
import ast
import dataclasses
import difflib
import functools
import json
import os
import re
import shlex
import sys
import textwrap
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any, TextIO

# Imported, never restated: the engine owns this number, and a second copy would drift silently.
from Wesker.engine import DEFAULT_TRACE_BUDGET_S as _WESKER_DEFAULT_TRACE_BUDGET_S
from Wesker.engine import (
    DEFAULT_TRACE_SESSION_BUDGET_S as _DEFAULT_TRACE_SESSION_BUDGET_S,
)

from Detective.validity import (
    CUT_REASONS,
    HOOK_REPAIRABLE_REASONS,
    NOT_ENTERED_REASONS,
    cut_reason_sentence,
    floor_cause_standing,
    measurement_cut_kind,
    reasons_beyond_floor,
)

from . import __version__
from .certificates import UNGATEABLE_STANDINGS
from .equivalence import crash_only_status

# The per-cause exit table (B-exit): every verb's exit comes from `exit_code` over the causes it observed.
# Top-level: `exits` imports nothing, so `--help` and a bad target pay nothing for it.
from .exits import (
    Refusal,
    cut_reason_cause,
    exit_code,
    exit_epilog,
    exit_meaning,
    line_exit_cause,
    rewrite_exit_cause,
)

# Top-level, not deferred like the `certify` imports: `ledger` pulls in nothing (no engine, no
# stdlib beyond __future__), so `--help` and a bad target pay nothing for it.
from .ledger import latest_ask_row, observe, plan_signature, same_ask


def _trace_budget(args) -> float | None:
    """The CLI's `--trace-budget SECONDS` → the engine's `trace_budget_s`. 0 (or negative) means
    the user explicitly wants the historical UNBOUNDED pass, which the engine spells `None` — so
    the opt-out is one documented value on the CLI rather than a sentinel a caller has to know."""
    v = getattr(args, "trace_budget", _WESKER_DEFAULT_TRACE_BUDGET_S)
    return None if v is not None and v <= 0 else v


def _trace_session_budget(args) -> float | None:
    """The CLI's `--trace-session-budget SECONDS` → the engine's `trace_session_budget_s`. Same
    0 = unbounded convention as `--trace-budget`. Separate from it because they bound DIFFERENT
    things: per-test caps the worst single test, this caps the whole baseline. A suite of 2000
    tests under a 50s per-test cap is still a day of tracing — only this makes the phase finite."""
    v = getattr(args, "trace_session_budget", _DEFAULT_TRACE_SESSION_BUDGET_S)
    return None if v is not None and v <= 0 else v


@dataclass(frozen=True)
class ExecutionContext:
    """The interpreter boundary every live-suite decision is measured under."""

    executable: str
    prefix: str
    active_environment: str | None
    disposition: str


def execution_disposition(active_environment: str | None, interpreter_prefix: str) -> str:
    """Name whether the active project environment owns this interpreter (#58, pure — pinned).

    ``PYTHONPATH`` can redirect imports but cannot change a console script's shebang.  Keeping the
    two states named prevents a foreign launcher from falling through to pytest, where the same
    mismatch is reconstructed later as a missing target package or plugin.
    """
    if not active_environment:
        return "ready"
    return "ready" if active_environment == interpreter_prefix else "wrong_interpreter"


def _execution_context() -> ExecutionContext:
    """Capture the process/environment identity once, before pytest is allowed to start."""
    active = os.environ.get("VIRTUAL_ENV")
    # CONDA_PREFIX often survives when an explicit uv/venv interpreter is launched from a Conda
    # shell.  In that state it describes the parent shell, not the project environment.  Accept it
    # only when it actually contains this interpreter; unlike VIRTUAL_ENV it cannot safely prove a
    # mismatch on its own.
    conda = os.environ.get("CONDA_PREFIX")
    if not active and conda:
        prefix = os.path.normcase(os.path.realpath(sys.prefix))
        conda_real = os.path.normcase(os.path.realpath(conda))
        if prefix == conda_real:
            active = conda
    active_real = os.path.normcase(os.path.realpath(active)) if active else None
    prefix_real = os.path.normcase(os.path.realpath(sys.prefix))
    return ExecutionContext(
        executable=os.path.realpath(sys.executable),
        prefix=prefix_real,
        active_environment=active_real,
        disposition=execution_disposition(active_real, prefix_real),
    )


def _format_execution_refusal(context: ExecutionContext) -> str:
    """An exact recovery for a console script bound to a foreign interpreter."""
    active = context.active_environment or ""
    bindir = "Scripts" if os.name == "nt" else "bin"
    python = os.path.join(active, bindir, "python")
    detective = os.path.join(active, bindir, "detective")
    install = shlex.join(["uv", "pip", "install", "--python", python, "detective-spec"])
    rerun = shlex.join([detective, *sys.argv[1:]])
    return (
        "REFUSED: Detective is running under a different interpreter than the active project environment.\n"
        f"  active environment: {active}\n"
        f"  Detective Python:   {context.executable}\n"
        "  Install Detective into the active environment, then invoke that environment's launcher:\n"
        f"    {install}\n"
        f"    {rerun}\n"
    )


def reachable_disposition(n_targets: int, raised: bool, scoped_count: int | None) -> str:
    """Why `_reachable_paths` chose its collection scope — a named disposition, not the old
    `list | None` (B2, pure — pinned).

    The old wrapper collapsed THREE unrelated outcomes into one `None`: no single target, a
    CRASHED analysis, and a deliberate "collect everything". The ARC measurement (TEST_BASIS §13)
    cannot tell "declined" from "narrowed" through that, and a blanket crash-swallow of exactly
    this shape has hidden a real defect before (bd6f24e). Each state means something different, so
    each gets its own code — never a bool:

      "declined_multi"  0 or >1 targets — no analysis was attempted
      "declined_error"  the static analysis RAISED — degrade to full collection, but say so
      "roots"           analysis ran and did not narrow — the configured floor / full tree
      "scoped"          analysis narrowed to `scoped_count` target-relevant paths
    """
    if n_targets != 1:
        return "declined_multi"
    if raised:
        return "declined_error"
    if scoped_count is None:
        return "roots"
    return "scoped"


@dataclass(frozen=True)
class PathScope:
    """The pytest collection scope AND why it is that scope (B2).

    ``paths`` is pytest's own collection argument — a scoped list, or ``None`` to collect
    everything. ``disposition`` is :func:`reachable_disposition`'s code, so a decline (no single
    target, or a CRASHED analysis) is never the same value as a deliberate "collect everything".
    Consumers read ``.paths`` today; the ARC measurement (TEST_BASIS C1) reads ``.disposition`` to
    tell "declined" from "narrowed".
    """

    paths: list[str] | None
    disposition: str


def _reachable_paths(
    root: str,
    targets: list[str] | None,
    target_module: str | None = None,
    import_roots: tuple[str, ...] = (),
    testpaths: tuple[str, ...] = (),
) -> PathScope:
    """pytest collection scope for the target, carrying WHY — a PathScope, not a bare list | None.

    Wrapped so the scoping can NEVER be the thing that breaks a run: any failure in the static
    analysis degrades to full collection (``paths=None``), i.e. exactly today's behaviour — but now
    as ``disposition='declined_error'`` rather than a silent ``None`` indistinguishable from the two
    other reasons ``paths`` can be ``None`` (the §14 conflation that once hid a real defect).

    ``testpaths`` is the regime's declared pytest ``testpaths``: it bounds the collection to the
    project's own suite so an installed dependency's ``test_*.py`` (which a repo-walk reaches under
    ``.venv*/``) is never traced, and it is the collection FLOOR when reachability cannot narrow.
    """
    n_targets = len(targets) if targets else 0
    if not targets or n_targets != 1:  # `not targets` also narrows `targets` to non-None below
        return PathScope(None, reachable_disposition(n_targets, raised=False, scoped_count=None))
    try:
        from .reachability import reachable_test_paths

        paths = reachable_test_paths(
            root,
            targets[0],
            target_module=target_module,
            import_roots=import_roots,
            testpaths=testpaths,
        )
    # BLE001: scoping is an optimisation; degrade to full but NAME it
    except Exception:  # noqa: BLE001
        return PathScope(None, reachable_disposition(1, raised=True, scoped_count=None))
    scoped_count = len(paths) if paths is not None else None
    return PathScope(paths, reachable_disposition(1, raised=False, scoped_count=scoped_count))


def _split_target(target: str, project_root: str | None = None) -> tuple[str, str]:
    """Split ``path/to/file.py::function`` into ``(file, function)``.

    Issue #1: the most likely first-run mistake — forgetting ``::`` — used to be the ONE
    bad target that got no menu, even though at that point we hold a path to a real file
    and could list its functions exactly as the wrong-name path does. When the ``::``-less
    target names an existing ``.py`` file, hand back that same menu, same ``detective:``
    prefix; when it names nothing, the bare format message stands.
    """
    if "::" not in target:
        # A usage error is the world's `2` (B-exit): the remedy is the command, not the code.
        raise Refusal(_no_separator_message(target, project_root), "usage_error")
    file, function = target.rsplit("::", 1)
    if not file or not function:
        raise Refusal(f"detective: target must be 'file.py::function', got {target!r}", "usage_error")
    return file, function


def _no_separator_message(target: str, project_root: str | None) -> str:
    """The error for a ``::``-less target — with the file's own function menu when the
    target IS a real .py file. Never raises: this runs on the error path."""
    base = f"detective: target must be 'file.py::function', got {target!r}"
    names: list[str] = []
    try:
        from Wesker.ci import walk_functions

        root = os.path.abspath(project_root or ".")
        full = target if os.path.isabs(target) else os.path.join(root, target)
        if target.endswith(".py") and os.path.isfile(full):
            with open(full, encoding="utf-8") as fh:
                names = [qn for qn, _ in walk_functions(ast.parse(fh.read(), filename=full))]
    # BLE001: a formatter that throws replaces the message with a traceback
    except Exception:  # noqa: BLE001
        names = []
    if not names:
        return base
    shown = ", ".join(names[:12]) + (f", … (+{len(names) - 12} more)" if len(names) > 12 else "")
    return f"{base}\n  functions in that file: {shown}\n  e.g.: '{target}::{names[0]}'"


def _format_scope(scope, universe: UniverseOptions | None = None) -> str:
    """The diagnose report: what this function does, and the ONE thing to run next.

    This is the entry point — the first thing anyone sees, and often the only thing a reader
    without the vocabulary will get through. So no term appears without its gloss, and the
    run ends in exactly one command.

    The warnings above the fold are not decoration. A cut trace UNDER-counts line coverage,
    and an under-counted line is indistinguishable from an uncovered one in the numbers right
    below it — so a completeness verdict resting on a truncated measurement is the one failure
    this tool cannot afford, and it says which knob to turn. "No tests discovered" is the same
    hazard wearing a different face: 0 pinned means "nothing to kill with", not "weak tests",
    and a reader who confuses the two goes off to fix a suite that does not exist.
    """
    spec, kq = scope.specification, scope.kill_quality
    seams = getattr(scope, "decompose_seams", 0)
    entangled = scope.regime == "B"
    head = f"{scope.function} — diagnose · {spec.behavioral_variants} behaviours"
    head += f" · {spec.distinctions_pinned} pinned · {spec.unspecified_dof} unpinned"
    lines = [_RULE, head, ""]
    lines += _engine_owned_rows(scope.engine_ownership)

    _attribution = no_tests_attribution(int(getattr(scope, "tests_discovered", -1)), bool(scope.load_failure))
    if _attribution == "absent_tests":
        lines.append(_row("⚠ NO tests", "nothing pins this function yet — the counts above"))
        lines.append(_row("", "reflect ABSENT tests, not weak ones."))
    elif _attribution == "cause_below":
        lines.append(_row("⚠ NO tests", "nothing pins this function yet — and the counts above"))
        lines.append(_row("", "are not a measurement at all. See STOP, below."))
    for row in _trace_cut_rows(scope):
        lines.append(row)
    routing = getattr(scope, "test_routing", {}) or {}
    if routing:
        # The PARTITION of discovered tests — candidate + unknown + impossible = every discovered
        # test. Rendered as the partition it is.
        lines.append(
            _row(
                "· test routing",
                (
                    f"{routing.get('candidate', 0)} candidate · "
                    f"{routing.get('unknown', 0)} unknown · "
                    f"{routing.get('impossible', 0)} impossible"
                ),
            )
        )
        # `observed` is ORTHOGONAL to that partition — a provenance count, not a fourth bucket: how
        # many routes came from an exact prior POSITIVE trace rather than a static positive prior.
        # Rendered on its own line so it is never read as "of which N impossible": the old inline
        # `(N observed)` after impossible was backwards, since impossible ⊆ observed by construction
        # (G6/§15.4). ``impossible`` is 0 on a normal run since X1 (a replayed negative never excludes).
        observed = routing.get("observed", 0)
        if observed:
            lines.append(_row("", f"{observed} of these routed from an exact prior trace"))
        # Also orthogonal: shape-hazardous unknowns DEFERRED from the speculative widen (shaped-defer),
        # disclosed so a residual is never silently attributed to the code. Only present when non-zero.
        deferred = routing.get("deferred_shaped", 0)
        if deferred:
            lines.append(
                _row(
                    "",
                    f"{deferred} isolation-hazardous test(s) held out of the widen — "
                    "re-run --include-shaped to trace them",
                )
            )
        # The applicability bound (`engine.widen_admission`): unknowns with NO static path to this
        # function — or only a file-sibling's name — are never traced. The boundary of the floor
        # measurement, stated; not a fourth bucket (they are unknowns), and not an opt-in.
        skipped = routing.get("not_consulted", 0)
        if skipped:
            lines.append(
                _row(
                    "",
                    f"{skipped} of the unknowns have no static path to this function — not traced "
                    "(a missed dynamic reacher costs a redundant generated test, never a certificate)",
                )
            )
    # #40: two rows, never one. A crash kill proves the code RUNS differently, not what it returns, so
    # it must not sit under the checked "pinned" gutter — a scanning reader reads everything beside
    # ✓ as specified. value-pinned is the checked population; the crash class is its own unchecked row
    # (B-classes: the founder's term, never "run-only" — a crash shows a difference, not that no finite
    # value witness exists). The value row is the header's own count (`distinctions_pinned`, Wesker's
    # `value_killed`: assertion + declared raise), so the page prints one number for it; the declared
    # raises among them are `scope.kill_tallies`' ``exception``, which no tally counted before B-classes.
    _value = spec.distinctions_pinned
    _declared = (scope.kill_tallies or {}).get("exception", 0)
    _raises = f" ({kq.by_value_assertion} by assertion, {_declared} by a declared raise)" if _declared else ""
    lines.append(_row("✓ value-pinned", f"{_value} pin the RETURN VALUE{_raises}"))
    if kq.by_crash:
        lines.append(
            _row(
                "· crash class",
                f"{kq.by_crash} crash kill(s) — executed differently; return value still unspecified",
            )
        )
    if kq.warning:
        # The ENGINE's sentence, verbatim. Substituting a generic one here throws away the
        # specific thing it measured and says something adjacent instead — the same defect as
        # every other renderer bug in this file, committed while fixing them.
        lines.append(_row("", f"⚠ {kq.warning}"))
    if spec.unspecified_dof:
        kinds = ", ".join(scope.surviving_categories) if scope.surviving_categories else "—"
        lines.append(_row("✗ unpinned", f"{spec.unspecified_dof} · {kinds}"))
    if spec.inert_freedom:
        # PROVEN equivalents only (B-classes, KNOWABILITY §10): Wesker's `total_equivalent`
        # counts a mutant only on a bytecode-identity warrant; its probe and Form B results
        # are `total_candidate_equivalent`.
        lines.append(
            _row(
                "· proven-equiv",
                f"{spec.inert_freedom} — bytecode-identical to the original "
                "(proven equivalent; no test can tell)",
            )
        )
    lines.append(_row("· shape", _shape_phrase(entangled, seams)))
    lines += _parsimony_rows(scope)
    lines.append("")
    lines += _diagnose_action(scope, spec, entangled, seams, universe)
    return "\n".join(lines)


def _shape_phrase(entangled: bool, seams: int) -> str:
    """One phrase for the two INDEPENDENT signals — behavioural entanglement (from the
    mutation profile) and structural seams (from the deterministic clustering). They can
    disagree, and when they do the honest read is "this is one thing that does a lot",
    not the blanket "decompose may split it" that used to contradict itself on flat code."""
    if entangled and seams >= 1:
        return f"entangled AND {seams} clean seam(s) — two signals agree it is >1 thing"
    if entangled:
        return "entangled, but structurally one piece — no seam to split"
    if seams >= 1:
        return f"cohesive, but {seams} clean seam(s) exist — splitting is optional"
    return "cohesive and structurally one piece"


def _parsimony_rows(scope) -> list[str]:
    """The SICP parsimony advisory row — shown ONLY when ≥2 lenses agree a function reads heavy.

    Advisory, stylistic, NOT a proof: it points where a human or large model driving Detective
    might look, and it deliberately never touches the ``DO THIS`` action, which stays the one
    provable next step. Absent read or no flag → nothing, so a clean function adds no noise (the
    same "show only what matters" rule the rest of the report follows). The lenses are already in
    priority order, so the first named IS the dominant one — attribution, not a bare number.
    """
    par = getattr(scope, "parsimony", None)
    if par is None or not par.flagged:
        return []
    smells = " · ".join(f"{lens.name} ({lens.detail})" for lens in par.lenses if lens.vote == -1)
    return [
        _row("· parsimony", f"⚠ advisory — {par.agreement} lenses agree, stylistic (not a proof)"),
        _row("", smells),
        _row("", "a human/model call — any split still goes through decompose's proof gate"),
    ]


def _format_parsimony_map(score, top: int = 10) -> str:
    """The `detective parsimony <path>` report: a repo/module/class SICP map, worst-first.

    Static and ADVISORY — it runs no mutant and writes nothing to your project, and every line says so, the
    same way `_format_scope` never lets the per-function advisory touch the DO THIS action. A scope
    lists only its FLAGGED members (the report's "show what matters" rule); a fully clean tree gets
    one line, not a wall of green.
    """
    lines = [
        _RULE,
        f"{score.name} — parsimony · {score.functions} functions · {score.flagged} flagged "
        f"· {score.clean_pct}% clean   (static advisory)",
        "",
    ]
    modules = sorted(
        (c for c in score.children if c.kind == "module" and c.flagged),
        key=lambda m: (m.clean_pct, -m.flagged),
    )
    classes = sorted(
        (cc for c in score.children for cc in c.children if cc.flagged),
        key=lambda cc: (cc.clean_pct, -cc.flagged),
    )
    offenders = sorted((r for r in score.reads if r.flagged), key=lambda r: (-r.smells, r.qualname))

    if modules:
        lines.append(_row("worst modules", "clean% · flagged/total"))
        for m in modules[:top]:
            lines.append(_row("", f"{m.clean_pct:>3}%  {m.flagged:>2}/{m.functions:<3}  {m.name}"))
        lines.append("")
    if classes:
        lines.append(_row("worst classes", "clean% · flagged/total"))
        for c in classes[:top]:
            lines.append(_row("", f"{c.clean_pct:>3}%  {c.flagged:>2}/{c.functions:<3}  {c.name}"))
        lines.append("")
    if offenders:
        lines.append(_row("worst functions", f"{len(offenders)} flagged · {min(top, len(offenders))} shown"))
        for r in offenders[:top]:
            lines.append(_row("", f"{r.smells}⚠  {r.qualname}"))
            lines.append(_row("", f"    {r.detail}"))
        lines.append("")
    else:
        lines.append(_row("✓ clean", "no function trips ≥2 static lenses — nothing to flag"))
        lines.append("")
    lines.append(_row("· advisory", "a STATIC read (complexity · cohesion · interface · seam) — guidance,"))
    lines.append(
        _row("", "NOT a proof, and it writes nothing to your project. For the behavioural lenses (overload,")
    )
    lines.append(_row("", "regime) and the PROOF: detective diagnose <file>::<function>"))
    return "\n".join(lines)


def _format_parsimony_plan(score, top: int = 10) -> str:
    """The `parsimony --plan` WORK QUEUE (issue #51): flagged functions grouped by module — one
    baseline trace per group — worst-first, each line a paste-able target. It SCHEDULES work; it
    ranks no quality and proves nothing, and the header says so."""
    from .parsimony_map import parsimony_plan

    plan = parsimony_plan(score)
    lines = [
        _RULE,
        f"{score.name} — parsimony --plan · {score.functions} functions · {score.flagged} flagged "
        f"· {len(plan)} trace group(s) · a schedule, not a finding (advisory)",
        "",
    ]
    if not plan:
        lines.append(_row("", "nothing scored heavy — no work queued."))
        return "\n".join(lines)
    for module, reads in plan[:top]:
        lines.append(f"  ▸ {module}  —  one baseline trace · {len(reads)} flagged, worst-first")
        for r in reads:
            lines.append(_row("", f"{r.qualname}   {r.smells}⚠  {r.detail}"))
    if len(plan) > top:
        lines.append(_row("", f"… {len(plan) - top} more group(s) — raise --top"))
    return "\n".join(lines)


# ── the `plan` surface (DETERMINISTIC_SICP §14.3 / §14.6) ───────────────────────────────────────
# The taste layer's report. Everything printed here is a NAMED code's tally or a named region's row:
# no score, no percentage but clean% (defined: clean / measured), every exclusion by reason, and the
# next command per region from the ONE pinned decision (`plan.next_command`). Advisory — static,
# proves nothing, writes no project files — and it says so in the header, the unexamined
# line, and the banner.


def _plan_reason_index(assembly) -> dict[str, str]:
    """region → its plan reason (`funded` for the funded list) — one lookup for every renderer, so
    the terse block, the full report and the JSON cannot disagree about why a region is where it is."""
    from .plan import FUNDED

    reasons = dict(assembly.plan.excluded)
    for r in assembly.plan.funded:
        reasons[r.region] = FUNDED
    return reasons


def _plan_move(detail) -> str:
    from .templates import TEMPLATE_GRAMMAR

    template = detail.read.template
    return TEMPLATE_GRAMMAR[template][0] if template in TEMPLATE_GRAMMAR else ""


def _plan_region_command(detail, reason: str) -> str:
    from .plan import next_command

    return next_command(reason, detail.read.region, detail.gate, _plan_move(detail))


def _plan_final_banner(summary, scope: str) -> str:
    """The greppable, ALWAYS-LAST line of a plan report — counts of named codes, and the word
    advisory, so a `tail` never mistakes a plan for a proof."""
    v, c = dict(summary.verdicts), dict(summary.clean)
    return (
        f"FINAL plan {scope}: {summary.funded} funded · {v.get('CONSTRUCTIVE', 0)} constructive · "
        f"{v.get('AMBIGUOUS', 0)} escalated · {v.get('DESTRUCTIVE', 0)} fenced · {v.get('SILENT', 0)} silent "
        f"(clean {c.get('clean', 0)} · unread {c.get('unread', 0)}) · advisory — writes no project files"
    )


def _format_plan_terse(assembly, report_path: str = "", top: int = 5) -> str:
    """`detective plan`'s default block: verdict counts · the funded moves with their next command ·
    the residual with EVERY reason named · the converge-first list (the ordering law, visible) · the
    driver's queue · the unexamined line · the report pointer — then the FINAL banner, LAST."""
    from .plan import FUNDED, converge_first, escalated_regions, reopened_regions, summarize

    s = summarize(assembly)
    v, c = dict(s.verdicts), dict(s.clean)
    by_region = {d.read.region: d for d in assembly.regions}
    lines = [
        _RULE,
        f"{assembly.scope} — plan · {s.regions} regions · {v.get('CONSTRUCTIVE', 0)} constructive · "
        f"{v.get('AMBIGUOUS', 0)} ambiguous · {v.get('DESTRUCTIVE', 0)} destructive · "
        f"{v.get('SILENT', 0)} silent (clean {c.get('clean', 0)} · unread {c.get('unread', 0)})"
        "   (advisory — static, writes nothing to your project)",
        "",
        _row(
            "funded",
            f"{s.funded} of {v.get('CONSTRUCTIVE', 0)} constructive · "
            f"budget {assembly.budget:g} DOF-proxy · spent {s.spent:g}",
        ),
    ]
    for r in assembly.plan.funded[:top]:
        d = by_region[r.region]
        lines.append(
            _row(
                "",
                f"{r.region}   agreement {r.agreement} · {r.template} → {_plan_move(d)} · "
                f"cost {r.cost:g} ({r.cost_provenance})",
            )
        )
        lines.append(_row("  DO THIS", _plan_region_command(d, FUNDED)))
    if len(assembly.plan.funded) > top:
        lines.append(_row("", f"… {len(assembly.plan.funded) - top} more funded — all in the report"))
    if not assembly.plan.funded:
        lines.append(_row("", "nothing funded — every constructive region is excluded below, by name"))
    lines.append("")
    named = " · ".join(f"{reason} {n}" for reason, n in s.reasons) or "none"
    lines.append(_row("residual", f"every exclusion named: {named}"))
    # ONE definition of each queue, shared with the MCP `_render_plan` (plan.py) — the two surfaces
    # must name the same regions for the same reasons.
    waiting = converge_first(assembly)
    if waiting:
        more = f"  (+{len(waiting) - 3} more in the report)" if len(waiting) > 3 else ""
        lines.append(
            _row(
                "· converge first",
                f"{len(waiting)} constructive region(s) have no current contract — style waits: "
                f"{', '.join(waiting[:3])}{more}",
            )
        )
    escalated = escalated_regions(assembly)
    if escalated:
        lines.append(
            _row(
                "· yours",
                f"{len(escalated)} AMBIGUOUS — one lens each, or the two signs disagree; the driver's call: "
                "record it with `flag <region> --style --leave|--proceed`, or ground it with converge",
            )
        )
    reopened = reopened_regions(assembly)
    if reopened:
        lines.append(
            _row(
                "· reopened",
                f"{len(reopened)} style judgment(s) no longer apply — the code or its reading moved: "
                f"{', '.join(reopened[:3])}{'  (+more in the report)' if len(reopened) > 3 else ''}",
            )
        )
    lines.append("")
    lines.append(_row("· unexamined", s.unexamined[0]))
    for item in s.unexamined[1:]:
        lines.append(_row("", item))
    if report_path:
        lines.append(_row(_FULL_REPORT_ROW, report_path))
    lines.append("")
    lines.append(_plan_final_banner(s, assembly.scope))
    return "\n".join(lines)


def _format_plan_full(assembly, report_path: str = "") -> str:
    """The archive: every region, one block each — funded first, then by verdict, strongest agreement
    first — with every lens that voted −1, every lens that could NOT be measured, the reason, and the
    next command. Written to `.detective/reports/` on every run; printed with `--full`."""
    from .plan import FUNDED, summarize

    s = summarize(assembly)
    reasons = _plan_reason_index(assembly)
    order = {"CONSTRUCTIVE": 1, "AMBIGUOUS": 2, "DESTRUCTIVE": 3, "SILENT": 4}

    def key(d):
        reason = reasons.get(d.read.region, "")
        return (0 if reason == FUNDED else order.get(d.read.verdict, 5), -d.read.agreement, d.read.region)

    lines = [
        _RULE,
        f"{assembly.scope} — plan (full) · {s.regions} regions · "
        f"budget {assembly.budget:g} DOF-proxy · spent {s.spent:g}",
        "",
    ]
    for d in sorted(assembly.regions, key=key):
        r = d.read
        reason = reasons.get(r.region, "")
        smells = " · ".join(f"{lens.name} ({lens.detail})" for lens in d.lenses if lens.vote == -1) or "—"
        unmeasured = ", ".join(lens.name for lens in d.lenses if not lens.measured)
        lines.append(f"  {r.region}")
        lines.append(
            _row("", f"{r.verdict} · {reason} · status {r.status} · {d.clean} · agreement {r.agreement}")
        )
        if d.judgment:
            lines.append(_row("", f"judgment: {d.judgment}"))
        lines.append(_row("", f"smells: {smells}"))
        if unmeasured:
            lines.append(_row("", f"unmeasured: {unmeasured}"))
        if r.template:
            lines.append(
                _row(
                    "",
                    f"template {r.template} → {_plan_move(d)} · gate {d.gate or 'none'} · "
                    f"{d.template_evidence}",
                )
            )
        lines.append(_row("", f"cost {r.cost:g} ({r.cost_provenance})"))
        cmd = _plan_region_command(d, reason)
        if cmd:
            lines.append(_row("  next", cmd))
        lines.append("")
    lines.append(_row("· unexamined", s.unexamined[0]))
    for item in s.unexamined[1:]:
        lines.append(_row("", item))
    if report_path:
        lines.append(_row(_FULL_REPORT_ROW, report_path))
    lines.append("")
    lines.append(_plan_final_banner(s, assembly.scope))
    return "\n".join(lines)


def _plan_payload(assembly, report_path: str = "") -> dict:
    """The `--json` shape: the same tallies and the same per-region rows the human sees, every
    region in `funded` or `excluded` with its reason and next command — wrapped by `_emit_json` so
    the exit field rides along. The taste CLAIMS live in `verdicts` / `clean` / `reasons`, never in
    the exit label (§14.7)."""
    from .plan import FUNDED, summarize

    s = summarize(assembly)
    by_region = {d.read.region: d for d in assembly.regions}

    def region_json(d, reason: str) -> dict:
        r = d.read
        return {
            "region": r.region,
            "verdict": r.verdict,
            "reason": reason,
            "status": r.status,
            "clean": d.clean,
            "agreement": r.agreement,
            "template": r.template,
            "move": _plan_move(d) or None,
            "gate": d.gate or None,
            "template_evidence": d.template_evidence or None,
            "cost": r.cost,
            "cost_provenance": r.cost_provenance,
            "judgment": d.judgment or None,
            "smells": [{"lens": lens.name, "detail": lens.detail} for lens in d.lenses if lens.vote == -1],
            "unmeasured": [lens.name for lens in d.lenses if not lens.measured],
            "next_command": _plan_region_command(d, reason) or None,
        }

    return {
        "kind": "plan",
        "note": (
            "advisory — static, proves nothing, writes no project files; every count is a named code's tally"
        ),
        "scope": assembly.scope,
        "budget": assembly.budget,
        "spent": s.spent,
        "regions": s.regions,
        "verdicts": dict(s.verdicts),
        "clean": dict(s.clean),
        "reasons": dict(s.reasons),
        "funded": [region_json(by_region[r.region], FUNDED) for r in assembly.plan.funded],
        "excluded": [region_json(by_region[region], reason) for region, reason in assembly.plan.excluded],
        "unexamined": list(s.unexamined),
        "fences_note": assembly.fences_note,
        "report": report_path or None,
    }


def _format_censor_proposal(rows: list, total: int, top: int) -> str:
    """The ranked censor PROPOSAL render (read-only): each near-miss with its marginal-κ and the
    per-censor disposition (propose / abstain_low_kappa / refuse_inadmissible). Advisory — nothing
    written; a censor is UNVERIFIED until promoted or triaged (Def. 9.5)."""
    lines = [
        f"censor — {total} proposed near-miss(es), ranked by marginal-κ over the call graph",
        "        (advisory · static · nothing written)",
        "",
    ]
    if not rows:
        lines.append("  (none — no observed near-miss across the call-site population)")
        return "\n".join(lines)
    for _key, censor, kappa, disp in rows[:top]:
        k = kappa if kappa is not None else "?"
        lines.append(f"  κ={k:<4} {disp:<18} {censor.func_key} · {censor.subject} ({censor.source})")
    if total > top:
        lines.append(f"  … and {total - top} more (raise --top)")
    lines += [
        "",
        "DONE:  proposals only — a censor is UNVERIFIED until promoted or triaged (Def. 9.5).",
        "       Re-run with --promote to adopt the admissible, high-κ ones into the ledger.",
    ]
    return "\n".join(lines)


def _format_censor_promote(result: dict, proposed: int) -> str:
    """The --promote render: the corpus fixpoint's promotions, demotions, and L_ind (§16.5). Conservative-
    empty on clean data is the honest outcome ('the spine is the bottleneck'), not a failure."""
    promoted = result["promoted"]
    lines = [
        f"censor --promote — corpus fixpoint reached in {result['generations']} generation(s)",
        f"        {proposed} proposed · {len(promoted)} promoted · {result['n_demoted']} demoted "
        f"· L_ind={result['self_teaching']:.2f}",
        "",
    ]
    if not promoted:
        lines += [
            "  (nothing promoted — conservative-empty on this corpus)",
            "  A censor promotes only when it is spine-sourced, admissible, AND adds real κ (bridges",
            "  otherwise-disjoint call clusters). The honest 'the spine is the bottleneck' (§15).",
        ]
        return "\n".join(lines)
    for e in promoted:
        lines.append(
            f"  κ={e.kappa} gen{e.generation}  {e.censor.func_key} · {e.censor.subject} ({e.censor.source})"
        )
    lines += [
        "",
        "DONE:  the promoted censors are persisted to .detective/censors.json (--list to review).",
        "       They are proposals for human triage, never a gate — proof/triage disposes (Def. 9.5).",
    ]
    return "\n".join(lines)


def _format_censor_list(entries: dict) -> str:
    """The --list render of the persisted ledger (.detective/censors.json), state-annotated."""
    lines = [f"censor --list — {len(entries)} persisted entry(ies) in .detective/censors.json", ""]
    if not entries:
        lines.append("  (empty — run `detective censor <path> --promote` to populate it)")
        return "\n".join(lines)
    for e in entries.values():
        k = e.kappa if e.kappa is not None else "?"
        lines.append(
            f"  [{e.state:<8}] κ={k} gen{e.generation}  {e.censor.func_key} · "
            f"{e.censor.subject} ({e.censor.source})"
        )
    return "\n".join(lines)


def _trace_cut_rows(scope) -> list[str]:
    """The cut-trace warning, or nothing.

    Tense is a claim. A cache hit traced NOTHING this run, so "were CUT" would describe a
    measurement that did not happen, under a machine load that is gone and unreproducible
    (the budgets are wall-clock). Saying WHICH run got cut is the difference between a
    re-run that re-measures and an hour spent tuning budgets against a recording.
    """
    cut = scope.trace_truncated
    if not cut:
        return []
    cached = getattr(scope, "served_from_cache", False)
    when = "when this verdict was measured (replayed from cache)" if cached else "on this run"
    return [
        _row("⚠ trace CUT", f"{len(cut)} test(s) hit the budget {when} —"),
        _row("", "line coverage is UNDER-counted, so a gap below may be"),
        _row("", "the budget, not a hole. Re-measure exactly with:"),
        _row("", "--trace-session-budget 0 --trace-budget 0   (0 = unbounded)"),
    ]


def no_tests_attribution(tests_discovered: int, load_failed: bool) -> str:
    """What the "no tests" row may claim about WHY (pure — pinned).

    R2a's repair, one renderer further along: "a claim asserted where a measurement exists to derive
    it", and its remedy — extract the choice as a named code rather than leave an inline literal.

    The row's FACT (zero tests were discovered) is always true when it fires. Its CAUSE is not ours
    to assert. Measured 2026-09-09 on a module whose import fails, the report said "the counts above
    reflect ABSENT tests, not weak ones" — and eight lines later the STOP block said the counts were
    blindness because nothing could run. Two lines of one report contradicting each other, and the
    reader has no basis to pick.

      "silent"        tests were discovered — the row does not fire at all
      "absent_tests"  zero tests AND the module loaded, so absent tests IS the cause and saying so
                      is the useful thing: it stops a reader reading 0-pinned as weak tests
      "cause_below"   zero tests, but the module would not import. The count is real and the cause
                      is NOT absent tests; the load failure outranks it and is named below. State
                      the fact, defer the cause — never assert one the next block will contradict.

    `cause_below` is a distinct code rather than reusing `silent`: suppressing the row entirely
    would drop a true observation, and this project's whole subject is that "we did not say" and
    "there is nothing to say" are different.
    """
    if tests_discovered != 0:
        return "silent"
    if load_failed:
        return "cause_below"
    return "absent_tests"


def diagnose_next_action(block: str, entangled: bool, seams: int, unspecified_dof: int) -> str:
    """Diagnose's ONE next action, as a named code (pure — pinned).

    A measurement that could not RUN outranks every structural signal below it, and `block` is
    `measurement_block_route`'s answer — DELEGATED, exactly as `audit_next_action` delegates it,
    never restated here. That is R3's rule ("one shared route, three renderers") and diagnose is the
    renderer R3's own table did not list: it named `_audit_action`, `converge_next_action` and
    `verify_rewrite`, and diagnose was neither wired nor noticed.

    What that cost, measured 2026-09-09 on a module whose import fails: diagnose reported
    `0 pinned`, attributed it to "⚠ NO tests — the counts above reflect ABSENT tests, not weak
    ones", routed to `converge`, and exited 0 — while converge on the same target exits 3 naming
    the missing dependency. A reader who starts at diagnose is told to write tests for a module no
    test can run. A false CAUSE is worse than silence.

    Priority IS the judgement below the block: split before you pin. When both signals agree the
    function is more than one thing, `decompose` is the move even though behaviour is unpinned — it
    converges internally, and pinning the pieces afterwards is cheaper than pinning the tangle first
    and then re-deriving a suite.

      "fix_load"         the module would not import — nothing ran, so nothing below means anything
      "decompose_first"  two signals agree this is more than one function
      "close_the_gap"    behaviours with no test pinning them — converge writes them
      "settled"          every behaviour this function makes is already pinned

    `fix_load` is the SHARED route's code, and `close_the_gap` / `settled` are CONVERGE'S, all
    reused rather than paraphrased. The ledger records (kind, verb, code) so the verb disambiguates,
    and a shared vocabulary is the point: "you got `close_the_gap` from diagnose and then from
    converge" is one coherent story, where two spellings of the same state would be two.
    """
    if block:
        return block
    if entangled and seams >= 1:
        return "decompose_first"
    if unspecified_dof > 0:
        return "close_the_gap"
    return "settled"


def load_failure_remedy(reason: str) -> str:
    """Which repair a load failure's own error names (#129, pure — pinned).

    Split out because four renderers (diagnose, audit, converge's standing and its block) printed ONE
    Fix row, "run under an interpreter/venv that has the missing dependency", over every load
    failure. Measured on #129's no-package-context targets (a root module with a relative import,
    and one deeper than any import root): nothing was missing, no interpreter could load either, and
    the row sent the reader to install something (COMMUNICATING_DETERMINISM §3). The error text is
    already on the page; this reads it, in order:

      "missing_module"      a ModuleNotFoundError — a dependency this interpreter lacks
      "no_package_context"  a relative import with no parent package: no interpreter resolves it
      "import_failed"       another ImportError — a missing name, a circular import, a version
      "import_raised"       the module itself raised while importing (a named exception type)
      "unknown"             no error recorded: the cause is not known, so none is asserted
    """
    if "ModuleNotFoundError" in reason:
        return "missing_module"
    if "attempted relative import" in reason:
        return "no_package_context"
    if "ImportError" in reason:
        return "import_failed"
    if re.search(r"\b[A-Z]\w*: ", reason):
        return "import_raised"
    return "unknown"


def _load_fix_rows(reason: str, then: str) -> list[str]:
    """The ``· Fix`` rows for a load failure: one derivation (`load_failure_remedy`) for every verb."""
    first, second = {
        "missing_module": (_RUN_UNDER_INTERPRETER, "(detective regime names the one in use), then: "),
        "no_package_context": (
            "give its relative imports a parent: the module must sit inside a package",
            "an import root reaches (detective regime names the roots), or import its "
            "siblings absolutely; then: ",
        ),
        "import_failed": (
            "resolve the import the error names: a name the imported module lacks, a circular",
            "import, or another version of a dependency; then: ",
        ),
        "import_raised": (
            "fix the error the module raises while importing, in it or its import chain;",
            "no other interpreter changes it; then: ",
        ),
        "unknown": (
            "find why the module does not import under the interpreter in use",
            "(detective regime names it), then: ",
        ),
    }[load_failure_remedy(reason)]
    return [_row(_FIX_ROW, first), _row("", second + then)]


def _diagnose_action(
    scope, spec, entangled: bool, seams: int, universe: UniverseOptions | None = None
) -> list[str]:
    """Diagnose's ONE next action, in the report's row style.

    Priority IS the judgement: split before you pin. When both signals agree the function is
    more than one thing, `decompose` is the move even though behaviour is unpinned — it
    converges internally, and pinning the pieces afterwards is cheaper than pinning the tangle
    first and then splitting a suite you have to re-derive. Otherwise `converge`. The old report
    printed both and let the reader choose; two actions is a choice they have no basis to make.

    No derived input here, and that is not an omission: diagnose is read-only and works from a
    `ScopeMap`, which carries no witnesses — so there is nothing to batch. The command IS the
    whole action.

    Every command it prints is the verb under THIS run's universe (#115): a `diagnose --two-sign` that
    named `converge` bare sent the reader to measure the one-sign universe. They are assembled by
    `_carried_argv` and rendered by `_command_text`, never as a string, so a verb that cannot reproduce
    the universe is not printed (`None`).
    """
    fn = scope.function
    universe = universe if universe is not None else UniverseOptions()
    # The SHARED route, not a second reading of the same facts (R3). Diagnose carries neither an
    # expressibility verdict nor a sample signal — it never classifies survivors — so it supplies
    # the one observation it does have and lets the shared decision rank it.
    _block = measurement_block_route(bool(scope.load_failure), None, False)
    kind = diagnose_next_action(_block, entangled, seams, int(spec.unspecified_dof or 0))
    # The ledger's third outcome site (docs/INVOCATION_LEDGER.md §6) — no output, no branch, no
    # exit code changes; it records WHICH instruction diagnose gave.
    observe("outcome", "diagnose", kind)
    if kind == "fix_load":
        # Audit's words, deliberately: the same state reached from two commands must not arrive in
        # two dialects, or "you got fix_load twice" stops being one story for the reader and for the
        # ledger. Only the trailing re-run command differs, because that is the one thing that is
        # genuinely per-verb.
        reason = scope.load_failure or _MODULE_NOT_IMPORTED
        return [
            f"STOP:  the live original could not be loaded: {reason}",
            "",
            _row(_WHY_FIRST_ROW, "the module would not import, so nothing ran — the counts above"),
            _row("", "are blindness, not a result, and the unpinned behaviours are"),
            _row("", "unpinned because NOTHING could run, not because tests are absent."),
            _row("· Not converge", "it cannot write a test that runs either; on this target it"),
            _row("", "refuses with the same reason."),
            *_load_fix_rows(reason, _command_text(_carried_argv(universe, "diagnose", fn))),
        ]
    if kind == "decompose_first":
        return [
            f"DO THIS:  {_command_text(_carried_argv(universe, 'decompose', fn, '--apply'))}",
            "",
            _row("· Why", "Two signals agree this is more than one function."),
            _row("· Safety", "--apply writes ONLY if a generated suite proves the"),
            _row("", "behaviour survived. If it cannot, it says what it needs"),
            _row("", "and leaves your source untouched."),
        ]
    if kind == "close_the_gap":
        return [
            f"DO THIS:  {_command_text(_converge_rerun(universe, fn))}",
            "",
            _row("· Why", f"{spec.unspecified_dof} behaviour(s) have no test pinning them."),
            _row("· Writes", "test files, and wires them into pytest for you."),
        ]
    return [
        "DONE:  every behaviour this function makes is already pinned by a test.",
        "",
        _row(
            "· Optional next",
            f"{_command_text(_carried_argv(universe, 'audit', fn))}   # is the suite minimal?",
        ),
    ]


def _score(killed: int, total: int) -> str:
    """Mutation score as a whole-percent string; ``none_scored`` when no mutant was scored — the empty
    denominator's one spelling, from `validity.denominator_standing` (B-classes; it printed ``n/a``)."""
    from .validity import denominator_standing

    standing = denominator_standing(total)
    return f"{round(100 * killed / total)}%" if standing == "scored" else standing


def _input_template(param_names: tuple[str, ...] | None) -> str:
    """A visibly non-executable ``--input`` template shaped to the target's parameters.

    The user replaces each ``<name>`` slot with a literal to exercise the residual; the
    CLI parses the completed value and the AST builds the test.  Angle-bracket slots are a
    drafting aid, never a ``DO THIS`` command: only parser-validated concrete values may be
    rendered as executable guidance.

    A zero-parameter target gets NO skeleton (#8). Measured, `status()` — which accepts nothing
    — was handed ``--input "(<value>,)"`` two lines below a report printing ``Signature
    status()``. There is no literal that reaches a residual in a function with no inputs, so a
    pasteable recipe is a false hand-back: the reader supplies it, the parse fails or the value
    goes nowhere, and the residual is unchanged. Abstaining is the honest answer, and the caller
    renders the bare command.

    ``None`` still yields the generic placeholder: not-supplied is not the same fact as
    no-parameters, and only the latter licenses the abstention.
    """
    scope = parameter_scope(param_names)
    if scope == "none":
        return ""
    # `unknown` from the CODE (EP-G4), not from `not param_names`: truthiness is what fused None and
    # () in the first place. The `is None` beside it states the narrowing for the type checker; the
    # decision's `unknown` IS that case.
    if scope == "unknown" or param_names is None:
        return '--input "(<value>,)"'
    slots = ", ".join(f"<{n}>" for n in param_names)
    tail = "," if len(param_names) == 1 else ""
    return f'--input "({slots}{tail})"'


def _concise_diff(diff_summary: str) -> str:
    """Reduce a mutant's full before/after ``diff_summary`` to just the changed line(s).

    ``diff_summary`` is ``"- <whole original source>\\n+ <whole mutant source>"`` — its
    stable identity for `flag`, but a wall of text in a residual. Line-diff the two blocks
    and emit only the lines that actually differ, so the residual names the EXACT mutated
    branch the user must reach — not the entire function.
    """
    marker = "\n+ "
    if diff_summary.startswith("- ") and marker in diff_summary:
        idx = diff_summary.index(marker)
        orig_lines = diff_summary[2:idx].splitlines()
        mut_lines = diff_summary[idx + len(marker) :].splitlines()
        changed: list[str] = []
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=orig_lines, b=mut_lines).get_opcodes():
            if tag == "equal":
                continue
            changed += [f"- {ln.strip()}" for ln in orig_lines[i1:i2]]
            changed += [f"+ {ln.strip()}" for ln in mut_lines[j1:j2]]
        if changed:
            return "  ".join(changed)
    # Fallback: no parseable before/after — show the first non-empty line, truncated.
    first = next((ln.strip() for ln in diff_summary.splitlines() if ln.strip()), "")
    return marked_cut(first, 100)  # a cut is marked with what it dropped (#125, #89)


def _comparisons(src: str) -> list[tuple[str, type, str]]:
    """(left_src, op_class, right_src) for each single-operator comparison in a diff line,
    normalizing statement headers (`if …:` / `elif …:`) so the fragment parses on its own."""
    s = src.strip()
    if s.startswith("elif "):
        s = "if " + s[len("elif ") :]
    if s.endswith(":"):
        s += "\n    pass"
    try:
        tree = ast.parse(s)
    except SyntaxError:
        return []
    out: list[tuple[str, type, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            out.append((ast.unparse(node.left), type(node.ops[0]), ast.unparse(node.comparators[0])))
    return out


_ORDERING_OPS = (ast.Lt, ast.LtE, ast.Gt, ast.GtE)
# The ordering ops that hold when the operands are EQUAL. Two ordering comparisons differ at the
# equality edge iff exactly one of them is in here — i.e. iff the shift is strict↔non-strict.
# `<=`↔`>=` is a direction flip, not an edge shift: both are True at `==`, so they AGREE there and
# `left == right` is the one input that CANNOT distinguish them. Emitting the hint anyway asked
# for that input, got no progress, and re-derived the same ask from the same survivor — forever.
_HOLDS_AT_EQ = (ast.LtE, ast.GtE)


def _differs_at_eq(op: type, m_op: type) -> bool:
    """Do these two ordering comparisons disagree when their operands are EQUAL?

    THE rule behind every boundary hint, named so it can be tested and covered on its own. True
    iff exactly one side holds at the edge — i.e. iff the shift is strict↔non-strict. `<`→`<=`
    qualifies; `<=`→`>=` does NOT (both True at `==`), and neither does `<`→`>` (both False).
    """
    return op in _ORDERING_OPS and m_op in _ORDERING_OPS and (op in _HOLDS_AT_EQ) != (m_op in _HOLDS_AT_EQ)


def _difference_region(op: type, m_op: type, left: str, right: str) -> str | None:
    """The relation an input must satisfy for the original and mutated comparison to DISAGREE —
    the region a distinguishing witness must land in, else None when no rule names it.

    `_differs_at_eq` covers the strict↔non-strict shifts, where the region is exactly the
    equality edge. It is NOT the whole table: a non-strict ordering collapsed to bare equality
    (`>=` → `==`) AGREES at the edge — both hold — and differs exactly on the strict side the
    mutation cut off, so `quantity >= 50` vs `quantity == 50` is distinguished only where
    `quantity > 50`. Hinting the edge there (or hinting nothing, the prior behavior) sent the
    search to the one region that cannot answer, and the mutant read "candidate-equivalent"
    while a one-past-the-edge input kills it.
    """
    if _differs_at_eq(op, m_op):
        return f"{left} == {right}"
    pair = {op, m_op}
    if pair == {ast.GtE, ast.Eq}:
        return f"{left} > {right}"
    if pair == {ast.LtE, ast.Eq}:
        return f"{left} < {right}"
    # A STRICT ordering against bare equality (`>` ↔ `==`) disagrees AT the edge: the strict
    # form is False there, the equality True.
    if pair in ({ast.Gt, ast.Eq}, {ast.Lt, ast.Eq}):
        return f"{left} == {right}"
    return None


# Column width for a grouped survivor's mutated statement. Sized so the count and category
# breakdown still land inside the 78-col rule the report is ruled to.
_STMT_W = 46


def _mutated_stmt(diff_summary: str) -> str:
    """The ORIGINAL statement a mutant changed — the grouping key for a survivor list.

    Survivors cluster hard by statement (one guard clause spawns a dozen), so this is the axis
    that turns a per-mutant wall into a per-branch summary. Falls back to `_concise_diff` when
    the mutation is a pure insertion with no original line to name.
    """
    marker = "\n+ "
    if diff_summary.startswith("- ") and marker in diff_summary:
        idx = diff_summary.index(marker)
        orig_lines = diff_summary[2:idx].splitlines()
        mut_lines = diff_summary[idx + len(marker) :].splitlines()
        changed: list[str] = []
        for tag, i1, i2, _j1, _j2 in difflib.SequenceMatcher(a=orig_lines, b=mut_lines).get_opcodes():
            if tag != "equal":
                changed += [ln.strip() for ln in orig_lines[i1:i2]]
        if changed:
            return "  ".join(changed)
    return _concise_diff(diff_summary)


def _contradicted_flag_sentence(v) -> str:
    """The sentence that says a recorded ``equivalent`` flag is contradicted, and by what (D#110): the
    flag stays on disk, ignored, and the mutant is in the state its observation gives it."""
    from .equivalence import verdict_distinction

    return (
        f"flagged equivalent, but CONTRADICTED — {verdict_distinction(v)[1]}; the flag is kept on record "
        "and ignored (an execution outranks a judgement)"
    )


def _contradicted_flag_lines(rep) -> list[str]:
    """One line per mutant whose ``equivalent`` flag is contradicted (D#110), for the report and the
    survivor block — from the verdicts, the one place the fact is carried."""
    verdicts = list(rep.contradicted_flags) if rep is not None else []
    if not verdicts:
        return []
    return [
        f"  ⚠ flag contradicted ({len(verdicts)}) — a recorded `equivalent` flag does not hold; the "
        "mutant is NOT flagged-equivalent:",
        *(f"    → mutant {v.mutant_id}: {_contradicted_flag_sentence(v)}" for v in verdicts),
    ]


def _survivor_lines(verdicts, verbose: bool, param_names: tuple[str, ...] | None = None) -> list[str]:
    """One survivor block — per-mutant under `verbose`, grouped by mutated statement otherwise.

    The grouped form keeps the BOUNDARY hints (the only actionable part) and drops the ids and
    diffs, which is what makes a 200-line function's residual readable. The ids are never lost:
    the written report always renders verbose, and `--verbose` reproduces it on the terminal.
    """
    out: list[str] = []
    if verbose:
        for v in verdicts:
            out.append(f"    → mutant {v.mutant_id} [{v.category}]: {_concise_diff(v.diff_summary)}")
            if v.category == "BOUNDARY" and (hint := _boundary_hint(v.diff_summary, param_names)):
                out.append(f"        ↳ {hint}")
            if v.crash_only and not v.suite_detected and v.crash_witness is not None:
                # The fact that decides the next action: this survivor is invisible to the
                # current suite, and here is the input that exposes it — spelled so it parses (#78).
                args = _call_args_source(v.crash_witness.args)
                out.append(f"        ↳ reached by no current test — crash witness: f({args})")
            if v.crash_only and v.suite_detected:
                # D#110: its own state, named with the test that detects it. The search may or may not
                # have an input of its own that crashes it; say which, so "no input" is never implied.
                where = f"the test {v.detecting_test}" if v.detecting_test else "a current test"
                tail = (
                    ""
                    if v.crash_witness is not None
                    else " (no input the search tried crashes it — the suite's own run is the observation)"
                )
                out.append(f"        ↳ detected by crash: {where} fails under it{tail}")
            if v.flag_contradicted_by:
                out.append(f"        ⚠ {_contradicted_flag_sentence(v)}")
        return out
    groups: dict[str, list] = {}
    for v in verdicts:
        groups.setdefault(_mutated_stmt(v.diff_summary), []).append(v)
    for stmt, vs in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        counts: dict[str, int] = {}
        for v in vs:
            counts[v.category] = counts.get(v.category, 0) + 1
        cats = ", ".join(f"{n} {c}" for c, n in sorted(counts.items()))
        shown = stmt if len(stmt) <= _STMT_W else stmt[: _STMT_W - 1] + "…"
        out.append(f"    {shown:<{_STMT_W}}  {len(vs):>3}   ({cats})")
        hints: list[str] = []
        internal: list[str] = []
        for v in vs:
            if v.category == "BOUNDARY" and (h := _boundary_hint(v.diff_summary, param_names)):
                if _is_internal_hint(h):
                    if h not in internal:
                        internal.append(h)
                elif (rel := _hint_relation(h)) not in hints:
                    hints.append(rel)
        out += [f"        ↳ distinguish at the boundary — supply an input {r}" for r in hints]
        out += [f"        ↳ {h}" for h in internal]
    out.append("    (--verbose for each mutant's id and diff)")
    return out


def parameter_scope(param_names: tuple[str, ...] | None) -> str:
    """Whether a parameter list can classify a name at all (#8, pure — pinned).

    ``None`` AND ``()`` MEAN OPPOSITE THINGS HERE and three call sites fused them with
    ``param_names or None``. An empty tuple is a FACT — this function takes no parameters — and
    it is the strongest possible evidence that a comparison over named locals is an internal
    condition, because there is no parameter it could be. ``or None`` turned that fact into "not
    supplied", which is the one value that skips both #8 guards and restores the pre-#8
    rendering. So the case where abstention is most certainly correct was the case that got the
    confident answer: "supply an input where risk > 4" for a function that accepts no input.

    This is the cannot-determine / determined-false conflation, and truthiness is what hides it:
    `()` and `None` are both falsy, so the collapse reads as a harmless normalisation.

    ``unknown`` — not supplied; no classification is possible and the historical rendering stands.
    ``none``    — the function has no parameters; no predicate over parameters can exist, so a
                  named comparison is necessarily internal.
    ``known``   — at least one parameter; the operands can be classified against it.
    """
    if param_names is None:
        return "unknown"
    if not param_names:
        return "none"
    return "known"


def _boundary_hint(diff_summary: str, param_names: tuple[str, ...] | None = None) -> str | None:
    """For a BOUNDARY mutant — an operator shift on a comparison — name the region a
    distinguishing input must land in: the equality edge for strict↔non-strict shifts, the
    cut-off strict side for non-strict→`==` collapses (see `_difference_region` for the table).
    The relation comes WITH its real operands, not as a generic template (BOUNDARY is
    oracle-light, not oracle-free). Recovers the operands by matching the comparison whose
    operator changed between original and mutant; None if no rule names the region.

    Issue #8 — the residual's TYPE must survive to the reader. When ``param_names`` is given
    and the comparison reads a name that is NOT a parameter (``risk > 4`` over a derived
    local), the region is an INTERNAL condition: presenting it as a direct input requirement
    hands the reader a predicate no call satisfies literally, with the dominating path
    conditions silently dropped. Those render as an explicit internal-condition line — the
    certified abstention — instead of ``supply an input where …``. With ``param_names=None``
    the classification is unavailable and the historical rendering stands.

    The sentence is rendered from `_boundary_finding`'s code and region (D1b §3): one derivation, so
    the decision record can carry the region itself and never has to read it back out of this text.
    """
    finding = _boundary_finding(diff_summary, param_names)
    if finding is None:
        return None
    return _boundary_hint_text(*finding)


def _boundary_hint_text(code: str, region: str) -> str:
    """The sentence `_boundary_hint` prints for one `_boundary_finding` — its three wordings, and no
    other place says them."""
    if code == "internal_derived":
        return (
            f"internal condition `{region}` decides this — not a direct input "
            "constraint; Detective could not derive a verified call from the "
            "parameters"
        )
    if code == "internal_flow":
        return (
            f"internal condition `{region}` sits behind enclosing control "
            "flow — the relation alone is not path-complete; supply a call "
            "that reaches this comparison and lands on the edge"
        )
    return f"distinguish at the boundary — supply an input where {region}"


def _boundary_finding(
    diff_summary: str, param_names: tuple[str, ...] | None = None
) -> tuple[str, str] | None:
    """``(code, region)`` for a BOUNDARY mutant, or None when no rule names the region — the derivation
    `_boundary_hint` renders (D1b §3).

    ``region`` is the relation the original and the mutated comparison disagree on, as Python source
    (``risk == 4``), exactly as `_difference_region` derives it. ``code`` says what kind of ask it is:

      "edge"              the comparison reads parameters only and is evaluated on every call: the
                          region IS a direct input requirement
      "internal_derived"  it reads a name that is not a parameter (a derived local): no direct input
                          constraint is derivable
      "internal_flow"     its operands are parameters but it sits behind enclosing control flow, so the
                          relation alone is not path-complete

    The two ``internal_*`` codes are the internal conditions `_is_internal_hint` recognises in the
    rendered sentence; the code is the same fact without reading the sentence back.
    """
    # diff_summary is '- <whole original>\n+ <whole mutant>'; block-diff it (as _concise_diff
    # does) to isolate the lines that actually changed, then find the comparison whose operator
    # shifted — not the def line the raw prefixes would otherwise pick up.
    marker = "\n+ "
    if not (diff_summary.startswith("- ") and marker in diff_summary):
        return None
    idx = diff_summary.index(marker)
    orig_lines = diff_summary[2:idx].splitlines()
    mut_lines = diff_summary[idx + len(marker) :].splitlines()
    o_changed: list[str] = []
    m_changed: list[str] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=orig_lines, b=mut_lines).get_opcodes():
        if tag == "equal":
            continue
        o_changed += orig_lines[i1:i2]
        m_changed += mut_lines[j1:j2]
    m_cmps = [c for ln in m_changed for c in _comparisons(ln)]
    for ln in o_changed:
        for left, op, right in _comparisons(ln):
            for m_left, m_op, m_right in m_cmps:
                if (
                    m_left == left
                    and m_right == right
                    and (region := _difference_region(op, m_op, left, right))
                ):
                    _scope = parameter_scope(param_names)
                    # `none` short-circuits: with no parameters there is nothing for
                    # `_params_only` to match, and saying so directly keeps the reason legible.
                    if _scope == "none" or (
                        _scope == "known" and not _params_only(left, right, param_names or ())
                    ):
                        return "internal_derived", region
                    # Review finding 3: operands being parameters does not make the
                    # region path-complete — `weight == 10` beneath `if enabled:` is a
                    # recipe that silently omits `enabled`. Until control-dependence is
                    # derived, a dominated comparison abstains; only one this analysis
                    # PROVES unconditionally evaluated keeps the actionable form.
                    if _scope == "known" and not _always_evaluated("\n".join(orig_lines), left, op, right):
                        return "internal_flow", region
                    return "edge", region
    return None


def _always_evaluated(orig_src: str, left: str, op: type, right: str) -> bool:
    """True only when the matched comparison PROVABLY evaluates on every call — no
    enclosing branch, loop body, short-circuit position, ternary arm, try, match, or
    nested scope decides whether it runs, and no SEQUENTIAL PREDECESSOR can divert
    control before it (issue #8, second round: an earlier ``if enabled: return False``
    is a control-flow predecessor, not an ancestor, and an ancestors-only check called
    the final ``return weight > 10`` unconditional). Anything unparseable or
    unlocatable is False: the promotable form is a claim, and a claim this cannot
    verify abstains."""
    try:
        tree = ast.parse(textwrap.dedent(orig_src))
    except SyntaxError:
        return False
    if not tree.body or not isinstance(tree.body[0], (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    fn = tree.body[0]
    target: ast.Compare | None = None
    for node in ast.walk(fn):
        if (
            isinstance(node, ast.Compare)
            and len(node.ops) == 1
            and type(node.ops[0]) is op
            and ast.unparse(node.left) == left
            and ast.unparse(node.comparators[0]) == right
        ):
            target = node
            break
    if target is None:
        return False

    def path_to(node: ast.AST) -> list[ast.AST] | None:
        if node is target:
            return [node]
        for child in ast.iter_child_nodes(node):
            sub = path_to(child)
            if sub is not None:
                return [node, *sub]
        return None

    path = path_to(fn)
    if path is None:
        return False
    for parent, child in zip(path, path[1:], strict=False):
        if isinstance(child, ast.stmt) and not _predecessors_fall_through(parent, child):
            return False
        if parent is fn:
            continue
        if isinstance(parent, (ast.If, ast.While)):
            if child is not parent.test:
                return False
        elif isinstance(parent, (ast.For, ast.AsyncFor)):
            if child is not parent.iter:
                return False
        elif isinstance(parent, ast.IfExp):
            if child is not parent.test:
                return False
        elif isinstance(parent, ast.BoolOp):
            if child is not parent.values[0]:  # only the first operand always evaluates
                return False
        elif isinstance(
            parent,
            (
                ast.Try,
                ast.ExceptHandler,
                ast.Match,
                ast.ListComp,
                ast.SetComp,
                ast.DictComp,
                ast.GeneratorExp,
                ast.Lambda,
                ast.FunctionDef,
                ast.AsyncFunctionDef,
                ast.ClassDef,
            ),
        ):
            return False
    return True


def _predecessors_fall_through(parent: ast.AST, child: ast.stmt) -> bool:
    """True when every statement BEFORE ``child`` in its suite provably falls through
    to it. A predecessor that contains a return/raise anywhere (a conditional early
    exit included), an unbounded ``while``, or control routing this analysis does not
    model (``try``/``match``) may prevent the comparison from ever running — the
    promoted recipe would then name an input the function never tests."""
    for field in ("body", "orelse", "finalbody"):
        suite = getattr(parent, field, None)
        if isinstance(suite, list) and child in suite:
            return all(not _may_divert(prior) for prior in suite[: suite.index(child)])
    return True  # child is not in a statement suite of parent (it is a test/iter expr)


def _may_divert(node: ast.AST) -> bool:
    """Can executing ``node`` route control away from the statement after it?
    Return/raise anywhere within (a CONDITIONAL early exit counts — "may", not
    "must"), an unbounded ``while``, or ``try``/``match`` routing this analysis does
    not model. Nested function/class/lambda scopes are not descended: their
    ``return`` belongs to them, not to the enclosing flow."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
        return False
    if isinstance(node, (ast.Return, ast.Raise, ast.Break, ast.Continue, ast.While, ast.Try, ast.Match)):
        return True
    if hasattr(ast, "TryStar") and isinstance(node, ast.TryStar):
        return True
    return any(_may_divert(child) for child in ast.iter_child_nodes(node))


def _params_only(left: str, right: str, param_names: tuple[str, ...]) -> bool:
    """True when every name the comparison reads is a function parameter — the one case
    where ``supply an input where {region}`` is literally satisfiable by a call. A derived
    local in either operand makes the region an internal condition instead."""
    for src in (left, right):
        try:
            tree = ast.parse(src, mode="eval")
        except SyntaxError:
            return False
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id not in param_names:
                return False
    return True


def _is_internal_hint(hint: str) -> bool:
    """Classify a rendered `_boundary_hint` line without re-deriving it."""
    return hint.startswith("internal condition ")


def _target_lines(signature: str) -> list[str]:
    """The residual's ``target:`` signature line, plus a one-line legend when any
    parameter type was inferred from call sites (rendered ``p: ~Type``) rather than
    declared — so the ``~`` marker is never unexplained."""
    if not signature:
        return []
    lines = [f"      target:  {signature}"]
    if "~" in signature:
        lines.append("      note:    ~Type = inferred from call sites (param un-annotated), approximate")
    return lines


def _interactive_stderr() -> bool:
    """True when stderr is a terminal a ``\\r`` can redraw.

    Both progress reporters below overwrite ONE line in place. That is right at a terminal
    and wrong everywhere else: a pipe, a CI log, or an agent capturing the run keeps every
    carriage return, so a long profile arrives as one multi-kilobyte line with `\\r` buried
    in it and no way to read the phases apart. It reads as a run that printed nothing —
    which is exactly the "looks hung" failure these reporters exist to fix, reintroduced one
    layer down. Off-terminal they keep the same INFORMATION and drop only the redraw: one
    complete line per phase, in order, greppable.

    Anything other than a real terminal answers False, including a stderr that has been
    replaced or closed — a progress indicator must never be the thing that ends a run.
    """
    import sys

    try:
        return bool(sys.stderr.isatty())
    # BLE001: detached//closed/substituted stderr is simply not a tty
    except Exception:  # noqa: BLE001
        return False


def eta_seconds(done: int, total: int, elapsed_ms: float, anchor_done: int, anchor_ms: float) -> float | None:
    """Seconds remaining, computed from the rate SINCE an anchor — or None when too few to be honest.

    The naive ``elapsed / done`` extrapolates the FIXED warm-up (import, harness setup, the cold first
    mutant) across the whole run, so mutant #1 quoted a 23× overshoot (issue #53). The anchor is the
    first observed frame with ``done >= 1``; measuring the rate from there excludes that warm-up. Fewer
    than 2 samples PAST the anchor (i.e. < ~3 mutants seen) returns None so the caller prints
    ``estimating…`` rather than a wild number — the estimate lands only once it is grounded."""
    past = done - anchor_done
    if past < 2 or done >= total:
        return None
    per_ms = (elapsed_ms - anchor_ms) / past
    return max(0.0, (total - done) * per_ms / 1000.0)


def rate_label(done: int, elapsed_ms: float) -> str:
    """A legible throughput label. Below 1/s, ``done/secs`` rounds to a useless ``0/s`` (issue #53) —
    a 28-mutant run in 422s is ``0/s`` but ``15.1s/mutant``. So flip the unit under 1/s to the one
    that carries the number; at or above 1/s the per-second rate reads fine."""
    secs = elapsed_ms / 1000.0
    if secs <= 0 or done <= 0:
        return "…"
    rate = done / secs
    return f"{rate:.1f}/s" if rate >= 1.0 else f"{secs / done:.1f}s/mutant"


def _print_tier0_static(file: str, function: str, project_root: str) -> None:
    """Stream TIER 0 — the AST-only static read — the instant the file parses (issue #52).

    audit's cost is tiered (static ~0s · traced · mutation) but only the final tier was ever shown, so
    a first-time user faced a dead terminal for minutes. This prints the cheapest tier immediately: the
    same parsimony lenses `parsimony`/`--plan` use, carrying their own warrant (``static · proves
    nothing``) so it can never be mistaken for the mutation verdict below. Best-effort, to stderr (the
    result/--json owns stdout); a courtesy that must never fail the audit."""
    import sys

    try:
        from .engine import _resolve
        from .parsimony_map import read_function

        root = os.path.abspath(project_root)
        full = file if os.path.isabs(file) else os.path.join(root, file)
        with open(full, encoding="utf-8") as fh:
            _qn, node = _resolve(ast.parse(fh.read()), function)
        if node is None:
            return
        read = read_function(node, function)
        detail = read.detail if read.detail else "no static smell"
        sys.stderr.write(f"  … {function}: static · {detail} · proves nothing (advisory)\n")
        sys.stderr.flush()
    # BLE001: tier 0 is a courtesy; the audit stands without it
    except Exception:  # noqa: BLE001
        return


@dataclass
class _ProgressState:
    """Mutable frame state for the two streaming progress reporters.

    Both reporters kept this as a dict literal, and the dicts were heterogeneous — `int`, `float`
    and `bool` under one inferred value type — so `anchor_done` typed as `int | float` and every
    read of it was an untyped bag lookup. `ty` caught it where the bag met a signature
    (`eta_seconds(..., anchor_done: int, ...)`); nothing else could, because a dict lookup answers
    every question you ask it.

    Shared rather than duplicated because THE TWO REPORTERS ARE NOT THE SAME FUNCTION and looked
    like it — one spelled the opener flag `opened`, the other `started`, for the identical concept.
    That is the lookalike-closure shape this repo has already paid for once: two definitions that
    read as one, diverging silently. One declared shape makes the sameness checkable instead of
    apparent.
    """

    last_ms: float = -1e9
    anchor_done: int = 0
    anchor_ms: float = 0.0
    opened: bool = False


def _stream_trace_progress(label: str):
    """Live progress for the TRACED BASELINE pass — the phase that runs BEFORE the first mutant.

    `_stream_progress` below already fixed "looks hung" for the mutation loop; this is the same
    fix one phase earlier, and it is the phase that actually dominates a big suite's wall clock
    (89% of it, measured — see Wesker's `trace_suite`). Because it runs first, a silent trace means
    the mutation reporter has not printed even once, so the whole run looks dead from the outside:
    zero output at 99% CPU, indistinguishable from a crash. Same stderr + in-place + throttle as
    the mutation reporter, so the two phases read as one continuous stream.
    """
    import sys

    live = _interactive_stderr()
    lead = "\r  … " if live else "  … "
    pad = "   " if live else ""
    state = _ProgressState()

    def cb(done: int, total: int, elapsed_ms: float) -> None:
        if not state.opened:
            # Say the wait is coming BEFORE it happens: on a big suite the trace dominates the wall
            # clock and used to print nothing until it finished, indistinguishable from a hang (#53).
            state.opened = True
            sys.stderr.write(f"{lead}{label}: tracing {total} function-routed tests{pad}\n")
            sys.stderr.flush()
        if done >= 1 and state.anchor_done == 0:
            state.anchor_done, state.anchor_ms = done, elapsed_ms  # exclude warm-up from the ETA
        if 0 < done < total:
            # Off-terminal there is no line to redraw, so intermediate frames are noise the
            # final line already summarises. On one, throttle to ~5 updates/sec.
            if not live or elapsed_ms - state.last_ms < 200.0:
                return
        state.last_ms = elapsed_ms
        secs = elapsed_ms / 1000.0
        if done >= total:
            sys.stderr.write(f"{lead}{label}: baseline traced · {total} tests · {secs:.1f}s{pad}\n")
            # A target-first run may invoke the SAME callback for a candidate seed and, only if a
            # gap remains, a widened unknown batch. Reset at the phase boundary so the second batch
            # gets its own opener/ETA instead of following a mutant "done" line in silence.
            state.opened = False
            state.anchor_done = 0
            state.anchor_ms = 0.0
            state.last_ms = -1e9
        else:
            eta = eta_seconds(done, total, elapsed_ms, state.anchor_done, state.anchor_ms)
            eta_str = f"~{eta:.0f}s" if eta is not None else "estimating…"
            sys.stderr.write(f"{lead}{label}: tracing baseline {done}/{total} tests · ETA {eta_str}{pad}")
        sys.stderr.flush()

    return cb


def _stream_progress(label: str):
    """A throttled progress callback that streams live mutation progress to STDERR, in
    place — so a long profile never 'looks hung' (fix for the whole-file audit that ran
    5 min with zero output). stderr keeps stdout clean for the result / --json.

    Telemetry sources, stated honestly:
      * live ETA/rate = MEASURED this run — remaining × mean-per-mutant-time-so-far — so it
        reflects the ACTUAL machine (cores, load), self-calibrating within ~1s. No hardware
        model, no a-priori assumption.
      * upfront estimate = this machine's OWN recent per-mutant throughput (a rolling EMA
        cached in ~/.detective/telemetry.json), so before the first mutant you see a grounded
        ``est ~Xs (this machine)``. First-ever run says 'calibrating' (no prior data — honest).
      * final line = the reported post-process telemetry (total mutants, elapsed) and updates
        the cache.
    """
    import sys

    live = _interactive_stderr()
    lead = "\r  … " if live else "  … "
    pad = "   " if live else ""
    prior_ms = _read_per_mutant_ms()
    state = _ProgressState()

    def cb(done: int, total: int, elapsed_ms: float) -> None:
        if not state.opened:
            state.opened = True
            # The opener exists to say "something is happening" before the first mutant
            # lands. Off-terminal nothing is waiting on it and the completion line carries
            # the same numbers, so it is a duplicate rather than reassurance.
            if live:
                if prior_ms and total:
                    est = total * prior_ms / 1000.0
                    rate_note = "(this machine's recent rate)"
                    sys.stderr.write(f"{lead}{label}: 0/{total} mutants · est ~{est:.1f}s {rate_note}{pad}")
                else:
                    sys.stderr.write(f"{lead}{label}: 0/{total} mutants · calibrating this machine…{pad}")
                sys.stderr.flush()
        # EVERY pass, not just the first. This guard used to sit inside the `started` block, so
        # it protected the opening pass and nothing after it: converge reuses ONE callback across
        # its re-profiles, and from the second pass on a `done=0` frame fell through to the ETA
        # branch below. On a terminal `\r` hid it; off one there is no line to redraw, so it
        # printed `0/207 mutants · 0/s · ETA 0.0s` immediately followed by the completion line —
        # two frames welded into one, which is what every CI log of a converge looked like.
        if done == 0:
            return
        if 0 < done < total:
            if live:
                if elapsed_ms - state.last_ms < 200.0:
                    return  # throttle to ~5 updates/sec on a terminal
            # Off-terminal there is no line to redraw, so this used to be
            # first + last ONLY — a 20-minute mutant loop on a heavy-import
            # target wrote NOTHING to a tee'd log, and "running" vs "hung"
            # was decidable only by ps (issue #19). Emit a newline-terminated
            # heartbeat instead, throttled hard so CI logs stay bounded.
            elif elapsed_ms - state.last_ms < 15_000.0:
                return
        if state.anchor_done == 0:
            state.anchor_done, state.anchor_ms = done, elapsed_ms  # exclude warm-up from the ETA
        state.last_ms = elapsed_ms
        secs = elapsed_ms / 1000.0
        rate_str = rate_label(done, elapsed_ms)  # legible below 1/s (s/mutant), not a rounded 0/s
        if done >= total:
            if total:
                _update_per_mutant_ms(elapsed_ms / total)  # learn this machine's throughput
            sys.stderr.write(f"{lead}{label}: {done}/{total} mutants · {rate_str} · done in {secs:.1f}s\n")
        else:
            eta = eta_seconds(done, total, elapsed_ms, state.anchor_done, state.anchor_ms)
            eta_str = f"~{eta:.0f}s" if eta is not None else "estimating…"
            tail = f"{pad}" if live else " (heartbeat)\n"
            sys.stderr.write(f"{lead}{label}: {done}/{total} mutants · {rate_str} · ETA {eta_str}{tail}")
        sys.stderr.flush()

    return cb


def _notify_stderr(msg: str) -> None:
    """Stream converge's live phase narrative — one clean line per phase (survivors
    found, tests written, kills, finalize/classify) — to STDERR, so a long multi-pass
    run is legible as it runs instead of a silent monolith. STDERR keeps STDOUT clean
    for the result / --json; the line is newline-terminated so it never clobbers the
    in-place per-mutant progress line (which finalizes each pass with a newline)."""
    import sys

    sys.stderr.write(f"  ▸ {msg}\n")
    sys.stderr.flush()


def _telemetry_cache_path() -> str:
    return os.path.join(os.path.expanduser("~"), _STATE_DIR, "telemetry.json")


def _read_per_mutant_ms() -> float | None:
    """This machine's recent per-mutant evaluation cost (ms), or None if never measured.
    Machine-local (throughput depends on the box, not the project), so it lives under ~/."""
    import json

    try:
        with open(_telemetry_cache_path(), encoding="utf-8") as fh:
            val = float(json.load(fh).get("per_mutant_ms", 0.0))
        return val or None
    except (OSError, ValueError, TypeError, KeyError):
        return None


def _update_per_mutant_ms(observed_ms: float) -> None:
    """Fold this run's measured per-mutant cost into a rolling EMA, so the upfront estimate
    tracks the machine's throughput without one anomalous run dominating. Best-effort."""
    import json

    prior = _read_per_mutant_ms()
    value = observed_ms if prior is None else 0.7 * prior + 0.3 * observed_ms
    path = _telemetry_cache_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        from .atomic_store import atomic_write_text

        atomic_write_text(path, json.dumps({"per_mutant_ms": round(value, 3)}))  # EP-A4
    except OSError:
        pass


# Why the boundary-probe pass did not run, per `engine.boundary_probe_gate` code (#71) — the clause a
# reader needs to judge a candidate-equivalent that was never probed.
_UNPROBED_BECAUSE: dict[str, str] = {
    "skip_effects": "the target escapes the process, so Detective fabricates no input for it",
    "skip_inexpressible": "a parameter has no --input literal form",
    "skip_wall": "the aggregate deadline ran out first",
    "skip_no_residual": "nothing was left to probe",
}


def _probe_status_line(boundary_probe: str, probes: int) -> str:
    """One line under the candidate-equivalent header: were these survivors boundary-probed (#71)?
    "no distinguishing input in N tried" is a fact about a search; this says which search."""
    if boundary_probe == "run":
        return (
            f"      boundary-probed: {probes} further probe input(s) — both sides of every edge, the None of "
            "every Optional — distinguished none of these"
        )
    because = _UNPROBED_BECAUSE.get(boundary_probe, "this engine did not run the boundary probe")
    return (
        f"      NOT boundary-probed ({because}) — they may be search budget, not equivalence: probe the "
        "edges below with --input before you `flag`"
    )


_HISTORY_CODES = ("second_call_pair", "needs_second_call")


def _identical_row(count: int) -> str:
    """The terse row for mutants that ARE the original (D#142 item 2): equivalent by identity, so there is
    no proof to owe and nothing to `flag`. Its own row, never `unproven-equiv`."""
    return _row(
        "· identical",
        f"{count} — the mutant's source equals your function's (equivalent by identity): a proven "
        "equivalence, never a condition on the certificate; nothing to prove, nothing to `flag`",
    )


def _identical_report_lines(identical) -> list[str]:
    """The full report's block for mutants identical to the original (D#142 item 2). Wesker should not
    generate them (Wesker #53); until it stops, naming them for what they are is the page's duty."""
    cats = ", ".join(sorted({v.category for v in identical}))
    lines = [
        f"  identical to the original ({len(identical)}: {cats}) — the mutant's source equals your "
        "function's, so it is equivalent BY IDENTITY: no distinguishing input exists, none is owed, and "
        "`flag` is not offered:"
    ]
    lines += [f"    → mutant {v.mutant_id} [{v.category}]: (no textual change)" for v in identical]
    return lines


def _history_row(count: int, with_pair: int) -> str:
    """The terse row for history-dependent survivors (D#140 item 1): a stale return, killed only by a
    second call whose result differs. It names whether converge holds the two inputs."""
    if with_pair == count:
        what = "converge holds two inputs with different results — one test calling both kills them"
    else:
        what = "needs a second call whose result differs (converge takes two --input values that differ)"
    return _row("· history-dep", f"{count} — a stale return, killed only by a second call; {what}")


def _history_report_lines(history, signature: str, param_names: tuple[str, ...]) -> list[str]:
    """The full report's block for history-dependent survivors (D#140 item 1). Each mutant answers a call
    with the previous call's result, so no single input distinguishes it; the repair is ONE test that
    calls the function twice on inputs with different results. `flag` is not offered: the function is
    not known to return one value."""
    cats = ", ".join(sorted({v.category for v in history}))
    lines = [
        f"  history-dependent — retained, NOT a candidate for `flag` ({len(history)}: {cats}): a stale "
        "return answers each call with the previous call's result, so no single input tells it from "
        "your function. It needs a SECOND call, in the same test, whose result differs from the first:"
    ]
    for v in history:
        lines.append(
            f"    → mutant {v.mutant_id} [{v.category}]: stale return (each call answers with the "
            "previous call's result)"
        )
        if v.history == "second_call_pair" and v.history_pair is not None:
            first, second = v.history_pair
            lines.append(
                f"      kill: one test calling f({_call_args_source(first.args)}) then "
                f"f({_call_args_source(second.args)}) and asserting {first.original} then {second.original}"
            )
    if any(v.history == "needs_second_call" for v in history):
        template = _input_template(param_names)
        lines.append(
            "      to KILL: supply two inputs whose results differ"
            + (f", e.g. {template} twice with different values" if template else "")
            + "; converge calls them in one test"
        )
        lines += _target_lines(signature)
    return lines


def _format_survivor_report(
    rep,
    signature: str = "",
    param_names: tuple[str, ...] = (),
    verbose: bool = True,
    structural_difficulty: str = "",
    *,
    flag_offered: bool = True,
) -> list[str]:
    """Render the grounded disposition of every leftover survivor: equivalent
    (retained), killable (a suggested test, NOT auto-applied), or uncertain.

    For candidate-equivalent survivors — the Zone-2 residual — emit a PRECISE,
    copy-pasteable hand-back: the surviving mutant id + category + what it changed, the
    target's signature, and the exact ``--input`` skeleton to supply to reach the branch
    and kill it. A user should never have to guess the input from prose.

    ``verbose`` renders every mutant's id and diff; without it the survivors group by mutated
    statement. The written report always passes True — a file has no scrolling cost, and the ids
    `flag` needs must stay somewhere stable.

    Crash-only-distinguishable survivors render as their OWN class with no ``--input`` ask: an
    input already distinguishes them, so asking for one is unsatisfiable by construction.
    """
    if rep is None:
        return []
    lines: list[str] = []
    # Two classes, because they take different actions and only one of them is a request.
    crash_only = [v for v in rep.equivalent if v.crash_only]
    unproven = [
        v for v in rep.equivalent if not v.crash_only and v.history not in _HISTORY_CODES and not v.identical
    ]
    history = [v for v in rep.equivalent if not v.crash_only and v.history in _HISTORY_CODES]
    identical = [v for v in rep.equivalent if not v.crash_only and v.identical]
    divergent = list(rep.step_budget_divergent)
    if (unproven or history) and not rep.killable and not rep.unclassified and not divergent:
        lines.append(
            "  ✓ every killable mutant killed — remaining survivors have no distinguishing "
            "input (candidate-equivalent, NOT proven)"
            if unproven
            else "  ✓ every single-input mutant killed — what remains needs a second call (below)"
        )
    if unproven:
        cats = ", ".join(sorted({v.category for v in unproven}))
        tried = unproven[0].searched
        # `flag` is named only where it can reproduce the run's universe (#115); otherwise the report's
        # flag line says why it is not offered, and this sentence must not contradict it.
        or_flag = " (or `flag` what you can PROVE equivalent)" if flag_offered else ""
        lines.append(
            f"  candidate-equivalent — retained, UNPROVEN ({len(unproven)}: {cats}); "
            f"no distinguishing input in {tried} tried. To KILL: supply an input reaching a "
            f"mutated branch below{or_flag}:"
            if _takes_arguments(rep)
            # D#140: no input exists to supply; the one call was run.
            else f"  candidate-equivalent — retained, UNPROVEN ({len(unproven)}: {cats}); the function takes "
            f"no arguments, so its one call is every input there is and none can be supplied{or_flag}:"
        )
        lines.append(
            _probe_status_line(getattr(rep, "boundary_probe", ""), getattr(rep, "boundary_probes", 0))
        )
        # NOT `param_names or None` (#8): an empty tuple means 'no parameters', a fact that makes
        # abstention certain — collapsing it to None restored the unguarded rendering.
        lines += _survivor_lines(unproven, verbose, param_names)
        lines += _target_lines(signature)
        # A zero-parameter target has no slots to fill, so "supply:" would head an empty
        # recipe and instruct the reader to do something impossible (#8).
        if _tmpl := _input_template(param_names):
            lines.append(f"      template: {_tmpl}   # replace every <...> slot before running")
    if history:
        lines += _history_report_lines(history, signature, param_names)
    if identical:
        lines += _identical_report_lines(identical)
    if crash_only:
        cats = ", ".join(sorted({v.category for v in crash_only}))
        n_det, n_undet = crash_only_status(crash_only)
        head = (
            f"  crash class ({len(crash_only)}: {cats}) — the mutant RAISES where the original returns: "
            "an observed difference whose value is still open, so no return-value assertion pins it yet."
        )
        # The detection claim is made per mutant, from the profile — not assumed for the
        # bucket. The old single sentence said "your suite already detects them" for ALL of
        # these, which was false exactly for the ones no test reaches.
        if n_det and not n_undet:
            # "Detection is complete" and "a sharper witness exists" are different
            # claims — the old "nothing to supply" flatly contradicted the ↳ hint
            # lines below, which DO name an input worth supplying.
            head += (
                " Your suite already detects every one by crash — no input is owed for "
                "detection; a ↳ line below, where present, names the boundary input that "
                "would make the distinction explicit."
            )
        elif n_undet:
            head += (
                f" Your suite crash-detects {n_det} of them; the other {n_undet} are reached by "
                "NO current test — converge writes a golden capture at each crash witness "
                "(↳ below) so they are at least crash-detected."
            )
        # #71: an execution distinguishes every one of these, so offering `flag` (an equivalence claim)
        # here contradicted the evidence printed beside it. D#110: the execution is the search's input OR
        # a current test's crash; the per-mutant ↳ line below names which.
        head += (
            " An execution distinguishes each (a search input or a current test), so none is an "
            "equivalence candidate — nothing to `flag`; the certificate holds modulo them:"
        )
        lines.append(head)
        lines += _survivor_lines(crash_only, verbose, param_names)
    lines += _contradicted_flag_lines(rep)
    if divergent:
        cats = ", ".join(sorted({v.category for v in divergent}))
        lines.append(
            f"  ⚠ step-budget-divergent ({len(divergent)}: {cats}) — loop iterations exceeded "
            "step budget; deterministic divergence (NOT candidate-equivalent, nothing to `flag`):"
        )
        lines += _survivor_lines(divergent, verbose, param_names)
    # #67 detector: when the target has the nested / worklist-driven shape whose distinguishing
    # inputs deterministic synthesis does not reach, a leftover survivor may be killable with a
    # harder (nested / cross-referential) input rather than equivalent — so caution against a
    # false `flag` here. Only when there ARE flag-eligible survivors (candidate-equivalent or
    # crash-only); a fully killed target needs no caveat.
    _caveat = candidate_equivalent_caveat(
        structural_difficulty,
        rep.inputs_expressible is not False,  # only a definite False ⇒ fixture; None = unknown
        bool(unproven),
        any(not v.reached for v in unproven),
        _takes_arguments(rep),
    )
    if _caveat == "fixture":
        # §6 door 3: no `--input` has a literal form for a domain-object parameter, so the broken ask
        # `converge_next_action` refuses is never printed — the honest move is a hand-built fixture.
        lines.append(
            "  ⚠ fixture caveat: this target's inputs have no `--input` literal form (a domain object), so "
            "no `--input` can supply a differentiator. A survivor above may be KILLABLE with a hand-built "
            "differential fixture, not equivalent — write a differential test with a real object BEFORE you "
            "`flag`."
        )
    elif _caveat == "structural":
        lines.append(
            "  ⚠ structural caveat: a survivor above may be KILLABLE, not equivalent — its distinguishing "
            "input is one the deterministic search did not construct (a nested/cross-referential value, or a "
            "branch no tried input reached). Confirm with a differential check over a nested / "
            "cross-referential `--input` BEFORE you `flag`."
        )
    if rep.manual_equivalent:
        lines.append(
            f"  ✓ {len(rep.manual_equivalent)} survivor(s) flagged equivalent by you — a recorded judgement, "
            "not a proof: an execution that distinguishes one overrides it"
        )
    if rep.killable:
        lines.append(f"  killable — SUGGESTED tests (not auto-applied, {len(rep.killable)}):")
        # One witness often kills many mutants — the field case printed the
        # SAME 800-char assert twelve times (issue #18). Group by the rendered
        # (input, expected) pair and say the useful fact instead: one pin
        # closes N degrees of freedom. Insertion-ordered, so the first
        # appearance keeps its place in the report.
        grouped: dict[tuple[str, str], list] = {}
        for v in rep.killable:
            w = v.witness
            args = _call_args_source(w.args)
            grouped.setdefault((args, str(w.original)), []).append(v)
        for (args, original), verdicts in grouped.items():
            w = verdicts[0].witness
            # Every suggestion names the mutant(s) it kills, a lone one included (#76): a line that
            # names none cannot be checked against the mutant it is for.
            ids = ", ".join(v.mutant_id for v in verdicts)
            kills = f"   (kills {len(verdicts)}: {ids})"
            if _witness_input(w) is not None:
                lines.append(
                    f"    → {suggested_assertion(f'f({args})', original)}   (mutant gives {w.mutant}){kills}"
                )
            else:
                objects = ", ".join(type(a).__name__ for a in w.args) or "test-built object"
                lines.append(
                    f"    → hand-write a test using {objects}; observed {original} "
                    f"(mutant gives {w.mutant}){kills}"
                )
    if rep.unclassified:
        tail = f": {rep.note}" if rep.note else ""
        lines.append(f"  uncertain — {len(rep.unclassified)} survivor(s) not classified{tail}")
    elif rep.note:
        lines.append(f"  uncertain — {rep.note}")
    return lines


def _show_written(path: str | None) -> list[str]:
    """Echo the code Detective actually wrote to disk, so the user sees exactly
    what was auto-applied — not just a path. Empty when nothing was written."""
    if not path:
        return []
    try:
        with open(path, encoding="utf-8") as fh:
            body = fh.read()
    except OSError:
        return []
    lines = ["  ── written to disk (auto-applied) ──"]
    lines += [f"  │ {ln}" if ln else "  │" for ln in body.rstrip("\n").split("\n")]
    return lines


def _completeness_verdict(result, *, flag_offered: bool = True) -> str:
    """The honest headline. 'COMPLETE' is claimed ONLY when nothing killable remains AND
    no survivor is merely *candidate*-equivalent (an unproven 'no distinguishing input
    found' — automated search never proves equivalence; only a manual `flag` or a killing
    input resolves it). When candidate-equivalents remain, we killed every mutant we could
    distinguish but cannot claim completeness, and we say exactly that."""
    # A CUT run (issue #31) never measured the full universe; its headline is the CUT, not a
    # completeness claim (``result.complete`` is already False, but say WHY, not just "Incomplete").
    if result.budget_exhausted:
        phase = getattr(result, "cut_phase", "") or "a profiling phase"
        return f"⚠ CUT — aggregate deadline exhausted during {phase}; measurement partial"
    # A floor that does not hold (#114): a test that is this function's business fails on current code,
    # so converge writes no test and certifies nothing — ranked as `certificate_standing` ranks it. The
    # ledger still records that standing (`floor_failing`), so the FINAL says "no test written", never
    # "nothing written": a file this run did write would make that clause false.
    _floor = tuple(result.floor_failing_tests)
    if _floor:
        return (
            f"⚠ FAILING NOW — {len(_floor)} test(s) that reach this function fail on current code; "
            "no test written; certificate withheld"
        )
    # A proof basis that ran red/uncollectable (issue #38): name the verification status, not just
    # "Incomplete" — the mutants are all killed; what failed is the suite running green.
    _ver = getattr(result, "verification", None)
    if _ver is not None and not _ver.ok:
        return f"⚠ UNVERIFIED — proof basis {_ver.status} under real pytest; certificate withheld"
    if not result.complete:
        # Not "✗": the residual is stated on the lines that follow, and marking a run that
        # pinned every killable behavior as a failure misreads the tool's own result.
        return "Incomplete"
    rep = result.survivor_report
    # #36: name the residual classes separately — a crash-class mutant HAS a distinguishing execution
    # (a crash), so it is not "candidate-equivalent / no input distinguishes it" (B-classes).
    candidate = len(rep.candidate_equivalent) if rep is not None else 0
    crash_only = len(rep.crash_only) if rep is not None else 0
    # slice 4 Task D (D4): the unknown is reported, never as ✓. It is read from the computed
    # `completion_state`, not re-derived from the partition. An incomplete run diverted above, so this is
    # a line-complete run whose every killable mutant is killed, with candidate-equivalent survivors left.
    if result.completion_state == "unknown":
        # slice 4 Task D (D4, ruling (c)/(iii)): the unknown is every candidate-equivalent survivor,
        # history-dependent ones included. The residual clauses below carry the crash-only and
        # history-dependent disclosures, so no modulo suffix is added on this surface.
        return (
            f"◦ {candidate} candidate-equivalent survivor(s) unproven (no distinguishing input found); "
            "every killable mutant killed and line-complete — "
            + "; ".join(_residual_verdict_clauses(rep, candidate, crash_only, flag_offered))
        )
    if candidate == 0 and crash_only == 0:
        # A manual flag is a recorded, defeasible judgement, never a proof (B-classes): "oracle-proven"
        # claimed one. A proven equivalence (identical to the original) is named, never a condition.
        return (
            "✓ COMPLETE — every mutant killed, proven equivalent, or flagged equivalent by you, line-complete"
        )
    return "✓ every killable mutant killed + line-complete — " + "; ".join(
        _residual_verdict_clauses(rep, candidate, crash_only, flag_offered)
    )


def _residual_verdict_clauses(rep, candidate: int, crash_only: int, flag_offered: bool) -> list[str]:
    """The residual clauses of `_completeness_verdict`, each true of what remains (#36, D#140): a
    function that takes no argument is offered no input to add, and a crash-class survivor is called
    detected only where a current test fails under it. ``candidate`` is the unresolved candidates alone
    (`SurvivorReport.candidate_equivalent`, B-classes): a proven equivalence is never among them, so it is
    named on its own and never subtracted."""
    clauses = []
    identical = len(rep.proven_equivalent) if rep is not None else 0
    if identical:
        clauses.append(f"{identical} identical to the original (a proven equivalence; nothing to prove)")
    history = _history_count(rep)
    if history:
        clauses.append(
            f"{history} history-dependent (a stale return: killed only by a second call whose result "
            "differs; not for `flag`)"
        )
    candidate -= history
    if candidate:
        remedy = "add a distinguishing input" if _takes_arguments(rep) else "no input can be supplied"
        clauses.append(
            f"{candidate} candidate-equivalent (UNPROVEN: `flag` if truly equivalent, or {remedy})"
            if flag_offered
            else f"{candidate} candidate-equivalent (UNPROVEN: {remedy})"
        )
    if crash_only:
        undetected = _crash_only_undetected(rep)
        clauses.append(
            f"{crash_only} crash-only value gap(s) — detected by crash; no value pins them"
            if not undetected
            else f"{crash_only} crash-only value gap(s) — {crash_only - undetected} detected by crash, "
            f"{undetected} reached by no current test; no value pins them"
        )
    return clauses


def _rel_path(path: str) -> str:
    """Display a written path relative to cwd when possible — converge stores absolute
    paths, but a banner reads far cleaner as `tests/foo.py` than a long /tmp/... string."""

    try:
        rel = os.path.relpath(path, os.getcwd())
    except ValueError:  # different drive (Windows)
        return path
    return rel if not rel.startswith("..") else path


def _plain_terms(result) -> str:
    """The verdict in plain language — mirrors diagnose's strongest section, so converge's
    headline doesn't lean on jargon (every-killable-killed, DOF) to be read.

    Names EVERY remaining disposition — killable, uncertain, candidate-equivalent, and a
    line gap — so INCOMPLETE is never opaque. Candidate-equivalents lead with 'supply an
    input' (they are usually killable with a richer input), not 'flag' (which is giving up)."""
    if result.floor_failing_tests:
        # #114: nothing below a failing floor is evidence until the test passes or is corrected.
        return (
            "a test written for this function fails on current code — decide whether the TEST or the "
            "CODE is wrong; converge wrote nothing over it"
        )
    rep = result.survivor_report
    # #36: this row leads candidate-equivalents with "supply an input" (usually killable with a
    # richer one) — TRUE of candidate-equivalent, FALSE of crash-only (no value can pin them), so
    # count only the former here.
    cand = len(rep.plain_candidate_equivalent) if rep is not None else 0
    killable = len(rep.killable) if rep is not None else 0
    unresolved = result.final_survivors if rep is None and not result.functionally_complete else 0
    uncertain = len(rep.unclassified) if rep is not None else 0
    gap = len(result.missing_lines)
    if result.complete and cand == 0:
        return "the suite pins every behavior a test can — nothing killable remains, every line covered"
    parts = []
    if killable:
        parts.append(f"{killable} behavior(s) still killable — supply the input(s) below")
    if unresolved:
        parts.append(f"{unresolved} behavior(s) unresolved — classification produced no survivor report")
    if uncertain:
        parts.append(f"{uncertain} survivor(s) need a real sample input to classify")
    if cand:
        parts.append(
            f"{cand} survivor(s) LOOK equivalent but UNPROVEN — supply a distinguishing input, "
            "or `flag` if truly equivalent"
        )
    if gap:
        parts.append(f"{gap} line(s) no test covers — supply an input that reaches them")
    return "; ".join(parts) if parts else "more passes or supplied inputs needed to finish"


def _final_banner(result) -> str:
    """Name the measured policy beside every final standing, including invalid runs."""
    policy = getattr(result, "policy_id", None) or "unversioned"
    return f"{_final_banner_status(result)} · policy {policy}"


def _measurement_scope(result) -> str:
    """What a measured certificate holds UNDER — named on every FINAL that reports one (#115).

    A method target's certificate is scoped to the RECEIVER population explored (issue #25): it holds
    UNDER this receiver (a single `Basket()`, its class for a classmethod, or a `--receiver-factory`),
    not for every possible instance state. An environment capability (a `--clock` freeze, a declared
    `--env`) makes a function whose result depends on external state pinnable — but its certificate
    holds only UNDER that capability set, never unconditionally (issue #24). The COMPLETE banner and the
    UNVERIFIED one read this one helper, so a withheld certificate never drops the scope a granted one
    names."""
    scope = ""
    receiver = getattr(result, "receiver_identity", None)
    if receiver:
        scope += f" · under receiver {receiver}"
    capability = getattr(result, "capability_identity", None)
    if capability:
        scope += f" · under capability set {capability}"
    return scope


def _final_banner_status(result) -> str:
    """A stable, greppable, ALWAYS-LAST line — so `tail`/scroll-to-bottom always lands
    on the result, never in a generated-test body. Survives truncation by construction."""
    # A verdict computed against a file that changed under the run is NOT a
    # verdict (issue #17): the mutants came from the start-of-run parse while
    # the suite imported the edited module from disk. Stamp it before any
    # status wording — STALE overrides COMPLETE and Incomplete alike, because
    # both would be claims about a measurement that did not happen.
    if result.stale_target:
        return (
            f"FINAL {result.function}: ⚠ STALE — target changed during run; "
            "measurement invalid, re-run required"
        )
    # A CUT run (issue #31) is likewise a non-verdict — the wall stopped it before the
    # universe was measured — so CUT overrides COMPLETE/Incomplete for the same reason
    # STALE does: both would claim a measurement that did not finish.
    if result.budget_exhausted:
        phase = getattr(result, "cut_phase", "") or "a profiling phase"
        return (
            f"FINAL {result.function}: ⚠ CUT — aggregate deadline exhausted during {phase}; "
            "measurement partial, re-run with a larger --deadline"
        )
    # A measurement Wesker itself declared UNGATEABLE (#60/#19) is a non-verdict for the same
    # reason: a cut or uncontained profile — a traced worker still running because an async
    # exception could not land in `time.sleep`/a C call — measured something other than this
    # suite against this code. Named here rather than folded into "Incomplete", because
    # "11/11 killed · Incomplete" with no reason reads as a gap to close and is not one.
    # The ABSORBING answer (`admits_certificate`: gateable AND no cut reason), the one `complete` and
    # the next action consume — not the engine's raw `measurement_gateable`, which is True for every
    # reason Detective itself adds (#91: a routing failure that ran NO test read "Incomplete: N-line
    # gap" here, sending the reader to close a gap that nothing measured). The fallback is for a
    # duck-typed result without the property, which keeps the reading it always had.
    # A REACH GAP (B-exit) is not a non-verdict: every cut reason is a mutant no test reached, the
    # measurement is sound, and the suite lacks a test that calls the function — `certificate_standing`
    # reads it `incomplete`, and so does this banner (it falls through to the Incomplete line below).
    if (
        not getattr(result, "admits_certificate", getattr(result, "measurement_gateable", True))
        and not _floor_caused(result)
        and measurement_cut_kind(list(result.cut_reasons)) != "reach_gap"
    ):
        # Name the ACTUAL reason. A shadowed collection (#58) finished cleanly and may have exact
        # counts — attributing it to a timeout sends the reader to raise a budget that was never
        # the problem.
        # CONSUME the normalized reasons (#60) rather than re-deriving them from raw fields.
        # Every reason is named, not just the first: a run cut for two causes that reports one
        # sends the reader to fix it, re-run, and meet the second with no way to know it was
        # always there. `cut_reason_sentence` is the single owner of the wording, so --json,
        # MCP and receipts render the identical vocabulary.
        _reasons = tuple(result.cut_reasons)
        if _reasons:
            from .validity import CUT_REASONS

            _why = "; ".join(cut_reason_sentence(r) for r in _reasons)
            _floor_bound_reasons = {
                "budget_exhausted",
                "step_budget_exceeded",
                "memory_cut",
                "coverage_truncated",
                "sampled_universe",
            }
            _floor_warranted = all(r in _floor_bound_reasons for r in _reasons) and not any(
                r == "engine_refused_unspecified" or r not in CUT_REASONS for r in _reasons
            )
            if _floor_warranted:
                return f"FINAL {result.function}: ⚠ UNGATEABLE — {_why}; counts are a floor, not a verdict"
            return (
                f"FINAL {result.function}: ⚠ UNGATEABLE — {_why}; "
                "diagnostic counts; no certified bound or verdict established"
            )
        _conflicts = tuple(result.collection_conflicts)
        if _conflicts:
            return (
                f"FINAL {result.function}: ⚠ UNGATEABLE — the live collection resolved "
                f"{', '.join(_conflicts)} to more than one file; the measurement is about an "
                "ambiguous copy of the code, so its counts specify nothing"
            )
        _depth = getattr(result, "coverage_depth", "") or "cut"
        return (
            f"FINAL {result.function}: ⚠ UNGATEABLE — the profile is {_depth} (a timed-out worker "
            "could not be contained, or the universe was not fully measured); counts are a floor, "
            "not a verdict"
        )
    # A floor that does not hold (#114) disowns the verdict too, and names a different remedy: a test
    # that is this function's business fails on current code, so converge wrote nothing over it.
    # Ranked as `certificate_standing` ranks it — below an invalid measurement, above UNVERIFIED.
    _floor = tuple(result.floor_failing_tests)
    if _floor:
        _more = f" (+{len(_floor) - 1} more)" if len(_floor) > 1 else ""
        # The run that found the failing floor was measured under a receiver/capability set too, and
        # the printed re-run carries it (#115); the FINAL names it so the two can be checked together.
        return (
            f"FINAL {result.function}: ⚠ FAILING NOW — {_floor[0]}{_more} reaches this function and fails "
            f"on current code; no test written; certificate withheld{_measurement_scope(result)}"
        )
    # A proof basis that RAN and did not pass (issue #38) is not a certificate either — the
    # mutation score can be perfect while the written suite is red or uncollectable under real
    # pytest. Named before COMPLETE, like STALE/CUT, because it too disowns the verdict.
    _ver = getattr(result, "verification", None)
    if _ver is not None and not _ver.ok:
        # The withheld certificate was measured UNDER a receiver/capability set as much as a granted one
        # (#115): naming it is what lets the re-run reproduce the measurement it disowns.
        return (
            f"FINAL {result.function}: ⚠ UNVERIFIED — proof basis {_ver.status} under pytest "
            f"({_ver.passed} passed / {_ver.failed} failed / {_ver.errors} error); certificate withheld"
            f"{_measurement_scope(result)}"
        )
    total = result.total_mutants
    rep = result.survivor_report
    # #36: candidate-equivalent (no input distinguishes it) and crash-only (a crash input DOES) are
    # different residual classes; the banner must not fuse them into "N unproven-equivalent". Consume
    # the named partitions, never len(rep.equivalent) which is their union.
    cand = len(rep.plain_candidate_equivalent) if rep is not None else 0
    history = len(rep.history_dependent) if rep is not None else 0
    identical = len(rep.identical_to_original) if rep is not None else 0
    crash_only = len(rep.crash_only) if rep is not None else 0
    killable = len(rep.killable) if rep is not None else 0
    unresolved = result.final_survivors if rep is None and not result.functionally_complete else 0
    gap = len(result.missing_lines)
    # "COMPLETE" is a claim about the OPERATOR UNIVERSE — every mutant the engine can
    # construct — never about all possible edits (a float threshold shifted by an
    # arbitrary amount is outside any finite family). The report body already carries
    # the qualifier ("every operator-universe mutant tested"); the banner is where
    # over-trust actually happens, so the banner says it too.
    # A proven equivalence (identical to the original) is NEVER a "modulo" condition (B-classes, KNOWABILITY
    # §10: a certificate is conditional only on its UNRESOLVED candidates, and on the crash class whose value
    # is open). It is named beside the standing as what it is, a proof.
    proven = f" · {identical} identical to the original (proven equivalent)" if identical else ""
    # slice 4 Task D (D4, ruling (c)/(iii)): a run whose computed `completion_state` is "unknown" reads
    # UNKNOWN, never "✓ COMPLETE … modulo". The unknown count is every candidate-equivalent survivor,
    # history-dependent ones included. Only crash-only is the modulo class, and this line marks it because
    # it carries no clauses.
    if result.complete and getattr(result, "completion_state", "") == "unknown":
        unknown_count = cand + history
        suffix = ""
        if crash_only:
            suffix = f" · modulo {crash_only} crash-only value gap{'s' if crash_only != 1 else ''}"
        head = (
            f"◦ {unknown_count} candidate-equivalent unproven "
            f"(operator universe · every killable killed{proven})"
        )
        status = head + suffix
    elif result.complete and cand == 0 and crash_only == 0 and history == 0:
        status = f"✓ COMPLETE (operator universe{proven})"
    elif result.complete:
        modulo = []
        if cand:
            modulo.append(f"{cand} unproven-equivalent")
        if history:
            modulo.append(f"{history} history-dependent")
        if crash_only:
            modulo.append(f"{crash_only} crash-only value gap{'s' if crash_only != 1 else ''}")
        status = f"✓ COMPLETE (operator universe · modulo {' · '.join(modulo)}{proven})"
    else:
        bits = []
        if killable:
            # "killable" is a VALUE gap: a witness exists and no test asserts it. "M/M killed" beside it
            # counts mutants a test already detects, a crash included, so the two never contradict (#76).
            bits.append(f"{killable} killable (no value pin)")
        if unresolved:
            bits.append(f"{unresolved} unresolved")
        if gap:
            bits.append(f"{gap}-line gap")
        # "✗ INCOMPLETE" reads as FAILURE, and the common case it labels is not one: every
        # killable mutant pinned with a couple of lines left over is the tool working. The
        # ✗ made a good result look like a broken run. State the residual plainly instead —
        # what is missing is already named in `bits`.
        status = "Incomplete" + (f": {' · '.join(bits)}" if bits else "")
    # Every standing names the world it was measured in (#115). An Incomplete run is still a
    # measurement under its receiver/capability set, and its printed re-run reproduces that set; a
    # FINAL that dropped it left the reader unable to tell which world the residual belongs to.
    status += _measurement_scope(result)
    # A COMPLETE whose LINE axis rested on the observed union is a weaker claim than one that
    # rested on admissible evidence (issue #59), and for the same reason the two lines above
    # exist: the certificate holds UNDER something, so it has to say what. The engine reports an
    # outcome-qualified view only from Wesker's #17 onward; below that a baseline-FAILING test's
    # coverage still closes the ledger, which is the defect #59 removes. `line_basis` recorded
    # that on the result and nothing rendered it — so on a released engine the weakening was
    # invisible, which is precisely the channel split #57 fixed for receipts. Naming it here is
    # also what keeps the dependency floor honest: a degradation the user can SEE does not need
    # a floor raise to strand them, per dev/DEPENDENCY_FLOORS.md.
    if result.complete and getattr(result, "line_basis", "admissible") == "observed":
        status += " · line axis unqualified (engine reports no admissible coverage)"
    # Next to the arrow, this slot READS as "wrote N tests → here", so it has to BE that.
    # `minimal_test_count` is a different quantity — the two-axis minimal cover over the WHOLE
    # suite, ours and the consumer's together — and printing it beside our own path credits us
    # with the consumer's tests. See `_written_count`.
    written = _written_count(result)
    if result.written_path:
        tests = f" · {written} test(s)" if written else ""
        arrow = f" → {_rel_path(result.written_path)}"
    else:
        # Nothing of OURS on disk this run — every generated property was redundant against
        # tests that already existed. The minimal cover is still the useful number, but it
        # cannot go in the bare slot: `· 10 test(s)` with no arrow reads as "wrote 10 tests,
        # location unknown", and sends the reader hunting for a file that was never written.
        # It is the same conflation the comment above guards for the with-path case.
        tests = f" · minimal cover {result.minimal_test_count} test(s)" if result.minimal_test_count else ""
        arrow = ""
    # Two routes reach the same number and they are NOT the same claim. Converging a suite
    # the user already had says their tests now pin the behaviour. Reaching it with no
    # pre-existing test says the behaviour is pinned to what the code does TODAY, by tests
    # nobody has read yet — a characterization baseline, not a review. The banner is the
    # line people grep and quote, so the distinction belongs on it, not only in the body.
    origin = (
        " · synthesized — no pre-existing test reached it"
        if getattr(result, "synthesized_only", False)
        else ""
    )
    return f"FINAL {result.function}: {status}{origin} · {result.killed}/{total} killed{tests}{arrow}"


def _written_count(result) -> int | None:
    """How many tests Detective actually WROTE — measured by running them, never inferred.

    `minimal_test_count` was standing in for this, and it answers a different question: the size
    of the two-axis minimal cover across the ENTIRE suite for this function, the consumer's
    hand-written tests included. Reported as "✓ wrote N test(s) → <our file>", it claims their
    tests as our product. Measured on TailChasingFixer: `wrote 3 test(s)` for a file containing
    exactly ONE test function — the 3 were the repo's own `is_valid_for` tests, which the minimal
    cover had (correctly) selected. It went unnoticed because the two numbers COINCIDE whenever
    the function had no tests before, which is every function the dogfood harness converges.

    `wiring.passed` is the count from actually running the written file under real pytest
    (`certify.verify_under_pytest`), so it counts what a user's own `pytest` will count —
    parametrized cases included, which a `def test_` grep would miss. It is set exactly when
    `written_path` is, so there is no case where we wrote a file and cannot say how much.
    """
    return result.wiring.passed if result.wiring is not None else None


def universe_claim(fast: bool, approximate_universe: bool) -> str:
    """Which claim a run may make about the mutant UNIVERSE it tested (pure — pinned).

    The report has always said `comprehensive — full mutant universe` for any non-fast run. Under a
    LIVE in-process session that overstates one thing: `normalize_validity` flags
    `approximate:mutant_universe` because the scored COUNT is run-to-run noisy under shared module
    state. The flag has existed since fix A2 and had **no production consumer** — read only by
    tests — so the label the pabkit ledger recorded as *"never seen in any output"* was computed and
    never rendered. Same shape as `state_basis`, one layer over.

      "fast_sampled"             a greedy per-category sample; the (1−1/e) floor is the claim
      "comprehensive_exact"      every operator-universe mutant, scored where the count is stable
      "comprehensive_estimated"  every operator-universe mutant tested, but SCORED IN-PROCESS — the
                                 killset and the proof are deterministic, the COUNT is an estimate

    The distinction is narrow ON PURPOSE and the third code says so: this is not a soundness hole.
    Isolated runs are exact and unflagged, the certificate rests on the deterministic proof, and
    converge's own reproducibility check re-observes in isolation before certifying. What was wrong
    was only the report claiming an exactness it had already measured itself not to have.

    Rendered in `_format_converge` — the full REPORT — and deliberately not in the terse headline:
    almost every run is in-process, so a headline clause would be the line that always appears,
    which is the signpost discipline's own named defect.
    """
    if fast:
        return "fast_sampled"
    if approximate_universe:
        return "comprehensive_estimated"
    return "comprehensive_exact"


def universe_tail(fast: bool, cut_reasons: list[str]) -> str:
    """What the universe line may claim was TESTED, read off the run's own cut reasons (pure — pinned).

    The tail said "exhaustive — every operator-universe mutant tested" for every non-fast run, so
    the same report could print that beside "the profile was cut before the universe was measured"
    (Detective #80). The two lines described one run from two different facts; this one derives the
    tail from the reasons the verdict rests on, so they cannot disagree.

      "truncated"              the run stopped before every mutant was tested (budget or cut) — no
                               completeness claim of either kind, fast or exhaustive
      "greedy_floor"           a fast run: the proven (1−1/e) per-pass floor is the claim
      "exhaustive_unresolved"  every operator-universe mutant tested, some without a verdict — any
                               `validity.PER_MUTANT_REASONS` member: a wall bound fired, a step budget
                               was exceeded, or a write outside the test's authority was prevented
      "exhaustive"             every operator-universe mutant tested, each to a verdict
    """
    from .validity import PER_MUTANT_REASONS

    if "budget_exhausted" in cut_reasons or "coverage_truncated" in cut_reasons:
        return "truncated"
    if fast:
        return "greedy_floor"
    if any(reason in PER_MUTANT_REASONS for reason in cut_reasons):
        return "exhaustive_unresolved"
    return "exhaustive"


def real_gaps_text(gaps: int, crash_detected: int) -> str:
    """The `✗ real gaps` row's text (#101, pure — pinned).

    Each gap is a killable mutant: a value witness exists and no test pins it. That is not the same as
    "no test kills it": a test that fails under the mutant by a crash kills it, and the suite is not
    blind to it, it merely asserts nothing about the value. The row used to say "no test kills" of every
    gap, which is false of the crash-detected ones; it now splits the count by the fact it rests on
    (`SuiteAudit.killable_crash_detected`, from `MutantVerdict.suite_detected`).

      all undetected   "N killable mutant(s) no test kills"
      none undetected  "N killable mutant(s) a test kills only by a crash: no test pins the value"
      mixed            both clauses, each with its own count
    """
    undetected = gaps - crash_detected
    if crash_detected <= 0:
        return f"{gaps} killable mutant(s) no test kills"
    if undetected <= 0:
        return f"{gaps} killable mutant(s) a test kills only by a crash: no test pins the value"
    return (
        f"{gaps} killable mutant(s): {undetected} no test kills; {crash_detected} a test kills only by "
        "a crash, and no test pins the value"
    )


def _no_verdict_text(pairs: tuple[tuple[str, str], ...]) -> str:
    """The `⚠ no verdict` row: each mutant that reached no verdict, by id and disposition (#126).

    Shared by converge and audit, so the two verbs name the same mutants in the same words. Never an
    ask: these are not survivors, so neither an input request nor a `flag` offer is derived from them.
    """
    shown = ", ".join(f"{mid} ({disp})" for mid, disp in pairs[:5])
    more = f", … +{len(pairs) - 5}" if len(pairs) > 5 else ""
    return f"{len(pairs)} — {shown}{more}: not kills, not survivors; no input or flag applies"


def no_verdict_ratio_clause(withheld: int) -> str:
    """What the kill-ratio line must say beside its numbers when mutants were left out (pure — pinned).

    ``7/7 value-pinned · 100.0% killed`` reads as a complete ratio, and a mutant that reached no verdict is
    in neither side of it. Beside the ratio, so a reader of the headline alone cannot take 7/7 for all
    of the universe. "" when nothing was left out: the line is unchanged.
    """
    if withheld <= 0:
        return ""
    return f" (+{withheld} with no verdict, below)"


def _original_also_fails_withheld(detail: tuple[dict, ...] | list[dict]) -> int:
    """How many mutants the `original_also_fails` entries account for (in neither side of the ratio)."""
    return sum(len(entry.get("mutants") or ()) for entry in detail if isinstance(entry, dict))


def original_also_fails_text(cause: str, test: str, baseline: str, mutants: int) -> str:
    """The sentence under a `⚠ no verdict` row that says WHY those mutants have none (pure — pinned).

    Two causes, two signs (COMMUNICATING_DETERMINISM §3), decided from the record's recorded facts
    (`validity.original_also_fails_cause`) and never guessed:

      "failing_test"  the named test fails on the UNMUTATED code at baseline (``baseline`` says how: failed or
                      xfailed), so it cannot tell a mutant from the original; the repair is the test's or the
                      code's, a person's call. An expected failure (xfailed) is described, not named
      "shared_state"  the named test PASSES at baseline and the original fails it only in the state a mutant's
                      run left behind; the repair is in the test, and --isolated does not clear it (its worker
                      is reused across mutants and recycled only after a bounded count)
      anything else   no test named, or a baseline that establishes neither: said as such
    """
    n = f"{mutants} mutant(s)"
    if cause == "failing_test":
        if baseline == "xfailed":
            # An expected failure is never NAMED as a failing test (`baseline_failure_disposition`):
            # it is declared to fail, and the page does not accuse it. The standing says what it is; the
            # test's id rides in `--json` (`original_also_fails[*].test`).
            return (
                f"the test that fails under {n} is marked expected-failure (xfail), so it fails on the "
                "unmutated code too by declaration: it detected no difference, so they are neither "
                "killed nor survived"
            )
        return (
            f"every test that fails under {n} fails on the unmutated code too ({test} fails at baseline): "
            "none detected a difference, so they are neither killed nor survived"
        )
    if cause == "shared_state":
        return (
            f"{test} passes on the unmutated code at baseline, yet fails it once {n} ran: they left state "
            "behind (a module global, a class attribute, a file). Restore the state the test shares; "
            "--isolated does not clear it"
        )
    return (
        f"every test that fails under {n} fails against the original in the same process state too, and the "
        "record names no test whose baseline says why"
    )


def _original_also_fails_rows(detail: tuple[dict, ...] | list[dict]) -> list[str]:
    """The `· because` rows under `⚠ no verdict`: per named test, why its mutants have none."""
    rows: list[str] = []
    for entry in detail:
        if not isinstance(entry, dict):
            continue
        text = original_also_fails_text(
            str(entry.get("cause", "")),
            str(entry.get("test", "")),
            str(entry.get("baseline", "")),
            len(entry.get("mutants") or ()),
        )
        rows.append(_row("· because", text))
    return rows


def shared_arguments_text(shared: list[str]) -> str:
    """The one `·` row that says test arguments were left shared, or "" when none were (pure — pinned).

    ``shared`` is Wesker's `ProfilingResult.shared_arguments`: each ``"<nodeid> :: <argument> (<standing>)"``,
    an argument no evaluation could be handed a fresh copy of. Why it matters is the row: a mutant that
    writes into an argument which is shared is measured on the authored object and guarded only by the
    original control. Counts arguments and the tests they belong to; the standings, in order of first
    appearance, say why each was left shared.
    """
    if not shared:
        return ""
    tests = {item.split(" :: ", 1)[0] for item in shared}
    standings: list[str] = []
    for item in shared:
        tail = item.rsplit("(", 1)[-1].rstrip(")") if item.endswith(")") and "(" in item else ""
        if tail and tail not in standings:
            standings.append(tail)
    why = f" ({', '.join(standings)})" if standings else ""
    return (
        f"{len(shared)} argument(s) of {len(tests)} test(s) left shared{why}: measured on the authored "
        "objects; a mutant that writes into them is guarded only by the original control"
    )


def _full_report_measurement_rows(
    oaf: tuple[dict, ...] | list[dict], shared: tuple[str, ...] | list[str]
) -> list[str]:
    """The full report's account of the two Wesker facts the terse page summarises: every
    `original_also_fails` mutant by id under the test and reason that left it without a verdict, and
    every shared argument by name (the terse page counts them). Nothing at all when neither is present."""
    rows: list[str] = []
    for entry in oaf:
        mutants = ", ".join(str(m) for m in entry.get("mutants") or ())
        rows.append(
            f"  ⚠ no verdict ({entry.get('reason', '?')}): {entry.get('test') or 'no test named'}"
            f" [baseline {entry.get('baseline') or 'unrecorded'}] — {mutants}"
        )
    if shared:
        rows.append(f"  · shared arguments: {shared_arguments_text(list(shared))}")
        rows.extend(f"      {item}" for item in shared)
    return rows


_ISOLATED_DEFAULT_MEM_LIMIT_MB = 512  # Wesker's `_DEFAULT_WORKER_PEAK`, measured to leave verdicts unchanged


def memory_cap_request(flag: int | None, isolated: bool) -> int:
    """The cap, in MB, `converge` starts its isolated workers under (Wesker #45, pure).

    The flag when given (0 meaning uncapped, on purpose); otherwise Wesker's own default under
    `--isolated`; otherwise 0, because a run that is not isolated has no worker to cap.
    """
    if flag is not None:
        return max(0, flag)
    return _ISOLATED_DEFAULT_MEM_LIMIT_MB if isolated else 0


def memory_cap_text(standing: str, limit_mb: int) -> str:
    """What a requested memory cap came to, or "" when there is nothing to say (Wesker #45, pure).

    Rows exist for the one state the reader would otherwise misread: a cap was REQUESTED and the OS did
    not apply it ("telemetry_only"), so a runaway mutant was observed, not bounded. "" is nothing
    requested, nothing reported, or a cap that held ("enforced" / "cut"): a mutant it stopped is named by
    `memory_cut_text`, from the unscored records, not by this standing (which is function-level).
    """
    if limit_mb <= 0 or standing != "telemetry_only":
        return ""
    return (
        f"the {limit_mb} MB memory cap was NOT applied on this platform (the OS refused the limit): "
        "memory was observed, not bounded"
    )


def memory_cut_text(limit_mb: int, mutant_ids: list[str]) -> str:
    """The `⚠ memory cut` row's text: the mutants the memory cap stopped, by id (Wesker #45, pure — pinned).

    "" when none was stopped. Read off the engine's unscored records (`unresolved_mutants`), never inferred
    from a cut: since #45 the cap stops ONE mutant, and the function is evaluated in full and reads
    ``profiled``. The remedy differs from the other no-verdict mutants' (`memory_cut_remedy`), so the
    row names them apart from `⚠ no verdict` rather than leaving them to a generic line.
    """
    if not mutant_ids:
        return ""
    shown = ", ".join(mutant_ids[:5])
    more = f", … +{len(mutant_ids) - 5}" if len(mutant_ids) > 5 else ""
    cap = f"the {limit_mb} MB memory cap" if limit_mb > 0 else "the isolated worker's memory cap"
    return (
        f"{len(mutant_ids)} — {shown}{more}: went over {cap} and were stopped there; not kills, not survivors"
    )


def memory_cut_remedy(limit_mb: int) -> str:
    """What to do about a mutant the memory cap stopped (Wesker #45, pure — pinned).

    Two readers, two answers, and Detective cannot tell which this is: a cap below what the tests
    legitimately need (raise ``--mem-limit-mb``) or a mutant that is a runaway (the stop is right and
    nothing is owed). So it is a hand-back that states both, never a command.
    """
    cap = f"the {limit_mb} MB cap" if limit_mb > 0 else "the cap"
    return (
        f"raise --mem-limit-mb only if your tests legitimately need more memory than {cap}; "
        "otherwise the mutant is a runaway and the stop is the right outcome"
    )


def _memory_cap_rows(standing: str, limit_mb: int, unresolved: tuple[tuple[str, str], ...] = ()) -> list[str]:
    text = memory_cap_text(standing, limit_mb)
    rows = [_row("⚠ memory cap", text)] if text else []
    cut = memory_cut_text(limit_mb, [mid for mid, disposition in unresolved if disposition == "memory_cut"])
    return [*rows, _row("⚠ memory cut", cut)] if cut else rows


def _shared_arguments_rows(shared: tuple[str, ...] | list[str]) -> list[str]:
    """The terse page's single shared-arguments row; nothing at all when none were shared."""
    text = shared_arguments_text(list(shared))
    return [_row("· shared args", text)] if text else []


def _not_entered_rows(detail: tuple[dict, ...] | list[dict]) -> list[str]:
    """The `⚠ not entered` rows: per cause, its mutants and what still holds the original (#77).

    Shared by converge and audit, from the validity's `not_entered` detail. A captured or aliased
    reference is repaired at WHERE it lives, which the cause code cannot carry; and a scan that stopped
    early is named, because "no holder found" over a cut scan is not "no holder".
    """
    rows: list[str] = []
    for entry in detail:
        mutants = list(entry.get("mutants") or ())
        shown = ", ".join(mutants[:4]) + (f", … +{len(mutants) - 4}" if len(mutants) > 4 else "")
        rows.append(
            _row("⚠ not entered", f"{len(mutants)} mutant(s), cause {entry.get('cause', '?')}: {shown}")
        )
        holders = list(entry.get("holders") or ())
        if holders:
            more = f", … +{len(holders) - 3}" if len(holders) > 3 else ""
            rows.append(_row("· held by", ", ".join(holders[:3]) + more))
        scan = str(entry.get("holder_scan", "complete") or "complete")
        if scan != "complete":
            rows.append(
                _row("· holder scan", f"{scan} — it stopped early, so a holder it did not reach may exist")
            )
    return rows


def _swap_budget_row(state: str, withheld: int) -> tuple[str, str] | None:
    """(label, text) for the argument-order budget disclosure, or None to stay silent.

    ONE derivation for BOTH converge renderers — the banner and the archived report must not be
    able to describe the same measurement differently, since a reader who picks the other surface
    would get the friendlier reading.

    Each state gets its own sentence because each names a different fact, and the remedy differs:
    `unavailable` is the ABSENCE of the measurement and must never be phrased as a count (reading
    it as "0 withheld" is the exact blur this decision exists to prevent), while a real withholding
    names what to do about it.
    """
    if state == "unavailable":
        return (
            "· order census",
            "the engine reported no argument-order census — whether any question was withheld is "
            "UNKNOWN, not zero. A Wesker older than the count, or a row without it; upgrade the "
            "engine to learn which",
        )
    if state in ("budgeted_partial", "budgeted_none"):
        asked = "none of them were asked" if state == "budgeted_none" else "the nearest were asked"
        return (
            "· order withheld",
            f"{withheld} argument-order question(s) were not asked — a per-call-site budget bounds "
            f"them and {asked}. Not a gap in the suite and not verified either: supply a "
            "distinguishing --input, or narrow the call's interface",
        )
    return None


def _format_converge(
    result,
    show_tests: bool = False,
    verbose: bool = True,
    final: str | None = None,
    *,
    two_sign: bool = False,
    run_universe: UniverseOptions | None = None,
) -> str:
    """Validation report: what converge measured and what it left standing.

    ``run_universe`` is the run's universe-defining options (#115), carried by the report's flag command
    exactly as by the page's; absent, the policy choice ``two_sign`` alone. (Not ``universe``: that name
    is the body's mutant-universe count.)

    ``verbose`` passes through to the survivor block: True (the default, and what the written
    report uses) renders every mutant id and diff; False groups them by mutated statement.
    ``final`` is the decision record's FINAL line (D1b §7), printed last as given; without one it is
    rendered here, as it always was.

    The score line reports initial→final kill percentage (over the same fixed
    mutant set, since the function body is untouched) and the killed/total count.
    A non-empty ``remaining`` names the survivors converge could not kill without
    an oracle — the exact specification work a human or LLM must still supply.
    """
    _run_u = run_universe if run_universe is not None else UniverseOptions(two_sign=two_sign)
    _flag_offered = _universe_code(_run_u, "flag")[0] != "cannot_reproduce"
    total = result.total_mutants
    scored = getattr(result, "scored_mutants", None)
    if scored is None:
        scored = getattr(result, "final_scored_mutants", None) or total

    final_mut_surv = getattr(result, "final_mutation_survivors", None)
    if final_mut_surv is None:
        final_mut_surv = total - result.killed

    initial_total = getattr(result, "initial_total_mutants", None)
    initial_killed = getattr(result, "initial_killed", None)
    initial_mut_surv = getattr(result, "initial_mutation_survivors", None)
    if initial_mut_surv is None:
        initial_mut_surv = result.initial_survivors
    if initial_total is None and initial_killed is not None and initial_mut_surv is not None:
        initial_total = initial_killed + initial_mut_surv

    initial_scored = getattr(result, "initial_scored_mutants", None)
    initial_val_surv = getattr(result, "initial_value_survivors", None)
    if initial_val_surv is None:
        initial_val_surv = result.initial_survivors
    initial_val_killed = getattr(result, "initial_value_killed", None)
    if initial_scored is None and initial_val_killed is not None and initial_val_surv is not None:
        initial_scored = initial_val_killed + initial_val_surv
    final_val_surv = getattr(result, "final_value_survivors", None)
    if final_val_surv is None:
        final_val_surv = result.final_survivors
    final_val_killed = getattr(result, "value_killed", 0)

    # Lead with the plain verdict a user actually wants — COMPLETE means both axes
    # hold (kills every killable mutant AND covers every line). "converged" is loop
    # state, not a completeness claim, so it no longer headlines.
    verdict = _completeness_verdict(result, flag_offered=_flag_offered)

    if initial_total is not None and initial_killed is not None:
        if initial_total == total:
            mut_score_text = (
                f"score {_score(initial_killed, initial_total)} → {_score(result.killed, total)} "
                f"({result.killed}/{total} killed)"
            )
        else:
            mut_score_text = (
                f"score {_score(initial_killed, initial_total)} ({initial_killed}/{initial_total}) → "
                f"{_score(result.killed, total)} ({result.killed}/{total} killed)"
            )
        mut_line = f"  mutants: {initial_mut_surv} → {final_mut_surv} survivors; {mut_score_text}"
    else:
        mut_line = (
            f"  mutants: {initial_mut_surv} → {final_mut_surv} survivors; "
            f"final score {_score(result.killed, total)} ({result.killed}/{total} killed)"
        )

    if initial_scored is not None and initial_val_killed is not None:
        if initial_scored == scored:
            val_score_text = (
                f"score {_score(initial_val_killed, initial_scored)} → {_score(final_val_killed, scored)} "
                f"({final_val_killed}/{scored} pinned)"
            )
        else:
            val_score_text = (
                f"score {_score(initial_val_killed, initial_scored)} "
                f"({initial_val_killed}/{initial_scored}) → "
                f"{_score(final_val_killed, scored)} ({final_val_killed}/{scored} pinned)"
            )
        val_line = f"  value: {initial_val_surv} → {final_val_surv} unspecified; {val_score_text}"
    else:
        val_line = (
            f"  value: {initial_val_surv} → {final_val_surv} unspecified; "
            f"final score {_score(final_val_killed, scored)} ({final_val_killed}/{scored} pinned)"
        )

    lines = [
        f"{result.function}: {verdict}",
        mut_line,
        val_line,
        f"  every-killable-killed={result.functionally_complete}  line-complete={result.line_complete}",
    ]
    if floor := tuple(result.floor_failing_tests):
        # #114: named in the archive as on the page, so `--full`, the report file and `--json` agree.
        lines.append(f"  ⚠ FAILING NOW — fail on current code: {_first_n(floor, 8)}")
    lines += _engine_owned_rows(result.engine_ownership)
    # STATS FLEX: make "mutant-complete" concrete. universe_size is the count of
    # behavioral degrees of freedom (total possible mutants); killed/universe is the
    # fraction of that DOF space converge actually pinned down. Fast mode greedily
    # samples a (1−1/e)-optimal subset per category per pass, so its DOF fraction
    # exposes the speed/completeness trade honestly rather than hiding it.
    universe = result.universe_size or total
    if universe:
        # W11a: the report claimed a full universe on every non-fast run, including the in-process
        # ones `normalize_validity` had ALREADY flagged `approximate:mutant_universe` — a flag with
        # no production consumer until now, which is why the pabkit ledger recorded the label as
        # "never seen in any output". Only the COUNT is qualified; "every mutant was tested" stays
        # true in-process, and the tail below is left alone for exactly that reason.
        _flags = getattr(getattr(result, "validity", None), "capability_flags", ()) or ()
        _claim = universe_claim(bool(result.fast), "approximate:mutant_universe" in _flags)
        if _claim == "fast_sampled":
            from .converge import _FAST_MAX_PER_CATEGORY

            passes = len(result.iterations)
            mode = (
                f"fast — greedy ≤{_FAST_MAX_PER_CATEGORY}/category × "
                f"{passes} pass{'es' if passes != 1 else ''}"
            )
        elif _claim == "comprehensive_estimated":
            mode = (
                "comprehensive — full mutant universe (count ≈ in-process estimate; killset and proof stable)"
            )
        else:
            mode = "comprehensive — full mutant universe"
        # STATS FLEX tail: the PROVEN greedy coverage floor (Wesker's
        # greedy_coverage_guarantee) — an a-priori lower bound the measured rate
        # meets or beats. Comprehensive tests every mutant the operators generate;
        # fast shows the (1−1/e)-per-pass guarantee, so the speed/certainty trade
        # is explicit. Both claims are RELATIVE TO THE OPERATOR UNIVERSE — a
        # semantic edit no operator expresses is outside them, and the tail must
        # not read as "no human edit can slip through" (one did: round ndigits,
        # before VALUE:int~off1 existed).
        _tail = universe_tail(
            bool(result.fast),
            list(getattr(result, "validity_cut_reasons", None) or result.cut_reasons or ()),
        )
        if _tail == "truncated":
            tail = "truncated — the run stopped before every operator-universe mutant was tested"
        elif _tail == "greedy_floor":
            tail = (
                f"greedy floor ≥ {result.coverage_guarantee:.0%} of coverable DOF (proven, (1−1/e) per pass)"
            )
        elif _tail == "exhaustive_unresolved":
            tail = (
                f"every operator-universe mutant tested — {max(universe - scored, 0)} reached no verdict"
                " (see the reason below)"
            )
        else:
            tail = "exhaustive — every operator-universe mutant tested"
        # SPECIFIED reads value_killed, not killed: a crash/timeout kill proves the code runs,
        # not what it computes (§0), so crediting it here would overstate the specification —
        # and disagree with `diagnose`, which counts value-pins. This number is therefore
        # allowed to sit below the "N killed" above it; they are different claims.
        # "complete" is a claim under a VERSIONED mutation policy (issues #8/#14),
        # and the report is where that scope belongs in human-readable form — the
        # id is what a receipt or a re-run months later is compared against. An
        # engine from before policy versioning prints nothing here (unversioned,
        # not unchanged).
        policy = f" · policy {result.policy_id}" if getattr(result, "policy_id", None) else ""
        lines.append(
            f"  universe: {universe} operator mutants"
            f"{_UNIVERSE_BASIS.get(getattr(result, 'universe_basis', ''), '')} · {mode} · "
            f"{result.value_killed}/{scored} = {_score(result.value_killed, scored)} "
            f"of scored mutants value-pinned · {tail}{policy}"
        )
    lines += _full_report_measurement_rows(result.original_also_fails, result.shared_arguments)
    for i, it in enumerate(result.iterations):
        lines.append(f"  pass {i}: {it.survivors} survivors, {it.written} sound tests written")
    # Spec-completeness ETA in PASSES, not seconds (the SSL Semantic Completeness Equation):
    # converge's tests are the free structural resolution; killable residuals are the
    # I_solve external facts. When still contracting → "≈N more passes"; when the trajectory
    # has stalled → structure is exhausted and the residual needs supplied inputs.
    if not result.complete and universe:
        from .converge import passes_to_complete

        traj = tuple(it.survivors for it in result.iterations) + (result.final_survivors,)
        pr = passes_to_complete(traj)
        unresolved = (
            len(result.survivor_report.killable)
            if result.survivor_report is not None
            else result.final_survivors
        )
        # Also a specification claim (what deterministic synthesis pinned without a human), so
        # value_killed — a crash kill resolved nothing about the value.
        free = f"{_score(result.value_killed, universe)} resolved by structure for free"
        # A pass that wrote 0 new sound tests is the tail: structure is exhausted, so the
        # residual is I_solve (supplied inputs), NOT more passes — no matter how fast the
        # bulk contracted. Only extrapolate passes while the last pass still made progress.
        stalled = (not result.iterations) or result.iterations[-1].written == 0
        if not stalled and pr > 0:
            lines.append(
                f"  spec-completeness: {free} · ≈{pr} more pass{'es' if pr != 1 else ''} "
                "to complete (greedy bulk decay)"
            )
        elif result.floor_failing_tests:
            # #114/#139: nothing was synthesized over a failing floor, so the residual is not I_solve.
            # No input finishes it before that test or the code is fixed.
            lines.append(f"  spec-completeness: {free} · not synthesized — a failing test holds the floor")
        elif unresolved > 0:
            # Stalled with real killable residuals: the I_solve external facts.
            lines.append(
                f"  spec-completeness: {free} · structure exhausted — {unresolved} unresolved "
                "residual(s) = I_solve (supply input/evidence below to finish)"
            )
        # else: complete-modulo-equivalent — the verdict + survivor lines already say so.
    if result.remaining:
        lines.append(f"  remaining: {', '.join(result.remaining)}")
    lines += _format_survivor_report(
        result.survivor_report,
        result.signature,
        result.param_names,
        verbose=verbose,
        structural_difficulty=result.structural_difficulty,
        flag_offered=_flag_offered,
    )
    # Make the equivalent-mutant escape hatch discoverable: a new user should never have
    # to read --help to learn `flag`, nor loop forever chasing an unkillable mutant. Emit
    # the EXACT copy-pasteable command with the mutant id already filled in.
    # Only for survivors no known or printed input distinguishes (#71): never a crash-only mutant (an
    # input distinguishes it), and — on an unprobed residual — never one beside a printed boundary input.
    _rep = result.survivor_report
    _candidates, _crash_only = _residual_counts(_rep)
    _basis = residual_done_basis(
        _candidates,
        _crash_only,
        str(getattr(_rep, "boundary_probe", "") or ""),
        _crash_only_undetected(_rep),
        _takes_arguments(_rep),
        _history_count(_rep),
    )
    _ids = _flaggable_ids(_rep, _basis, result.param_names)
    if _ids:
        _lead = (
            "▶ boundary-probed and still undistinguished — if you can PROVE one equivalent, record it"
            if _basis == "probed"
            else "▶ NOT boundary-probed — probe these with --input first (edges, the None of an Optional); "
            "only if you can then PROVE one equivalent, record it"
        )
        flag = _carried_argv(_run_u, "flag", result.function, _ids[0])
        if flag is None:
            lines.append(f"  ▶ {_withheld_sentence('flag', _universe_code(_run_u, 'flag')[1])}")
        else:
            lines.append(
                f"  {_lead}: `{_command_text((*flag, '--note', 'why-equivalent'))}`"
                + (f"   (repeat for: {', '.join(_ids[1:])})" if len(_ids) > 1 else "")
            )
    # Second completeness axis + minimality (from the baseline line-coverage pass).
    # Reported only when there is line data (minimal_test_count > 0 or a measured gap).
    if result.missing_lines:
        lines += _missing_line_report(result)
    elif result.minimal_test_count or result.cover_standing != "full_matrix":
        # An unestablished cover (None) is no evidence of "no line data": the old guard read the cover's
        # size as a proxy for it, so a run whose per-test kill relation was unavailable lost this line.
        lines.append("  ✓ line-complete — every executable line is covered by a test")
    if result.manually_unreachable:
        # Issue #9: closed by the human oracle, and SAID so — "modulo", never silently covered.
        lines.append(
            f"  · line ledger modulo {result.manually_unreachable} statement(s) manually "
            "classified unreachable (flag-line)"
        )
    for stale in result.contradicted_line_flags:
        lines.append(f"  ⚠ line flag OVERRIDDEN by execution: {stale} — the line was reached; flag ignored")
    # Issue #23: goldens refused because the invocation read default-path
    # files — the capture would have pinned the environment, not the function.
    for refusal in result.environment_coupled:
        lines.append(f"  ⚠ {refusal}")
    # The applicability bound's boundary (`engine.widen_admission`), stated in the archive as well:
    # collected tests with no static path to this function were neither widened nor harvested.
    if skipped := result.not_consulted:
        lines.append(
            f"  · not consulted: {skipped} collected test(s) have no static path to this function — "
            "not traced (a missed dynamic reacher costs a redundant generated test, never a certificate)"
        )
    # The argument-order budget, stated in the archive too — the SAME derivation the banner reads,
    # so the two surfaces cannot describe one measurement differently.
    if _budget_row := _swap_budget_row(
        getattr(result, "swap_budget", "not_budgeted"), getattr(result, "swap_withheld", 0)
    ):
        lines.append(f"  {_budget_row[0].lstrip('· ')}: {_budget_row[1]}")
    if result.minimal_test_count:
        lines.append(f"  minimal suite: {result.minimal_test_count} test(s) cover all kills + lines")
    if result.cover_standing != "full_matrix":
        from .audit import cover_standing_sentence

        lines.append(f"  redundant tests: not established — {cover_standing_sentence(result.cover_standing)}")
    if result.redundant_tests:
        lines.append(
            f"  PROPOSED removals ({len(result.redundant_tests)}, redundant for BOTH kills and "
            f"lines — confirm to delete, never auto): "
            f"{removal_text(result.redundant_tests, result.redundant_origins)}"
        )
        if note := hand_written_note(result.redundant_origins):
            lines.append(f"    {note}")
    if result.written_path:
        lines.append(f"  wrote: {_rel_path(result.written_path)}")
    if result.wiring:
        lines.append(f"  {result.wiring.message}")
    if result.written_path:
        lines.append(
            "  ▶ to run these tests: `pytest`   (only the generated ones: `pytest -m detective`; "
            'only your own: `pytest -m "not detective"`)'
        )
    # The generated test source is dumped only into the FILE report (show_tests) — never
    # to the terminal by default, where it buried the verdict. The tests live on disk.
    if show_tests:
        lines += _show_written(result.written_path)
    # The stable banner is ALWAYS the last line, so `tail`/scroll lands on the result.
    lines.append(final if final is not None else _final_banner(result))
    return "\n".join(lines)


def _write_converge_report(root: str, qualname: str, text: str, prefix: str = "converge") -> str:
    """Persist the FULL report to a readable file so the terminal can stay minimal.
    The complete detail — DOF, per-pass, every survivor, the generated test source — is
    one `cat` away. Returns a short path relative to root, or '' on failure (best-effort).

    ``prefix`` names the command that produced the text (``converge_f.txt``,
    ``decompose_f.txt``): a decompose that REFUSES used to leave no artifact at all,
    so the refusal could only be re-diagnosed by re-running it."""

    safe = qualname.replace("::", "__").replace("/", "_").replace(".", "_")
    d = os.path.join(root, _STATE_DIR, "reports")
    try:
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, f"{prefix}_{safe}.txt")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    except OSError:
        return ""
    return os.path.relpath(path, root)


def guards_pointer(code: str) -> str:
    """Where the uncovered lines the terse page capped are named in full (#142 item 4, pure — pinned).

    The row said "(+N more — all named in the action below)" under every ending, but only the gap ask
    (``close_the_gap``) carries the lines: under a step-budget floor (``repair_measurement``'s
    ``execution_budget`` route), a failing floor, a dead suite or any other ending the action names
    none, so the pointer was false.

      "action"   the ending is ``close_the_gap``: its block names every uncovered line
      "report"   every other ending: the lines are in the full report
    """
    return "action" if code == "close_the_gap" else "report"


def _format_converge_terse(
    result,
    report_path: str,
    root: str = ".",
    session_reason: str = "",
    attempted_inputs: tuple[str, ...] = (),
    decision: Decision | None = None,
) -> str:
    """The converge report: what got written, what is left, the ONE next action — then the
    greppable ``FINAL`` banner, which stays LAST.

    ``FINAL`` last is a downstream contract, not a layout choice: tooling tails this output to
    find the result, so the human action sits above it rather than after it. Everything
    verbose lives in the report file, which is always written regardless of `--full`.

    ``decision`` is the handler's record, passed through to `_converge_action`, which consumes it.
    The stale and cut endings below print before it is reached; their codes are in the record too
    (`converge_record_code`), and the handler has already recorded them. The FINAL line is the
    record's own (``decision.final``, D1b §7) wherever the record holds one, so the page prints the
    string the record carries and does not render it a second time.
    """
    fn = result.function
    rep = result.survivor_report
    final = decision.final if decision is not None and decision.final is not None else _final_banner(result)
    # A stale headline must not carry counts either — "26 behaviours · 0
    # pinned" is the invalid measurement wearing the headline's authority.
    stale = result.stale_target
    counts = "" if stale else _headline_counts(result, rep)
    lines = [_RULE, f"{fn} — converge{counts}", ""]
    lines += _engine_owned_rows(result.engine_ownership)

    # A stale run's rows would describe an invalid measurement — survivor
    # counts and line gaps computed against a file that changed under the run
    # (issue #17). The staleness story is the WHOLE report: what happened, the
    # one action, the stamped banner. Anything more is advice from a reading
    # the instrument itself has disowned.
    if stale:
        lines.append(_row("⚠ stale", "the target file changed while the run was measuring it"))
        if report_path:
            lines.append(_row(_FULL_REPORT_ROW, f"{report_path} (measurement invalid)"))
        lines.append("")
        lines.append("DO THIS:  re-run the same converge on the now-stable file — nothing")
        lines.append("       below the edit was measured; this run's numbers describe a")
        lines.append("       function that no longer exists.")
        lines.append("")
        lines.append(final)
        return "\n".join(lines)

    # A CUT run (issue #31) is the same class of story as stale: the measurement is PARTIAL,
    # so counts would misrepresent a half-run universe. Name the phase the wall ran out in,
    # the integration signal if the target flooded, and the one action — re-run with more
    # budget — then the banner. Non-gateable: no COMPLETE can appear below this.
    if result.budget_exhausted:
        phase = getattr(result, "cut_phase", "") or "a profiling phase"
        lines.append(_row("⚠ CUT", f"the aggregate deadline ran out during {phase}"))
        contained = getattr(result, "stdout_bytes", 0)
        if contained:
            lines.append(
                _row(
                    "· contained",
                    f"{contained:,} bytes the target printed to stdout — "
                    "integration/side-effecting; kept off this report",
                )
            )
        if report_path:
            lines.append(_row(_FULL_REPORT_ROW, f"{report_path} (measurement partial)"))
        lines.append("")
        lines.append("DO THIS:  re-run with a larger wall, e.g. --deadline 900 — or 0 to")
        lines.append("       disable it — on a target that genuinely needs longer. If the")
        lines.append("       target prints megabytes above, it is an integration function")
        lines.append("       that cannot be isolated in-process; that is the real finding.")
        lines.append("")
        lines.append(final)
        return "\n".join(lines)

    # The ending's code, read once: the capped rows below point at the action only when it names them.
    _ending_code = (
        decision.code if decision is not None else _converge_routing(result, rep, session_reason)[1]
    )
    floor = tuple(result.floor_failing_tests)
    if floor:
        # First, always (#114), as audit's FAILING NOW is: the suite disagrees with the code RIGHT NOW,
        # so converge wrote nothing, and every count below describes a suite that does not pass.
        lines.append(
            _row("⚠ FAILING NOW", f"{len(floor)} test(s) that reach this function fail on current code:")
        )
        lines.append(_row("", _first_n(floor, 4)))
    if result.written_path:
        # `_rel_path`, like the banner: converge stores ABSOLUTE paths, and a 90-character
        # /private/tmp/... string in a fixed-width column wraps and destroys the report.
        # The count of what WE wrote, not the minimal cover of everything covering this
        # function — see `_written_count`. This row names our file; the number beside it must
        # describe our file.
        written = _written_count(result)
        lines.append(
            _row(
                "✓ wrote",
                f"{written} test(s) → {_rel_path(result.written_path)}"
                if written is not None
                else _rel_path(result.written_path),
            )
        )
    if rep is not None and rep.killable:
        lines.append(_row("✗ still killable", f"{len(rep.killable)} — a witness exists for each"))
    if rep is not None and rep.unclassified:
        lines.append(_row("⚠ unclassified", f"{len(rep.unclassified)} — the search could not run on them"))
        lines.extend(_write_refused_rows(result.write_refused_survivors))
        lines.extend(_blocked_cause_rows(result.blocked_causes))
    if rep is not None and rep.step_budget_divergent:
        lines.append(
            _row(
                "⚠ divergent",
                f"{len(rep.step_budget_divergent)} — loop iterations exceeded step budget",
            )
        )
    _no_verdict = tuple(result.unresolved_mutants)
    # The mutants the memory cap stopped have a row of their own below (`⚠ memory cut`, a different
    # remedy); naming them here too would count the same mutants twice.
    if _other_no_verdict := tuple(pair for pair in _no_verdict if pair[1] != "memory_cut"):
        lines.append(_row("⚠ no verdict", _no_verdict_text(_other_no_verdict)))
        lines += _original_also_fails_rows(tuple(result.original_also_fails))
    lines += _shared_arguments_rows(result.shared_arguments)
    lines += _memory_cap_rows(result.memory_standing, result.memory_limit_mb, _no_verdict)
    # Not under a failing floor: classification was not RUN there (#114) — nothing it could classify
    # would be evidence about a suite that does not pass — so "produced no report" would misstate it.
    if rep is None and not result.functionally_complete and not floor:
        lines.append(
            _row("✗ unresolved", f"{result.final_survivors} — classification produced no survivor report")
        )
    if result.missing_lines:
        gap = list(result.missing_lines)
        # `_first_n`, not `gap[:8]`. The slice printed EIGHT line numbers under a header saying
        # eleven, with nothing marking the cut — GofL `Game.update_cell` rendered
        # "11 line(s): [93, 95, 97, 98, 100, 101, 104, 107]", and a reader who closes those eight
        # has closed the gap the report showed them and not the gap it counted. audit already used
        # the helper on the same fact; this row was the one place that did not, so the two commands
        # disagreed about how much they were disclosing (S1). The helper's own docstring is the
        # rule: "a list that stops at N with no marker reads as the WHOLE list." One row per standing
        # (#139): a line only a failing test runs is unproven, never "uncovered".
        lines += _missing_line_rows(gap, result.missing_line_standings)
        lines += _not_consulted_dynamic_rows(result.not_consulted_dynamic)
        lines += _unobserved_reach_page_rows(result, bool(rep is not None and rep.killable))
        # Name each uncovered line's OWN reach requirement (the branch it sits behind), so it is not
        # conflated with a mutant's kill input — the boundary mutant on `if x < 0` wants `x == 0`, but
        # the body is reached only when `x < 0`. Capped so the block stays inside its line budget. Only
        # for a line no test executes: one a test already runs has no reach requirement left to name.
        unexecuted = set(_unexecuted_lines(gap, result.missing_line_standings))
        guards = tuple((ln, guard) for ln, guard in result.missing_line_guards if ln in unexecuted)
        for ln, guard in guards[:3]:
            lines.append(_row("", f"line {ln} runs only when: {guard}"))
        # Disclose the cap, by this report's own rule — a bound that is not named reads as
        # "this is all of them". Three of seven printed silently, and the action block below
        # names every one, so the reader had no way to tell the row was a sample.
        if len(guards) > 3:
            where = "the action below" if guards_pointer(_ending_code) == "action" else "the full report"
            lines.append(_row("", f"(+{len(guards) - 3} more — all named in {where})"))
    if result.manually_unreachable:
        lines.append(
            _row("· line oracle", f"{result.manually_unreachable} statement(s) flagged unreachable (modulo)")
        )
    for stale in result.contradicted_line_flags:
        lines.append(_row("⚠ flag overridden", f"executed: {stale} — execution outranks the flag"))
    lines += _flag_contradiction_rows(_verdict_flag_pairs(rep))
    if rep is not None and rep.equivalent:
        # Two rows, not one (#36): "no input distinguishes them" is FALSE of a crash-only survivor —
        # an input does, by crash — and it was that false claim that sent a reader hunting for
        # the input. Each row states the one true thing about its own class, from the named
        # partitions the banner and verdict also consume (single source).
        if unproven := rep.plain_candidate_equivalent:
            lines.append(_row("· unproven-equiv", f"{len(unproven)} — {_UNPROVEN_EQUIV_BASIS}"))
        if identical := rep.identical_to_original:
            lines.append(_identical_row(len(identical)))
        if history := rep.history_dependent:
            lines.append(
                _history_row(len(history), sum(1 for v in history if v.history == "second_call_pair"))
            )
        if crash_only := rep.crash_only:
            undetected = _crash_only_undetected(rep)
            lines += _crash_only_rows(len(crash_only) - undetected, undetected)
            lines += _detected_by_rows(_verdict_detected_by(rep))
        # F2: the caveat must reach the DEFAULT surface too, not only the verbose report — this is the
        # surface that invites a `flag`, and a survivor above may be killable-with-harder-input, not
        # equivalent. The SAME decision the verbose path uses, so the two cannot drift on when to caution.
        _caveat = candidate_equivalent_caveat(
            getattr(result, "structural_difficulty", ""),
            rep.inputs_expressible is not False,  # only a DEFINITE False is a fixture; None=unknown
            bool(rep.plain_candidate_equivalent),
            any(not v.reached for v in rep.plain_candidate_equivalent),
            _takes_arguments(rep),
        )
        if _caveat == "fixture":
            lines.append(
                _row(
                    "⚠ fixture",
                    "a survivor above may be KILLABLE with a hand-built object, not equivalent — inputs "
                    "have no --input form; write a differential test before you `flag` (full report)",
                )
            )
        elif _caveat == "structural":
            lines.append(
                _row(
                    "⚠ structural",
                    "a survivor above may be KILLABLE, not equivalent — confirm over a nested/cross-"
                    "referential --input (or a branch no input reached) before you `flag` (full report)",
                )
            )
    # The target printed to stdout while being measured, all contained off this channel
    # (issue #31). Named on EVERY run that produced output — not just cut ones — because a
    # function that traces/prints is side-effecting whether or not its return also pinned:
    # the row is the honest "this is an integration target" signal, sized so a 4KB debug
    # print reads differently from a multi-MB tracing flood.
    if contained := getattr(result, "stdout_bytes", 0):
        lines.append(
            _row(
                "· contained",
                f"{contained:,} bytes the target printed to stdout — "
                "integration/side-effecting; kept off this report",
            )
        )
    # Refused goldens are a residual the USER can act on (supply inputs or a
    # tmp fixture), so they earn a terse row like every other residual class;
    # the full report names each call and touched path (issue #23).
    if coupled := result.environment_coupled:
        lines.append(
            _row(
                "· env-coupled",
                f"{len(coupled)} golden(s) refused — environment-dependent (clock / PID or environment / "
                "default-path I/O / transitive write / a spawn, signal or limit); see report for the "
                "exact reason per capture",
            )
        )
    # Static environment-read gating on a live line gap: a distinct residual class from the
    # golden-refusal row above — those lines cannot be reached by ANY --input, so they are a
    # fixture/manual hand-back, not an input to author.
    if (gated := result.environment_gated) and result.missing_lines:
        _held = decision.run_universe if decision is not None else UniverseOptions()
        lines.append(
            _row(
                "· env-gated",
                env_gated_row_text(
                    environment_gate_kind(list(gated), _held.clock is not None, bool(_held.env)),
                    len(gated),
                ),
            )
        )
    # Shape-hazardous tests held out of the speculative search (shaped-defer): a NAMED disclosure so a
    # residual is never silently attributed to the code when a deferred test might have killed it.
    if deferred := getattr(result, "deferred_shaped", 0):
        lines.append(
            _row(
                "· deferred-shaped",
                f"{deferred} isolation-hazardous test(s) held out of the widen search "
                "(subprocess/thread/signal/custom-collector) — a residual MAY be killable by one; "
                "re-run with --include-shaped to trace them",
            )
        )
    # The applicability bound (`engine.widen_admission`): collected tests with no static path to this
    # function were neither widened nor harvested. The boundary of the floor measurement, STATED — not
    # a knob (there is no opt-in) and not a gap: a missed dynamic reacher under-counts the floor (one
    # redundant generated test), never the ceiling.
    if skipped := result.not_consulted:
        lines.append(
            _row(
                "· not consulted",
                f"{skipped} collected test(s) have no static path to this function — not traced "
                "(a missed dynamic reacher costs a redundant generated test, never a certificate)",
            )
        )
    # The argument-order budget (Wesker policy 7). Reads the DECISION the result carries, never
    # re-derived from the count — the withheld number is shown as its evidence.
    if _label_and_text := _swap_budget_row(
        getattr(result, "swap_budget", "not_budgeted"), getattr(result, "swap_withheld", 0)
    ):
        lines.append(_row(*_label_and_text))
    if report_path:
        lines.append(_row(_FULL_REPORT_ROW, report_path))
    lines.append("")
    lines += _converge_action(result, rep, root, report_path, session_reason, attempted_inputs, decision)
    lines.append("")
    lines.append(final)
    return "\n".join(lines)


def candidate_equivalent_caveat(
    structural_difficulty: str,
    inputs_expressible: bool,
    has_candidate_equivalent: bool,
    has_unreached_candidate: bool,
    takes_arguments: bool = True,
) -> str:
    """Which caveat a CANDIDATE-EQUIVALENT survivor warrants — ``"none"`` / ``"fixture"`` / ``"structural"``
    (F2/#67 — pure, pinned). It must reach EVERY surface that invites a ``flag`` (the terse default AND the
    verbose report) or the default invites the flag while the caution lives only in the verbose one (the F2
    measurement/decision gap), so the decision is made ONCE here and both consume it.

    DERIVED from the canonical :func:`residual_disposition` so the caveat and the typed residual cannot
    disagree, and fed the two negative-entropy signals ``classify_survivors`` now carries (§6, the
    expressibility boundary; Def. 1.4's RIP):

      * ``inputs_expressible`` False ⇒ a domain-object function: no ``--input`` differentiates, so a
        candidate-equivalent needs a hand-built differential FIXTURE — ``residual_disposition`` →
        ``fixture_residual`` → ``"fixture"`` (the serialize_rule case).
      * ``has_unreached_candidate`` True (or a ``deep_structural`` shape) ⇒ a reaching ``--input`` exists
        the search did not construct — ``residual_disposition`` → ``structural_residual`` → ``"structural"``.
      * otherwise (reached ∧ expressible) ⇒ ``candidate_equivalent``, flag OK → ``"none"``.

    The gate is CANDIDATE-EQUIVALENT presence specifically: a crash-only survivor is a ``value_residual``
    (a crash input DOES distinguish it), excluded by the ``has_candidate_equivalent`` flag — never
    mistaken for a residual with no distinguishing input.

    ``takes_arguments`` False (D#140) is ``"none"``: both caveats send the reader after an input or an
    object to pass, and a function that takes no argument has neither; its one call was run. Measured
    on `version()`: "confirm over a nested / cross-referential `--input`" for a function with no
    parameter.
    """
    from .equivalence import residual_disposition

    if not has_candidate_equivalent or not takes_arguments:
        return "none"
    # reached is per-survivor; if ANY candidate-equivalent is unreached the residual is structural.
    disp = residual_disposition(
        False,
        False,
        structural_difficulty,
        reached=not has_unreached_candidate,
        inputs_expressible=inputs_expressible,
    )
    if disp == "fixture_residual":
        return "fixture"
    if disp == "structural_residual":
        return "structural"
    return "none"


# `write_refused_residual`'s codes → the route converge takes for each (#105). Any other code, "none"
# included, is no write-refused residual and falls through to the routes below.
_WRITE_REFUSED_ROUTE = {"open": "pin_write_refused", "detected": "write_refused_detected"}


_EXAMPLE_CLOCK_EPOCH = 1700000000.0
_ENV_GATE_ROUTE = {
    "clock": "declare_clock",
    "clock_env": "declare_clock",
    "env": "declare_env",
    "fixture": "environment_fixture",
    "process_state": "environment_fixture",
}


def environment_gate_kind(reads: list[str], clock_supplied: bool, env_supplied: bool) -> str:
    """What gates an uncovered line, as a named code (#101, pure — pinned). ``reads`` is the function's
    `environment_reads` (state a caller's ARGUMENT cannot set); the two flags say which capability the
    run already declared.

    `converge_next_action` had no such input: ``environment_gated`` was only a caveat prepended to the
    action, so a clock-gated residual was routed to an ``--input`` that no value of an argument could
    make reach the line, while the command that does (``--clock``) was computed and printed elsewhere.
    The remedies differ by what the read is, so the states never share a code:

      "none"      no read is left uncovered (none exists, or every one is covered by the capability the
                  run declared): the gate, if any, is an argument — ``--input`` is the ask
      "clock"     a ``time.``-rooted clock read is uncovered and no ``--clock`` was declared: a freeze
                  covers it (`capabilities.clock_covers`)
      "env"       a process-environment read is uncovered and no ``--env`` was declared
      "clock_env" both of the above
      "process_state"
                  an uncovered read of the interpreter's own state (``sys.modules``, ``sys.path``,
                  ``sys.flags``, ``sys.version*``, ``platform.*``; `capabilities.process_state_covers`) and
                  nothing declarable: a test that controls that state reaches the line, and — unlike a
                  "fixture" read — it also withholds every golden (the value describes the process that ran
                  it), so a witness `--input` cannot be pinned either (#96, #140 item 2)
      "fixture"   an uncovered read no declarable capability covers (the filesystem, the PID, entropy,
                  ``datetime.now()``): only a fixture or a hand-written test reaches the line

    A declarable capability outranks ``fixture`` when both are present: declaring it changes what is
    known, and the next run names what remains."""
    from .capabilities import clock_covers, env_covers, process_state_covers

    clock = env = other = process = False
    for read in reads:
        if clock_covers(read):
            clock = clock or not clock_supplied
        elif env_covers(read):
            env = env or not env_supplied
        elif process_state_covers(read):
            process = True
        else:
            other = True
    if clock and env:
        return "clock_env"
    if clock:
        return "clock"
    if env:
        return "env"
    if process:
        return "process_state"
    return "fixture" if other else "none"


def env_gated_row_text(kind: str, reads: int) -> str:
    """The terse `· env-gated` row's words, from `environment_gate_kind`'s code (pure — pinned).

    The row said "fixture/manual, not --input" for every read, directly above a `DO THIS … --clock` for a
    clock read that `--clock` covers. The row and the action block must name one remedy, so the row takes
    the same code the ladder routes on:

      "clock"          a freeze covers the read: `--clock`
      "env"            a declared variable covers it: `--env`
      "clock_env"      both
      "process_state"  the interpreter's own state: a test that controls it
      "fixture"        a read no capability covers: a fixture or a hand-written test
      "none"           every read is already covered by what this run declared
    """
    head = f"{reads} read(s) gate uncovered line(s) — "
    return head + {
        "clock": "`--clock` covers them, not --input",
        "env": "`--env` covers them, not --input",
        "clock_env": "`--clock` and `--env` cover them, not --input",
        "process_state": "a test that controls the interpreter state, not --input",
        "fixture": "fixture/manual, not --input",
        "none": "covered by what this run declared (--clock/--env); not an --input",
    }.get(kind, f"unrecognised gate kind {kind}")


def environment_route(env_gate: str, has_line_gap: bool, has_killable: bool) -> str:
    """The route an external-state read forces on the next action, or "" for none (#142, pure — pinned).

    Lifted out of `converge_next_action` so the verb that NAMES converge (`audit`'s closing block) asks the
    same question converge answers, instead of promising what converge will not do.

    A declarable capability (``declare_clock`` / ``declare_env``) is the precondition of ANY sound test of
    the function (an uncovered clock or env read makes every golden inadmissible), so it outranks killable
    mutants too; a fixture only outranks the gap ask when a line gap is open and no killable witness is left
    to pin. A process-state read (``process_state``) outranks the witness as well: its goldens are all
    refused (the value describes the interpreter that ran it), so the witness `--input` the gap ask would
    print cannot be pinned, and a function that takes no argument is never asked for one (D#140 item 2).
    """
    gated = _ENV_GATE_ROUTE.get(env_gate, "")
    if (
        gated in ("declare_clock", "declare_env")
        or (gated and has_line_gap and not has_killable)
        or env_gate == "process_state"
    ):
        return gated
    return ""


def audit_writes_text(route: str) -> str:
    """What audit's close_the_gap `· Writes` row may say of the converge it names (#142, pure — pinned).

    ``route`` is `environment_route`'s code for the same function. "" means converge writes tests; the
    others mean the converge it names hands back to the reader first, so "writes the missing tests" would be
    false: it names the capability to declare, or the fixture a test must build, and writes nothing for that
    part.
    """
    if route == "declare_clock":
        return "nothing yet: the function reads the clock; converge asks for --clock first."
    if route == "declare_env":
        return "nothing yet: the function reads the environment; converge asks for --env first."
    if route == "environment_fixture":
        return (
            "nothing for the part behind the external state it reads: converge names the fixture a test "
            "must build and hands back."
        )
    return "the missing tests, and wires them into pytest."


def converge_next_action(
    standing: str,
    session_reason: str,
    has_killable: bool,
    has_line_gap: bool,
    wrote_runnable_suite: bool = False,
    inputs_expressible: bool | None = None,
    load_failed: bool = False,
    needs_sample: bool = False,
    has_diverged: bool = False,
    write_refused: str = "none",
    env_gate: str = "none",
    unconsulted_only: bool = False,
    reach_unobserved_only: bool = False,
) -> str:
    """Converge's ONE next action, given whether the SUITE ITSELF ran (pure — pinned).

    The defect this exists to stop, reproduced in a directory with no pytest config:

        WARNING: pytest collected no tests — the live suite has nothing to run.
        ...
        DO THIS:  detective converge 'spine.py::spine' --input "(3,)" --input "(2,)" --input "(4,)"

    Running that advice literally produced byte-identical output — still ``0/11 killed``. The
    warning at the top had already NAMED the cause; the action block re-derived a narrower proxy
    (uncovered lines exist ⇒ ask for inputs) and sent the reader into a loop that cannot close.
    Adding a pytest config took the same target to ``✓ COMPLETE · 11/11``, and ``detective regime``
    already prints the correct remedy — so every part of the answer existed and none of it
    reached the decision.

    The signal was MEASURED and the decision did not CONSUME it: `_run_live` fills a
    `diagnostic` dict, writes the warning, and then falls back to `_run(args)` with the dict
    left behind as a local. Nothing downstream could see it, and `synthesized_only` is True in
    BOTH the healthy case (a real suite, no test reaches this function) and the broken one
    (no suite at all), so the renderer had no way to tell them apart.

    The certificate STANDING is consumed FIRST (`stale` / `ungateable` / `unverified`), so this
    renderer cannot drift from `ConvergeResult.complete` and the MCP surface the way it once did —
    a run whose target moved, or whose written suite did not verify, printed DONE because this path
    re-derived a narrower proxy that could not see either. The states, ordered by what outranks what:

    ``rerun_stale`` — the target changed while converge measured it. The counts describe a source
      that no longer exists, so they are meaningless, not small; no `--input` closes a moved gap.
    ``repair_measurement`` — the measurement is ungateable (cut / uncontained worker). Not a verdict.
    ``fix_verification`` — the generated suite did not run green under real pytest. A perfect score
      over a suite that does not run is not a certificate.
    ``fix_failing_test`` — a test that is this function's business fails on current code (#114). The
      SAME code audit's ladder gives the same fact, because it is the same remedy: whether the TEST or
      the CODE is wrong is a person's call, and converge wrote nothing over the disputed floor.
    ``settled`` — NOTHING OUTSTANDING, and this outranks every reason. `session_reason` describes
      the collection at the START of the run, and converge can finish a run that began with no
      collectable suite: it synthesizes tests, writes them, and re-profiles. Ranking the reason
      first would print "fix your regime" directly above a green certificate.
    ``install_pytest`` — pytest is not importable. Nothing runs; no input is relevant.
    ``fix_load`` / ``provide_sample`` / (``close_the_gap`` via the block route) — the measurement
      could not RUN over the target: the module would not import, no input reached the function, or
      a parameter has no literal form. Delegated to `measurement_block_route`, which audit consults
      from the same report. These were ABSENT from this list while being computed inside the
      `session_reason` branch — an ordering nobody could read here, and the gap that let one shared
      derivation answer differently on two commands (R3).
    ``fix_collection`` — pytest ran and collected nothing, errored, or crashed, AND a residual is
      still open. THE ORDER IS THE POINT: this outranks a line gap, because with no suite the gap
      is not closable by any argument the reader can supply. Ranking the gap first is the
      originally observed bug.
    ``pin_write_refused`` — the only residual is survivors the search could not run because the
      function writes files (#105), and nothing in the suite detects at least one of them
      (`write_refused_residual` reads ``open``). An `--input` is run speculatively like an invented one
      and its write is refused the same way, so the gap ask below would be a loop. The person writes
      the test, with paths under tmp_path, that fails under each named change.
    ``write_refused_detected`` — the same residual, and the suite detects every one, by crash
      (``detected``). Whether a value assertion could also pin one was not searched, and nothing
      Detective runs or takes as input classifies them: a hand-back naming each, never DONE over the
      Incomplete FINAL they leave, and never a `flag` offer for a survivor no search judged.
    ``environment_fixture`` over a process-state read (``env_gate`` ``process_state``) is also returned when a
      killable witness is open: no golden can capture the interpreter's own state, so the witness is not an
      ask a person can close with an `--input`.
    ``declare_clock`` / ``declare_env`` / ``environment_fixture`` (#101) — the only residual is a line
      gap and ``env_gate`` (`environment_gate_kind`) says what gates it: a declarable clock (``--clock``
      closes it), a declarable process environment (``--env``), or a read no capability covers (a
      fixture or a hand-written test). Ranked below every measurement block and above the gap ask: an
      ``--input`` cannot reach a line gated by state no argument sets, and the loop guard used to catch
      that only after the run was spent. A declarable capability outranks killable mutants too (an uncovered
      clock or env read makes every golden inadmissible); the fixture hand-back yields to a killable
      witness, which is real.
    ``consult_named_tests`` (#107, #77) — the only residual is lines open because tests that dispatch by a
      computed name were never consulted (`audit.unconsulted_gap_standing` reads ``unconsulted_only``): no
      killable mutant, and no line of another standing. converge writes a test from an input for a line no
      consulted test runs, and a named test may already run this one, so `close_the_gap` would be a command
      that changes nothing. Ranked beside ``env_gate`` and above the gap ask; with a killable mutant open
      the gap ask is right and the tests are named beside it.
    ``observe_reach`` (Wesker#17) — the only residual is lines open because a consulted test's reach was not
      fully observed (`audit.unconsulted_gap_standing` reads ``reach_unobserved_only``): unknown, never
      uncovered, and no `--input` applies. Ranked with ``consult_named_tests``.
    ``close_the_gap`` — the suite runs and a real residual remains. Witnesses and `--input` are
      the documented interface, and here they actually work.

    `session_reason` is empty whenever the live suite DID run, so the healthy path is the
    default and an older Wesker that reports no reason degrades to exactly the previous
    behaviour rather than to a spurious refusal.
    """
    # `standing` is `certificate_standing`'s resolved code — one value, consumed not re-derived —
    # so these checks are order-independent and read the SAME bar as `complete` and the MCP surface.
    if standing == "stale":
        return "rerun_stale"
    if standing in UNGATEABLE_STANDINGS:
        return "repair_measurement"
    if standing == "floor_failing":
        return "fix_failing_test"
    if standing == "unverified":
        return "fix_verification"
    if not (has_killable or has_line_gap or has_diverged):
        return "settled"
    if has_diverged and not (has_killable or has_line_gap):
        return "step_budget_divergent"
    if session_reason == "pytest_missing":
        return "install_pytest"
    # A measurement that could not RUN over the target has its own escape (module would not import
    # -> fix_load; a param with no literal form -> close_the_gap; a loaded module no input reached
    # -> provide_sample), shared with audit via `measurement_block_route` so the two commands can
    # never diverge on the same report (Finding E). All signals default off, so a caller/Wesker
    # that supplies none keeps the previous behaviour (#60 unnamed-capability contract).
    #
    # CONSULTED UNCONDITIONALLY (R3). It used to sit inside `if session_reason:` — a condition about
    # the BASELINE collection at the start of the run, which has nothing to do with whether the
    # measurement could run over the target. So on any repo whose suite collects cleanly, none of
    # these escapes was reachable: `fix_load` could not fire, and an inexpressible param or an
    # unreached function fell through to the generic `close_the_gap`. audit consulted the same
    # derivation with no such guard, which is how one shared decision still produced two different
    # answers for one report — the very drift it was written to end.
    #
    # BELOW `settled` on purpose, not above it. `test_settled_still_outranks_every_new_override`
    # pins that a finished run is never handed a remedy, and that is right: these signals describe
    # obstacles to measuring, and a run that measured everything has no obstacle left to report.
    # The latent case that argued for hoisting higher — a load-failed target with no line gap
    # reaching `settled` — is closed one layer up instead, where it belongs: `target_load_failed`
    # makes the measurement ungateable, so `standing` returns `repair_measurement` above (R1).
    if write_refused in _WRITE_REFUSED_ROUTE:
        return _WRITE_REFUSED_ROUTE[write_refused]
    _block = measurement_block_route(load_failed, inputs_expressible, needs_sample)
    if _block:
        return _block
    if session_reason:
        #   · THIS run synthesized and wrote a runnable suite, so the empty-baseline reason is now
        #     STALE: the residual is closable by --input exactly as if a suite had pre-existed.
        #     This is the arc-dsl run-1 spiral — migrate re-prescribed over a suite just written.
        if not wrote_runnable_suite:
            return "fix_collection"
    if gated := environment_route(env_gate, has_line_gap, has_killable):
        return gated
    if unconsulted_only and not has_killable:
        return "consult_named_tests"
    if reach_unobserved_only and not has_killable:
        return "observe_reach"
    return "close_the_gap"


def repair_measurement_route(
    cut_reasons: tuple[str, ...],
    has_collection_conflicts: bool = False,
    budget_exhausted: bool = False,
    isolated: bool = False,
) -> str:
    """Which repair a CUT / ungateable measurement needs, most-blocking first (#F, pure — pinned).

    `converge_next_action` returns ``repair_measurement`` for ANY ungateable standing; this names the
    SPECIFIC remedy from the typed ``cut_reasons`` (validity.CUT_REASONS) instead of the old ladder that
    read two raw booleans and dumped everything else into a ``--trace-budget 0`` catch-all. That
    catch-all was the conorheins spiral: a COLLECTION-FAILURE cut (a reaching test could not import) got
    the remedy for a TIMEOUT cut, which changes nothing, so the command re-emitted the same advice
    forever. The typed reason and its remedy already exist (validity.cut_reason_sentence); this consumes
    them.

    Returns a named route (the render maps it to a command + a ``cut_reason_sentence`` why):
      * ``fix_routing``    — routing, the applicability bound, raised (#91), so no test ran: every count
                             is an empty observation. The remedy acts on the ERROR (an incompatible Wesker
                             install, or a defect to report), never on a budget, an input or the regime.
      * ``regime``         — an ambiguous module identity: the live collection resolved one name to more
                             than one file. ``detective regime`` is the move.
      * ``fix_collection`` — a test file failed to COLLECT (an import error). No trace/deadline budget
                             fixes a missing import; fix the collection error (run under the venv that
                             has the dep) and re-run. This is the reason the catch-all hid.
      * ``deadline``       — the aggregate deadline was exhausted: re-run with a larger ``--deadline``.
      * ``trace_budget``   — a genuine trace cut (coverage truncated / sampled / uncontained worker / an
                             unnamed engine refusal): re-run unbounded. The old default, now the residual
                             rather than the catch-all.
      * ``mutant_phase``   — the engine named WHICH mutant phase failed (construction / installation /
                             entry). Three different remedies, each carried by its own
                             ``cut_reason_sentence``; the render defers to them rather than inventing a
                             fourth. Distinct from ``inspect_refusal``, which means the opposite: the
                             engine refused and named nothing we understand.
      * ``fix_original_failure`` — every test failing under some mutant fails against the unmutated code too:
                             the test fails at baseline (or the record names none): decide whether the TEST or
                             the CODE is wrong. Reached as a lead only when no failing test leads the page
                             (`reasons_beyond_floor`), or beside a measurement that could not run.
      * ``restore_shared_state`` — the same, but the test PASSES at baseline and fails the original only in
                             the state a mutant's run left behind: the repair is in the test;
                             --isolated does not clear it.
      * ``execution_budget`` — a mutant reached a step budget or a wall-clock bound: inspect the execution and
                             its allowance.
      * ``memory_cap``     — a mutant went over the isolated worker's memory cap (Wesker #45): one mutant with
                             no verdict, the function fully evaluated. Raise ``--mem-limit-mb`` only if the
                             tests legitimately need more than the cap; otherwise the stop is the right
                             outcome. A hand-back either way, never a command.
      * ``write_authority`` — a test run under some mutant tried to write outside its write authority
                             and was prevented (#105): those mutants have no verdict, and the remedy is
                             in the test (keep its writes in its temporary directory), never a re-run.

    ``has_collection_conflicts`` / ``budget_exhausted`` are raw-field fallbacks for a result whose engine
    reports the boolean but not the typed reason (older Wesker, #60): they only ADD their route, never
    suppress a typed one. ``collection_incomplete`` has no raw fallback, so an engine too old to report
    it degrades to ``trace_budget`` — exactly the previous behaviour.

    ORDER — WESKER'S PHASE PRECEDENCE, NOT DETECTIVE'S PREFERENCE (S14b). The ladder ranks:
    run-level blockers (nothing was measured, or the test FLOOR is wrong) → mutant-phase failures →
    measurement PARTIALITY. The middle band is new, and it is where this ladder used to invert its
    own engine. `Wesker.engine.mutant_disposition` fixes the precedence and says why: "earliest
    failed phase first — each answers a question the later ones presuppose", ordering
    ``harness_error`` → ``not_installed`` → ``not_entered`` → ``cut``. ``coverage_truncated`` IS the
    ``cut`` family, and it sat ABOVE all three while they had no branch at all, so every partiality
    reason outranked every mutant-phase one. Measured before the fix:

        (mutant_construction_failed, budget_exhausted) -> deadline
        (mutant_not_installed, sampled_universe)       -> enumerate
        (coverage_truncated, mutant_not_entered)       -> trace_budget

    The first is the clearest: the engine could not BUILD the mutant — its sentence says report a
    defect, "it measures the engine, not your suite" — and the operator was sent to raise a
    deadline. A mutant that was never constructed, installed or entered is not evidence about
    coverage depth, which is exactly what "the later ones presuppose" means.
    """
    # FIRST, because nothing downstream of a failed import is meaningful: no mutant was evaluated,
    # so no other reason on the run describes anything. Added with R3 — R1 introduced the reason
    # and did not teach this route about it, so a load-failed measurement fell through to
    # `inspect_refusal` and got "inspect the reported engine failure" for an import error, while
    # audit named the missing dependency from the same report (S7).
    if "target_load_failed" in cut_reasons:
        return "fix_load"
    # SECOND, for the same reason (#91): routing is the applicability bound, so when it fails NO test
    # runs, and every reason below describes a measurement that observed nothing. Taught here with the
    # reason itself — S7 was `target_load_failed` added without this branch, falling to the residual.
    if "routing_failed" in cut_reasons:
        return "fix_routing"
    if "ambiguous_module_identity" in cut_reasons or has_collection_conflicts:
        return "regime"
    if "collection_incomplete" in cut_reasons:
        return "fix_collection"
    # THE MUTANT-PHASE BAND (S14b) — above every partiality reason, in Wesker's own precedence.
    # These three had no branch, so they reached `inspect_refusal` only as the residual and lost to
    # anything below. `mutant_disposition`: "earliest failed phase first — each answers a question
    # the later ones presuppose". A mutant never built, never bound, or never called is not
    # evidence about coverage depth, so the depth's remedy must not lead over it.
    # A capture AT IMPORT (#18: a decorator, an alias, a constant, a handler dict, a default argument): an
    # in-process install rebinds names the capture never reads, so no test through it can enter a mutant,
    # and an isolated run installs the mutant at import (Wesker's robust mode), which IS the repair. Only
    # for a mutant that was BUILT (a construction failure is a defect to report first) and only
    # in-process: an isolated run that still reads one has had the repair, so it stays a floor.
    if (
        any(reason in HOOK_REPAIRABLE_REASONS for reason in cut_reasons)
        and "mutant_construction_failed" not in cut_reasons
        and not isolated
    ):
        return "isolate"
    if (
        "mutant_construction_failed" in cut_reasons
        or "mutant_not_installed" in cut_reasons
        # The whole not-entered family (#77): one reason per cause, each with its own repair sentence.
        or any(reason in NOT_ENTERED_REASONS for reason in cut_reasons)
    ):
        return "mutant_phase"
    if "nonreproducible_in_process" in cut_reasons:
        return "reprofile"
    # `nested_measurement` joins the in-process refusals (#80): a test that runs the engine inside a
    # held evaluation is refused, not waited into a deadlock, and an isolated worker — whose parent
    # holds no evaluation — measures it. Unrouted, it fell to `inspect_refusal` and was printed twice.
    if (
        "uncontained_worker" in cut_reasons
        or "containment_unknown" in cut_reasons
        or "refuse_signal" in cut_reasons
        or "refuse_subprocess" in cut_reasons
        or "refuse_thread" in cut_reasons
        or "refuse_collector" in cut_reasons
        or "refuse_fixture" in cut_reasons
        or "nested_measurement" in cut_reasons
    ):
        return "isolate"
    # A prevented write (#105) is a per-mutant outcome like the two below, with its own remedy: the
    # TEST must keep its writes inside its temporary directory; no budget or isolation changes it.
    if "write_outside_authority" in cut_reasons:
        return "write_authority"
    # An original that fails the same tests a mutant fails (Wesker, KNOWABILITY Def. 2.3): two causes, two
    # routes. A test that fails at baseline (or no cause established) is a person's call about the test or
    # the code; a test that passes at baseline and leaks state is repaired in the test.
    if "original_also_fails_failing_test" in cut_reasons or "original_also_fails" in cut_reasons:
        return "fix_original_failure"
    if "original_also_fails_shared_state" in cut_reasons:
        return "restore_shared_state"
    if "step_budget_exceeded" in cut_reasons or "mutant_wall_undetermined" in cut_reasons:
        return "execution_budget"
    # A mutant the isolated worker's memory cap stopped (Wesker #45) is its own route: neither the
    # execution bound's remedy (inspect the allowance) nor a re-run applies; the one repair, a larger cap,
    # is right only if the tests need more than it.
    if "memory_cut" in cut_reasons:
        return "memory_cap"
    if "budget_exhausted" in cut_reasons or budget_exhausted:
        return "deadline"
    if "sampled_universe" in cut_reasons:
        return "enumerate"
    if "coverage_truncated" in cut_reasons:
        return "trace_budget"
    return "inspect_refusal"


# Which reasons each route's remedy actually ADDRESSES. Everything else live on the run is named
# separately (`_also_live_rows`) instead of going unmentioned. Routes absent here already render
# every reason, so they have nothing left over.
_ROUTE_ADDRESSES: dict[str, tuple[str, ...]] = {
    "fix_load": ("target_load_failed",),
    "fix_routing": ("routing_failed",),
    "fix_collection": ("collection_incomplete",),
    "regime": ("ambiguous_module_identity",),
    "deadline": ("budget_exhausted",),
    "trace_budget": ("coverage_truncated",),
    "isolate": (
        "uncontained_worker",
        "containment_unknown",
        "refuse_signal",
        "refuse_subprocess",
        "refuse_thread",
        "refuse_collector",
        "refuse_fixture",
        "nested_measurement",
        *HOOK_REPAIRABLE_REASONS,
    ),
    # These two render EVERY reason in their own stop line (`"; ".join(... for r in reasons)`), so they
    # address all of them; absent from this table they fell to the conservative default below and each
    # reason printed twice (#80, measured on nested_measurement before it was routed to `isolate`).
    "inspect_refusal": CUT_REASONS,
    "reprofile": CUT_REASONS,
    "fix_original_failure": ("original_also_fails_failing_test", "original_also_fails"),
    "restore_shared_state": ("original_also_fails_shared_state",),
}


def _open_work_rows(result, rep) -> list[str]:
    """The other open work an unresolved measurement leaves unnamed (#142 item 4): the page's capped rows
    count uncovered lines and equivalents, and a repair block that names none of them leaves them without
    a next step. Names them and says why they wait; empty when nothing else is open."""
    parts = []
    if result.missing_lines:
        parts.append(f"{len(result.missing_lines)} uncovered line(s)")
    candidates, crash_only = _residual_counts(rep) if rep is not None else (0, 0)
    if candidates:
        parts.append(f"{candidates} unproven-equivalent")
    if crash_only:
        parts.append(f"{crash_only} crash-only")
    if not parts:
        return []
    return [
        _row("· Also open", " · ".join(parts)),
        _row("", "named in the full report; neither an input nor a flag is for them until the"),
        _row("", "measurement above is resolved."),
    ]


def _also_live_rows(reasons: tuple[str, ...], route: str) -> list[str]:
    """Every cut reason the leading remedy does NOT address, named (S14a).

    `measurement_cut_reasons` is plural on purpose, and says why: "A run can be cut for more than
    one reason at once, and reporting only the first makes the second invisible to whoever fixes
    the first — they re-run, hit the next refusal, and have no way to know it was always there."

    The engine computed plural and three renders showed ZERO reasons (`regime` / `deadline` /
    `trace_budget` printed a command and a hardcoded why-line) while two hardcoded a single one
    (`fix_load`, `fix_collection`). So a run cut several ways disclosed only its leading remedy —
    the Finding F spiral in a new spelling, since raising the budget the output asked for left the
    other cause in place with nothing having named it. Observed on
    (coverage_truncated, mutant_not_entered): the operator got `--trace-budget 0` and the words
    "mutant_not_entered" appeared nowhere.

    Whatever LEADS is a separate question (S14b, the ladder's order). This is the half that is true
    under any order: the rest must still be named.
    """
    rest = [r for r in reasons if r not in _ROUTE_ADDRESSES.get(route, ())]
    if not rest:
        return []
    return [
        _row("· Also live", f"{rest[0]} — {cut_reason_sentence(rest[0])}"),
        *[_row("", f"{r} — {cut_reason_sentence(r)}") for r in rest[1:]],
        _row("", "fixing the cause above does NOT clear these; they were always live."),
    ]


def measurement_block_route(
    load_failed: bool,
    inputs_expressible: bool | None,
    needs_sample: bool,
) -> str:
    """The next action when the MEASUREMENT could not run over the target (#E, pure — pinned).

    Shared by converge (`converge_next_action`) AND audit (`_audit_action`) so the two commands can
    never diverge on the same survivor report — the sibling-path drift Finding E found, where audit
    said the generic "converge writes the missing tests" on an unloadable module while converge named
    the missing dependency. Both consult THIS one derivation.

    Returns a named block code, most-blocking first, or ``""`` when nothing blocks the measurement (the
    caller then proceeds to its OWN next-action ladder):
      * ``fix_load``       — the module would not IMPORT (a missing dep / broken sibling). Nothing ran;
                             no ``--input`` runs without the module, and ``regime --migrate`` cannot fix it.
      * ``close_the_gap``  — the search ran but a param has no literal form (``inputs_expressible`` is
                             False): the move is a real-sample TEST, which the caller's gap renderer
                             handles, never a collection remedy.
      * ``provide_sample`` — the module loaded and the search ran in-process, but NO input reached the
                             function (``inputs_expressible`` UNKNOWN — every candidate raised): the
                             survivor report names the move, a real sample.
      * ``""``             — the measurement ran; nothing blocks it. Proceed to the normal ladder.
    """
    if load_failed:
        return "fix_load"
    if inputs_expressible is False:
        return "close_the_gap"
    if needs_sample:
        return "provide_sample"
    return ""


def open_residual(complete: bool, divergent: bool, survivors_open: bool) -> bool:
    """Whether a killable or unclassified survivor is still open on a measurement (#101).

    The one reading of converge's ``has_killable`` (`_converge_blocked`) and of audit's `· Writes` row,
    which says what that converge will do. Audit passed its killable count instead, so a function with an
    unclassified survivor open read "converge hands back to a fixture" while converge's own ladder read
    `close_the_gap` and asked for inputs.

    ``complete`` is the completeness flag: converge's `functionally_complete`, audit's `mutant_complete`
    (the same four survivor fields of the same report, and the certificate's admission). A divergent
    residual has its own hand-back, so there the flag, which divergence makes false, is not the question:
    ``survivors_open`` (a killable, unclassified or fenced survivor) is.
    """
    return survivors_open if divergent else not complete


def _converge_blocked(result, rep) -> bool:
    """Whether a killable or unclassified survivor is still open on a converge result.

    `functionally_complete` is the authoritative engine decision. A missing survivor report does not
    turn residual survivors into DONE — that was the exact measurement/decision split the routing
    exists to prevent, and it produced "DONE" above `FINAL ... Incomplete` on a live run. The decision
    is `open_residual`; this reads the converge result and its survivor report into it.
    """
    divergent = rep is not None and bool(rep.step_budget_divergent)
    survivors_open = (
        rep is not None and divergent and bool(rep.killable or rep.unclassified or rep.authored_fence)
    )
    return open_residual(result.functionally_complete, divergent, survivors_open)


def write_refused_residual(
    standings: list[str], unclassified: int, has_killable: bool, has_line_gap: bool
) -> str:
    """Whether converge's open residual is ONLY survivors a file write kept the search from, and whether
    the suite already detects them (#105, pure — pinned).

    ``standings`` are `audit.write_refused_survivors`' standings over the final survivor report, and
    ``unclassified`` that report's unclassified count. #105's first route sent every write-refused
    residual to WRITE TEST. On its own fixture (measured 2026-10-25) five of the six were already
    detected by crash, and the advice looped: a test written to its letter closed none of them, was
    called redundant and removed, and the advice returned. Split so the route tells the two apart:

      "open"      every unclassified survivor is write-refused, nothing is killable, no line is
                  uncovered, and nothing in the suite detects at least one: a test that fails under its
                  change closes it
      "detected"  the same residual, and the suite detects every one, by crash: whether a value pins
                  one was not searched, and nothing Detective runs or takes as input classifies them
      "none"      anything else: no write-refused survivor, or a mixed residual, which keeps its own
                  route
    """
    if not standings or has_killable or has_line_gap or len(standings) != unclassified:
        return "none"
    return "open" if "open" in standings else "detected"


def _floor_caused(result) -> bool:
    """Whether a converge result's cut is nothing but its failing floor's own doing (`floor_cause_standing`).

    Read from the SAME reasons and floor `ConvergeResult.standing` reads, so the page cannot rank an
    `original_also_fails` over the floor it is caused by while the standing ranks it beneath.
    """
    reasons = tuple(getattr(result, "validity_cut_reasons", None) or result.cut_reasons or ())
    floor = bool(result.floor_failing_tests)
    return floor_cause_standing(list(reasons), floor) == "floor_caused"


def _converge_routing(
    result, rep, session_reason: str = "", universe: UniverseOptions | None = None
) -> tuple[str, str]:
    """``(standing, next_action)`` — the certificate standing and `converge_next_action`'s code, read off
    a converge result once, for the decision record (`_converge_decision`).

    A dead suite OUTRANKS the gap. See `converge_next_action`: the gap ask was reached by re-deriving
    "uncovered lines exist" while the measured cause sat unread one layer up. The certificate STANDING
    is read through `certificate_standing` — the same call `complete` and the MCP renderer make — so
    the page cannot keep printing DONE over a stale target or a written suite that did not verify.
    getattr defaults keep a duck-typed / older result answering.

    `session_reason` defaults to empty — "the live suite ran" — so a caller and any older Wesker that
    reports no reason keeps exactly the previous behaviour.
    """
    from .converge import certificate_standing

    _ver = getattr(result, "verification", None)
    standing = certificate_standing(
        bool(result.functionally_complete),
        bool(getattr(result, "line_complete", not result.missing_lines)),
        bool(result.stale_target),
        _ver is not None,
        _ver is not None and bool(getattr(_ver, "ok", False)),
        bool(getattr(result, "admits_certificate", True)),
        # The same field `ConvergeResult.standing` consumes (#114), so this reading cannot drift from it.
        floor_failing=bool(result.floor_failing_tests),
        floor_caused=_floor_caused(result),
        # The reasons the measurement was refused, so an `ungateable` standing is NAMED when every one
        # is a mutant that reached no verdict (Wesker#27); the same tuple `ConvergeResult.standing` reads.
        cut_reasons=tuple(getattr(result, "validity_cut_reasons", ()) or ()),
    )
    # Signals that let the next action name the RIGHT escape instead of a catch-all `regime
    # --migrate`: whether THIS run wrote a runnable suite (an empty-baseline reason is then stale),
    # whether the input has a literal form (an ndarray/object param routes to a real-sample test),
    # and whether the module failed to IMPORT (a dep/sibling problem migrate cannot fix). All read
    # off the survivor report / result, defaulting to the previous behaviour when absent.
    _rep_expressible = getattr(rep, "inputs_expressible", None) if rep is not None else None
    _rep_load_failed = rep.load_failed if rep is not None else False
    _wrote_runnable_suite = bool(getattr(result, "written_path", ""))
    # The module loaded and the search RAN, but no input reached the function (expressibility
    # UNKNOWN — an unannotated ndarray/object param, every candidate raised — not the known-False
    # case the richer `_derived_input` 'test' renderer handles). The survivor report's note already
    # names the move (a real sample); presence of a note with the original loaded is the structured
    # fact, not a match on its prose.
    _needs_sample = (
        rep is not None
        and not _rep_load_failed
        and _rep_expressible is None
        and bool(getattr(rep, "note", None))
    )
    _has_diverged = bool(rep is not None and rep.step_budget_divergent)
    # Whether the open residual is ONLY survivors a file write kept the search from (#105), and whether
    # the suite detects them, read off the one derivation both verbs name them from. Read only where an
    # unclassified survivor exists, and then directly (§9.7): a renamed field must raise, never route.
    _write_refused = (
        write_refused_residual(
            [survivor[2] for survivor in result.write_refused_survivors],
            len(rep.unclassified),
            bool(rep.killable),
            bool(result.missing_lines),
        )
        if rep is not None and rep.unclassified
        else "none"
    )
    return standing, converge_next_action(
        standing,
        session_reason,
        _converge_blocked(result, rep),
        bool(result.missing_lines),
        wrote_runnable_suite=_wrote_runnable_suite,
        inputs_expressible=_rep_expressible,
        load_failed=_rep_load_failed,
        needs_sample=_needs_sample,
        has_diverged=_has_diverged,
        write_refused=_write_refused,
        env_gate=environment_gate_kind(
            list(result.environment_gated),
            universe is not None and universe.clock is not None,
            universe is not None and bool(universe.env),
        ),
        unconsulted_only=_converge_unconsulted_gap(result, rep) == "unconsulted_only",
        reach_unobserved_only=_converge_unconsulted_gap(result, rep) == "reach_unobserved_only",
    )


def _converge_unconsulted_gap(result, rep) -> str:
    """`unconsulted_gap_standing`'s code for one converge result: whether the open lines are open only
    because tests that dispatch by name were not consulted (#107, #77). A killable mutant open counts as
    one, as the ladder reads it (`_converge_blocked`)."""
    from .audit import unconsulted_gap_standing

    return unconsulted_gap_standing(
        1 if _converge_blocked(result, rep) else 0,
        list(_line_standings(result.missing_lines, result.missing_line_standings).values()),
        list(result.not_consulted_dynamic),
        [test for test, _ in getattr(result, "unobserved_reach", ()) or ()],
    )


def converge_record_code(next_action: str, stale_target: bool, budget_exhausted: bool) -> str:
    """The code converge's page routes on, whichever ending it prints (pure — pinned).

    `_format_converge_terse` prints two endings BEFORE `_converge_action` is reached — a stale target
    and a deadline CUT — and the decision record has to carry the code those endings stand for, not the
    one a run that reached the action block would have. The stale ending agrees with
    `converge_next_action` by construction: `certificate_standing` returns `stale` first. The cut ending
    need not. A cut no profile flagged — the wall ran out between passes, or during classification —
    leaves the measurement's validity with no budget reason, its standing reads `incomplete`, and
    `converge_next_action` routes to `close_the_gap` beneath a page that says "re-run with a larger
    wall". Split out so the ending's code is DECIDED, in the page's own order, and pinned.

      "rerun_stale"         the target changed under the run — the stale ending
      "repair_measurement"  the aggregate deadline cut the run — the cut ending, routed by its reasons
      <next_action>         every other run: `converge_next_action`'s code, passed through verbatim
    """
    if stale_target:
        return "rerun_stale"
    if budget_exhausted:
        return "repair_measurement"
    return next_action


def converge_exit_causes(
    stale: bool,
    admits_certificate: bool,
    cut_reasons: list[str],
    floor_failing: bool,
    unverified: bool,
    gap_causes: list[str],
) -> list[str]:
    """Every cause a converge run observed, for the exit table (B-exit, pure).

    It replaced `converge_exit_code`, which read the ONE standing and so could not tell an `ungateable`
    load failure (the world's `2`) from a cut (`3`), and exited `0` on `incomplete` over witnessed gaps
    whose remedy is the reader's (`1`). Every cause present is computed here, and `exits.exit_code`
    applies the precedence:

      ``stale_target``     the target moved under the run. It is one cause among the others, and the
                           precedence picks: a load failure beside it is still the world's 2. What the run
                           OBSERVED of the moved source — its floor, its gaps — is not carried: those facts
                           describe a source that no longer exists (they would read as witnessed)
      the cut reasons      each `validity` reason, read through converge's UNGATEABLE page
                           (`exits.cut_reason_cause`); a refusal with none named is
                           ``engine_refused_unspecified``
      ``floor_failing``    a test that reaches the function fails on current code
      ``unverified``       the written proof basis did not verify green
      the gap causes       killable, unclassified, fence, residual and line causes, as observed
    """
    causes: list[str] = ["stale_target"] if stale else []
    if not admits_certificate:
        causes += [cut_reason_cause(r, "ungateable") for r in cut_reasons] or ["engine_refused_unspecified"]
    if stale:
        return list(dict.fromkeys(causes))
    if floor_failing:
        causes.append("floor_failing")
    if unverified:
        causes.append("unverified")
    causes += gap_causes
    return list(dict.fromkeys(causes))


def _converge_gap_causes(result) -> list[str]:
    """The gap causes one converge result carries (B-exit): what its survivor report and line ledger
    observed. A killable verdict carries its witness (the search found it); a line is witnessed unless a
    run-level cut stands beside it (`classification_standing` reads ``blocked``)."""
    from .exits import residual_exit_causes, unclassified_exit_causes
    from .validity import classification_standing

    rep = result.survivor_report
    reasons = list(result.validity_cut_reasons)
    causes: list[str] = []
    if rep is not None:
        if rep.killable:
            causes.append("killable_witnessed")
        causes += unclassified_exit_causes(len(rep.unclassified), [c for _, c in rep.blocked_causes])
        if rep.authored_fence:
            causes.append("authored_fence")
        causes += residual_exit_causes(
            len(rep.plain_candidate_equivalent),
            len(rep.crash_only),
            len(rep.identical_to_original),
            len(rep.history_dependent),
            len(rep.manual_equivalent),
            len(rep.step_budget_divergent),
            strict=False,
        )
    elif result.final_survivors and not result.functionally_complete:
        # No search ran over the survivors (the classification raised, or a cut blocked it).
        causes.append("unclassified_survivor")
    under_cut = classification_standing(reasons) == "blocked"
    standings = _line_standings(result.missing_lines, result.missing_line_standings)
    causes += [line_exit_cause(standing, under_cut) for standing in standings.values()]
    return list(dict.fromkeys(causes))


def _converge_causes(result) -> list[str]:
    """`converge_exit_causes` over one converge result (the accessor: it reads, it decides nothing)."""
    verification = result.verification
    return converge_exit_causes(
        bool(result.stale_target),
        bool(result.admits_certificate),
        list(result.validity_cut_reasons),
        bool(result.floor_failing_tests),
        verification is not None and not verification.ok,
        _converge_gap_causes(result),
    )


def supplied_ask_disposition(kind: str, supplied: bool, same_ask: bool) -> str:
    """Whether the values a run supplied changed the ask they answered (D1b §6, pure — pinned).

    Detective's repeat rule used to cover only its own suggested inputs: a supplied input that left the
    same witness became `repeated`, a terminating write-test. A value supplied at a `lines`, `boundary`,
    `internal`, `author` or `sample` stop that did not change the ask was never noticed, so the same
    ask came back, each round costing a full converge, until something outside Detective gave up. The
    rule extends to those five kinds, and Detective ends the loop itself:

      "repeat"          values were supplied, the ask is of a kind this rule governs, and it is the same
                        ask as the previous audit or converge run's over the same source: offering it
                        again is a proven loop
      "progress"        values were supplied and the ask changed — or there is no earlier ask to compare
                        it with, or the source moved: the ask is offered as today
      "not_applicable"  no value was supplied this run, or the ask is of a kind outside these five
                        (a witness, a hand-pin, a test, a fixture: those carry their own rule)

    ``supplied`` is whether THIS invocation was given its own ``--input``: the inputs a converge run
    recalls for its function (`samples.merge`) are never counted, and alone do not make a run a repeat.
    ``same_ask`` is the caller's comparison of kind, digest and target source against the earlier run;
    with no earlier run it is False.
    """
    if not supplied or kind not in ("lines", "boundary", "internal", "author", "sample"):
        return "not_applicable"
    return "repeat" if same_ask else "progress"


def converge_step(
    code: str,
    route: str,
    plan_kind: str,
    marker_declared: bool,
    session_reason: str,
    disposition: str,
) -> tuple[str, str]:
    """The kind of move converge's printed block states, and the remedy it names (pure — pinned).

    The page states the move by its header — ``DO THIS:``, ``AUTHOR INPUT(S):``, ``WRITE TEST:``,
    ``STOP:``, ``DONE:`` — and a reader acts on that header, not on the code beneath it. The record must
    name the same move as data, so the map from the codes the page routes on to the move it prints is
    decided here once, from those codes alone, rather than read back out of rendered text:

      ("run", "")           a Detective command to run now: a re-measure, a re-run, the migrate a dead
                            suite needs, or a witness plan's inputs
      ("supply", "")        the operator supplies values: an author / lines / boundary / internal plan,
                            or the real sample `provide_sample` asks for
      ("write_test", "")    the operator writes the test a hand_pin / repeated plan names
      ("hand_back", "")     objects or a fixture only a person's test can build (a test / fixture plan)
      ("hand_back", "supplied_did_not_reach")
                            the values the operator supplied left the ask unchanged (D1b §6): the same
                            ask came back, so supplying it again is a proven loop
      ("stop", <remedy>)    something must be repaired first, and the remedy names what: the route of a
                            repair_measurement that runs nothing; the code itself for
                            fix_verification / fix_load / install_pytest; `empty_collection` for a
                            migrated regime that still collects no test
      ("hand_back", "crash_detected")
                            write_refused_detected: survivors a file write kept the search from, every one
                            detected by crash (#105); nothing Detective runs classifies them
      ("decide", "fix_failing_test")
                            a test that is this function's business fails on current code (#114):
                            whether the TEST or the CODE is wrong is a person's call — audit_step's
                            move for the same code
      ("done", "")          settled — nothing to run
      ("unknown", "")       a code this decision does not know: named, never mapped by fall-through to
                            a move nobody decided

    ``route`` is consulted only under repair_measurement, where every route that is not a stop is a
    re-measure, as on the page; ``plan_kind`` only under close_the_gap, where every kind that is not
    witness / hand_pin / repeated / test / fixture is an authoring task, as on the page; ``disposition``
    (`supplied_ask_disposition`'s code) only under close_the_gap and provide_sample, the two codes that
    ask for values; and ``marker_declared`` and ``session_reason`` only under fix_collection.
    """
    if code == "repair_measurement":
        if route in (
            "fix_collection",
            "fix_load",
            "fix_routing",
            "mutant_phase",
            "inspect_refusal",
            "execution_budget",
            "memory_cap",
            "write_authority",
            "fix_original_failure",
            "restore_shared_state",
        ):
            return "stop", route
        return "run", ""
    if code in ("fix_verification", "fix_load", "install_pytest"):
        return "stop", code
    if code == "fix_failing_test":
        return "decide", "fix_failing_test"
    if code == "pin_write_refused":
        return "write_test", "pin_write_refused"
    if code == "write_refused_detected":
        return "hand_back", "crash_detected"
    if code == "fix_collection":
        if marker_declared and session_reason == "empty_collection":
            return "stop", "empty_collection"
        return "run", ""
    if code == "close_the_gap":
        if disposition == "repeat":
            return "hand_back", "supplied_did_not_reach"
        if plan_kind == "witness":
            return "run", ""
        if plan_kind in ("hand_pin", "repeated"):
            return "write_test", ""
        if plan_kind in ("test", "fixture"):
            return "hand_back", ""
        return "supply", ""
    if code == "provide_sample":
        if disposition == "repeat":
            return "hand_back", "supplied_did_not_reach"
        return "supply", ""
    if code == "rerun_stale":
        return "run", ""
    if code == "step_budget_divergent":
        return "hand_back", "divergent"
    if code in ("consult_named_tests", "observe_reach"):
        return "hand_back", code
    if code == "declare_clock":
        return "run", ""
    if code == "declare_env":
        return "supply", ""
    if code == "environment_fixture":
        return "hand_back", "environment_gated"
    if code == "settled":
        return "done", ""
    return "unknown", ""


def _command_text(argv: tuple[str, ...] | None) -> str:
    """Render the decision's argv; always quote the target for familiar CLI output."""
    import shlex

    if not argv:
        raise ValueError("decision_argv_missing")
    parts = [shlex.quote(token) for token in argv]
    if len(argv) > 1 and not argv[1].startswith("-"):
        parts[1] = "'" + argv[1].replace("'", "'\"'\"'") + "'"
    return "detective " + " ".join(parts)


def universe_carry(
    accepted: list[str],
    two_sign: bool,
    fast: bool,
    clock: str,
    env: list[str],
    receiver_factory: str,
) -> tuple[str, tuple[str, ...]]:
    """Which of a run's universe-defining options a printed `detective` command carries (#115, pure —
    pinned). ``accepted`` is every option string the printed verb's own parser accepts.

    The universe-defining options say WHAT a measurement was about, so a printed command that drops one
    measures something else: the operator universe (``--two-sign``), the world the function ran in
    (``--clock``, ``--env``) and the receiver population (``--receiver-factory``) are REQUIRED. ``--fast``
    is a SAMPLING choice — carried where the verb accepts it; a verb without it measures the full
    universe, which contains the sample.

    * ``("static", ())``                — the verb measures no mutant universe (its parser takes no
                                          ``--two-sign``): it carries nothing and needs nothing.
    * ``("carry", args)``               — the verb accepts every required option the run used: append
                                          ``args``, in one fixed order.
    * ``("cannot_reproduce", missing)`` — the run used a required option the verb does not accept: the
                                          command would measure a different universe, so it is never
                                          printed, and ``missing`` names what it lacks.
    """
    if "--two-sign" not in accepted:
        return "static", ()
    required = [
        *(("--two-sign",) if two_sign else ()),
        *(("--clock",) if clock else ()),
        *(("--env",) if env else ()),
        *(("--receiver-factory",) if receiver_factory else ()),
    ]
    missing = tuple(option for option in required if option not in accepted)
    if missing:
        return "cannot_reproduce", missing
    return "carry", (
        *(("--two-sign",) if two_sign else ()),
        *(("--fast",) if fast and "--fast" in accepted else ()),
        *(("--clock", clock) if clock else ()),
        *(token for value in env for token in ("--env", value)),
        *(("--receiver-factory", receiver_factory) if receiver_factory else ()),
    )


@dataclass(frozen=True)
class UniverseOptions:
    """A run's universe-defining options (#115) — the ONE record every printed command takes its carried
    options from (`_carried_argv` over `universe_carry`), never rebuilt per call site. Built once, where
    the handler holds the parsed arguments (`UniverseOptions.of`)."""

    two_sign: bool = False
    fast: bool = False
    clock: float | None = None
    env: tuple[str, ...] = ()
    receiver_factory: str | None = None
    # Whether the run's trace pass was bounded (#142): a printed command never names a bound the run
    # already lifted. Not universe-defining (`universe_carry` ignores them); they ride here because
    # this is the one record the handler builds from its parsed arguments.
    trace_bounded: bool = True
    trace_session_bounded: bool = True

    @classmethod
    def of(cls, args) -> UniverseOptions:
        return cls(
            trace_bounded=_trace_budget(args) is not None,
            trace_session_bounded=_trace_session_budget(args) is not None,
            two_sign=bool(getattr(args, "two_sign", False)),
            fast=bool(getattr(args, "fast", False)),
            clock=getattr(args, "clock", None),
            env=tuple(getattr(args, "env", None) or ()),
            receiver_factory=getattr(args, "receiver_factory", None),
        )


@functools.cache
def _verb_options(verb: str) -> frozenset[str]:
    """Every option string ``verb``'s own parser accepts — read from `_build_parser`, the one authority
    on what a printed command may carry, so there is no second table to drift from it."""
    for action in _build_parser()._actions:  # noqa: SLF001
        choices = action.choices  # every argparse Action sets it (None unless choices were given)
        if isinstance(choices, dict) and verb in choices:
            return frozenset(s for a in choices[verb]._actions for s in a.option_strings)  # noqa: SLF001
    return frozenset()


def _universe_code(universe: UniverseOptions, verb: str) -> tuple[str, tuple[str, ...]]:
    """`universe_carry` for a printed ``verb`` under ``universe`` — the parser supplies what it accepts."""
    return universe_carry(
        sorted(_verb_options(verb)),
        universe.two_sign,
        universe.fast,
        "" if universe.clock is None else repr(universe.clock),
        list(universe.env),
        universe.receiver_factory or "",
    )


def _carried_argv(universe: UniverseOptions, verb: str, *rest: str) -> tuple[str, ...] | None:
    """A printed command — ``verb``, its own arguments, then the run's universe-defining options the verb
    accepts — or None when the verb cannot reproduce the measured universe (#115)."""
    code, carried = _universe_code(universe, verb)
    if code == "cannot_reproduce":
        return None
    return (verb, *rest, *carried)


def _converge_rerun(universe: UniverseOptions, fn: str) -> tuple[str, ...]:
    """The converge re-run under the run's whole universe. converge accepts every universe-defining
    option, so it can always reproduce one; a None here means a new option was not wired into converge's
    parser, which must fail loudly rather than print a re-run of a different universe."""
    rerun = _carried_argv(universe, "converge", fn)
    if rerun is None:
        raise RuntimeError("converge's parser no longer accepts every universe-defining option (#115)")
    return rerun


def _withheld_sentence(verb: str, missing: tuple[str, ...]) -> str:
    """Why a command is not printed (#115): it would measure a universe other than this run's."""
    return (
        f"`{verb}` is not offered: it takes no {', '.join(missing)}, so it would measure a different "
        "universe than this run's"
    )


def trace_remedy(per_test_bounded: bool, session_bounded: bool) -> str:
    """Which trace bound a cut run can still lift (#142, pure — pinned): ``lift_both``,
    ``lift_per_test``, ``lift_session`` or ``none_left``. Split out because the printed command named
    both ``--trace-budget 0 --trace-session-budget 0`` whatever the run carried, so an UNBOUNDED run that
    was cut was told to pass the flags it already had; ``none_left`` hands back instead."""
    if per_test_bounded and session_bounded:
        return "lift_both"
    if per_test_bounded:
        return "lift_per_test"
    if session_bounded:
        return "lift_session"
    return "none_left"


def _converge_commands(
    code: str,
    route: str,
    kind: str,
    fn: str,
    root: str,
    attempted_inputs: tuple[str, ...],
    plan: InputPlan | None,
    two_sign: bool = False,
    *,
    universe: UniverseOptions | None = None,
) -> tuple[tuple[str, ...] | None, tuple[str, ...] | None]:
    """``(argv, then)`` — the Detective commands converge's block names, as tokens after `detective`,
    assembled from the values the page prints them from: the target, the supplied ``--input``s in order,
    the ``--project-root`` the dead-suite block quotes, the witness plan's items. Each is
    ``shlex.split`` of the printed command with `detective` removed; a placeholder never enters either.
    The stale ending names no command of its own; its re-run is the one `rerun_stale` stands for. Every
    re-run carries the run's whole universe (#115): ``universe`` when the handler built one, else the
    policy choice alone.
    """
    rerun = _converge_rerun(universe if universe is not None else UniverseOptions(two_sign=two_sign), fn)
    inputs = tuple(token for raw in attempted_inputs for token in ("--input", raw))
    where = ("--project-root", root) if root and root != "." else ()
    if code == "rerun_stale":
        return rerun, None
    if code == "fix_failing_test":
        # The block's own command is pytest, not Detective (`_failing_test_action`); the only Detective
        # command it names is the re-run after the person's call.
        return None, rerun
    if code == "repair_measurement":
        if route in ("fix_collection", "fix_load", "fix_routing"):
            return None, rerun
        if route in (
            "mutant_phase",
            "inspect_refusal",
            "execution_budget",
            "memory_cap",
            "write_authority",
            "fix_original_failure",
            "restore_shared_state",
        ):
            return None, None
        if route in ("reprofile", "isolate"):
            return (*rerun, *inputs, "--isolated"), None
        if route == "enumerate":
            return (*rerun, *inputs), None
        if route == "regime":
            return ("regime", fn), None
        if route == "deadline":
            return (*rerun, *inputs, "--deadline", "0"), None
        held = universe if universe is not None else UniverseOptions(two_sign=two_sign)
        lift = {
            "lift_both": ("--trace-budget", "0", "--trace-session-budget", "0"),
            "lift_per_test": ("--trace-budget", "0"),
            "lift_session": ("--trace-session-budget", "0"),
            "none_left": None,
        }[trace_remedy(held.trace_bounded, held.trace_session_bounded)]
        return ((*rerun, *inputs, *lift) if lift else None), None
    if code in ("fix_verification", "fix_load", "provide_sample", "pin_write_refused"):
        return None, rerun
    if code == "fix_collection":
        if kind == "stop":
            return None, None
        return ("regime", "--migrate", fn, *where), (*rerun, *where)
    if code == "close_the_gap":
        if kind == "run" and plan is not None:
            return (*rerun, *(token for item in plan.items for token in ("--input", item))), None
        return None, rerun
    if code == "declare_clock":
        # The same run under a frozen clock (#101): the epoch is an example, any freeze covers the read.
        held = universe if universe is not None else UniverseOptions(two_sign=two_sign)
        return _converge_rerun(dataclasses.replace(held, clock=_EXAMPLE_CLOCK_EPOCH), fn), None
    if code in ("environment_fixture", "consult_named_tests", "observe_reach"):
        return None, rerun
    # declare_env: the variable's value is the person's, so no command can be printed for it (a
    # placeholder never enters an argv).
    return None, None


def _settled_residual(rep, param_names: tuple[str, ...] | None) -> tuple[str, tuple[str, ...]]:
    """``(basis, ids)`` for a settled converge whose report has equivalents — the values its DONE block
    prints from: `residual_done_basis`'s code over the verdicts, and the ids `residual_ids_key` names for
    that basis: the survivors a `flag` may be offered for (#71), or, for a crash-class basis, the crash
    class's ids (B-classes, entry 42), which no `flag` is ever offered for."""
    candidates, crash_only = _residual_counts(rep)
    basis = residual_done_basis(
        candidates,
        crash_only,
        str(getattr(rep, "boundary_probe", "") or ""),
        _crash_only_undetected(rep),
        _takes_arguments(rep),
        _history_count(rep),
    )
    if residual_ids_key(basis) == "crash_class_ids":
        eq = list(getattr(rep, "equivalent", ()) or ())
        return basis, tuple(v.mutant_id for v in eq if getattr(v, "crash_only", False))
    return basis, tuple(_flaggable_ids(rep, basis, param_names))


def _marker_declared(root: str) -> bool:
    """Whether the regime at ``root`` declares the `detective` marker — the fact a dead suite's block
    turns on. A regime read must never crash the action block: a failure reads as not declared, which
    degrades to the migrate ask."""
    try:
        from .regime import resolve_regime

        return resolve_regime(root).marker_declared
    # BLE001: the action block degrades to the migrate ask, never crashes
    except Exception:  # noqa: BLE001
        return False


@dataclass(frozen=True)
class _WitnessContext:
    """What converge hands a witness-property builder for one target (`_converge_impl`): the project
    root, the keyword names a rendered call may use, the call and the import that render the receiver-
    aware form, and — for a receiver-STATE witness — the receiver's render, the method's attribute and
    its owner class. Facts about the target, not about any one witness."""

    root: str
    kw_names: tuple[str, ...]
    call_expr: str | None
    import_stmt: str | None
    receiver_render: str | None
    method_attr: str | None
    owner: str | None


def _witness_render_context(
    func_key: str, project_root: str, receiver_factory: str | None
) -> _WitnessContext | None:
    """The arguments converge passes when it writes a witness property for ``func_key`` — re-derived
    from the same inputs (the target file, the function, the project root, the ``--receiver-factory``)
    by the same calls `_converge_impl` makes (converge.py:2006-2016), because `ConvergeResult` does not
    carry them. None when the target no longer resolves."""
    from .binding import parse_receiver_factory, resolve_execution
    from .converge import _kwargs_names
    from .engine import _load_original, _resolve

    root = os.path.abspath(project_root)
    rel, function = func_key.rsplit("::", 1)
    full = rel if os.path.isabs(rel) else os.path.join(root, rel)
    with open(full, encoding="utf-8") as fh:
        qualname, node = _resolve(ast.parse(fh.read(), filename=full), function)
    if qualname is None or node is None:
        return None
    factory = parse_receiver_factory(receiver_factory) if receiver_factory else None
    live = _load_original(full, qualname)
    binding = resolve_execution(node, qualname, live, factory=factory) if live is not None else None
    return _WitnessContext(
        root,
        _kwargs_names(node, qualname),
        binding.call_expr if binding is not None else None,
        binding.import_stmt if binding is not None else None,
        binding.plan.render if (binding is not None and binding.plan is not None) else None,
        binding.binding.attribute if binding is not None else None,
        binding.binding.owner if binding is not None else None,
    )


def _witness_property_for(func_key: str, witness, context: _WitnessContext):
    """The property converge writes for ``witness`` — the SAME writer, chosen in converge's own order
    (`_converge_impl`, converge.py:2041-2064), with the arguments it passes:

      a receiver-STATE witness (``state_pins``)   `_state_witness_property`
      else a witness whose original RAISED         `_raises_witness_property`
      else                                         `_witness_property`

    The state form comes first because a state witness's mutation changed only the receiver: pinning its
    return value, as the value writer does, asserts nothing the mutant disturbs. None when the writer
    declines, exactly as converge would."""
    from .converge import _raises_witness_property, _state_witness_property, _witness_property

    if getattr(witness, "state_pins", None):
        return _state_witness_property(
            func_key,
            witness,
            context.root,
            receiver_render=context.receiver_render,
            method_attr=context.method_attr,
            owner=context.owner,
            factory_import=context.import_stmt,
        )
    if witness.original.startswith(_RAISED_PREFIX):
        return _raises_witness_property(
            func_key,
            witness,
            context.root,
            context.kw_names,
            call_expr=context.call_expr,
            import_stmt=context.import_stmt,
        )
    return _witness_property(
        func_key,
        witness,
        context.root,
        context.kw_names,
        call_expr=context.call_expr,
        import_stmt=context.import_stmt,
    )


def _witness_test_renderer(
    func_key: str, project_root: str, receiver_factory: str | None
) -> Callable[[Any], tuple[str | None, str]]:
    """Detective's OWN test for a hand_pin / repeated witness — a renderer the plan calls per verdict,
    answering ``(test, status)``.

    The page asks the operator to write these tests by hand; Detective writes them itself, in the CLI
    process, where the witness's live values exist. The property is built by the writer converge
    itself chooses for that witness, in converge's order (`_witness_property_for`), with converge's own
    arguments (`_witness_render_context`), and rendered by `synthesis.writer._render_test`, after the
    property's setup (its imports, and `pytest`, which the rendered marker needs), so it compiles on its
    own. The test's name carries the mutant id, so two items never collide.

    The status says how the answer came to be (D1b §1), because three different facts must not share
    a signifier: ``rendered`` (a test); ``declined`` (the writer returned None — Detective declines, as
    converge would: ``test`` is None); ``render_failed:<exception type>`` (something raised — building the
    context, the property or the rendering — or the target no longer resolves, which converge itself
    raises as a LookupError: ``test`` is None). An advisory field must not cost the run its record, so a
    failure is caught, and it is NAMED, never reported as a decline.
    """
    context: list[_WitnessContext | None] = []

    def render(verdict) -> tuple[str | None, str]:
        try:
            if not context:
                context.append(_witness_render_context(func_key, project_root, receiver_factory))
            target = context[0]
            if target is None:
                raise LookupError(f"{func_key} no longer resolves in its file")
            from .synthesis.writer import _render_test

            prop = _witness_property_for(func_key, verdict.witness, target)
            if prop is None:
                return None, "declined"
            ident = "".join(ch if ch.isalnum() else "_" for ch in str(verdict.mutant_id).lower())
            name = f"{func_key.rsplit('::', 1)[-1].replace('.', '_')}_{ident}"
            setup = prop.setup_code
            if "import pytest" not in setup.split("\n"):
                setup = f"{setup}\nimport pytest"
            return f"{setup}\n\n\n{_render_test(name, 0, prop)}\n", "rendered"
        # BLE001: an advisory field never costs the run its decision record; the failure is named
        except Exception as exc:  # noqa: BLE001
            return None, f"render_failed:{type(exc).__name__}"

    return render


def _converge_decision(
    result,
    rep,
    root: str = ".",
    session_reason: str = "",
    attempted_inputs: tuple[str, ...] = (),
    receiver_factory: str | None = None,
    render_tests: bool = True,
    prior_ask: dict | None = None,
    target_src: str = "",
    final: str | None = None,
    two_sign: bool = False,
    universe: UniverseOptions | None = None,
) -> Decision:
    """Converge's decision record, computed ONCE from the result: the code the page routes on, the move
    it prints, the commands it names, the typed plan, the residual, and the decided state.

    ``universe`` is the run's universe-defining options (#115); every command the record names carries
    the ones its verb accepts, and a verb that cannot reproduce them is recorded in ``withheld`` instead
    of printed. Absent, the run's universe is the policy choice ``two_sign`` alone.

    `_run_converge` calls this where it holds the result and records the outcome there — once, on every
    channel: ``--json``, the terse page, ``--full``, and the stale and cut endings that return before
    `_converge_action` — then hands the record to the page, which consumes it. ``render_tests`` writes
    Detective's own test into each hand_pin / repeated item (`_witness_test_renderer`); a renderer that
    derives its own record (a direct call with no handler) passes False, as its page never shows it.

    ``prior_ask`` is the ledger row of the latest earlier audit or converge run on this target
    (`ledger.latest_ask_row`), and ``target_src`` this target's source digest now: with the plan derived,
    they decide whether this run's own ``attempted_inputs`` changed the ask (`supplied_ask_disposition`),
    and a ``repeat`` makes the step the ``supplied_did_not_reach`` hand-back (D1b §6). ``final`` is the
    FINAL line the page prints (`_final_banner`), carried on the record as given (D1b §7).
    """
    fn = result.function
    universe = universe if universe is not None else UniverseOptions(two_sign=two_sign)
    two_sign = universe.two_sign
    standing, next_action = _converge_routing(result, rep, session_reason, universe)
    budget_exhausted = result.budget_exhausted
    code = converge_record_code(next_action, bool(result.stale_target), budget_exhausted)
    route = ""
    if code == "repair_measurement":
        # The TYPED cut reasons (validity.CUT_REASONS), through the same call the page's repair block
        # names its remedy by — so the record and the page name one route.
        route = repair_measurement_route(
            tuple(result.cut_reasons),
            bool(result.collection_conflicts),
            budget_exhausted,
            getattr(getattr(result, "validity", None), "execution_mode", "") == "isolated",
        )
        # Both trace bounds already lifted: no trace flag can change this cut, so hand back (#142).
        if route == "trace_budget" and (
            trace_remedy(universe.trace_bounded, universe.trace_session_bounded) == "none_left"
        ):
            route = "inspect_refusal"
    marker_declared = _marker_declared(root) if code == "fix_collection" else False
    plan: InputPlan | None = None
    note = ""
    if code == "close_the_gap":
        render = _witness_test_renderer(fn, root, receiver_factory) if render_tests else None
        plan = _derive_input_plan(result, rep, attempted_inputs, render_test=render)
    elif code == "provide_sample":
        plan = InputPlan("sample", (), 0, 0)
        note = str(getattr(rep, "note", None) or "")
    # THE REPEAT RULE, extended to supplied values (D1b §6): this run's OWN --input (`attempted_inputs`,
    # never the inputs converge also recalls for the function) against whether the plan just derived is
    # the ask the previous run on this target made, over the same source.
    disposition = (
        supplied_ask_disposition(
            plan.kind,
            bool(attempted_inputs),
            same_ask(prior_ask, _plan_signature(plan), target_src),
        )
        if plan is not None
        else "not_applicable"
    )
    kind, remedy = converge_step(
        code, route, plan.kind if plan is not None else "", marker_declared, session_reason, disposition
    )
    argv, then = _converge_commands(
        code, route, kind, fn, root, attempted_inputs, plan, two_sign, universe=universe
    )
    residual: tuple[str, tuple[str, ...]] | None = None
    optional: tuple[tuple[str, ...], ...] = ()
    withheld: list[tuple[str, tuple[str, ...]]] = []
    if code == "settled":
        # The DONE block's NEXT style commands, as tokens, each carrying the run's universe — or withheld,
        # by name, when its verb cannot reproduce it (#115: `decompose` takes no --clock, so under one it
        # would prove preservation over a different universe). The efficiency line is left out: it carries
        # a `<receipt>` placeholder, and a placeholder is never a command.
        file_part = fn.split("::")[0]
        printed: list[tuple[str, ...]] = []
        for verb, *rest in (("plan", file_part), ("decompose", fn, "--apply"), ("survey", file_part)):
            command = _carried_argv(universe, verb, *rest)
            if command is None:
                withheld.append((verb, _universe_code(universe, verb)[1]))
            else:
                printed.append(command)
        optional = tuple(printed)
        if rep is not None and getattr(rep, "equivalent", ()):
            residual = _settled_residual(rep, getattr(result, "param_names", None))
            if (
                residual_ids_key(residual[0]) == "flaggable_ids"
                and residual[1]
                and _carried_argv(universe, "flag", fn, residual[1][0]) is None
            ):
                withheld.append(("flag", _universe_code(universe, "flag")[1]))
    diverged = list(rep.step_budget_divergent) if rep is not None else []
    if code == "step_budget_divergent":
        diverged_ids = tuple(getattr(v, "mutant_id", "") for v in diverged)
        residual = ("step_budget_divergent", diverged_ids)
    # Read off the verdicts rather than the report's partitions, as `_residual_counts` does: a duck-typed
    # report (an older engine, a test stub) carries only `equivalent` and `killable`.
    equivalent = list(getattr(rep, "equivalent", ()) or ()) if rep is not None else []
    killable = list(getattr(rep, "killable", ()) or ()) if rep is not None else []
    state = {
        "standing": standing,
        "killable": [getattr(v, "mutant_id", "") for v in killable],
        # The UNRESOLVED candidates only (B-classes): never a crash-class or an identical mutant.
        "candidate_equivalent": [
            getattr(v, "mutant_id", "")
            for v in equivalent
            if not getattr(v, "crash_only", False)
            and not getattr(v, "identical", False)
            and getattr(v, "history", "") not in _HISTORY_CODES
        ],
        # The PROVEN equivalences (B-classes): identical to the original, never a condition.
        "proven_equivalent": [
            getattr(v, "mutant_id", "")
            for v in equivalent
            if getattr(v, "identical", False) and not getattr(v, "crash_only", False)
        ],
        # D#140 item 1: the stale mutants only a second call kills, named apart from the flaggable ones.
        "history_dependent": [
            getattr(v, "mutant_id", "")
            for v in equivalent
            if not getattr(v, "crash_only", False) and getattr(v, "history", "") in _HISTORY_CODES
        ],
        "crash_only": [getattr(v, "mutant_id", "") for v in equivalent if getattr(v, "crash_only", False)],
        "step_budget_divergent": [getattr(v, "mutant_id", "") for v in diverged],
        "engine_ownership": result.engine_ownership,
    }
    return Decision(
        "converge",
        code,
        route,
        kind,
        remedy,
        argv,
        then,
        plan,
        note,
        residual,
        optional,
        state,
        marker_declared,
        final,
        attempted_inputs if remedy == "supplied_did_not_reach" else (),
        two_sign=two_sign,
        universe=universe,
        withheld=tuple(withheld),
    )


def _dead_suite_action(
    kind: str,
    fn: str,
    root: str,
    session_reason: str,
    marker_declared: bool,
    then: tuple[str, ...] | None = None,
) -> list[str]:
    """The action block for a suite that could not run. Names the remedy, not the symptom.

    ``marker_declared`` is read ONCE, by the decision record (`_marker_declared`), and consumed here: the
    record's step for this block turns on the same fact, so the page and the record cannot disagree
    about which regime they read.
    """
    if kind == "install_pytest":
        return [
            "DO THIS:  install pytest in the interpreter that runs the suite, then re-run.",
            "",
            _row(_WHY_NOT_INPUT_ROW, "no input can help: nothing can execute a test here."),
        ]
    where = f" --project-root '{root}'" if root and root != "." else ""
    # `then` is the decision's re-run, carrying the run's universe (#115); a caller with no decision
    # gets the same derivation over the empty universe, never a second hand-built command.
    rerun = then or (*_converge_rerun(UniverseOptions(), fn), *(("--project-root", root) if where else ()))
    named = {
        "empty_collection": "pytest collected NO tests, so nothing can run the pins.",
        "collection_errors": "pytest failed to collect, so the suite never started.",
        "pytest_crashed": "pytest raised during collection, so the suite never started.",
    }.get(session_reason, "the live suite did not run.")
    # If migrate has ALREADY run (the marker is declared), re-prescribing it is the very spiral this
    # block exists to prevent: it is a no-op and the reader loops. Name the real residual instead —
    # pytest resolves the regime yet still collects nothing, which is a discovery/testpaths problem
    # migrate does not touch.
    if marker_declared and session_reason == "empty_collection":
        return [
            f"STOP:  regime migrated (marker declared) but pytest still collects no tests for '{fn}'.",
            "",
            _row(_WHY_NOT_INPUT_ROW, named),
            _row("", "Migrate already ran — re-running it is a no-op. The suite is empty for"),
            _row("", "another reason: check testpaths / discovery patterns / that a test"),
            _row("", "actually imports and reaches this target."),
            _row("· Inspect", f"detective regime '{fn}'{where}"),
        ]
    return [
        f"DO THIS:  detective regime --migrate '{fn}'{where}",
        "",
        _row(_WHY_NOT_INPUT_ROW, named),
        _row("", "An --input closes a GAP; it cannot supply a suite. Following the"),
        _row("", "input ask here re-runs to the identical result."),
        _row(_THEN_ROW, f"{_command_text(rerun)}   # the gap ask lands once tests collect"),
    ]


def _supplied_did_not_reach_action(d: Decision, plan: InputPlan, fn: str, report_path: str = "") -> list[str]:
    """The block for the ``supplied_did_not_reach`` hand-back (D1b §6): the values supplied for an ask
    left the ask unchanged, so asking again is a proven loop and the next move is a person's.

    It takes the head D1's page gives the other hand-backs (``WRITE TEST:``), with three rows: ``· Asked``
    (the ask as it came back — its items, or for an ask that has none, its note, or its kind),
    ``· Supplied`` (this run's own ``--input`` strings, each exactly as given: nothing inside a supplied
    input is reshaped), and ``· Why``. Like the other hand-backs it ends on the command that runs after
    the person's move. The data is the decision's own (``plan``, ``supplied``); nothing is re-derived.
    """
    where = report_path or "the full report"
    asked = [f"{i}. {item}" for i, item in enumerate(plan.items, start=1)] or [d.note or plan.kind]
    out = [
        "WRITE TEST:  the supplied --input did not change the ask below",
        "",
        *(_row("· Asked" if i == 0 else "", line) for i, line in enumerate(asked)),
    ]
    if plan.item_total > len(plan.items):
        out.append(_row("", f"(+{plan.item_total - len(plan.items)} more in {where})"))
    out.extend(_row("· Supplied" if i == 0 else "", f"{i + 1}. {raw}") for i, raw in enumerate(d.supplied))
    out.append(_row("· Why", "the same ask came back: supplying it again is a proven loop"))
    out.append("")
    out.append(f"THEN RUN:  {_command_text(d.then or _converge_rerun(d.run_universe, fn))}")
    return out


def _converge_action(
    result,
    rep,
    root: str = ".",
    report_path: str = "",
    session_reason: str = "",
    attempted_inputs: tuple[str, ...] = (),
    decision: Decision | None = None,
) -> list[str]:
    """Converge's ONE next action — the DERIVED input, same as decompose's residual and from
    the same machinery (`_derived_input`). A witness is a call the engine RAN; a boundary hint
    is a relation it PROVED; only with neither is the reader asked for the value, which is the
    documented interface and not a fallback for work the tool skipped.

    `flag` comes LAST and only when nothing else is outstanding. It is the one claim a human
    makes against the engine, and offering it while a real gap is open invites someone to flag
    their way to a green board.

    `session_reason` defaults to empty — "the live suite ran" — so every existing caller and any
    older Wesker that reports no reason keeps exactly the previous behaviour.

    ``decision`` is the record `_run_converge` computed once and recorded the outcome of; this block
    CONSUMES its code, route, plan, marker read and residual and never re-derives them. Called without
    one (a test, a caller with no handler), it derives the same record through the same function.
    Either way it records nothing: a renderer never observes, so a page is the same text whether or
    not anything is watching.
    """
    fn = result.function
    d = (
        decision
        if decision is not None
        else _converge_decision(result, rep, root, session_reason, attempted_inputs, render_tests=False)
    )
    blocked = _converge_blocked(result, rep)
    universe = d.run_universe
    rerun = _command_text(_converge_rerun(universe, fn))
    kind = d.code
    if d.remedy == "supplied_did_not_reach" and d.plan is not None:
        return _supplied_did_not_reach_action(d, d.plan, fn, report_path)
    if kind == "repair_measurement":
        # Route by the TYPED cut reasons (validity.CUT_REASONS), not a raw-boolean ladder with a
        # `--trace-budget 0` catch-all. That catch-all sent a COLLECTION-FAILURE cut (a reaching test
        # could not import) the remedy for a TIMEOUT cut, which fixes nothing, so the command looped
        # byte-identically forever (Finding F). The typed reasons carry a ready remedy sentence.
        from .validity import cut_reason_sentence

        reasons = tuple(result.cut_reasons)
        route = d.route
        if route == "execution_budget":
            return [
                _INCOMPLETE_PREFIX + "; ".join(cut_reason_sentence(r) for r in reasons),
                "",
                _row("· Unresolved", "the execution bound did not establish a suite verdict."),
                _row(_RESOLVE_ROW, "inspect the execution and its allowance before re-measuring."),
                *(
                    [_row("", "and for the memory cap: " + memory_cut_remedy(result.memory_limit_mb))]
                    if "memory_cut" in reasons
                    else []
                ),
                *_open_work_rows(result, rep),
            ]
        if route == "memory_cap":
            return [
                _INCOMPLETE_PREFIX + "; ".join(cut_reason_sentence(r) for r in reasons),
                "",
                _row("· Unresolved", "a mutant over the memory cap has no suite verdict."),
                _row(_RESOLVE_ROW, memory_cut_remedy(result.memory_limit_mb)),
                *_open_work_rows(result, rep),
            ]
        if route == "write_authority":
            return [
                _INCOMPLETE_PREFIX + "; ".join(cut_reason_sentence(r) for r in reasons),
                "",
                _row("· Unresolved", "the prevented write left those mutants without a suite verdict."),
                _row(_RESOLVE_ROW, "keep the test's writes inside its temporary directory, then re-measure."),
                *_open_work_rows(result, rep),
            ]
        if route in ("fix_original_failure", "restore_shared_state"):
            _led = [r for r in reasons if r in _ROUTE_ADDRESSES[route]]
            return [
                _STOP_PREFIX + "; ".join(cut_reason_sentence(r) for r in _led),
                "",
                _row(
                    _RESOLVE_ROW,
                    "decide whether the TEST or the CODE is wrong, then re-measure."
                    if route == "fix_original_failure"
                    else "restore the state the test shares, then re-measure.",
                ),
                *_also_live_rows(reasons, route),
            ]
        if route == "fix_collection":
            # No --trace-budget / --deadline fixes an import error: name the collection failure and
            # route to the fix (run under the venv that has the dep), never a budget re-run.
            return [
                f"STOP:  {cut_reason_sentence('collection_incomplete')}",
                "",
                _row(_WHY_FIRST_ROW, "a test that could not be collected is silently absent from the"),
                _row("", "routed suite, so the counts rest on fewer tests than the layout implies —"),
                _row("", "and no --trace-budget or --deadline fixes an import error."),
                _row(_FIX_ROW, "resolve the collection error (run under the venv that has the missing"),
                _row(
                    "", f"dependency; detective regime names the one in use), then: {_command_text(d.then)}"
                ),
                *_also_live_rows(reasons, route),
            ]
        if route in ("reprofile", "isolate"):
            hazard_rows: list[str] = []
            # The hazards live on the measurement's validity (B-faults, #95): `ConvergeResult` declares no
            # `shape_hazards`, so the defaulted read this replaced was always empty and these rows never
            # rendered. A result built without a measurement (`validity is None`) has no hazard record to
            # name; the stop line above still names the cut.
            shape_hazards = result.validity.shape_hazards if result.validity is not None else ()
            if shape_hazards:
                hazard_tests: dict[str, list[str]] = {}
                for rec in shape_hazards:
                    if isinstance(rec, dict):
                        h = rec.get("hazard", "hazard")
                        tid = rec.get("test_id") or "unattributed"
                        hazard_tests.setdefault(h, []).append(tid)
                for h, tids in hazard_tests.items():
                    hazard_rows.append(_row("· Affected", f"{h}: {', '.join(tids)}"))
            # The stop line names the causes this remedy addresses and `_also_live_rows` the rest,
            # as every other addressed route does — naming all of them here AND there printed each
            # unaddressed cause twice (#80).
            _led = [r for r in reasons if r in _ROUTE_ADDRESSES.get(route, reasons)] or list(reasons)
            return [
                _STOP_PREFIX + "; ".join(cut_reason_sentence(r) for r in _led),
                "",
                _row("· Re-measure", _command_text(d.argv)),
                _row("", "retain the original input, receiver, clock/environment and policy options."),
                _row("· Why", "isolated evaluation repairs measurement; equivalence flags cannot do that."),
                *hazard_rows,
                *_also_live_rows(reasons, route),
            ]
        if route == "enumerate":
            return [
                _STOP_PREFIX + "; ".join(cut_reason_sentence(r) for r in reasons),
                "",
                _row("· Re-measure", _command_text(d.argv)),
                _row("", "enumerate the complete mutation policy; remove sampling/--fast options."),
            ]
        if route == "fix_load":
            # Name the DEPENDENCY, not just the class of failure. `target_load_failed`'s sentence
            # says an import failed; the report's note says WHICH — "ModuleNotFoundError: No module
            # named 'funcy'". audit has printed that all along from the same report; converge
            # printed the generic form, so one report still gave two answers (Finding E's shape,
            # surviving in the standing path after R1 made a load failure ungateable).
            note = str(getattr(rep, "note", "") or "").strip()
            return [
                f"STOP:  {cut_reason_sentence('target_load_failed')}",
                "",
                *([_row("· The error", note)] if note else []),
                _row(_WHY_FIRST_ROW, "the module would not import, so NOTHING ran — a 0-kill here is"),
                _row("", _BLINDNESS_NOT_RESULT),
                _row("", "neither regime --migrate nor a larger budget can fix an import."),
                *_load_fix_rows(note, _command_text(d.then)),
                *_also_live_rows(reasons, route),
            ]
        if route == "fix_routing":
            # The ERROR is the remedy's input (#91): the sentence names the class, the error names WHICH —
            # an ImportError is an install to repair, anything else a defect to report with it. Read off
            # the result, which carries the evidence from every measurement its validity rests on.
            error = str(result.routing_error or "").strip()
            return [
                f"STOP:  {cut_reason_sentence('routing_failed')}",
                "",
                *([_row("· The error", error)] if error else []),
                _row(_WHY_FIRST_ROW, "routing decides which tests may run for this function; with no"),
                _row("", "answer, none was authorised and no mutant met a test — a 0-kill here is"),
                _row("", "blindness, not a result, and running the whole suite instead is what"),
                _row("", "the bound forbids. No --input, --deadline or regime migration moves it."),
                _row(_FIX_ROW, "an ImportError: run under an interpreter whose Wesker meets Detective's"),
                _row("", "declared floor. Anything else: report it with the error above. Then:"),
                _row("", _command_text(d.then)),
                *_also_live_rows(reasons, route),
            ]
        if route == "mutant_phase":
            # The engine named WHICH phase failed, and each of the three carries its own remedy in
            # `cut_reason_sentence` (report a defect / unwrap the target / route a test through the
            # patched name). Defers to them for the same reason `inspect_refusal` does after S7: a
            # second, vaguer diagnosis on top of a precise one sends the operator to the wrong
            # thing. What differs from `inspect_refusal` is the FACT, not the render — there the
            # engine refused and named nothing we recognise; here it named the phase exactly.
            return [
                _STOP_PREFIX + "; ".join(cut_reason_sentence(r) for r in reasons),
                "",
                _row(_WHY_FIRST_ROW, "a mutant that was never built, never bound, or never called is"),
                _row("", "not evidence about your suite — and not evidence about coverage depth,"),
                _row("", "so no --trace-budget, --deadline or --isolated re-run addresses it."),
                *_not_entered_rows(
                    tuple(getattr(getattr(result, "validity", None), "not_entered", ()) or ())
                ),
                _row(_RESOLVE_ROW, "the reason above names the repair; re-run once it is resolved."),
            ]
        if route == "inspect_refusal":
            from .validity import CUT_REASONS

            unexplained = (
                "engine_refused_unspecified" in reasons
                or not reasons
                or any(r not in CUT_REASONS for r in reasons)
            )
            if unexplained:
                return [
                    _STOP_PREFIX
                    + (
                        "; ".join(cut_reason_sentence(r) for r in reasons)
                        or cut_reason_sentence("engine_refused_unspecified")
                    ),
                    "",
                    _row(
                        "· Diagnose",
                        "the engine refused to gate this measurement without naming a cause;",
                    ),
                    _row("", "inspect the measurement and runner logs rather than guessing a rerun."),
                ]
            return [
                _STOP_PREFIX + "; ".join(cut_reason_sentence(r) for r in reasons),
                "",
                # Defers to the reason above rather than substituting a generic one. It read
                # "inspect the reported engine failure" for every unrouted reason — which asserts an
                # ENGINE failure that need not exist: `mutant_not_entered` means the engine worked
                # and no test called the mutant. The typed sentence already carries the remedy; this
                # row's job is what remains true of every cut, not a second, vaguer diagnosis (S7).
                _row(_RESOLVE_ROW, "the reason above names the repair. Keep the proof basis fixed and"),
                _row("", "re-run only once that cause is resolved — more budget is not a generic fix."),
                *_also_live_rows(reasons, route),
            ]
        if route == "regime":
            command = _command_text(d.argv)
            why = "the live session resolved the target to conflicting module origins"
        elif route == "deadline":
            command = _command_text(d.argv)
            why = "the aggregate command deadline expired before proof completed"
        else:  # trace_budget — a genuine trace cut (coverage truncated / sampled / uncontained)
            command = _command_text(d.argv)
            why = "the profile was cut before the mutant universe was measured"
        return [
            f"DO THIS:  {command}",
            "",
            _row(_WHY_FIRST_ROW, why),
            _row("", "An invalid measurement cannot justify an input/test action."),
            *_also_live_rows(reasons, route),
        ]
    if kind == "fix_failing_test":
        # The floor does not hold (#114): converge stopped before it synthesized anything, and the
        # remedy is audit's — the same block, from the same renderer.
        return _failing_test_action(tuple(result.floor_failing_tests), d.then)
    if kind == "rerun_stale":
        return [
            "STOP:  the target changed while converge measured it — this is NOT a verdict.",
            "",
            _row(_WHY_FIRST_ROW, "The kill-count and line numbers below describe a source that no"),
            _row("", "longer exists — meaningless, not small. Re-run on the settled file:"),
            _row("· Re-run", _command_text(d.argv)),
        ]
    if kind == "fix_verification":
        _status = getattr(getattr(result, "verification", None), "status", "unverified")
        return [
            f"STOP:  the written suite did not verify under real pytest ({_status}) — NOT a certificate.",
            "",
            _row(_WHY_FIRST_ROW, "A perfect mutation score over a suite that does not run green is"),
            _row("", "not a certificate. Fix the proof basis, then re-run:"),
            _row("· Re-run", _command_text(d.then)),
        ]
    if kind == "fix_load":
        # The module would not IMPORT — name WHY (the survivor report carries the exception), so the
        # reader runs under the venv that has the dep instead of being sent to migrate, which cannot
        # fix an import. A 0-kill here is blindness, not a result.
        reason = getattr(rep, "note", None) or _MODULE_NOT_IMPORTED
        return [
            f"STOP:  {reason}",
            "",
            _row(_WHY_FIRST_ROW, "The module would not import, so nothing ran — a 0-kill here is"),
            _row("", _BLINDNESS_NOT_RESULT),
            _row("", "`regime --migrate` cannot fix a missing import."),
            *_load_fix_rows(reason, _command_text(d.then)),
        ]
    if kind == "pin_write_refused":
        return _write_refused_action(result.write_refused_survivors, d.then)
    if kind == "write_refused_detected":
        return _write_refused_detected_action(result.write_refused_survivors)
    if kind == "provide_sample":
        # The module loaded and the search ran in-process, but no input reached the function — so
        # this is NOT a collection/regime problem migrate touches. Surface the report's OWN guidance
        # (a real sample / a test that calls it), verbatim, rather than a testpaths remedy.
        note = getattr(rep, "note", None) or "no synthesized input reached the function"
        return [
            f"AUTHOR INPUT:  {note}",
            "",
            _row("· Why not migrate", "the module loaded and the search RAN in-process — the suite is"),
            _row("", "empty only because no input reached the function, which"),
            _row("", "`regime --migrate` cannot change. A real sample can."),
            _row(_THEN_ROW, _command_text(d.then)),
        ]
    if kind in ("install_pytest", "fix_collection"):
        return _dead_suite_action(kind, fn, root, session_reason, d.marker_declared, d.then)
    if kind in ("declare_clock", "declare_env", "environment_fixture"):
        return _environment_gate_action(
            kind, result.environment_gated, d, fn, fixture_purpose(bool(result.missing_lines), bool(blocked))
        )
    if kind == "consult_named_tests":
        return _consult_named_tests_action(
            list(result.missing_lines),
            result.not_consulted_dynamic,
            rerun,
            getattr(result, "unobserved_reach", ()),
        )
    if kind == "observe_reach":
        return _observe_reach_action(
            list(result.missing_lines), getattr(result, "unobserved_reach", ()), rerun
        )
    if kind == "step_budget_divergent":
        n_div = len(d.state.get("step_budget_divergent", []))
        return [
            f"INCOMPLETE:  {n_div} mutant(s) diverged deterministically (step budget exceeded).",
            "",
            _row("· Divergent", f"{n_div} mutant(s) diverged deterministically (step budget exceeded)."),
            _row("", "The mutant(s) remove loop termination or diverge from original execution."),
            _row("", "Deterministic divergence is NOT an equivalence gap — nothing to `flag`."),
        ]
    if blocked or result.missing_lines:
        action = _derived_input(
            None,
            result,
            rep,
            fn,
            verb=rerun,
            report=report_path,
            attempted_inputs=attempted_inputs,
            plan=d.plan,
        )
        # An environment-gated line gap earns the honest decline FIRST: some uncovered lines sit
        # behind a read of the clock/filesystem/env, which no `--input` value reaches, so the ask
        # below is impossible for them. Saying so up front is the difference between a driver that
        # supplies a fixture and one that loops forever on inputs that never land.
        if result.missing_lines and result.environment_gated:
            action = _environment_gated_caveat(result.environment_gated) + action
        return action + _unconsulted_beside_rows(result)
    # A synthesized suite has never been read by anyone. "Every behaviour pinned" is true of
    # it and is NOT "reviewed": with no pre-existing test, the pins record what the code does
    # TODAY — a bug included is a bug frozen, and the next `converge` will defend it. That is
    # a different next step from the converged-a-real-suite case, and it outranks the others,
    # so it goes last where the eye lands.
    review = (
        [
            "",
            "       NOTE: no pre-existing test reached this function, so the suite above is",
            "       entirely synthesized — a CHARACTERIZATION of current behaviour, not a",
            "       review of intended behaviour. Read the assertions before trusting them:",
            "       anything wrong today is now pinned wrong.",
        ]
        if getattr(result, "synthesized_only", False)
        else []
    )
    # The pin->style handoff (Finding A): correctness is DONE at this ✓ COMPLETE, which is exactly
    # when the style half should fire — loudly, as the self-evident next move, not a parenthetical
    # "optional". It names the WHOLE second beat (the fuller `plan` map, `decompose`, `survey`),
    # CONDITIONAL on this moment and never shown before correctness is done. The `flag` pointer in the
    # equivalent branch stays (it is correct WHEN unproven-equivalents exist); the handoff is additive.
    style_handoff = [
        "",
        "       NEXT — the style pass (behaviour is pinned; this is the self-evident next move):",
        *(f"         {_command_text(argv)}" for argv in d.optional),
        *(
            f"         ({_withheld_sentence(verb, missing)})"
            for verb, missing in d.withheld
            if verb != "flag"
        ),
        "         (efficiency: verify-rewrite --budget against a receipt from policy "
        f"{getattr(result, 'policy_id', None) or 'unversioned'})",
    ]
    if rep is not None and rep.equivalent:
        # #71: the residual is named for what the search established — boundary-probed or not, crash-
        # distinguished or not — never filed under undecidability by default, and `flag` is offered only
        # for survivors no known or printed input distinguishes. The record's residual when it holds one
        # (a settled code), the same derivation otherwise.
        basis, ids = (
            d.residual
            if d.residual is not None
            else _settled_residual(rep, getattr(result, "param_names", None))
        )
        more = f"  ({len(ids) - 1} more in the report)" if len(ids) > 1 else ""
        flag_lines = []
        # `flag` is offered only over flaggable ids: a crash-class residual's ids are named, never flagged.
        for first in ids[:1] if residual_ids_key(basis) == "flaggable_ids" else ():
            flag = _carried_argv(universe, "flag", fn, first)
            if flag is None:
                missing = _universe_code(universe, "flag")[1]
                flag_lines.append(f"       {_withheld_sentence('flag', missing)}.")
            else:
                flag_lines.append(
                    f'       If you can PROVE one equivalent: {_command_text(flag)} --note "why"{more}'
                )
        # A residual of stale returns only (#140 item 1): the remedy is two --input values whose results
        # differ, so the DONE names the command to run with them, as a template — never a flag.
        second_call = (
            [
                "       To kill it, supply two inputs whose results differ:",
                f"         {_command_text(_converge_rerun(universe, fn))} "
                '--input "(<A>,)" --input "(<B>,)"   # replace every <...> slot',
            ]
            if basis == "history"
            else []
        )
        return [
            "DONE:  every killable behaviour Detective found is pinned.",
            *(f"       {line}" for line in residual_done_why(basis).split("\n")),
            *second_call,
            *flag_lines,
            *style_handoff,
            *review,
        ]
    return [
        "DONE:  the suite pins every behaviour this function makes.",
        *style_handoff,
        *review,
    ]


def _environment_gate_shown(reads: tuple[str, ...]) -> str:
    return "; ".join(reads[:3]) + (f" (+{len(reads) - 3} more)" if len(reads) > 3 else "")


def _process_state_fixture_hint(reads: list[str]) -> str:
    """How a test controls the interpreter state ``reads`` name (pure): the monkeypatch for each distinct
    attribute, read off the reasons `purity.process_state_read` words (``reads process state via sys.modules``
    / ``…via platform.system``). The first three are named; the cap is disclosed."""
    targets = list(dict.fromkeys(r.rsplit(" ", 1)[-1] for r in reads))
    hints = []
    for target in targets[:3]:
        if target == "sys.modules":
            hints.append(
                "`monkeypatch.setitem(sys.modules, name, module)` / `monkeypatch.delitem(sys.modules, name)`"
            )
        elif target.startswith("sys."):
            hints.append(f"`monkeypatch.setattr(sys, {target.split('.', 1)[1]!r}, value)`")
        else:
            module, _, attr = target.partition(".")
            hints.append(f"`monkeypatch.setattr({module}, {attr!r}, lambda: value)`")
    return "; ".join(hints) + (f" (+{len(targets) - 3} more)" if len(targets) > 3 else "")


def fixture_purpose(has_line_gap: bool, has_killable: bool) -> str:
    """What a fixture hand-back over an environment read is FOR (pure — pinned).

    The block used to say "build the external state the uncovered line(s) read" whenever the read gated
    anything, so a function whose every line was covered, with only killable mutants whose goldens the read
    refuses, was told to reach lines that were not open. Three states, three headers:

      "lines"    a line gap sits behind the read: the test must reach those lines
      "mutants"  no line is open; killable mutants remain whose golden the read refuses (the function's
                 value depends on state no argument sets), so only a test that controls that state pins them
      "both"     both are open
      "none"     neither is open (the block is not reached from a settled run); the generic wording
    """
    if has_line_gap and has_killable:
        return "both"
    if has_line_gap:
        return "lines"
    return "mutants" if has_killable else "none"


def _environment_gate_action(
    kind: str, reads: tuple[str, ...], d: Decision, fn: str, purpose: str = "lines"
) -> list[str]:
    """The block for a line gap gated only by state an argument cannot set (#101): the capability that
    declares it, or the fixture hand-back — never an ``--input`` ask no value of an argument can answer."""
    shown = _environment_gate_shown(reads)
    if kind == "declare_clock":
        return [
            f"DO THIS:  {_command_text(d.argv)}",
            "",
            _row("· Why", "the uncovered line(s) sit behind a read of the clock:"),
            _row("", f"  {shown}"),
            _row("", "no --input value reaches them; --clock freezes the clock they read. The"),
            _row("", f"epoch {int(_EXAMPLE_CLOCK_EPOCH)} is an example — any freeze covers the read."),
        ]
    if kind == "declare_env":
        return [
            "DECLARE:  re-run with --env NAME=value for each variable the line reads",
            "",
            _row("· Why", "the uncovered line(s) sit behind a read of the process environment:"),
            _row("", f"  {shown}"),
            _row("", "no --input value reaches them; --env declares the variable. Its value is"),
            _row("", "yours to choose, so no command is printed for it."),
        ]
    from .capabilities import process_state_covers

    process = [r for r in reads if process_state_covers(r)]
    killable = len(d.state.get("killable", ()))
    header, why = {
        "lines": (
            "WRITE TEST:  build the external state the uncovered line(s) read, in a fixture",
            "the line(s) sit behind a read no --input and no declarable capability reaches:",
        ),
        "mutants": (
            f"WRITE TEST:  pin the {killable} killable mutant(s) with a test that controls the state read",
            "no line is uncovered; the mutant(s) stay killable: the function reads state no argument sets:",
        ),
        "both": (
            f"WRITE TEST:  reach the uncovered line(s) and pin {killable} killable mutant(s), "
            "controlling the state read",
            "the line(s) and the mutant(s) depend on a read no --input or capability reaches:",
        ),
    }.get(
        purpose,
        (
            "WRITE TEST:  build the external state the function reads, in a fixture",
            "the function reads state no --input and no declarable capability reaches:",
        ),
    )
    return [
        header,
        "",
        _row("· Why", why),
        _row("", f"  {shown}"),
        _row(
            "",
            "a fixture (a tmp file, a monkeypatched read) or a hand-written test "
            + ("reaches them." if purpose == "lines" else "pins them."),
        ),
        *(
            [
                _row(
                    "",
                    "every golden the search could write is refused, so no --input value pins them either.",
                )
            ]
            if purpose in ("mutants", "both")
            else []
        ),
        *(
            [
                _row(
                    "· Process state", "the interpreter's own state is not an argument and no golden captures"
                ),
                _row("", "it: a test controls it, e.g. " + _process_state_fixture_hint(process) + "."),
            ]
            if process
            else []
        ),
        _row(_THEN_ROW, _command_text(d.then or _converge_rerun(d.run_universe, fn))),
    ]


def _environment_gated_caveat(reads: tuple[str, ...]) -> list[str]:
    """The honest decline for an environment-gated line gap. Some uncovered lines sit behind a
    read the caller's ARGUMENT cannot set — the clock, the filesystem, the process env — so no
    `--input` value reaches them. Name the reads, point at the two ways in (a fixture or a
    hand-written test), and keep the `--input` ask that follows for any ARGUMENT-gated line.
    Without this, the tool asks for an input that provably cannot close the gap (the impure-line
    trap): `get_cached_model(model_id)` returns early unless `<id>/meta.json` exists, so its body
    is unreachable by any `model_id` string, yet the tool kept asking for one."""
    shown = "; ".join(reads[:3]) + (f" (+{len(reads) - 3} more)" if len(reads) > 3 else "")
    return [
        _row("⚠ environment-gated", "some uncovered lines sit behind external state, not arguments:"),
        _row("", f"  {shown}"),
        _row("", "  no --input value reaches a branch gated by the clock / filesystem / env."),
        _row("", "  supply a fixture (tmp file, monkeypatched clock) or write those lines by hand;"),
        _row("", "  the --input ask below still applies to any ARGUMENT-gated line."),
        "",
    ]


# One label column for the whole report, so every line hangs off the same gutter. Hand-counted
# padding drifts the moment any label changes length, and a report whose columns do not line up
# reads as unmaintained no matter how correct the words are.
_LABEL_W = 21

# The barrier between the live `▸` stream and the printed report. The stream is progress on a
# run that can take minutes; the report is the product. Without a rule they are one wall of
# text, and a reader cannot tell which lines they are meant to act on — the progress narration
# reads as findings. Rendered wide enough to survive a wrapped terminal.
_RULE = "─" * 78
# The two row labels every report shares — one spelling each, so the renderers cannot drift.
_FULL_REPORT_ROW = "· full report"
_RECORDED_ROW = "✓ recorded"
# The rest of the shared vocabulary, for the same reason: a reader learns these labels once and
# then recognises them everywhere, so a renderer spelling one slightly differently would read as
# a different kind of section. One definition each.
_WHY_FIRST_ROW = "· Why first"
_FIX_ROW = "· Fix"
_DO_THIS_ROW = "· Do this"
_THE_FINDING_ROW = "· The finding"
_SIGNATURE_ROW = "· Signature"
_THEN_ROW = "· Then"
_WHY_IT_MATTERS_ROW = "· Why it matters"
_WHY_NOT_INPUT_ROW = "· Why not --input"
_RESOLVE_ROW = "· Resolve"
_STOP_PREFIX = "STOP:  "
# The block head for a run whose measurement withholds the verdict, named once like `_STOP_PREFIX`.
_INCOMPLETE_PREFIX = "INCOMPLETE:  "
# The engine's own encoding of an outcome that RAISED (`<raised …>`, see ``equivalence``): a
# witness side carrying it is an exception, never a value an ``==`` could pin.
_RAISED_PREFIX = "<raised"
# The state directory's name, which several messages quote back to the reader.
_STATE_DIR = ".detective"
# Load-failure prose. Several renderers say these and must say them IDENTICALLY: the advice works
# because a reader recognises the same diagnosis wherever it surfaces, so drift reads as a
# different problem.
_MODULE_NOT_IMPORTED = "the target module could not be imported"
_RUN_UNDER_INTERPRETER = "run under an interpreter/venv that has the missing dependency"
_BLINDNESS_NOT_RESULT = "blindness, not a result. No --input runs without the module, and"
# argparse help shared by the verbs that take a path rather than a target.
_PROJECT_ROOT_PATH_HELP = "project root the path is relative to"
# What a candidate-equivalent survivor actually warrants saying. Both converge and audit render
# this row; one spelling, same reason as the labels above.
#
# It read "no input distinguishes them" — a claim about ALL inputs, asserted from a BOUNDED search,
# while converge's own DONE block scoped the same fact correctly ("any input Detective FOUND").
# Measured false 2026-09-08: `Detective/cli.py::outcome_disposition` reported ✓ COMPLETE modulo 4
# unproven-equivalent, and four literal inputs — (1,0,False), (2,0,True), (0,1,False), (1,1,False)
# — killed all four. The signature is (int, int, bool): fully expressible, no un-exercised branch.
# So the residual is not reliably an undecidability frontier; some of it is search budget, and the
# row must not assert the frontier. Second instance of the same defect (docs §R5, §R5b).
_UNPROVEN_EQUIV_BASIS = "the search found no distinguishing input"

# How many derived requirements one command carries. `--input` is repeatable and each call kills
# whatever it reaches, so the interface imposes no ceiling — this is only a wall-of-text guard.
# Set high on purpose: a reader who can close ten requirements in one command should not be made
# to run ten commands, and the repetition of the template IS the signal for how many calls to
# author. Whatever is left over is NAMED with a pointer to the report; a bound that is not
# disclosed reads as "this is all of them", which is how 65 requirements looked like 1.
_MAX_BATCH = 10


def _row(label: str, text: str) -> str:
    """`  label...  text` on the report's single gutter."""
    return f"  {label:<{_LABEL_W}}{text}"


def _engine_owned_rows(ownership: str) -> list[str]:
    """The page's one line saying the run was measured isolated because the target is part of the engine
    doing the measuring; no row for a code that changed nothing (`engine.engine_owned_notice`)."""
    from .engine import engine_owned_notice

    notice = engine_owned_notice(ownership)
    return [_row("· isolated", notice)] if notice else []


def _helper_sig(ex) -> str:
    """`name(params) -> returns` — the extraction's interface on one line."""
    return f"{ex.helper_name}({', '.join(ex.params)}) -> {', '.join(ex.returns) or 'None'}"


def _helper_preview(ex, n: int = 3) -> list[str]:
    """The first `n` lines OF THE HELPER, found by name in the rewritten module.

    Not `new_source[:n]`. `new_source` is the whole rewritten FILE, so slicing its head
    printed whatever happens to sit at line 1 — for a module beginning `class Account:` the
    report named `_compute_rate` and then showed the class. It only ever looked right when
    the helper landed at the top, which is why it survived: the demo file always did.
    """
    src = ex.new_source.splitlines()
    start = next((i for i, ln in enumerate(src) if ln.startswith(f"def {ex.helper_name}(")), None)
    if start is None:  # spliced under a decorator/class, or renamed — show nothing, never a lie
        return []
    gutter = " " * (_LABEL_W + 2)
    return [f"{gutter}│ {ln}" for ln in src[start : start + n]] + [f"{gutter}│ …"]


def _headline_counts(proof, rep) -> str:
    """`· 139 behaviours · 11 pinned · 128 candidate-equivalent` — the scoreboard, or ''."""
    if proof is None:
        return ""
    parts = [f"{proof.total_mutants} behaviours", f"{proof.value_killed} pinned"]
    # #36: name the two residual classes, never the union labelled "candidate-equivalent" — a
    # crash-only mutant has a distinguishing input and is not an unproven equivalence.
    if rep is not None:
        if rep.plain_candidate_equivalent:
            parts.append(f"{len(rep.plain_candidate_equivalent)} candidate-equivalent")
        if rep.identical_to_original:
            parts.append(f"{len(rep.identical_to_original)} identical to the original")
        if rep.history_dependent:
            parts.append(f"{len(rep.history_dependent)} history-dependent")
        if rep.crash_only:
            parts.append(f"{len(rep.crash_only)} crash-only")
    return " · " + " · ".join(parts)


def _residual_action(
    r, proof, rep, target: str, root: str = ".", universe: UniverseOptions | None = None
) -> list[str]:
    """The next action when the proof is incomplete: the DERIVED input, never an invented one
    and never a slot for the reader to author.

    The engine already computes what the input must satisfy, and it is neither a guess nor a
    template:

    * a witness IS a real call — the equivalence search ran it and saw the mutant differ, so
      `assert f(args) == original` is a literal fact about this code. It is SUGGESTED, not
      applied, because `property_holds` could not verify it sound; that gap is the abstention,
      not an excuse to say less.
    * a BOUNDARY mutant's distinguishing input is the EQUALITY edge, and `_boundary_hint`
      derives it from the comparison whose operator shifted: "supply an input where qty == 0"
      is the valid relation WITH its precondition (oracle-LIGHT, not oracle-free).

    Printing `--input "(<account>, <charges>)"` and "fill the slots with ONE real call" throws
    all of that away and hands the reader the derivation the pipeline exists to do. It also is
    not pasteable — `<account>` is not Python — so the one line the report is judged on fails
    the only test that matters.

    Every command it prints carries the run's universe (#115): `decompose --two-sign` that named
    `decompose --apply` or `converge --full` bare sent the reader to a proof over the one-sign universe,
    which "can certify a rewrite that crossed a μ⁻ fence".
    """
    universe = universe if universe is not None else UniverseOptions()
    out: list[str] = []
    # A line gated by state no argument sets (#101): decompose takes no --clock/--env, so neither an
    # `--input` nor a re-run of decompose can close it; `converge` can declare the capability.
    gate = (
        environment_gate_kind(list(proof.environment_gated), False, False)
        if proof is not None and getattr(proof, "missing_lines", ())
        else "none"
    )
    if gate != "none":
        fix = {
            "clock": _converge_rerun(dataclasses.replace(universe, clock=_EXAMPLE_CLOCK_EPOCH), target),
            "clock_env": _converge_rerun(dataclasses.replace(universe, clock=_EXAMPLE_CLOCK_EPOCH), target),
        }.get(gate)
        out.append("STOP.  decompose cannot prove this function: its uncovered line(s) read state no")
        out.append("       --input reaches, and decompose takes no --clock or --env. Source NOT touched.")
        out.append("")
        out.append(_row("· Reads", _environment_gate_shown(tuple(proof.environment_gated))))
        if fix is not None:
            out.append(_row("· Declare it", f"{_command_text(fix)}   # then re-run decompose"))
        else:
            out.append(
                _row(
                    "· Fixture",
                    "build that state in a test, then re-run"
                    if gate == "process_state"
                    else "build that state in a test (or declare --env on converge), then re-run",
                )
            )
        return out
    if rep is None:
        out.append(_row(f"{proof.final_survivors} unpinned", "the classification did not run, so which"))
        out.append(_row("", "mutants block is unknown. Source NOT touched."))
        out.append("")
        full = _command_text(_carried_argv(universe, "converge", target, "--full"))
        out.append(f"DO THIS:  {full}     # then re-run decompose")
        return out

    n_kill, n_unc = len(rep.killable), len(rep.unclassified)
    # The classes apart (B-classes): an unresolved candidate "looks equivalent"; the crash class is an
    # observed difference and never does; both withhold an automatic application, which the proof names.
    n_cand, n_crash = len(rep.candidate_equivalent), len(rep.crash_class)
    unit = "behaviour(s)" if (n_kill + n_unc) != 1 else "behaviour"
    why = "a real input distinguishes them" if n_kill else "no input Detective built reaches them"
    out.append(_row(f"{n_kill + n_unc} {unit}", f"block the proof — {why}."))
    if n_cand:
        out.append(_row("", f"{n_cand} more look equivalent and do NOT block."))
    if n_crash:
        out.append(
            _row("", f"{n_crash} more are in the crash class (a crash distinguishes each) and do NOT block.")
        )
    out.append(_row("", "Your source was NOT touched."))
    out.append("")
    out += _derived_input(
        r,
        proof,
        rep,
        target,
        verb=_command_text(_carried_argv(universe, "decompose", target, "--apply")),
    )
    return out


def _blocked_action(rep, target: str, universe: UniverseOptions | None = None) -> list[str]:
    """The terminal when the proof suite is mutation-complete but the extraction could NOT be
    proven because candidate-equivalent / crash-only survivors remain (#decompose-banner).

    This is NOT a rejection — no trial ran against a sufficient suite, so the tool never
    observed a behaviour change. `apply_decomposition` withholds the proof suite while unproven
    survivors stand (a green trial would prove only the pinned behaviours), and `trial_verdict`
    returns ``unproven``. The honest next action is to resolve those survivors — `flag` the
    truly-equivalent, or supply the ``--input`` that kills a killable one — never a claim, from
    a run that tested nothing, that the rewrite changes behaviour. The distinction is the whole
    reason the banner reads the trial code instead of ``functionally_complete``.

    The command it names carries the run's universe (#115): the proof it asks for is over that universe.
    """
    universe = universe if universe is not None else UniverseOptions()
    # The classes the proof is conditional on, by id (B-classes): a proven equivalence blocks nothing.
    cand = tuple(v.mutant_id for v in rep.candidate_equivalent) if rep is not None else ()
    crash = tuple(v.mutant_id for v in rep.crash_class) if rep is not None else ()
    out = [
        "STOP.  Not a rejection — this rewrite was never tested. The proof suite kills every",
        "       KILLABLE mutant but keeps unproven survivor(s), so a green trial would prove",
        "       only the pinned behaviours. The extraction is proposed, not proven, and your",
        "       source was NOT touched.",
        "",
    ]
    if cand:
        out.append(_row("· blocked by", f"{len(cand)} candidate-equivalent: {', '.join(cand[:4])}"))
    if crash:
        out.append(_row("· blocked by", f"{len(crash)} crash class: {', '.join(crash[:4])}"))
    again = _command_text(_carried_argv(universe, "decompose", target, "--apply"))
    if cand:
        out.append(_row("· to prove it", "flag the candidate(s) truly equivalent, or supply --input to"))
        out.append(_row("", "kill them"))
    if crash:
        # Never `flag` for the crash class: an execution distinguishes each, so it is not an equivalence.
        out.append(_row("· to prove it", "pin each crash-class value with a test that asserts it"))
    out.append(_row("", f"then  {again}"))
    return out


def _hint_relation(hint: str) -> str:
    """The bare relation out of a boundary hint — "where amt == 0"."""
    tail = hint.split("—", 1)[-1].strip()
    # Lower-case: the caller opens the sentence ("That reaches the branch: where amt == 0.").
    return tail[len("supply an input ") :] if tail.startswith("supply an input ") else tail


def _call_args_source(args) -> str:
    """A call's positional arguments as source — ``f(<this>)`` — each in `literal_source`'s spelling,
    not `repr`'s (#78): a NaN prints `float('nan')`, which `--input` accepts AND a pasted test can run;
    `repr`'s bare `nan` is a NameError in a test and was, before #78, refused by `--input` too."""
    from .equivalence import literal_source

    return ", ".join(literal_source(a) for a in args)


def _witness_args(w) -> str:
    """A witness's args as a tuple literal. `(1)` is not a tuple, it is `1` — a one-argument
    call needs the trailing comma or the command does not parse as what it claims to be."""
    return _call_args_source(w.args) + ("," if len(w.args) == 1 else "")


@dataclass(frozen=True)
class InputPlan:
    """One next-action decision, before any human or MCP surface renders it.

    ``records`` is the same plan as TYPED data — one JSON-ready mapping per distinct item, in the
    order of ``items`` and under the same ``_MAX_BATCH`` bound — which the decision record carries
    where the page prints the rendered strings. Built by `_input_plan` from the SAME branch that
    builds ``items``, so the two cannot drift. Empty by default.
    """

    kind: str
    items: tuple[str, ...]
    item_total: int
    obligation_total: int
    records: tuple[dict, ...] = ()


def _input_plan(kind: str, items: list[str], obligation_total: int, records: list[dict]) -> InputPlan:
    """Keep distinct inputs separate from the obligations those inputs discharge.

    ``records`` runs parallel to ``items``, one per item as the branch produced it, repeats included.
    A repeated item keeps its FIRST record, and every list that record carries (the mutant ids, the
    mutants) is extended by the repeat's, so each distinct item's record names every obligation the
    item stands for — the typed form of the count the page prints beside it.
    """
    distinct = tuple(dict.fromkeys(items))
    merged: dict[str, dict] = {}
    for item, record in zip(items, records, strict=True):
        if item not in merged:
            merged[item] = dict(record)
            continue
        for key, value in record.items():
            if isinstance(value, list):
                merged[item][key] = [*merged[item][key], *value]
    typed = tuple(merged[item] for item in distinct)
    return InputPlan(kind, distinct[:_MAX_BATCH], len(distinct), obligation_total, typed[:_MAX_BATCH])


def _plan_signature(plan: InputPlan) -> dict:
    """The signature of the ask a plan makes — ``{"kind", "digest"}`` over the plan's TYPED records, the
    ones `_input_plan` holds and the decision record carries (`ledger.plan_signature`). The one place a
    plan becomes a signature: the comparison against the earlier run (`_converge_decision`) and the entry
    the ledger records for the next run (`_run_converge`, `_run_audit`) read the same value."""
    return plan_signature(plan.kind, list(plan.records))


def _pin_record(verdict, call_args: str, render_test: Callable[[Any], tuple[str | None, str]] | None) -> dict:
    """The typed item of a ``hand_pin`` / ``repeated`` plan: the call's args literal, both outcome reprs
    IN FULL (as the page's item prints them — #125: a cut ask cannot be written), the mutant, and
    Detective's own test for it with the status that says how it came to be (D1b §1): ``rendered`` (a
    test), ``declined`` (the writer returned None, or no renderer is reached where the item is built:
    ``test`` is None), or ``render_failed:<exception type>`` (rendering raised: ``test`` is None). A
    failure is never recorded as a decline — the two are different facts with different remedies."""
    witness = verdict.witness
    test, status = render_test(verdict) if render_test is not None else (None, "declined")
    return {
        "input": call_args,
        "original": witness.original,
        "mutant": witness.mutant,
        "mutant_id": verdict.mutant_id,
        "test": test,
        "test_status": status,
    }


@dataclass(frozen=True)
class Decision:
    """One verb's decision as ONE typed record, computed once per invocation where the verb's handler
    holds the result, and consumed by both the printed page and ``--json``.

    Detective computed every one of these decisions already, in pinned pure functions, and handed
    them only to the page: ``--json`` carried the raw result and never the decision, so a consumer of
    the machine channel had to re-derive what the page routes on — a second reading of the same facts
    (COMMUNICATING_DETERMINISM §9.8). And the outcome reached the ledger only from inside the page's
    renderer, so a ``--json`` run, a ``--full`` run and the stale and cut endings recorded none.

    ``code`` is the verb's next-action code — the same value the page routes on. ``kind`` and
    ``remedy`` are the move the printed block states (the verb's ``*_step`` decision); ``argv`` and
    ``then`` its Detective commands as tokens after ``detective``. ``plan`` is the typed input plan
    (converge's, or a ``sample`` request with its ``note``); ``residual`` the basis and flaggable ids
    a DONE names; ``optional`` converge's NEXT commands; ``state`` the decided values the raw payload
    does not carry. ``marker_declared`` is an INPUT converge's step consumed and its page reads back
    (`_dead_suite_action`); it is not part of the record.

    ``final`` is the exact FINAL line the page prints (`_final_banner`), carried so the label that
    quotes a converge reads it and nothing re-renders it (D1b §7); audit's and regime's pages print none,
    so theirs is None. ``supplied`` is this run's own ``--input`` strings, kept on the record ONLY when
    the step is the ``supplied_did_not_reach`` hand-back (D1b §6), where the plan carries them beside the
    ask they failed to change. ``two_sign`` identifies the run's mutation-policy choice: it travels in
    the serialized record and in every subsequent measurement/preservation command (D1b §11).
    ``universe`` widens that to every universe-defining option the run used (#115) — read through
    ``run_universe``, which falls back to the policy choice alone for a verb that builds no record —
    and ``withheld`` names each command the page does not print because it cannot reproduce that
    universe, with the options it lacks.
    """

    verb: str
    code: str
    route: str
    kind: str
    remedy: str
    argv: tuple[str, ...] | None
    then: tuple[str, ...] | None
    plan: InputPlan | None
    note: str
    residual: tuple[str, tuple[str, ...]] | None
    optional: tuple[tuple[str, ...], ...]
    state: dict
    marker_declared: bool = False
    final: str | None = None
    supplied: tuple[str, ...] = ()
    two_sign: bool = False
    universe: UniverseOptions | None = None
    withheld: tuple[tuple[str, tuple[str, ...]], ...] = ()

    @property
    def run_universe(self) -> UniverseOptions:
        """The run's universe-defining options: the record when the handler built one, else the
        policy choice alone — so every decision answers from ONE place (#115)."""
        return self.universe if self.universe is not None else UniverseOptions(two_sign=self.two_sign)


def residual_ids_key(basis: str) -> str:
    """The key a decision record's residual ids are serialized under, from the residual's basis (#142 item 3,
    pure — pinned).

    Every residual was recorded as ``{"basis", "flaggable_ids"}``, so a ``step_budget_divergent`` residual
    — whose own page says "Deterministic divergence is NOT an equivalence gap — nothing to `flag`" —
    named its mutants as flaggable. A key says what its ids ARE:

      "divergent_ids"    the basis is ``step_budget_divergent``: mutants that exceeded the step budget; no
                         `flag` applies (the 2026-10-25 ruling)
      "crash_class_ids"  the basis is ``crash_only`` or ``crash_only_unreached`` (B-classes, entry 42): the
                         crash class, mutants an execution distinguishes by a crash — never flaggable
      "flaggable_ids"    every other basis: survivors a `flag` may be offered for (`_flaggable_ids`)
    """
    if basis == "step_budget_divergent":
        return "divergent_ids"
    if basis in ("crash_only", "crash_only_unreached"):
        return "crash_class_ids"
    return "flaggable_ids"


def _decision_payload(d: Decision) -> dict:
    """The record a ``--json`` payload carries under ``decision`` — the same object the page consumed.

    ``plan`` is present exactly when the decision holds one, which is when the step is ``supply``,
    ``write_test`` or ``hand_back``, or ``run`` for a ``witness`` plan: converge's ``close_the_gap``
    and the ``sample`` request of ``provide_sample`` are the only decisions that build one. On the
    ``supplied_did_not_reach`` hand-back it is the ask as it came back, with ``supplied`` — this run's own
    ``--input`` strings — beside it (D1b §6).
    """
    plan = None
    if d.plan is not None:
        plan = {
            "kind": d.plan.kind,
            "items": [dict(record) for record in d.plan.records],
            "item_total": d.plan.item_total,
            "obligation_total": d.plan.obligation_total,
            "note": d.note,
        }
        if d.remedy == "supplied_did_not_reach":
            plan["supplied"] = list(d.supplied)
    return {
        "verb": d.verb,
        "code": d.code,
        "route": d.route,
        "step": {
            "kind": d.kind,
            "argv": list(d.argv) if d.argv is not None else None,
            "then": list(d.then) if d.then is not None else None,
            "remedy": d.remedy,
        },
        "plan": plan,
        "residual": (
            {"basis": d.residual[0], residual_ids_key(d.residual[0]): list(d.residual[1])}
            if d.residual is not None
            else None
        ),
        "optional": [list(command) for command in d.optional],
        "state": d.state,
        "final": d.final,
        "two_sign": d.two_sign,
        "universe": list(_universe_code(d.run_universe, "converge")[1]),
        "withheld": [{"verb": verb, "missing": list(missing)} for verb, missing in d.withheld],
    }


def witness_fact(w) -> dict:
    """The distinguishing fact a survivor's witness carries across the seam (Slice 2, Task D1): the input, the
    two outcomes, and the receiver-state pins. The live pin-soundness payloads (``original_value``,
    ``mutant_value``) stay in Detective and are never emitted."""
    return {
        "args": list(w.args),
        "original": w.original,
        "mutant": w.mutant,
        "state_pins": None if w.state_pins is None else [[attr, value] for attr, value in w.state_pins],
    }


def _survivor_report_payload(report) -> dict | None:
    """The declared ``survivor_report`` contract a ``--json`` payload carries (Slice 2, Task D2; template:
    ``_decision_payload``). One entry per measured mutant carries its sign and its distinguishing fact (or
    null); the unclassified ids and their aligned signs pass through unchanged. No other SurvivorReport field
    crosses: those stay Detective-internal. ``None`` (JSON null) when the run produced no survivor report: no
    survivors, a failing floor, or a classification that raised."""
    if report is None:
        return None
    return {
        "verdicts": [
            {
                "mutant_id": v.mutant_id,
                "polarity": v.polarity,
                "operator": v.operator,
                "mode": v.mode,
                "killable": v.killable,
                "witness": None if v.witness is None else witness_fact(v.witness),
            }
            for v in report.verdicts
        ],
        "unclassified": list(report.unclassified),
        "unclassified_signs": [dict(sign) for sign in report.unclassified_signs],
    }


def _witness_input(witness) -> str | None:
    """The exact ``--input`` payload iff Detective's own parser accepts it (#58)."""
    rendered = f"({_witness_args(witness)})"
    try:
        _parse_supplied_inputs([rendered])
    except SystemExit:
        return None
    return rendered


def _shell_input_flag(rendered: str) -> str:
    """Quote one parser-validated input without making ordinary literals noisy."""
    if not any(ch in rendered for ch in ('"', "$", "`", "\\", "\n")):
        return f'--input "{rendered}"'
    return f"--input {shlex.quote(rendered)}"


def residual_input_route(inputs_expressible: bool, has_line_gaps: bool) -> str:
    """Choose an executable residual action (#D/#44, pure — pinned).

    A literal-input command cannot cross a known object boundary. Reach requirements
    still matter there, but must be realized by a fixture or a primitive extraction.
    """
    if not inputs_expressible:
        return "fixture"
    if has_line_gaps:
        return "lines"
    return "author"


def _derive_input_plan(
    proof,
    rep,
    attempted_inputs: tuple[str, ...] = (),
    render_test: Callable[[Any], tuple[str | None, str]] | None = None,
) -> InputPlan:
    """What the engine DERIVED about the inputs it still needs — as typed action data.

    Returns ``(kind, items, total)``:

    * ``("witness", ['(1,)', "(0, 'gold')"], n)`` — each item is a real call the engine RAN and
      saw a mutant differ on. Paste it. SUGGESTED, not applied: `property_holds` could not
      verify the test sound, and that gap is the abstention.
    * ``("boundary", ['where qty == 0'], n)`` — each item is a relation the engine PROVED: two
      orderings differ exactly at the equality edge, recovered from the comparison whose
      operator shifted. Author a call satisfying it.
    * ``("author", [], 0)`` — nothing derived. The caller supplies the value outright, which is
      the documented interface ("You supply what only you know"), not a fallback.

    ``item_total`` counts distinct calls/objects/requirements. ``obligation_total`` counts the
    mutants or lines they discharge.  They are deliberately separate: one domain object can kill
    31 mutants, and calling that "31 objects" sends the user looking for data that does not exist.

    DATA, not text, because the two surfaces render different commands: a human runs
    `--input "(...)"`, a tool caller passes `inputs=["(...)"]`. Sharing the rendered STRING put
    terminal syntax into an MCP response — telling a caller to use a flag that does not exist
    there. Sharing the derivation cannot do that, and it is the part that must never drift.

    Each branch also builds the plan's TYPED ``records`` beside its ``items`` — the call or relation
    the item states, with the mutants it was derived from — which is what the decision record carries
    under ``plan``. ``render_test``, when given, renders Detective's own test for a ``hand_pin`` /
    ``repeated`` witness into that record's ``test`` and ``test_status``; without it the test is None and
    its status ``declined``. An ``internal`` item's ``condition`` is the expression Detective derived
    (``form`` ``expression``), with the sentence the page prints for it as the item's ``note`` (D1b §3).
    """
    witnesses = [v for v in (rep.killable if rep is not None else ()) if v.witness]
    # The parser, not a parallel type predicate, decides whether a witness is a COMMAND. This
    # round-trip is the load-bearing invariant: anything printed after `DO THIS` has already been
    # accepted by the exact parser that will receive it.
    commandable = [(v, rendered) for v in witnesses if (rendered := _witness_input(v.witness))]
    # ...AND only if an `--input`-derived test can actually CLOSE it. A witness whose two OUTCOMES
    # differ only by exception type/message (or share a repr) cannot be pinned by `==` on a return
    # value, so re-running `--input` recalls the same pin and the number never moves — the exact
    # forever-loop the equivalent branch below already skips crash-only survivors to avoid, and the
    # action invariant of #44: an input is offered only for a population an input can resolve. Those
    # witnesses route to `hand_pin` (write the exception/exact-value assertion by hand) instead of a
    # command that loops. Value witnesses are unaffected — `_outcome_needs_hand_pin` is False for two
    # plainly different return values, where `==` is exactly what separates them.
    input_closes = [
        (v, rendered)
        for v, rendered in commandable
        if not _outcome_needs_hand_pin(v.witness.original, v.witness.mutant)
    ]
    attempted = set(attempted_inputs)
    # D#140 item 6: an input a current test already calls is as attempted as one supplied by hand.
    fresh_inputs = [
        (v, rendered) for v, rendered in input_closes if rendered not in attempted and not v.witness_in_suite
    ]
    if fresh_inputs:
        return _input_plan(
            "witness",
            [rendered for _, rendered in fresh_inputs],
            len(fresh_inputs),
            [{"input": rendered, "mutant_ids": [v.mutant_id]} for v, rendered in fresh_inputs],
        )
    # The exact input was accepted, executed, and returned as the same residual. Offering it again
    # is a proven loop, not guidance. Route to the existing terminating hand-pin action.
    repeated_inputs = [
        (v, rendered) for v, rendered in input_closes if rendered in attempted or v.witness_in_suite
    ]
    # The outcomes print WHOLE in every WRITE TEST item below (#125): the ask is to write a test
    # pinning exactly these values, so a value cut to a prefix is an instruction that cannot be
    # followed — and two outcomes sharing a prefix printed (and deduplicated) as one.
    if repeated_inputs:
        items = [
            f"{rendered} — {_ALREADY_SAID[v.witness_in_suite and rendered not in attempted]}; "
            f"real {v.witness.original} vs mutant {v.witness.mutant}"
            for v, rendered in repeated_inputs
        ]
        return _input_plan(
            "repeated",
            items,
            len(repeated_inputs),
            [_pin_record(v, rendered, render_test) for v, rendered in repeated_inputs],
        )
    hand_pin = [v for v, _ in commandable if _outcome_needs_hand_pin(v.witness.original, v.witness.mutant)]
    if hand_pin:
        items = [
            f"({_witness_args(v.witness)}) — real {v.witness.original} vs mutant {v.witness.mutant}"
            for v in hand_pin
        ]
        return _input_plan(
            "hand_pin",
            items,
            len(hand_pin),
            [_pin_record(v, f"({_witness_args(v.witness)})", render_test) for v in hand_pin],
        )
    if witnesses:
        # One description per witness, repeats included: `_input_plan` keeps the first of each, in
        # order, exactly as the `if d not in descs` dedupe here used to — and pairs every witness's
        # mutant id with the description it shares.
        descs = [", ".join(f"a {type(a).__name__}: {a!r}" for a in v.witness.args) for v in witnesses]
        return _input_plan(
            "test",
            descs,
            len(witnesses),
            [{"description": d, "mutant_ids": [v.mutant_id]} for v, d in zip(witnesses, descs, strict=True)],
        )
    # (relation or condition, the candidate-equivalent survivor it was derived from) — one row per
    # survivor; `_input_plan` collapses repeats to the first, as the `not in` checks here used to. An
    # internal row also carries the region itself (D1b §3), so its record never has to read the
    # expression back out of the sentence the page prints.
    hint_rows: list[tuple[str, dict]] = []
    internal_rows: list[tuple[str, str, dict]] = []
    # Skip crash-only survivors: an input already distinguishes them and no value assertion can
    # pin them, so any input we ask for here is one the caller can supply and still see NO
    # progress — the same forever-loop `find_witness` skips them to avoid.
    for v in (v for v in (rep.equivalent if rep is not None else ()) if not v.crash_only):
        finding = _boundary_finding(
            v.diff_summary,
            tuple(proof.param_names) if proof.param_names is not None else None,
        )
        if finding is None:
            continue
        code, region = finding
        h = _boundary_hint_text(code, region)
        mutant = {"id": v.mutant_id, "category": v.category, "diff": v.diff_summary}
        if code == "edge":
            hint_rows.append((_hint_relation(h), mutant))
        else:
            internal_rows.append((h, region, mutant))
    hints = list(dict.fromkeys(rel for rel, _ in hint_rows))
    internal = list(dict.fromkeys(h for h, _, _ in internal_rows))
    # A DARK LINE OUTRANKS AN EQUIVALENT'S EDGE. `hints`/`internal` are read off
    # CANDIDATE-EQUIVALENT survivors — by construction nothing killable is left, so the only
    # progress still available is executing a line no test reaches. Asking for the edge first
    # asks for the wrong thing and cannot move the number: the reader supplies `billable == 1`,
    # every killable mutant is already dead, and the run returns byte-identical with the same
    # request. `missing_line_guards` is already computed for exactly this (converge.py) and was
    # reaching only the informational row; a mutant on a line that never runs can never die, so
    # coverage is a PRECONDITION for the kill axis, not a parallel one.
    gaps = _line_gap_rows(proof)
    route = residual_input_route(getattr(proof, "inputs_expressible", None) is not False, bool(gaps))
    if route == "fixture":
        return _input_plan("fixture", [g for g, _ in gaps], len(gaps), [r for _, r in gaps])
    if route == "lines":
        return _input_plan("lines", [g for g, _ in gaps], len(gaps), [r for _, r in gaps])
    if hints:
        return _input_plan(
            "boundary",
            [rel for rel, _ in hint_rows],
            len(hints),
            # The relation as the page prints it after "where ".
            [{"relation": rel.removeprefix("where "), "mutants": [m]} for rel, m in hint_rows],
        )
    if internal:
        # Issue #8: the region exists but reads a derived local — no direct input
        # constraint is derivable, and saying so IS the result (certified abstention).
        return _input_plan(
            "internal",
            [h for h, _, _ in internal_rows],
            len(internal),
            [_internal_record(h, region, m) for h, region, m in internal_rows],
        )
    return _input_plan("author", [], 0, [])


def _internal_record(sentence: str, region: str, mutant: dict) -> dict:
    """The typed item of an ``internal`` plan (D1b §3). Its ``condition`` is never empty: the expression
    Detective derived, as Python source with no wording added (``form`` ``expression``), and when
    Detective holds none, the condition's text as Detective holds it (``form`` ``prose``). The wording the
    page adds around the expression is the separate ``note``; a prose condition IS the wording, so its
    note is empty. The harness keys an item by its ``condition`` and mines value pools only from an
    expression, so the form is what tells it whether the text is code."""
    if region:
        return {"condition": region, "form": "expression", "note": sentence, "mutants": [mutant]}
    return {"condition": sentence, "form": "prose", "note": "", "mutants": [mutant]}


def _derive_inputs(proof, rep) -> tuple[str, list[str], int]:
    """Backward-compatible data adapter; new renderers consume :class:`InputPlan` directly."""
    plan = _derive_input_plan(proof, rep)
    return plan.kind, list(plan.items), plan.obligation_total


def _line_gap_rows(proof) -> list[tuple[str, dict]]:
    """Uncovered lines as REACH requirements — "line 30: service == 'overnight' and zone >= 5" —
    each with its typed form, ``{"line": 30, "guard": "service == 'overnight' and zone >= 5"}``.

    Guards are per-line and may be absent (an unconditional line sits behind no branch); such a
    line is still named, because "line 47" with no condition is actionable and silence is not, and
    its typed guard is "". Only the converge surface carries these fields, so a decompose `proof`
    yields nothing here and the derivation is unchanged for it.
    """
    guards = dict(getattr(proof, "missing_line_guards", ()) or ())
    return [
        (
            f"line {ln} — reached only when: {guards[ln]}" if ln in guards else f"line {ln} — reach it",
            {"line": ln, "guard": guards.get(ln, "")},
        )
        for ln in (getattr(proof, "missing_lines", ()) or ())
    ]


# Who already ran a witness's input (D#140 item 6): True when a current test calls it, False when the reader
# supplied it with `--input`. The WRITE TEST item names which, because the two are different facts.
_ALREADY_SAID = {True: "a current test already calls it", False: "supplied already"}


def suggested_assertion(call: str, original: str) -> str:
    """The assertion a suggested test states for ``call`` returning ``original`` (#76, pure — pinned).

    ``assert f(0.0, -0.5) == nan`` is unsatisfiable (``nan != nan``), and a bare ``inf`` is not a name.
    A repr that is not a Python literal (a non-finite number, an object) is compared by its repr, the
    form the written pins already use (``assert repr(result) == "nan"``, #78); a literal keeps ``==``.
    A ``<…>`` observation (a raise, an exhausted iterator) is no value and stays as observed.
    """
    text = str(original)
    if text.startswith("<"):
        return f"assert {call} == {text}"
    try:
        ast.literal_eval(text)
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        return f"assert repr({call}) == {text!r}"
    return f"assert {call} == {text}"


# How the universe count was obtained (D#134, `converge.universe_standing`) where it is not the exact
# census: a sampled run's count is an estimate, and one under the measured population is named as such.
_UNIVERSE_BASIS = {
    "estimate": " (estimated under the measured policy)",
    "estimate_below_measured": " (measured census: the static estimate fell below what was measured)",
}


_ORIGIN_WORD = {"intent": "hand-written", "characterization": "generated", "unattributed": "origin unknown"}


def removal_text(tests, origins) -> str:
    """The proposed-removal ids, each tagged with who wrote it (U5, #89, pure — pinned). A generated test is
    tagged too: the absence of a tag must not be what tells a person it is theirs. A test with no recorded
    origin is untagged (absence is not a value)."""
    by_id = dict(origins)
    return ", ".join(f"{t} [{_ORIGIN_WORD.get(by_id[t], by_id[t])}]" if t in by_id else str(t) for t in tests)


def hand_written_note(origins) -> str:
    """The sentence that warns a removal proposal includes a person's own tests (U5, #89, pure — pinned),
    or "" when it includes none. A kill matrix cannot see intent; a hand-written test carries meaning it
    does not."""
    n = sum(1 for _, origin in origins if origin == "intent")
    if not n:
        return ""
    return (
        f"{n} of these {'is' if n == 1 else 'are'} hand-written: a kill matrix cannot see what a test "
        "was written to say — read before you remove"
    )


def _outcome_needs_hand_pin(original: str, mutant: str) -> bool:
    """Whether a witness's two outcomes are beyond an ``==`` on the return value.

    True when either side is an exception (``<raised …>`` — the engine's own encoding, see
    ``equivalence``) or the reprs are identical. False for two plainly different values, where
    ``==`` is exactly the thing that separates them and advice to pin a repr is a non-sequitur
    printed under evidence that contradicts it.
    """
    return original.startswith(_RAISED_PREFIX) or mutant.startswith(_RAISED_PREFIX) or original == mutant


def line_gap_rationale(unclassified: int, killable: int) -> str:
    """WHY the reader is being asked to author inputs for uncovered lines (pure — pinned).

    The defect this replaces was a string literal. `_derived_input`'s "lines" branch stated, with
    no derivation of any kind:

        · Why    Every killable mutant is already dead. What is left is
                 lines no test executes; ...

    True on arc-dsl, where every killable really was dead. FALSE on conorheins `str2bool`, where
    the module could not import so classification never ran — `0/27 killed`, `0 pinned`, and
    `⚠ unclassified 27 — the search could not run on them` printed TWO ROWS ABOVE the claim, from
    the same data the renderer already held. The renderer could not tell the two apart because it
    never asked.

    Named codes, because these warrant different sentences and a bool would collapse them:

      * ``classification_incomplete`` — survivors remain UNCLASSIFIED, so nothing is known about
        whether a killable one is among them. Outranks the killable count, which is itself
        untrustworthy when the classifier did not finish.
      * ``killable_remain`` — classification finished and found killable mutants. Asking for line
        inputs while a known killable gap is open would rank the weaker task first.
      * ``every_killable_dead`` — the original claim, now earned rather than asserted.
    """
    if unclassified > 0:
        return "classification_incomplete"
    if killable > 0:
        return "killable_remain"
    return "every_killable_dead"


def line_gap_why(rationale: str) -> str:
    """The rendered Why for each `line_gap_rationale` state (pure — pinned).

    ONE OWNER per state, the same reason `cut_reason_sentence` is one: a sentence duplicated
    across render branches drifts, and the whole defect here was a sentence that outlived the
    condition it was true under.

    Newline-separated rather than a tuple of rows, deliberately, and the shape is load-bearing
    twice over. It matches `cut_reason_sentence` — one `str` per named code, from a dict — which
    pins ✓ COMPLETE 37/37; the tuple-returning form of THIS function measured UNGATEABLE with 3
    mutants the harness could not evaluate. A pure decision that cannot be pinned is not a pure
    decision worth having, so it takes the shape that can be. The caller splits and maps to
    `_row`, which costs it one loop instead of a branch per state.

    An unrecognised rationale returns a NAMED unknown rather than "": a blank Why beside an
    input request reads as "no reason", which is the shape this repair exists to remove.
    """
    return {
        "classification_incomplete": (
            "Classification did not finish, so whether a killable\n"
            "mutant remains is UNKNOWN — the lines below are the\n"
            "part that is known: no test executes them."
        ),
        "killable_remain": (
            "A killable mutant is still open. These uncovered lines\n"
            "are a second gap, not the first one to close."
        ),
        "every_killable_dead": (
            "Every killable mutant is already dead. What is left is\n"
            "lines no test executes; a mutant on a line that never\n"
            "runs cannot be killed, so reach these first."
        ),
    }.get(rationale, f"unrecognised rationale: {rationale}")


def residual_done_basis(
    candidate_equivalent: int,
    crash_only: int,
    boundary_probe: str,
    crash_only_undetected: int = 0,
    takes_arguments: bool = True,
    history_dependent: int = 0,
) -> str:
    """What the residual under a settled converge may be CLAIMED to be (#71, pure — pinned).

    The DONE block said of every residual: *"What remains cannot be distinguished by any input
    Detective found — whether it is truly equivalent is UNDECIDABLE in general … Leave them; they are
    not a gap."* The first clause is scoped; the rest files the residual under Rice-undecidability, and
    measurement says much of it was SEARCH BUDGET — five targets of five killed by obvious boundary
    probes (§R5b), one by the ``None`` of an ``int | None`` the search never tried. An operator following
    the advice flags those as equivalent, and a flag is honoured: the certificate silently weakens on
    the tool's own recommendation. Named codes, because each warrants a different sentence:

      "none"        no residual — the plain DONE
      "crash_only"  only crash-only survivors, and a current test fails under every one of them: an
                    input DOES distinguish each (by crash), so none is an equivalence candidate and
                    nothing is offered to `flag`
      "crash_only_unreached"
                    only crash-only survivors, and NO current test reaches ``crash_only_undetected`` of
                    them (D#140): the crash is the search's own observation, not the suite's, so "they
                    are detected" would be false of those (`crash_only_status` is the split)
      "history"     every candidate-equivalent is history-dependent (D#140 item 1): a stale mutant that
                    only a SECOND call with a different result kills. ``history_dependent`` is the subset
                    of ``candidate_equivalent`` that is; when only some are, the basis is the one for
                    the rest, and the history ones are never offered to `flag` (`_flaggable_ids`)
      "single_call" candidate-equivalents of a function that takes NO argument (D#140): its one call is
                    every input there is, so no input can be supplied and there are no boundaries to
                    probe; equivalent unless it reads state that varies between calls
      "probed"      candidate-equivalents survived the boundary-probe pass (``boundary_probe == "run"``):
                    stronger candidates, still unproven — a bounded search is not a proof
      "unprobed"    candidate-equivalents that were NEVER boundary-probed (effects, an inexpressible
                    parameter, the wall, or an engine that never reached the gate): the residual may be
                    search budget, and the remedy — probe the edges and the None first — is named
    """
    if candidate_equivalent <= 0:
        if crash_only <= 0:
            return "none"
        return "crash_only_unreached" if crash_only_undetected > 0 else "crash_only"
    if history_dependent >= candidate_equivalent:
        return "history"
    if not takes_arguments:
        return "single_call"
    return "probed" if boundary_probe == "run" else "unprobed"


def residual_done_why(basis: str) -> str:
    """The rendered sentence for each `residual_done_basis` code (#71, pure — pinned).

    ONE owner per code, as `line_gap_why` is: converge's DONE block and audit's closing row say the
    same thing about the same residual, so neither can drift back to asserting a frontier the search
    did not establish. Newline-separated; the caller indents each line. An unrecognised code renders
    NAMED rather than blank — a blank beside a `flag` reads as "no caveat".
    """
    return {
        "none": "The suite pins every behaviour this function makes.",
        "crash_only": (
            "What remains differs from your function only by a CRASH: an input\n"
            "distinguishes each (the mutant raises where your function returns), so\n"
            "none is an equivalence candidate and nothing is offered to `flag` — no\n"
            "value assertion can pin a raise. They are detected, not equivalent."
        ),
        "crash_only_unreached": (
            "What remains differs from your function only by a CRASH: an input\n"
            "distinguishes each (the mutant raises where your function returns), so\n"
            "none is an equivalence candidate and nothing is offered to `flag`. NO\n"
            "current test reaches some of them: the crash is the search's, not your\n"
            "suite's. A test that calls with each crash input detects them."
        ),
        "history": (
            "What remains is a STALE-return mutant: it answers each call with the previous\n"
            "call's result, so no single input tells it from your function and only a\n"
            "second call whose result differs kills it. Supply two inputs with different\n"
            "results (--input twice): they are called in ONE test. Not offered to `flag`:\n"
            "your function is not known to return one value."
        ),
        "single_call": (
            "What remains returns what your function returns: it takes no arguments,\n"
            "so its one call is every input there is, and no input can tell these\n"
            "apart. Unless the function reads state that varies between calls, they\n"
            "are equivalent: `flag` one you can prove."
        ),
        "probed": (
            "What remains was not distinguished by any input Detective TRIED — and it\n"
            "probed this signature's boundaries (both sides of every comparison edge,\n"
            "the None of every Optional). Still a bounded search, not a proof:\n"
            "equivalence is undecidable in general, so the engine will not claim it."
        ),
        "unprobed": (
            "What remains was not distinguished by any input Detective TRIED. That is\n"
            "a fact about a bounded search, not a frontier — it may be SEARCH BUDGET.\n"
            "Before accepting `modulo N`, probe each survivor with boundary inputs\n"
            "(both sides of every comparison edge, the None of every Optional) via\n"
            "--input. Flag only what you can prove."
        ),
    }.get(basis, f"unrecognised residual basis: {basis}")


def _flaggable_ids(rep, basis: str, param_names: tuple[str, ...] | None) -> list[str]:
    """The survivors a `flag` may be OFFERED for (#71): candidate-equivalents only — a crash-only
    mutant has a distinguishing input, so calling it equivalent contradicts the evidence — and, when
    the residual was never boundary-probed, only those with no printed boundary input either: the
    report prints `↳ supply an input where X == C` for them, an input nobody has tried, and offering
    `flag` beside an untried kill is the recommendation #71 exists to retract."""
    if basis not in ("probed", "unprobed", "single_call") or rep is None:
        return []
    ids: list[str] = []
    for v in getattr(rep, "equivalent", ()) or ():
        if getattr(v, "crash_only", False) or getattr(v, "diverged", False):
            continue
        if getattr(v, "identical", False):
            continue  # D#142 item 2: equivalent by identity, nothing to prove
        if getattr(v, "history", "") in ("second_call_pair", "needs_second_call"):
            continue  # D#140 item 1: its remedy is a second call, never a proof of equivalence
        if basis == "unprobed" and getattr(v, "category", "") == "BOUNDARY":
            hint = _boundary_hint(getattr(v, "diff_summary", ""), param_names)
            if hint and not _is_internal_hint(hint):
                continue
        ids.append(v.mutant_id)
    return ids


def _takes_arguments(rep) -> bool:
    """Whether a page may treat the function as taking an argument: False only where classification
    established that it takes none (D#140); an older or stub report keeps the previous reading."""
    return getattr(rep, "takes_arguments", None) is not False


def _crash_only_undetected(rep) -> int:
    """How many crash-only survivors NO current test reaches (D#140): `crash_only_status`'s split, the
    one every renderer must make before saying "detected by crash"."""
    from .equivalence import crash_only_status

    eq = list(getattr(rep, "equivalent", ()) or ()) if rep is not None else []
    return crash_only_status([v for v in eq if getattr(v, "crash_only", False)])[1]


_DETECTED_BY_CAP = 5


def _verdict_flag_pairs(rep) -> tuple[tuple[str, str], ...]:
    """``(mutant id, clause)`` for each mutant whose ``equivalent`` flag is contradicted (D#110), read off
    the report's verdicts — the shape the terse rows and the audit record carry."""
    from .equivalence import verdict_distinction

    return tuple(
        (v.mutant_id, verdict_distinction(v)[1]) for v in (rep.contradicted_flags if rep is not None else ())
    )


def _verdict_detected_by(rep) -> tuple[tuple[str, str], ...]:
    """``(mutant id, test)`` for each crash-only mutant a current test detects by crash (D#110, D#113):
    "" when the matrix named no test. The terse pages name them; the written report names all."""
    eq = list(getattr(rep, "equivalent", ()) or ()) if rep is not None else []
    return tuple(
        (v.mutant_id, getattr(v, "detecting_test", ""))
        for v in eq
        if getattr(v, "crash_only", False) and getattr(v, "suite_detected", False)
    )


def _flag_contradiction_rows(pairs) -> list[str]:
    """The terse rows for ``equivalent`` flags an execution contradicts (D#110): the flag is kept on
    record and ignored, and the mutant counts in the class its observation gives it."""
    return [
        _row("⚠ flag contradicted", f"{mutant_id} — {clause}; kept on record, ignored")
        for mutant_id, clause in pairs
    ]


def _detected_by_rows(pairs) -> list[str]:
    """The terse rows that name the test detecting each crash-only mutant (D#110, D#113), capped; the
    cap is disclosed, never silent."""
    rows = [
        _row("· detected by", f"{mutant_id} ← {test or 'a current test (the matrix names none)'}")
        for mutant_id, test in pairs[:_DETECTED_BY_CAP]
    ]
    if len(pairs) > _DETECTED_BY_CAP:
        rows.append(
            _row(
                "",
                f"(+{len(pairs) - _DETECTED_BY_CAP} more — all named in converge's report)",
            )
        )
    return rows


def _crash_only_rows(detected: int, undetected: int) -> list[str]:
    """The terse rows for crash-only survivors, split by whether a current test reaches each (D#140).

    "Detected by crash" is a claim about the SUITE. Measured on `tag(n) -> str | None`, whose only test
    asserts ``tag(3)``: the four rewrites of the never-executed ``return None`` read "detected by crash"
    with no crash kill in the profile, because the crash was the witness search's own observation. One
    renderer for audit and converge, as the full report already split them."""
    # Labelled by the founder's term (B-classes): an observed difference whose value is open is never
    # named "equivalent" — the row read `crash-only-equiv`.
    rows = []
    if detected:
        rows.append(_row("· crash class", f"{detected} — detected by crash; no value pins them"))
    if undetected:
        rows.append(
            _row(
                "· crash class",
                f"{undetected} — an input crashes them, but no current test runs it, so the suite does "
                "not detect them",
            )
        )
    return rows


def _history_count(rep) -> int:
    """How many candidate-equivalents are history-dependent (D#140 item 1), read off the verdicts as
    `_residual_counts` is, so a duck-typed report carries none."""
    eq = list(getattr(rep, "equivalent", ()) or ()) if rep is not None else []
    return sum(
        1
        for v in eq
        if not getattr(v, "crash_only", False)
        and getattr(v, "history", "") in ("second_call_pair", "needs_second_call")
    )


def _residual_counts(rep) -> tuple[int, int]:
    """``(candidate_equivalent, crash_only)`` read off the verdicts, not the report's properties — a
    duck-typed report (an older engine, a test stub) carries only ``equivalent``."""
    eq = list(getattr(rep, "equivalent", ()) or ()) if rep is not None else []
    crash = sum(1 for v in eq if getattr(v, "crash_only", False))
    # A mutant identical to the original is equivalent BY IDENTITY (D#142 item 2): not a residual.
    identical = sum(1 for v in eq if getattr(v, "identical", False) and not getattr(v, "crash_only", False))
    return len(eq) - crash - identical, crash


def marked_cut(text: str, limit: int) -> str:
    """``text`` whole, or its first ``limit`` characters with the cut MARKED (#125, pure — pinned).

    An unmarked prefix made a cut value and a whole value of the same length print alike, and two
    values sharing their first characters print as one (COMMUNICATING_DETERMINISM §3): the WRITE TEST
    ask that reported #125 showed no distinction at all to pin. The mark names how many characters
    were dropped, so an abbreviation can never be read as the value. For prose the reader does not
    type only — a value a printed instruction asks the reader to type is never cut. A limit below 1
    is no limit: the value prints whole.
    """
    if limit < 1 or len(text) <= limit:
        return text
    return f"{text[:limit]}…(+{len(text) - limit} chars)"


def _derived_input(
    r,
    proof,
    rep,
    target: str,
    verb: str = "",
    report: str = "",
    attempted_inputs: tuple[str, ...] = (),
    plan: InputPlan | None = None,
) -> list[str]:
    """The CLI's `DO THIS:` block — `derive_inputs`' data rendered as terminal syntax.

    A thin renderer on purpose. The DERIVATION is shared with the MCP (`derive_inputs`); the
    COMMAND is not, because a human runs `--input "(...)"` and a tool caller passes
    `inputs=["(...)"]`. Sharing the rendered string put terminal syntax into an MCP response.

    Batched: `--input` is repeatable and each call kills what it reaches, so N requirements
    close in ONE command. The COUNT is a sentence, not argv — that was the earlier design and it
    cost the line without buying anything: an unfilled template repeated N times is the same
    string N times (and the reader edits each anyway), and an identical witness repeated N times
    kills exactly what one kills. Ten of either rendered ~600 characters of command, which is not
    a thing anyone pastes. DISTINCT witnesses still all appear; only duplicates collapse, and what
    they cover is stated. The remainder is always named — a bound that is not disclosed reads as
    "this is all of them".

    ``plan``, when given, is the decision record's own plan (converge's), CONSUMED here rather than
    derived a second time from the same facts; without it the plan is derived as it always was.
    """
    cmd = verb or f"detective decompose '{target}' --apply"
    sig = proof.signature or ""
    tmpl = _input_template(proof.param_names)
    plan = plan if plan is not None else _derive_input_plan(proof, rep, attempted_inputs)
    kind = plan.kind
    items = list(plan.items)
    where = report or "the full report"

    if kind == "witness":
        # DISTINCT calls. `--input` is a set in effect — passing the same tuple five times kills
        # exactly what passing it once kills — so the repetition bought nothing and cost the one
        # thing this line is for: at 10 shared witnesses it rendered a ~600-character command,
        # which is not a thing anyone pastes. The mutant count is what the repetition was
        # actually carrying, so it is stated as a count instead of spelled out in argv.
        distinct = items
        flags = " ".join(_shell_input_flag(a) for a in distinct)
        out = [f"DO THIS:  {cmd} {flags}"]
        out.append("")
        out.append(_row("· Why these", f"Detective RAN each: the {len(distinct)} call(s) above each"))
        out.append(_row("", "make a mutant differ from your real function."))
        if plan.obligation_total != plan.item_total:
            out.append(
                _row(
                    "",
                    f"({plan.item_total} distinct call(s) cover "
                    f"{plan.obligation_total} mutant obligation(s))",
                )
            )
        # The reason is data the engine already holds — show ONE observed pair inside the
        # same two budgeted lines, so a dead-end reads as a diagnosis, not a loop.
        # A representative VALUE pair. Witnesses whose outcome needs hand-pinning are routed to the
        # `hand_pin` kind below, so the pair shown here is always one an `--input` actually closes —
        # the old code fished the FIRST killable witness, which could be an exception pair, and then
        # printed "pin by hand" under a `--input` headline that contradicted it.
        pair = (
            next(
                (
                    v.witness
                    for v in rep.killable
                    if v.witness
                    and _witness_input(v.witness) is not None
                    and not _outcome_needs_hand_pin(v.witness.original, v.witness.mutant)
                ),
                None,
            )
            if rep is not None
            else None
        )
        if pair is not None:
            # Prose the reader does not type, so it may be cut — but never unmarked (#125).
            seen = f"{marked_cut(pair.original, 20)} vs {marked_cut(pair.mutant, 20)}"
            out.append(_row("", f"SUGGESTED — not written: unsound ({seen} observed)."))
        else:
            out.append(_row("", "SUGGESTED — not written for you, because the engine"))
            out.append(_row("", "could not verify the tests sound."))
        if plan.item_total > len(items):
            out.append(_row("", f"({plan.item_total - len(items)} more distinct calls in {where})"))
        return out

    if kind == "hand_pin":
        # #44 action invariant, the crash-only sibling of the witness branch: an `--input` can NOT
        # close these — the two outcomes differ only by exception type/message (or share a repr), so
        # no `==` on a return value separates them. Re-running `--input` recalls the same pin and the
        # number never moves. The next action that TERMINATES is to hand-write the assertion, so the
        # headline is that — never a `--input` command that loops.
        out = ["WRITE TEST:  hand-write a test pinning the exact outcome below (no --input closes these)"]
        out.append("")
        out.append(_row("· Why", f"Detective RAN each: the {len(items)} call(s) differ from your"))
        out.append(_row("", "function only by exception type/message (or identical"))
        out.append(_row("", "reprs) — no == on a return value separates them, so an"))
        out.append(_row("", "--input cannot close them and re-running it loops."))
        out.append(_row("· Pin by hand", f"1. {items[0]}"))
        for i, d in enumerate(items[1:], start=2):
            out.append(_row("", f"{i}. {d}"))
        out.append(_row("", "e.g. assert the exception via pytest.raises(<Type>)."))
        if plan.item_total > len(items):
            out.append(_row("", f"({plan.item_total - len(items)} more distinct calls in {where})"))
        out.append("")
        out.append(f"THEN RUN:  {cmd}")
        return out

    if kind == "repeated":
        in_suite = all("a current test already calls it" in d for d in items)
        out = [
            "WRITE TEST:  pin the observed distinction below; your suite already calls this input"
            if in_suite
            else "WRITE TEST:  pin the observed distinction below; the supplied --input did not close it"
        ]
        out.append("")
        if in_suite:
            out.append(_row("· Why", "A current test already calls the function at this input, so"))
            out.append(_row("", "supplying it again changes nothing. A test that pins the"))
            out.append(_row("", "observed outcome below closes it."))
        else:
            out.append(_row("· Why", "Detective accepted and ran this exact input, then returned"))
            out.append(_row("", "the same residual. Repeating the command is a proven loop."))
        out.append(_row("· Observed", f"1. {items[0]}"))
        for i, d in enumerate(items[1:], start=2):
            out.append(_row("", f"{i}. {d}"))
        if plan.item_total > len(items):
            out.append(_row("", f"({plan.item_total - len(items)} more distinct calls in {where})"))
        out.append("")
        out.append(f"THEN RUN:  {cmd}")
        return out

    if kind == "test":
        out = ["WRITE TEST:  call the target with the object/call below"]
        out.append("")
        out.append(_row("· Why", "Detective RAN each — a mutant differs on it — but none"))
        out.append(_row("", "can be typed as --input: they are objects only a test builds."))
        out.append(
            _row(
                "· Coverage",
                f"{plan.item_total} distinct object/call(s) cover "
                f"{plan.obligation_total} mutant obligation(s)",
            )
        )
        out.append(_row("· Object/call(s)", f"1. {items[0]}"))
        for i, d in enumerate(items[1:], start=2):
            out.append(_row("", f"{i}. {d}"))
        if plan.item_total > len(items):
            out.append(_row("", f"({plan.item_total - len(items)} more distinct calls in {where})"))
        out.append("")
        out.append(f"THEN RUN:  {cmd}")
        return out

    if kind == "fixture":
        return [
            "WRITE TEST:  build the required domain objects in a fixture and call the target",
            "",
            _row(_SIGNATURE_ROW, sig),
            _row("· Why", "The target has inputs outside the literal input grammar."),
            *(_row("· Uncovered" if i == 0 else "", gap) for i, gap in enumerate(items)),
            _row("· Alternative", f"Inspect a primitive decision seam: detective extract '{target}'"),
            "",
            f"THEN RUN:  {cmd}",
        ]

    if kind == "lines":
        # ONE slot, not N identical ones. Every copy is the same unfilled template, so repeating
        # it says nothing the Task line does not, and at seven uncovered lines it produced a
        # command that was 90% the same string. How many to author is a sentence; it is not argv.
        out = ["AUTHOR INPUTS:  write the calls that reach the uncovered lines below"]
        out.append("")
        out.append(_row(_SIGNATURE_ROW, sig))
        if tmpl:
            out.append(_row("· Template", f"{tmpl}  (replace every <...> slot before running)"))
        out.append("")
        out.append(_row("· Task", f"Author {len(items)} call(s) — one per line below — each as"))
        out.append(_row("", "its own --input. Detective derives every test from them."))
        # The Why is DERIVED, not asserted. It was a string literal claiming every killable mutant
        # was dead — true where classification finished, false on an unloadable module where it
        # never ran, and the renderer held `⚠ unclassified N` two rows above without consulting it.
        _why = line_gap_why(
            line_gap_rationale(
                len(getattr(rep, "unclassified", ()) or ()),
                len(getattr(rep, "killable", ()) or ()),
            )
        ).split("\n")
        out.append(_row("· Why", _why[0]))
        out.extend(_row("", extra) for extra in _why[1:])
        out.append(_row("· Uncovered", f"1. {items[0]}"))
        for i, gap in enumerate(items[1:], start=2):
            out.append(_row("", f"{i}. {gap}"))
        if plan.item_total > len(items):
            out.append(_row("", f"(+{plan.item_total - len(items)} more in {where})"))
        out.append("")
        out.append(f"THEN RUN:  {cmd}")
        return out

    if kind == "boundary":
        # One slot — see the `lines` branch above; the count is in the Task line.
        out = ["AUTHOR INPUTS:  write the boundary calls described below"]
        out.append("")
        out.append(_row(_SIGNATURE_ROW, sig))
        if tmpl:
            out.append(_row("· Template", f"{tmpl}  (replace every <...> slot before running)"))
        out.append("")
        out.append(_row("· Task", f"Author {len(items)} call(s), one per requirement, each as"))
        out.append(_row("", "its own --input. Detective derives every test from them."))
        out.append(_row("· Requirements", f"1. {items[0]}"))
        for i, rel in enumerate(items[1:], start=2):
            out.append(_row("", f"{i}. {rel}"))
        if plan.item_total > len(items):
            out.append(_row("", f"(+{plan.item_total - len(items)} more in {where})"))
        out.append(_row("", "Derived from your code: two orderings differ exactly"))
        out.append(_row("", "at the equality edge."))
        out.append("")
        out.append(f"THEN RUN:  {cmd}")
        return out

    if kind == "internal":
        out = ["AUTHOR INPUTS:  write a call that drives the internal condition below"]
        out.append("")
        out.append(_row(_SIGNATURE_ROW, sig))
        if tmpl:
            out.append(_row("· Template", f"{tmpl}  (replace every <...> slot before running)"))
        out.append("")
        out.append(_row("· Status", "The surviving distinction sits behind an INTERNAL"))
        out.append(_row("", "condition — a derived local, not a parameter — so no"))
        out.append(_row("", "direct input constraint is derivable. That is a finding,"))
        out.append(_row("", "not a gap in your report:"))
        out.append(_row("· Condition(s)", f"1. {items[0]}"))
        for i, cond in enumerate(items[1:], start=2):
            out.append(_row("", f"{i}. {cond}"))
        if plan.item_total > len(items):
            out.append(_row("", f"(+{plan.item_total - len(items)} more in {where})"))
        out.append(_row("· Task", "Author one real call whose execution drives the"))
        out.append(_row("", "condition(s) above, and pass it as --input."))
        out.append("")
        out.append(f"THEN RUN:  {cmd}")
        return out

    return [
        "AUTHOR INPUTS:  write one real call for the target below",
        "",
        _row(_SIGNATURE_ROW, sig),
        _row("· Template", f"{tmpl}  (replace every <...> slot before running)" if tmpl else "(none)"),
        "",
        _row("· Task", "Author one real call and pass it as --input."),
        _row("· Requirement", "It must run. Detective derives every test from it."),
        _row("", "Values are yours to choose — it will not invent one whose"),
        _row("", "meaning is not in the code. A class from the module goes"),
        _row("", "in as its constructor. Repeatable for another branch."),
        "",
        f"THEN RUN:  {cmd}",
    ]


def _aim_at(rep) -> str:
    """Name the LINE a blocking mutant sits on, so "add a test" is aimed.

    Without it the instruction is identical every round and the reader is guessing which
    branch to reach — the number moves, so they are converging, but by luck. The engine
    already holds the answer: a killable verdict carries the mutation, and `_concise_diff`
    reduces it to the changed line. Telling someone to write a test without saying what it
    must reach is the difference between an instruction and a chore.
    """
    target = next(iter(rep.killable), None) if rep is not None else None
    if target is None:
        return ""
    changed = _concise_diff(target.diff_summary).strip().splitlines()
    return changed[0].strip() if changed else ""


def _format_decompose(
    r,
    applied_mode: bool,
    target: str | None = None,
    root: str = ".",
    universe: UniverseOptions | None = None,
) -> str:
    """The decompose report: what happened, and the ONE next action, in a fixed shape.

    Two rules hold this together.

    ONE ACTION, AND IT MUST RUN. Every terminal state ends in exactly one `DO THIS:` /
    `DONE:` / `STOP.` line, and the command on it is one the tool will accept. That is not a
    style preference — `--input` parses an allowlist (literals + `ast.*`), so for a function
    taking a domain object NO string satisfies `--input "(<account>, ...)"`, and printing it
    hands the reader a command that always errors. `inputs_expressible` (equivalence.py) is
    the engine's answer to "can a human type this?", computed from the input that actually
    exercised the function, and it decides which action is printed. The reader should never
    have to know that; they should be able to paste the line.

    SAY WHAT HAPPENED, NOT WHAT WAS COMPUTED. The counts name the three populations by their
    CONSEQUENCE (blocks / does not block), because a single fused total is what made this
    report unreadable: it counted 22 blockers where 5 blocked and asked for an input for all
    of them.
    """
    # `r.function` is the BARE name ("settle"), unlike SuiteAudit.function which is the full
    # key. Every command this renderer printed used it, so every one was unrunnable:
    # `detective decompose 'settle' --apply` -> "target must be 'file.py::function'". It went
    # unnoticed for the whole build because it was only ever tested by someone typing the full
    # target from memory — the reader this report exists for cannot do that.
    tgt = target or r.function
    # Every command below is the verb under THIS run's universe (#115), never a bare string.
    universe = universe if universe is not None else UniverseOptions()
    lines: list[str] = []
    # A CUT decompose (issue #31) never got a completed proof, so it can neither apply nor
    # honestly say "no seam". Name the cut, the integration signal if the target flooded, and
    # the action — this is the original wrap_trace regression's user-visible landing.
    if r.budget_exhausted:
        phase = getattr(r, "cut_phase", "") or "the proof converge"
        out = [
            _RULE,
            f"{r.function} — decompose",
            "",
            _row("⚠ CUT", f"the aggregate deadline ran out during {phase} — nothing proven, nothing applied"),
        ]
        contained = getattr(r, "stdout_bytes", 0)
        if contained:
            out.append(
                _row(
                    "· contained",
                    f"{contained:,} bytes the target printed to stdout — "
                    "an integration/tracing function that cannot be isolated in-process",
                )
            )
        out += [
            "",
            "DO THIS:  re-run with a larger wall, e.g. --deadline 900 (or 0 to disable). If",
            "       the target floods stdout above, that IS the finding — it is not a pure",
            "       function a suite can pin; decompose safely declined to rewrite it.",
        ]
        return "\n".join(out)
    if not r.applied and not r.proposed and not r.unsafe_blocks:
        return f"{r.function} — decompose\n\nDONE:  no separable block. There is no seam here to split."

    proof = r.proof
    rep = proof.survivor_report if proof is not None else None
    lines.append(_RULE)
    lines.append(f"{r.function} — decompose{_headline_counts(proof, rep)}")
    lines.append("")

    for ex in r.applied:
        lines.append(_row("✓ APPLIED", _helper_sig(ex)))
        lines += _helper_preview(ex)
    for dec in r.proposed:
        lines.append(_row("✓ proven" if dec.validated else "✗ can't prove yet", _helper_sig(dec.extraction)))
        lines += _helper_preview(dec.extraction)
    for block in r.unsafe_blocks:
        lines.append(_row("✗ not extractable", block))
    lines.append("")

    # ONE derivation, every ending (§9 invariant 8; EP-G4). The decision below was always documented as
    # "which terminal verdict _format_decompose prints … never re-derived", but three of its six endings
    # were rendered by early returns that re-read the same facts BEFORE it was asked (`r.applied`,
    # `validated and not applied_mode`, `proof is None`): identical conditions, two derivations, and
    # nothing to stop them drifting apart. Now the code is read once and every ending dispatches on it.
    # The trial outcome still comes from the engine (`Decomposition.trial`), never from
    # `functionally_complete`: a mutation-complete suite that retains candidate-equivalent survivors
    # withheld its proof suite, so its trial was `unproven` (blocked), NOT `rejected`
    # (#decompose-banner).
    from .decompose import decompose_terminal

    validated = [d for d in r.proposed if d.validated]
    code = decompose_terminal(
        any_applied=bool(r.applied),
        has_validated=bool(validated),
        applied_mode=applied_mode,
        proof_present=proof is not None,
        proof_complete=proof is not None and proof.functionally_complete,
        any_rejected=any(d.trial == "rejected" for d in r.proposed),
    )
    if code == "applied":
        lines.append("DONE:  your source is rewritten. The suite ran green before AND after, and")
        lines.append("       unspecified behaviour was not baked in.")
        # NAME the helpers. "converge 'quote' on the new helper(s)" is not a command — it is a
        # command with the operand described instead of supplied, and the operand is the only
        # part the reader does not already have. The extraction is right there.
        file_part = tgt.rsplit("::", 1)[0] if "::" in tgt else ""
        for ex in r.applied:
            target = f"{file_part}::{ex.helper_name}" if file_part else ex.helper_name
            lines.append(f"       Next (optional):  {_command_text(_converge_rerun(universe, target))}")
        return "\n".join(lines)

    if code == "ready":
        lines.append(f"DO THIS:  {_command_text(_carried_argv(universe, 'decompose', tgt, '--apply'))}")
        lines.append("          The proof already passed. --apply writes it. Nothing else is needed.")
        return "\n".join(lines)

    if code == "no_suite":
        lines.append(f"DO THIS:  {_command_text(_converge_rerun(universe, tgt))}")
        lines.append("          No suite specifies this function yet, so there is nothing to prove")
        lines.append("          against. Your source was NOT touched.")
        return "\n".join(lines)

    if code == "rejected":
        # A trial ran against a SUFFICIENT (mutation-complete, unblocked) suite and went red:
        # the rewrite genuinely changes behaviour. There is no input to supply and nothing to
        # retry; offering one sends the reader to close a hole that does not exist.
        lines.append("STOP.  This is a verdict, not a gap. The suite is mutation-complete and it")
        lines.append("       proves this extraction changes behaviour. Your source was NOT touched.")
        return "\n".join(lines)
    if code == "blocked":
        # Mutation-complete-modulo-equivalent: the rewrite was never tested, so this is NOT a
        # disproof. Name the real blocker instead of accusing a change the tool never observed.
        lines += _blocked_action(rep, tgt, universe)
        return "\n".join(lines)

    lines += _residual_action(r, proof, rep, tgt, root, universe)
    return "\n".join(lines)


def _first_n(items, n: int) -> str:
    """``a, b, c`` — and ``a, b, c … (+4 more)`` when the list was cut.

    A list that stops at N with no marker reads as the WHOLE list, and the reader then acts
    on a count the report never showed them: the redundant line said "7 test(s)" and named
    four, so three of the deletions being proposed were invisible. Converge already says
    "(N more in the report)" about its survivors; this is that courtesy everywhere else.
    """
    seq = list(items)
    shown = seq[:n]
    extra = len(seq) - len(shown)
    return ", ".join(str(s) for s in shown) + (f" … (+{extra} more)" if extra else "")


# The row each `audit.missing_line_standing` code renders (#139). Only a line no test executes is
# "uncovered". One that a test runs is unproven, and its reason names the remedy its standing has.
_UNPROVEN_ROW = "✗ unproven"
# The standings whose lines are UNKNOWN by observation, not uncovered: a test not consulted, or one whose
# reach was not fully seen. Neither takes an `--input`, and neither is a gap converge writes.
_UNOBSERVED_STANDINGS = ("unconsulted", "reach_unobserved")
_MISSING_LINE_ROWS = (
    ("unexecuted", "✗ uncovered", ""),
    (
        "unconsulted",
        _UNPROVEN_ROW,
        "no consulted test runs it; tests that dispatch by name were not consulted (named below)",
    ),
    (
        "reach_unobserved",
        _UNPROVEN_ROW,
        "no observed test runs it; a test's reach was not fully observed (named below)",
    ),
    ("run_by_failing", _UNPROVEN_ROW, "run only by a failing test"),
    ("run_by_errored", _UNPROVEN_ROW, "run only by a test that errored in setup or teardown"),
    (
        "run_inadmissibly",
        _UNPROVEN_ROW,
        "run only where it cannot count (a cut, uncontained or replayed trace)",
    ),
)


def _line_standings(missing_lines, standings) -> dict[int, str]:
    """Each missing line's standing code. A line the result carries no standing for (a result from
    before #139) is ``unexecuted``, which is what every such line was rendered as before."""
    known = dict(standings or ())
    return {ln: known.get(ln, "unexecuted") for ln in missing_lines}


def _unexecuted_lines(missing_lines, standings) -> list[int]:
    """The missing lines no test executes: the only ones an `--input` (or a reach guard) is for."""
    return [ln for ln, code in _line_standings(missing_lines, standings).items() if code == "unexecuted"]


# The full report's line for each standing (#139): what runs the lines, and the remedy that covers them.
_MISSING_LINE_REPORT = (
    ("unexecuted", "no test covers", ""),
    (
        "unconsulted",
        "no consulted test runs (tests that dispatch by name were not consulted)",
        "consult the tests named below; no --input applies until they are known not to reach it",
    ),
    (
        "reach_unobserved",
        "not run by any observed test; a test's reach was not fully observed",
        "make that reach observable (the tests are named below); no --input applies",
    ),
    (
        "run_by_failing",
        "run only by a failing test",
        "fixing that test or the code covers them; no --input applies",
    ),
    (
        "run_by_errored",
        "run only by a test that errored in setup or teardown",
        "repairing its fixture covers them, and so does a test written from an --input",
    ),
    (
        "run_inadmissibly",
        "run only where they cannot count (a cut, uncontained or replayed trace)",
        "a fresh measurement covers them, and so does a test written from an --input",
    ),
)


def _missing_line_report(result) -> list[str]:
    """The converge report's line gap, one line per standing (#139). The `--input` template is offered
    for every line a test written from an input could cover, which is every line except one only a
    failing test runs: converge writes nothing over that floor."""
    by_line = _line_standings(list(result.missing_lines), result.missing_line_standings)
    known = {code for code, _, _ in _MISSING_LINE_REPORT}
    unknown = tuple((code, f"unproven ({code})", "") for code in sorted(set(by_line.values()) - known))
    lines: list[str] = []
    for code, phrase, remedy in (*_MISSING_LINE_REPORT, *unknown):
        group = [ln for ln, standing in by_line.items() if standing == code]
        if group:
            lines.append(f"  ✗ line gap: {len(group)} executable line(s) {phrase}: {group}")
            if remedy:
                lines.append(f"      {remedy}")
    reachable = [
        ln for ln, standing in by_line.items() if standing not in ("run_by_failing", *_UNOBSERVED_STANDINGS)
    ]
    if reachable:
        lines += _target_lines(result.signature)
        if _tmpl := _input_template(result.param_names):
            lines.append(
                f"      template: {_tmpl}   # replace every <...> slot to execute line(s) {reachable}"
            )
    return lines


def _unobserved_reach_page_rows(report, has_killable: bool) -> list[str]:
    """The page rows for tests whose reach was not fully observed (Wesker#17): each test with its cause, and —
    beside a killable count — that the count was taken without the evidence those tests did not show. A
    test not seen to run a mutant's line is not run against that mutant, so its kill may be missing."""
    pairs = list(getattr(report, "unobserved_reach", ()) or ())
    if not pairs:
        return []
    rows = _unobserved_reach_rows(pairs)
    if has_killable:
        rows.append(
            _row("", "the killable count above is taken without what these tests did not show; a test is not")
        )
        rows.append(_row("", "run against a mutant of a line it is not seen to run, so one may kill some."))
    return rows


def _not_consulted_dynamic_rows(test_ids) -> list[str]:
    """The tests the static route could not decide, named with the reason (#107, #77): they dispatch by a
    name it cannot follow, so they were NOT consulted — which is not "no test reaches this"."""
    ids = list(test_ids or ())
    if not ids:
        return []
    return [
        _row(
            "· not consulted",
            f"{len(ids)} test(s) reach code by a name the static route cannot follow "
            "(getattr / importlib / eval); one may run this function: " + _first_n(ids, 4),
        )
    ]


def _missing_line_rows(missing_lines, standings) -> list[str]:
    """One page row per standing present, the renderer audit's and converge's pages share (#139). A
    code `_MISSING_LINE_ROWS` does not know is still rendered, under its own name, never dropped."""
    by_line = _line_standings(missing_lines, standings)
    known = {code for code, _, _ in _MISSING_LINE_ROWS}
    unknown = tuple((code, _UNPROVEN_ROW, code) for code in sorted(set(by_line.values()) - known))
    rows = []
    for code, label, why in (*_MISSING_LINE_ROWS, *unknown):
        group = [ln for ln, standing in by_line.items() if standing == code]
        if group:
            rows.append(
                _row(label, f"{len(group)} line(s): {_first_n(group, 8)}" + (f" — {why}" if why else ""))
            )
    return rows


def _format_audit_plan(
    function: str,
    static_detail: str,
    tier1,
    est_s: float | None,
    universe: UniverseOptions | None = None,
) -> str:
    """`audit --plan` — the mutation-budget decision WITHOUT paying for it (issue #52): tier 0 static,
    tier 1 fan-in + coverage, a measured tier-2 estimate, no verdict. A schedule, not a finding."""
    est = (
        f"~{est_s:.0f}s to mutate {tier1.mutant_count} mutant(s) (this machine's recent rate)"
        if est_s is not None
        else f"{tier1.mutant_count} mutant(s) — no prior rate yet to estimate from (first run here)"
    )
    est += f" [{plan_policy_label(tier1.two_sign)}]"
    return "\n".join(
        [
            _RULE,
            f"{function} — audit --plan · a schedule, not a finding (no mutation run)",
            "",
            _row("· tier 0 static", static_detail or "no static smell — proves nothing (advisory)"),
            _row(
                "· tier 1 traced",
                f"{tier1.tests_reaching} of {tier1.tests_total} test(s) reach it · "
                f"{tier1.covered_lines}/{tier1.executable_lines} line(s) covered",
            ),
            _row("· tier 2 est", est),
            "",
            _row(
                "· then",
                f"{_command_text(_carried_argv(universe or UniverseOptions(), 'audit', function))}"
                "   # pay tier 2 for the specification verdict",
            ),
        ]
    )


def plan_policy_label(two_sign: bool) -> str:
    """The policy an `audit --plan` mutant estimate was made under, as the words the page prints (pure —
    pinned). The estimate used to count the one-sign universe whatever the run asked for, so a
    `--two-sign` plan priced an audit it would not run. Two-sign counts the static universe; its
    type-conditional OUTPUT mutants need the codomain the run observes, so the number is a lower bound."""
    return (
        "two-sign universe, static count — OUTPUT mutants that depend on observed return types come on top"
        if two_sign
        else "one-sign universe"
    )


def audit_headline_verdict(
    complete: bool,
    candidate_equivalent: int,
    crash_class: int,
    total_mutants: int = 1,
) -> str:
    """Which verdict shape the audit headline may claim (#36; B-classes, pure — pinned).

    CANDIDATE-EQUIVALENT AND THE CRASH CLASS ARE DIFFERENT RESIDUALS and the headline fused them.
    Measured on a target whose survivors were ALL crash-only, in one session:

        converge: ✓ COMPLETE (operator universe · modulo 3 crash-only value gaps)
        audit:    complete, modulo 3 unproven-equivalent
                  · crash-only-equiv   3 survivor(s) — detected by crash; no value pins them

    Zero were unproven-equivalent. Since B-classes the two are separate POPULATIONS (KNOWABILITY §10
    records observed kills, proven equivalences and unresolved candidates separately): the audit's
    ``candidate_equivalent`` holds the unresolved candidates alone and ``crash_class`` its own term, so
    nothing is subtracted here, and the ``inconsistent`` state a sub-count needed (a crash count larger
    than its parent) cannot arise. A proven equivalence (identical to the original) is not a residual:
    it never conditions the headline.

    Codes, not a rendered string, so the wording stays in the renderer and the DECISION is what
    gets pinned:

      "incomplete"                 a gap remains (a killable mutant, an uncovered line, …)
      "none_scored"                no mutant reached a verdict: the empty denominator's one spelling
                                   (`validity.denominator_standing`), never a certificate
      "complete_modulo_both"       complete, modulo unresolved candidates AND the crash class
      "complete_modulo_unproven"   complete, modulo unresolved candidates
      "complete_modulo_crash_only" complete, modulo the crash class (an observed difference, value open)
      "complete"                   complete, conditional on nothing
    """
    from .validity import denominator_standing

    if not complete:
        return "incomplete"
    # AN EMPTY UNIVERSE CERTIFIES NOTHING (W#13). With no mutants, `mutant_complete` is
    # vacuously true and `kill_pct` read 100.0, so a function with no mutable behaviour read
    # `0/0 value-pinned · 100.0% killed · complete` — the strongest headline the tool emits, over a
    # measurement that never happened.
    #
    # Ranked BELOW `incomplete` on purpose: a zero-mutant function can still have an uncovered
    # line, and that is a real gap on a different axis which must keep its own name.
    if denominator_standing(total_mutants) == "none_scored":
        return "none_scored"
    if candidate_equivalent > 0 and crash_class > 0:
        return "complete_modulo_both"
    if candidate_equivalent > 0:
        return "complete_modulo_unproven"
    if crash_class > 0:
        return "complete_modulo_crash_only"
    return "complete"


def _format_audit(
    a, removing: bool = False, decision: Decision | None = None, with_action: bool = True
) -> str:
    """Read-only audit of an existing suite, in the report shape: what is true, then the ONE
    next action, and audit itself never writes.

    Three tiers, not two: a suite that kills every killable mutant and covers every line but
    leaves UNPROVEN candidate-equivalents has no real gaps and is not "incomplete" — calling
    it that sends someone to write tests for behaviour that is already pinned.

    The action names a REAL mutant id. It used to read ``flag <mutant_id>`` — a placeholder,
    with the ids sitting one field away in the classifier — so the one command the report
    offered could not be pasted, and the reader had to go hunting to do what it asked.

    ``decision`` is the record `_run_audit` computed once; its headline code and next-action code
    are consumed, not re-derived. Without one (a direct call) both are derived as they always were.
    """
    # One derivation of every count on this page (B-classes): the report's own class fields, read
    # directly — never re-derived by subtraction, which printed three different "unproven" counts.
    _crash_only = a.crash_class
    _unproven = a.candidate_equivalent
    _shape = decision.state["headline"] if decision is not None else _audit_headline(a)
    if _shape == "complete_modulo_both":
        verdict = (
            f"complete, modulo {_unproven} unproven-equivalent "
            f"and {_crash_only} crash-only value gap{'s' if _crash_only != 1 else ''}"
        )
    elif _shape == "complete_modulo_unproven":
        verdict = f"complete, modulo {_unproven} unproven-equivalent"
    elif _shape == "complete_modulo_crash_only":
        # NOT "unproven-equivalent": an input DOES distinguish these, by crash. Calling them
        # unproven sends the reader hunting for an input that already exists.
        verdict = f"complete, modulo {_crash_only} crash-only value gap{'s' if _crash_only != 1 else ''}"
    elif _shape == "none_scored":
        verdict = "none_scored — no mutant in this function's universe reached a verdict; no certificate"
    elif _shape == "complete":
        verdict = "complete"
    else:
        # Not "✗": the gaps are itemised below, and a suite that pins every killable behaviour
        # but leaves a line uncovered is not a failed run.
        verdict = "incomplete"
    # Name BOTH lenses so the headline reconciles with the classification below (issue #55): the
    # value-pinned count (the completeness the classification partitions) AND the detection rate
    # (`kill_pct`, which counts crash kills too). Blurring them into one "% killed" is the very thing
    # the README says the tool does not do.
    # A RATE OVER AN EMPTY UNIVERSE IS NOT A RATE. `kill_pct` was an explicit `else 100.0` when
    # `total_mutants` was 0, so a function with no mutable behaviour printed "100.0% killed" — a
    # number that reads as the best possible outcome and is a division artifact. It is None now
    # (`validity.denominator_standing` reads ``none_scored``) and the page omits it: the verdict beside
    # it already says nothing was scored.
    _rate = "" if a.kill_pct is None else f"· {a.kill_pct}% killed (value+crash) "
    lines = [
        _RULE,
        f"{a.function} — audit · {a.test_count} test(s) · {a.value_killed}/{a.total_mutants} value-pinned"
        f"{no_verdict_ratio_clause(_original_also_fails_withheld(a.original_also_fails))} "
        f"{_rate}· {verdict}",
        "",
    ]
    lines += _engine_owned_rows(a.engine_ownership)
    # FAN-IN, led with (issue #54): how many tests REACH this function vs how many PIN it. A wide
    # gap (79 reach · 5 pin) is the most decision-useful line the run produces — high fan-in + thin
    # contract is exactly where a rewrite is dangerous and converging pays off most. It also reframes
    # the "redundant" count below: most of those tests are not junk, they traverse this function en
    # route to their own — the number says "write tests here", not "delete tests".
    if a.minimal_test_count and a.test_count > a.minimal_test_count:
        ratio = a.test_count / a.minimal_test_count
        flag = " — high fan-in, thin contract: converge here" if ratio >= 3 else ""
        # The minimal cover is BASIS-RELATIVE (§1.4): computed over THIS run's traced, admissible,
        # own-suite evidence (own_matrix + admissible own_lines), not a suite-wide claim — a different
        # `.wesker/` trace state yields a different B_t, so the count is minimal *for what was traced*.
        lines.append(
            _row(
                "· fan-in",
                f"{a.test_count} reach this function · {a.minimal_test_count} in the basis-relative "
                f"minimal cover ({ratio:.0f}:1){flag}",
            )
        )
    # ℋ ⊎ 𝒢 origin census (§2.3, D5): which half of the Sandwich the suite's evidence is. A suite that
    # is fully pinned but 0 intent-grounded is CHARACTERIZED and un-reviewed — generated tests pin what
    # the code DOES, not what it should. Surfacing that is the whole point of typing the two halves.
    _origin_bits = [
        f"{n} {label}"
        for n, label in (
            (a.intent_tests, "intent-grounded"),
            (a.characterized_tests, "characterized"),
            (a.unattributed_tests, "unattributed"),
        )
        if n
    ]
    if _origin_bits:
        _note = " — characterization only, UNREVIEWED" if a.characterized_tests and not a.intent_tests else ""
        lines.append(_row("· origin (ℋ⊎𝒢)", " · ".join(_origin_bits) + _note))
    if a.failing_tests:
        # First, always: a failing test means the suite disagrees with the code RIGHT NOW.
        # Nothing else in this report matters until that is resolved, and it is never ours
        # to delete — it is either a wrong expectation or a real regression.
        lines.append(_row("⚠ FAILING NOW", f"{len(a.failing_tests)} test(s) fail on current code:"))
        lines.append(_row("", _first_n(a.failing_tests, 4)))
    if _errored := tuple(a.errored_tests):
        # Typed `error` (Wesker#17): setup or teardown failed, so these never reached a verdict of their
        # own. Named, never asked "is the expectation wrong?" — the repair is the fixture.
        lines.append(
            _row("⚠ ERRORED NOW", f"{len(_errored)} test(s) error in setup or teardown, so they testify")
        )
        lines.append(_row("", "about nothing — a broken fixture, not a wrong expectation:"))
        lines.append(_row("", _first_n(_errored, 4)))
    if _untyped := tuple(a.untyped_tests):
        # Typed `untyped` (Wesker#17): the route that ran them could not say what their non-pass was.
        lines.append(
            _row(
                "⚠ UNTYPED",
                f"{len(_untyped)} test(s) could not be typed on this route (no pytest phase) — run through "
                "the CLI / a live session:",
            )
        )
        lines.append(_row("", _first_n(_untyped, 4)))
    if a.killable_gaps:
        lines.append(_row("✗ real gaps", real_gaps_text(len(a.killable_gaps), a.killable_crash_detected)))
    if a.missing_lines:
        # One row per standing (#139), in the renderer converge's page shares.
        lines += _missing_line_rows(list(a.missing_lines), a.missing_line_standings)
    lines += _not_consulted_dynamic_rows(a.not_consulted_dynamic)
    lines += _unobserved_reach_page_rows(a, bool(a.killable_gaps))
    if a.authored_fence:
        # A FENCE is a GAP, not an equivalent (Q8): an authored must-not the suite does not enforce.
        # Shown with the ✗ gaps and above the flagged-equivalent line so the two are never conflated.
        lines.append(
            _row("✗ authored fence", f"{a.authored_fence} must-not(s) you flagged that no test enforces")
        )
    if a.manually_unreachable:
        lines.append(
            _row("· line oracle", f"{a.manually_unreachable} statement(s) flagged unreachable (modulo)")
        )
    for stale in a.contradicted_line_flags:
        lines.append(_row("⚠ flag overridden", f"executed: {stale} — execution outranks the flag"))
    # The three classes, each from its own field (B-classes): "no input distinguishes them" is false of
    # the crash class, and a proven equivalence is not a candidate. History-dependent survivors are the
    # candidates whose remedy is a second call (a subset, named apart).
    _history = len(a.history_dependent_ids)
    if unproven_eq := len(_audit_residual(a)[1]):
        lines.append(_row("· unproven-equiv", f"{unproven_eq} survivor(s) — {_UNPROVEN_EQUIV_BASIS}"))
    if a.proven_equivalent:
        lines.append(_identical_row(a.proven_equivalent))
    if _history:
        lines.append(_history_row(_history, 0))
    if a.crash_class:
        lines += _crash_only_rows(a.crash_class - a.crash_only_undetected, a.crash_only_undetected)
        lines += _detected_by_rows(a.crash_detected_by)
    lines += _flag_contradiction_rows(a.contradicted_mutant_flags)
    if a.unclassified:
        lines.append(_row("⚠ unclassified", f"{a.unclassified} — the search could not run on them"))
        if a.gap_evidence == "fallback":
            # B-classes (0.16): the classification failed, so these were never searched — named, never
            # dressed as killable gaps.
            lines.append(_row("", f"classification failed: {a.classification_error}"))
        lines.extend(_write_refused_rows(a.write_refused_survivors))
        lines.extend(_blocked_cause_rows(a.blocked_causes))
    if a.step_budget_divergent:
        lines.append(
            _row(
                "⚠ divergent",
                f"{a.step_budget_divergent} — loop iterations exceeded step budget",
            )
        )
    if _no_verdict := tuple(a.unresolved_mutants):
        lines.append(_row("⚠ no verdict", _no_verdict_text(_no_verdict)))
        lines += _original_also_fails_rows(tuple(a.original_also_fails))
    lines += _shared_arguments_rows(a.shared_arguments)
    if getattr(a, "count_basis", "exact") == "in_process_estimate":
        # #89: audit reports in-process counts; say what is and is not an estimate in them.
        lines.append(_row("· counts", "≈ in-process estimate; the killset and the proof are stable"))
    lines += _not_entered_rows(tuple(getattr(a, "not_entered", ()) or ()))
    if a.manual_equivalent:
        # A flag is a recorded, DEFEASIBLE judgement (B-classes), never a proof: an execution that
        # distinguishes the mutant later overrides it.
        lines.append(
            _row(
                "✓ flagged equivalent",
                f"{a.manual_equivalent} — your recorded judgement, not a proof; an execution overrides it",
            )
        )
    if a.cover_standing != "full_matrix":
        # Not a count of zero: no redundant set is claimed, and the page says why (#145).
        from .audit import cover_standing_sentence

        lines.append(_row("· redundant", f"not established — {cover_standing_sentence(a.cover_standing)}"))
    elif a.redundant_tests:
        lines.append(_row("· redundant", f"{len(a.redundant_tests)} test(s) pointless for kills AND lines"))
        lines.append(_row("", removal_text(a.redundant_tests[:4], a.redundant_origins)))
        if len(a.redundant_tests) > 4:
            lines.append(_row("", f"(+{len(a.redundant_tests) - 4} more)"))
        if note := hand_written_note(a.redundant_origins):
            lines.append(_row("", note))
    lines.append("")
    if with_action:
        lines += _audit_action(a, removing, decision)
    return "\n".join(lines)


def removal_ending(code: str) -> str:
    """Whose directive closes a `--remove` page (A4, #142, pure — pinned): the ladder's, or the removal's.

    The page printed the audit ladder's directive and then the removal result, whose last line was DONE or
    STOP — so a `--remove` over an open gap ended `DONE:  removed 1 test(s)` while 4 killable mutants stood.
    A page's last directive is a claim about the next command (COMMUNICATING_DETERMINISM §3).

      "ladder"    the code outranks redundancy on the ladder (a measurement that could not run, a failing
                  test, a sample request, a real gap): its directive stays the page's LAST, and the
                  removal result is reported without a DONE
      "removal"   ``removing_now``: nothing outranks the removal, so its result closes the page
    """
    return "removal" if code == "removing_now" else "ladder"


def audit_next_action(
    block: str,
    has_failing_tests: bool,
    killable_gaps: int,
    missing_lines: int,
    redundant_tests: int,
    removing: bool,
    candidate_equivalent: int,
    has_equivalent_ids: bool,
    unclassified: int,
    diverged: int = 0,
    errored: int = 0,
    write_refused: int = 0,
    redundant_kept: int = 0,
    unconsulted_only: bool = False,
    reach_unobserved_only: bool = False,
    untyped: int = 0,
    equivalents: str = "legacy",
) -> str:
    """Audit's ONE next action, as a named code (pure — pinned). The order IS the judgement.

    Extracted 2026-09-09 so the ledger can record WHICH instruction audit gave. The previous
    session's handoff said this should not be done — "its ladder has no single named code, and
    inventing one recreates the drift R3 removed" — and that was my own note rather than a ruling,
    and it was overcautious. R3's drift was two readers of ONE report answering differently; this
    is one decision with one renderer, and its first branch DELEGATES to `measurement_block_route`
    rather than restating it, which is the same consumption R3 installed. What the extraction buys
    is the difference between "you ran audit three times with nothing changing" and "you ran
    `fix_load` three times" — and only the second names what to stop doing.

      "fix_load"          the module would not import: nothing ran, so every count is blindness
      "repair_measurement" the measurement ran but cannot be trusted (a typed cut reason)
      "fix_failing_test"  the suite contradicts the code, so every number below was measured
                          against a suite that does not pass. The one branch with no single
                          command, legitimately: whether the TEST or the CODE is wrong is a call
                          only a human has standing to make.
      "provide_sample"    the search ran and no input reached the function — a sample, not a migrate
      "consult_named_tests" (#107, #77) every open line is open only because tests that dispatch by a
                          computed name were never consulted, and no killable mutant is left. converge
                          writes a test from an input for a line no consulted test runs; it writes
                          nothing over a line a named test may already run, so `DO THIS: converge` would
                          be a command that changes nothing. The block names the tests, and the re-audit
                          follows the person's move. ``unconsulted_only`` is `unconsulted_gap_standing`
                          reading ``unconsulted_only``; with a killable mutant or a line of another
                          standing still open converge is right, and the tests are named beside it
      "observe_reach"     (Wesker#17) every open line is open only because a consulted test's reach was not
                          fully observed (a thread that outlived it, one alive before it, a child process),
                          and no killable mutant is left. What such a test did not show is unknown, never
                          uncovered, and no --input applies: the block names each test with its cause and
                          the remedy that is true for it. ``reach_unobserved_only`` is
                          `unconsulted_gap_standing` reading ``reach_unobserved_only``
      "close_the_gap"     real killable mutants or uncovered lines — converge writes them
      "prune_by_hand"     every redundant test is one `--remove` keeps by its own pre-edit decision: a row
                          of a live parametrized test, an id no definition answers to, an ambiguous id,
                          a shape it cannot remove intact. The directive is the hand-back naming each
                          with its reason, not `--remove`, which would remove nothing (#142), including
                          while `--remove` runs, whose result then closes with this directive still
                          last (A4). ``redundant_kept`` counts the redundant tests whose recorded
                          `removal_disposition` is anything but ``remove``
      "removing_now"      `--remove` is EXECUTING: recommending it mid-run would be a stale
                          self-instruction computed for the pre-action state
      "remove_redundant"  tests that kill no mutant and cover no line another does not
      "repair_errored_test" a test that reaches this function errors in setup or teardown, so it
                          never ran to a verdict (Wesker#17): its fixture is the repair, and every
                          ending below would claim more than the suite established
      "type_the_route"    (Wesker#17) a test reaching this function could not be TYPED on the route that ran
                          it (the legacy direct-call route has no pytest phase), so it is neither passing nor
                          failing, and every ending below would claim more than the suite established. The
                          remedy is a route that types it: the CLI, a live pytest session. Ranked with
                          ``repair_errored_test``, its sibling, and ahead of it: the errored test's fixture is
                          a repair the person can make here, and this one is not
      "pin_write_refused" survivors the search could not run because the function writes files
                          (#105): no search or --input classifies them, so a hand-written test
                          that writes under tmp_path is the next action, and no ending below has it
      "flag_equivalents"  every killable behaviour pinned; what remains is undecidable, and `flag`
                          is the one claim a human makes against the engine — never offered while
                          a real gap is open, which is why it ranks below all of them. Only over
                          UNRESOLVED candidates (B-classes): never over the crash class
      "done_crash_class"  (B-classes) no candidate remains, and the crash class does: mutants an
                          execution distinguishes by a crash, whose value question stays open. It
                          names the observed difference, owes no fix (``--check-strict`` passes it,
                          named) and offers nothing to flag. ``equivalents`` is ``crash_class``
      "done_identical"    (#142) the residual is only mutants identical to the original: PROVEN
                          equivalent by identity, nothing to prove and nothing to flag. ``equivalents``
                          is `equivalents_route`'s ``identical_only``
      "supply_second_call" (#140) the residual is only stale-return survivors: no single input tells one from
                          the function, a second call whose result differs kills it, and `flag` is never
                          offered. ``equivalents`` is ``history_only``; the person supplies two inputs
      "done_unclassified" no gaps, but survivors the search could not run on. Not gaps, not
                          equivalents — a named unknown rather than a clean DONE
      "done_complete"     complete and minimal

    ORDER, and each rank has a reason rather than a preference: a measurement that could not RUN, or
    cannot be trusted, outranks everything (Finding E); a failing suite outranks the numbers it
    invalidates; real gaps outrank bloat; and the human's equivalence judgement comes last.

    ``provide_sample`` ranks BELOW the failing suite (#124). It is not a measurement that could not
    run: the module loaded and the suite ran, and only the SEARCH's synthesized inputs all raised. A
    routed test failing on current code is a fact about the suite that no sample can change — the code
    or the test must — so a function that raises on every input, whose intent tests therefore fail,
    was handed "provide a real sample" while its failing tests went unnamed.

    ``repair_errored_test`` displaces exactly the endings an errored test makes false, and no other.
    Each ending below it is a claim that the next action is a human's or that there is none: "DONE …
    Nothing to do", "DONE: no gaps found", a `flag` offer against candidates the errored test, once it
    runs, may kill, a divergence hand-back. All of them were printed over a fixture that never ran,
    which the page named and the closing block contradicted. It ranks BELOW everything that stays true
    with the errored test present: a measurement that could not run or be trusted, a failing test (it
    invalidates every number; an errored one only withholds its own evidence), a sample request, real
    gaps (no test kills them now, and the tests converge writes are never wrong), and redundancy (a
    redundant test stays redundant when another test starts to run, because a cover only grows).

    ``pin_write_refused`` ranks right below it, for the same reason: every ending below it claims the
    next action is a human's flag or none at all, and a survivor the search could not run because the
    function writes files has one, a test that writes under tmp_path. Nothing Detective runs on an
    invented input can supply it (#105).
    """
    if block in ("fix_load", "repair_measurement"):
        return block
    if has_failing_tests:
        return "fix_failing_test"
    if block == "provide_sample":
        return block
    if unconsulted_only and killable_gaps == 0:
        return "consult_named_tests"
    if reach_unobserved_only and killable_gaps == 0:
        return "observe_reach"
    if killable_gaps > 0 or missing_lines > 0:
        return "close_the_gap"
    if redundant_tests > 0:
        if redundant_kept >= redundant_tests:
            return "prune_by_hand"
        return "removing_now" if removing else "remove_redundant"
    if untyped > 0:
        return "type_the_route"
    if errored > 0:
        return "repair_errored_test"
    if write_refused > 0:
        return "pin_write_refused"
    if candidate_equivalent > 0 and has_equivalent_ids:
        if equivalents == "identical_only":
            return "done_identical"
        if equivalents == "history_only":
            return "supply_second_call"
        return "flag_equivalents"
    # No candidate remains (B-classes): the crash class closes on its own terminal — never `flag`, an
    # equivalence claim about mutants an execution distinguishes — and proven equivalences on theirs.
    if equivalents == "crash_class":
        return "done_crash_class"
    if equivalents == "identical_only":
        return "done_identical"
    if diverged > 0:
        return "done_divergent"
    if unclassified > 0:
        return "done_unclassified"
    return "done_complete"


def equivalents_route(
    flaggable: int, candidate_equivalent: int, crash_class: int, proven_equivalent: int, history: int
) -> str:
    """What an audit's settled residual is made of, for the ladder (#140, #142; B-classes, pure — pinned).

    `audit_next_action` received ``bool(candidate_equivalent_ids)``, which counted identical mutants,
    stale-return survivors and the crash class too, so a residual made only of them still returned
    ``flag_equivalents`` — for the crash class an equivalence claim about mutants an execution DOES
    distinguish (entry 18). Since B-classes the three KNOWABILITY §10 classes arrive as separate counts
    (``candidate_equivalent`` the unresolved candidates, of which ``history`` are stale returns;
    ``crash_class``; ``proven_equivalent``), and the route names the class that decides the ending:

      "none"           nothing remains in any class
      "flag"           at least one candidate is genuinely flaggable (`_flaggable_ids`): the human's claim
      "history_only"   every candidate is a stale return: a second call kills it, never a `flag`
      "unflaggable"    candidates remain and none is flaggable (an unprobed survivor beside a printed
                       boundary input, a stale mixed with one): the basis block says what remains
      "crash_class"    no candidate; the crash class remains — an observed difference, value open, no
                       fix owed and nothing to flag (`done_crash_class`)
      "identical_only" no candidate and no crash class; only proven equivalences: nothing to prove,
                       nothing to flag
    """
    if candidate_equivalent > 0:
        if flaggable > 0:
            return "flag"
        if history >= candidate_equivalent:
            return "history_only"
        return "unflaggable"
    if crash_class > 0:
        return "crash_class"
    if proven_equivalent > 0:
        return "identical_only"
    return "none"


def audit_step(code: str, two_sign: bool) -> tuple[str, str]:
    """The kind of move audit's printed block states, and the remedy it names (pure — pinned).

    The same split as `converge_step`, for audit's ladder: the page states the move by its header and
    the record must name it as data, decided once from the code the page routes on —
    `audit_next_action`'s.

      ("stop", "fix_load")                  the module would not import; repair, then re-audit
      ("supply", "")                        provide_sample — a real sample, then converge
      ("decide", "fix_failing_test")        a failing test: whether the TEST or the CODE is wrong is a
                                            call only a person may make
      ("write_test", "pin_write_refused")  survivors a file-writing function kept the search from (#105):
                                            the person writes the test, then re-audit
      ("stop", "repair_errored_test")       an errored test: its fixture is repaired, then re-audit —
                                            under ``two_sign`` too, never ``run``: a setup with a
                                            broken fixture is not clean (Wesker#17)
      ("hand_back", "consult_named_tests")  every open line is open only because tests that dispatch by a
                                            computed name were not consulted (#107, #77): the person calls
                                            the target by name in them, or accepts the named unknown, then
                                            re-audits. converge changes nothing here, so no step is ``run``
      ("supply", "history_second_call")     the residual is only stale-return survivors (#140): the person
                                            supplies two inputs whose results differ; `flag` is not offered
      ("hand_back", "untyped_route")        a test could not be typed on its route (Wesker#17): run
                                            it through the CLI or a live session, then re-audit
      ("hand_back", "observe_reach")        every open line is open only because a consulted test's reach was
                                            not fully observed (Wesker#17): the person makes the reach
                                            observable per cause, then re-audits. No --input applies
      ("hand_back", "prune_by_hand")        every redundant test is a parametrized row `--remove` keeps:
                                            the person prunes them, then re-audits (under ``two_sign`` the
                                            step is ``run``, as for remove_redundant)
      ("run", "")                           close_the_gap (converge) and remove_redundant (--remove);
                                            under ``two_sign`` also flag_equivalents, done_unclassified
                                            and done_complete (see below)
      ("done", "")                          removing_now — and, without ``two_sign``, flag_equivalents,
                                            done_unclassified and done_complete: nothing to run
      ("unknown", "")                       a code this decision does not know: named, never a move by
                                            fall-through

    ``two_sign`` (D1b §11): audit is the line's SETUP and never an endpoint, so under ``--two-sign`` every
    clean outcome — close_the_gap, remove_redundant, flag_equivalents, done_unclassified, done_complete —
    names the next command, which is converge (`_audit_commands`): step ``run``. ``removing_now`` stays
    ``done``: it needs ``--remove``, which the line never sends. Without ``two_sign`` nothing changes.
    """
    if code in ("fix_load", "repair_measurement"):
        return "stop", code
    if code == "provide_sample":
        return "supply", ""
    if code == "fix_failing_test":
        return "decide", "fix_failing_test"
    if code == "repair_errored_test":
        return "stop", "repair_errored_test"
    if code == "type_the_route":
        return "hand_back", "untyped_route"
    if code == "pin_write_refused":
        return "write_test", "pin_write_refused"
    if code in ("close_the_gap", "remove_redundant"):
        return "run", ""
    if code in ("consult_named_tests", "observe_reach"):
        return "hand_back", code
    if code == "prune_by_hand":
        return ("run", "") if two_sign else ("hand_back", "prune_by_hand")
    if code == "done_divergent":
        return "hand_back", "divergent"
    if code == "supply_second_call":
        return "supply", "history_second_call"
    if code in (
        "flag_equivalents",
        "done_unclassified",
        "done_complete",
        "done_identical",
        "done_crash_class",
    ):
        return ("run", "") if two_sign else ("done", "")
    if code == "removing_now":
        return "done", ""
    return "unknown", ""


def _audit_measurement_block(a) -> str:
    """Whether the measurement could RUN over the target at all, as `measurement_block_route`'s code.

    A measurement that could not run (the module would not import, or no input reached the
    function) blocks every count below it — so this names the real escape, through the SAME routing
    converge renders, never the generic "converge writes the missing tests" that once sent an
    unloadable module to a converge that also could not run (Finding E).
    """
    load_failed = a.load_failed
    # The reasons the failing floor itself caused do not outrank the floor (`reasons_beyond_floor`): a mutant
    # whose only failing test fails on the unmutated code is the floor's doing. Everything else still does.
    cut_kind = measurement_cut_kind(list(reasons_beyond_floor(list(a.cut_reasons), bool(a.failing_tests))))
    # A cut whose every reason is "no consulted test calls this function" is a REACH gap, not a
    # measurement to repair (#77): with a gap to write, the ladder below names converge, which writes
    # the test that calls it. With nothing left to write (every line flagged unreachable) the ladder
    # would close on DONE over a withheld certificate, so it stays a measurement block and its
    # sentence names the repair.
    has_gap = bool(getattr(a, "killable_gaps", ()) or getattr(a, "missing_lines", ()))
    if not load_failed and (cut_kind == "repair" or (cut_kind == "reach_gap" and not has_gap)):
        return "repair_measurement"
    expressible = getattr(a, "inputs_expressible", None)
    needs_sample = expressible is None and not load_failed and bool(getattr(a, "note", ""))
    return measurement_block_route(load_failed, expressible, needs_sample)


def _audit_code(a, removing: bool = False) -> str:
    """`audit_next_action`'s code for one audit report — the one reading the page and the record share."""
    return audit_next_action(
        _audit_measurement_block(a),
        bool(a.failing_tests),
        len(a.killable_gaps),
        len(a.missing_lines),
        len(a.redundant_tests),
        removing,
        int(a.candidate_equivalent or 0),
        bool(a.candidate_equivalent_ids),
        int(a.unclassified or 0),
        diverged=int(a.step_budget_divergent),
        # A direct read (§9.7): a renamed field must raise, never read as "no errored test" and close DONE.
        errored=len(a.errored_tests),
        untyped=len(a.untyped_tests),
        equivalents=equivalents_route(
            len(_audit_residual(a)[1]),
            int(a.candidate_equivalent),
            int(a.crash_class),
            int(a.proven_equivalent),
            len(a.history_dependent_ids),
        ),
        write_refused=a.write_refused,
        redundant_kept=len(_redundant_kept(a)),
        unconsulted_only=_unconsulted_gap(a) == "unconsulted_only",
        reach_unobserved_only=_unconsulted_gap(a) == "reach_unobserved_only",
    )


def _unconsulted_gap(a) -> str:
    """`unconsulted_gap_standing`'s code for one audit report: whether the lines still open are open only
    because tests that dispatch by name were not consulted (#107, #77). The page, the ladder and the
    record all read this one value."""
    from .audit import unconsulted_gap_standing

    return unconsulted_gap_standing(
        len(a.killable_gaps),
        list(_line_standings(a.missing_lines, a.missing_line_standings).values()),
        list(a.not_consulted_dynamic),
        [test for test, _ in getattr(a, "unobserved_reach", ()) or ()],
    )


def _redundant_kept(a) -> tuple[tuple[str, str], ...]:
    """The redundant tests `--remove` would NOT delete, each with `removal_disposition`'s code (#142).

    Read from the dispositions the audit recorded against the suite as it stands
    (`SuiteAudit.redundant_dispositions`), the same resolution `--remove` makes before it edits. A report
    that recorded none (a redundant set with no dispositions) names none here, and the ladder then
    directs `--remove` as it always did: an unrecorded disposition is not a kept test.
    """
    recorded = tuple(a.redundant_dispositions)
    return tuple((test, code) for test, code in recorded if code != "remove")


def _audit_headline(a) -> str:
    """`audit_headline_verdict`'s code for one audit report — the headline shape the page prints, from
    the report's own class fields (B-classes): no count is re-derived here."""
    return audit_headline_verdict(a.complete, a.candidate_equivalent, a.crash_class, a.total_mutants)


def _audit_residual(a) -> tuple[str, tuple[str, ...]]:
    """``(basis, ids)`` audit's closing equivalents row prints from (#71): `residual_done_basis`'s code
    over the classes — the SAME basis and sentence converge's DONE block renders — and the unresolved
    candidates a `flag` may be offered for (the history-dependent ones excluded). Read from the report's
    class fields (B-classes): the candidates never hold a crash-class or an identical mutant, so nothing
    is filtered out here, and `flag` is never offered for the crash class."""
    history_ids = set(a.history_dependent_ids)
    candidates = tuple(a.candidate_equivalent_ids)
    return (
        residual_done_basis(
            len(candidates),
            int(a.crash_class),
            str(a.boundary_probe or ""),
            a.crash_only_undetected,
            a.takes_arguments is not False,
            len(history_ids),
        ),
        tuple(i for i in candidates if i not in history_ids),
    )


def _audit_commands(
    code: str, fn: str, two_sign: bool
) -> tuple[tuple[str, ...] | None, tuple[str, ...] | None]:
    """``(argv, then)`` — the Detective commands audit's block names, as tokens after `detective`,
    assembled from the target the page prints them with. `fix_failing_test` and `repair_errored_test`
    print a pytest command, not a Detective one, so their only Detective command is the re-audit after
    the person's repair.

    Under ``two_sign`` (D1b §11) a clean setup's next command is converge: every outcome `audit_step`
    gives step ``run`` there names it — ``remove_redundant`` too, whose redundancy stays a fact in the
    record and whose command is never ``--remove``. Audit's universe is the policy choice alone (it takes
    no other universe-defining option), carried through the one derivation every page uses (#115)."""
    universe = UniverseOptions(two_sign=two_sign)
    if code == "close_the_gap" or (
        two_sign
        and code
        in (
            "remove_redundant",
            "prune_by_hand",
            "flag_equivalents",
            "done_unclassified",
            "done_complete",
            "done_identical",
            "done_crash_class",
        )
    ):
        return _converge_rerun(universe, fn), None
    if code == "prune_by_hand":
        return None, _carried_argv(universe, "audit", fn)
    if code == "remove_redundant":
        return _carried_argv(universe, "audit", fn, "--remove"), None
    if code in (
        "fix_load",
        "fix_failing_test",
        "repair_errored_test",
        "pin_write_refused",
        "consult_named_tests",
        "observe_reach",
        "type_the_route",
    ):
        return None, _carried_argv(universe, "audit", fn)
    if code in ("provide_sample", "supply_second_call"):
        return None, _converge_rerun(universe, fn)
    return None, None


def _audit_decision(a, removing: bool = False, two_sign: bool = False) -> Decision:
    """Audit's decision record, computed ONCE from the report where `_run_audit` holds it — the code the
    page routes on, the move it prints, its commands, a sample request's note, the equivalents
    residual, and the headline code — and consumed by the page and by ``--json`` alike. ``two_sign`` is
    whether the audit ran under ``--two-sign``, where a clean setup names converge (D1b §11); the record
    keeps it for the page, which reads it back."""
    code = _audit_code(a, removing)
    kind, remedy = audit_step(code, two_sign)
    argv, then = _audit_commands(code, a.function, two_sign)
    plan = InputPlan("sample", (), 0, 0) if code == "provide_sample" else None
    note = str(getattr(a, "note", "") or "") if plan is not None else ""
    residual = (
        _audit_residual(a) if code in ("flag_equivalents", "done_identical", "supply_second_call") else None
    )
    if code == "done_crash_class":
        # The crash class's ids, under the key that says what they are (`residual_ids_key`): never
        # `flaggable_ids` (entry 42, B-classes) — an execution distinguishes each, so no `flag` applies.
        residual = (_audit_residual(a)[0], tuple(a.crash_only_ids))
    state: dict = {"headline": _audit_headline(a), "engine_ownership": a.engine_ownership}
    if code == "consult_named_tests" or _unconsulted_gap(a) != "none":
        # The tests the open lines wait on, by id: the record names what the block names (#107, #77).
        state["not_consulted_dynamic"] = list(a.not_consulted_dynamic)
        # ... and the tests whose reach was not observed, each with its cause (Wesker#17).
        state["unobserved_reach"] = [list(pair) for pair in getattr(a, "unobserved_reach", ()) or ()]
    route = (
        # audit always measures isolated: a decorator reason left on it is past the repair
        repair_measurement_route(tuple(a.cut_reasons), isolated=True) if code == "repair_measurement" else ""
    )
    return Decision(
        "audit", code, route, kind, remedy, argv, then, plan, note, residual, (), state, two_sign=two_sign
    )


def _audit_repair_action(a, kind: str, then: tuple[str, ...] | None) -> list[str] | None:
    """The blocks for the codes whose next move is a repair before anything else is measured, ahead
    of the two-sign line: an untrusted measurement, an errored fixture (Wesker#17), and survivors a
    file write kept the search from (#105). ``None`` for every other code."""
    if kind == "repair_measurement":
        return [
            _INCOMPLETE_PREFIX + "; ".join(cut_reason_sentence(r) for r in a.cut_reasons),
            "",
            _row(_RESOLVE_ROW, "the reported measurement causes before acting on suite gaps or redundancy."),
        ]
    if kind == "repair_errored_test":
        return _errored_test_action(tuple(a.errored_tests), then)
    if kind == "pin_write_refused":
        return _write_refused_action(a.write_refused_survivors, then)
    return None


def _audit_action(a, removing: bool = False, decision: Decision | None = None) -> list[str]:
    """Audit's ONE next action, in the report's row style. Priority order — the order IS the
    judgement.

    Issue #10: ``removing`` means ``--remove`` is EXECUTING right now — recommending
    ``audit --remove`` mid-``audit --remove`` is a stale self-instruction computed for the
    pre-action state. The measurement stays; the recommendation yields to the removal
    result the caller prints next.

    A measurement that could not RUN over the target outranks everything (Finding E): a load
    failure makes every count below unreliable — and it is routed through the SAME
    `measurement_block_route` converge uses, so the two commands cannot diverge on the same report.
    Then a failing test: the suite contradicts the code, so every other number here was measured
    against a suite that does not pass, and acting on them first is acting on sand. Then a sample
    request, when no synthesized input reached the function — below the failing test, because no
    sample can make a failing test pass (#124). Then real gaps (converge writes them), then bloat,
    then the equivalents — last, because `flag` is the one claim a human makes against the engine
    and it must never be suggested while a real gap is open.

    ``decision`` is the record `_run_audit` computed once; its code is consumed here. Without one (a
    direct call) the code is derived by the same reading. Either way nothing is recorded: the handler
    records the outcome, once per invocation, and a renderer never observes.

    Under ``--two-sign`` a clean setup names converge (D1b §11): where the record's step is ``run``, the
    block is that command under ``DO THIS:`` with one ``· Why`` row, in place of the closing block the
    code would otherwise print. Audit is the line's setup, never an endpoint.
    """
    decision = decision if decision is not None else _audit_decision(a, removing)
    kind = decision.code
    if (repair := _audit_repair_action(a, kind, decision.then)) is not None:
        return repair
    if decision is not None and decision.two_sign and decision.kind == "run":
        return _two_sign_setup_action(len(a.errored_tests), decision.argv)
    if kind == "fix_load":
        reason = getattr(a, "note", "") or _MODULE_NOT_IMPORTED
        return [
            f"STOP:  {reason}",
            "",
            _row(_WHY_FIRST_ROW, "the module would not import, so nothing ran — a 0-kill here is"),
            _row("", _BLINDNESS_NOT_RESULT),
            _row("", "`regime --migrate` cannot fix a missing import."),
            *_load_fix_rows(reason, _command_text(decision.then)),
        ]
    if kind == "provide_sample":
        note = getattr(a, "note", "") or "no synthesized input reached the function"
        return [
            f"AUTHOR INPUT:  {note}",
            "",
            _row("· Why not migrate", "the module loaded and the search RAN in-process — the suite is"),
            _row("", "empty only because no input reached the function, which"),
            _row("", "`regime --migrate` cannot change. A real sample can."),
            _row(_THEN_ROW, _command_text(decision.then)),
        ]
    if kind == "fix_failing_test":
        return _failing_test_action(tuple(a.failing_tests), decision.then)
    if kind == "close_the_gap":
        gaps = len(a.killable_gaps)
        by_line = _line_standings(a.missing_lines, a.missing_line_standings)
        lines = sum(1 for standing in by_line.values() if standing not in _UNOBSERVED_STANDINGS)
        waiting = len(by_line) - lines
        why = ", ".join(
            p
            for p in (
                f"{gaps} killable mutant(s)" if gaps else "",
                f"{lines} uncovered line(s)" if lines else "",
            )
            if p
        )
        return [
            f"DO THIS:  {_command_text(decision.argv)}",
            "",
            _row("· Why", f"{why} — real gaps, not equivalents."),
            _row(
                "· Writes",
                audit_writes_text(
                    environment_route(
                        environment_gate_kind(list(a.environment_gated), False, False),
                        bool(lines),
                        # converge's own fact, not the killable count (#101): an unclassified survivor
                        # keeps converge on `close_the_gap`, so it does not hand back to a fixture.
                        open_residual(
                            a.mutant_complete,
                            bool(a.step_budget_divergent),
                            bool(a.killable_gaps or a.unclassified or a.authored_fence),
                        ),
                    )
                ),
            ),
            # Lines open only because named tests were not consulted are not converge's to close: they stay
            # open beside what it writes, named (#107, #77).
            *(
                [
                    _row(
                        "· Not converge's",
                        f"{waiting} line(s) are unknown, not uncovered, until these are settled:",
                    ),
                    *(
                        [_row("", "not consulted: " + _first_n(a.not_consulted_dynamic, 4))]
                        if a.not_consulted_dynamic
                        else []
                    ),
                    *_unobserved_reach_rows(getattr(a, "unobserved_reach", ()), label=""),
                ]
                if waiting
                else []
            ),
            # A reach gap rides here, not as a measurement repair (#77): the test converge writes is
            # the repair its sentence names.
            *[_row("· Also", cut_reason_sentence(r)) for r in a.cut_reasons],
        ]
    return _audit_closing_action(a, kind, decision.two_sign)


def _failing_test_action(failing_tests: tuple[str, ...], then: tuple[str, ...] | None) -> list[str]:
    """The block for a test that is this function's business and fails on current code — ONE renderer
    for audit's FAILING NOW and converge's floor gate (#114), because it is one fact with one remedy.

    The one block with no single Detective command, and legitimately so: the next move is a decision
    only a person has standing to make (is the CODE wrong, or the TEST?), and either answer is a
    different edit. The mechanical parts are still commands: the pytest run that shows the failure, and
    the Detective command after the person's call. The test goes to pytest as a NODE ID. This block
    used to print ``pytest -k <node id>``, and ``-k`` matches keywords, not ids: measured, it selected
    nothing ("1 deselected / 0 selected", exit 5) — a command that could not run the test it was about.
    """
    import shlex

    rows = [
        f"DO THIS:  pytest {shlex.quote(failing_tests[0])}",
        "",
        _row("· Then decide", "is the TEST's expectation wrong, or is the CODE broken?"),
        _row("", "Detective will not touch it — that call is yours alone."),
    ]
    if then:
        rows.append(_row("· After fixing", _command_text(then)))
    return rows


def _errored_test_action(errored_tests: tuple[str, ...], then: tuple[str, ...] | None) -> list[str]:
    """The block for a test that reaches this function and errors in setup or teardown (Wesker#17).

    Never `_failing_test_action`: whether the TEST's expectation or the CODE is wrong is a question
    for a test that ran to a verdict, and this one never did. Its fixture is the repair. The pytest
    command (a node id, like the failing block's) shows the setup error; the re-audit follows it,
    because until the test runs, this audit measured the suite without its evidence."""
    rows = [
        f"DO THIS:  pytest {shlex.quote(errored_tests[0])}",
        "",
        _row("· Then repair", "its setup or teardown: the fixture is broken, not the expectation,"),
        _row("", "and until it runs, this audit measured the suite without it."),
    ]
    if then:
        rows.append(_row("· After fixing", _command_text(then)))
    return rows


def _refusal_phrase(survivors: tuple[tuple[str, str, str, str, str], ...] | list) -> str:
    """What the function does, read off refused survivors' recorded causes (#105, D#141): "writes files",
    "calls subprocess.Popen", or both. A process effect is never called a write: the remedies differ."""
    causes = {cause.strip() for survivor in survivors for cause in survivor[4].split(",") if cause.strip()}
    effects = sorted(causes - {"write"})
    parts = ["writes files"] if "write" in causes or not effects else []
    if effects:
        parts.append(f"calls {', '.join(effects)}")
    return " and ".join(parts)


def _refusal_why_rows() -> list[str]:
    """The ``· Why`` rows every refused-survivor block shares (#105, D#141)."""
    return [
        _row("· Why", "Detective never lets a call on an input it invented or replayed write a file"),
        _row("", "or change its own process, so neither its search nor an --input can classify them."),
    ]


def _write_refused_action(
    survivors: tuple[tuple[str, str, str, str, str], ...], then: tuple[str, ...] | None
) -> list[str]:
    """The block for survivors the search could not run because the function writes files or makes a
    process effect, and nothing in the suite detects them (#105, D#141): each named with its change,
    which is what the test that pins it needs.

    Never AUTHOR INPUT: an ``--input`` is run speculatively like any invented input, and its effect is
    refused the same way, so asking for one is a loop. The repair is a test the person writes that fails
    under the change: with paths under tmp_path for a write, with the call stubbed for a process effect.
    It runs in the suite under its own write authority. A survivor the suite detects by crash is never
    handed back here: that advice looped (#105's reopen), and the rows above name it with the test that
    detects it."""
    open_ = [survivor for survivor in survivors if survivor[2] == "open"]
    phrase = _refusal_phrase(open_)
    rows = [
        f"WRITE TEST:  pin the {len(open_)} survivor(s) nothing in the suite detects: the function {phrase}",
        "",
        *_refusal_why_rows(),
        *_survivor_rows("· Pin", [(survivor[0], survivor[1]) for survivor in open_]),
    ]
    if "writes files" in phrase:
        rows.append(
            _row("· Write", "a test that calls it with paths under tmp_path and fails under each change.")
        )
    if "calls " in phrase:
        rows.append(_row("· Write", "a test that stubs the call (monkeypatch) and fails under each change."))
    if then:
        rows.append(_row("· Then", _command_text(then)))
    return rows


def _write_refused_detected_action(survivors: tuple[tuple[str, str, str, str, str], ...]) -> list[str]:
    """Converge's block when the only residual is refused survivors the suite detects, every one, by
    crash (#105, D#141): a hand-back with no command.

    INCOMPLETE, never DONE: none of them is classified, so the FINAL line below reads Incomplete, and a
    DONE block above it is the contradiction `_converge_blocked` records. No `flag`: a survivor a value
    assertion might pin was never judged equivalent. The rows above name each, with its test."""
    return [
        f"INCOMPLETE:  {len(survivors)} survivor(s) the suite detects only by crash: "
        f"the function {_refusal_phrase(survivors)}.",
        "",
        _row("· Detected", "a test fails under each change, by crash (named above); whether a value"),
        _row("", "assertion could also pin one was not searched."),
        *_refusal_why_rows(),
        _row("· By hand", "a test that asserts what the function did (what it wrote, or a stubbed call's"),
        _row("", "arguments) pins any whose change a value shows; one that always raises is"),
        _row("", "already detected as fully as it can be."),
        _row("", "Nothing to `flag`, and no Detective command closes them."),
    ]


def _two_sign_setup_action(errored: int, argv: tuple[str, ...] | None) -> list[str]:
    """The two-sign line's block where audit's setup names converge (D1b §11): one ``· Why`` row.

    With an errored test present the Why never says "the setup is clean" (Wesker#17): a fixture that
    errors is a setup that is not, and the page names it one row above. The gap converge closes is
    real either way, so the command stands and an ``· Also`` row names the repair beside it."""
    if errored:
        return [
            f"DO THIS:  {_command_text(argv)}",
            "",
            _row(
                "· Why",
                "the suite loads and no intent test fails; converge writes and pins this function's suite",
            ),
            _row(
                "· Also", f"{errored} test(s) error in setup or teardown (above) and testify about nothing:"
            ),
            _row("", "repair their fixtures, then re-audit."),
        ]
    return [
        f"DO THIS:  {_command_text(argv)}",
        "",
        _row(
            "· Why",
            "the setup is clean: the suite loads and no intent test fails; "
            "converge writes and pins this function's suite",
        ),
    ]


def _prune_by_hand_block(a, universe: UniverseOptions) -> list[str]:
    """The hand-back for redundant tests `--remove` would keep, each kind under its own reason (#142).

    One sentence per `removal_disposition` code, from `removal_outcome_why`, the owner `--remove`'s own
    page reads, so this page and that one cannot say different things about the same test.
    """
    from .suite_edit import removal_outcome_why

    by_code: dict[str, list[str]] = {}
    for test, code in _redundant_kept(a):
        by_code.setdefault(code, []).append(test)
    lines = [
        "PRUNE BY HAND:  --remove would remove none of the redundant test(s)",
        "",
        _row("· Why", f"{len(a.redundant_tests)} test(s) kill no mutant AND cover no line another does not,"),
        _row("", "but --remove keeps every one of them, for the reason beside it:"),
    ]
    for code in sorted(by_code):
        lines.append(_row("· " + code.replace("_", " "), removal_outcome_why(code)))
        lines.append(_row("", _first_n(sorted(by_code[code]), 4)))
    lines.append(
        _row(_THEN_ROW, f"{_command_text(_carried_argv(universe, 'audit', a.function))}   # re-audit")
    )
    return lines


def _unconsulted_beside_rows(result) -> list[str]:
    """Beside a gap converge CAN write, the lines that stay open because named tests were not consulted
    (#107, #77) or a consulted test's reach was not observed (Wesker#17): named, so the ask above is not
    read as covering them."""
    by_line = _line_standings(result.missing_lines, result.missing_line_standings)
    waiting = [ln for ln, standing in by_line.items() if standing in _UNOBSERVED_STANDINGS]
    named = result.not_consulted_dynamic
    pairs = getattr(result, "unobserved_reach", ()) or ()
    if not waiting or not (named or pairs):
        return []
    return [
        "",
        _row(
            "· Not converge's", f"line(s) {_first_n(waiting, 8)} are unknown, not uncovered, until settled:"
        ),
        *([_row("", "not consulted: " + _first_n(named, 4))] if named else []),
        *_unobserved_reach_rows(pairs, label=""),
    ]


def _untyped_route_action(untyped_tests: tuple[str, ...], reaudit: str) -> list[str]:
    """The hand-back for tests the route could not type (Wesker#17): named, with why and the way out."""
    return [
        f"HAND BACK:  {len(untyped_tests)} test(s) could not be typed on this route.",
        "",
        _row("· Untyped", _first_n(untyped_tests, 4)),
        _row(
            "", "this route has no pytest phase to tell a skip, an expected failure and a setup error from a"
        ),
        _row("", "wrong expectation, so none is read as passing and none is accused of failing."),
        _row(
            "· Run through", "the CLI (`detective audit`) or a live pytest session, which types every test."
        ),
        _row(_THEN_ROW, reaudit),
    ]


def _unobserved_reach_rows(pairs, label: str = "· Reach unobserved") -> list[str]:
    """The rows naming each test whose reach the tracer could not fully observe, with its cause and the
    remedy that is true for that cause (Wesker#17, `audit.reach_remedies`). What such a test did not show
    is UNKNOWN: never "uncovered", never an `--input` ask."""
    from .audit import reach_remedies

    rows: list[str] = []
    for test, reach in list(pairs or ()):
        for cause, remedy in reach_remedies(reach):
            rows.append(_row(label if not rows else "", f"{test} — {cause}"))
            rows.append(_row("", f"  remedy: {remedy}"))
    return rows


def _consult_named_tests_action(
    missing_lines: list[int], test_ids, reaudit: str, unobserved_reach=()
) -> list[str]:
    """The hand-back for lines open only because tests were not consulted (#107, #77): the tests that
    dispatch by a computed name, and the two moves a person has. No command of Detective's changes what
    is known here: converge writes a test from an input for a line no consulted test runs, and a named
    test may already run it. The re-audit follows the person's move. Lines that are also open because a
    consulted test's reach was not observed (Wesker#17) are named beside, each with its cause."""
    ids = list(test_ids)
    return [
        f"HAND BACK:  {len(missing_lines)} line(s) wait on {len(ids)} named test(s) that were not consulted.",
        "",
        _row("· Not consulted", _first_n(ids, 4)),
        _row("", "each reaches code by a name the static route cannot follow (getattr / importlib / eval),"),
        _row("", "so none of them is known to miss the line(s), and none is known to run them."),
        _row("· Either", "call the target BY NAME in the test, so the route consults it;"),
        _row("", "or accept the named unknown: the line(s) stay unproven, never uncovered."),
        _row("· Not converge", "it writes a test from an input for a line no consulted test runs, and a"),
        _row("", "named test may already run this one, so converge would change nothing."),
        *_unobserved_reach_rows(unobserved_reach),
        _row(_THEN_ROW, reaudit),
    ]


def _observe_reach_action(missing_lines: list[int], unobserved_reach, reaudit: str) -> list[str]:
    """The hand-back for lines open only because a consulted test's reach was not fully observed
    (Wesker#17): each test with its cause and the remedy true for it. The line(s) are unknown, never
    uncovered, so no `--input` is asked for and converge is not directed: it would write a test from an
    input over a line a named test may already run."""
    pairs = list(unobserved_reach or ())
    return [
        f"HAND BACK:  {len(missing_lines)} line(s) may be run by {len(pairs)} test(s) of unobserved reach.",
        "",
        *_unobserved_reach_rows(pairs),
        _row(
            "· Not --input", "the line(s) are unknown, not uncovered: a test already consulted may run them,"
        ),
        _row("", "so an input would write a test over a line the suite may already pin."),
        _row(_THEN_ROW, reaudit),
    ]


def _audit_closing_action(a, kind: str, two_sign: bool = False) -> list[str]:
    """The endings that follow a clean measurement — removal, the equivalents, and done.

    Split from `_audit_action`'s earlier arms because these are the CLOSING half of the priority
    order: everything above them is a gap to fix, everything here is what remains when there is
    none. `flag` is deliberately last: it is the one claim a human makes against the engine, and it
    must never be offered while a real gap is still open.
    """
    universe = UniverseOptions(two_sign=two_sign)
    if kind == "done_identical":
        return [
            "DONE:  every killable behaviour Detective found is pinned and every line covered.",
            "",
            _row(
                "· What remains",
                f"{len(a.identical_ids)} survivor(s) identical to the original — equivalent by identity:",
            ),
            _row("", "nothing to prove, nothing to flag."),
        ]
    if kind == "supply_second_call":
        return [
            f"AUTHOR INPUT:  {len(a.history_dependent_ids)} stale-return survivor(s) need a second call "
            "with a different result",
            "",
            _row("· Why", "a stale mutant answers each call with the previous call's result, so no single"),
            _row("", "input tells it from your function; `flag` is not offered, your function is not known"),
            _row("", "to return one value."),
            _row(
                "· Supply",
                f"{_command_text(_converge_rerun(universe, a.function))} "
                '--input "(<A>,)" --input "(<B>,)"   # two inputs, different results',
            ),
        ]
    if kind == "type_the_route":
        return _untyped_route_action(
            tuple(a.untyped_tests), _command_text(_carried_argv(universe, "audit", a.function))
        )
    if kind == "removing_now":
        return [
            _row("· Removing", f"{len(a.redundant_tests)} candidate(s), safety-checked below —"),
            _row("", "a test pointless here can still be the only pin of a function it runs."),
        ]
    if kind == "consult_named_tests":
        return _consult_named_tests_action(
            list(a.missing_lines),
            a.not_consulted_dynamic,
            _command_text(_carried_argv(universe, "audit", a.function)),
            getattr(a, "unobserved_reach", ()),
        )
    if kind == "observe_reach":
        return _observe_reach_action(
            list(a.missing_lines),
            getattr(a, "unobserved_reach", ()),
            _command_text(_carried_argv(universe, "audit", a.function)),
        )
    if kind == "prune_by_hand":
        return _prune_by_hand_block(a, universe)
    if kind == "remove_redundant":
        return [
            f"DO THIS:  {_command_text(_carried_argv(universe, 'audit', a.function, '--remove'))}",
            "",
            _row("· Why", f"{len(a.redundant_tests)} test(s) kill no mutant AND cover no line"),
            _row("", "OF THIS FUNCTION that another test does not already. --remove"),
            _row("", "re-checks every function each one serves (this file's functions, the"),
            _row("", "target's direct callers and callees, every function the test is observed"),
            _row("", "to execute), keeps any still needed there or not fully checked, and"),
            _row("", "deletes the rest from whichever test file defines them."),
        ]
    if kind == "flag_equivalents":
        # #71: the SAME basis and sentence converge's DONE block renders — the residual is named for
        # what the search established, and `flag` is offered for candidate-equivalents only (never a
        # crash-only mutant, which an input distinguishes).
        basis, ids = _audit_residual(a)
        why = residual_done_why(basis).split("\n")
        more = f"   ({len(ids) - 1} more in the report)" if len(ids) > 1 else ""
        return [
            "DONE:  every killable behaviour Detective found is pinned and every line covered.",
            "",
            _row("· What remains", f"{a.candidate_equivalent} survivor(s) no VALUE assertion pins."),
            *(_row("", line) for line in why),
            *(
                [
                    _row(
                        "· If you can PROVE",
                        f"{_command_text(_carried_argv(universe, 'flag', a.function, ids[0]))} "
                        f'--note "why"{more}',
                    )
                ]
                if ids
                else []
            ),
        ]
    if kind == "done_crash_class":
        # B-classes: the crash class's own terminal (the founder, 2026-11-14), never `flag_equivalents`. It
        # names the observed difference, owes no fix, and leaves the value question open: the same basis
        # and sentence converge's DONE block renders, and no `flag` (an execution distinguishes each).
        basis, _ids = _audit_residual(a)
        crash_ids = tuple(a.crash_only_ids)
        more = f"   ({len(crash_ids) - 3} more in the report)" if len(crash_ids) > 3 else ""
        return [
            "DONE:  every killable behaviour Detective found is pinned and every line covered.",
            "",
            _row(
                "· Crash class",
                f"{a.crash_class} survivor(s) an execution distinguishes by a crash — an observed",
            ),
            _row("", "difference whose value question stays open; nothing to `flag`, no fix owed."),
            *(_row("", line) for line in residual_done_why(basis).split("\n")),
            _row(
                "· Modulo",
                f"{', '.join(crash_ids[:3])}{more} — the certificate is value-complete modulo these.",
            ),
        ]
    if kind == "done_divergent":
        n_div = a.step_budget_divergent
        return [
            f"INCOMPLETE:  {n_div} survivor(s) diverged deterministically (step budget exceeded).",
            "",
            _row("· Divergent", f"{n_div} survivor(s) diverged deterministically (step budget exceeded)."),
            _row("", "The mutant(s) remove loop termination or diverge from original execution."),
            _row("", "Deterministic divergence is NOT an equivalence gap — nothing to `flag`."),
        ]
    if kind == "done_unclassified":
        # B-classes (0.16): when classification itself FAILED, every survivor is unclassified and the page
        # says so, with the failure — "the search could not run" is otherwise a cause it never named.
        failed = (
            [_row("· Classification", f"failed ({a.classification_error}) — no search ran on any survivor.")]
            if a.gap_evidence == "fallback"
            else []
        )
        return [
            "DONE:  no gaps found.",
            "",
            _row("· Unknown", f"{a.unclassified} survivor(s) could not be classified — the"),
            _row("", "search could not run on them. Not gaps, not equivalents."),
            *failed,
        ]
    return ["DONE:  the suite is complete and minimal. Nothing to do."]


_COMMAND_HELP = {
    "diagnose": "the first read for a FUNCTION, once `regime` is clean — what does it actually do, "
    "and what to run next (read-only)",
    "converge": "write a complete, minimal pytest suite for a function (the flagship; writes files)",
    "decompose": "split a tangled function into helpers — applied only when PROVEN behavior-preserving",
    "audit": "assess an EXISTING suite: complete? minimal? which tests to prune",
    # The STYLE layer's entry verb (§14.3) — co-equal with `diagnose`, on the other layer. Not in the
    # `_build_parser` loop below (its arguments differ: a path OR a target, a budget); listed here so
    # its one-liner obeys the same headline rule as the behavior verbs.
    "plan": "the first read for STYLE, after behavior — what a codebase's PINNED regions "
    "could safely become: priced, gated, every exclusion named (advisory; writes nothing to your project)",
}


def _headline(help_text: str) -> str:
    """A command's one-liner, as the first line of its `--help` description.

    Sentence-cased with `s[0].upper() + s[1:]`, NEVER `.capitalize()` — which lower-cases
    everything after the first character and silently ate the emphasis these strings carry on
    purpose: "an EXISTING suite" became "an existing suite", "PROVEN behavior-preserving" became
    "proven". The shouted words are the claim.

    Wrapped here because these pages use RawDescriptionHelpFormatter — argparse wraps `help=` but
    never a `description`, so the same string that fits in the command list ran to 89 columns on
    its own page.
    """
    text = f"{help_text[0].upper()}{help_text[1:]}."
    return "\n".join(textwrap.wrap(text, 78))


# Stated on EVERY command that runs it, because a reader who hits the refusal reads THAT
# command's --help, not the root's. Four commands resolve this stage and one used to mention it,
# which is the same discoverability failure as the tool having no `regime` command at all: the
# capability existed and nothing led you to it. Worth the repetition — an agent that has never
# seen Detective needs to learn the word `regime` from whatever page it happens to land on.
_REGIME_STAGE = (
    "BEFORE this runs, Detective resolves the repo's TESTING REGIME: the name that\n"
    "imports your target, the sys.path your SUITE gets, and whether that name means\n"
    "the file you pointed at. If anything makes a verdict untrustworthy — the target\n"
    "is SHADOWED by another copy of itself, or two conftests share one module name\n"
    "and kill the live pytest session — it REFUSES and prints the exact fix, rather\n"
    "than reporting a number measured against the wrong file.\n"
    "\n"
    "    detective regime            # see it, and why a run refused\n"
    "    detective regime --migrate  # fix the part that is Detective's to fix"
)


# converge is the one command that WRITES, and WHEN it writes is a first-order instruction, not
# a nicety. Converge a function in ISOLATION right after writing it, BEFORE wiring it into a
# property / to_dict / any broadly-called path: a wired target's covering set is every test that
# reaches its callers, so tracing inflates to suite scale and the run can hang (the covering set
# was never meant to scale with the suite — the unit is ONE function's tests). Converged in
# isolation the covering set is just this function's own tests, and the complete suite lands while
# the code is still fresh in hand. Shown on converge's own --help page (epilog).
# The plan's epilog (§14.2 demand 4 — help as pedagogy): the epistemic ROLE of the verb, not its
# mechanics. The reader who lands here has to learn the ordering law from this page alone.
_PLAN_WORKFLOW = (
    "WORKFLOW — style AFTER behavior, strictly:\n"
    "    A style move is admissible only on a region whose converge certificate is\n"
    "    COMPLETE for its CURRENT definition (`pinned`). Everything else — unpinned,\n"
    "    stale, unverified, incomplete, refused — routes to `detective converge` first,\n"
    "    and the plan says so on that row. What the plan funds, it does NOT apply: every\n"
    "    funded row ends in the gate command that proves the move (`decompose --apply`,\n"
    "    or `receipt` … `verify-rewrite`). AMBIGUOUS is yours — one lens, or the two signs\n"
    "    disagree. What the plan did not propose is UNEXAMINED, not approved. Advisory:\n"
    "    it proves nothing and writes nothing but its report."
)

_CONVERGE_WORKFLOW = (
    "WORKFLOW — converge at WRITE TIME, in isolation:\n"
    "    Write the function, converge it, THEN wire it in. Converging a function that\n"
    "    is already wired into a property / to_dict / a broadly-called path traces\n"
    "    every test reaching those callers, so its covering set balloons to suite\n"
    "    scale and the run can hang. In isolation the covering set is just this\n"
    "    function's own tests — the complete, minimal suite lands while the code is\n"
    "    still fresh in hand."
)


def _target_ns(file: str, function: str, root: str) -> dict:
    """The target module's namespace, for `--input`.

    This is what makes the README's promise true — it says `--input` carries "a plan name, a
    lookup key, a valid domain object", and a domain object needs its CLASS in scope to be
    written down. The same namespace the engine already seeds every mutant from; nothing new
    is reachable that the caller's own tests do not already import.

    `__name__` is OVERRIDDEN with the module name derived from the FILE PATH, and that is not
    cosmetic. `_load_original` imports the target under a synthetic name (`_detective_uut_x`)
    when it is not already in `sys.modules`, so the live `__name__` is an implementation
    detail of this loader. A generated test that inherits it reads
    `from _detective_uut_billing import Account`, fails collection, takes the whole proof
    suite red with it — and decompose then reports `REJECTED: the suite PROVES this extraction
    changes behaviour` for an extraction that is perfectly sound. A false verdict, sourced from
    an import line. `_import_line` derives the name a reader would actually type; use that.

    Returns {} on any failure: a target that cannot be loaded still has a literal `--input`
    path, and refusing to parse `(1, 2)` because a module import failed would be worse than
    the gap this closes.
    """
    import os as _os

    from .engine import _load_original

    try:
        full = file if _os.path.isabs(file) else _os.path.join(_os.path.abspath(root), file)
        obj = _load_original(full, function)
        ns = dict(getattr(obj, "__globals__", {}) or {})
        rel = _os.path.relpath(full, _os.path.abspath(root))
        mod = rel.replace(_os.sep, ".").replace("/", ".")
        ns["__name__"] = mod[:-3] if mod.endswith(".py") else mod
        return ns
    # BLE001: an input parser must not be what breaks the run
    except Exception:  # noqa: BLE001
        return {}


def _parse_supplied_inputs(raw: list[str], ns: dict | None = None) -> list[tuple]:
    """Parse ``--input`` strings into positional-argument tuples — the Zone-2 residual a
    human fills THROUGH the tool when deterministic synthesis provably could not exercise
    a degree of freedom. Each string is one call's argument tuple; a bare non-tuple value
    is taken as a single positional argument.

    A LITERAL is the fast path. Beyond that an argument may be a CONSTRUCTOR EXPRESSION
    over an allowlisted module — ``ast.parse('def f(): ...').body[0]``. Without it the
    residual is unfillable for precisely the parameters that most need it: an
    ``ast.FunctionDef`` has no literal form, so a literal-only parser rejects every input
    a human could offer, and the tool ends up printing ``supply --input "(<func_node>,)"``
    for a slot no ``--input`` could ever fill. Measured on Wesker's
    ``_deletable_stmt_ids``: 23 behaviors proven killable, not one of them expressible.

    The grammar, the allowlist and the safety boundary live in
    :func:`equivalence.parse_input_expression` — ONE definition, shared with
    ``samples.load``, so what a human may supply and what the store may recall cannot
    drift apart. Errors become a usage message here; the library raises rather than
    exiting, so it stays usable off the CLI.
    """
    from .equivalence import InputExpressionError, parse_input_expression

    out: list[tuple] = []
    for s in raw:
        try:
            out.append(parse_input_expression(s, ns))
        except InputExpressionError as exc:
            raise Refusal(f"detective: --input {exc}", "usage_error") from None
    return out


def _parse_authored(path: str) -> dict[str, dict[str, tuple[str, ...]]]:
    """Read ``--authored FILE``: the contract's declared fences and equivalences, keyed by qualname (5.1-U2a).

    The file is JSON, ``{qualname: {"authored_fences": [operator, ...], "equivalences": [operator, ...]}}``.
    It is parsed the way ``--input`` is: a file that cannot be read as JSON, or whose shape is not that, is a
    usage refusal and is never read as an empty declaration. A key an entry leaves out declares nothing. A
    declared list must hold non-empty operator strings only. A bare string would be matched one character at
    a time by the membership test that reads it, and an empty operator is the one a μ⁺ survivor carries, so a
    blank would match every such survivor.
    """
    try:
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError) as exc:
        raise Refusal(f"detective: --authored {path}: not readable as JSON ({exc})", "usage_error") from None
    if not isinstance(raw, dict):
        raise Refusal(
            f"detective: --authored {path}: the top level must be an object keyed by qualname", "usage_error"
        )
    declared: dict[str, dict[str, tuple[str, ...]]] = {}
    for qualname, entry in raw.items():
        if not isinstance(entry, dict):
            raise Refusal(f"detective: --authored {path}: {qualname!r} must map to an object", "usage_error")
        declared[qualname] = {}
        for key in ("authored_fences", "equivalences"):
            if key not in entry:
                continue
            operators = entry[key]
            if not isinstance(operators, list) or not all(isinstance(op, str) and op for op in operators):
                raise Refusal(
                    f"detective: --authored {path}: {qualname!r}.{key} must be a list of "
                    "non-empty operator strings",
                    "usage_error",
                )
            declared[qualname][key] = tuple(operators)
    return declared


def _engine_version() -> str:
    """`Wesker X.Y.Z` — the engine actually imported, for `--version`.

    Read off the live module, not the dependency floor in our metadata: the floor is what we
    ASKED for; a report is produced by what is INSTALLED. Those differ routinely — an editable
    checkout, a sibling on PYTHONPATH, a stale venv — and that difference is exactly what a bug
    report needs to state and what this session spent hours failing to see.

    The two failure modes are DIFFERENT and are not collapsed. "Not importable" is close to
    unreachable in practice (this package imports the engine at module scope, so `--version`
    could not have run) but is honest if it ever happens; "no `__version__`" means an engine
    IS installed and simply predates the attribute. A single catch-all here reported
    `Wesker NOT INSTALLED` for an engine sitting right there in site-packages — the wrong
    cause, stated confidently, in a string whose whole job is to be trusted in a bug report.
    """
    try:
        import Wesker
    # BLE001: a version string must never be the thing that crashes
    except Exception:  # noqa: BLE001
        return "Wesker NOT IMPORTABLE"
    version = getattr(Wesker, "__version__", None)
    return f"Wesker {version}" if version else "Wesker version UNKNOWN"


def _resolved_engines() -> str:
    """WHERE Detective and Wesker were imported from — the two-knob fact, for `--version`.

    A version number alone cannot distinguish two engine states. Measured 2026-09-08: a git
    worktree at an older commit and the live working tree BOTH report `detective 0.13.0
    (Wesker 0.13.0)`, because the version string is a property of the release and not of the
    bytes that are running. An A/B over those two states is silently vacuous if the only check
    is `--version`, and the proof that it is not vacuous is exactly these two paths.

    `_engine_version`'s own docstring already names the situations — "an editable checkout, a
    sibling on PYTHONPATH, a stale venv" — and answers them for the VERSION. This answers the
    other half, which is the half those three situations actually differ on (S2).

    Never raises: this string exists to be trusted in a bug report, and a `--version` that dies
    is worse than one that says it could not look.
    """
    out = []
    for name in ("Detective", "Wesker"):
        try:
            module = __import__(name)
            out.append(f"  {name:<10} {getattr(module, '__file__', 'no __file__')}")
        # BLE001: a version string must never be the thing that crashes
        except Exception:  # noqa: BLE001
            out.append(f"  {name:<10} NOT IMPORTABLE")
    return "\n".join(out)


# The path-based / advisory verbs: each carries `path` or no target (never `target::function`), runs a
# STATIC pass (no mutant, no live pytest session), and is dispatched in `_run` ABOVE `_split_target`. One
# named set so `_run_live`'s session bypass and `_run`'s pre-split dispatch cannot silently drift as verbs
# are added (the dispatch-ordering fragility of the flat `_run` ladder — patched by naming the contract).
_STATIC_COMMANDS = ("purge", "regime", "parsimony", "censor", "plan", "survey", "extract", "doctor")

# The exit-code contract, one place: DERIVED from the per-cause table (`exits.EXIT_TABLE`, B-exit), never
# written beside it. Each verb's result IS its exit status (CI branches on the code, a `--json` consumer on
# the field), and every verb's code comes from `exits.exit_code` over the causes it observed.
_EXIT_CODES = exit_epilog()


def _with_exit(payload: dict, code: int, causes: list[str] | tuple[str, ...] | None = None) -> dict:
    """Enrich a ``--json`` verdict with its self-describing exit field (#16): ``exit_code`` +
    ``exit_meaning``, so a consumer branches on the FIELD, never the process status it may not see nor
    the human `_EXIT_CODES` epilog it would have to parse. Wrap a payload where it is already
    ``json.dumps``-ed — ``json.dumps(_with_exit(payload, code), …)`` — so the field rides along without
    disturbing the payload's own (possibly nested) shape. ``causes`` (B-exit) are the causes the verb
    observed and asked the table about, carried as ``exit_causes`` so the code names its reason."""
    enriched = {**payload, "exit_code": code, "exit_meaning": exit_meaning(code)}
    if causes is not None:
        enriched["exit_causes"] = list(causes)
    return enriched


def _emit_json(payload: dict, code: int, causes: list[str] | tuple[str, ...] | None = None) -> int:
    """The print+return funnel for a ``--json`` verdict (#16): enrich, print, and RETURN the code — so a
    verb's `--json` ending is `return _emit_json(payload, code)`, the payload and its exit status minted
    at one point and unable to disagree. A structural test asserts every verdict emission carries the
    field, whether via this funnel or a ``json.dumps(_with_exit(...))`` wrap where the dumps already sits."""
    print(json.dumps(_with_exit(payload, code, causes), indent=2, default=str))
    return code


def page_at_exit(lines: list[str], status: int, causes: list[str]) -> list[str]:
    """A page brought to agree with its exit (B-exit, pure): no DONE while the exit is non-zero.

    A verdict page can end on DONE for its own ending while another cause makes the exit non-zero: a
    PRESERVED rewrite whose `--budget` payoff could not be measured (1), a STALE receipt's "nothing was
    rewritten" (2), an applied decomposition over a proof a later cause outranks. Over a 0 the page is
    returned as it is. Over a non-zero exit each DONE line is demoted to NOTE — its fact still stands —
    and a closing REFUSED line names the code and every cause behind it."""
    if status == 0 or not any(line.startswith("DONE:") for line in lines):
        return lines
    named = [cause for cause in causes if exit_code([cause]) != 0]
    return [
        *(("NOTE:" + line[len("DONE:") :]) if line.startswith("DONE:") else line for line in lines),
        "",
        f"REFUSED (exit {status}):  {', '.join(named)} — {exit_meaning(status)}",
    ]


def _exit_for(*causes: str) -> int:
    """`exits.exit_code` over the causes a verb observed (B-exit): the one way a verb chooses its exit."""
    return exit_code(list(causes))


def _emit_causes(payload: dict, causes: list[str] | tuple[str, ...]) -> int:
    """`_emit_json` with the code chosen by the table from ``causes`` (B-exit)."""
    return _emit_json(payload, exit_code(list(causes)), causes)


class _Parser(argparse.ArgumentParser):
    """argparse with its usage error's code taken from the exit table (B-exit): ``usage_error``.

    argparse exits 2 on its own, which agrees with the table today; the code is still the table's, so a
    re-ruled usage row moves argparse with every other usage refusal instead of leaving it behind."""

    def error(self, message: str):  # type: ignore[override]
        self.print_usage(sys.stderr)
        self.exit(exit_code(["usage_error"]), f"{self.prog}: error: {message}\n")


def _build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="detective",
        # RawDescription: argparse's default formatter re-wraps and would collapse the two
        # commands below into prose, which is the one thing they must not be — they are the
        # first things a reader runs. Every line here is hand-wrapped to fit a terminal.
        description=(
            "Read what a function actually does, pin it with tests, and split it SAFELY —\n"
            "every rewrite is applied only when a generated suite proves behavior survived.\n"
            "\n"
            "NEW REPO? START HERE:\n"
            "    detective regime            # how does this repo import its code and run\n"
            "                                # its tests — and is anything making every\n"
            "                                # verdict untrustworthy?\n"
            "    detective regime --migrate  # fix the part that is Detective's to fix\n"
            "\n"
            "  Every command below resolves that same regime first and REFUSES on a conflict.\n"
            "  A number measured against the wrong file is worse than no number: it reads as\n"
            "  a finding. If a run refuses, `detective regime` is where the reason is.\n"
            "\n"
            "THEN, read-only:\n"
            "    detective diagnose path/to/file.py::function   # behavior — one function\n"
            "    detective plan src/                            # style — AFTER behavior; advisory"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=_EXIT_CODES,
    )
    # BOTH versions, because a verdict is a joint product. Detective decides what to ask; the
    # ENGINE decides what the answer is — a kill it classifies `crash` rather than `exception`
    # changes what counts as specified — and `engine.profile` keys its verdict cache on the
    # engine version precisely because the same question yields a different answer across
    # engines. So "detective 0.5.4" alone does not identify the thing that produced your
    # report: two installs printing it can disagree, and the string gives you no way to know.
    # Read from the INSTALLED module, never restated: this must describe the engine actually
    # imported, not the one the metadata floor asked for.
    parser.add_argument(
        "--version",
        action="version",
        # The paths, not just the numbers. Two different checkouts report the same version — that
        # is what a version IS — so `--version` alone cannot answer "which engine is running",
        # which is the first question of any bug report and the one an A/B has to settle before
        # its results mean anything (S2).
        version=f"detective {__version__} ({_engine_version()})\n{_resolved_engines()}",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    # diagnose leads: it is the only read-only entry point, and the previous order
    # recommended `converge` first — which WRITES test files into someone's repo before they
    # have any idea what the tool does. Earning that comes after showing the map.
    for name in ("diagnose", "converge", "decompose", "audit"):
        p = sub.add_parser(
            name,
            help=_COMMAND_HELP[name],
            description=f"{_headline(_COMMAND_HELP[name])}\n\n{_REGIME_STAGE}",
            formatter_class=argparse.RawDescriptionHelpFormatter,
        )
        p.add_argument("target", help="file.py::function")
        p.add_argument("--project-root", default=".", help="project root the target path is relative to")
        p.add_argument("--json", action="store_true", help="emit JSON")
        # GLOBAL, not converge-only. It was added for converge's mutant list and that revived a
        # telemetry footer whose reader had sat behind `args.verbose` since before any command
        # defined the flag — dead code, waiting. Its comment says "behind --verbose, where
        # someone chasing memory will look for it", and someone chasing memory is debugging
        # `diagnose` as often as `converge`. One flag, one meaning: MORE DETAIL. What that
        # yields differs per command, which is what a detail flag is for.
        p.add_argument(
            "--verbose",
            action="store_true",
            help="more detail: the memory-telemetry footer (stderr) on any command, and — with "
            "--full on converge — every surviving mutant's id and diff instead of grouping them "
            "by the statement they mutated. Use it when you need an id to pass to `flag`, or "
            "when you are debugging the run itself",
        )
        # The traced baseline runs BEFORE any mutant, and tracing costs a callback per executed
        # line — so a computationally heavy test in the suite used to present as a hang with no
        # output at all. Bounded by default; 0 restores the old unbounded pass. Cut tests are
        # always named, never dropped quietly.
        p.add_argument(
            "--trace-budget",
            type=float,
            default=_WESKER_DEFAULT_TRACE_BUDGET_S,
            metavar="SECONDS",
            help=(
                f"per-test cap on the traced baseline pass (default {_WESKER_DEFAULT_TRACE_BUDGET_S:g}s; "
                "0 = unbounded). Bounds ONE pathological test; rarely what cut you — see "
                "--trace-session-budget. A cut test's line coverage is under-counted, is reported "
                "by name, and makes already-pinned behaviour read as unpinned."
            ),
        )
        p.add_argument(
            "--trace-session-budget",
            type=float,
            default=_DEFAULT_TRACE_SESSION_BUDGET_S,
            metavar="SECONDS",
            help=(
                f"cap on the WHOLE traced baseline pass (default {_DEFAULT_TRACE_SESSION_BUDGET_S:g}s; "
                "0 = unbounded). Bounds the aggregate, which the per-test cap cannot: tests not "
                "reached are reported by name. THIS is almost always the knob that cut you — "
                "raise it first, or set both to 0 for an exact measurement."
            ),
        )
        if name in ("diagnose", "converge"):
            # The two commands that run the speculative widen/capture search. By DEFAULT a
            # shape-hazardous test is DEFERRED from that search (it forces the expensive isolation
            # path and is almost never the minimal witness for a unit mutant); the count is disclosed
            # so a residual is never silently attributed to the code when a deferred test might kill it.
            p.add_argument(
                "--include-shaped",
                action="store_true",
                help="include shape-hazardous tests (subprocess/thread/signal/custom-collector) in the "
                "speculative widen search. By DEFAULT these are DEFERRED — one such test forces the "
                "expensive isolation path (a subprocess per mutant, e.g. a 50s live-game system test per "
                "widen step) and is almost never the minimal distinguishing witness for a unit-level "
                "mutant, so the widen skips them and the report discloses how many. Pass this when a "
                "residual may be killable ONLY by such a test and you want to pay to trace them.",
            )
        if name in ("diagnose", "converge", "decompose", "audit"):
            # μ⁻ (negative specification). Opt into the two-sign contract σ(P, μ ∪ μ⁻): add the
            # codomain operator that perturbs the RETURN VALUE, so a surviving perturbation is a
            # NEGATIVE degree of freedom — an output invariant no test pins. diagnose reports them;
            # converge writes tests that pin them, under the two-sign policy id. Off by default; the
            # one-sign universe and its policy id are unchanged when this is absent.
            p.add_argument(
                "--two-sign",
                action="store_true",
                help="opt into the two-sign contract σ(P, μ ∪ μ⁻): also run the codomain operator "
                "μ⁻, which perturbs the RETURN VALUE. A surviving μ⁻ perturbation is a negative "
                "degree of freedom — an output invariant your suite does not pin (→None: the "
                "output must exist; →const: it must depend on the input; →identity: it must "
                "transform its input). On `audit`, such a survivor is a killable gap, so `audit "
                "--two-sign --check` gates CI on an engine-found negative DOF (extending the authored "
                "`flag --fence`). On `decompose`, the preservation proof is then over σ(P, μ ∪ "
                "μ⁻), so an applied extraction is certified to have preserved the value pins AND the "
                "negative fences (Thm 15.4). Off by default.",
            )
        if name == "converge":
            p.add_argument(
                "--isolated",
                action="store_true",
                help=(
                    "evaluate mutations in isolated workers throughout convergence; "
                    "use after a reproducibility refusal"
                ),
            )
            p.add_argument(
                "--mem-limit-mb",
                type=int,
                default=None,
                metavar="MB",
                help=(
                    "address-space cap, in MB, for the isolated workers (default with --isolated: "
                    "512, Wesker's own default; 0 starts them uncapped). Only where the OS accepts "
                    "the limit: the page says when it did not. A mutant over the cap is a named "
                    "cut, never a kill"
                ),
            )
            # The workflow note renders after the options on `converge --help` (this loop set
            # RawDescriptionHelpFormatter, so the epilog is shown verbatim).
            p.epilog = _CONVERGE_WORKFLOW
            p.add_argument(
                "--write-dir",
                default="tests/detective",
                # The generated-tests home (issue #21): certificates separate
                # from hand-written specs at a glance. A file this target left
                # at the old tests/ root default is migrated on next write.
                help="write synthesized tests here (default: tests/detective)",
            )
            p.add_argument(
                "--max-iterations",
                type=int,
                default=3,
                help="max converge passes before stopping (default 3)",
            )
            p.add_argument(
                "--fast",
                action="store_true",
                help="greedy-sample a (1−1/e)-optimal subset of mutants per category per pass "
                "instead of the full universe — faster, converging over passes (default: comprehensive)",
            )
            p.add_argument(
                "--full",
                action="store_true",
                help="print the full report to the terminal (default: a minimal banner + the one "
                "quick action; the full report is always written to .detective/reports/ regardless)",
            )
            p.add_argument(
                "--input",
                action="append",
                metavar="TUPLE",
                help="one real call's positional arguments, as a Python literal tuple — e.g. "
                "\"([{'qty': 5, 'price': 2.0}], 0.08, 'gold', None)\" — to reach behaviour "
                "synthesis could not. Repeatable; a bare non-tuple literal is one argument. "
                "Non-finite floats are spelled `nan`, `inf`, `-inf` or `float('nan')` / "
                "`float('-inf')`, whatever the target module imports. "
                "LITERALS ONLY (plus `ast.*`): this parses an allowlist, which is what makes "
                '"no arbitrary code execution" checkable rather than hoped-for — so it CANNOT '
                "carry your own classes (`Account(...)` is rejected). For a function taking a "
                "domain object, do not use this flag: write ONE test that calls the function "
                "with a real object and Detective captures the arguments from it. The report "
                "tells you which of the two applies; it never asks for an --input it will refuse.",
            )
            p.add_argument(
                "--authored",
                metavar="FILE",
                default=None,
                help="the contract's authored fences and equivalences, as JSON "
                '{"<qualname>": {"authored_fences": [operator, ...], "equivalences": [operator, ...]}}. '
                "A witness-less μ⁻ survivor whose operator is listed is reported as an authored fence, or "
                "suppressed as manually equivalent; a killable survivor keeps its witness and is unaffected. "
                "The file is read as given; without this flag nothing is authored.",
            )
            p.add_argument(
                "--clock",
                type=float,
                metavar="EPOCH",
                default=None,
                help="freeze time.time() to this UNIX-epoch value while pinning — for a function "
                "whose output reads the wall clock (a TTL/expiry check), which is otherwise "
                "non-deterministic and cannot be pinned. The emitted test re-freezes and restores "
                "the clock, so the pin holds. v1 freezes time.time() only; the report flags "
                "time-gated lines under `env-gated`.",
            )
            p.add_argument(
                "--env",
                action="append",
                metavar="NAME=value",
                default=None,
                help="declare an environment variable while pinning — NAME=value sets it, NAME- "
                "declares it ABSENT — for a function whose result reads os.environ / os.getenv, which "
                "is otherwise CI-dependent and refused. Repeatable. The emitted test re-applies and "
                "restores the same environment (stdlib only), so the pin holds with no fixture. A "
                "variable the function reads but you do not declare stays refused (an undeclared "
                "dependency must not ride a certificate).",
            )
            p.add_argument(
                "--receiver-factory",
                metavar="MODULE:CALLABLE",
                default=None,
                help="for a METHOD target whose class cannot be constructed with no arguments "
                "(``Basket()`` fails), name a zero-argument factory that returns a receiver — e.g. "
                "``package.factories:make_basket``. The factory builds a FRESH receiver for every "
                "capture and witness call (so no mutable state leaks between checks), and the emitted "
                "test imports and calls it. The receiver is a separate proof axis from ``--input`` "
                "(which parses literals only and cannot carry a constructed object); a ``✓ COMPLETE`` "
                "on a method holds UNDER the receiver population this explores, not every instance "
                "state. Without it, such a target is a named ``needs-receiver`` refusal, never 0 kills.",
            )
            p.add_argument(
                "--deadline",
                type=float,
                metavar="SECONDS",
                default=300.0,
                help="ONE aggregate wall for the whole command (default 300s; 0 = unbounded). "
                "Every phase — profiling, witness search, minimization, finalization — draws "
                "from the SAME remaining budget, so a runaway or a flooding integration target "
                "is CUT with a named diagnosis instead of hanging. A cut run is non-gateable: "
                "no `✓ COMPLETE`, and decompose will not treat it as a preservation proof.",
            )
        if name == "audit":
            p.add_argument(
                "--authored",
                metavar="FILE",
                default=None,
                help="the contract's authored fences and equivalences, as JSON "
                '{"<qualname>": {"authored_fences": [operator, ...], "equivalences": [operator, ...]}}. '
                "A witness-less μ⁻ survivor whose operator is listed is reported as an authored fence, or "
                "suppressed as manually equivalent; a killable survivor keeps its witness and is unaffected. "
                "The file is read as given; without this flag nothing is authored.",
            )
            p.add_argument(
                "--remove",
                action="store_true",
                help="CONFIRM deletion of the proposed pointless tests. Each is first checked against every "
                "function it serves (this file's functions, the target's direct callers and callees, and "
                "every function it is observed to execute) and kept if any still needs it or could not be "
                "checked; the rest are removed from whichever test file defines them.",
            )
            p.add_argument(
                "--reach-budget",
                type=int,
                metavar="N",
                default=None,
                help="with --remove: the most functions a candidate is observed to execute, beyond this "
                "file and the target's direct neighbours, that are profiled to clear it (default 32). "
                "A count of profiles, not seconds. A candidate whose reach does not fit is kept as "
                "reach_over_budget, never deleted on a guess.",
            )
            p.add_argument(
                "--check",
                action="store_true",
                help="CI mode: the exit is the per-cause table's code over EVERY cause the audit observed "
                "(see EXIT CODES): 2 when the world is wrong (the module will not import, a fixture "
                "errored); 1 for a witnessed gap — a killable mutant with its distinguishing input, a "
                "measured uncovered line, a failing test, an unenforced fence; 3 when the measurement "
                "cannot be trusted (a cut deadline, a test file that failed to collect, a fired wall); 1 "
                "for an unwitnessed gap (an unclassified or refused survivor, a line under a cut); 0 "
                "clean, or the cause named. When several are present: 2 > witnessed 1 > 3 > unwitnessed "
                "1 > 0. Candidate-equivalent survivors pass, named (complete modulo them); so do the "
                "crash class and flagged survivors. Combine with --json for a machine-readable artifact "
                "carrying the same exit status and its causes (exit_causes).",
            )
            p.add_argument(
                "--check-strict",
                action="store_true",
                help="Like --check, reading the SAME table, with one difference: an UNFLAGGED "
                "candidate-equivalent survivor is refused (exit 1), naming each one and both remedies — "
                "flag it if you can prove it equivalent, or supply a distinguishing --input. Flagged "
                "survivors, the crash class and proven equivalences still pass. Precedence is the "
                "table's: 2 > a witnessed 1 > 3 > an unwitnessed 1 > 0.",
            )
            p.add_argument(
                "--plan",
                action="store_true",
                help="the 'should I spend the mutation budget on this?' answer, WITHOUT paying for it: "
                "tier 0 (static read) + tier 1 (fan-in — how many tests reach it — and line coverage) + "
                "a MEASURED estimate of the tier-2 mutation cost, then exit before mutating. Composes "
                "with `parsimony --plan` (which picks the functions); this sizes one. Pair with --json.",
            )
        if name == "decompose":
            p.add_argument(
                "--apply",
                action="store_true",
                help="APPLY the behavior-preserving extractions (rewrites the file); else propose only",
            )
            p.add_argument(
                "--input",
                action="append",
                metavar="TUPLE",
                help="supply a residual input (Python-literal positional-arg tuple) to the proof suite, "
                "so a function whose completeness needs a human sample can still reach the "
                "behavior-preservation gate. Same form as `converge --input`. Repeatable.",
            )
            p.add_argument(
                "--deadline",
                type=float,
                metavar="SECONDS",
                default=300.0,
                help="ONE aggregate wall for the whole decompose — the proof converge AND every "
                "trial-apply draw from the same remaining budget (default 300s; 0 = unbounded). "
                "A cut proof is never auto-applied: the source is rewritten only on a COMPLETE, "
                "non-cut proof.",
            )
    purge_p = sub.add_parser(
        "purge",
        help="delete regeneratable analysis caches (.detective/ + .wesker/) — never your tests",
        description=(
            "Delete the analysis caches BOTH packages leave behind: Detective's `.detective/` "
            "verdict cache and reports, and Wesker's `.wesker/`. Everything removed is "
            "regeneratable by re-running — the next run is just cold.\n\n"
            "NEVER deleted: your test files, and the two things you AUTHORED — "
            "`.detective/inputs.json` (the --input samples you supplied) and "
            "`.detective/equivalents.json` (the mutants you flagged equivalent). Those are "
            "judgements no re-run can reproduce, so purge does not treat them as cache.\n\n"
            "ALSO NEVER deleted by default: `.detective/ledger.jsonl`, your invocation history. It "
            "fails the same criterion — a re-run appends a NEW entry and cannot reproduce the one "
            "that recorded what you did an hour ago — so it is evidence rather than cache. "
            "`--prune` deletes it deliberately, and asks first, because it is the one thing here "
            "that no re-run can bring back."
        ),
    )
    purge_p.add_argument("--project-root", default=".", help="project root to purge caches under")
    purge_p.add_argument("--json", action="store_true", help="emit JSON")
    purge_p.add_argument(
        "--prune",
        action="store_true",
        help="ALSO delete the invocation history (.detective/ledger.jsonl) — asks first; not undoable",
    )
    purge_p.add_argument("--yes", action="store_true", help="skip --prune's confirmation (for scripts)")
    regime_p = sub.add_parser(
        "regime",
        help="read how this repo imports its code and runs its tests — the stage every command runs",
        description=(
            "Resolve the testing regime and report it: the layout, the sys.path the SUITE gets, "
            "the conftests pytest loads, whether the `detective` marker is declared, and — with "
            "a target — the dotted name the rest of the repo imports it by and whether that name "
            "means THIS file.\n\n"
            "Read-only. Every other command resolves the same regime before it runs and refuses "
            "on a conflict; this prints it. Use it when a run refuses, or before pointing "
            "Detective at an unfamiliar repo."
        ),
    )
    regime_p.add_argument(
        "target", nargs="?", help="optional file.py::function — adds the target-specific facts"
    )
    regime_p.add_argument("--project-root", default=".", help="project root to read")
    regime_p.add_argument(
        "--migrate",
        action="store_true",
        help="APPLY the clean setup: declare the `detective` marker (and pythonpath, if a "
        "conftest WE wrote was supplying it) in pyproject, then remove that conftest. Only ever "
        "replaces Detective's own artifacts with their declarative equivalent — never edits or "
        "deletes a file you wrote. Without this flag the plan is printed and nothing changes",
    )
    regime_p.add_argument("--json", action="store_true", help="emit JSON")
    _flag_help = "mark a surviving mutant equivalent (default) or a FENCE — an authored must-not"
    flag_p = sub.add_parser(
        "flag",
        help=_flag_help,
        # flag carries a target, so it runs the same regime resolution and refusal as the others
        # (via `_run_live`) — its help must lead you to that word too.
        description=f"{_headline(_flag_help)}\n\n{_REGIME_STAGE}",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    flag_p.add_argument("target", help="file.py::function")
    flag_p.add_argument(
        "--two-sign",
        action="store_true",
        help="resolve the surviving mutant under the same two-sign policy as audit/converge",
    )
    flag_p.add_argument(
        "mutant_id",
        nargs="?",
        default=None,
        help="the surviving mutant id (from `audit`/`diagnose`) — omitted with --style, which judges "
        "the region",
    )
    flag_p.add_argument(
        "--note", default="", help="why it is equivalent, or why it must not survive — or, with --style, why"
    )
    flag_p.add_argument(
        "--fence",
        action="store_true",
        help="record a FENCE, not an equivalent: this survival is a BUG — an authored MUST-NOT (a "
        "two-sign negative degree of freedom) the suite does not yet enforce. Reported as an "
        "unenforced gap that fails `audit --check` and blocks ✓COMPLETE, never suppressed as valid.",
    )
    # The STYLE layer's use of the shared verb (§14.5). Same word — "a recorded, defeasible human
    # judgment" — different ledger, different reader, different consumer; nothing else shared.
    flag_p.add_argument(
        "--style",
        action="store_true",
        help="record a STYLE judgment for the whole REGION instead of a verdict on a mutant: the driver's "
        "answer to an AMBIGUOUS `plan` row, --leave or --proceed, with --note. A SEPARATE ledger "
        "(.detective/judgments.json) the behavior layer never reads — it never affects ✓COMPLETE or "
        "`audit --check` — and it is REOPENED when the function or its reading changes. Static: no "
        "live session, no mutant. Takes no mutant id.",
    )
    flag_p.add_argument(
        "--leave",
        action="store_true",
        help="with --style: leave this region alone — an authored exclusion from the plan",
    )
    flag_p.add_argument(
        "--proceed",
        action="store_true",
        help="with --style: treat this AMBIGUOUS region as a case for change — it continues down the "
        "gate chain",
    )
    flag_p.add_argument("--project-root", default=".")
    flag_p.add_argument("--json", action="store_true", help="emit JSON")

    _flag_line_help = "mark an uncovered source line as unreachable (manual oracle — line ledger only)"
    flag_line_p = sub.add_parser(
        "flag-line",
        help=_flag_line_help,
        description=f"{_headline(_flag_line_help)}\n\n{_REGIME_STAGE}",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    flag_line_p.add_argument("target", help="file.py::function")
    flag_line_p.add_argument(
        "line", type=int, nargs="?", help="the uncovered line number (from `audit`/`converge`)"
    )
    flag_line_p.add_argument("--note", default="", help="why it is unreachable")
    flag_line_p.add_argument(
        "--list", action="store_true", help="show this function's flags with current/orphaned status"
    )
    flag_line_p.add_argument(
        "--remove", action="store_true", help="delete the flag at LINE (exact record; never bulk)"
    )
    flag_line_p.add_argument(
        "--clean", action="store_true", help="delete only CONFIRMED-orphaned records for this function"
    )
    flag_line_p.add_argument("--project-root", default=".")
    flag_line_p.add_argument("--json", action="store_true", help="emit JSON")

    parsimony_p = sub.add_parser(
        "parsimony",
        help="STATIC repo/module/class SICP map (advisory) — no mutation, no proof",
        description=(
            "Roll up the AST-only parsimony lenses (complexity, cohesion, interface width, "
            "structural seam) over a file or directory and report the shape of its parsimony: a "
            "clean-percent score per module and class, and the worst-offending functions.\n\n"
            "ADVISORY, not a proof. It runs no mutant and writes nothing to your project — the one "
            "repo-scale "
            "surface, and it says so. There is no repo-scale PROOF: the behavioural lenses "
            "(overload, regime), the per-function detail, and any proof stay in "
            "`detective diagnose`/`converge`, one function at a time."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parsimony_p.add_argument("path", help="a .py file or a directory to scan")
    parsimony_p.add_argument("--project-root", default=".", help=_PROJECT_ROOT_PATH_HELP)
    parsimony_p.add_argument("--top", type=int, default=10, help="worst offenders to show (default 10)")
    parsimony_p.add_argument(
        "--plan",
        action="store_true",
        help="emit an ordered WORK QUEUE instead of the map: the flagged functions grouped by module "
        "(one baseline trace per group) and ordered worst-first, so a driver spends a finite mutation "
        "budget where it pays off first. Schedules work; ranks no quality, proves nothing, writes "
        "nothing. Pair with --json for an agent/MCP-consumable queue; --top bounds the groups shown.",
    )
    parsimony_p.add_argument("--json", action="store_true", help="emit JSON")

    plan_p = sub.add_parser(
        "plan",
        help=_COMMAND_HELP["plan"],
        description=(
            f"{_headline(_COMMAND_HELP['plan'])}\n\n"
            "The STYLE layer's entry verb — co-equal with `diagnose`, on the other layer. Over a\n"
            "directory or a file it reads every region (one traversal, shared with the map); over\n"
            "`file.py::function` it reads one. STATIC: no live session, no mutant. It writes\n"
            "nothing but its report file. Every count is a NAMED code's tally, never a score.\n"
            "\n"
            "For the `file.py::function` form only:\n"
            f"{_REGIME_STAGE}"
        ),
        epilog=_PLAN_WORKFLOW,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    plan_p.add_argument("target", help="a .py file or a directory — or file.py::function for ONE region")
    plan_p.add_argument("--project-root", default=".", help="project root the target is relative to")
    plan_p.add_argument(
        "--budget",
        type=float,
        default=500.0,
        help="the attention budget, in DOF-proxy units (default 500): admissible moves are funded "
        "strongest-agreement-first, cheapest-first, until it is spent; the rest are named over_budget",
    )
    plan_p.add_argument(
        "--top",
        type=int,
        default=5,
        help="funded moves to show in the terse block (default 5; all are in the report)",
    )
    plan_p.add_argument(
        "--write-dir",
        default=os.path.join("tests", "detective"),
        help="where converge writes suites — READ (never written) for each region's behavior status "
        "(default: tests/detective)",
    )
    plan_p.add_argument(
        "--full",
        action="store_true",
        help="print the full report to the terminal (default: the terse block; the full report is "
        "always written to .detective/reports/ regardless)",
    )
    plan_p.add_argument("--json", action="store_true", help="emit JSON")

    survey_p = sub.add_parser(
        "survey",
        help="STATIC scan for pure decisions trapped behind an impure boundary (advisory)",
        description=(
            "Find functions that hide a pinnable PURE decision behind an impure boundary — an "
            "inexpressible param (ndarray/object/Any), a body entangled with I/O (torch/np/open/"
            "plt), or a pure function trapped in a module whose top-level imports are the heavy "
            "stack (jax/torch/matplotlib). For each, NAME the extraction that would let converge "
            "REACH and pin it.\n\n"
            "STATIC (AST only, no execution), ADVISORY, and it WRITES NOTHING: it PROPOSES an "
            "extraction, never performs it. Extract by hand, then converge the pure decision in "
            "isolation the normal way — the unit stays ONE function. It widens WHERE to point "
            "Detective; it does not change what a pin means."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    survey_p.add_argument("path", help="a .py file or a directory to scan")
    survey_p.add_argument("--project-root", default=".", help=_PROJECT_ROOT_PATH_HELP)
    survey_p.add_argument("--json", action="store_true", help="emit JSON")

    doctor_p = sub.add_parser(
        "doctor",
        help="what is blocking correct USE of this tool — setup / process / taste (advisory)",
        description=(
            "Detective refuses rather than measure the wrong thing. Nothing in that guarantee "
            "reaches YOU. `doctor` diagnoses the OPERATOR and the ENVIRONMENT — never the code — "
            "and answers the one question the other verbs cannot: not 'what is true of this "
            "function', but 'why can I not proceed / what am I doing wrong'.\n\n"
            "Where the CLI states what is literally true and measured, doctor interrogates the "
            "PREMISE that true statement rests on. `No module named 'funcy'` is true in every "
            "word — and the premise a reader infers, that you do not have funcy, can be false: it "
            "may be installed under a different interpreter on this same machine, which makes "
            "installing it again a move AWAY from the fix.\n\n"
            "Three axes, and the mix is the default because making you find the right combination "
            "is a puzzle:\n"
            "  --green   SETUP    present damage — the project or environment is malformed\n"
            "  --red     PROCESS  you are doing something wrong, or in the wrong order\n"
            "  --yellow  TASTE    nothing is broken; something CAPS how much of the tool you reach\n\n"
            "ADVISORY. It writes nothing to your project, runs no suite, profiles no mutants, and "
            "never imports "
            "your target. It NEVER emits a correctness verdict: a clean read means 'no damage in "
            "what was looked at', never 'your code is fine'. Exit 2 when a setup fault is live "
            "(your world is wrong — fix that, not the code), else 0."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    doctor_p.add_argument(
        "target",
        nargs="?",
        help="optional file.py::function or file.py — scopes the dependency and certificate reads",
    )
    doctor_p.add_argument("--project-root", default=".", help="project root the target is relative to")
    doctor_p.add_argument("--green", action="store_true", help="setup only (partial read — banner says so)")
    doctor_p.add_argument("--red", action="store_true", help="process only (partial read)")
    doctor_p.add_argument("--yellow", action="store_true", help="taste only (partial read)")
    doctor_p.add_argument("--json", action="store_true", help="emit JSON")

    extract_p = sub.add_parser(
        "extract",
        help="propose the pure decision to pull out of an impure shell (advisory) — survey's next step",
        description=(
            "For a function `survey` flags, NAME the concrete extraction: a pure function over the "
            "PRIMITIVE values the decision reads (the expressible parameters, plus the scalars projected "
            "out of the inexpressible one — a cell read grid[i, j], a length, a neighbour count). "
            "`decompose` will not perform this (its seam is cognitive complexity, and it refuses any "
            "transform it cannot prove behaviour-preserving — which the impure function is); `extract` "
            "gives survey's finding a concrete next action.\n\n"
            "STATIC (AST only), ADVISORY, PROPOSE-ONLY: it WRITES NOTHING and PROVES NOTHING and has no "
            "--apply. Apply the extraction by hand, then `converge` the extracted pure function in "
            "isolation — where the guarantee actually comes from. The unit stays ONE function."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    extract_p.add_argument("target", help="file.py::function to propose an extraction for")
    extract_p.add_argument("--project-root", default=".", help="project root the target is relative to")
    extract_p.add_argument("--json", action="store_true", help="emit JSON")

    censor_p = sub.add_parser(
        "censor",
        help="propose population-derived CENSORS (forbidden I/O regions) ranked by κ — the §14 corpus loop",
        description=(
            "Harvest population-derived censors across a corpus. A censor is a forbidden input/output "
            'region ("no correct implementation produces (x, y)") carved from an OBSERVED near-miss '
            "across the call-site population, NEVER from one function alone (Def. 9.1, Rem. 9.2); v1 "
            "fences the systematically-absent None. Rank them by marginal coverage κ over the call graph "
            "and report the promotion PRIORITY.\n\n"
            "ADVISORY / static — an AST call-site + call-graph pass, no mutant. Read-only by default "
            "(proposes, prints, writes nothing to your project). --promote runs the κ→0 corpus "
            "fixpoint and PERSISTS the "
            "promoted censors to .detective/censors.json; --list shows that ledger. On clean data the loop "
            "is conservative-empty by construction — the honest 'the spine is the bottleneck' outcome, a "
            "censor is UNVERIFIED until promoted or triaged (Def. 9.5), never a gate."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    censor_p.add_argument("path", help="a .py file or a directory to scan for near-misses")
    censor_p.add_argument("--project-root", default=".", help=_PROJECT_ROOT_PATH_HELP)
    censor_p.add_argument("--top", type=int, default=20, help="ranked censors to show (default 20)")
    censor_p.add_argument(
        "--promote",
        action="store_true",
        help="run the corpus fixpoint and PERSIST the promoted censors to .detective/censors.json "
        "(default: propose + rank only, writing nothing)",
    )
    censor_p.add_argument(
        "--list", action="store_true", help="show the persisted censor ledger (.detective/censors.json)"
    )
    censor_p.add_argument("--json", action="store_true", help="emit JSON")

    # Arbitrary-rewrite old-vs-new preservation gate (issue #37). `decompose` proves its OWN
    # transform; these two commands bracket an EXTERNAL/model rewrite: snapshot before, verify after.
    receipt_p = sub.add_parser(
        "receipt",
        help="snapshot a function's specification BEFORE an arbitrary rewrite, for verify-rewrite",
        description=(
            "Record a baseline receipt of a function: its source (so the OLD implementation can be run), "
            "its mutation-complete proof suite, its policy and operator universe. Take this BEFORE you "
            "let a model (or anyone) rewrite the function; `verify-rewrite` then proves the rewrite did "
            "not change behaviour against this receipt. Converges the target first, so the recorded "
            "proof basis is real."
        )
        + f"\n\n{_REGIME_STAGE}",  # receipt converges the target — the regime stage runs, so name it
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    receipt_p.add_argument("target", help="file.py::function to snapshot")
    receipt_p.add_argument("--project-root", default=".", help="project root the target is relative to")
    receipt_p.add_argument("-o", "--out", default=None, help="write the receipt JSON here (default: stdout)")
    receipt_p.add_argument(
        "--json", action="store_true", help="the receipt is always JSON; accepted for uniformity"
    )

    verify_p = sub.add_parser(
        "verify-rewrite",
        help="prove an arbitrary/model rewrite preserved behaviour, against a receipt",
        description=(
            "Check a rewritten function against the receipt taken before the rewrite. Replays the "
            "original proof suite on the new source, profiles the new source for behaviours the old "
            "proof never covered, and evaluates the OLD and NEW implementations at each distinguishing "
            "input — reporting equal / different / abstained rather than silently learning the new "
            "behaviour. PRESERVED only when all three hold; exits non-zero otherwise."
        )
        + f"\n\n{_REGIME_STAGE}",  # verify-rewrite classifies the new source — the regime stage runs
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    verify_p.add_argument(
        "receipt_path", metavar="receipt.json", help="the baseline from `detective receipt`"
    )
    verify_p.add_argument("target", help="file.py::function — the rewritten source to check")
    verify_p.add_argument("--project-root", default=".", help="project root the target is relative to")
    verify_p.add_argument("--json", action="store_true", help="emit the verification as JSON")
    verify_p.add_argument(
        "--budget",
        action="store_true",
        help="ALSO read the rewrite's payoff, in OPCODES (never wall-clock): both implementations run "
        "along a size ladder built from the function's parameter annotations (int · str · list[int] · "
        "list[str] · set[int] · dict[str,int]); each arm's growth class, the ratio at the top, and a "
        "verdict — refund · parity · regression · unmeasurable — under the two-ledger law: the "
        "preservation verdict owns validity (a rewrite that changed behaviour is INADMISSIBLE whatever "
        "its counts), the budget is only ever the payoff. A parameter with no supported annotation, or "
        "an interpreter without sys.monitoring (< 3.12), reads UNMEASURABLE with the reason — and a "
        "PRESERVED rewrite whose budget could not be measured exits 3, never 0.",
    )
    verify_p.add_argument(
        "--learn",
        action="store_true",
        help="on a CHANGED verdict, SOURCE censors from the rejected rewrite (§9's second spine "
        "source): each input where the old (correct) and new (bad) implementations differed is "
        "a near-miss whose new output is forbidden. The candidates are κ-scored over the call graph "
        "and the promoted ones persisted to .detective/censors.json (`censor --list` shows them). "
        "Off by default — verify-rewrite stays a pure verdict command and writes nothing to your project.",
    )
    return parser


def _shadow_root(shadow) -> str:
    """The `--project-root` that would put the analysis on the tree Python ACTUALLY imports.

    Strip the module's own parts off the imported file to get its source root, then strip a
    trailing `src` — the tests live beside it, not under it, and the root has to see both.
    """
    depth = len(shadow.module.split("."))
    root = shadow.imported
    for _ in range(depth):
        root = os.path.dirname(root)
    return os.path.dirname(root) if os.path.basename(root) == "src" else root


def _format_regime(regime, plan=None, applied: tuple[str, ...] = (), target: str | None = None) -> str:
    """The testing regime, as read — what imports what, and whether anything is in conflict.

    This is the stage every other command runs silently. Printing it exists because the four
    bugs it prevents were all invisible: each produced a plausible number rather than an error,
    and the only way to see the cause was to already suspect it.

    ``plan``/``applied`` are what migration WOULD do and what it just DID. Both are rendered
    against the regime as re-read afterwards, so the report is the tree as it stands.
    """
    lines = [
        _RULE,
        f"{_rel_path(regime.root)} — testing regime",
        "",
        _row("· layout", regime.layout),
        _row("· suite imports via", ", ".join(_rel_path(p) for p in regime.suite_path) or "(nothing)"),
    ]
    if regime.testpaths:
        lines.append(_row("· testpaths", ", ".join(regime.testpaths)))
    lines.append(_row("· conftest", ", ".join(regime.conftests) if regime.conftests else "(none)"))
    lines.append(
        # Name the FILE. "declared in pyproject" was hardcoded, and on a repo whose `pytest.ini`
        # outranks pyproject that sentence described a file pytest ignores — the report agreeing
        # with the bug instead of exposing it.
        _row(
            "· detective marker",
            f"declared in {regime.config_file or 'config'}" if regime.marker_declared else "not declared",
        )
    )
    if regime.module:
        lines.append(_row("· target imports as", regime.module))
    if regime.shadow is not None:
        lines.append(_row("✗ but that name is", _rel_path(regime.shadow.imported)))
    if regime.colliding_conftests:
        lines.append(_row("✗ same module name", ", ".join(regime.colliding_conftests)))
    # (#98) The auto-loaded pytest plugins the project never declared: disclosed here, never a conflict.
    from .plugins import plugin_rows

    lines += [_row(label, text) for label, text in plugin_rows(regime.ambient_plugins)]
    if applied:
        lines.append("")
        lines.append("  MIGRATED:")
        lines += [_row("", f"✓ {what}") for what in applied]
    lines.append("")
    lines += _regime_action(regime, plan, applied, target)
    lines.append("")
    return "\n".join(lines) + "\n"


def regime_step(blocked: bool, needed: bool, conflict: bool) -> tuple[str, str]:
    """The kind of move regime's printed block states, and the remedy it names (pure — pinned).

    The same split as `converge_step`. regime's next-action CODE is `regime_outcome`'s, but the move
    its page prints turns on facts that code does not carry — a blocked migration plan, a migration
    still needed — so the move is decided here from those facts, in the page's own order, and the page
    renders from this decision too: one derivation, two readers.

      ("stop", "regime_blocked")   the migration plan is blocked: a decision only the operator can make
      ("run", "")                  a migration is needed: `regime --migrate`
      ("stop", "regime_conflict")  a conflict, and no migration that reaches it
      ("done", "")                 a migration applied, or a clean regime — nothing to run
    """
    if blocked:
        return "stop", "regime_blocked"
    if needed:
        return "run", ""
    if conflict:
        return "stop", "regime_conflict"
    return "done", ""


def _migration_rows(plan) -> list[str]:
    """What the offered `regime --migrate` will do, read from the plan `apply_migration` applies.

    Never a fixed sentence. The old one said pythonpath is written "if a conftest WE wrote was
    supplying it" and then "removes that conftest": on a scripts tree with no conftest the plan
    declares pythonpath for the bare-imported root, so both clauses were false. Each row here is one
    field of the plan. pythonpath lands only in a pyproject.toml pytest reads, which the row says,
    because `apply_migration` writes it nowhere else."""
    declared = [
        name
        for name, on in (
            ("the detective marker", plan.declare_marker),
            ('pythonpath = ["."] (pyproject.toml only)', plan.declare_pythonpath),
        )
        if on
    ]
    rows = []
    if plan.create_config:
        rows.append(_row("· creates", "pyproject.toml, with a pytest table"))
    if declared:
        rows.append(_row("· declares", f"{' and '.join(declared)} in the config file pytest reads"))
    if plan.remove_conftests:
        rows.append(
            _row("· removes", f"{', '.join(plan.remove_conftests)}: Detective wrote it, and the config")
        )
        rows.append(_row("", "then declares everything it did."))
    rows.append(_row("· never touches", "a file you wrote."))
    return rows


def _regime_action(regime, plan, applied, target: str | None = None) -> list[str]:
    """The one thing to do next. Migration first — it is the only step that is ours to take.

    The move is `regime_step`'s — the decision the record's step is read from — and this renders it."""
    blocked = tuple(plan.blocked) if plan is not None else ()
    kind, remedy = regime_step(bool(blocked), bool(plan is not None and plan.needed), bool(regime.conflicts))
    if remedy == "regime_blocked":
        # Say what migration CANNOT fix before offering to run it. A tool that tidies the config
        # and stays quiet about the target resolving to another checkout has made the repo look
        # healthier without making a single verdict truer.
        out = ["DO THIS:  migration cannot fix this — it needs a decision only you can make:", ""]
        out += [_row("", f"· {why}") for why in blocked]
        return out
    if kind == "run":
        where = f" --project-root '{regime.root}'" if regime.root else ""
        # Carry the TARGET, because half of what this command can fix is only VISIBLE with one.
        # `resolve_regime` runs the shadow check per file, so a targetless re-run cannot see the
        # shadow that produced this very line — and `plan_migration` then finds nothing to do.
        # Printed without it, the command answered "this regime resolves cleanly · nothing to
        # migrate" about the problem it had just diagnosed one line above, and wrote nothing.
        # A caller following the action verbatim (which is the contract) loops forever on it.
        aim = f" '{target}'" if target else ""
        return [f"DO THIS:  detective regime --migrate{aim}{where}", "", *_migration_rows(plan)]
    if remedy == "regime_conflict":
        return [
            "DO THIS:  resolve the conflict — every verdict here is untrustworthy until",
            "          you do. Run the command you wanted; it refuses with the exact fix.",
        ]
    if applied:
        return [
            "DONE:  migration applied; the re-read regime now resolves cleanly. Run",
            "       `detective audit`, `converge`, or `decompose` on a target in it.",
        ]
    # `DONE:`, not `DO THIS: nothing`. Every other command already draws this line — `DONE: no
    # separable block`, `DONE: every killable behaviour is pinned` — and the split is the whole
    # contract for a caller that is not a person: `DO THIS:` is a command to RUN, `DONE:` is a
    # stop. `DO THIS: nothing — this regime resolves cleanly` hands a parser prose where the
    # grammar promises a command, in the one command the banner tells a new repo to run FIRST.
    return [
        "DONE:  this regime resolves cleanly — nothing to migrate. Run `detective audit`,",
        "       `converge`, or `decompose` on a target in it.",
    ]


def _regime_decision(regime, plan, target: str | None, outcome: str) -> Decision:
    """regime's decision record: `regime_outcome`'s code (the one its observation records), the move
    `regime_step` decides from the plan and the conflicts — the decision the page renders from — the
    migrate command as the page prints it, and the plan's blocked reasons and need."""
    blocked = tuple(plan.blocked) if plan is not None else ()
    needed = bool(plan.needed) if plan is not None else False
    kind, remedy = regime_step(bool(blocked), needed, bool(regime.conflicts))
    argv = None
    if kind == "run":
        aim = (target,) if target else ()
        where = ("--project-root", regime.root) if regime.root else ()
        argv = ("regime", "--migrate", *aim, *where)
    state = {"blocked": list(blocked), "needed": needed}
    return Decision("regime", outcome, "", kind, remedy, argv, None, None, "", None, (), state)


def _format_shadowed(shadow, target: str, root: str) -> str:
    """Refuse, and say which two files disagree.

    The paths ARE the message: every cause of shadowing (a stale copy, a non-editable install,
    a `.pth` aimed at another checkout) looks the same from here, and naming a cause we did not
    verify would be a guess. Naming both files is a fact, and it is the fact that ends the
    confusion — "0 tests cover this" is what a shadow looks like when nobody says the word.
    """
    lines = [
        _RULE,
        f"{target} — REFUSED · shadowed target",
        "",
        _row("✗ your tests import", shadow.module),
        _row("✗ which is this file", _rel_path(shadow.imported)),
        _row("✗ but you pointed me", _rel_path(shadow.target)),
        _row("", "— a different file, so the suite never runs the code"),
        _row("", "you asked about. Any verdict would measure the wrong"),
        _row("", 'program. "0 tests cover this" would be TRUE, and useless.'),
        "",
        "DO THIS:  pick the tree you meant, then re-run —",
        "",
        _row("· that tree", f"--project-root '{_shadow_root(shadow)}'"),
        _row("· or THIS tree", f"cd '{os.path.abspath(root)}' && pip install -e ."),
        _row("", f"which re-points `import {shadow.module.split('.')[0]}` here."),
        "",
    ]
    return "\n".join(lines) + "\n"


def _format_collision(regime, target: str) -> str:
    """Refuse on two conftests that share one importable name.

    Not cosmetic. Both are the module `conftest`; the second import in one process raises
    `import file mismatch`, which kills the live pytest session. Discovery then falls back to
    collect-only, where every FIXTURE-TAKING test is skipped — so the run does not fail, it
    quietly measures a smaller suite and reports the gaps that absence creates. The damage lands
    on exactly the repos careful enough to use fixtures, and Detective did this to itself, in its
    own repo, with a conftest it generated.
    """
    a, b = regime.colliding_conftests[0], regime.colliding_conftests[1]
    ours = [c for c in regime.colliding_conftests if c in regime.generated_conftests]
    lines = [
        _RULE,
        f"{target} — REFUSED · conflicting test setup",
        "",
        _row("✗ two conftests", f"{a}"),
        _row("", f"{b}"),
        _row("✗ one module name", "both import as `conftest` — their directories are not"),
        _row("", "packages, so pytest gives them the SAME name and the"),
        _row("", "second raises `import file mismatch`."),
        _row("✗ what that costs", "the live pytest session cannot start, so every"),
        _row("", "FIXTURE-taking test is silently skipped and the gaps"),
        _row("", "they cover are reported as unspecified behaviour."),
        "",
    ]
    if ours:
        # The only exact, verified fix — and the common case, because Detective wrote the second
        # conftest itself. Everything that file did now lives in pyproject, so removing it costs
        # nothing. Measured on this repo: the live session starts, the suite stays green.
        lines += [
            "DO THIS:  delete the one DETECTIVE wrote — everything it did now lives in",
            "          pyproject, so it costs nothing —",
            "",
            _row("· run", f"rm '{ours[0]}'"),
            _row("", "then re-run. Your own conftest is untouched."),
            "",
        ]
    else:
        # Both are the user's. Do NOT reach for `touch tests/__init__.py`: it ends the collision
        # and breaks any suite whose tests import a sibling helper by bare name (`from _support
        # import ...` — which only resolves while `tests/` is NOT a package). Measured on this
        # repo: 5 tests -> 0, `ModuleNotFoundError: No module named '_support'`. So name the
        # constraint and let the person who knows these files choose.
        lines += [
            "DO THIS:  give them different module names — either one works, and only you",
            "          can say which is right for these two files —",
            "",
            _row("· delete one", "if either is doing nothing."),
            _row("· or make a package", f"touch '{os.path.join(os.path.dirname(b) or '.', '__init__.py')}'"),
            _row("", "CAVEAT: that breaks tests that import a sibling helper"),
            _row("", "by bare name (`from _support import …`), which only"),
            _row("", "resolves while that directory is NOT a package."),
            "",
        ]
    return "\n".join(lines) + "\n"


def _format_conflicts(regime, target: str) -> str:
    """The regime said no verdict here can be trusted. Say which one, and how to end it.

    One refusal per conflict, most-blocking first: a shadowed target means the suite is not
    about this code at all, which outranks a suite that merely cannot start.
    """
    if regime.shadow is not None:
        return _format_shadowed(regime.shadow, target, regime.root)
    return _format_collision(regime, target)


def _target_error(exc: Exception, args) -> str:
    """A bad target, said in one line, with the names that WOULD have worked.

    "not found" is a dead end; the file's own function list is the fix, and it is one cheap AST
    read away. Wrong-name is the common miss (a stale qualname after a rename, `Class.method`
    written bare, a typo), and every one of those is answered by showing what is actually there.

    Never raises: this runs on the error path, and a formatter that throws replaces a bad-target
    message with a traceback about the bad-target message.
    """
    target = getattr(args, "target", None) or "?"
    if isinstance(exc, FileNotFoundError):
        return f"detective: no such file: {target} — the path is relative to --project-root"
    if isinstance(exc, SyntaxError):
        # An unparseable TARGET is the same class of user error as a misspelled one, and was
        # the last one still arriving as a raw traceback: Python's own SyntaxError render
        # (caret line included) reads as Detective crashing on itself. Name the file and the
        # line, and say plainly that nothing was measured — a partial number here would be
        # worse than none.
        where = f":{exc.lineno}" if exc.lineno else ""
        shown = exc.filename or _split_target(target, getattr(args, "project_root", None))[0]
        # Repo-relative, like every other path this CLI prints. `relpath` can raise across
        # drives, and this is the error path — fall back to what the exception carried.
        try:
            shown = os.path.relpath(shown, os.path.abspath(getattr(args, "project_root", ".") or "."))
        except (OSError, ValueError):
            pass
        return (
            f"detective: cannot parse {shown}{where} — {exc.msg or 'invalid syntax'}\n"
            "  nothing was measured; fix the file and re-run"
        )
    names: list[str] = []
    try:
        import ast as _ast

        from Wesker.ci import walk_functions

        root = os.path.abspath(getattr(args, "project_root", ".") or ".")
        file = _split_target(target, root)[0]
        full = file if os.path.isabs(file) else os.path.join(root, file)
        with open(full, encoding="utf-8") as fh:
            names = [qn for qn, _ in walk_functions(_ast.parse(fh.read(), filename=full))]
    # BLE001: see "never raises" above
    except Exception:  # noqa: BLE001
        names = []
    if not names:
        return f"detective: {exc}"
    shown = ", ".join(names[:12]) + (f", … (+{len(names) - 12} more)" if len(names) > 12 else "")
    return f"detective: {exc}\n  functions in that file: {shown}"


# argparse attributes that describe HOW to render rather than WHAT was measured. Two runs differing
# only in these are the SAME invocation for process purposes, so keying on them would make every
# `--json` re-run look like progress and hide the spiral it is. `command`, `target` and
# `project_root` are excluded because they are their own fields.
_LEDGER_ARG_NOISE = frozenset(
    {"command", "target", "path", "project_root", "json", "verbose", "quiet", "no_color", "color"}
)


def _ledger_args(args) -> dict:
    """The measurement-affecting flags of this invocation, normalised and sorted (never raises)."""
    out: dict = {}
    for name in sorted(vars(args)):
        if name in _LEDGER_ARG_NOISE or name.startswith("_"):
            continue
        value = getattr(args, name)
        if value in (None, False, (), [], ""):
            continue
        out[name] = sorted(map(str, value)) if isinstance(value, (list, tuple)) else value
    return out


def _escalate_suite_digest(
    root: str, write_dir: str, verb: str, target: str | None, ledger_args: dict, state: dict
) -> None:
    """Buy the exact suite digest for the one run that needs it (`INVOCATION_LEDGER.md` §8.1).

    The founder's ruling — "cheap with fallback triggered when the situation knowably calls for it"
    — has to be paid HERE, and that is not a placement preference. The comparison wanting the exact
    digest happens later, between two RECORDS, and by then the prior run's suite bytes are gone:
    only what a record kept survives it. §7.1 posed the question as a per-run recording choice and
    the ruling answers it in those terms — a first run, a progressed run and an unchanged run all
    take the stat-walk; only a same-args repeat whose cheap digest moved buys the read.

    `state_basis` is CONSUMED over every case rather than consulted behind a narrower gate written
    here, which is the measurement/decision gap R3 and §MI both turned out to be instances of.

    Guarded separately from the caller's own guard, deliberately: this is an ENRICHMENT, so failing
    it must cost the field and never the record. The caller's `except` would have swallowed the
    whole append.
    """
    try:
        from . import ledger as _L

        prior = [
            r
            for r in _L.read_recent(root, limit=200)
            if isinstance(r, dict) and r.get("verb") == verb and r.get("target") == target
        ]
        basis = _L.state_basis(
            bool(prior),
            bool(prior) and prior[-1].get("args") == ledger_args,
            bool(prior) and (prior[-1].get("state") or {}).get("suite") != state.get("suite"),
        )
        if basis == "escalate_exact":
            state["suite_exact"] = _L.suite_digest(write_dir, exact=True)
    # BLE001: an enrichment that fails costs the field it would have added, never the record
    except Exception:  # noqa: BLE001
        pass


def _record_invocation(args, exit_code, refusal: str, started: float) -> None:
    """Append THIS invocation to the ledger (`docs/INVOCATION_LEDGER.md`) — never raises.

    Called from a `finally`, which is the whole point: `main` has three typed-refusal paths, two of
    which leave via `raise SystemExit` and one via `return 1`, and a TAIL append would miss all
    three. A refusal is a process fact — "you pointed at a target that does not exist, three times"
    is precisely a red finding — so the paths that refuse are the ones that most need recording.
    Where the exception path leaves the code unbound the entry records `exit: null` with `refusal`
    set, rather than inventing a number.

    `env` is the two-knob fact, recorded: the interpreter selects the target's dependencies and the
    engine paths select the code doing the measuring. They are what will let doctor say "your last
    five runs used .venv-det; the packages you installed went to ~/miniconda3" — the propagation
    case, answerable from history instead of from a live probe.
    """
    try:
        from . import ledger as _L

        root = os.path.abspath(getattr(args, "project_root", ".") or ".")
        target_file = _ledger_target_file(args, root)
        write_dir = os.path.join(root, "tests", "detective")
        verb = str(getattr(args, "command", "") or "")
        target = _ledger_target(args)
        ledger_args = _ledger_args(args)
        state = {
            "target_src": _L.file_digest(target_file) if target_file else "",
            "suite": _L.suite_digest(write_dir),
            "inputs": _L.file_digest(os.path.join(root, _STATE_DIR, "inputs.json")),
            "equivalents": _L.file_digest(os.path.join(root, _STATE_DIR, "equivalents.json")),
        }
        # The authored file (5.1-U2a) is digested only when given: a changed authored set then reads as
        # changed ground, and an invocation without it keeps the state it always recorded.
        if getattr(args, "authored", None):
            state["authored"] = _L.file_digest(args.authored)
        _escalate_suite_digest(root, write_dir, verb, target, ledger_args, state)
        record = {
            "v": _L.LEDGER_SCHEMA,
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "dur_ms": int((time.monotonic() - started) * 1000),
            "verb": verb,
            "target": target,
            "args": ledger_args,
            "exit": exit_code,
            "refusal": refusal or None,
            "env": _ledger_env(root),
            "state": state,
            # PARTIAL, and named as such rather than left to look complete. Only converge currently
            # calls `observe`, so a converge run carries its named next-action code and every other
            # verb records []. Full propagation is its own step (INVOCATION_LEDGER.md §6).
            "outcome": [list(o) for o in _L.take_observations()],
        }
        # The signature of the ASK this run made, for the next run to compare against (D1b §6). Present
        # only when the run's decision held a plan: a run that asked nothing records no ask, and the
        # next run reads that absence as "no earlier ask", never as an empty one.
        ask = getattr(args, "_plan", None)
        if ask:
            record["plan"] = ask
        _L.append(root, record)
    # BLE001: the ledger is advisory; a run's verdict must not depend on whether it was watched
    except Exception:  # noqa: BLE001
        pass


def _ledger_target(args) -> str | None:
    """The target an invocation is recorded under — the one spelling of which function or file a run was
    about, shared by the entry `_record_invocation` appends and by the comparison that reads entries
    back (`_prior_ask`), so the two cannot name one target two ways. None for a verb with no target."""
    return str(getattr(args, "target", None) or getattr(args, "path", None) or "") or None


def _ledger_target_file(args, root: str) -> str:
    """The target's source file as the ledger digests it ("" when the invocation names no target)."""
    rel = (_ledger_target(args) or "").split("::", maxsplit=1)[0]
    if not rel:
        return ""
    return rel if os.path.isabs(rel) else os.path.join(root, rel)


def _prior_ask(args) -> tuple[dict | None, str]:
    """``(earlier run's ledger row, this target's source digest)`` — the two facts a run compares its ask
    against (D1b §6). The row is the latest audit or converge entry on this target (`latest_ask_row`);
    it is read before this run's own entry is appended, so it is always an EARLIER run. ``(None, "")``
    when the invocation has no target or the ledger cannot be read: no earlier ask, which is progress.
    Never raises — the ledger is advisory, and an unreadable one costs the repeat rule its memory and
    nothing else."""
    try:
        from . import ledger as _L

        root = os.path.abspath(getattr(args, "project_root", ".") or ".")
        target_file = _ledger_target_file(args, root)
        target_src = _L.file_digest(target_file) if target_file else ""
        return latest_ask_row(_L.read_recent(root, limit=200), _ledger_target(args)), target_src
    # BLE001: an unreadable ledger is no earlier ask; the repeat rule loses its memory, the run is unharmed
    except Exception:  # noqa: BLE001
        return None, ""


def _ledger_env(root: str) -> dict:
    """Interpreter + engine paths + version — the two-knob fact (never raises)."""
    out = {"interpreter": sys.executable, "project_root": root, "detective": "", "wesker": "", "version": ""}
    for name, key in (("Detective", "detective"), ("Wesker", "wesker")):
        try:
            out[key] = str(getattr(__import__(name), "__file__", "") or "")
        # BLE001: an engine that will not import is recorded as absent, never fabricated
        except Exception:  # noqa: BLE001
            out[key] = ""
    try:
        out["version"] = str(__version__)
    # BLE001: a missing version is recorded empty rather than guessed
    except Exception:  # noqa: BLE001
        out["version"] = ""
    return out


def observation_incomplete_remedy(code: str, deadline: float | None, accepts_deadline: bool) -> str:
    """Which next command an incomplete observation's code has, as a named code (#142 item 1, pure — pinned).

    Every `ObservationIncomplete` reached one handler that printed ``INCOMPLETE:  <code>: <detail>`` and
    nothing else, though a `*_timeout` code has the remedy the CUT ending already prints. ``deadline`` is
    the run's ``--deadline`` (None where the verb has none); the states never share a code because their
    commands differ and one of them must not be offered twice:

      "raise_deadline"      a `*_timeout`, and the wall is the default or below 900 s: re-run with 900
      "disable_deadline"    a `*_timeout` at a wall of 900 s or more: 900 was already tried (it ended in a
                            CUT in the measured case), so the next step is ``--deadline 0``
      "unbounded_timeout"   a `*_timeout` with the wall already off (0): the bound that fired is not the
                            wall, so no ``--deadline`` re-run is offered
      "none"                every other code (a refusal of the execution, an unretainable snapshot, a
                            worker left alive, a monitoring fault): the code and its detail name the cause
                            and no budget, input or option changes it. The one-line ending is DELIBERATE
                            here — an earlier ruling (test_harvest_containment_intent) holds that a page
                            ending on a measured failure offers no `DO THIS` — and the record says so:
                            ``--json`` carries ``next.remedy == "none"``.
    """
    if code.endswith("_timeout") and accepts_deadline:
        if deadline is not None and deadline == 0:
            return "unbounded_timeout"
        if deadline is not None and deadline >= 900:
            return "disable_deadline"
        return "raise_deadline"
    return "none"


def _with_option(argv: list[str], option: str, value: str | None) -> list[str]:
    """``argv`` with ``option`` set to ``value`` (replacing a given one, in either spelling), or just
    ``option`` appended when ``value`` is None."""
    out: list[str] = []
    skip = False
    for token in argv:
        if skip:
            skip = False
        elif token == option:
            skip = value is not None
        elif not token.startswith(option + "="):
            out.append(token)
    return [*out, option] if value is None else [*out, option, value]


def _incomplete_observation_lines(exc, args, argv: list[str]) -> tuple[list[str], str, str]:
    """``(page, command, remedy)`` for an incomplete observation (#142 item 1): the one-line cause, then
    its next command or the statement that none exists; ``command`` is "" where none is printed."""
    verb = getattr(args, "command", "")
    options = _verb_options(verb)
    deadline = getattr(args, "deadline", None)
    remedy = observation_incomplete_remedy(exc.code, deadline, "--deadline" in options)
    lines = [f"INCOMPLETE:  {exc}"]
    command = ""
    if remedy in ("raise_deadline", "disable_deadline"):
        value = "900" if remedy == "raise_deadline" else "0"
        command = shlex.join(["detective", *_with_option(argv, "--deadline", value)])
        lines += [
            "",
            f"DO THIS:  {command}",
            "",
            _row("· Why", "the remaining execution deadline ran out before this observation finished;"),
            _row("", "a larger wall is the one bound this run can raise."),
        ]
    elif remedy == "unbounded_timeout":
        lines += [
            "",
            _row("· Next", "no command: --deadline is already 0, so the bound that fired is not the wall."),
        ]
    return lines, command, remedy


def main(argv: list[str] | None = None) -> int:
    """Run a command, then emit a lightweight memory-telemetry footer (human mode).
    The footer is best-effort: monitoring must never fail the actual work. It goes to
    STDERR — advisory monitoring, like progress — so STDOUT ends on the result banner and
    stays clean for piping."""
    # Local, like every other `certify` import here: the CLI defers that module so `--help`
    # and a bad target never pay for the engine's import graph.
    from Wesker.monitoring import MonitoringObservationFailed, MonitoringUnavailable

    from .audit import AuditAccountingError
    from .capture import HarvestIncomplete, ObservationIncomplete
    from .certify import GeneratedSuiteCollision

    args = _build_parser().parse_args(argv)
    # EP-A1: a `decompose` trial a hard kill left in the user's source is restored before ANY command
    # reads it — a `converge` or a `plan` over a file still holding a trial measures code nobody wrote.
    # One `stat` when there is nothing to recover; never raises.
    from .trial_journal import recover_interrupted_trials

    recover_interrupted_trials(getattr(args, "project_root", None) or ".")
    # THE LEDGER'S ONE CALL SITE (docs/INVOCATION_LEDGER.md §6). `finally`, not a tail block: the
    # typed-refusal paths below leave via a `Refusal` (a `SystemExit`) and would bypass a tail entirely —
    # and a refusal is exactly the process fact red needs. `_exit`/`_refusal` are set beside each exit so
    # the record describes what actually happened. Every code here is the TABLE's (B-exit): each
    # exception names its cause, and `exit_code` picks the code, so this ladder holds no arithmetic.
    _started = time.monotonic()
    args._started = _started  # the hang backstop records the invocation itself (`_hang_watchdog`)
    _exit: int | None = None
    _refusal = ""
    try:
        try:
            code = _run_live(args)
        except (ObservationIncomplete, MonitoringObservationFailed) as exc:
            _refusal = exc.code
            payload: dict[str, object] = {
                "verdict": "INVALID_MEASUREMENT",
                "reason": exc.code,
                "detail": str(exc),
            }
            if isinstance(exc, ObservationIncomplete):
                payload["observation"] = {"contained": exc.contained}
                _page, _next, _remedy = _incomplete_observation_lines(
                    exc, args, list(argv if argv is not None else sys.argv[1:])
                )
                payload["next"] = {"remedy": _remedy, "command": _next or None}
            if isinstance(exc, HarvestIncomplete):
                payload["observation"] = {
                    "partial_return_types": sorted(exc.result.codomain),
                    "contained": exc.result.contained,
                    "status": exc.result.status,
                    "deadline_passed": exc.result.deadline_passed,
                }
            _exit = _exit_for("observation_incomplete")
            if getattr(args, "json", False):
                return _emit_json(payload, _exit, ["observation_incomplete"])
            elif isinstance(exc, ObservationIncomplete):
                print("\n".join(_page))
            else:
                print(f"INCOMPLETE:  {exc}")
            return _exit
        except MonitoringUnavailable as exc:
            _refusal = "monitoring_unavailable"
            _exit = _exit_for(_refusal)
            if getattr(args, "json", False):
                return _emit_json(
                    {"verdict": "REFUSED", "reason": _refusal, "detail": str(exc)}, _exit, [_refusal]
                )
            else:
                print(f"STOP:  monitoring_unavailable: {exc}")
            return _exit
        except GeneratedSuiteCollision as exc:
            # A destination occupied by a file this target does not own (#61). It reached the
            # terminal as a traceback, which is the one shape a caller cannot distinguish from a
            # crash — and the refusal is the OPPOSITE of a crash: nothing was written precisely
            # because the guard worked. Both channels carry it, for the reason #57 gives: a
            # refusal only the human surface can see leaves every programmatic consumer with an
            # empty stdout and an exception it has to parse from stderr. Its code is the table's
            # (`generated_suite_collision`: no ruling covers it, so it keeps its 1).
            _refusal = "generated_suite_collision"
            if getattr(args, "json", False):
                _exit = _emit_causes(
                    {"verdict": "REFUSED", "reason": _refusal, "detail": str(exc)}, [_refusal]
                )
                return _exit
            raise Refusal(f"detective: {exc}", _refusal) from exc
        except AuditAccountingError as exc:
            # An internal accounting inconsistency (#65) — the audit's value partition did not reconcile
            # with its classification. NOT a fact about the user's suite, and with the single-profile
            # reuse it should be unreachable; if it ever fires it is a Detective bug to report. Render a
            # clean typed refusal on both channels rather than leaking a raw traceback (the #65 UX).
            _refusal = "audit_accounting_inconsistency"
            if getattr(args, "json", False):
                _exit = _emit_causes(
                    {"verdict": "REFUSED", "reason": _refusal, "detail": str(exc)}, ["audit_accounting_error"]
                )
                return _exit
            raise Refusal(
                f"detective: internal accounting inconsistency — please report this: {exc}",
                "audit_accounting_error",
            ) from exc
        except (LookupError, FileNotFoundError, SyntaxError) as exc:
            # A target that does not exist is a USER error, and it was reaching the terminal as a
            # 36-line Python traceback — the one shape a caller cannot tell from a crash. Every other
            # bad input here already exits clean (`_split_target`: "target must be 'file.py::function'"),
            # so these two were the gap, not the rule. The consumer that matters is a small model
            # driving refactors from this output: a traceback gives it nothing to route on, while
            # "not found · here are the names that ARE in the file" is the next action itself. The
            # world's code (B-exit): the remedy is the command or the file, never the code under test.
            _refusal = "target_not_found"
            cause = "target_unparseable" if isinstance(exc, SyntaxError) else "target_not_found"
            raise Refusal(_target_error(exc, args), cause) from exc
        # Telemetry is for a run you are DEBUGGING, not every run. It answered a question nobody
        # asked ("41 MB of a 2048 MB budget") on every invocation, and — being unbuffered stderr
        # written after a buffered stdout report — it surfaced ABOVE the result it postdates,
        # reading as a header. Behind --verbose, where someone chasing memory will look for it.
        if getattr(args, "verbose", False) and not getattr(args, "json", False):
            try:
                from Wesker.memory_guard import telemetry

                sys.stderr.write(f"  [{telemetry()}]\n")
            # BLE001: telemetry is advisory and never fatal
            except Exception:  # noqa: BLE001
                pass
        _exit = code
        return code
    except Refusal as exc:
        # A refusal leaves with the TABLE's code and its message, printed once here (B-exit). It stays a
        # `SystemExit`, so a caller that expected one still gets one.
        sys.stderr.write(f"{exc.message}\n")
        _exit = int(exc.code) if isinstance(exc.code, int) else None
        _refusal = _refusal or exc.cause
        raise
    finally:
        _record_invocation(args, _exit, _refusal, _started)


def hang_watchdog_seconds(session_budget_s: float | None) -> float:
    """The preemptive-backstop deadline for a whole live-session run (#hang — pure, pinned).

    NOT a budget — a DEADLOCK catcher. The cooperative trace/per-test budgets cannot fire while the
    main thread is blocked OUTSIDE the interpreter (a test in a subprocess / socket / C-extension that
    ``interrupt.abandon`` cannot stop — see the converge-hang investigation), so a WALL-CLOCK backstop
    is the only thing that can end an infinite hang. Sized to NEVER fire on a legitimate run: twice the
    session trace budget plus a fixed margin for mutant evaluation and synthesis. An unbounded (None or
    ``<= 0``) session budget has no proportional bound, so it degrades to a large fixed backstop.
    """
    if session_budget_s and session_budget_s > 0:
        return session_budget_s * 2.0 + 600.0
    return 3600.0


# Wesker's own codes for why its execution lock could not be taken. Listed rather than inferred
# so a code this build has never reasoned about is VISIBLE as unknown instead of falling into
# whichever branch happens to catch it.
LOCK_DISPOSITIONS = (
    "orphaned",
    "held_by_live_thread",
    "free_but_unacquired",
)


def lock_refusal_route(disposition: str, supports_isolated: bool, already_isolated: bool) -> str:
    """What to tell an operator whose run could not take Wesker's execution lock (#19, pure — pinned).

    FOUR actions, and `supports_isolated` is why there are four rather than the two this was
    first written with:

      retry_fresh_process     — the lock is ORPHANED: its owner no longer exists, so it is lost
                                for the life of THIS process and no flag can recover it. A new
                                process starts with a fresh lock. MEASURED 2026-09-10, and this
                                entry exists because the first version prescribed `--isolated`
                                here and that advice was then TESTED: with the lock orphaned,
                                `--isolated` still hangs, because it farms out mutant EVALUATION
                                while the baseline trace that precedes it stays in-process and
                                needs the same lock. Prescribing it would have been a step that
                                cannot move the state — the spiral, shipped inside the refusal
                                built to prevent one.
      retry_isolated          — CONTENTION, not an orphan: a live thread holds it. Each mutation
                                then gets its own process and therefore its own lock, so the
                                competition goes away. Only offered for a verb that has the flag.
      refuse_no_isolated_mode — the verb has no isolated mode at all. `--isolated` is declared
                                under `if name == "converge"` and NOWHERE else, so `diagnose`,
                                `audit`, `decompose`, `receipt` and `verify-rewrite` reach this
                                same seam without it. Naming it anyway would prescribe a step the
                                operator cannot take, and an instruction that cannot move the
                                state is the spiral, not a remedy.
      report_defect           — the run was ALREADY isolated. Isolation is what removes the shared
                                lock, so a refusal there is an engine defect rather than anything
                                the operator did; telling someone already using `--isolated` to
                                use `--isolated` is the same spiral from the other side.
      unknown_disposition     — Wesker named a state this build does not know. Report it verbatim
                                and prescribe NOTHING: engine and reader version separately, so a
                                newer engine can name a cause this reader has never reasoned
                                about, and inventing a remedy for it breaks "no unclassified
                                behaviour" exactly at the seam between the two.

    Precedence matters. An unknown disposition outranks everything, because every remedy below it
    is reasoned from a cause this build understands. `already_isolated` outranks
    `supports_isolated` because a verb can support the flag AND have used it.
    """
    if disposition not in LOCK_DISPOSITIONS:
        return "unknown_disposition"
    if disposition == "orphaned":
        return "retry_fresh_process"
    if already_isolated:
        return "report_defect"
    if not supports_isolated:
        return "refuse_no_isolated_mode"
    return "retry_isolated"


_LOCK_REFUSAL_LINES = {
    "retry_fresh_process": (
        "re-run the command. The lock is lost only in THIS process — a new one starts with a "
        "fresh one. If it recurs on every run, that is a defect worth reporting."
    ),
    "retry_isolated": (
        "re-run with `--isolated`: each mutation then gets its own process, and therefore "
        "its own lock, so this contention cannot recur."
    ),
    "refuse_no_isolated_mode": (
        "this command has no isolated mode, so there is no flag here that changes the "
        "outcome. `converge --isolated` is the path that does not share the lock."
    ),
    "report_defect": (
        "this run was ALREADY isolated, where each mutation holds its own lock — so this is "
        "an engine defect rather than something to work around. Please report it."
    ),
    "unknown_disposition": (
        "this build does not recognise that state, so it prescribes nothing rather than "
        "guess a remedy for a cause it has not reasoned about."
    ),
}


def _refuse_execution_lock(args: Any, exc: Any) -> int:
    """Render Wesker's execution-lock refusal — exit 3, because nothing was measured.

    3 rather than 2: the operator's world is not wrong and neither is their code. The engine
    could not take its own lock, so no mutant was evaluated and every count would describe an
    empty observation — which is what 3 means, and what converge already returns for a target
    that would not import.

    `supports_isolated` is read as the PRESENCE of the attribute, not as `args.command ==
    "converge"`. The parser adds `--isolated` under `if name == "converge"`, so testing the
    command name here would be a second copy of that condition, free to drift from it; asking
    whether the parsed namespace carries the flag cannot.
    """
    disposition = str(getattr(exc, "disposition", "") or "")
    route = lock_refusal_route(
        disposition,
        hasattr(args, "isolated"),
        bool(getattr(args, "isolated", False)),
    )
    detail = _LOCK_REFUSAL_LINES[route]
    if getattr(args, "json", False):
        return _emit_json(
            {
                "verdict": "REFUSED",
                "reason": "execution_lock_unavailable",
                "disposition": disposition or "unnamed",
                "route": route,
                "detail": detail,
            },
            _exit_for("execution_lock_unavailable"),
            ["execution_lock_unavailable"],
        )
    sys.stderr.write(
        f"  REFUSED: the engine could not take its execution lock ({disposition or 'unnamed'}), "
        f"so nothing was measured —\n           {detail}\n"
    )
    return _exit_for("execution_lock_unavailable")


# How long after the Python-level backstop the C-level one fires. The Python timer records the invocation
# and exits with the table's code; faulthandler's timer is kept as the LAST resort because its C thread fires
# even when a C extension holds the GIL, where no Python timer can run (and then the status is its own 1).
_C_BACKSTOP_MARGIN_S = 30.0


class _hang_watchdog:
    """Arm a PREEMPTIVE wall-clock backstop around a live-session run (#hang, B-exit).

    Two layers. FIRST a Python timer (a daemon thread) that, on expiry, dumps EVERY thread's stack (the
    diagnosis of WHERE it hung), records the invocation in the ledger (``on_fire``), and exits with the exit
    table's ``hang_backstop`` code — ``3``, the measurement cannot be trusted: re-run. It used to be
    faulthandler's ``_exit(1)`` alone, which read as a measured gap and left no ledger record (``finally``
    never runs under ``_exit``). THEN, ``_C_BACKSTOP_MARGIN_S`` later, ``faulthandler.dump_traceback_later``
    — a C-level timer thread that fires even when the main thread is DEADLOCKED inside a C extension that
    holds the GIL, which no Python timer can preempt. Cancelled on normal completion, so a fast run leaves
    no timer armed. The deadline is :func:`hang_watchdog_seconds` — a backstop sized never to fire on a
    legitimate run.

    The dump goes to a PRIVATE copy of stderr, duplicated before the live session starts.
    faulthandler writes to a raw descriptor, and a hung test that holds fd-level capture (pytest's
    ``capfd`` fixture, or its own ``dup2``) points fd 2 at a temporary file — so a dump written to fd
    2 lands there and is discarded. Measured 2026-10-25 through ``converge``: a hang in an ordinary
    test printed every thread's stack, while the same hang inside a ``capfd`` test exited 1 with
    nothing on stderr at all.
    """

    def __init__(self, seconds: float, on_fire: Callable[[], None] | None = None) -> None:
        self._seconds = seconds
        self._on_fire = on_fire
        self._armed = False
        self._stream: TextIO | None = None
        self._timer: Any = None

    def __enter__(self) -> _hang_watchdog:
        # `dump_traceback_later` writes to a file that must have a real ``fileno()``. Under pytest
        # capture (or any redirected stderr) it does not, so arming would raise — and a BACKSTOP must
        # never break the run it guards. Arm only when stderr is a real stream: the watchdog matters
        # in production (a terminal/pipe with an fd), not under a harness whose runs cannot hang.
        try:
            import faulthandler
            import threading

            stream = os.fdopen(os.dup(sys.stderr.fileno()), "w")
            self._stream = stream
            faulthandler.dump_traceback_later(self._seconds + _C_BACKSTOP_MARGIN_S, exit=True, file=stream)
            self._armed = True
            timer = threading.Timer(self._seconds, self._fire)
            timer.daemon = True
            timer.start()
            self._timer = timer
        # BLE001: a backstop degrades silently; it never fails the run
        except Exception:  # noqa: BLE001
            self._armed = False
            self._close_stream()
        return self

    def _fire(self) -> None:
        """The Python-level backstop: dump, record, and leave with the table's code (never returns)."""
        import faulthandler

        code = exit_code(["hang_backstop"])
        stream = self._stream
        try:
            if stream is not None:
                stream.write(
                    f"Timeout ({self._seconds:g}s hang backstop): the run made no end — every thread's stack "
                    f"follows; exit {code} (hang_backstop: the measurement cannot be trusted, re-run).\n"
                )
                stream.flush()
                faulthandler.dump_traceback(file=stream, all_threads=True)
                stream.flush()
            if self._on_fire is not None:
                self._on_fire()
        # BLE001: the backstop's own report must never stop it from ending the hung run
        except Exception:  # noqa: BLE001
            pass
        finally:
            os._exit(code)

    def __exit__(self, *exc: object) -> bool:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        if self._armed:
            import faulthandler

            faulthandler.cancel_dump_traceback_later()
        self._close_stream()
        return False

    def _close_stream(self) -> None:
        if self._stream is not None:
            self._stream.close()
            self._stream = None


def _run_live(args) -> int:
    """Run the command inside a LIVE pytest session, so profiling sees the REAL suite.

    Wesker's default discovery collects with ``--collect-only``, which tears the session
    down immediately — every fixture-taking test is then SKIPPED because its fixtures can
    no longer be supplied. For Detective that is not a speed issue but a correctness one:
    a mutant that only a fixture-taking test could kill is reported as a surviving
    behavioral gap, so the diagnosis claims a dimension is unspecified when the suite
    already pins it, and a warrant-classed test gets synthesised for behavior that was
    never unspecified. On a fixture-heavy target that is most of the suite (measured on
    Prism: 0 of 445 tests bound the old way, 445 the new way).

    ONE wrap upgrades everything underneath: ``Wesker.ci.run_with_live_suite`` publishes
    the live suite to Wesker's own discovery, so ``profile_function`` and ``suite_edit``
    keep calling ``discover_test_callables`` with unchanged signatures and simply receive
    real, runnable tests. The inversion of control is pytest's — the loop cannot be handed
    out and left open — which is exactly why it is wrapped here once rather than
    re-derived at each call site.

    ``purge`` runs no tests, so it never pays for a session. Degrading is LOUD: silently
    falling back to the weaker discovery is what makes a well-tested suite look
    under-specified.
    """
    root = getattr(args, "project_root", None)
    # `purge` runs no tests; `regime` READS the setup and must answer even when that setup is
    # what is broken — opening a live session to report that a live session cannot open would
    # be the one command guaranteed to fail exactly when it is needed.
    # `flag --style` is the style layer's use of the verb (§14.5): a judgment about a REGION, recorded
    # statically — it never profiles a mutant, so it never pays for a session. A `flag` with no mutant
    # id and no --style is malformed and refused inside `_run_flag` before any profile; it must not
    # open a session either.
    static_flag = getattr(args, "command", None) == "flag" and (
        getattr(args, "style", False) or getattr(args, "mutant_id", None) is None
    )
    if getattr(args, "command", None) in _STATIC_COMMANDS or not root or static_flag:
        return _run(args)
    context = _execution_context()
    if context.disposition == "wrong_interpreter":
        detail = _format_execution_refusal(context)
        if getattr(args, "json", False):
            return _emit_json(
                {
                    "verdict": "REFUSED",
                    "reason": "wrong_interpreter",
                    "active_environment": context.active_environment,
                    "executable": context.executable,
                    "detail": detail.strip(),
                },
                _exit_for("wrong_interpreter"),
                ["wrong_interpreter"],
            )
        sys.stderr.write(detail)
        return _exit_for("wrong_interpreter")
    # Resolve the testing regime BEFORE the session — the session is the expensive part, and
    # tracing a suite that cannot reach the target is the longest possible way to learn nothing.
    # Refuse rather than warn: a warning above a plausible report is read as a footnote, and the
    # report underneath says "0 tests cover this", which is exactly the sentence that sends
    # someone off to write a suite against a copy nobody runs.
    target_arg = getattr(args, "target", None)
    regime = None
    if target_arg:
        try:
            from .regime import resolve_regime

            regime = resolve_regime(root, _split_target(target_arg, root)[0])
            if regime.conflicts:
                # Refuse for BOTH channels, mirroring the wrong_interpreter / collection_errors
                # refusals above and below: a --json consumer that only got the human text (the
                # prior `not args.json` guard) fell through into the session and received a verdict
                # measured against the shadowed/colliding target — exactly the number this refusal
                # exists to withhold. The machine gets the same typed REFUSED the human gets.
                if getattr(args, "json", False):
                    return _emit_json(
                        {
                            "verdict": "REFUSED",
                            "reason": "regime_conflict",
                            "target": target_arg,
                            "module": getattr(regime, "module", None),
                            "detail": _format_conflicts(regime, target_arg).strip(),
                        },
                        _exit_for("regime_conflict"),
                        ["regime_conflict"],
                    )
                sys.stdout.write(_format_conflicts(regime, target_arg))
                return _exit_for("regime_conflict")
        # BLE001: a guard must never be what breaks the run. SystemExit is not an Exception, so a
        # deliberate exit from inside the guard still propagates without its own re-raise clause.
        except Exception:  # noqa: BLE001
            pass
    try:
        from Wesker.ci import run_with_live_suite
    except ImportError:  # older Wesker without the live-session seam
        return _run(args)

    try:
        from Wesker.engine import ExecutionLockUnavailable
    except ImportError:  # an engine whose execution lock is unbounded and cannot refuse

        class ExecutionLockUnavailable(Exception):  # type: ignore[no-redef]
            """Inert stand-in so the handler below is valid against an older engine.

            Guarded like the seam above, and for the same reason: the pair versions separately,
            and an unconditional import of a symbol a PUBLISHED Wesker does not have would not
            degrade — it would stop Detective importing at all. An engine without the bounded
            acquire never raises this, so the handler simply never fires there.
            """

            disposition = ""
            owner_tid = 0

    # The file under analysis, so the suite-global baseline is traced once for it
    # rather than re-derived per profiled function.
    targets: list[str] | None = None
    if target_arg:
        try:
            targets = [_split_target(target_arg, root)[0]]
        # BLE001: a command whose target isn't file::function
        except Exception:  # noqa: BLE001
            targets = None

    # The suite-global baseline is traced HERE, before `_run` — so this callback, not the one
    # `diagnose` gets, is what makes the first (and on a large suite, longest) phase visible.
    # Without it the live path is silent at 100% CPU until the first mutant, which is the whole
    # "looks hung" failure one layer further up than it looked.
    label = _split_target(target_arg, root)[1] if target_arg else "baseline"

    # Collect only the test files that could execute the target's lines. The session baseline
    # traces EVERYTHING it collects, before a single mutant runs, so an unscoped collection
    # makes the cost scale with the SUITE rather than the function: measured on Regenesis,
    # 2134 test functions traced for one 13-line function, of which 1928 are in modules that
    # cannot import the target even transitively. `paths` is pytest's own collection argument,
    # so the scoping happens before anything is imported, not after everything is traced.
    # `None` (analysis unsure, or no target) collects everything — byte-identical to before.
    paths = _reachable_paths(
        root,
        targets,
        target_module=regime.module if regime is not None else None,
        import_roots=regime.suite_path if regime is not None else (),
        # Bound the collection to pytest's declared testpaths: the authoritative fix for a repo-walk
        # admitting an installed dependency's suite (ARC: 736 `.venv312` test_*.py). Empty when
        # undeclared, which leaves today's whole-tree behaviour untouched.
        testpaths=regime.testpaths if regime is not None else (),
    ).paths
    # `--trace-budget` / `--trace-session-budget` bound the pass that traces the whole suite, and
    # on the live path that pass runs HERE — inside the seam — not in `profile`. Sent only to
    # `profile`, they reached the per-function baseline the live path never uses, so raising them
    # changed nothing and the phase stayed capped at the engine's default: a documented opt-out
    # that could not reach the thing it opts out of.
    diagnostic: dict[str, Any] = {}
    # Call the seam ONCE. The previous `except TypeError` ladder feature-detected an older Wesker
    # by RE-RUNNING the body — but `_run(args)` writes tests, and an ordinary TypeError raised
    # INSIDE it (not a signature mismatch) was indistinguishable from an old signature, so the
    # body replayed up to three times, repeating its writes. The published Detective/Wesker pair is
    # version-pinned to a matched seam (pyproject floor + uv.lock), so a signature mismatch is a
    # broken install that must fail LOUDLY here rather than be silently retried; the `ImportError`
    # above still degrades a MISSING seam. An internal TypeError now propagates on the first call.
    # Preemptive backstop: the in-process live session runs arbitrary consumer tests, and one that
    # blocks OUTSIDE the interpreter cannot be stopped by the cooperative trace budgets (they check
    # between steps the stuck main thread never reaches). The wall-clock watchdog fires regardless and
    # dumps stacks, so a deadlock fails LOUD and bounded instead of hanging (see the converge-hang
    # investigation). Sized never to fire on a real run.
    # The watchdog above is the LAST resort — sized never to fire on a legitimate run, so it ends
    # an undiagnosed hang after ~70 minutes. This handler is the diagnosed one: the engine now
    # bounds its own execution lock and names WHY it could not take it, so that case refuses in
    # seconds with a remedy instead of waiting out the backstop. The two are layered, not
    # alternatives — the watchdog still covers every hang nobody has traced yet.
    try:
        with _hang_watchdog(
            hang_watchdog_seconds(_trace_session_budget(args)),
            on_fire=lambda: _record_invocation(
                args,
                exit_code(["hang_backstop"]),
                "hang_backstop",
                getattr(args, "_started", time.monotonic()),
            ),
        ):
            code = run_with_live_suite(
                root,
                lambda: _run(args),
                target_files=targets,
                paths=paths,
                trace_progress=_stream_trace_progress(label),
                trace_budget_s=_trace_budget(args),
                trace_session_budget_s=_trace_session_budget(args),
                diagnostic=diagnostic,
            )
    except ExecutionLockUnavailable as exc:
        return _refuse_execution_lock(args, exc)
    if code is None:
        sys.stderr.write(_format_session_warning(diagnostic, project_root=root))
        reason = str(diagnostic.get("reason", "") or "")
        # REFUSE the legacy fallback on a collection ERROR (#66). `empty_collection` — the project
        # genuinely has no test for this target — legitimately falls through to a from-scratch
        # measurement; converge exists for exactly that. But `collection_errors` means tests EXIST
        # and could not be collected: a conftest/config that failed to LOAD, typically a missing
        # dependency named in the warning above. Measuring against the zero tests that survived that
        # failure and printing "0 pinned · converge from scratch" is the misdirection this issue
        # closes — the fix is to repair the environment, not to author a suite. So nothing is
        # measured and the command exits non-zero, and a `--json` caller gets a typed refusal.
        if reason == "collection_errors":
            if getattr(args, "json", False):
                return _emit_json(
                    {
                        "verdict": "REFUSED",
                        "reason": "collection_errors",
                        "detail": "suite could not be collected — nothing measured; fix and re-run",
                    },
                    _exit_for("collection_errors"),
                    ["collection_errors"],
                )
            sys.stderr.write(
                "  REFUSED: the suite could not be collected, so nothing was measured — "
                "fix the error above and re-run.\n"
            )
            return _exit_for("collection_errors")
        # CARRY THE REASON PAST THE FALLBACK. This warning used to be the only trace that the
        # suite never ran: `diagnostic` is a local, `_run` takes only `args`, and the renderer
        # far below therefore re-derived a narrower proxy and told the reader to pass `--input`
        # into a suite that collects nothing. `args` is the thread that already reaches every
        # command, so the measured cause travels with it instead of dying at this line.
        args.session_reason = reason
        return _run(args)
    sys.stderr.write(_format_uncollected(diagnostic, paths, root))
    return code


def _format_uncollected(diagnostic: dict[str, Any], paths: list[str] | None, root: str) -> str:
    """Name the reachable test files that never collected — "" when none did.

    The session SURVIVING a collection error is what `--continue-on-collection-errors` bought,
    and unreported it is a downgrade dressed as a fix: one broken import used to zero the
    collection and fire a loud warning, and now 41 of 44 files bind while the 3 holding the
    target's tests are dropped in silence, under a confident `0 pinned`. Measured on
    TailChasingFixer, whose 11 stale imports are an ordinary amount of drift. A file that never
    collected contributes no tests, so every mutant its tests would have killed reads as an
    unpinned behaviour — and a caller acting on that writes tests for behaviour already pinned.

    REACHABLE errors only, which is the whole reason this is Detective's job and not Wesker's.
    Most collection errors are in files that could never execute the target: real, and noise
    here. `_reachable_paths` already computed the set that could, and an error inside THAT set is
    the only kind that can cost a kill. Warning about the rest would train a reader to ignore the
    warning — which is how the loud-degrade discipline dies.

    Advisory, on stderr, and NOT a refusal: unlike a shadowed target, the measurement is still
    honest about what it measured, and a partial floor is the normal state of a drifted repo. It
    reads as a footnote to a number, which is exactly its weight — the number may be low because
    of this. Silence would let it read as a finding.
    """
    errors = diagnostic.get("errors") or []
    if not errors:
        return ""
    reachable = {os.path.abspath(p) for p in paths} if paths else None
    hits = [
        nodeid
        for nodeid, _ in errors
        # nodeid for a module-level collection failure IS the rootdir-relative path. `paths=None`
        # means the analysis declined to scope, so every collected file was reachable-by-default
        # and every error is a candidate — the same "any doubt, include it" rule that produced it.
        if reachable is None or os.path.abspath(os.path.join(root, str(nodeid).split("::")[0])) in reachable
    ]
    if not hits:
        return ""
    shown = "\n".join(f"           {n}" for n in hits[:3])
    more = f"\n           … and {len(hits) - 3} more" if len(hits) > 3 else ""
    return (
        f"WARNING: {len(hits)} test file(s) that could reach this target FAILED TO COLLECT, so\n"
        f"         their tests never ran. Behaviour they pin will read as unpinned below.\n"
        f"{shown}{more}\n"
        f"         Fix the import(s), or re-run once they collect, before trusting a gap.\n"
    )


# Config-option / import signatures that name the pytest PLUGIN a `--strict-config` repo needs. Such
# a repo carries the plugin's ini option (`asyncio_default_fixture_loop_scope`) or marker, and pytest
# refuses the WHOLE config when the plugin is absent — so NOTHING collects and "install the
# dependencies" is too vague to act on. Conservative: only unambiguous signatures. Found dogfooding
# structlog (needs pytest-asyncio for its config to load at all).
_PLUGIN_SIGNATURES: tuple[tuple[str, str], ...] = (
    ("asyncio", "pytest-asyncio"),
    ("django_settings", "pytest-django"),
    ("django settings", "pytest-django"),
    ("trio", "pytest-trio"),
    ("tornado", "pytest-tornado"),
    ("twisted", "pytest-twisted"),
    ("codspeed", "pytest-codspeed"),
    ("benchmark", "pytest-benchmark"),
    ("playwright", "pytest-playwright"),
)


def plugin_hint(blob: str) -> str:
    """The specific package a pytest config/collection error says is missing (#, pure — pinned).

    ``no module named 'X'`` names X directly (the general case); otherwise a known config-option or
    marker signature names its plugin (`asyncio_*` -> ``pytest-asyncio``). ``""`` when nothing is
    recognised, so the caller keeps the generic "install the project's dependencies" guidance rather
    than guess. A ``--strict-config`` repo refuses its WHOLE config when a plugin it declares an ini
    option for is absent, so this is what turns "install something" into "install THIS".
    """
    low = blob.lower()
    marker = "no module named "
    if marker in low:
        rest = low.split(marker, 1)[1].lstrip(" '\"")
        mod = ""
        for ch in rest:
            if ch.isalnum() or ch in "._-":
                mod += ch
            else:
                break
        if mod:
            return mod.split(".")[0].replace("_", "-")
    for needle, plugin in _PLUGIN_SIGNATURES:
        if needle in low:
            return plugin
    return ""


PLUGIN_UNNAMED = "unnamed"
PLUGIN_ABSENT = "absent"
PLUGIN_PRESENT = "present"


def plugin_presence(plugin: str, installed_here: bool) -> str:
    """Is the package a pytest error names actually ABSENT where the live suite runs (EP-E2, pure — pinned)?

    `plugin_hint` names the package a config/collection error points at, and the warning then said
    "Install that plugin in this exact interpreter". That premise — absent — was never checked.
    Measured 2026-09-26: with `pytest-asyncio` 1.4.0 installed, its own configure hook warned, the
    project's `filterwarnings = ["error"]` made that fatal, and Detective told the reader to install
    the plugin that was already installed and was the one raising. A false cause is worse than
    silence (COMMUNICATING_DETERMINISM §3.1): the reader repeats an install that changes nothing, and
    stops reading the error lines printed just above, which are where the cause is.

      "unnamed"  the error names no package: nothing to install or to point at; the generic hint stands.
      "absent"   named, and not installed in this interpreter: installing it is the remedy.
      "present"  named, and installed here: it is NOT missing. The failure is the installed package's
                 own, and the error lines are where its cause is.
    """
    if not plugin:
        return PLUGIN_UNNAMED
    return PLUGIN_PRESENT if installed_here else PLUGIN_ABSENT


def _installed_here(package: str) -> bool:
    """Whether ``package`` is installed in THIS interpreter, the one that runs the live suite
    in-process (EP-E2). The distribution name first, then its import name, since `plugin_hint`
    returns a module name for a `no module named` error. Never raises: a failed probe reads as not
    installed, which keeps the old advice rather than inventing a new cause."""
    import importlib.metadata
    import importlib.util

    try:
        importlib.metadata.version(package)
        return True
    except importlib.metadata.PackageNotFoundError:
        pass
    # BLE001: find_spec raises on a name that is not a valid module path; "not found" is the answer
    try:
        return importlib.util.find_spec(package.replace("-", "_")) is not None
    except Exception:  # noqa: BLE001
        return False


def install_extra_target(extras: list[str]) -> str:
    """Which ``.[extra]`` a missing-dependency install command should name (pure — pinned).

    The advice installs the project into the interpreter that runs the suite, so the extra it
    names must be DECLARED in that project or the copied command errors — a project with a
    ``dev`` extra but no ``test`` extra (the common case, e.g. ARC_AGI_3) breaks on a guessed
    ``.[test]``. Chosen from what the pyproject ACTUALLY declares, not from a convention:

      a test-ish extra ('test'/'tests'/'testing') is declared -> ".[<that exact name>]"
      else a dev-ish extra ('dev'/'develop'/'development')     -> ".[<that exact name>]"
      else (no test/dev extra, or none declared)               -> "."  (bare — core deps only)
    """
    by_lower = {e.lower(): e for e in extras}
    for cand in ("test", "tests", "testing"):
        if cand in by_lower:
            return f".[{by_lower[cand]}]"
    for cand in ("dev", "develop", "development"):
        if cand in by_lower:
            return f".[{by_lower[cand]}]"
    return "."


def _declared_extras(project_root: str | None) -> list[str]:
    """The ``[project.optional-dependencies]`` extra names in the project's pyproject.toml, or
    ``[]`` when there is no readable/parseable pyproject — the advice then falls back to a bare
    ``-e .`` rather than naming an extra that may not exist.
    """
    if not project_root:
        return []
    try:
        import tomllib

        with open(os.path.join(project_root, "pyproject.toml"), "rb") as fh:
            data = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return []
    project = data.get("project", {})
    opt = project.get("optional-dependencies", {}) if isinstance(project, dict) else {}
    return list(opt) if isinstance(opt, dict) else []


def _ready_venv(project_root: str | None, module: str) -> str | None:
    """A sibling virtualenv under ``project_root`` that can ALREADY run detective's live suite for
    this target — it has the missing ``module``, pytest, AND a ``detective`` console script — or
    ``None``.

    Requiring all three is the point. A runtime-only venv that has the module but not pytest or
    detective CANNOT run the suite, so recommending it would send the user in a circle — the exact
    bug the ARC_AGI_3 end-to-end run caught: ``.venv`` had ``arc_agi`` but no pytest/detective, while
    ``.venv312`` had all three. This lets the advice say "run detective from ``.venv312`` — the deps
    are already there" instead of telling the user to install into detective's OWN interpreter (the
    accurate fix when detective was invoked from outside the project's environment). Filesystem check
    only, never a subprocess, so it cannot hang a session that is already failing.
    """
    if not project_root or not module:
        return None
    import glob

    mod_dir = module.replace("-", "_").split(".")[0]
    candidates = glob.glob(os.path.join(project_root, ".venv*")) + glob.glob(
        os.path.join(project_root, "venv")
    )
    for venv in sorted(candidates):
        if not os.path.isfile(os.path.join(venv, "bin", "python")):
            continue
        if not os.path.isfile(os.path.join(venv, "bin", "detective")):
            continue  # we recommend `<venv>/bin/detective` — it must actually be runnable there
        for site in glob.glob(os.path.join(venv, "lib", "python*", "site-packages")):
            has_module = os.path.isdir(os.path.join(site, mod_dir)) or os.path.isfile(
                os.path.join(site, mod_dir + ".py")
            )
            if has_module and os.path.isdir(os.path.join(site, "pytest")):
                return venv
    return None


def _format_session_warning(diagnostic: dict[str, Any], project_root: str | None = None) -> str:
    """Render the "no live pytest session" fallback warning with the actual reason.

    Wesker's ``run_in_session`` populates ``diagnostic["reason"]`` with one of
    ``pytest_missing`` / ``collection_errors`` / ``empty_collection`` /
    ``pytest_crashed`` (or leaves it empty on older Wesker). The old catch-all
    "pytest missing, or collection failed" sent users chasing the wrong fix
    for hours when the true cause was a duplicate ``conftest`` importable name
    in a ``mutants/`` shadow tree. This surfaces the actual reason and, for
    collection errors, shows the first three failing nodeids with the fix hint.
    """
    reason = diagnostic.get("reason", "unknown")
    if reason == "pytest_missing":
        have_venv = _ready_venv(project_root, "pytest")
        if have_venv:
            return (
                "WARNING: pytest is not importable in the interpreter that runs the live suite,\n"
                f"         but it IS installed in `{have_venv}`. Run detective from THAT environment\n"
                f"         (e.g. `{have_venv}/bin/detective …`) rather than this interpreter.\n"
            )
        install = shlex.join(["uv", "pip", "install", "--python", sys.executable, "pytest"])
        return (
            "WARNING: pytest is not importable in the interpreter that runs the live suite.\n"
            f"         Install it in that exact interpreter: `{install}`.\n"
        )
    if reason == "collection_errors":
        errors = diagnostic.get("errors", [])
        header = (
            f"WARNING: pytest collection failed with {len(errors)} error(s); the live suite\n"
            "         could not start. Fixture-taking tests cannot run, so surviving DOF\n"
            "         may be overstated. First failures:\n"
        )
        lines = []
        for nodeid, detail in errors[:3]:
            first_line = marked_cut(detail.strip().splitlines()[0], 200) if detail.strip() else "(no detail)"
            lines.append(f"           · {nodeid}: {first_line}\n")
        tail = ""
        if len(errors) > 3:
            tail = f"           ... and {len(errors) - 3} more.\n"
        # A conftest/config that failed to IMPORT (a missing dependency) is fixed by INSTALLING the
        # project, not by pruning testpaths — pointing there sends the user chasing the wrong thing
        # for hours (#66). Detect the import signature and give the accurate remedy.
        blob = " ".join(f"{n} {d}" for n, d in errors).lower()
        pkg = plugin_hint(blob)
        # Named is not missing (EP-E2): ask this interpreter before telling anyone to install.
        presence = plugin_presence(pkg, _installed_here(pkg) if pkg else False)
        is_import = any(s in blob for s in ("modulenotfound", "importerror", "no module named"))
        if is_import:
            # (usability, ARC_AGI_3 repro) If the missing module ALREADY lives in a sibling venv,
            # the fix is to run detective from THAT interpreter, not to install into this one — the
            # accurate remedy when detective was invoked from outside the project's environment.
            have_venv = _ready_venv(project_root, pkg) if pkg else None
            if have_venv:
                hint = (
                    "         This is an IMPORT failure loading a conftest/config. The missing\n"
                    f"         module is ALREADY installed in `{have_venv}`, but detective is running\n"
                    "         under a DIFFERENT interpreter. Re-run detective from that environment\n"
                    f"         (e.g. `{have_venv}/bin/detective …`) — nothing needs installing.\n"
                )
            else:
                # Name the project's ACTUAL declared extra, not a guessed `.[test]` that may not
                # exist (a project with a `dev` extra but no `test` extra breaks the copied command).
                target = install_extra_target(_declared_extras(project_root))
                install_project = shlex.join(
                    ["uv", "pip", "install", "--python", sys.executable, "-e", target]
                )
                hint = (
                    "         This is an IMPORT failure loading a conftest/config, not a discovery\n"
                    "         problem: install the project's dependencies in this exact interpreter\n"
                    f"         (`{install_project}`), then re-run. Adjusting `testpaths` will not\n"
                    "         fix it.\n"
                )
                # Turn "install something" into "install THIS": a --strict-config repo refuses its
                # whole config when a plugin it declares an ini option for is absent, so name it.
                if presence == PLUGIN_ABSENT:
                    install_plugin = shlex.join(["uv", "pip", "install", "--python", sys.executable, pkg])
                    hint += (
                        f"         Likely missing: `{pkg}` — `{install_plugin}` (or install the\n"
                        "         project's declared extra), then re-run.\n"
                    )
                elif presence == PLUGIN_PRESENT:
                    hint += (
                        f"         Named: `{pkg}`, which IS installed in this interpreter — the import\n"
                        "         fails inside it or its dependencies, not for want of it. The failures\n"
                        "         above are where the cause is.\n"
                    )
        elif presence == PLUGIN_ABSENT:
            install_plugin = shlex.join(["uv", "pip", "install", "--python", sys.executable, pkg])
            hint = (
                f"         Pytest rejected a config/marker owned by `{pkg}`. Install that plugin\n"
                f"         in this exact interpreter: `{install_plugin}`, then re-run.\n"
            )
        elif presence == PLUGIN_PRESENT:
            hint = (
                f"         Pytest rejected a config/marker owned by `{pkg}`, and `{pkg}` IS installed\n"
                "         in this interpreter — it is not missing, and installing it again changes\n"
                "         nothing. The failures above are the installed plugin's own.\n"
            )
        else:
            hint = (
                '         Common fix: set `[tool.pytest.ini_options] testpaths = ["tests"]`\n'
                "         in pyproject.toml to exclude generated / mutants / shadow trees.\n"
            )
        return header + "".join(lines) + tail + hint
    if reason == "empty_collection":
        return (
            "WARNING: pytest collected no tests — the live suite has nothing to run.\n"
            "         Check `testpaths` / conftest / discovery patterns.\n"
        )
    if reason == "pytest_crashed":
        return (
            "WARNING: pytest raised an unexpected exception during collection.\n"
            "         Falling back to collect-only discovery; fixture-taking tests cannot run.\n"
        )
    # `unknown` covers older Wesker without diagnostic support: keep the original
    # legacy message so the fallback still tells the user what happened.
    return (
        "WARNING: no live pytest session (pytest missing, or collection failed /\n"
        "         collected nothing). Falling back to collect-only discovery:\n"
        "         fixture-taking tests cannot run, so surviving DOF may be overstated.\n"
    )


def _format_rewrite(r) -> str:
    """The rewrite-verification report (issue #37): verdict first, then the evidence behind it."""
    icon = {
        "PRESERVED": "✓",
        "CHANGED": "✗",
        "UNREVIEWED": "⚠",
        "ABSTAIN": "⚠",
        "STALE_RECEIPT": "·",
        "INVALID_RECEIPT": "✗",
        "POLICY_MOVED": "⚠",
    }
    from .rewrite import verify_rewrite_note_shown, verify_rewrite_replay_row_shown

    lines = [_RULE, f"{r.function} — verify-rewrite: {icon.get(r.verdict, '·')} {r.verdict}", ""]
    # Only describe a replay that actually RAN: an early-return verdict (STALE_RECEIPT / BASIS_MOVED /
    # INVALID_RECEIPT) never replays, so the unconditional row read "ran skipped on the rewritten
    # source" — a replay that did not happen, over a rewritten source that does not exist (#C).
    if verify_rewrite_replay_row_shown(r.proof_replayed) == "ran":
        lines.append(
            _row("· proof replay", f"the original suite ran {r.proof_replayed} on the rewritten source")
        )
    if r.new_dimensions:
        lines.append(
            _row("⚠ new dimensions", f"{len(r.new_dimensions)} behaviour(s) the original proof never covered")
        )
    # The old-vs-new differences are the load-bearing evidence — a proven behaviour change at a
    # concrete input, not "no witness found". Show them (deduped, capped); full set in --json.
    if r.differences:
        lines.append(_row("✗ old ≠ new", f"{len(r.differences)} input(s) where the implementations disagree"))
        for d in r.differences[:6]:
            lines.append(_row("", d))
        if len(r.differences) > 6:
            lines.append(_row("", f"(+{len(r.differences) - 6} more — all in --json)"))
    if r.abstentions:
        lines.append(_row("· abstained", f"{len(r.abstentions)} input(s) could not be safely compared"))
        # Named, not only counted (B-classes): a candidate-equivalent or a crash-class mutant withholds
        # PRESERVED because no value of it is pinned, and the reader needs WHICH to pin or flag.
        for item in r.abstentions[:6]:
            lines.append(_row("", item))
        if len(r.abstentions) > 6:
            lines.append(_row("", f"(+{len(r.abstentions) - 6} more — all in --json)"))
    lines.append("")
    verdict_msg = {
        "PRESERVED": (
            "DONE:  behaviour preserved — the rewrite passes the original obligations, adds no new\n"
            "       dimension, and matches old-vs-new at every tested input."
        ),
        "CHANGED": (
            "STOP.  behaviour CHANGED — an original obligation failed, or old and new disagree at\n"
            "       some input. This is not a behaviour-preserving rewrite."
        ),
        "UNREVIEWED": (
            "STOP.  the rewrite adds behaviour the original proof never reviewed. Converge and review\n"
            "       the new dimension(s), or narrow the rewrite — do not assume preservation."
        ),
        "ABSTAIN": (
            "STOP.  old vs new could not be compared at every point — treat as unproven; review by hand."
        ),
        # An ABSTAIN whose cause is the baseline's unasked argument-order questions gets its OWN
        # advice, because the generic line above ends in "review by hand" and the `exit 3` contract
        # says "re-run" — and re-running is futile here: the budget withholds identically every
        # time. A remedy that cannot work is the defect this verdict exists to report, one layer up.
        "ABSTAIN:baseline_order_withheld": (
            "STOP.  UNVERIFIED — the baseline never asked some argument-order questions (a\n"
            "       per-call-site budget), so preservation cannot be established over them. This is\n"
            "       not a failure and re-running will not change it: supply a distinguishing\n"
            "       --input and re-take the receipt, or narrow the call's interface."
        ),
        "ABSTAIN:order_census_unavailable": (
            "STOP.  UNVERIFIED — the baseline's engine could not report whether argument-order\n"
            "       questions were withheld. That is unknown, not zero, so preservation cannot rest\n"
            "       on it. Re-take the receipt under an engine that reports the census."
        ),
        "ABSTAIN:unrecorded": (
            "STOP.  UNVERIFIED — this receipt predates argument-order budget recording, so what it\n"
            "       left unasked is unknown. Re-take the receipt to establish it."
        ),
        # An ABSTAIN decided by the RECEIPT (`receipt_baseline_standing`, #114) never compared old with
        # new at all, so the generic line's "could not be compared at every point" names a cause that
        # did not happen. Each states its own remedy; the failing floor's says that re-running cannot
        # help, because converge stops at the same floor every time.
        "ABSTAIN:receipt_floor_failing": (
            "STOP.  NO BASELINE — the receipt was taken while a test that reaches this function failed\n"
            "       on current code, so there is no green proof to preserve. Re-running will not change\n"
            "       this: fix the failing test or the code, converge until it completes, re-take the\n"
            "       receipt, then verify the rewrite again."
        ),
        "ABSTAIN:receipt_incomplete": (
            "STOP.  NO BASELINE — the receipt's original was not completely pinned, so its obligations\n"
            "       do not cover the function. Converge the original until it completes, re-take the\n"
            "       receipt, then verify the rewrite again."
        ),
        "ABSTAIN:receipt_proof_not_passed": (
            "STOP.  NO BASELINE — the receipt's proof suite did not verify green under pytest when it\n"
            "       was taken, so replaying it proves nothing. Make it pass on the original, re-take the\n"
            "       receipt, then verify the rewrite again."
        ),
        "ABSTAIN:receipt_unfrozen": (
            "STOP.  NO BASELINE — this older receipt froze no proof basis, so the files it names may\n"
            "       have changed unseen. Re-take the receipt, then verify the rewrite again."
        ),
        "ABSTAIN:receipt_policy_unestablished": (
            "STOP.  NO BASELINE — the receipt records no mutation policy, or this engine publishes\n"
            "       none, so which questions it answered cannot be established. Re-take the receipt\n"
            "       under an engine that publishes its policy, then verify the rewrite again."
        ),
        # (#93) An ABSTAIN decided by survivor classification not running on the REWRITTEN source: three
        # causes with different remedies, which one sentence ("could not run") used to merge.
        "ABSTAIN:classification_unavailable": (
            "STOP.  UNPROVEN — survivor classification produced no report on the rewritten source, so\n"
            "       no new behaviour could be looked for. Re-run; if it repeats, the classifier itself\n"
            "       failed on this source and no change to the receipt will help."
        ),
        "ABSTAIN:classification_load_failed": (
            "STOP.  UNPROVEN — the rewritten source could not be loaded for classification. Re-running\n"
            "       will not change it: fix the import or syntax error, or the environment the rewrite\n"
            "       needs, then verify the rewrite again."
        ),
        "ABSTAIN:classification_invalid_measurement": (
            "STOP.  UNPROVEN — the classification measurement on the rewritten source was not valid\n"
            "       (cut, or its harvest not contained), though the source itself loaded. Re-run it;\n"
            "       nothing needs fixing first."
        ),
        "STALE_RECEIPT": (
            "DONE:  nothing was rewritten — the current source is identical to the receipt's original."
        ),
        "INVALID_RECEIPT": (
            "STOP.  this receipt does not apply to the requested target — wrong function, or a\n"
            "       corrupt/foreign receipt. No preservation claim was made; see the reason below."
        ),
        "POLICY_MOVED": (
            "STOP.  this receipt was measured under a different mutation policy than this engine\n"
            "       asks — its completeness does not transfer across that gap. Re-take the receipt\n"
            "       against the current policy, then verify the rewrite again."
        ),
    }
    # A cause-keyed message wins when the verdict carries one, so an ABSTAIN names the remedy that
    # actually applies rather than the generic "review by hand".
    _reason = getattr(r, "reason", "")
    lines.append(
        verdict_msg.get(f"{r.verdict}:{_reason}" if _reason else r.verdict, "")
        or verdict_msg.get(r.verdict, "")
    )
    # The note stays in the data (--json carries it), but suppress the rendered line when the verdict
    # message already states it — STALE_RECEIPT set both, printing the same fact twice (#C).
    if r.note and verify_rewrite_note_shown(r.verdict) == "show":
        lines.append(f"       {r.note}")
    return "\n".join(lines)


def _run_decompose(args, file, function) -> int:
    from .decompose_apply import apply_decomposition, decompose_exit, decompose_outcome

    supplied = (
        _parse_supplied_inputs(args.input, _target_ns(file, function, args.project_root))
        if getattr(args, "input", None)
        else None
    )
    result = apply_decomposition(
        file,
        function,
        args.project_root,
        write=args.apply,
        supplied_inputs=supplied,
        deadline_s=args.deadline,
        two_sign=getattr(args, "two_sign", False),
        # decompose's work IS a converge plus a trial-apply per candidate — the slowest
        # command in the CLI, and until now the only one that printed nothing while it ran.
        notify=None if args.json else _notify_stderr,
    )
    _facts = {
        "apply_requested": bool(args.apply),
        "applied": len(result.applied),
        "proof_complete": result.proof is not None and result.proof.functionally_complete,
        "budget_exhausted": result.budget_exhausted,
        "unsafe": len(result.unsafe_blocks),
    }
    # THE EXIT (B-exit): the named outcome is the verb's own cause; under `--apply` (a gating verb) the
    # PROOF's run-level causes join it — a stale or cut proof (3), a module that will not import (2), a
    # failing floor (1) — and the table picks. The proof's gaps are not added: `preservation_unproven`
    # already speaks for them. A dry run is advisory and names only its outcome.
    outcome = decompose_outcome(**_facts)
    causes = [outcome]
    status = decompose_exit(**_facts)  # the outcome's own code; the proof's causes below may outrank it
    if args.apply and getattr(result, "proof", None) is not None:
        proof = result.proof
        verification = proof.verification
        causes += converge_exit_causes(
            bool(proof.stale_target),
            bool(proof.admits_certificate),
            list(proof.validity_cut_reasons),
            bool(proof.floor_failing_tests),
            verification is not None and not verification.ok,
            [],
        )
        causes = list(dict.fromkeys(causes))
        status = exit_code(causes)
    # W1. Six structural endings over three exit codes, so `exit` alone cannot say WHICH one. Decompose
    # is also the slowest command here, which makes a repeat of the wrong one the most expensive spiral in
    # the CLI to sit inside unknowingly.
    observe("outcome", "decompose", outcome)
    if args.json:
        return _emit_json(asdict(result), status, causes)
    text = _format_decompose(result, args.apply, args.target, args.project_root, UniverseOptions.of(args))
    # Persist the full outcome — especially a REFUSAL, which otherwise leaves no
    # artifact and can only be re-diagnosed by re-running the slowest command here.
    #
    # The FILE is the full artifact and the terminal stays minimal — the split
    # converge already makes (`_format_converge_terse` to the screen, the complete
    # `_format_converge` to disk). Decompose printed and persisted the SAME string,
    # so "full report" named a byte-identical copy of what the reader had just
    # scrolled past, and the one command that promises more delivered less. The
    # proof run is where the detail lives: per-pass, every survivor, the generated
    # source. Absent on a refusal that never got to converge, and then the outcome
    # text is genuinely all there is.
    detail = text
    if getattr(result, "proof", None) is not None:
        detail = "\n".join(
            [
                text,
                "",
                _RULE,
                "PROOF RUN — the converge this decomposition was validated against",
                _RULE,
                _format_converge(result.proof, show_tests=True, two_sign=getattr(args, "two_sign", False)),
            ]
        )
    rel = _write_converge_report(args.project_root, function, detail, prefix="decompose")
    if rel:
        _notify_stderr(f"full report: {rel}")
    print("\n".join(page_at_exit(text.split("\n"), status, causes)))
    # The table's code over the outcome and the proof's causes (B-exit): a CUT proof re-runs (3); an
    # `--apply` whose proof could not establish preservation is the reader's to supply (1), and one blocked
    # by an unsafe block a determined refusal (1); an applied extraction or a dry-run proposal is 0, named.
    return status


# How many survivors a write-refused group names on the terse page before it discloses the rest.
_WRITE_REFUSED_NAMED = 6


def _survivor_rows(label: str, named: list[tuple[str, str]], indent: str = "") -> list[str]:
    """``id  change`` rows for named survivors, the first under ``label``, cut at `_WRITE_REFUSED_NAMED`
    with the cut said: a list that stops with no marker reads as the whole list (`_first_n`)."""
    rows = [
        _row(label if i == 0 else "", f"{indent}{mid}  {change}")
        for i, (mid, change) in enumerate(named[:_WRITE_REFUSED_NAMED])
    ]
    if len(named) > _WRITE_REFUSED_NAMED:
        rows.append(_row("", f"{indent}(+{len(named) - _WRITE_REFUSED_NAMED} more — --json names every one)"))
    return rows


# What each `equivalence.BLOCKED_CAUSES` code means for the reader, one sentence each (Detective#80). The
# remedies differ, so no two causes share a sentence; a write or effect that was refused has its own rows
# (`_write_refused_rows`) and is not repeated here.
_BLOCKED_CAUSE_SENTENCES: dict[str, str] = {
    "wall-undetermined": (
        "a call reached its wall-clock bound before it returned; that bounds liveness and is no "
        "verdict, so a quieter machine or a larger --deadline can settle it"
    ),
    "uncopyable-input": (
        "an input could not be copied to be run twice (a generator, a handle, a single-use object); "
        "supply one that can be built fresh with --input"
    ),
    "truncated-iterator": (
        "both sides agree on an iterator only as far as it was read; a longer look could still differ, "
        "so it is not called equivalent. A test that consumes the iterator pins it"
    ),
    "payload-missing": (
        "the outcomes differ but the observation that would show it did not survive, so no witness can "
        "be shown; re-run, or pin the behaviour with a test of your own"
    ),
    "deadline-exhausted": (
        "the aggregate --deadline ran out before the search reached them; a larger --deadline lets it run"
    ),
}


def blocked_cause_groups(causes: tuple[tuple[str, str], ...]) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """The unclassified survivors grouped by WHY, in `BLOCKED_CAUSES` order (Detective#80, pure — pinned).

    ``causes`` is `(mutant_id, cause)` per survivor. A refused write or effect is left out: its own rows
    name it and its repair. A cause this version does not name is kept, after the named ones, under its
    own code (a page must not drop a cause because it cannot word it)."""
    from .equivalence import BLOCKED_CAUSES, BLOCKED_EFFECT, BLOCKED_WRITE

    grouped: dict[str, list[str]] = {}
    for mutant_id, cause in causes:
        if cause in (BLOCKED_WRITE, BLOCKED_EFFECT):
            continue
        grouped.setdefault(cause, []).append(mutant_id)
    order = [c for c in BLOCKED_CAUSES if c in grouped] + sorted(
        c for c in grouped if c not in BLOCKED_CAUSES
    )
    return tuple((c, tuple(grouped[c])) for c in order)


def _blocked_cause_rows(causes: tuple[tuple[str, str], ...]) -> list[str]:
    """The continuation rows under ``⚠ unclassified`` that say WHY the search could not run, one per
    cause with its own sentence (Detective#80). One renderer for audit and converge."""
    rows: list[str] = []
    for cause, ids in blocked_cause_groups(causes):
        sentence = _BLOCKED_CAUSE_SENTENCES.get(cause, f"the search was blocked ({cause})")
        rows.append(_row("", f"{len(ids)} {cause}: {sentence}"))
        rows.append(_row("", f"  ({', '.join(ids)})"))
    return rows


def _write_refused_rows(survivors: tuple[tuple[str, str, str, str, str], ...]) -> list[str]:
    """The continuation rows under ``⚠ unclassified`` naming the survivors a file write or a process
    effect kept the search from (#105, D#141), from `audit.write_refused_survivors`. One renderer for
    audit and converge: their repair is never a longer search, so they must not read as the search's
    own limit.

    Each standing is named apart. Those nothing in the suite detects are open; those the suite detects
    by crash carry the test that detects them, and no block hands them back as a test to write, which
    is what looped (#105's reopen)."""
    if not survivors:
        return []
    rows = [
        _row(
            "", f"{len(survivors)} of them: the function {_refusal_phrase(survivors)}, which Detective never"
        ),
        _row("", "lets a call on an input it invented or replayed do, so no search or --input"),
        _row("", "classifies them."),
    ]
    named_open = [(survivor[0], survivor[1]) for survivor in survivors if survivor[2] == "open"]
    if named_open:
        rows.append(_row("", f"{len(named_open)} nothing in the suite detects:"))
        rows += _survivor_rows("", named_open, "  ")
    detected = [(survivor[0], survivor[1], survivor[3]) for survivor in survivors if survivor[2] != "open"]
    if detected:
        killers = sorted({killer for _mid, _change, killer in detected})
        single = killers[0] if len(killers) == 1 else ""
        rows.append(
            _row("", f"{len(detected)} detected by crash; whether a value pins them was not searched:")
        )
        if single:
            rows.append(_row("", f"  (by {single})"))
        rows += _survivor_rows(
            "",
            [
                (mid, change if single else f"{change}  (by {killer or 'an unnamed test'})")
                for mid, change, killer in detected
            ],
            "  ",
        )
    return rows


def _unmeasured_clause(unclassified: int, errored: int, unresolved: int = 0, untyped: int = 0) -> str:
    """What left an audit's measurement incomplete, each cause in its own words (Wesker#17, pure — pinned).

    Split out because `audit_measurement_incomplete` answers only WHETHER, and since Wesker#17 an errored
    test alone makes it true. The gate's warning named one cause whatever the run held, so an errored
    fixture read as "0 survivor(s) the equivalence search could not classify": a false cause, with a
    repair (a longer search) that cannot fix a broken setup (COMMUNICATING_DETERMINISM §3). Each
    present cause gets its own clause, in a fixed order; "" when none is present. ``unresolved`` (#80)
    counts mutants that reached no verdict for a cause the reader can repair (`unresolved_gate_standing`),
    each named with its reason on the page above."""
    clauses = []
    if unclassified > 0:
        clauses.append(f"{unclassified} survivor(s) the equivalence search could not classify")
    if errored > 0:
        clauses.append(f"{errored} test(s) errored in setup or teardown, so they never ran to a verdict")
    if unresolved > 0:
        clauses.append(f"{unresolved} mutant(s) reached no verdict for a cause you can repair (named above)")
    if untyped > 0:
        clauses.append(
            f"{untyped} test(s) could not be typed on this route, so they are neither passing nor failing"
        )
    return "; ".join(clauses)


def _run_audit(args, file, function) -> int:
    from .audit import audit_suite

    if getattr(args, "plan", False):
        # The mutation-budget decision WITHOUT paying for it (issue #52): tier 0 static + tier 1
        # trace (fan-in, coverage) + a MEASURED tier-2 estimate, then exit before mutating.
        from .audit import mutation_estimate_seconds
        from .engine import _resolve, trace_tier
        from .parsimony_map import read_function

        _root = os.path.abspath(args.project_root)
        _full = file if os.path.isabs(file) else os.path.join(_root, file)
        try:
            with open(_full, encoding="utf-8") as _fh:
                _qn, _node = _resolve(ast.parse(_fh.read()), function)
            _static = read_function(_node, function).detail if _node is not None else ""
        except (OSError, SyntaxError):
            _static = ""
        tier1 = trace_tier(
            file,
            function,
            args.project_root,
            trace_progress=_stream_trace_progress(function),
            two_sign=getattr(args, "two_sign", False),
        )
        est_s = mutation_estimate_seconds(tier1.mutant_count, _read_per_mutant_ms())
        if args.json:
            return _emit_json(
                {
                    "kind": "audit-plan",
                    "note": "schedule (advisory) — tiers 0-1 measured, tier 2 estimated, not mutated",
                    "function": tier1.function,
                    "tier0_static": _static or None,
                    "tier1": {
                        "tests_reaching": tier1.tests_reaching,
                        "tests_total": tier1.tests_total,
                        "covered_lines": tier1.covered_lines,
                        "executable_lines": tier1.executable_lines,
                    },
                    "tier2": {
                        "mutant_count": tier1.mutant_count,
                        "estimate_seconds": est_s,
                        "policy": plan_policy_label(tier1.two_sign),
                    },
                },
                0,
            )
        print(_format_audit_plan(function, _static, tier1, est_s, UniverseOptions.of(args)))
        return 0

    # Tier 0 first (issue #52): the ~0s static read, streamed the instant the file parses, so
    # audit shows a grounded first line immediately instead of a dead terminal — then the trace
    # (tier 1) and mutation (tier 2) heartbeats follow, each carrying its own warrant.
    authored = _parse_authored(args.authored) if getattr(args, "authored", None) else None
    _print_tier0_static(file, function, args.project_root)
    report = audit_suite(
        file,
        function,
        args.project_root,
        progress=_stream_progress(function),
        trace_progress=_stream_trace_progress(function),
        two_sign=getattr(args, "two_sign", False),
        authored=authored,
    )
    # THE GATE (B-exit): `--check`, `--check-strict` and `--remove` are GATING verbs, and their exit is the
    # table's code over EVERY cause the audit observed — the measurement's cut reasons (0.18: a collection
    # that did not complete is a 3 here as it is on converge), the floor, the gaps (witnessed or not), the
    # world's causes, the residual. Plain `--check` and `--check-strict` read the same table and differ only
    # on an unflagged candidate-equivalent. Bare audit is a REPORTING verb: it exits 0, naming what it found.
    # The gate is embedded in --json so a pipeline branches on the field, not the exit code alone.
    check = getattr(args, "check", False) or getattr(args, "check_strict", False)
    strict = getattr(args, "check_strict", False)
    gating = check or bool(args.remove)
    causes = _audit_causes(report, strict)
    gate_exit = exit_code(causes) if gating else _exit_for("reported")
    exit_causes = causes if gating else ["reported"]
    payload = asdict(report)
    if check:
        from .audit import (
            audit_check_failed,
            audit_measurement_incomplete,
            unresolved_gate_standing,
        )

        spec_gap = audit_check_failed(
            len(report.killable_gaps),
            len(report.missing_lines),
            len(report.failing_tests),
            report.authored_fence,  # Q8: an unenforced must-not is a spec gap
        )
        # An errored test is absent evidence, never clean evidence (Wesker#17): it never ran to a verdict.
        _errored = tuple(report.errored_tests)
        # A mutant with no verdict (#80): every one is named in the payload with its standing.
        _unresolved = tuple(
            (mid, reason, unresolved_gate_standing(reason)) for mid, reason in report.unresolved_mutants
        )
        _gating = tuple(u for u in _unresolved if u[2] in ("repairable", "unknown"))
        _untyped = tuple(report.untyped_tests)
        meas_incomplete = audit_measurement_incomplete(
            report.unclassified, len(_errored), len(_gating), len(_untyped)
        )
        payload["gate"] = {
            "spec_gap": spec_gap,
            "measurement_incomplete": meas_incomplete,
            "unmeasured": {
                "unclassified": report.unclassified,
                "errored_tests": list(_errored),
                "untyped_tests": list(_untyped),
                "unresolved_mutants": [list(entry) for entry in _unresolved],
            },
            "strict": strict,
            "causes": list(causes),
            "exit": gate_exit,
        }
    # `--check` returns below before anything is removed, so it never announces a removal (#103: the
    # "· Removing … safety-checked below" line used to print over a run that then removed nothing).
    removing = bool(args.remove and report.redundant_tests) and not check
    # THE DECISION, computed once from the report, and its outcome recorded here — once per invocation,
    # on every channel. Recorded from inside the page's renderer, it never reached the ledger from a
    # `--json` run. The page consumes the record; every JSON payload below carries it.
    decision = _audit_decision(report, removing, getattr(args, "two_sign", False))
    observe("outcome", "audit", decision.code)
    # This run's ask, for `_record_invocation` to write under `plan` (D1b §6): audit takes no --input, so
    # all it records is the ask it made — a converge run's first ask is compared against it.
    args._plan = _plan_signature(decision.plan) if decision.plan is not None else None
    payload["decision"] = _decision_payload(decision)
    # THE PAGE AGREES WITH THE EXIT (B-exit): no DONE while the gate exits non-zero. A closing block that
    # would say DONE over a non-zero gate is replaced by the gate's own block, naming each cause.
    ending = audit_page_ending(
        decision.code,
        gate_exit,
        bool({"candidate_unflagged_strict", "history_unflagged_strict"} & set(causes)),
    )
    if not (args.json and removing):
        # With --json --remove the payload is printed ONCE, after the removal, carrying its outcomes:
        # printed first, a machine reader never saw what was deleted (#103).
        # Under `--remove` with a directive that outranks the removal, the ladder's block is printed AFTER
        # the removal result (A4), so it stays the page's last directive.
        _ladder_last = removing and not args.json and removal_ending(decision.code) == "ladder"
        if args.json:
            print(json.dumps(_with_exit(payload, gate_exit, exit_causes), indent=2, default=str))
        else:
            print(
                _format_audit(
                    report,
                    removing=removing,
                    decision=decision,
                    with_action=not _ladder_last and ending != "gate",
                )
            )
            if ending in ("gate", "ladder_then_gate"):
                if ending == "ladder_then_gate":
                    print("")
                print(
                    "\n".join(_audit_gate_block(report, causes, gate_exit, getattr(args, "two_sign", False)))
                )
    if check:
        if meas_incomplete:
            # Surfaced always, each cause named apart (`_unmeasured_clause`): a shorter search or an errored
            # fixture is never "measured no gap". Its code is the table's (below), the same on both gates.
            _why = _unmeasured_clause(report.unclassified, len(_errored), len(_gating), len(_untyped))
            print(f"  ⚠ measurement incomplete — {_why}.", file=sys.stderr)
        if gate_exit != 0:
            print(
                f"  gate: exit {gate_exit} ({exit_meaning(gate_exit)}) — causes: {', '.join(causes)}",
                file=sys.stderr,
            )
        return gate_exit
    if removing:
        record = _audit_remove(
            file,
            function,
            args.project_root,
            report,
            two_sign=getattr(args, "two_sign", False),
            reach_budget=getattr(args, "reach_budget", None),
        )
        # A refused removal is `removal_refused` (3): re-measure the target first. A re-check that found an
        # obligation newly open is `removal_gap_new` (1): a removal may have broken it. Both join the
        # audit's own causes, and the table picks (B-exit).
        reading = (record.get("after") or {}).get("reading", "")
        removal_causes = list(causes)
        if record["gate"] != "proceed":
            removal_causes.append("removal_refused")
        elif reading == "gap_new":
            removal_causes.append("removal_gap_new")
        removal_exit = exit_code(removal_causes)
        if args.json:
            payload["removal"] = record
            print(json.dumps(_with_exit(payload, removal_exit, removal_causes), indent=2, default=str))
        else:
            # The page agrees with the exit (B-exit): a removal that closes the page with DONE does so only
            # over a 0. Over a non-zero exit its result is reported without a DONE, and the gate's own block
            # names each cause the exit came from.
            ending = removal_ending(decision.code)
            closing = "ladder" if (ending == "removal" and removal_exit != 0) else ending
            print("\n".join(_removal_lines(record, UniverseOptions.of(args), closing)))
            if ending == "ladder":
                print("")
                print("\n".join(_audit_action(report, removing, decision)))
            elif removal_exit != 0:
                print("")
                print(
                    "\n".join(
                        _audit_gate_block(
                            report, removal_causes, removal_exit, getattr(args, "two_sign", False)
                        )
                    )
                )
        return removal_exit
    return gate_exit


# The DONE-headed endings. (`supply_second_call` already names its remedy, which is strict's too.)
_AUDIT_DONE_ENDINGS = frozenset(
    {"done_complete", "done_identical", "done_unclassified", "flag_equivalents", "done_crash_class"}
)


def audit_page_ending(next_action: str, gate_exit: int, strict_refusal: bool = False) -> str:
    """Whether audit's page ends with its ladder's block, the gate's, or both (B-exit, pure).

    The page agrees with the exit. ``audit_next_action`` closes on DONE for a clean measurement (and on a
    DONE-headed `flag` offer for candidate-equivalents), and that was printed while `--check-strict` exited
    2 (0.9: ``done_unclassified``, ``flag_equivalents`` and ``done_identical`` outranked the gate's cause).
    ``strict_refusal`` is whether `--check-strict` refuses an unflagged candidate on this run: a cause no
    ladder ending but the equivalents' own names.

      "gate"              the gate exits non-zero and the ladder's ending would say DONE: the gate's block
                          replaces it, naming each cause the exit came from
      "ladder_then_gate"  strict refuses a candidate the ladder's (non-DONE) ending does not name — say, a
                          `--remove` ask over the residual: the ladder's block stands and the gate's block,
                          naming each candidate and both remedies, follows it
      "ladder"            every other case: the ladder's ending stands and names the repair
    """
    if gate_exit != 0 and next_action in _AUDIT_DONE_ENDINGS:
        return "gate"
    if gate_exit != 0 and strict_refusal and next_action != "supply_second_call":
        return "ladder_then_gate"
    return "ladder"


# One sentence per cause the gate block names when no ladder ending did (B-exit). A cut reason not here is
# named by `cut_reason_sentence`, and any other cause by its own name.
_GATE_CAUSE_SENTENCE = {
    "unclassified_survivor": "survivor(s) the search could not classify — a test that pins them closes it",
    "refused_survivor": "survivor(s) whose speculative run was refused (a write or a process effect) — "
    "a hand-written test that pins them closes it",
    "instrument_limit": "survivor(s) the instrument could not compare (a truncated iterator, a lost payload)",
    "uncopyable_input": "survivor(s) whose inputs the search cannot copy — the world's to fix",
    "classifier_wall_undetermined": "survivor(s) whose search hit the wall — re-run",
    "errored_test": "a test that reaches this function errored in setup or teardown — fix its fixture",
    "untyped_test": "a test that reaches this function could not be typed on this route",
    "killable_unwitnessed": "survivor(s) labelled killable with no search behind them",
    "uncovered_line_unwitnessed": "line(s) whose coverage is unknown under the cut or the reach above",
}


def _audit_gate_block(a, causes: list[str], gate_exit: int, two_sign: bool) -> list[str]:
    """The gate's own closing block, printed in place of a DONE ending over a non-zero exit (B-exit).

    Under `--check-strict` an unflagged candidate-equivalent is a typed refusal: the block names each
    candidate and BOTH remedies — flag it if you can prove it equivalent, or supply a distinguishing
    `--input` to kill it."""
    from .exits import EXIT_TABLE, TIER_CODE

    lines = [f"REFUSED (exit {gate_exit}):  the gate does not pass — {exit_meaning(gate_exit)}.", ""]
    universe = UniverseOptions(two_sign=two_sign)
    for cause in causes:
        if TIER_CODE[EXIT_TABLE.get(cause, ("run_cut",))[0]] == 0:
            continue
        if cause == "candidate_unflagged_strict":
            _basis, ids = _audit_residual(a)
            lines.append(
                _row("· Unflagged", f"{len(ids)} candidate-equivalent(s) — --check-strict refuses each:")
            )
            lines += [_row("", mutant_id) for mutant_id in ids[:8]]
            if len(ids) > 8:
                lines.append(_row("", f"({len(ids) - 8} more in the report)"))
            first = ids[0] if ids else "<mutant_id>"
            lines.append(
                _row(
                    "· If you can PROVE",
                    f'{_command_text(_carried_argv(universe, "flag", a.function, first))} --note "why"',
                )
            )
            lines.append(
                _row(
                    "· Or kill it",
                    f'{_command_text(_converge_rerun(universe, a.function))} --input "(<distinguishing>,)"',
                )
            )
            continue
        if cause == "history_unflagged_strict":
            history = tuple(getattr(a, "history_dependent_ids", ()) or ())
            lines.append(
                _row(
                    "· Stale-return", f"{len(history)} unflagged candidate(s) — --check-strict refuses each:"
                )
            )
            lines += [_row("", mutant_id) for mutant_id in history[:8]]
            lines.append(
                _row(
                    "· Kill it",
                    f"{_command_text(_converge_rerun(universe, a.function))} "
                    '--input "(<A>,)" --input "(<B>,)"   # two inputs, different results; no `flag`',
                )
            )
            continue
        sentence = _GATE_CAUSE_SENTENCE.get(cause) or (
            cut_reason_sentence(cause) if cause in CUT_REASONS else cause.replace("_", " ")
        )
        lines.append(_row(f"· {cause}", sentence))
    return lines


def _audit_causes(a, strict: bool) -> list[str]:
    """Every cause one audit report carries, for the exit table (B-exit). The accessor: it reads the
    report and decides nothing; `audit.audit_exit_causes` decides."""
    from .audit import audit_exit_causes

    # The classes from the report's own fields (B-classes): the candidates hold no crash-class or identical
    # mutant, so only the stale returns (a subset of the candidates) are set apart here.
    crash = tuple(a.crash_only_ids)
    identical = tuple(a.identical_ids)
    history = set(a.history_dependent_ids)
    plain = [i for i in a.candidate_equivalent_ids if i not in history]
    return audit_exit_causes(
        strict,
        list(a.cut_reasons),
        a.gap_evidence,
        len(a.killable_gaps),
        list(_line_standings(a.missing_lines, a.missing_line_standings).values()),
        len(a.failing_tests),
        int(a.authored_fence),
        len(a.errored_tests),
        len(a.untyped_tests),
        int(a.unclassified),
        [cause for _, cause in a.blocked_causes],
        len(plain),
        len(crash),
        len(identical),
        len(history),
        int(a.manual_equivalent),
        int(a.step_budget_divergent),
        len(a.redundant_tests),
    )


def _audit_remove(
    file: str, function: str, project_root: str, report, *, two_sign: bool, reach_budget: int | None = None
) -> dict:
    """Carry out `audit --remove` and return its record: every candidate's outcome, with its cause (#103).

    The redundant set is single-function evidence and deletion is a suite-level act, so each candidate
    is first checked against every function it serves (`audit.module_safe_removals`). That means the
    file's functions, the target's one-hop neighbours, and every function the test is observed to
    execute. Only what survives that is handed to the editor (`suite_edit.apply_removals`), which
    deletes exactly the definition each id names. One record serves the text renderer
    (`_removal_lines`) and `--json` alike, and names the reach budget that applied, since a
    ``reach_over_budget`` outcome is relative to it.
    """
    from .audit import (
        REACH_BUDGET,
        module_safe_removals,
        removal_after_reading,
        removal_gate,
        removal_recheck_standing,
    )
    from .suite_edit import apply_removals, removal_outcome_why

    root = os.path.abspath(project_root)
    budget = REACH_BUDGET if reach_budget is None else reach_budget
    candidates = list(report.redundant_tests)
    # The redundant set is the target's OWN measurement, which nothing below re-checks: it is acted on
    # only when that measurement admits a certificate (`removal_gate`).
    target_state = str(getattr(getattr(report, "function_basis", None), "action", "") or "")
    gate = removal_gate(target_state)
    record = {
        "target": report.function,
        "gate": gate,
        "target_state": target_state,
        "candidates": candidates,
        "reach_budget": budget,
    }
    if gate != "proceed":
        rows = [
            {"test": t, "code": "target_unresolved", "subject": report.function} for t in sorted(candidates)
        ]
        for row in rows:
            row["why"] = removal_outcome_why(row["code"], row["subject"])
        return {**record, "outcomes": rows, "removed": [], "files_changed": [], "after": None}
    safe, retained, unverified = module_safe_removals(
        file, function, project_root, candidates, budget, two_sign=two_sign
    )
    # Against the files AS MEASURED (#104): the consultation above can take minutes, and a file edited
    # since the proposal is not the file the proposal describes; the editor refuses it, by name.
    result = apply_removals(file, project_root, list(safe), dict(report.removal_basis))
    rows = [
        *({"test": t, "code": "retained_for", "subject": fn} for t, fn in sorted(retained.items())),
        *({"test": t, "code": code, "subject": what} for t, (code, what) in sorted(unverified.items())),
        *({"test": t, "code": code, "subject": ""} for t, code in result.outcomes),
    ]
    for row in rows:
        row["why"] = removal_outcome_why(row["code"], row["subject"])
    after = None
    if result.removed:
        # Re-audit so the reader sees the target is still complete after pruning — in a FRESH PROCESS
        # (#104). This process's session is stale after the edit: it holds the pre-edit test callables,
        # their first lines, the imported test module and a baseline that still lists the deleted test, so
        # its own re-audit built 2 of 11 mutants and kept the deleted test in its basis. A new process
        # collects the edited files as they are. Its STATE is read, never `complete`, and only when it is a
        # measurement of the edited suite (`removal_recheck_standing`): anything else is unresolved, which
        # is never a verdict and never drives a further deletion.
        fresh = _fresh_audit(file, function, project_root, two_sign)
        standing = removal_recheck_standing(
            fresh is not None,
            report.test_count,
            len(result.removed),
            fresh["test_count"] if fresh is not None else 0,
        )
        if fresh is not None and standing == "measured":
            state = str(fresh["function_basis"]["action"] or "unresolved")
            # What is open now that was not before: the target's file is never edited, so its gap and
            # line descriptions compare directly across the two measurements.
            newly_open = len(set(fresh["killable_gaps"]) - set(report.killable_gaps)) + len(
                set(fresh["missing_lines"]) - set(report.missing_lines)
            )
            measured = {
                "test_count": fresh["test_count"],
                "cover": fresh["minimal_test_count"],
                "value_killed": fresh["value_killed"],
                "total_mutants": fresh["total_mutants"],
                # The basis the fresh measurement admits: the tests, by id. A deleted test cannot be here.
                "basis": sorted(str(w["test"]) for w in fresh["function_basis"]["admitted"]),
            }
        else:
            state, newly_open = "unresolved", 0
            measured = {
                "test_count": None,
                "cover": None,
                "value_killed": None,
                "total_mutants": None,
                "basis": None,
            }
        after = {
            **measured,
            "state": state,
            "reading": removal_after_reading(target_state, state, newly_open),
            "newly_open": newly_open,
            "recheck": standing,
        }
    return {
        **record,
        "outcomes": rows,
        "removed": list(result.removed),
        "files_changed": [os.path.relpath(p, root) for p in result.files_changed],
        "after": after,
    }


_FRESH_AUDIT_FIELDS = (
    "test_count",
    "function_basis",
    "killable_gaps",
    "missing_lines",
    "minimal_test_count",
    "value_killed",
    "total_mutants",
)


def _fresh_audit(file: str, function: str, project_root: str, two_sign: bool) -> dict | None:
    """Audit one function in a NEW process and return its `--json` report, or None when no readable
    report came back (#104).

    The measurement that follows an edit to a test file cannot share this process's session: the session
    holds the suite as it was collected, and Wesker's per-file re-collection cannot bind a fixture-taking
    test (it drops it). A new process under this interpreter and this environment collects the files as
    they now are, which is what the page has always named as the confirmation. A report missing a field
    this reads is no report (contract C17: fail closed), never a partial one.
    """
    import subprocess

    root = os.path.abspath(project_root)
    argv = [
        sys.executable,
        "-m",
        "Detective",
        "audit",
        f"{file}::{function}",
        "--json",
        "--project-root",
        root,
    ]
    if two_sign:
        argv.append("--two-sign")
    try:
        # S603: our own package under our own interpreter, on the target the user named
        done = subprocess.run(argv, cwd=root, capture_output=True, text=True, check=False)  # noqa: S603
        payload = json.loads(done.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if not isinstance(payload, dict) or any(name not in payload for name in _FRESH_AUDIT_FIELDS):
        return None
    basis = payload["function_basis"]
    if not isinstance(basis, dict) or "action" not in basis or "admitted" not in basis:
        return None
    return payload


def _recheck_unmeasured_why(standing: str) -> str:
    """Why the post-removal re-check is not read as a measurement, per `audit.removal_recheck_standing`
    code; a measured re-check that is unresolved admits no certificate, and an unknown code is named."""
    return {
        "measured": "the fresh re-check admits no certificate",
        "not_run": "the fresh re-check produced no report",
        "collection_short": "the fresh re-check counted fewer tests than the removal left",
        "collection_extra": "the fresh re-check still counted a removed test",
    }.get(standing, f"the re-check did not measure the edited suite ({standing})")


def _removal_lines(
    record: dict, universe: UniverseOptions | None = None, ending: str = "removal"
) -> list[str]:
    """`_removal_result_lines`, closed by ``ending`` (`removal_ending`'s code): under ``ladder`` the
    removal reports what it did WITHOUT a DONE, because the audit ladder's directive follows it (A4)."""
    lines = _removal_result_lines(record, universe)
    if ending != "ladder":
        return lines
    return [
        "  removal: " + line.removeprefix("DONE:").strip() if line.startswith("DONE:") else line
        for line in lines
    ]


def _removal_result_lines(record: dict, universe: UniverseOptions | None = None) -> list[str]:
    """The text rendering of an `_audit_remove` record: each kept test with its cause, the deletions, the
    re-check read against the measurement before it, and one closing line (#103): DONE, or STOP when the
    target's own measurement refused removal or the re-check found something newly open. Every cause is
    `removal_outcome_why`'s sentence, never a second wording, and an empty run says WHY it removed
    nothing (#10) rather than prescribing a re-run. The re-measure it names carries the universe the
    removal was checked under (#115): a `--two-sign` removal re-audited bare measures the one-sign one."""
    from .suite_edit import removal_summary

    audit_again = _command_text(
        _carried_argv(universe or UniverseOptions(), "audit", record.get("target", ""))
    )

    kept = [r for r in record["outcomes"] if r["code"] != "removed"]
    lines = [f"  {r['test']} — {r['why']}" for r in kept]
    removed = record["removed"]
    target = record.get("target", "")
    if record.get("gate", "proceed") != "proceed":
        lines.append(
            f"STOP:  --remove refused — {target}'s own measurement admits no certificate "
            f"({record.get('target_state') or 'no state'}), so no test is established as redundant."
        )
        lines.append(f"       Re-measure it first: {audit_again}")
        return lines
    if removed:
        lines.append(f"  removed {len(removed)}: {', '.join(removed)}")
        after = record.get("after") or {}
        reading = after.get("reading", "")
        count = (
            f"  after removal: {after.get('test_count')} test(s) · "
            f"{after.get('value_killed')}/{after.get('total_mutants')} value-pinned"
        )
        if reading in ("complete", "gap_kept"):
            # No cover is a named absence (#145), never the literal None.
            cover = after.get("cover")
            cover_text = f"greedy cover={cover}" if cover is not None else "cover not established"
            lines.append(
                f"{count}, complete, {cover_text}"
                if reading == "complete"
                else f"{count}; the gap named above, and nothing new"
            )
            lines.append(f"DONE:  removed {len(removed)} test(s); the suite above is what remains.")
            return lines
        if reading == "gap_new":
            lines.append(f"{count}, and {after.get('newly_open')} obligation(s) open that were not before")
            lines.append(f"STOP:  a removal may have broken {target}. Confirm in a fresh run: {audit_again}")
            lines.append("       If it agrees, restore the removed tests listed above (git checkout).")
            return lines
        lines.append(
            f"  after removal: not re-measured — {_recheck_unmeasured_why(str(after.get('recheck')))}"
        )
        lines.append(f"DONE:  removed {len(removed)} test(s). Confirm in a fresh run: {audit_again}")
    else:
        why = removal_summary([r["code"] for r in kept])
        lines.append(f"DONE:  removed nothing — {why}. Every test is retained; the suite stands.")
    return lines


def _run_converge(args, file, function) -> int:
    from .converge import converge

    supplied = (
        _parse_supplied_inputs(args.input, _target_ns(file, function, args.project_root))
        if getattr(args, "input", None)
        else None
    )
    authored = _parse_authored(args.authored) if getattr(args, "authored", None) else None
    from .capabilities import parse_env

    try:
        _env = parse_env(getattr(args, "env", None) or [])
    except ValueError as exc:
        print(f"detective: {exc}", file=sys.stderr)
        return _exit_for("usage_error")
    if (getattr(args, "mem_limit_mb", None) or 0) < 0:
        print("detective: --mem-limit-mb must not be negative", file=sys.stderr)
        return _exit_for("usage_error")
    from .engine import set_worker_mem_limit_mb

    set_worker_mem_limit_mb(
        memory_cap_request(getattr(args, "mem_limit_mb", None), bool(getattr(args, "isolated", False)))
    )
    result = converge(
        file,
        function,
        args.project_root,
        write_dir=args.write_dir,
        max_iterations=args.max_iterations,
        supplied_inputs=supplied,
        clock=args.clock,
        env=_env,
        receiver_factory=getattr(args, "receiver_factory", None),
        fast=args.fast,
        deadline_s=args.deadline,
        include_shaped=args.include_shaped,
        two_sign=args.two_sign,
        isolated=getattr(args, "isolated", False),
        progress=_stream_progress(function),
        notify=_notify_stderr,
        authored=authored,
    )
    # THE DECISION, computed once, here, where the handler holds the result — and its outcome recorded
    # here, once per invocation, whatever the channel: `--json`, the terse page, `--full`, and the stale
    # and cut endings the terse page prints before its action block. Recorded from inside the page's
    # renderer, it reached the ledger only from that renderer, so every other channel recorded none.
    # The renderers below consume the record and never observe. Advisory and never fatal: `observe`
    # cannot raise, and recording changes no output, no branch and no exit code (INVOCATION_LEDGER.md).
    session_reason = getattr(args, "session_reason", "")
    attempted = tuple(getattr(args, "input", ()) or ())
    # The repeat rule's memory (D1b §6): the earlier run's ask, read from the ledger before this run's own
    # entry is appended. `attempted` is THIS run's own --input — `samples.merge` also feeds converge the
    # inputs it remembers for the function, and those alone never make a run a repeat.
    prior_ask, target_src = _prior_ask(args)
    decision = _converge_decision(
        result,
        result.survivor_report,
        args.project_root,
        session_reason,
        attempted,
        getattr(args, "receiver_factory", None),
        prior_ask=prior_ask,
        target_src=target_src,
        final=_final_banner(result),
        two_sign=args.two_sign,
        # The ONE place the run's universe-defining options are read (#115); every command the record,
        # the page and the report print takes its carried options from this record.
        universe=UniverseOptions.of(args),
    )
    observe("outcome", "converge", decision.code)
    # This run's ask, for `_record_invocation` to write under `plan` — the next run's earlier ask.
    args._plan = _plan_signature(decision.plan) if decision.plan is not None else None
    # THE EXIT, from every cause the run observed (B-exit): a stale target, each cut reason read through the
    # UNGATEABLE page (a load failure is the world's 2, a cut 3), a failing floor, an unverified basis, and
    # the gaps — a witnessed gap 1 outranks a cut, an unwitnessed one does not. One derivation, both channels.
    causes = _converge_causes(result)
    if args.json:
        # The declared survivor_report contract (Slice 2, Task D) replaces the reflected key.
        return _emit_causes(
            {
                **asdict(result),
                "survivor_report": _survivor_report_payload(result.survivor_report),
                "decision": _decision_payload(decision),
            },
            causes,
        )
    # The full report always goes to a readable file; the terminal stays minimal
    # (a banner + the one quick action) unless --full is asked for. The FILE is always
    # verbose — it is the archive `flag` reads mutant ids out of, and a file has no
    # scrolling cost. The terminal groups unless --verbose, so the two are rendered
    # separately rather than sharing one string.
    qn = result.function.split("::")[-1]
    report_path = _write_converge_report(
        os.path.abspath(args.project_root),
        qn,
        _format_converge(
            result,
            show_tests=True,
            verbose=True,
            final=decision.final,
            two_sign=decision.two_sign,
            run_universe=decision.run_universe,
        ),
    )
    if args.full:
        print(
            _format_converge(
                result,
                show_tests=True,
                verbose=args.verbose,
                final=decision.final,
                two_sign=decision.two_sign,
                run_universe=decision.run_universe,
            )
        )
    else:
        print(
            _format_converge_terse(
                result, report_path, args.project_root, session_reason, attempted, decision
            )
        )
    # The table's code over the same causes `--json` carried (B-exit): never re-derived from the standing.
    return exit_code(causes)


# What the operator does about each refusal `atomic_store.store_write_disposition` can return
# (EP-A3c). Two states, two remedies, so two sentences: never one "could not save".
_STORE_REFUSAL_REMEDY = {
    "refuse_unreadable": "its current bytes could not be read — make the file readable, then re-run",
    "refuse_unmoved": (
        "it is not a readable JSON object and could not be moved aside — move it aside by hand "
        "(or make its directory writable), then re-run"
    ),
}


# The store refusals the exit table names (`atomic_store.store_write_disposition`'s refusing codes).
_STORE_CAUSES = ("store_refuse_unreadable", "store_refuse_unmoved")


def _store_refused(args, target: str, exc) -> int:
    """A verb whose product IS one durable store, and the store could not be used safely (EP-A3c).

    Before this, `flag`, `flag-line`, `flag --style` and `censor --promote` printed their RECORDED /
    DONE block and exited 0 over a write `write_json_store` had just refused, and `flag-line --list` /
    `--remove` / `--clean` and `censor --list` answered from an unreadable store as if it were empty:
    signs for states the tool had measured as false. Name the store, the refusal and its remedy, and
    exit 2 — the world is wrong, fix the file and not the code (COMMUNICATING_DETERMINISM §4)."""
    remedy = _STORE_REFUSAL_REMEDY.get(exc.code, "its bytes could not be read safely — fix it, then re-run")
    detail = (
        f"{exc.path} could not be used safely ({exc.code}); it was left as it is and nothing was "
        f"recorded — {remedy}"
    )
    cause = f"store_{exc.code}" if f"store_{exc.code}" in _STORE_CAUSES else "store_refuse_unreadable"
    if getattr(args, "json", False):
        payload = {"verdict": "REFUSED", "reason": exc.code, "target": target, "store": exc.path}
        return _emit_causes({**payload, "detail": detail}, [cause])
    sys.stderr.write(f"detective: {detail}\n")
    return _exit_for(cause)


def _run_flag_style(args, file, function) -> int:
    """`flag --style` (§14.5): record the driver's answer to an AMBIGUOUS `plan` row — LEAVE or
    PROCEED — for a whole REGION, in the style ledger (`.detective/judgments.json`). STATIC: no live
    session — the behavior layer's `flag` profiles the target; this one never does, because it is a
    judgment about form, not a verdict about a mutant. The refusals, the regime check and the write
    are `judgments.record_style_judgment`, shared with the MCP `flag(style=True)` tool so the two
    surfaces cannot drift; this function only spells the outcome on the terminal's two channels."""
    from .atomic_store import StoreRefused
    from .judgments import LEAVE, record_style_judgment

    target = args.target
    try:
        rec = record_style_judgment(
            args.project_root,
            file,
            function,
            args.mutant_id is not None,
            bool(args.leave),
            bool(args.proceed),
            args.note or "",
        )
    except StoreRefused as exc:
        return _store_refused(args, target, exc)
    refused = _style_refusal(args, rec, target, file, function)
    if refused is not None:
        return refused
    func_key, disposition = rec.region, rec.disposition
    if args.json:
        return _emit_json(
            {
                "verdict": "RECORDED",
                "kind": "style_judgment",
                "region": func_key,
                "disposition": disposition,
                "controller_verdict": rec.controller_verdict,
                "function_digest": rec.function_digest,
                "note": args.note,
            },
            0,
        )
    suffix = f" ({args.note})" if args.note else ""
    print(f"{func_key} — flag --style")
    print("")
    print(_row(_RECORDED_ROW, f"style judgment — {disposition}{suffix}"))
    print(_row("", f"keyed to this exact definition and its current reading ({rec.controller_verdict}) —"))
    print(_row("", "an edit, or a changed verdict, REOPENS it; a fence outranks it."))
    print("")
    if disposition == LEAVE:
        print("DONE:  `plan` excludes this region by your decision (judged_leave) until the code")
        print("       or its reading moves. It never touches the behavior layer.")
    else:
        print("DONE:  `plan` treats this AMBIGUOUS region as a case for change: it continues down")
        print("       the gate chain (pinned → recognized move → gate) and is funded like any other.")
    print(f"       Next: detective plan '{func_key}'")
    return 0


def _style_refusal(args, rec, target: str, file: str, function: str) -> int | None:
    """Render a refused `flag --style` on both channels and return its exit code; None when accepted."""
    if rec.refusal in ("mutant_id_with_style", "no_disposition", "both_dispositions"):
        detail = {
            "mutant_id_with_style": "--style judges a REGION, not a mutant — drop the mutant id",
            "no_disposition": "--style needs exactly one of --leave / --proceed",
            "both_dispositions": "--style needs exactly one of --leave / --proceed, not both",
        }[rec.refusal]
        if args.json:
            return _emit_causes(
                {"verdict": "REFUSED", "reason": rec.refusal, "target": target, "detail": detail},
                ["usage_error"],
            )
        sys.stderr.write(f"detective: {detail}\n")
        return _exit_for("usage_error")
    if rec.refusal == "regime_conflict":
        if args.json:
            return _emit_causes(
                {
                    "verdict": "REFUSED",
                    "reason": "regime_conflict",
                    "target": target,
                    "module": getattr(rec.regime, "module", None),
                    "detail": _format_conflicts(rec.regime, target).strip(),
                },
                ["regime_conflict"],
            )
        sys.stdout.write(_format_conflicts(rec.regime, target))
        return _exit_for("regime_conflict")
    if rec.refusal == "no_such_function":
        names = ", ".join(rec.regions_in_file) or "none"
        msg = f"detective: no function {function!r} in {file} — regions in that file: {names}"
        if args.json:
            return _emit_causes(
                {"verdict": "REFUSED", "reason": "no_such_function", "target": target, "detail": msg},
                ["no_such_function"],
            )
        sys.stderr.write(msg + "\n")
        return _exit_for("no_such_function")
    return None


def _run_flag_line(args, file, function) -> int:
    from Wesker.ci import walk_functions as _walk

    from .atomic_store import StoreRefused

    root_abs = os.path.abspath(args.project_root)
    full = file if os.path.isabs(file) else os.path.join(root_abs, file)
    # flag-line is static: it never imports the target, so "will not import" reaches it only as "will
    # not parse". Both refusals are the world's (B-exit): the remedy is the file or the command.
    try:
        with open(full, encoding="utf-8") as fh:
            node = next((n for qn, n in _walk(ast.parse(fh.read())) if qn == function), None)
    except SyntaxError as exc:
        print(f"detective: cannot read {file}: {exc}")
        return _exit_for("target_unparseable")
    except OSError as exc:
        print(f"detective: cannot read {file}: {exc}")
        return _exit_for("target_not_found")
    if node is None:
        print(f"detective: function '{function}' not found in {file}")
        return _exit_for("target_not_found")
    # THE ledger identity — issue #9 round 2: audit/converge key on the
    # root-relative path, so `./pkg/mod.py`, an absolute path, and `pkg/mod.py`
    # must all land on one record, not three.
    func_key = f"{os.path.relpath(full, root_abs)}::{function}"

    # One refusal handler for the whole edit (EP-A3c): each of list / clean / remove / add reads or
    # writes the store, and a store that could not be used safely ends the verb the same way from any.
    try:
        return _flag_line_edit(args, func_key, node, function)
    except StoreRefused as exc:
        return _store_refused(args, args.target, exc)


def _flag_line_edit(args, func_key: str, node, function: str) -> int:
    """`flag-line`'s four actions on one resolved function: list, clean, remove, add."""
    if args.list:
        return _flag_line_list(args, func_key, node)
    if args.clean:
        return _flag_line_clean(args, func_key, node)
    if args.line is None:
        print("detective: flag-line needs a LINE (or --list / --clean)")
        return _exit_for("usage_error")
    if args.remove:
        return _flag_line_remove(args, func_key, node)
    return _flag_line_add(args, func_key, node, function)


def _flag_line_list(args, func_key: str, node) -> int:
    from .line_flags import flag_statuses

    statuses = flag_statuses(args.project_root, func_key, node)
    if args.json:
        return _emit_json(
            {
                "action": "list",
                "function": func_key,
                "flags": [{**asdict(f), "status": s} for f, s in statuses],
            },
            0,
        )
    print(f"{func_key} — flag-line · {len(statuses)} record(s)")
    for f, status in statuses:
        note = f"  ({f.note})" if f.note else ""
        print(f"  [{status}] line {f.line}: {f.source}{note}")
    if not statuses:
        print("  (none)")
    return 0


def _flag_line_clean(args, func_key: str, node) -> int:
    from .line_flags import clean_orphaned_flags

    removed = clean_orphaned_flags(args.project_root, func_key, node)
    if args.json:
        return _emit_json(
            {"action": "clean", "function": func_key, "removed": [asdict(f) for f in removed]},
            0,
        )
    print(f"{func_key} — flag-line --clean")
    for f in removed:
        print(f"  removed orphaned record: line {f.line}: {f.source}")
    print(f"DONE:  {len(removed)} orphaned record(s) removed; current judgments untouched.")
    return 0


def _flag_line_remove(args, func_key: str, node) -> int:
    from .line_flags import remove_line_flag

    removed_flag = remove_line_flag(args.project_root, func_key, node, args.line)
    causes = ["clean"] if removed_flag else ["flag_line_unknown"]
    if args.json:
        return _emit_causes(
            {
                "action": "remove",
                "function": func_key,
                "removed": asdict(removed_flag) if removed_flag else None,
            },
            causes,
        )
    if removed_flag is None:
        print(f"detective: no flag recorded at line {args.line} for {func_key}")
        return exit_code(causes)
    print(f"{func_key} — flag-line --remove · line {args.line}")
    print(_row("✓ removed", f"{removed_flag.source}"))
    print("DONE:  the line counts as a residual again on the next audit/converge.")
    return 0


def _flag_line_add(args, func_key: str, node, function: str) -> int:
    from .line_flags import add_line_flag

    flag = add_line_flag(args.project_root, func_key, node, args.line, note=args.note)
    if flag is None:
        span = f"{node.lineno}-{node.end_lineno}"
        if args.json:
            return _emit_causes(
                {
                    "action": "add",
                    "function": func_key,
                    "line": args.line,
                    "error": f"not a statement of {function} (lines {span})",
                },
                ["flag_line_unknown"],
            )
        print(f"detective: line {args.line} is not a statement of {function} (lines {span})")
        return _exit_for("flag_line_unknown")
    if args.json:
        return _emit_json({"action": "add", "function": func_key, **asdict(flag)}, 0)
    suffix = f" ({args.note})" if args.note else ""
    print(f"{func_key} — flag-line · line {args.line}")
    print("")
    print(_row(_RECORDED_ROW, f"unreachable{suffix}: {flag.source}"))
    print(_row("", "keyed to this exact statement — an edit un-flags it."))
    print("")
    # The two ledgers stay orthogonal: this closes a LINE residual and nothing else.
    # Say what still outranks it — observed execution is proof of reachability.
    print("DONE:  line reports read 'line-complete modulo N flagged unreachable'. The flag")
    print("       kills no mutant and never gates decompose. If a test ever EXECUTES the")
    print("       line, execution overrides your flag. Proof beats judgement.")
    # The audit that re-measures the line runs in the universe the flag was given under (#115).
    again = _command_text(_carried_argv(UniverseOptions.of(args), "audit", func_key))
    print(f"       Next: {again}   # the line is no longer a gap")
    return 0


def flag_id_admission(mutant_id: str | None, two_sign: bool) -> str:
    """Whether `flag` may look a mutant id up under the policy it was given (#128, pure — pinned).

    An OUTPUT (μ⁻) mutant exists only in the two-sign universe σ(P, μ ∪ μ⁻); the default one-sign
    policy never generates one. So an OUTPUT id under the one-sign policy cannot be found, and the
    reason is the POLICY, not the mutant: answering "no surviving mutant" sent the reader to doubt a
    proof whose only fault was a missing flag, after profiling the wrong universe to say so.

    * ``no_mutant_id``   — absent or blank: nothing to look up (an empty id is not an id).
    * ``needs_two_sign`` — an ``OUTPUT_`` id under the one-sign policy: refuse BEFORE profiling,
      and name the policy that holds it.
    * ``look_up``        — profile under the given policy and match the id against its survivors.
    """
    text = (mutant_id or "").strip()
    if not text:
        return "no_mutant_id"
    if text.startswith("OUTPUT_") and not two_sign:
        return "needs_two_sign"
    return "look_up"


# Every fact `equivalent_flag_admission` refuses, by name (B-classes). A fact NOT here and not ``none`` is
# refused as unrecognised: the decision used to ADMIT any fact it did not know (entry 54), the opposite of
# the house default, so a fact a later build adds (B-diverged's) would have been flaggable by omission.
_FLAG_REFUSED_FACTS: tuple[str, ...] = (
    "value_witness",
    "suite_crash",
    "search_crash",
    "classification_failed",
    "blocked",
    "diverged",
    "identical",
)


def equivalent_flag_admission(fact: str, fence: bool) -> str:
    """Whether `flag` may record an ``equivalent`` verdict for a mutant, given what is on record about it
    (D#110, D#113; B-classes, pure — pinned).

    ``fact`` is `equivalence.distinguishing_fact`'s code, or the state that leaves the mutant with no such
    fact (`_flag_distinction`). An ``equivalent`` flag claims no execution tells the mutant from the
    original, and only a verdict that found NONE leaves room for that claim (KNOWABILITY §10: unsuccessful
    search never resolves it, a justified proof does, and a flag is a judgement, not a proof). So only
    ``none`` admits; every other fact is refused, NAMED. A ``--fence`` makes a DIFFERENT claim (an
    authored must-not the suite does not enforce), true of a crash-detected mutant whose value nothing
    pins, so it is never refused here.

    * ``admit``                         — record it: a fence, or the search ran and nothing distinguishes it.
    * ``refuse_value_witness``          — an input makes it return a different value.
    * ``refuse_suite_crash``            — a current test fails by crash under it (the crash class).
    * ``refuse_search_crash``           — the search's input makes it raise where the original returns.
    * ``refuse_classification_failed``  — classification raised, so no verdict exists to say nothing
                                          distinguishes it (a missing verdict ADMITTED before B-classes).
    * ``refuse_blocked``                — the search could not run on it (unclassified): no verdict.
    * ``refuse_diverged``               — the search's run exceeded the step bound the original fit under.
    * ``refuse_identical``              — its source IS the original's: a PROVEN equivalence, not a
                                          judgement to record.
    * ``refuse_unrecognized``           — a fact this build does not know: refused, never admitted.
    """
    if fence or fact == "none":
        return "admit"
    if fact in _FLAG_REFUSED_FACTS:
        return f"refuse_{fact}"
    return "refuse_unrecognized"


_FLAG_REFUSAL_REMEDY: dict[str, str] = {
    "refuse_value_witness": (
        "Pin it instead: a test asserting the original's value at that input kills it (`detective "
        "converge` writes one)."
    ),
    "refuse_suite_crash": (
        "It is a crash-only value gap, not an equivalent: the run is specified (a test fails by "
        "crash) and the value is not. Pin the value with a test that asserts it."
    ),
    "refuse_search_crash": (
        "It is a crash-only value gap, not an equivalent: the mutant raises where the original "
        "returns, so no current test need run it. Pin the value with a test at that input."
    ),
    "refuse_classification_failed": (
        "Re-run once the classification can run (the error above says why it could not); a flag needs a "
        "verdict that found nothing distinguishing it."
    ),
    "refuse_blocked": (
        "The search could not run on it, so it is unclassified, not a candidate: a hand-written test that "
        "pins it, or a re-run the search can complete, decides it."
    ),
    "refuse_diverged": (
        "Its value question is open under the step bound, which an equivalence claim cannot close: pin the "
        "value with a test, or raise the effort budget so the search can finish."
    ),
    "refuse_identical": "It is already PROVEN equivalent by identity: there is nothing to judge or record.",
    "refuse_unrecognized": "Report it: this build cannot say what the fact means, so it records nothing.",
}

# The exit cause and the `--json` reason each refusal is filed under (B-exit's table): a distinguishing
# execution, a mutant that is not a candidate, or no verdict at all (an absence: the unwitnessed tier).
_FLAG_REFUSAL_CAUSE: dict[str, tuple[str, str]] = {
    "refuse_value_witness": ("flag_distinguished_mutant", "distinguished_mutant"),
    "refuse_suite_crash": ("flag_distinguished_mutant", "distinguished_mutant"),
    "refuse_search_crash": ("flag_distinguished_mutant", "distinguished_mutant"),
    "refuse_diverged": ("flag_not_candidate", "not_equivalent_candidate"),
    "refuse_identical": ("flag_not_candidate", "not_equivalent_candidate"),
    "refuse_classification_failed": ("flag_unclassified_mutant", "unclassified_mutant"),
    "refuse_blocked": ("flag_unclassified_mutant", "unclassified_mutant"),
    "refuse_unrecognized": ("flag_unclassified_mutant", "unclassified_mutant"),
}


def _flag_distinction(file: str, function: str, args, result, rec: dict, two_sign: bool) -> tuple[str, str]:
    """``(fact, clause)`` of what is on record about the mutant ``rec`` names (D#110; B-classes): the
    execution that distinguishes it, the state that leaves it without a verdict, or ``("none", "")``.

    The search's verdict first (it knows the value witness, the search's crash, the detecting test, an
    identical source and a step-bound stop). A classification that RAISED is ``classification_failed``,
    and a mutant the search could not run on (unclassified) is ``blocked``: neither is a verdict that
    nothing distinguishes it, and both ADMITTED before B-classes. Where a verdict finds nothing — or the
    mutant's verdict is hidden by a flag already on record — the profile's own record decides: a crash
    or exception kill is a test that detects it."""
    from .engine import _detecting_test, classify_survivors
    from .equivalence import distinction_clause, distinguishing_fact, verdict_distinction

    try:
        report = classify_survivors(
            file,
            function,
            args.project_root,
            profile_result=result,
            two_sign=two_sign,
        )
    # BLE001: a classification failure is a named refusal below, never an admission
    except Exception as exc:  # noqa: BLE001
        return "classification_failed", f"the classification failed ({type(exc).__name__}: {exc})"
    verdict = next((v for v in report.verdicts if v.mutant_id == rec.get("mutant_id")), None)
    if verdict is not None:
        if verdict.identical:
            return "identical", "its source equals the original's, so it is a proven equivalence"
        if verdict.diverged or verdict.blocked:
            fact = "diverged" if verdict.diverged else "blocked"
            return fact, (
                "the search's run of it exceeded the step bound the original fit under"
                if verdict.diverged
                else "the search could not run on it"
            )
        fact, clause = verdict_distinction(verdict)
        if fact != "none":
            return fact, clause
    elif rec.get("mutant_id") in dict(report.blocked_causes) or rec.get("mutant") in report.unclassified:
        return "blocked", "the search could not run on it (it is unclassified)"
    if rec.get("killed_by") in ("crash", "exception"):
        from .engine import result_killers

        test = _detecting_test(result_killers(result), rec)
        fact = distinguishing_fact(False, False, True)
        return fact, distinction_clause(fact, test, "")
    return "none", ""


def _flag_distinguished_refusal(
    file: str, function: str, args, result, rec: dict, two_sign: bool, store: str = "write"
) -> int | None:
    """The NAMED refusal of an ``equivalent`` flag for a mutant an execution on record distinguishes
    (D#110, D#113), else None. Writes nothing. The refusal says WHICH fact decides it (the test, or the
    input) and what to do instead."""
    fact, clause = _flag_distinction(file, function, args, result, rec, two_sign)
    code = equivalent_flag_admission(fact, bool(args.fence))
    if code == "admit":
        return None
    cause, reason = _FLAG_REFUSAL_CAUSE[code]
    # What the fact makes the mutant: distinguished (an execution tells it apart), proven, or unknown —
    # each said as itself (B-classes), never "distinguished" of a mutant no verdict was reached for.
    standing = {
        "distinguished_mutant": "so it is distinguished, not equivalent",
        "not_equivalent_candidate": "so it is not an equivalence candidate",
        "unclassified_mutant": "so no verdict says nothing distinguishes it",
    }[reason]
    msg = (
        f"detective: cannot flag mutant '{args.mutant_id}' as equivalent — {clause or fact}, {standing}. "
        f"{_FLAG_REFUSAL_REMEDY[code]} Nothing was recorded."
    )
    payload = {
        "verdict": "REFUSED",
        "reason": reason,
        "fact": fact,
        "target": args.target,
        "mutant_id": args.mutant_id,
        "detail": msg,
    }
    return _flag_refusal(args, payload, msg, cause, store)


def _flag_refusal(args, payload: dict, msg: str, cause: str, store: str, stream: TextIO | None = None) -> int:
    """One `flag` refusal, with every cause present named before the exit is chosen (B-exit).

    ``store`` is `atomic_store.store_probe`'s code for the flag store. A request refused for its own reason
    (an unknown, unscored or distinguished mutant: ``1``) over a store that could not have been used
    (``2``, the world) exits ``2``, and both are named: the store's remedy comes first, and the refusal
    of the id still stands once it is fixed. (0.2's note: an unknown id with an unreadable store exited
    1 without reading the store.)"""
    from .equivalents import _store_path

    causes = [cause]
    path = ""
    if store != "write":
        path = _store_path(args.project_root)
        causes.append(f"store_{store}")
        payload = {**payload, "store": {"path": path, "refusal": store}}
    status = exit_code(causes)
    if getattr(args, "json", False):
        return _emit_json(payload, status, causes)
    (stream or sys.stderr).write(msg + "\n")
    if store != "write":
        remedy = _STORE_REFUSAL_REMEDY.get(store, "its bytes could not be read safely — fix it, then re-run")
        sys.stderr.write(f"detective: {path} could not be used safely ({store}) — {remedy}\n")
    return status


def _flag_needs_two_sign(args) -> int:
    """The `needs_two_sign` refusal (#128): name the policy, and print the SAME command under it —
    note, fence, JSON and project root kept — so the repair can be run as printed."""
    mutant_id = args.mutant_id.strip()
    # The universe that holds the id is the two-sign one; its options come from the one derivation (#115).
    held = _carried_argv(UniverseOptions(two_sign=True), "flag", args.target, mutant_id)
    repair = (
        *(held or ("flag", args.target, mutant_id, "--two-sign")),
        *(("--fence",) if args.fence else ()),
        *(("--note", args.note) if args.note else ()),
        *(("--project-root", args.project_root) if args.project_root not in ("", ".") else ()),
        *(("--json",) if args.json else ()),
    )
    msg = (
        f"detective: {mutant_id} is an OUTPUT (μ⁻) mutant, and OUTPUT mutants exist only under the "
        "two-sign policy — this command measured the one-sign universe, where it cannot appear. "
        f"Re-run: {_command_text(repair)}"
    )
    if args.json:
        return _emit_json(
            {
                "verdict": "REFUSED",
                "reason": "needs_two_sign",
                "target": args.target,
                "detail": msg,
                "argv": list(repair),
            },
            _exit_for("needs_two_sign"),
            ["needs_two_sign"],
        )
    sys.stderr.write(msg + "\n")
    return _exit_for("needs_two_sign")


def _floor_cause_of(record: dict, result) -> str:
    """`original_also_fails_cause`'s code for one unscored record, read off the profile it came from.

    "" for any other disposition (nothing to decide). The accessor holds the object handling; the decision
    is `validity.original_also_fails_cause`, over the test the record names and that test's typed baseline.
    """
    if record.get("disposition") != "original_also_fails":
        return ""
    from .audit import baseline_typed_outcomes
    from .validity import original_also_fails_cause

    test = str(record.get("test") or "")
    return original_also_fails_cause(
        test,
        baseline_typed_outcomes(result).get(test, "unrecorded"),
        test in list(result.failing_tests or ()),
    )


def _unscored_flag_refusal(args, result, store: str = "write") -> int | None:
    """A NAMED refusal when the id names a mutant that reached no verdict (#80), else None.

    Such a mutant is not a survivor: a wall-clock bound fired, a step budget was exceeded, a nested
    measurement was refused, or the mutant was never entered or built. Neither `equivalent` nor
    `--fence` applies — a fence is a claim about a SURVIVAL, and this mutant did not survive — and a
    non-terminating mutant is never equivalent. `flag` used to answer "no surviving mutant", which is
    true and names nothing; the refusal now says what the mutant is and why no claim fits it.
    """
    from .validity import unscored_record_reason

    rec = next(
        (
            r
            for r in (result.unscored_records or ())
            if args.mutant_id in (r.get("mutant_id"), r.get("mutant"))
        ),
        None,
    )
    if rec is None:
        return None
    disposition = str(rec.get("disposition", ""))
    # The record's OWN reason (#77): a not-entered mutant names its cause's repair, not the family's.
    reason = unscored_record_reason(rec, _floor_cause_of(rec, result))
    msg = (
        f"detective: cannot flag mutant '{args.mutant_id}' — it reached no verdict ({disposition}),"
        f" so there is no survival to judge: {cut_reason_sentence(reason)}"
    )
    payload = {
        "verdict": "REFUSED",
        "reason": "unscored_mutant",
        "target": args.target,
        "mutant_id": args.mutant_id,
        "disposition": disposition,
        "detail": msg,
    }
    return _flag_refusal(args, payload, msg, "flag_unscored_mutant", store)


def _run_flag(args, file, function) -> int:
    from .atomic_store import StoreRefused
    from .audit import audit_profile
    from .equivalents import add_flag

    if getattr(args, "style", False):
        return _run_flag_style(args, file, function)
    two_sign = getattr(args, "two_sign", False)
    admission = flag_id_admission(args.mutant_id, two_sign)
    if admission == "no_mutant_id":
        msg = (
            "detective: flag needs a surviving mutant id (from `audit`/`diagnose`) — "
            "or --style to judge the region"
        )
        if args.json:
            return _emit_causes(
                {"verdict": "REFUSED", "reason": "no_mutant_id", "target": args.target, "detail": msg},
                ["usage_error"],
            )
        sys.stderr.write(msg + "\n")
        return _exit_for("usage_error")
    if admission == "needs_two_sign":
        return _flag_needs_two_sign(args)
    # The SAME measurement audit's verdicts rest on (`audit_profile`): a mutant audit reports with no verdict
    # (`original_also_fails`) is unscored here too, and refused below in the words of its cause.
    result = audit_profile(file, function, args.project_root, two_sign=two_sign)
    # The store is READ before any refusal is chosen (B-exit): every cause present is computed first, and
    # a store that could not be used is the world's 2 whatever else the id is.
    from .atomic_store import store_probe
    from .equivalents import _store_path

    store = store_probe(_store_path(args.project_root))
    unscored = _unscored_flag_refusal(args, result, store)
    if unscored is not None:
        return unscored
    # Match against value-survivors — the SAME set audit/classify report from — so a
    # crash/timeout-killed mutant surfaced by `audit` is FOUND (it is a value-survivor) and can be
    # refused by name. It is no longer flaggable as equivalent (D#110, D#113): a crash kill is an
    # execution that tells it from the original, and `_flag_distinguished_refusal` says so below.
    # Using survivor_records here would miss those and read "none surviving".
    rec = next(
        (r for r in result.value_survivor_records if args.mutant_id in (r.get("mutant_id"), r.get("mutant"))),
        None,
    )
    if rec is None:
        survivors = [r.get("mutant_id", "?") for r in result.value_survivor_records]
        ids = ", ".join(survivors) or "none surviving"
        return _flag_refusal(
            args,
            {"verdict": "REFUSED", "reason": "no_surviving_mutant", "survivors": survivors},
            f"no surviving mutant '{args.mutant_id}' for {function} — survivors: {ids}",
            "flag_unknown_mutant",
            store,
            stream=sys.stdout,
        )
    _killed_by = rec.get("killed_by") or rec.get("disposition")
    if not args.fence and _killed_by in (
        "diverged",
        "step-budget-divergent",
        "undetermined",
        "wall-undetermined",
        "timeout",
    ):
        msg = (
            f"detective: cannot flag mutant '{args.mutant_id}' as equivalent — "
            f"mutant outcome is {_killed_by} (deterministic divergence or timeout is not equivalence)"
        )
        return _flag_refusal(
            args,
            {
                "verdict": "REFUSED",
                "reason": "not_equivalent_candidate",
                "target": args.target,
                "detail": msg,
            },
            msg,
            "flag_not_candidate",
            store,
        )
    distinguished = _flag_distinguished_refusal(file, function, args, result, rec, two_sign, store)
    if distinguished is not None:
        return distinguished
    _verdict = "fence" if args.fence else "equivalent"
    try:
        add_flag(
            args.project_root,
            result.function_key,
            rec.get("diff_summary", ""),
            note=args.note,
            verdict=_verdict,
        )
    except StoreRefused as exc:
        return _store_refused(args, args.target, exc)
    if args.json:
        return _emit_json(
            {
                "verdict": "RECORDED",
                "function_key": result.function_key,
                "mutant_id": args.mutant_id,
                "flag": _verdict,
                "note": args.note,
            },
            0,
        )
    suffix = f" ({args.note})" if args.note else ""
    print(f"{result.function_key} — flag · {args.mutant_id}")
    print("")
    if args.fence:
        # A FENCE is the OPPOSITE claim to equivalent: this survival is a BUG, an authored
        # must-not the suite does not enforce. It is a GAP (fails `audit --check`, blocks
        # ✓COMPLETE), never suppressed — so a witness that KILLS it SATISFIES the fence, it does
        # not override a mistaken judgement.
        print(_row(_RECORDED_ROW, f"fence — an unenforced must-not{suffix}"))
        print(_row("", "keyed to this exact code — an edit un-flags it."))
        print("")
        print("DONE:  future audit/converge runs report it as an UNENFORCED must-not — a gap")
        print("       that fails `audit --check` and blocks ✓COMPLETE until a test kills it.")
        next_argv = _converge_rerun(UniverseOptions(two_sign=two_sign), result.function_key)
        print(f"       Next: {_command_text(next_argv)}   # write the test it needs")
        return 0
    # A flag is a CLAIM, and the one place a human overrides the engine. Say what it does
    # and what still outranks it: a real distinguishing witness. Otherwise it reads as a
    # way to silence a survivor, which is how a green board gets flagged into existence.
    print(_row(_RECORDED_ROW, f"equivalent{suffix}"))
    print(_row("", "keyed to this exact code — an edit un-flags it."))
    print("")
    print("DONE:  future audit/converge runs treat it as equivalent — unless a witness")
    print("       is found, which outranks your flag. Proof beats judgement.")
    # `function_key`, not `function`: the bare name does not resolve as a target, so the
    # one command this line offers would fail for anyone who pasted it.
    next_argv = _carried_argv(UniverseOptions(two_sign=two_sign), "audit", result.function_key)
    print(f"       Next: {_command_text(next_argv)}   # it is no longer a gap")
    return 0


def _paired_budget(receipt, file: str, function: str, project_root: str, gate_preserved: bool):
    """Both arms of the paired opcode read (§7, §14.3 slice 7): the OLD implementation from the
    receipt's recorded source, the NEW from disk — the same loaders `verify_rewrite` uses — over a
    ladder shaped by the NEW definition's parameter annotations. Never a number for a shape it cannot
    ladder: a method (no receiver ladder at v1), an unannotated parameter, or an arm that will not
    load all read UNMEASURABLE with the reason named."""
    from .budget import PairedBudgetRead, ladder_kinds, paired_budget_read, paired_disposition
    from .engine import _load_original
    from .rewrite import _function_source, _load_old_callable

    def _unmeasurable(note: str) -> PairedBudgetRead:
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
            note=note,
        )

    if "." in function:
        return _unmeasurable("a method has no receiver ladder at v1 — the paired read covers functions")
    root = os.path.abspath(project_root)
    full = file if os.path.isabs(file) else os.path.join(root, file)
    fs = _function_source(full, function)
    if fs is None:
        return _unmeasurable(f"function {function!r} not found in {file}")
    node = fs[1]
    params = [a for a in node.args.args if a.arg not in ("self", "cls")]
    kinds = ladder_kinds(tuple(ast.unparse(a.annotation) if a.annotation is not None else "" for a in params))
    new_fn = _load_original(full, function)
    old_fn = (
        _load_old_callable(receipt, getattr(new_fn, "__globals__", {}) or {}, function) if new_fn else None
    )
    if new_fn is None or old_fn is None:
        return _unmeasurable(
            "could not load both implementations (the receipt's recorded source, or the new module)"
        )
    return paired_budget_read(old_fn, new_fn, kinds, gate_preserved)


def _format_budget_block(b) -> str:
    """The paired budget read (§7): both arms in OPCODES — the instrument's stated unit, printed with
    every number — their growth classes, the ratio at the top of the ladder, the delta gate, and the
    disposition. Rendered beneath the verdict it rides on; it never changes that verdict."""
    lines = [
        "",
        _row(f"· budget ({b.unit})", f"ladder {list(b.sizes)}" if b.sizes else "no ladder could be run"),
    ]
    if b.sizes:
        lines.append(_row("", f"old: {list(b.incumbent_counts)} → {b.incumbent_class}"))
        lines.append(_row("", f"new: {list(b.candidate_counts)} → {b.candidate_class}"))
        lines.append(
            _row("", f"ratio at top: {b.ratio_at_top:.3f}  (new / old, {b.unit}; Python-level work only)")
        )
    gate = (
        "0 on every ladder input, and the verdict is PRESERVED" if b.delta_zero else "NONZERO — inadmissible"
    )
    lines.append(_row("", f"delta gate: {gate}"))
    lines.append(_row("", f"disposition: {b.disposition}"))
    if b.note:
        lines.append(_row("", b.note))
    if b.disposition == "unmeasurable":
        lines.append("")
        lines.append("       the paired read could not measure — see the note above; a PRESERVED rewrite")
        lines.append("       with an unmeasurable payoff exits 3 (invalid measurement), never 0.")
    return "\n".join(lines)


def _run_verify_rewrite(args, file, function) -> int:
    from .rewrite import (
        _RECEIPT_SCHEMA,
        RewriteReceipt,
        RewriteVerification,
        receipt_load_refusal,
        verify_rewrite,
        verify_rewrite_exit,
    )

    def _invalid(reason: str) -> int:
        """Emit INVALID_RECEIPT through the SAME channel a real verdict uses (#57).

        The load boundary raised, so a corrupt or foreign receipt reached the user as a
        Python traceback — and under ``--json`` as NOTHING AT ALL, since the exception
        escaped before anything was printed. A caller cannot consume a refusal the tool
        never emitted. Every ending of this command is a `RewriteVerification`, including
        the ones where no verification could begin.
        """
        res = RewriteVerification(
            verdict="INVALID_RECEIPT",
            function=f"{file}::{function}",
            proof_replayed="",
            new_dimensions=(),
            differences=(),
            abstentions=(),
            note=reason,
        )
        causes = [rewrite_exit_cause(res.verdict, "")]
        code = verify_rewrite_exit(res.verdict)  # INVALID_RECEIPT is the world's (2): regenerate the receipt
        # W1: the refusal endings need this MORE than the happy one. INVALID_RECEIPT, STALE_RECEIPT
        # and BASIS_MOVED all exit 2, so the ledger's `exit` field cannot tell them apart — and
        # "you got STALE_RECEIPT three times" names what to stop doing where "you ran this three
        # times" does not. That gap is exactly what `outcome` exists to carry.
        observe("outcome", "verify-rewrite", res.verdict)
        if args.json:
            return _emit_json(asdict(res), code, causes)
        print("\n".join(page_at_exit(_format_rewrite(res).split("\n"), code, causes)))
        return code

    try:
        with open(args.receipt_path, encoding="utf-8") as fh:
            _text = fh.read()
    except OSError as exc:
        return _invalid(f"unreadable_receipt: {exc}")
    _reason = receipt_load_refusal(_text, _RECEIPT_SCHEMA)
    if _reason:
        return _invalid(_reason)
    try:
        receipt = RewriteReceipt.from_json(_text)
    except (TypeError, ValueError) as exc:
        # Residual. `receipt_load_refusal` names every failure derivable from the TEXT, but
        # construction can still reject a shape it does not model — an unexpected key, a
        # field whose type it does not inspect. Catching here keeps the promise that no
        # input reaches the user as a traceback, instead of assuming that list is total.
        return _invalid(f"bad_fields: {exc}")
    result = verify_rewrite(
        receipt, file, function, args.project_root, notify=None if args.json else _notify_stderr
    )
    # THE EXIT (B-exit): the verdict's cause — an ABSTAIN by the cause that decided it, each with its
    # owner's code — and, with --budget (§14.3 slice 7), the paired read's cause riding BENEATH it: a
    # PRESERVED rewrite whose payoff could not be measured adds `budget_unmeasurable` (1, a typed refusal of
    # the budget claim). The gate owns validity; the budget is only ever the payoff.
    causes = [rewrite_exit_cause(result.verdict, result.reason)]
    code = verify_rewrite_exit(result.verdict, result.reason)
    # W1. Eight verdicts over four exit codes — CHANGED/UNREVIEWED share 1, and the four receipt
    # failures share 2 — so the verdict carries what `exit` structurally cannot. That NON-1:1 mapping
    # is the criterion for wiring `outcome` at all: where a verb's named ending is recoverable from
    # its exit code, this field would only duplicate a column the ledger already has.
    observe("outcome", "verify-rewrite", result.verdict)
    # (#93) `--learn` asked once, here, so the page and `--json` can carry the named outcome: the two
    # skips are distinct "so a reader sees WHY nothing was learned" (`learn_disposition`'s docstring).
    from .censor import learn_disposition

    learning = learn_disposition(result.verdict, args.learn)
    budget = None
    if getattr(args, "budget", False):
        from .budget import budget_exit_cause

        budget = _paired_budget(receipt, file, function, args.project_root, result.verdict == "PRESERVED")
        if budget_cause := budget_exit_cause(result.verdict, budget.disposition):
            causes.append(budget_cause)
        code = exit_code(causes)
    if args.json:
        # WRAP, not early-return: the --learn persistence below runs under --json too.
        payload = asdict(result)
        if budget is not None:
            payload["budget"] = asdict(budget)
        if args.learn:
            payload["learn_disposition"] = learning
        print(json.dumps(_with_exit(payload, code, causes), indent=2, default=str))
    else:
        page = _format_rewrite(result).split("\n")
        if budget is not None:
            page += _format_budget_block(budget).split("\n")
        print("\n".join(page_at_exit(page, code, causes)))
    # --learn (#17): a CHANGED rewrite is §9's SECOND spine source. `learn_disposition` is the
    # pure gate (flag off → skip_disabled; not CHANGED → skip_unchanged); only "learn" harvests
    # the near-misses, κ-scores them over the call graph via the SAME corpus fixpoint `censor
    # --promote` uses, and persists the promoted ones. Reported on stderr so the --json verdict
    # on stdout stays a clean RewriteVerification.
    if learning == "skip_unchanged":
        if not args.json:
            _notify_stderr(
                f"--learn: nothing was learned — the verdict is {result.verdict}, and only a CHANGED rewrite "
                "carries rejected-rewrite near-misses"
            )
    elif learning == "learn":
        from .atomic_store import StoreRefused
        from .censor import censors_from_verification
        from .promotion_ledger import corpus_fixpoint, ledger_key, load_ledger, save_ledger

        censors = censors_from_verification(f"{file}::{function}", result)
        promoted = corpus_fixpoint(args.project_root, censors)["promoted"] if censors else []
        store = load_ledger(args.project_root)
        for e in promoted:
            store[ledger_key(e.censor)] = e
        try:
            save_ledger(args.project_root, store)
        except StoreRefused as exc:
            # The verdict stands and keeps its exit code; the learning is what did not happen, so it
            # must not be announced (EP-A3c). The writer has already named the store and the refusal.
            _notify_stderr(f"--learn: nothing was learned — {exc.path} was NOT written ({exc.code})")
        else:
            if not args.json:
                _notify_stderr(
                    f"learned {len(promoted)} censor(s) from the rejected rewrite "
                    f"({len(censors)} near-miss candidate(s)) → .detective/censors.json"
                )
    # PRESERVED passes (0); CHANGED/UNREVIEWED are a determined gap (1); an unusable receipt is the world's
    # to regenerate (2); each ABSTAIN takes its own cause's code; a PRESERVED rewrite whose --budget read
    # could not measure is a typed refusal of the budget claim (1). CI branches on the code, and a --json
    # consumer on `exit_meaning` and `exit_causes`.
    return code


def _run_receipt(args, file, function) -> int:
    from .rewrite import make_receipt

    proof: list = []
    rec = make_receipt(file, function, args.project_root, notify=_notify_stderr, proof_out=proof)
    text = rec.to_json()
    if getattr(args, "out", None):
        from .atomic_store import atomic_write_text

        # Atomic (EP-A4): a receipt is the pre-rewrite snapshot a later verify-rewrite depends on.
        atomic_write_text(args.out, text + "\n")
        _notify_stderr(f"receipt written: {args.out}  (proof status: {rec.proof_status})")
    else:
        print(text)
    # A valid baseline receipt needs BOTH a mutation-complete proof AND a green verification of it
    # (issue #37): either alone is a weak baseline verify-rewrite must not treat as sound, so this
    # is AND, not OR. A weak receipt is caught at creation, not silently trusted later — and since B-exit
    # its exit names the cause BY ITS OWNER, where every cause used to share 3 ("re-run"): a failing floor
    # is 1 (fix the test or the code), a module that will not import 2, a cut 3 (entry 70).
    return exit_code(
        receipt_exit_causes(rec.proof_status, rec.functionally_complete, proof[0] if proof else None)
    )


def receipt_exit_causes(proof_status: str, functionally_complete: bool, conv) -> list[str]:
    """Every cause behind a receipt's baseline standing, for the exit table (B-exit).

    A valid baseline (the proof ``passed`` and is functionally complete) is ``clean``. A weak one takes the
    causes of the converge it was taken over — the floor, a load failure, a cut, the gaps, an unverified
    basis — without its line gaps, which do not bear on a receipt. A weak baseline none of those explains
    is ``receipt_proof_not_passed`` (3): it can never read as clean."""
    if proof_status == "passed" and functionally_complete:
        return ["clean"]
    causes = ["floor_failing"] if proof_status == "floor_failing" else []
    if conv is not None:
        causes += [
            c for c in _converge_causes(conv) if c not in ("uncovered_line", "uncovered_line_unwitnessed")
        ]
    if exit_code(causes) == 0:
        causes.append("receipt_proof_not_passed")
    return list(dict.fromkeys(causes))


def _run_diagnose(args, file, function) -> int:
    from .engine import diagnose

    scope = diagnose(
        file,
        function,
        args.project_root,
        progress=_stream_progress(function),
        trace_progress=_stream_trace_progress(function),
        # BOTH budgets, always. `--trace-budget` used to stop here while its session sibling
        # went through, so the per-test cap silently stayed at the default however the user
        # set it. It also has to arrive for the verdict cache to be keyed honestly: the key
        # identifies the budget regime a result was measured under, and a flag that reaches
        # the seam but not this call would change the answer without changing the key.
        trace_budget_s=_trace_budget(args),
        trace_session_budget_s=_trace_session_budget(args),
        include_shaped=args.include_shaped,
        two_sign=args.two_sign,
    )
    # A REPORTING verb (B-exit): it exits 0 over whatever it found, and the page names it.
    if args.json:
        return _emit_causes(asdict(scope), ["reported"])
    print(_format_scope(scope, UniverseOptions.of(args)))
    return _exit_for("reported")


def _run_censor(args) -> int:
    # Path-based + static (an AST call-site + call-graph pass), so it lands with the other advisory
    # verbs ABOVE _split_target — it carries `path`, not `target`, and never opens a live session.
    from .atomic_store import StoreRefused
    from .censor import harvest_corpus_censors, score_censor
    from .promotion_ledger import (
        build_ledger,
        corpus_fixpoint,
        ledger_key,
        load_ledger,
        save_ledger,
    )

    if args.list:
        try:
            entries = load_ledger(args.project_root, strict=True)
        except StoreRefused as exc:
            return _store_refused(args, args.path, exc)
        if args.json:
            return _emit_json(
                {
                    "kind": "censor-ledger",
                    "count": len(entries),
                    "entries": {
                        k: {
                            "censor": asdict(e.censor),
                            "kappa": e.kappa,
                            "state": e.state,
                            "generation": e.generation,
                        }
                        for k, e in entries.items()
                    },
                },
                0,
            )
        print(_format_censor_list(entries))
        return 0

    censors = harvest_corpus_censors(args.project_root, args.path)
    if args.promote:
        result = corpus_fixpoint(args.project_root, censors)
        # Persist the promoted censors into the ledger (merge with any existing entries).
        try:
            store = load_ledger(args.project_root, strict=True)
            for e in result["promoted"]:
                store[ledger_key(e.censor)] = e
            save_ledger(args.project_root, store)
        except StoreRefused as exc:
            return _store_refused(args, args.path, exc)
        if args.json:
            return _emit_json(
                {
                    "kind": "censor-promote",
                    "proposed": len(censors),
                    "generations": result["generations"],
                    "n_demoted": result["n_demoted"],
                    "self_teaching": result["self_teaching"],
                    "promoted": [
                        {
                            "key": ledger_key(e.censor),
                            "censor": asdict(e.censor),
                            "kappa": e.kappa,
                            "generation": e.generation,
                        }
                        for e in result["promoted"]
                    ],
                },
                0,
            )
        print(_format_censor_promote(result, len(censors)))
        return 0

    ledger = build_ledger(args.project_root, censors)
    # Per-censor disposition at the conservative σ̂ default (retains plurality): propose / abstain /
    # refuse — the same score_censor the fixpoint gates on, shown so a reader sees WHY each ranks.
    rows = [
        (ledger_key(e.censor), e.censor, e.kappa, score_censor(e.censor, e.kappa or 0, 1)) for e in ledger
    ]
    if args.json:
        return _emit_json(
            {
                "kind": "censor-proposal",
                "proposed": len(censors),
                "censors": [
                    {
                        "key": k,
                        "func_key": c.func_key,
                        "kind": c.kind,
                        "subject": c.subject,
                        "source": c.source,
                        "kappa": kap,
                        "disposition": disp,
                    }
                    for k, c, kap, disp in rows[: args.top]
                ],
            },
            0,
        )
    print(_format_censor_proposal(rows, total=len(censors), top=args.top))
    return 0


def _run_parsimony(args) -> int:
    from .parsimony_map import parsimony_plan, score_path

    # DEPRECATED as a verb (§14.3): the map is `plan`'s verdict distribution, and the --plan queue is
    # the plan's residual. Runs UNCHANGED for one release so no consumer breaks; says so on stderr —
    # the advisory channel — never on stdout, which stays the report / --json.
    sys.stderr.write(
        "detective parsimony is DEPRECATED — run `detective plan <path>`: the same static read, with every "
        "region's verdict, behavior status, price and gate, and the residual named. This verb runs "
        "unchanged for one release, then goes.\n"
    )
    score = score_path(args.path, args.project_root)
    if getattr(args, "plan", False):
        # A work QUEUE, not the map (issue #51): flagged functions grouped by module (one trace
        # per group), worst-first, so a driver spends a finite budget where it pays off first.
        if args.json:
            groups = parsimony_plan(score)
            return _emit_json(
                {
                    "kind": "parsimony-plan",
                    "note": "schedule (advisory) — ranks no quality, proves nothing, writes no project files",
                    "functions": score.functions,
                    "flagged": score.flagged,
                    "trace_groups": len(groups),
                    "groups": [
                        {
                            "module": module,
                            "one_baseline_trace": True,
                            "targets": [
                                {"target": r.qualname, "smells": r.smells, "detail": r.detail} for r in reads
                            ],
                        }
                        for module, reads in groups[: args.top]
                    ],
                },
                0,
            )
        print(_format_parsimony_plan(score, top=args.top))
        return 0
    if args.json:
        print(json.dumps(_with_exit(asdict(score), 0), indent=2, default=str))
    else:
        print(_format_parsimony_map(score, top=args.top))
    return 0


def _run_survey(args) -> int:
    from .survey import render_survey, survey_scan_status, survey_source

    requested = args.path if os.path.isabs(args.path) else os.path.join(args.project_root, args.path)
    if os.path.isdir(requested):
        paths = sorted(
            os.path.join(dirpath, name)
            for dirpath, _dirs, files in os.walk(requested)
            for name in files
            if name.endswith(".py")
        )
    else:
        paths = [requested]

    failed: list[dict[str, str]] = []
    scanned: list[tuple[str, list]] = []
    for path in paths:
        try:
            with open(path, encoding="utf-8") as handle:
                source = handle.read()
            findings = survey_source(source)
        except (OSError, SyntaxError, UnicodeError) as exc:
            failed.append({"path": path, "reason": f"{type(exc).__name__}: {exc}"})
            continue
        scanned.append((path, findings))

    status = survey_scan_status(len(scanned), len(failed))
    causes = ["clean"] if status == "observed" else ["survey_unexamined"]
    status_code = exit_code(causes)
    if args.json:
        return _emit_json(
            {
                "kind": "survey",
                "scan_status": status,
                "unexamined": failed,
                "note": "static advisory — proposes extractions, performs none, writes no project files",
                "trapped": sum(len(f) for _p, f in scanned),
                "files": [
                    {
                        "path": path,
                        "findings": [
                            {
                                "qualname": f.qualname,
                                "lineno": f.lineno,
                                "disposition": f.disposition,
                                "detail": f.detail,
                            }
                            for f in findings
                        ],
                    }
                    for path, findings in scanned
                ],
            },
            status_code,
            causes,
        )

    single = len(scanned) == 1
    blocks: list[str] = []
    for path, findings in scanned:
        # For a directory, show only the files that trapped something; for one file, always report
        # (so "nothing trapped" is a stated clean bill, not silence).
        if findings or single:
            blocks.extend(render_survey(path, findings))
            blocks.append("")
    if not blocks:
        blocks = [
            f"{args.path} — survey · 0 trapped pure decisions across "
            f"{len(scanned)} file(s)   (static advisory)"
        ]
    blocks.extend(f"{f['path']} — UNEXAMINED: {f['reason']}" for f in failed)
    print("\n".join(blocks).rstrip())
    return status_code


def _run_extract(args, file, function) -> int:
    from .extract import extract_proposal, render_extract

    root = os.path.abspath(args.project_root)
    full = file if os.path.isabs(file) else os.path.join(root, file)
    try:
        with open(full, encoding="utf-8") as handle:
            source = handle.read()
        proposal = extract_proposal(source, function)
    except LookupError as exc:
        if args.json:
            return _emit_causes({"kind": "extract", "error": str(exc)}, ["target_not_found"])
        print(f"{file} — extract: {exc}")
        return _exit_for("target_not_found")
    except (OSError, UnicodeError) as exc:
        # A file we cannot read / parse is the world's (2), STATED not raised — extract is advisory and
        # always ends with a clean message, never a traceback (Finding D).
        if args.json:
            return _emit_causes({"kind": "extract", "error": f"unreadable: {exc}"}, ["target_not_found"])
        print(f"{file} — extract: could not read the file ({exc})")
        return _exit_for("target_not_found")
    except SyntaxError as exc:
        if args.json:
            return _emit_causes({"kind": "extract", "error": f"unparseable: {exc}"}, ["target_unparseable"])
        print(f"{file} — extract: could not parse the file ({exc})")
        return _exit_for("target_unparseable")

    if args.json:
        payload: dict = {
            "kind": "extract",
            "note": "static advisory — proposes an extraction, performs none, writes nothing to your project",
            "trapped": proposal is not None,
        }
        if proposal is not None:
            payload["proposal"] = {
                "qualname": proposal.qualname,
                "lineno": proposal.lineno,
                "disposition": proposal.disposition,
                "trapped_params": list(proposal.trapped_params),
                "proposed_name": proposal.proposed_name,
                "primitive_inputs": list(proposal.primitive_inputs),
                "unresolved_inputs": list(proposal.unresolved_inputs),
            }
        return _emit_json(payload, 0)

    print("\n".join(render_extract(file, proposal)))
    return 0


def _run_plan(args) -> int:
    """`detective plan` (§14.3 / §14.7): the STYLE layer's entry verb. STATIC — no live session, no
    mutant — over a tree (`path`) or ONE region (`file.py::function`); writes nothing but the report
    file. The resolution — the regime check on the `::` form, the narrowing to one region, the
    preconditions — is `plan.resolve_plan`, shared with the MCP `plan` tool so the two surfaces cannot
    drift; this function spells the refusals and the report on the terminal's two channels. Exit: the
    pinned `plan.plan_exit` — 0 for a completed read whatever it found, 2 for a precondition, never 1
    (there is no gap on this layer, only a residual)."""
    from .plan import NO_SUCH_FUNCTION, NOTHING_TO_READ, REGIME_CONFLICT, plan_exit, resolve_plan

    root = os.path.abspath(args.project_root)
    target = args.target
    if "::" in target:
        _split_target(target, root)  # the CLI's own menu on a malformed `::` target (SystemExit)
    res = resolve_plan(target, root, args.budget, args.write_dir)
    code = plan_exit(
        res.refusal == REGIME_CONFLICT, res.refusal == NO_SUCH_FUNCTION, res.refusal == NOTHING_TO_READ
    )
    if res.refusal == REGIME_CONFLICT:
        if args.json:
            return _emit_json(
                {
                    "verdict": "REFUSED",
                    "reason": REGIME_CONFLICT,
                    "target": target,
                    "module": getattr(res.regime, "module", None),
                    "detail": _format_conflicts(res.regime, target).strip(),
                },
                code,
            )
        sys.stdout.write(_format_conflicts(res.regime, target))
        return code
    if res.refusal or res.assembly is None:
        msg = f"detective: {res.detail}"
        if args.json:
            return _emit_json(
                {"verdict": "REFUSED", "reason": res.refusal, "target": target, "detail": msg}, code
            )
        sys.stderr.write(msg + "\n")
        return code
    assembly = res.assembly

    # The full report is ALWAYS written (the archive; a file has no scrolling cost) — the terminal
    # gets the terse block unless --full asks for the whole thing, the same tiering `converge` uses.
    report_path = _write_converge_report(root, assembly.scope, _format_plan_full(assembly), prefix="plan")
    if args.json:
        return _emit_json(_plan_payload(assembly, report_path), code)
    if args.full:
        print(_format_plan_full(assembly, report_path))
    else:
        print(_format_plan_terse(assembly, report_path, top=args.top))
    return code


def regime_outcome(conflict: str, migration_applied: bool, migration_needed: bool) -> str:
    """What a `regime` run ended in, as a named code (pure — pinned).

    W1's criterion, applied: `_run_regime` returns 2 for ANY conflict and 0 otherwise, so the exit
    code cannot say WHICH — and the kinds have different fixes. `regime --migrate` is also an
    instruction an operator repeats, which is the second half of the criterion: after a migration
    the conflict should be GONE, so getting the same code again means the migration did not reach
    the cause, and that is a spiral worth naming rather than a re-read.

      <the conflict kind>    passed through VERBATIM, never renamed. The regime's own vocabulary is
                             what `doctor`'s green axis consumes and what `regime` prints; a second
                             spelling here would make one state read as two across surfaces.
      "migrated"             a migration was applied on this run.
      "migration_available"  clean, but the plan says something could be migrated. Distinct from
                             `clean` because "nothing to do" and "something to do that you have not
                             done" are different facts about the operator.
      "clean"                nothing to fix and nothing to offer.
    """
    if conflict:
        return conflict
    if migration_applied:
        return "migrated"
    if migration_needed:
        return "migration_available"
    return "clean"


def _run_regime(args) -> int:
    from dataclasses import asdict as _asdict

    from .regime import apply_migration, plan_migration, resolve_regime

    target_file = _split_target(args.target, args.project_root)[0] if args.target else None
    regime = resolve_regime(args.project_root, target_file, plugins=True)
    plan = plan_migration(regime)
    applied: tuple[str, ...] = ()
    if args.migrate:
        # por qué no los dos: cross-check the static precedence mirror (regime.config_file)
        # against the config file pytest ITSELF reports. Agreement is the standard case;
        # divergence means a non-standard/version-specific config — register into pytest's own
        # file and WARN, rather than silently declaring into one pytest ignores.
        from .regime import _resolved_for_file, pytest_configfile_live, reconcile_config_file

        _root = os.path.abspath(args.project_root)
        _chosen, _divergence = reconcile_config_file(regime.config_file, pytest_configfile_live(_root))
        _override = _resolved_for_file(_root, _chosen) if _divergence else None
        applied = apply_migration(plan, _override)
        if _divergence:
            print(f"  ⚠ {_divergence}", file=sys.stderr)
        # Re-read: the report must describe the tree as it IS now, not as it was before we
        # wrote to it. Reporting the pre-migration regime after migrating is how a tool
        # tells you it fixed something and shows you the evidence that it did not.
        regime = resolve_regime(args.project_root, target_file, plugins=True)
        plan = plan_migration(regime)
    # W1. Every conflict KIND exits 2, so the ledger's `exit` cannot tell shadowed-target from
    # conftest-collision — and after a `--migrate` the conflict should be gone, which makes the same
    # code twice a migration that did not reach the cause rather than a re-read.
    outcome = regime_outcome(
        str(regime.conflicts[0]) if regime.conflicts else "",
        bool(applied),
        bool(getattr(plan, "needed", False)),
    )
    observe("outcome", "regime", outcome)
    if args.json:
        return _emit_json(
            {
                "regime": _asdict(regime),
                "applied": list(applied),
                "decision": _decision_payload(_regime_decision(regime, plan, args.target, outcome)),
            },
            exit_code(["regime_conflict" if regime.conflicts else "clean"]),
            ["regime_conflict" if regime.conflicts else "clean"],
        )
    print(_format_regime(regime, plan, applied, args.target))
    # A conflict is the answer, not a crash: the world's code (B-exit) so a script can gate on it, the
    # same code every other command returns when it refuses for the same reason.
    return exit_code(["regime_conflict" if regime.conflicts else "clean"])


def _confirm_prune(root: str) -> bool:
    """Ask before deleting history. Returns False on anything that is not an explicit yes.

    A non-interactive stdin (a pipe, CI) answers NO rather than defaulting to destructive — the
    safe direction, and the reason `--yes` exists for the scripted case that genuinely wants it.
    """
    from . import ledger as _L

    try:
        n = len(_L.read_recent(root, limit=100000))
        reply = input(f"delete {n} recorded invocation(s) at {_L.ledger_path(root)}? [y/N] ")
    except (EOFError, OSError, KeyboardInterrupt):
        return False
    return reply.strip().lower() in ("y", "yes")


def _doctor_yellow_section(target_file: str, function: str) -> tuple[str, list[str], list]:
    """(code, rendered lines, findings) for the taste axis.

    §7.4: yellow costs a static pass, so it runs for a TARGET and degrades at directory scope —
    with the reason NAMED, the way `plan` reports `regime — unread`. A silent skip here would be
    the same defect as an empty process section. With no target the code stays `clear` for the
    mix and the observation, as it always has; `doctor --json` reports the axis `not_read`
    (`doctor_axis_code`), never clear."""
    if target_file:
        yellow_code, findings = _doctor_yellow(target_file, function)
        return yellow_code, _render_doctor_yellow(yellow_code, findings, target_file), findings
    return (
        "clear",
        [
            _row("YELLOW — taste", "not read"),
            _row("· Why", "no target given. Taste costs a static pass per function, so it is"),
            _row("", "read for a TARGET rather than swept over a repository — name one:"),
            _row("", "detective doctor <file.py>   or   detective survey <path>"),
        ],
        [],
    )


def _doctor_target(raw: str, root: str) -> tuple[str, str, str]:
    """(func_key, target_file, function) from doctor's optional target — ("", "", "") when absent.

    `_split_target` returns the file ALREADY relative to the project root, which is exactly the
    certificate ledger's key form. Re-relativising it here produced a `../../..` path that matched
    nothing, so the recorded-failure branch was unreachable and a ledger recording
    `target_load_failed` rendered `clean`. Caught by driving the real command at the branch rather
    than trusting the unit tests, which never went near it — "validate end-to-end through the real
    command", verbatim.
    """
    if not raw:
        return "", "", ""
    if "::" in raw:
        rel_file, function = _split_target(raw, root)
        target_file = rel_file if os.path.isabs(rel_file) else os.path.join(root, rel_file)
        return f"{rel_file}::{function}", target_file, function
    return "", (raw if os.path.isabs(raw) else os.path.join(root, raw)), ""


def _prune_history(args) -> tuple[str, int] | None:
    """Prune the invocation history, or explain why it was left alone. Returns (path, bytes) only
    when something was actually removed.

    Its own function because it is the ONE destructive thing in this tool and the only one that
    asks: everything `purge` removes is regeneratable by re-running, and history is not — a re-run
    appends a new entry and cannot reproduce the one that recorded what you did an hour ago.
    Founder ruling 2026-09-09: the escape exists and it asks.
    """
    from . import ledger as _L

    if not _L.ledger_available(args.project_root):
        print("no invocation history to prune.")
        return None
    if not (getattr(args, "yes", False) or args.json or _confirm_prune(args.project_root)):
        print("left the invocation history alone.")
        return None
    path, size = _L.prune(args.project_root)
    return (path, size) if path else None


def _run_purge(args) -> int:
    from Wesker.memory_guard import purge_caches

    from . import verdict_cache as _vc

    # BOTH packages. Wesker's purge knows `.wesker/`; ours knows `.detective/`. Neither can
    # know the other's, and a command that purges one of two caches while announcing "a clean
    # state" is worse than one that purges neither — the user acts on the claim.
    w_removed, w_reclaimed = purge_caches(args.project_root)
    d_removed, d_reclaimed = _vc.purge(args.project_root)
    removed = tuple(w_removed) + tuple(d_removed)
    reclaimed = w_reclaimed + d_reclaimed
    # --prune: the ONE destructive thing in this tool, and the only one that asks. Everything above
    # is regeneratable by re-running — purge's own criterion, and why it needs no confirmation.
    # History is not: a re-run appends a new entry and cannot reproduce the one that recorded what
    # you did an hour ago. Founder ruling 2026-09-09 — the escape exists and it asks, because "it
    # should only be removed if there's no possible way for a mistake in operation, which is
    # obviously far away".
    pruned = _prune_history(args) if getattr(args, "prune", False) else None
    if args.json:
        payload = {"removed": list(removed), "reclaimed_bytes": reclaimed}
        if pruned:
            payload["pruned_history"] = {"path": pruned[0], "bytes": pruned[1]}
        return _emit_json(payload, 0)
    if removed:
        print(f"purged {len(removed)} cache file(s), reclaimed {reclaimed // 1024} KB:")
        for path in removed:
            print(f"  - {path}")
    else:
        print("nothing to purge — no cached analysis found (a clean state)")
    if pruned:
        # Reported apart from the cache count on purpose: history is not cache, which is exactly why
        # it survives an ordinary purge, and folding it into that number would undo the distinction
        # at the one surface where the user can see it.
        print(f"pruned the invocation history ({pruned[1] // 1024} KB) — {pruned[0]}")
        print("  this run is now its first entry; there is no undo.")
    return 0


def _doctor_green(root: str, target_file: str) -> tuple[str, dict]:
    """Gather GREEN and name its disposition. Returns (code, facts) — never raises.

    Ordered so the CHEAP consumption happens first and the subprocess probe is paid for only when
    something is actually missing here: `found_elsewhere` shells out once per candidate interpreter,
    and a clean run must not pay for that.
    """
    from . import doctor as _doc
    from .regime import resolve_regime

    facts: dict = {"probed_target": target_file}
    try:
        conflicts = resolve_regime(root).conflicts
    except Exception:  # noqa: BLE001
        conflicts = ()
    facts["regime_conflict"] = conflicts[0] if conflicts else ""
    # (#98) Disclosed beside the green facts and consumed by NO decision below: it changes neither the
    # code nor the exit status. `None` is "could not be read", distinct from "none auto-load".
    try:
        facts["ambient_plugins"] = resolve_regime(root, plugins=True).ambient_plugins
    except Exception:  # noqa: BLE001
        facts["ambient_plugins"] = None
    facts["pytest_importable"] = _doc.pytest_importable()
    imports = _doc.target_imports(target_file) if target_file else ()
    facts["missing"] = _doc.missing_here(imports) if imports else ()
    facts["elsewhere"] = (
        _doc.found_elsewhere(facts["missing"], _doc.candidate_interpreters(root)) if facts["missing"] else {}
    )
    # (#151) The signpost's rule: the target file's own present functions at their current digest;
    # no target reads none.
    recorded = _doc.target_recorded_cut_reasons(root, target_file)
    facts["recorded"] = recorded
    code = _doc.setup_disposition(
        facts["regime_conflict"],
        facts["pytest_importable"],
        facts["missing"],
        tuple(facts["elsewhere"]),
        "target_load_failed" in recorded,
        "collection_incomplete" in recorded,
    )
    return code, facts


def _render_doctor_green(code: str, facts: dict) -> list[str]:
    """GREEN's rows, then the auto-loaded pytest plugins the project never declared (#98): the same rows
    `regime` prints (`plugins.plugin_rows`), appended whatever the code, because they change neither the
    code nor the exit status. A facts dict with no key is 'not read', which prints nothing."""
    from .plugins import plugin_rows

    return [
        *_doctor_green_rows(code, facts),
        *(_row(label, text) for label, text in plugin_rows(facts.get("ambient_plugins"))),
    ]


def _doctor_green_rows(code: str, facts: dict) -> list[str]:
    """GREEN's rows. Every branch names the FIX, because a diagnosis whose remedy the reader has to
    infer is the gap doctor exists to close."""
    out = [_row("GREEN — setup", code)]
    if code == "clean":
        out.append(_row("", "no setup damage found in what was looked at (not a certificate)"))
        return out
    if code == "regime_conflict":
        out += [
            _row(_THE_FINDING_ROW, f"the regime reports {facts['regime_conflict']}"),
            _row(_WHY_FIRST_ROW, "every verdict from this repo is untrustworthy — not worse, WRONG"),
            _row(_FIX_ROW, "detective regime   # it names the conflict and the migration"),
        ]
    elif code == "no_pytest":
        out += [
            _row(_THE_FINDING_ROW, f"this interpreter cannot import pytest: {sys.executable}"),
            _row(_WHY_FIRST_ROW, "Detective opens a LIVE pytest session; without it nothing can run"),
            _row(_FIX_ROW, "run detective from a venv that has pytest AND the project's deps"),
        ]
    elif code in ("deps_elsewhere", "deps_missing"):
        elsewhere = facts["elsewhere"]
        for name in facts["missing"]:
            where = elsewhere.get(name)
            out.append(_row("· Not importable", f"{name}   (by this run's interpreter)"))
            if where:
                out.append(_row("  …but present in", where))
        out.append(_row("· This run uses", sys.executable))
        if elsewhere:
            out += [
                _row("· Why this matters", "you do not have an INSTALLATION problem — you have a"),
                _row("", "PROPAGATION problem. The package exists on this machine and is"),
                _row("", "invisible to this run, so installing it again moves you AWAY"),
                _row("", "from the fix. The tool's 'No module named ...' is true, and the"),
                _row("", "premise it invites — you do not have it — is false."),
                _row(_FIX_ROW, "install into THIS interpreter, or run detective under the one"),
                _row("", "that already has it (detective regime names the one in use)."),
            ]
        else:
            out += [
                _row(_FIX_ROW, "install the missing package(s) into this interpreter, then re-run."),
                _row("", "Not found under any interpreter this probe is allowed to ask."),
            ]
    elif code in ("stale_load_failure", "stale_collection_failure"):
        from .validity import cut_reason_sentence

        reason = "target_load_failed" if code == "stale_load_failure" else "collection_incomplete"
        out += [
            _row("· Recorded", f"a prior run recorded {reason}"),
            _row("· What it means", cut_reason_sentence(reason)),
            _row("· But right now", "nothing in this environment reproduces it — the record may be"),
            _row("", "stale. Re-run the command that produced it before repairing anything."),
        ]
    return out


# The four flagged dispositions `survey_disposition` can return, in ITS order — the argument order
# `taste_disposition` expects. One tuple so the counts and the parameters cannot drift apart, which
# is the whole failure mode of passing four positional ints.
_TASTE_CODES = ("extractable_core", "impure_body", "trapped_by_imports", "unresolved_param")


def _doctor_yellow(target_file: str, function: str) -> tuple[str, list]:
    """Gather YELLOW and name the ceiling. Returns (code, findings) — never raises.

    Consumes `survey.survey_source` rather than re-deriving anything: yellow is the axis that needed
    no new machinery, because survey already answers exactly this question per function.
    """
    from .doctor import taste_disposition
    from .survey import survey_source

    try:
        with open(target_file, encoding="utf-8") as fh:
            findings = survey_source(fh.read())
    except (OSError, SyntaxError, ValueError):
        return "nothing_to_read", []
    if function:
        findings = [f for f in findings if f.qualname == function or f.qualname.endswith(f".{function}")]
    counts = {d: sum(1 for f in findings if f.disposition == d) for d in _TASTE_CODES}
    # `survey_source` returns only FLAGGED functions, so a file with three clean functions yields an
    # empty list — indistinguishable here from a file with none. Both are honestly "nothing in the
    # way was found", which is `clear`; the count that matters is what was FLAGGED.
    scanned = max(len(findings), 1)
    return taste_disposition(scanned, *(counts[d] for d in _TASTE_CODES)), findings


def _render_doctor_yellow(code: str, findings: list, target_file: str) -> list[str]:
    """YELLOW's rows. Never damage — a CEILING, and every row says how to raise it."""
    out = [_row("YELLOW — taste", code)]
    if code == "nothing_to_read":
        out.append(_row("", "no readable functions in the target — nothing to cap"))
        return out
    if code == "clear":
        out.append(_row("", "nothing found is capping what converge can reach here"))
        out.append(_row("", "(a ceiling report, never a claim that the code is good)"))
        return out
    for f in findings[:6]:
        out.append(_row(f"· {f.disposition}", f"line {f.lineno}  {f.qualname}"))
        if f.detail:
            out.append(_row("", f.detail))
    if len(findings) > 6:
        out.append(_row("", f"… (+{len(findings) - 6} more)"))
    rel = os.path.basename(target_file)
    out += [
        _row(_WHY_IT_MATTERS_ROW, "none of this is broken. It caps how much of Detective this code"),
        _row("", "lets you reach — the pure decision is there, converge cannot get to it."),
        _row("· Raise it", f"detective survey '{rel}'          # the full map"),
        _row("", f"detective extract '{rel}::<fn>'   # the concrete extraction"),
    ]
    return out


def _doctor_red(root: str) -> tuple[str, dict]:
    """Gather RED and name the disposition. Returns (code, facts) — never raises."""
    from .doctor import process_disposition, red_facts

    facts = red_facts(root)
    if not facts["available"]:
        return "unavailable", facts
    return process_disposition(facts["drift"], facts["spiral"], facts["order"]), facts


def _order_remedy_rows(facts: dict, verb: str, target: str) -> list[str]:
    """The ordering finding's "Do this" (#111), rendered from `doctor.order_remedy`'s code as
    `red_facts` computed it: one function `converge` accepts, or a sentence naming why there is
    none — never a path echoed into a verb that refuses it."""
    remedy = facts.get("order_remedy") or "no_function"
    region = facts.get("order_region") or ""
    more = int(facts.get("order_more") or 0)
    if remedy in ("converge_target", "converge_region"):
        rows = [_row(_DO_THIS_ROW, f"detective converge '{region}'   # then re-read")]
        if more:
            rows.append(_row("", f"({more} more unpinned function(s) under {target} — converge each,"))
            rows.append(_row("", "then re-read)"))
        return rows
    if remedy == "reread":
        return [
            _row(
                _DO_THIS_ROW,
                f"every function under {target} is pinned — re-read: detective {verb} '{target}'",
            )
        ]
    return [
        _row(_DO_THIS_ROW, f"no function under {target} can be named for converge — the path holds"),
        _row("", "no Python function Detective can read, so nothing there was measured."),
    ]


def _render_doctor_red(code: str, facts: dict) -> list[str]:
    """RED's rows. Completes green rather than standing alone (§2): every row here is about what
    the OPERATOR did, and none of it is a claim about the code."""
    if code == "unavailable":
        return [
            _row("RED — process", "not read"),
            _row("· Why", "no invocation ledger in this project, so what ran before this"),
            _row("", "command is not knowable. Process findings are UNAVAILABLE —"),
            _row("", "which is NOT the same as absent. Run any command here and the"),
            _row("", "next read will have history to work from."),
        ]
    out = [_row("RED — process", code)]
    subject = facts.get("subject") or {}
    verb, target = subject.get("verb", ""), subject.get("target") or ""
    if not subject:
        out.append(_row("", "history exists and records nothing but doctor — nothing to read yet"))
        return out
    what = f"{verb} {target}".strip()
    if code == "clear":
        out.append(_row("· Last read", f"{what} — nothing in the history says you are stuck"))
        out.append(_row("", "(observed process, never approval of it)"))
        return out
    if code == "ground_moved":
        out += [
            _row(_THE_FINDING_ROW, f"{facts['drift']} between your last two runs of {verb}"),
            _row(_WHY_FIRST_ROW, "every other process finding is a comparison BETWEEN runs, and"),
            _row("", "a comparison across changed ground compares different things."),
            _row(_DO_THIS_ROW, "settle the environment, re-run once, then read again."),
        ]
    elif code == "spiral":
        code_note = facts.get("outcome_code") or ""
        named = f" and got `{code_note}` each time" if code_note else ""
        out += [
            _row(_THE_FINDING_ROW, f"you ran `{what}` again with nothing changed{named}"),
            _row(_WHY_IT_MATTERS_ROW, "a re-run is the normal shape of work; a re-run that cannot"),
            _row("", "change its own outcome is a spiral. The instruction you are"),
            _row("", "following cannot move this state — a different one has to."),
            _row(_DO_THIS_ROW, "read the GREEN section above first; if it is clean, the"),
            _row("", "remedy is upstream of this command, not another attempt."),
        ]
    elif code == "order":
        out += [
            _row(_THE_FINDING_ROW, f"{facts['order']} — {what}"),
            _row(_WHY_IT_MATTERS_ROW, "the style pass is CONDITIONAL on behaviour being pinned. A"),
            _row("", "seam proposed over an unpinned function cannot be proven"),
            _row("", "behaviour-preserving, so the read means less than it looks."),
            *_order_remedy_rows(facts, verb, target),
        ]
    elif code == "repeat_no_change":
        out += [
            _row("· Observed", f"one repeat of `{what}` with nothing changed"),
            _row("", "Not a finding — two identical runs is how anyone checks a"),
            _row("", "result. Named so a third would not be a surprise."),
        ]
    return out


def _render_doctor_mix(green_live: bool, red_live: bool, yellow_live: bool) -> list[str]:
    """The mix's own verdict (§3). Silent below two live axes — a product needs two things to
    multiply, and a line printed over a single finding is the line that always appears."""
    from .doctor import mix_product

    product = mix_product(green_live, red_live, yellow_live)
    if product == "none":
        return []
    if product == "suppression":
        return [
            _row("GREEN + RED", "suppression — the mix, not the sum"),
            _row("· The verdict", "the process advice above is VOID. That setup fault outranks it:"),
            _row("", "the instruction you were following could never have worked while"),
            _row("", "the environment is in this state, so repeating it is not the"),
            _row("", "mistake — following it at all is."),
            _row(_DO_THIS_ROW, "fix GREEN. Then re-run the command once and read again."),
            "",
        ]
    if product == "unreliability":
        return [
            _row("GREEN + YELLOW", "unreliability — the mix, not the sum"),
            _row("· First", "fix the setup fault above. Nothing below is trustworthy until you do."),
            _row("· Then RE-DERIVE", "the taste finding was measured through that fault, so re-run"),
            _row("", "this read afterwards rather than acting on it now."),
            "",
        ]
    if product == "ordering":
        return [
            _row("RED + YELLOW", "ordering — the mix, not the sum"),
            _row("· The verdict", "you are about to do the taste half before the correctness half"),
            _row("", "it presupposes. The seam is unprovable until behaviour is pinned."),
            _row(_DO_THIS_ROW, "converge the target first, then take the taste read again."),
            "",
        ]
    return [
        _row("GREEN + RED + YELLOW", "ordered remediation — the mix, not the sum"),
        _row("· First", "fix GREEN. Everything below was measured through it."),
        _row(_THEN_ROW, "re-run the command once — the process finding above may simply"),
        _row("", "dissolve, because it was a symptom of the setup fault."),
        _row("· Last", "re-derive the taste read. Do not act on this one."),
        _row("· Why ordered", "these are not three lists. Fixing them in any other order"),
        _row("", "re-derives findings that were measured through the fault."),
        "",
    ]


def doctor_axis_code(asked: bool, read: bool, code: str) -> str:
    """What `doctor --json` reports for ONE axis: the axis's own code, or ``not_read`` (pure — pinned).

    The page renders an unread axis in words — `not read`, or simply absent under a partial read —
    but the code each axis is computed into starts as its CLEAN code (`clean` for green, `clear` for
    red and yellow), and stays there when the axis is not asked for, or when taste is asked for with
    no target to read. Serialized as it stands, an unread axis would read as a clean one: the one
    thing this surface must never say. Split out so that line is decided, not left to a default.

      "not_read"  the axis was not asked for (a partial read), or was asked for and could not be read
      <code>      the axis was read: its own disposition, passed through verbatim — red's `unavailable`
                  (no ledger to read) included, which is red's own name for a process it cannot see
    """
    if asked and read:
        return code
    return "not_read"


def _run_doctor(args) -> int:
    """`detective doctor` — what is blocking correct USE of the tool (`docs/DOCTOR.md`).

    ADVISORY and it writes nothing to your project. Exit 2 when a GREEN finding is live, 0
    otherwise: "exit codes
    are epistemics, not pass/fail", and the documented `2 = your world is wrong — fix that, not the
    code` IS a setup fault. Always-0 would make this command say nothing is wrong about a fault it
    just found — the blur the project exists to kill. It still never gates a certificate and is not
    in the completeness chain, so the fence holds (founder ruling 2026-09-09, reversing §7.2).

    ``--json`` carries the same read as data, with the same exit code: each axis's code and its
    facts or findings, the axes asked for, and the mix's product — an unread axis as `not_read`.
    """
    root = os.path.abspath(getattr(args, "project_root", ".") or ".")
    raw = getattr(args, "target", None) or ""
    _, target_file, function = _doctor_target(raw, root)
    asked = tuple(h for h in ("green", "red", "yellow") if getattr(args, h, False)) or (
        "green",
        "red",
        "yellow",
    )

    lines = [f"detective doctor · {root}"]
    if raw:
        lines.append(f"  target: {raw}")
    lines.append("")

    green_code = "clean"
    green_facts: dict = {}
    if "green" in asked:
        green_code, green_facts = _doctor_green(root, target_file)
        lines += _render_doctor_green(green_code, green_facts)
        lines.append("")
    green_live = green_code != "clean"
    # NOT-READ IS A REPORTED STATE, never an empty section. Swallowing at WRITE time is right;
    # swallowing at READ time is the thing this project exists to prevent — an empty process section
    # reads as "nothing wrong", which is the one thing it must not say.
    red_code = "clear"
    red: dict = {}
    if "red" in asked:
        red_code, red = _doctor_red(root)
        lines += _render_doctor_red(red_code, red)
        lines.append("")
    yellow_code = "clear"
    yellow_findings: list = []
    if "yellow" in asked:
        yellow_code, yellow_lines, yellow_findings = _doctor_yellow_section(target_file, function)
        lines += yellow_lines
        lines.append("")
    # THE SUPERADDITIVE PRODUCTS (§3) — the part of the herb scheme that is a mechanism rather than
    # a metaphor. Each combination yields a verdict neither component produces alone, and the mix is
    # three lists PLUS the statement of what must be re-derived after the repair and in what order.
    # The three live axes are read once, for the page's mix block and the JSON's `mix` alike.
    mix_green = green_live and "green" in asked
    mix_red = red_code not in ("clear", "unavailable") and "red" in asked
    mix_yellow = yellow_code not in ("clear", "nothing_to_read") and "yellow" in asked
    lines += _render_doctor_mix(mix_green, mix_red, mix_yellow)
    if len(asked) < 3:
        lines.append(_row("PARTIAL READ", f"only {', '.join(asked)} was read — an unread axis may"))
        lines.append(_row("", "invalidate what this reports. The full mix is the default."))
        lines.append("")
    live = green_code != "clean"
    # The ledger's fourth outcome site. Doctor's own read is a process fact — "you ran doctor five
    # times and it said `deps_elsewhere` every time" is precisely what red exists to name, and the
    # command that diagnoses the operator must not be the one verb exempt from being observed.
    observe("outcome", "doctor", f"{green_code}/{yellow_code}")
    if getattr(args, "json", False):
        from .doctor import mix_product

        return _emit_json(
            {
                "target": raw,
                "asked": list(asked),
                "green": {
                    "code": doctor_axis_code("green" in asked, True, green_code),
                    "facts": {
                        **green_facts,
                        "ambient_plugins": None
                        if green_facts.get("ambient_plugins") is None
                        else [asdict(p) for p in green_facts["ambient_plugins"]],
                    },
                },
                "red": {"code": doctor_axis_code("red" in asked, True, red_code), "facts": red},
                "yellow": {
                    "code": doctor_axis_code("yellow" in asked, bool(target_file), yellow_code),
                    "findings": [asdict(f) for f in yellow_findings],
                },
                "mix": mix_product(mix_green, mix_red, mix_yellow),
            },
            exit_code(["setup_fault" if live else "clean"]),
            ["setup_fault" if live else "clean"],
        )
    lines.append(
        "exit 2 — a setup fault is live; fix it before trusting any verdict from this repo"
        if live
        else "exit 0 — no setup damage found in what was read (this is not a certificate)"
    )
    print("\n".join(lines))
    return exit_code(["setup_fault" if live else "clean"])


# The verbs the signpost decorates. Every one is YELLOW in `COMMAND_HERB` and none resolves the
# regime on its own — the two facts that make the line load-bearing there and redundant on the live
# verbs, which `_run_live` already guards. One tuple so five handlers cannot drift apart.
_SIGNPOSTED = ("plan", "survey", "extract", "parsimony", "censor")


def _signpost_target(args, root: str) -> str:
    """The absolute .py file a signposted verb is pointed at, or "" for a directory/other (never
    raises). Split out of `_run` so the dispatch ladder does not grow branches for it — the flat
    ladder's fragility is already named at `_STATIC_COMMANDS`."""
    raw = str(getattr(args, "target", None) or getattr(args, "path", None) or "")
    if not raw:
        return ""
    rel = raw.split("::", maxsplit=1)[0] if "::" in raw else raw
    if not rel.endswith(".py"):
        return ""
    return rel if os.path.isabs(rel) else os.path.join(root, rel)


def _signpost_rows(verb: str, root: str, target_file: str = "") -> list[str]:
    """The per-command signpost (`docs/DOCTOR.md` §4) — never raises, and silent on a clean run.

    A repair system that is not obvious in turn-by-turn output is pointless: the user in the failure
    state is BY DEFINITION the one who does not know what is wrong, so they never think to run the
    diagnostic. This is Finding A's failure mode generalised — `decompose` existed all along marked
    `Next (optional)` and a greenfield user skipped it every time, as did the founder.

    WHY THE STATIC/TASTE COMMANDS AND NOT THE LIVE ONES. Traced 2026-09-09 rather than assumed:
    `_run_live` already resolves the regime and REFUSES on a conflict for both channels, and R1/R3
    already route a load failure to `fix_load`. So the live commands hold their own green awareness.
    The static verbs — plan / survey / extract / parsimony / censor — never resolve the regime at
    all, and every one of them is YELLOW: they emit taste advice with no way of knowing the
    environment makes it meaningless. That is exactly §3's G+Y product (unreliability), and it is
    where the signpost is load-bearing rather than decorative.

    CHEAP BY CONSTRUCTION. It runs inside another command, so it pays only for what is free: the
    regime resolution these verbs should arguably be doing anyway, one AST parse, `find_spec` per
    top-level import, and one JSON read of the certificate ledger. It does NOT run green's
    cross-interpreter probe — that shells out per candidate interpreter, and taxing every healthy
    `survey` for it would be the diagnostic charging rent. Naming the finding is this line's job;
    the inference about WHICH interpreter has the package is what `detective doctor` is for.
    """
    try:
        from .doctor import COMMAND_HERB, command_setup_fault, missing_here, signpost_disposition
        from .doctor import target_imports as _imports
        from .doctor import target_recorded_cut_reasons as _recorded
        from .regime import resolve_regime
        from .validity import CUT_REASONS

        herb = COMMAND_HERB.get(verb, "")
        try:
            conflicts = resolve_regime(root).conflicts
        except Exception:  # noqa: BLE001
            conflicts = ()
        missing = missing_here(_imports(target_file)) if target_file else ()
        # (#148) Only the target's own present functions' recorded faults; no target reads none.
        recorded = _recorded(root, target_file)
        fault = command_setup_fault(
            conflicts[0] if conflicts else "",
            "target_load_failed" in recorded,
            "collection_incomplete" in recorded,
        )
        if fault == "none" and not missing:
            return []
        # (#93) Dispatch on the CODE. Only these two can arise here (green=True, red/yellow=False):
        # `unknown_herb` is NAMED rather than falling through to "no signpost" with `emit`, because a verb
        # whose herb nobody declared must not silently acquire permission to speak under a live fault.
        posting = signpost_disposition(herb, True, False, False)
        if posting in ("emit", "emit_with_note", "preempted_by_process"):
            return []  # no GREEN preemption of this verb: nothing for a setup signpost to say
        named = fault if fault != "none" else "dependency_not_importable"
        if fault == "none":
            detail = f"{', '.join(missing)} not importable by this interpreter"
        elif named in CUT_REASONS:
            detail = cut_reason_sentence(named)
        else:
            detail = f"the regime reports {named}"
        scope = f" '{os.path.relpath(target_file, root)}'" if target_file else ""
        outranks = (
            f"a GREEN finding outranks this {herb} verdict"
            if posting == "preempted_by_setup"
            else f"'{verb}' has no declared herb (COMMAND_HERB), so its rank is unestablished"
        )
        return [
            "",
            _row("⚠ SETUP FAULT", f"{named} — {outranks}"),
            _row("", detail),
            _row("· Why withheld", "this read would have been measured THROUGH that fault, so it"),
            _row("", "would be a measurement of your ENVIRONMENT rather than of your"),
            _row("", "code. Printing it under a warning still leaves you free to act"),
            _row("", "on it, which is the unreliability this exists to name."),
            _row(_DO_THIS_ROW, "fix the setup, then run this command again."),
            _row("· The full read", f"detective doctor{scope}"),
        ]
    except Exception:  # noqa: BLE001
        # A signpost that breaks the command it is decorating is worse than no signpost. It is
        # advisory about an advisory surface; silence here costs a hint, never a verdict.
        return []


def _run(args) -> int:
    # THE SIGNPOST, one pre-dispatch site so five verbs cannot drift apart (§4). It PRECEDES the
    # command's own output rather than replacing it: §4's stricter reading — that a pre-empted
    # command should not emit its verdict at all — would change what existing commands print, and
    # withholding a survey the operator asked for is a founder call, not mine. Recorded in
    # DOCTOR.md §11 rather than taken unilaterally.
    if args.command in _SIGNPOSTED:
        root = os.path.abspath(getattr(args, "project_root", ".") or ".")
        rows = _signpost_rows(args.command, root, _signpost_target(args, root))
        if rows and getattr(args, "json", False):
            # BOTH channels (B-exit): a setup fault on a signposted verb is the world's 2 under --json too.
            # The verdict is withheld here exactly as on the page, so `--json` never hides the fault behind a
            # payload measured through it; the payload names it, and `detective doctor --json` carries the
            # structured green facts.
            return _emit_causes(
                {
                    "verdict": "REFUSED",
                    "reason": "setup_fault",
                    "command": args.command,
                    "detail": "a setup fault is live, so this verdict is withheld: `detective doctor --json` "
                    "carries its facts and its repair",
                    "next": ["detective", "doctor", "--json"],
                },
                ["setup_fault"],
            )
        if rows:
            print("\n".join(rows))
            # WITHHOLD, not merely precede (founder ruling 2026-09-09 — DOCTOR.md §4's literal
            # reading). A taste verdict measured THROUGH a live setup fault is a measurement of the
            # environment, and printing it under a banner still leaves the reader free to act on it
            # — which is the unreliability the mix exists to name, not to decorate. `2` is the
            # documented "your world is wrong — fix that, not the code", the same code doctor
            # returns for the same finding, so a caller branching on it sees one answer from both.
            #
            return _exit_for("setup_fault")

    # Dispatched BEFORE `_split_target`: each of these takes an optional target, a bare path, or no
    # target at all, so none may fall into the `file::func` separator menu a required target gets.
    pathless = _PATHLESS_COMMANDS.get(args.command)
    if pathless is not None:
        return pathless(args)

    file, function = _split_target(args.target, getattr(args, "project_root", None))

    # `extract` is static (in _STATIC_COMMANDS, so no live session) but target-TAKING, which is why
    # it dispatches here after the split rather than above it with the path-form statics (Finding D).
    targeted = _TARGETED_COMMANDS.get(args.command)
    if targeted is not None:
        return targeted(args, file, function)

    # Unreachable: argparse (required subparsers) guarantees args.command is one of the
    # registered commands, each handled above. Kept as a defensive guard.
    raise SystemExit(f"detective: unknown command {args.command!r}")


# The dispatch, as data. It was a run of eighteen `if args.command == ...: return ...` arms, which
# is one decision written eighteen times — and the ORDER carried the only real content: everything
# in the first table must be dispatched BEFORE `_split_target`, because each takes an optional
# target, a bare path, or none, and would otherwise fall into the `file::func` separator menu.
# Two tables make that boundary a fact of the structure rather than a comment about the sequence.
_PATHLESS_COMMANDS: dict[str, Callable[..., int]] = {
    "doctor": _run_doctor,
    "regime": _run_regime,
    "purge": _run_purge,
    "parsimony": _run_parsimony,
    "censor": _run_censor,
    "plan": _run_plan,
    "survey": _run_survey,
}

_TARGETED_COMMANDS: dict[str, Callable[..., int]] = {
    "extract": _run_extract,
    "receipt": _run_receipt,
    "verify-rewrite": _run_verify_rewrite,
    "flag": _run_flag,
    "flag-line": _run_flag_line,
    "diagnose": _run_diagnose,
    "converge": _run_converge,
    "audit": _run_audit,
    "decompose": _run_decompose,
}


if __name__ == "__main__":
    sys.exit(main())
