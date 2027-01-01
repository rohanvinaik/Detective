"""Wesker adapter — where Detective profiles a function through the engine.

Resolves a target function, discovers its tests through Wesker's pytest-aware
collection (which binds ``@parametrize`` cases into runnable callables), profiles
it, and hands the ``ProfilingResult`` to :mod:`Detective.scope`. The profile call,
target-first seeding and the verdict cache go through here; other modules import only
the narrower Wesker helpers they need (the live-session seam, test discovery, mutant
generation — ARCHITECTURE.md §2a).

Mirrors Wesker's own single-function wiring (``ci.profile_function``) but calls
``run_function_profiling`` directly so scope receives a typed result object.

References:
    §1.2, §1.3, §2.1, §2.3, §4.6, §6 (identity), §9, §14  docs/TEST_BASIS.md
    D1–D3, D5, E1, F0, G3, G4, X3, X4                     docs/TEST_BASIS.md
    §6 (bands, doors), Def. 1.4, B0–B3, Fork 2, Q8        docs/theory/NEGATIVE_SPECIFICATION.md
    §10                                                   ARCHITECTURE.md
"""

from __future__ import annotations

import ast
import dataclasses
import hashlib
import importlib.util
import inspect
import os
import subprocess
import sys
import textwrap
import time
from collections.abc import Callable, Sequence
from types import CodeType
from typing import TYPE_CHECKING, Any, TypedDict

from Wesker.ci import discover_test_callables, walk_functions
from Wesker.line_coverage import executable_lines as _executable_lines
from Wesker.line_coverage import trace_line_coverage as _trace_line_coverage

from Detective.validity import MeasurementValidity, normalize_validity

if TYPE_CHECKING:
    from .parsimony import ParsimonySignals
    from .regime import TestId  # annotation-only: regime imports engine, so never import at runtime
from Wesker.engine import (  # imported, never restated — one owner for each of these numbers
    DEFAULT_TRACE_BUDGET_S as _WESKER_DEFAULT_TRACE_BUDGET_S,
)
from Wesker.engine import (
    DEFAULT_TRACE_SESSION_BUDGET_S as _WESKER_DEFAULT_TRACE_SESSION_BUDGET_S,
)
from Wesker.engine import ProfilingResult, generate_mutants, run_function_profiling
from Wesker.filter import filter_categories
from Wesker.isolation import callable_shape_hazards, fast_mode_standing, scan_source_hazards

from ._contain import budget_is_exhausted, remaining_budget_ms
from .binding import ReceiverFactory, resolve_execution, wrap_callable
from .call_sites import discover_call_site_inputs, infer_param_types
from .capture import capture_call_inputs
from .equivalence import (
    BLOCKED_DEADLINE,
    MutantVerdict,
    SourceExpr,
    SurvivorReport,
    _dep_field,
    _grid_for,
    _outcome,
    _reached_lines,
    _record_arity,
    _type_of,
    ast_grid,
    boundary_probe_values,
    bounded_product,
    classify_survivor,
    conditioning_edge,
    coupled_topologies,
    distinguishing_fact,
    entry_statement_line,
    form_b_mode,
    is_expressible,
    is_scalar_type,
    mirrored_inputs,
    mutant_identity,
    probe_rows,
    returns_one_constant,
    search_history_pair,
    structural_input_difficulty,
    structural_shape,
    synth_ast_input,
)
from .minimize import detecting_test_name, known_killers
from .process_state import declared_roots, restores_process_state
from .purity import is_pure as _is_pure
from .purity import world_effects
from .scope import ScopeMap, scope_from_profiling

# Target-first profiling: does the installed Wesker support the per-function seed + lazy-widen path?
# Feature-detected ONCE so an older pinned engine degrades to the full-baseline run rather than
# crashing on an unknown `widen_tests` kwarg. `LazySessionBaseline.fork` + `split_live_callables`
# arrived with it, so the profiling signature alone is a sufficient probe.
try:
    import inspect as _inspect

    _WESKER_TARGET_FIRST = "widen_tests" in _inspect.signature(run_function_profiling).parameters
# BLE001: a capability probe must never break import
except Exception:  # noqa: BLE001
    _WESKER_TARGET_FIRST = False

# Does the installed Wesker measure the per-test kill relation in the profile it already runs (#145)?
# An engine without `full_matrix` cannot, and the relation is then a NAMED state
# (`audit.kill_relation_of`: "engine_lacks_relation"), never a first-killer credit passed off as one.
try:
    _WESKER_FULL_MATRIX = "full_matrix" in _inspect.signature(run_function_profiling).parameters
# BLE001: a capability probe must never break import
except Exception:  # noqa: BLE001
    _WESKER_FULL_MATRIX = False


def _resolve(
    tree: ast.Module, function: str
) -> tuple[str | None, ast.FunctionDef | ast.AsyncFunctionDef | None]:
    """Find the target function node by name (supports ``Class.method``)."""
    for qualname, node in walk_functions(tree):
        if qualname == function or qualname.split(".")[-1] == function:
            return qualname, node
    return None, None


@dataclasses.dataclass(frozen=True)
class ShadowedTarget:
    """The target file is NOT the file its own name imports.

    ``module`` resolves to ``imported``, but the analysis was pointed at ``target``. Every test
    in the suite that imports ``module`` therefore exercises a DIFFERENT FILE, so a profile of
    ``target`` measures a suite that never runs it: honest, and worthless. Reported as data — the
    CLI and the MCP word the refusal differently, and the paths are the whole message.
    """

    module: str
    target: str
    imported: str


def shadowed_target(file: str, project_root: str = ".") -> ShadowedTarget | None:
    """Is the file under analysis the file Python actually imports under its own name?

    This is the check that would have saved a whole investigation. Pointed at
    `tools/ModelAtlas/src/model_atlas/query_navigate.py`, the engine correctly reported "0 of 935
    tests cover this" — because a `.pth` aimed `model_atlas` at a DIFFERENT CHECKOUT entirely
    (`infrastructure/ModelAtlas/src`). The measurement was right; every test really did exercise
    another file. What was missing was the reason, so "0 covering tests" read as "this code is
    untested" and the honest next step — write tests — built a suite against a copy nobody runs.

    Shadowing has many causes (a stale copy in site-packages, a non-editable install, two
    checkouts of one distribution) and they all present identically. So this does not detect
    causes: it resolves the target's own module name and compares the file. Same file → fine.
    Different file → the suite is not talking about this code, and no verdict from it means
    anything.

    Resolution must happen the way THE SUITE resolves, not the way this process does, or the
    check answers a question nobody asked. A repo whose `pythonpath = ["src"]` puts its own tree
    first is NOT shadowed even when an unrelated install owns the same name — pytest never
    consults that install. Reading the suite's path config is therefore not a refinement; a check
    that skips it reports a shadow on a healthy src-layout, which is worse than no check.

    Runs in a SUBPROCESS. Resolving in-process would import parent packages, cache them in
    ``sys.modules``, and execute another checkout's module-level code inside the analyzer — to
    answer a question asked before every command. A subprocess costs one interpreter start and
    cannot contaminate the run it is guarding.

    Returns None whenever nothing can be claimed: the name is not importable at all (a
    scripts-only tree, an uninstalled package — most of this author's repos), the target is
    outside the root, or nothing resolves. A silent None is the honest answer to "not installed";
    only a resolved-and-DIFFERENT file is a shadow.
    """
    from .synthesis.oracle_light import importable_module

    root = os.path.abspath(project_root)
    full = os.path.abspath(file if os.path.isabs(file) else os.path.join(root, file))
    if not os.path.isfile(full):
        return None
    rel = os.path.relpath(full, root)
    if rel.startswith(os.pardir):
        return None  # outside the root: its dotted name is not ours to derive
    module = importable_module(rel, root)
    origin = _resolve_origin(module, root, _suite_path(root))
    if not origin or os.path.realpath(origin) == os.path.realpath(full):
        return None
    return ShadowedTarget(module=module, target=full, imported=os.path.realpath(origin))


def _suite_path(root: str) -> list[str]:
    """The sys.path entries the SUITE gets that this process does not.

    Two, because two are what this author's repos actually rely on (the rest install their
    package and need neither):

    * ``pythonpath`` under ``[tool.pytest.ini_options]`` — pytest prepends these itself;
    * ``root`` — but ONLY when a root ``conftest.py`` exists, because that is what makes pytest's
      prepend import-mode insert the rootdir. This function used to append ``root``
      unconditionally, while the line above it already stated the condition. The gap is not
      cosmetic: it asserts a ``sys.path`` entry the suite does not have, so ``shadowed_target``
      resolves the target against a path that only THIS process enjoys, finds the tree, and
      reports no shadow. Measured on Wesker's own repo, after its generated conftest was removed:
      bare ``pytest`` resolved ``import Wesker`` to site-packages and failed 10 tests, while
      ``detective regime`` called the same repo "resolves cleanly". A shadow this module could not
      see, in the engine this tool is built on.

    ``python -m pytest`` is what hides it — it puts cwd on ``sys.path`` for free, so a repo that
    only works that way looks fine until CI (or anyone) runs the bare ``pytest`` console script.
    This reads the path the SUITE gets, not the one our invocation happens to have.

    ORDER MATTERS: pytest inserts `pythonpath` at the FRONT of sys.path, so those entries win
    over the rootdir. Listing root first would resolve a src-layout to whatever sits at the root
    and mask the very shadow this looks for.

    Missing a real entry invents a shadow on a repo that resolves itself correctly; inventing one
    hides a shadow on a repo that does not. Both directions cost a verdict, so this claims exactly
    what pytest does and nothing more.
    """
    configured: list[str] = []
    config = os.path.join(root, "pyproject.toml")
    try:
        import tomllib

        with open(config, "rb") as fh:
            entries = tomllib.load(fh).get("tool", {}).get("pytest", {}).get("ini_options", {})
        configured = [os.path.join(root, p) for p in entries.get("pythonpath", []) or []]
    except (OSError, ValueError, AttributeError):
        pass  # no config, or unreadable: `root` alone is still the honest floor
    # The rootdir is on the suite's path IFF a root conftest.py puts it there. No conftest, no
    # entry — pytest inserts the TEST file's own directory instead, and the root is reachable
    # only through an install or a declared `pythonpath`.
    anchored = [root] if os.path.isfile(os.path.join(root, "conftest.py")) else []
    # Deduped, order preserved: `pythonpath = ["."]` resolves to root, so a repo that declares it
    # would otherwise list root twice — which reads as two different entries and is just noise.
    seen: dict[str, None] = {}
    for p in [*configured, *anchored]:
        if os.path.isdir(p):
            seen.setdefault(os.path.abspath(p))
    return list(seen)


def _resolve_origin(module: str, root: str, extra_path: list[str]) -> str | None:
    """The file ``module`` resolves to, found in a subprocess so nothing here is imported."""
    script = (
        "import sys, importlib.util\n"
        f"sys.path[:0] = {extra_path!r}\n"
        "try:\n"
        f"    spec = importlib.util.find_spec({module!r})\n"
        "    sys.stdout.write((spec.origin or '') if spec else '')\n"
        "except BaseException:\n"
        "    pass\n"
    )
    try:
        # `-B`: find_spec imports parent packages, and importing writes __pycache__ into the
        # consumer's tree. This runs before EVERY command — a read-only guard that leaves
        # bytecode behind is not read-only, and it dirties repos it was only asked to look at.
        #
        # `-P`: do NOT prepend cwd to sys.path. `python -c` does that by default, and this runs
        # with `cwd=root` — so the check resolved the target the way THIS subprocess does rather
        # than the way the SUITE does, silently handing itself the one path entry whose absence
        # is the whole question. Every shadow that `sys.path.insert(0, root)` would hide was
        # therefore invisible to the guard built to find it. Measured on Wesker's own repo: the
        # subprocess resolved `Wesker` to the tree while bare `pytest` resolved it to
        # site-packages and failed 10 tests, and `regime` called it "resolves cleanly".
        # `extra_path` is the suite's path, computed by `_suite_path`; it is the ONLY thing that
        # should be on there. (3.11+, which this package requires.)
        # S603: our own script under our own interpreter
        done = subprocess.run(  # noqa: S603
            [sys.executable, "-B", "-P", "-c", script],
            check=False,
            capture_output=True,
            text=True,
            cwd=root,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() or None


def _package_qualname(full_path: str) -> tuple[str, str]:
    """(dotted module name, importable sys.path root) for ``full_path``, by walking up while an
    ``__init__.py`` exists — the first ancestor WITHOUT one is the root that belongs on ``sys.path``.
    ``src/mneme/anamnesis.py`` -> (``mneme.anamnesis``, ``.../src``). A module with no package parent
    returns its bare stem (no dot), signalling "load it by path, there is nothing to import."
    """
    full = os.path.abspath(full_path)
    d = os.path.dirname(full)
    parts = [os.path.splitext(os.path.basename(full))[0]]
    while os.path.isfile(os.path.join(d, "__init__.py")):
        parts.append(os.path.basename(d))
        d = os.path.dirname(d)
    parts.reverse()
    return ".".join(parts), d


def _purge_stale_bytecode(source_path: str) -> None:
    """Drop the cached ``.pyc`` for ``source_path`` so imports compile the file on disk.

    CPython validates a timestamp-based ``.pyc`` by source mtime truncated to WHOLE
    SECONDS plus source size, so a same-second, same-size source replacement (a
    scripted edit-run-revert loop, a git checkout or stash pop) leaves a stale cache
    the import system happily serves — and every value measured from that import
    describes a file that is no longer on disk: golden captures pin phantom
    behaviour and an apply trial "proves" a change that never happened. A number
    measured against the wrong file is worse than no number, so spend the one
    recompile and unlink the cache before anything imports the target.
    """
    try:
        os.remove(importlib.util.cache_from_source(os.path.abspath(source_path)))
    except OSError:  # no cache, already gone, or unwritable tree — import handles it
        pass


def _codes_equal(a: CodeType, b: CodeType) -> bool:
    """Structural equality of two code objects, recursing into nested code consts."""
    if (
        a.co_code != b.co_code
        or a.co_names != b.co_names
        or a.co_varnames != b.co_varnames
        or len(a.co_consts) != len(b.co_consts)
    ):
        return False
    for x, y in zip(a.co_consts, b.co_consts, strict=True):
        if isinstance(x, CodeType) != isinstance(y, CodeType):
            return False
        if isinstance(x, CodeType):
            if not _codes_equal(x, y):
                return False
        elif type(x) is not type(y) or x != y:
            return False
    return True


def _sha256_of(path: str) -> str | None:
    try:
        with open(path, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    except OSError:
        return None


def _live_module_is_stale(mod: Any, real: str, qualname: str, disk_sha: str | None) -> bool:
    """True when a cached module's target no longer matches the source on disk.

    ``_purge_stale_bytecode`` guarantees every FRESH import compiles the file on
    disk, but a long-lived process (the MCP server) can already hold a module
    imported before the file changed — and no cache purge fixes a live object.

    Two tiers. A module ``_load_original`` itself imported carries the source
    hash it was imported from (stamped below), so freshness is an exact hash
    comparison — it catches ANY edit, including a module-level constant the
    target reads. A module someone else imported (pytest, the user) has no
    stamp; for those, compare the live target's ``__code__`` against the same
    function compiled from today's source — catches body edits, and honestly
    cannot see global-only edits. Only a plain function whose compiled qualname
    matches the request is verifiable that way; anything else — a decorated
    wrapper, a non-function target — reports fresh, preserving the reuse fast
    path exactly as before.
    """
    stamp = getattr(mod, "__detective_source_sha256__", None)
    if stamp is not None and disk_sha is not None:
        return stamp != disk_sha
    live = _attr_path(mod, qualname)
    live_code = getattr(live, "__code__", None)
    if live_code is None or live_code.co_qualname != qualname:
        return False
    try:
        with open(real, encoding="utf-8") as fh:
            disk = compile(fh.read(), real, "exec")
    except (OSError, SyntaxError):
        return False  # unreadable or unparsable NOW: let the import path report that
    stack = [disk]
    while stack:
        code = stack.pop()
        for const in code.co_consts:
            if isinstance(const, CodeType):
                if const.co_qualname == qualname:
                    return not _codes_equal(const, live_code)
                stack.append(const)
    return True  # the function is gone from the file on disk — definitely stale


def _same_file(a: str | None, b: str) -> bool:
    """Whether path ``a`` names the same file as ``b`` (symlinks and case folding included)."""
    if not a:
        return False
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _import_identity(real: str) -> tuple[str, str, bool]:
    """``(dotted, sys.path root, namespaced)``: the name the loader imports ``real`` by.

    The ``__init__`` walk's name and root, unless the file's relative imports need a deeper package
    than the walk found (a namespace layout, D#129): then the namespace name `module_identity` gives
    it, under the ``sys.path`` entry that yields it. ``namespaced`` says which, so a caller can refuse
    a namespace name that resolved to another file. One derivation, read by `_load_original` and
    `_load_failure_reason`, so a failure reason describes the import that actually ran.
    """
    from .module_identity import loader_identity

    dotted, pkg_root = _package_qualname(real)
    ident = loader_identity(real, dotted, list(sys.path))
    if ident.code == "namespace":
        return ident.name, ident.import_root, True
    return dotted, pkg_root, False


def _load_original(full_path: str, qualname: str) -> Any | None:
    """Return the live target object from the module under test.

    Wesker seeds each mutant's namespace from ``original_func.__globals__`` so the
    mutant can resolve the module's sibling helpers, constants, and imports. Tries, in order:
    (1) the already-imported module whose ``__file__`` matches — free, and the correct package context;
    (2) an import by the module's DOTTED PACKAGE NAME (walk up while ``__init__.py`` exists, with the
    package root placed on ``sys.path``) — so a module whose top level uses a RELATIVE import
    (``from .sibling import x``) loads with a real parent package instead of raising; then only
    (3) a bare path-load, for a genuinely top-level (non-package) module.
    Returns None if all three fail (Wesker then degrades to an empty namespace).
    """
    real = os.path.abspath(full_path)
    _purge_stale_bytecode(real)  # a fresh import below must compile the file on disk
    disk_sha = _sha256_of(real)  # read once; stamped onto whatever this call imports

    def _live_matches():
        """Already-imported modules whose file IS ``real`` — cheap spellings first.

        IDENTITY, not spelling, is what this has to answer: on a case-insensitive
        filesystem (macOS default) `wesker/engine.py` and `Wesker/engine.py` are one file
        with two spellings. String equality missed the already-imported module, both
        fallback imports then died on the package's relative imports, and the target
        loaded as None — line coverage read empty ("18-line gap") while kills, which never
        consult the path, stayed green ("80/80 killed") about the same body.

        But identity costs two stats, and asking it as a single predicate paid them on
        every NON-match — once per module in the table, on every call. String equality
        answers the same question for every module imported under the caller's own
        spelling, which is all of them until a symlink or a rename is involved. So: two
        passes, not one predicate. The identity scan runs only if no spelling matched, and
        because this is a generator the caller's first accepted match ends the search
        before that pass begins. Same set of matches either way; only the order differs,
        and it now prefers the caller's own spelling.
        """
        entries = [(n, m, getattr(m, "__file__", None)) for n, m in list(sys.modules.items())]
        exact: set[str] = set()
        for name, mod, mod_file in entries:
            if mod_file and os.path.abspath(mod_file) == real:
                exact.add(name)
                yield name, mod
        for name, mod, mod_file in entries:
            if not mod_file or name in exact:
                continue
            try:
                if os.path.samefile(os.path.abspath(mod_file), real):
                    yield name, mod
            except OSError:
                continue

    for name, mod in _live_matches():
        if _live_module_is_stale(mod, real, qualname, disk_sha):
            # A long-lived process (the MCP server) can hold a module imported
            # before the file changed on disk; serving it would measure retired
            # code. Evict every alias and fall through to a fresh import.
            sys.modules.pop(name, None)  # an alias may already be gone; that is not an error
            continue
        return _attr_path(mod, qualname)

    # Import by dotted package name so module-level RELATIVE imports resolve. A parentless path-load
    # (branch 3) execs the file with no package and dies on `from .x import y`, losing every survivor to
    # "the live original could not be loaded" — the failure mode for any target inside a real package.
    # D#129: a namespace-layout module is imported by the namespace name its relative imports need.
    dotted, pkg_root, namespaced = _import_identity(real)
    if "." in dotted:
        try:
            if pkg_root and pkg_root not in sys.path:
                sys.path.insert(0, pkg_root)
            imported = importlib.import_module(dotted)
            if namespaced and not _same_file(getattr(imported, "__file__", None), real):
                # The namespace name resolved to ANOTHER file (a same-named package elsewhere on
                # the path): measuring it would measure a different program. Fall through.
                raise ImportError(f"{dotted} resolved to {getattr(imported, '__file__', None)}")
            if disk_sha is not None:
                # Stamped on the module object so a later import can tell WHICH source it
                # holds; a dynamic attribute, absent from ModuleType's stub.
                imported.__detective_source_sha256__ = disk_sha  # type: ignore[attr-defined]  # ty: ignore[unresolved-attribute]
            obj = _attr_path(imported, qualname)
            if obj is not None:
                return obj
        except Exception:
            pass

    try:
        stem = os.path.splitext(os.path.basename(full_path))[0]
        name = f"_detective_uut_{stem}"
        spec = importlib.util.spec_from_file_location(name, full_path)
        if spec is None or spec.loader is None:
            return None
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod  # register before exec (dataclass/pickle resolution)
        # A genuinely top-level (non-package) module may still import a SIBLING at module
        # scope (`from arc_types import *` / `import sibling`) — the flat-repo idiom. `exec_module`
        # runs that import, so the module's OWN directory must be importable, exactly as CPython
        # puts a directly-run script's dir on sys.path[0]. Without it a flat multi-file repo loses
        # every survivor to "the live original could not be loaded" and converge spirals on
        # `regime --migrate` — which cannot fix an import path (the pythonpath a migrate writes
        # reaches pytest, not this loader). The entry is REMOVED again once exec resolves the
        # sibling INTO the module namespace (Wesker seeds mutants from original.__globals__, so it
        # need not persist): leaving it accumulates stale dirs across a run and perturbs a later
        # module's sibling-name resolution — measured, it polluted an unrelated test's
        # `from m import f`. (The dotted branch above leaves `pkg_root` on the path; that fires
        # once per package, not once per flat-module load, so it does not accumulate the same way.)
        _mod_dir = os.path.dirname(real)
        _added_mod_dir = bool(_mod_dir) and _mod_dir not in sys.path
        if _added_mod_dir:
            sys.path.insert(0, _mod_dir)
        try:
            spec.loader.exec_module(mod)
        finally:
            if _added_mod_dir:
                try:
                    sys.path.remove(_mod_dir)
                except ValueError:
                    pass
        if disk_sha is not None:
            mod.__detective_source_sha256__ = disk_sha  # type: ignore[attr-defined]  # ty: ignore[unresolved-attribute]
    except Exception:
        return None
    return _attr_path(mod, qualname)


def _load_failure_reason(full_path: str) -> str | None:
    """Best-effort reason WHY ``_load_original`` returned None — the module IMPORT exception, so a
    load failure can NAME its cause (a missing dependency, a broken sibling, a syntax error in the
    import chain) instead of a bare "could not be loaded" that misroutes the reader to
    ``regime --migrate`` — which cannot fix an import (a migrate writes a pythonpath for pytest, not
    for this loader). Diagnostic only, on the failure path: it re-attempts the same import
    ``_load_original`` does and returns the first exception's short form, or None if the module
    actually imports (then the failure was a missing ATTRIBUTE — a renamed/absent symbol — not a
    load error, which routes differently). Any sys.path entry it adds is restored, and the probe
    module is registered while executing (as dataclasses require), then its prior registry
    entry is restored. Imported dependencies may remain, as with ordinary Python imports.
    """
    real = os.path.abspath(full_path)
    # The same name `_load_original` imports by (D#129), or the reason would describe an import
    # that never ran.
    dotted, pkg_root, _namespaced = _import_identity(real)
    added_paths: list[str] = []
    try:
        if "." in dotted:
            if pkg_root and pkg_root not in sys.path:
                sys.path.insert(0, pkg_root)
                added_paths.append(pkg_root)
            importlib.import_module(dotted)
            return None
        mod_dir = os.path.dirname(real)
        if mod_dir and mod_dir not in sys.path:
            sys.path.insert(0, mod_dir)
            added_paths.append(mod_dir)
        spec = importlib.util.spec_from_file_location("_detective_probe", full_path)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        name = spec.name
        present = name in sys.modules
        previous = sys.modules.get(name)
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        finally:
            if present:
                # A present entry can be None (an import blocker), and restoring it exactly is the
                # point; typeshed types sys.modules values as ModuleType only.
                sys.modules[name] = previous  # ty: ignore[invalid-assignment]
            else:
                sys.modules.pop(name, None)
        return None
    # BLE001: any import error IS the reason to report
    except Exception as exc:  # noqa: BLE001
        return f"{type(exc).__name__}: {exc}"
    finally:
        for path in added_paths:
            try:
                sys.path.remove(path)
            except ValueError:
                pass


def _attr_path(obj: Any, qualname: str) -> Any | None:
    for part in qualname.split("."):
        obj = getattr(obj, part, None)
        if obj is None:
            return None
    return obj


def _activate_target_first(n_cands: int, has_caller_reacher: bool, n_unknowns: int, n_impossible: int) -> str:
    """Whether the routed partition warrants the target-first seed+widen, and why (#15, pure — pinned).

    Target-first pays off only when BOTH a plausible reacher exists to trace AND something is deferred
    to widen. A reacher is a direct/fixture candidate (``n_cands``) OR a caller-reaching test
    (``has_caller_reacher`` — #15 B: a test of a public caller reaches the private target through the
    call, though it never names it). An EMPTY candidate seed is productive when a caller-reacher
    exists: ``seed([])`` then widen the caller tests first — the exact caller-only scenario the old
    ``_cands and …`` guard sent to the full baseline.

    A LEAF ORPHAN — nothing names the target and it has no tested caller — has NO reacher, so it
    SYNTHESIZES from an empty baseline: it does NOT trace the suite ("The synthesis floor", TEST_BASIS).
    A zero-candidate routed subset honestly means no reaching test exists; the whole-suite trace the
    old code fell back to is the sandwich-thesis category error (it deadlocked converge for an hour on
    ~1000 in-process traces). Disposition-exact: a true orphan's whole suite kills ZERO of its mutants,
    identical to the empty set, so both conclude "all survive → synthesize".
      * ``"seed"``          — fork, seed the candidates (possibly none), widen the unknowns.
      * ``"synthesize"``    — leaf orphan (no reacher): seed([]), no trace, mutants survive → synthesize.
      * ``"full_baseline"`` — a reacher exists but nothing is deferred: the plain full run over the
                              candidates (which ARE the whole routed set here, so no waste).
    """
    if not (n_cands > 0 or has_caller_reacher):
        return "synthesize"  # leaf orphan — never trace the suite (the synthesis floor)
    return "seed" if (n_unknowns > 0 or n_impossible > 0) else "full_baseline"


def basis_membership(observed: str, freshness: str, admissibility: str) -> str:
    """Why one test item is, or is not, evidence about the target (#D1 §9, pure — pinned).

    The per-item warrant a ``FunctionBasis`` records — a NAMED CODE, never a bool, because the
    observed-vs-admissible distinction (§2.1) is the recurring defect and its cases must not
    collapse into one truthy check.

      observed      the reach observation ∈ {"covers", "non_reach", "unseen"}
      freshness     provenance of that observation ∈ {"fresh", "replayed"}  (§2.1)
      admissibility ∈ {"admissible", "barred", "inadmissible"}
                      "admissible"   — may enter the proof basis
                      "barred"       — baseline outcome bars it: inert / baseline-failing (§4.6)
                      "inadmissible" — observed but cannot prove: truncated / uncontained (§2.1)

    Returns the warrant:
      "proof"     fresh, admissible, covers — may discharge an obligation (enters B_t)
      "routing"   covers, but replayed OR inadmissible — orders only, never proves (§2.1)
      "barred"    covers, but its baseline outcome bars it (inert / failing) (§4.6)
      "disjoint"  a FRESH outcome-qualified non-reach — the only observation that may EXCLUDE (§2.1)
      "pending"   not observed, or a non-reach not freshly re-observed — the stratum rank is the prior
    """
    if observed == "covers":
        if admissibility == "barred":
            return "barred"
        if freshness == "replayed" or admissibility == "inadmissible":
            return "routing"
        return "proof"
    if observed == "non_reach" and freshness == "fresh":
        return "disjoint"
    return "pending"


def basis_action(admits_certificate: bool, has_open_obligations: bool) -> str:
    """The FunctionBasis terminal state, from the engine's OWN validity (§1.3, #D2 — pure, pinned).

    Consumes ``admits_certificate`` (Wesker's gateability, absorbing over every cut reason) — NEVER a
    re-derived proxy like ``bool(survivors)``, the measurement/decision gap this whole phase closes.
    A truncated or ungateable search is ``unresolved``, and a truncated search is NEVER a gap (#16,
    ``303289b``): only a search that actually EXHAUSTED its eligible unknowns may conclude one.

      "complete"    gateable, and every obligation discharged
      "gap"         gateable, exhausted, but an obligation is open — a real specification gap
      "unresolved"  not gateable / cut — the search was truncated; no negative conclusion is earned

    (``next_routing_action``'s fourth state ``trace_next`` is a widen-loop state; a FINAL result —
    the only thing this sees — never carries it.)
    """
    if not admits_certificate:
        return "unresolved"
    return "gap" if has_open_obligations else "complete"


def has_open_obligations(value_survivors: int, settled_survivors: int, uncovered_lines: int) -> bool:
    """Whether any PROOF obligation is still open (§1.2/§1.3, #D2; B-classes, pure — pinned).

    Both mutant counts are ONE population: the value survivors (Wesker's ``value_survivor_records`` —
    true survivors PLUS crash kills, the records ``classify_survivors`` classifies) and the members of that
    SAME population classification settled without a gap: the crash class, the candidate-equivalents,
    the proven equivalences and the manually flagged. None of those is an open obligation — a candidate
    is the undischargeable residue U_t ("modulo N candidates", resolved by ``detective flag``, never by
    grinding the suite), the crash class is an observed difference whose value question stays open (it
    owes no fix), and a proof owes nothing. Whatever remains — killable, unclassified, a fence, a
    divergence — is open; an uncovered executable line always is.

    It subtracted across populations until B-classes: Wesker's ``total_survived`` (crash kills
    excluded) minus Detective's equivalent set (crash kills included), so a crash-killed mutant was
    subtracted from a count it was never in.
    """
    return value_survivors - settled_survivors > 0 or uncovered_lines > 0


@dataclasses.dataclass(frozen=True)
class Obligations:
    """O_t = L_t ∪ A_t ∪ M_t — what a proof basis for one function must discharge (§1.2, #D1).

    L_t executable-line obligations · A_t branch arcs (both endpoints in L_t) · M_t the mutation
    dimensions. A carrier only; the counting lives where the profile is read. Reported as U_t too,
    for the undischargeable residue (candidate-equivalent mutants, flagged-unreachable lines).
    """

    lines: tuple[int, ...] = ()
    arcs: tuple[tuple[int, int], ...] = ()
    mutation_dims: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class BasisWitness:
    """One admitted test and exactly what it discharges (§9, #D1).

    Named ``BasisWitness``, not ``Witness``: ``equivalence.Witness`` is the mutation-difference
    witness (a concrete input on which original and mutant differ) — a different object entirely,
    and conflating the two would be the §6 identity error in a new spelling.
    """

    test: TestId
    discharged: Obligations
    warrant: str  # basis_membership's code: proof | routing | barred (§9)
    origin: str  # intent | characterization | unattributed (§2.3 — from the write ledger, not a glob)


@dataclasses.dataclass(frozen=True)
class FunctionBasis:
    """The per-function value the subsystem produces and every reporting consumer reads (§9, #D1).

    The honest REPORTING projection of a completed measurement — NOT the loop's surfaced governor,
    and correctly so. `profile` attaches an advisory basis (equivalent=0) at both return sites;
    `converge` REBUILDS it with the real classified count (converge.py:2084) reusing the SAME
    `_validity` that governs `functionally_complete`, so `action` provably agrees with the certificate
    (see the intent pin: `action == "complete"` ⟺ gateable ∧ `functionally_complete` ∧ `line_complete`);
    `audit` rebuilds it too; `diagnose` carries it into `--json`. `action` is STRICTER than
    `functionally_complete` alone: the latter is the mutant axis only, this unifies mutant AND line, so
    an all-killed run with an uncovered admissible line is `gap` here while `functionally_complete` is
    True. It is the honest projection and NOT the governor because the CLI verdict
    (`converge_next_action`) legitimately consumes MORE than a `ProfilingResult`-derived basis can hold
    — did the WRITTEN suite re-run green (`fix_verification`), did the target move (`rerun_stale`),
    collection health — signals no reporting projection can see. The loop's real governor is `_validity`,
    which governs this `action` and the certificate together. `unresolved` / `excluded` stay unpopulated
    (`excluded` is vacuous post-X1: no fresh negative reaches an assembled certificate). `action` on a
    FINAL result (§1.3): complete | gap | unresolved (`trace_next` is a widen-loop state, never seen here).
    """

    target: str
    obligations: Obligations = Obligations()
    undischargeable: Obligations = Obligations()
    admitted: tuple[BasisWitness, ...] = ()
    unresolved: tuple[TestId, ...] = ()
    excluded: tuple[tuple[TestId, str], ...] = ()
    action: str = "trace_next"
    # What `admitted[].discharged.mutation_dims` rests on (#145). Wesker's default kill matrix credits
    # each mutant to its FIRST killer, an artifact of execution order, so a per-test discharge read off
    # it is not a fact about the suite. Therefore:
    #   "full_matrix"   each test's mutation_dims is the mutants IT kills, from the per-test relation.
    #   "not_measured"  this surface did not measure the relation: every mutation_dims is empty and
    #                   says nothing about what a test kills (the lines are measured).
    #   any other code  `minimize.cover_standing`'s refusal: asked for and unavailable — empty, named.
    kill_attribution: str = "not_measured"


def function_basis(
    result: ProfilingResult,
    validity: MeasurementValidity,
    project_root: str = ".",
    func_node: ast.AST | None = None,
    settled_survivors: int = 0,
    kill_matrix: dict[str, list[str]] | None = None,
    kill_attribution: str = "not_measured",
) -> FunctionBasis:
    """Assemble the FunctionBasis a completed profile earned (§9, #D2/#X3 — the accessor).

    The DECISIONS it calls are pinned separately: ``basis_action`` and ``has_open_obligations``.
    This accessor holds only object handling, reusing the SAME helpers converge and audit use so the
    three cannot drift (#59, the G3 fix):

    - L_t / U_t lines rest on ``admissible_proof_coverage`` — the admissible view, never the raw
      observed union: a baseline-FAILING test's coverage may not discharge a line. Imported in the
      body because converge imports engine at module scope, so a top-level import would cycle.
    - The undischargeable line half is ``classify_missing_lines``' ``manually_unreachable`` — a line a
      human flagged unreachable is U_t, closed on the line ledger only (#9), NOT merely "uncovered".
      Skipped (no flags applied) when no ``func_node`` is supplied.
    - M_t is the APPLIED mutation universe — the ``mutant_id``s Wesker actually built, killed OR
      survived. ``kill_matrix`` keys are ``"mid: desc"`` (a key space disjoint from ``mutant_id``),
      so they are NOT used. On an in-process run the COUNT is ``≈`` (``validity.approximate`` carries
      the flag); the value-kill proof the action rests on is exact.

    A_t (arcs) is intentionally left empty: arc tracing is opt-in and off on a normal run, so an arc
    obligation would read vacuously complete. The settled count (``settled_survivors``: the crash
    class, candidate, proven and manually flagged survivors, B-classes) is CALLER-SUPPLIED — 0 at
    ``profile()`` time, where no ``SurvivorReport`` exists and every value survivor (a crash kill
    included: unclassified, it may be killable) is an OPEN obligation; audit and converge supply the real
    count once classification has run, over the same value-survivor population. ``admitted`` /
    ``unresolved`` / ``excluded`` are D3/D5, empty here by design. Each admitted test's
    ``mutation_dims`` is filled only from ``kill_matrix`` when the caller passes the FULL per-test
    relation with ``kill_attribution="full_matrix"`` (#145); the result's own ``kill_matrix`` is a
    first-killer credit and is never read for it. Every result field is read
    defensively so an older engine that omits one degrades to an empty obligation, never a crash.
    """
    from .converge import admissible_proof_coverage
    from .line_flags import classify_missing_lines

    func_key = str(getattr(result, "function_key", ""))
    lines = tuple(sorted(getattr(result, "executable_lines", ()) or ()))

    proof_coverage, _line_basis = admissible_proof_coverage(result)
    covered: set[int] = {ln for cov in proof_coverage.values() for ln in cov}
    missing: list[int] = sorted(set(lines) - covered)

    # U_t line half: a missing line a human flagged unreachable is undischargeable, not open — the
    # same oracle converge (converge.py:1942) and audit (audit.py:310) apply, on the admissible view.
    manually_unreachable: list[int] = []
    if missing and func_node is not None:
        missing, manually_unreachable, _contradicted = classify_missing_lines(
            os.path.abspath(project_root), func_key, func_node, missing, covered
        )

    mutation_dims = tuple(
        sorted(
            {mid for rec in (getattr(result, "killed_records", ()) or ()) if (mid := rec.get("mutant_id"))}
            | {
                mid
                for rec in (getattr(result, "survivor_records", ()) or ())
                if (mid := rec.get("mutant_id"))
            }
        )
    )

    # Admitted witnesses (§9, #D1 wiring): each test that discharged an obligation, with its warrant
    # and ℋ/𝒢 origin — the basis B_t made per-test, so `basis_membership` and `BasisWitness` go live.
    # The admissible line owners (`proof_coverage`) and the killers ARE the proof basis. A test's
    # warrant is `basis_membership` over (covers, freshness, admissibility): freshness is the whole
    # result's replay status (§2.1 — a warm result's coverage only ROUTES, never proves), and
    # admissibility follows the line basis (an `observed` union is not admissible, so it only routes).
    # `witness_origin_of_nodeid` reads each test's recorded authorship. Bounded to ONE function's
    # covering tests (the sandwich unit), so the per-test read is a handful, not the suite.
    from .certify import witness_origin_of_nodeid  # local: certify imports engine at module scope

    # function_basis assembles from a VALIDATED profile: a fresh compute, OR a verdict-cache hit —
    # which stores ONLY gateable certificates keyed on the function AST + test sources + regime +
    # budgets (verdict_cache.proof_cache_admits). A hit therefore REPLAYS an established proof over
    # unchanged inputs and REGAINS proof status; it is NOT §2.1's trace-cache routing replay (that is
    # the coverage-ROUTING layer BELOW an assembled certificate, and it never reaches here). So the
    # coverage is proof-eligible regardless of `served_from_cache`; the ONLY routing downgrade is an
    # inadmissible (observed-union) line basis, where a baseline-failing owner may order but not prove.
    _warrant = basis_membership(
        "covers", "fresh", "admissible" if _line_basis == "admissible" else "inadmissible"
    )
    _kills: dict[str, set[str]] = {}
    # Only the FULL relation may name what a test kills (#145): the result's own matrix credits each
    # mutant to its first killer, so a per-test discharge read off it moves with execution order.
    if kill_attribution == "full_matrix":
        for _key, _tests in (kill_matrix or {}).items():
            _mid = _key.split(": ", 1)[0]  # kill_matrix keys are "mutant_id: desc" — take the id
            for _t in _tests or ():
                _kills.setdefault(_t, set()).add(_mid)
    admitted = tuple(
        BasisWitness(
            # A plain nodeid str. `TestId = NewType("TestId", str)` is runtime-identity and is
            # TYPE_CHECKING-only in engine (importing it at runtime cycles regime↔engine), so it
            # cannot be called to cast here; the value already IS the str the NewType wraps.
            test=_tid,  # ty: ignore[invalid-argument-type]
            discharged=Obligations(
                lines=tuple(sorted(int(ln) for ln in proof_coverage.get(_tid, ()))),
                mutation_dims=tuple(sorted(_kills.get(_tid, ()))),
            ),
            warrant=_warrant,
            origin=witness_origin_of_nodeid(project_root, _tid),
        )
        for _tid in sorted(set(proof_coverage) | set(_kills))
    )

    # One population (B-classes): Wesker's value-survivor RECORDS — true survivors plus crash kills, the
    # very records `classify_survivors` classifies — against the members of them the caller's
    # classification settled.
    open_obligations = has_open_obligations(
        len(getattr(result, "value_survivor_records", ()) or ()),
        settled_survivors,
        len(missing),
    )
    return FunctionBasis(
        target=func_key,
        obligations=Obligations(lines=lines, mutation_dims=mutation_dims),
        undischargeable=Obligations(lines=tuple(manually_unreachable)),
        admitted=admitted,
        action=basis_action(validity.admits_certificate, open_obligations),
        kill_attribution=kill_attribution,
    )


def _module_callers_of(tree: ast.Module, target_name: str) -> set[str]:
    """Names of production functions in THIS module that TRANSITIVELY reach ``target_name`` — the
    same-module backward slice (#15 B, extended to MULTI-HOP in F1). A test that names any such caller
    reaches the target through a chain of same-module calls (``resolve`` → ``_helper`` →
    ``_compute_sets``) though it never names the target, so it routes as a ``caller_reaches`` widen
    stratum rather than a bare unknown — traced BEFORE the weak signals. That promotion IS the deep
    re-rank: a multi-hop reacher moves from the weakest unknown stratum up to caller_reaches.

    Bounded to ONE module (the sandwich unit): the transitive closure is computed over THIS module's
    own functions only, by BFS backward from the target. Cross-module chains are deliberately NOT
    followed — that would be a codebase-scale scoping, the category error the sandwich thesis forbids;
    a cross-module reacher simply stays a lower stratum and the widen still reaches it.

    Positive-only and conservative: it only PROMOTES a plausible reacher, never rules one out, so a
    false promotion just traces a test earlier and a miss keeps it a lower stratum — both
    certificate-safe. The target excludes itself; dynamic dispatch / aliases / decorators are not
    resolved and stay unknown, never falsely promoted.
    """
    # This module's name-reference graph: each function's SIMPLE name → the simple names its body
    # references. Simple-name keying matches the one-hop slice's coarseness (a name collision keeps
    # the conservative, promote-only behaviour rather than inventing a false negative).
    references: dict[str, set[str]] = {}
    for qual, fnode in walk_functions(tree):
        simple = qual.split(".")[-1]
        named: set[str] = set()
        for n in ast.walk(fnode):
            if isinstance(n, ast.Name):
                named.add(n.id)
            elif isinstance(n, ast.Attribute):
                named.add(n.attr)
        references[simple] = named
    # BFS backward from the target: a function is a caller when it names any member of the current
    # frontier — distance 1 names the target, distance 2 names a distance-1 caller, and so on. The
    # `not in callers` guard makes cycles terminate; the closure is bounded by this module's function
    # count, so this is O(module), never O(repo).
    callers: set[str] = set()
    frontier = {target_name}
    while frontier:
        nxt = {
            simple
            for simple, named in references.items()
            if simple != target_name and simple not in callers and (named & frontier)
        }
        if not nxt:
            break
        callers |= nxt
        frontier = nxt
    return callers


def _attach_function_basis(result: ProfilingResult, root: str, node: ast.AST) -> ProfilingResult:
    """Attach the profile-time FunctionBasis to the result, so diagnose reads it and audit rebuilds
    it (#X4/G4 — the D-phase object goes LIVE as a reporting projection).

    The attach precedent is Detective-side state riding on the Wesker result without threading it
    through 13 callers: ``result.test_routing = _routing_counts`` (below) and ``hit.served_from_cache
    = True``. ``settled_survivors`` is 0 here — ``profile()`` has no ``SurvivorReport``, so every value
    survivor, a crash kill included (B-classes), is an OPEN obligation and the profile-time action is
    honestly ``gap``.
    The REAL classified count comes from ``audit_suite`` (the ONLY consumer that runs
    ``classify_survivors`` and rebuilds the basis); ``converge`` does not yet rebuild or consume it, so
    this profile-time object stays advisory and MAY read ``gap`` where the classified result is
    complete-modulo-equivalent — converge's own verdict (``functionally_complete`` / ``complete``) is
    unaffected. ``function_basis`` is defensive (degrades, never crashes) on a real result, so it is
    attached directly — a basis is advisory, and a bug in it is a bug to fix, not a swallow (§14).
    """
    # An ATTRIBUTE, not a Wesker field (the `served_from_cache` convention, verdict_cache.get): the
    # basis is Detective's per-function object, not the shape of Wesker's measurement, and it must
    # never round-trip through the result's JSON into a stored row. Wesker cannot type it either —
    # `FunctionBasis` lives in Detective, so a field would need a back-import Wesker forbids.
    result.function_basis = function_basis(  # type: ignore[attr-defined]  # ty: ignore[unresolved-attribute]
        result, normalize_validity(result), root, node
    )
    return result


def _discover_profile_tests(
    root: str, rel: str, tree: ast.Module, extra_test_dirs: tuple[str, ...] = ()
) -> list[Callable[..., Any]]:
    """The tests `profile` discovers for one target file — ONE derivation, shared with the two-sign
    codomain fallback (#92) so the two cannot observe over different collections.

    Honors the repo's pytest `testpaths` (the regime is the single source of truth) so a suite pytest
    collects ONLY because testpaths names it — a bare `test.py`, say — is not invisible to Wesker's
    static discovery and silently reported as 0%. Found dogfooding python-slugify: pytest collected its
    82-test `test.py`, static discovery saw zero, `slugify` read 0 pinned. In a live session discovery
    returns the live collection whatever is passed, and routing bounds it.
    """
    from .regime import resolve_regime

    return discover_test_callables(
        root,
        rel,
        [qn for qn, _ in walk_functions(tree)],
        extra_dirs=list(extra_test_dirs) or None,
        testpaths=resolve_regime(root).testpaths,
    )


def session_baseline_scope(has_session: bool, target_files: list[str], file: str) -> str:
    """Whether the live session's shared baseline can answer for a function in ``file`` (#103, pure —
    pinned).

    The seam traces the session baseline "once for all of" the files it was opened for, and for any
    other file "the per-function baseline stands" (`Wesker.ci.run_with_live_suite`). Nothing checked the
    second half. Measured: inside `audit f`'s session, profiling `g` in another module, with or without
    explicit tests and in-process or isolated, came back 5 mutants, 0 killed, and `{test_g: []}`
    coverage, though `test_g` calls `g` directly, and every one of those results was VALID. That empty
    "valid" profile is how the one-hop bridge check deleted nothing it should and kept nothing it
    should. ``file`` and ``target_files`` are real paths.

      "no_session"    no live session: the per-function baseline is the only one.
      "undeclared"    a session baseline that did not declare what it traces (a bare closure, an older
                      seam): used as before.
      "covers"        the baseline traced ``file``: use it, the once-per-session saving the seam exists for.
      "foreign_file"  the baseline traced other files only and holds no line of this one: measure on the
                      per-function baseline instead.
    """
    if not has_session:
        return "no_session"
    if not target_files:
        return "undeclared"
    return "covers" if file in target_files else "foreign_file"


def _session_baseline_scope_for(full: str) -> str:
    """`session_baseline_scope` over the live holder, read where it is published."""
    try:
        from Wesker.engine import _SESSION_BASELINE
    except ImportError:  # a Wesker without the live seam has no session baseline at all
        return "no_session"
    holder = _SESSION_BASELINE.get()
    # A Wesker whose holder predates `target_files` declares nothing, which the decision reads as
    # "undeclared" (used as before), never as a crash inside every profile of the session.
    targets: list[str] = sorted(getattr(holder, "target_files", None) or ()) if holder is not None else []
    return session_baseline_scope(holder is not None, targets, os.path.realpath(full))


def engine_ownership(target_file: str, engine_dirs: list[str]) -> str:
    """Whether the target lives inside the engine that is measuring it (pure — pinned).

    Wesker installs a mutant by patching the live module in `sys.modules`. When the target is part of the
    package the running Detective or the running Wesker was imported from, that module is code the
    measurement itself imports and runs, so an in-process mutant executes inside the measurement:
    `Wesker/monitoring.py::harness_slowdown` (called by the liveness calibration the engine runs) left a
    mutant a survivor in-process that `--isolated` killed with the suite's own first assertion (Wesker
    #28 records the class). The accessor gathers the paths; this split exists so the decision is
    pinnable, which a decision reading `sys.modules` and the filesystem is not. Both arguments are real
    absolute paths: a package's DIRECTORY, compared by path component, so a renamed copy (`DetectiveUUT/`
    at another path, the dogfood procedure) and a sibling whose name merely shares a prefix
    (`Wesker_extra/`) are not inside it.

      "engine_owned"  ``target_file`` is under one of ``engine_dirs``: measure it isolated.
      "ordinary"      it is under none of them: the in-process measurement is as sound as ever.
      "unresolved"    a path is empty, relative, or no engine directory is known: nothing was decided.
                      Absence is not "ordinary" — the caller must not claim either.
    """
    if not target_file or not os.path.isabs(target_file):
        return "unresolved"
    dirs = [d for d in engine_dirs if d and os.path.isabs(d)]
    if not dirs:
        return "unresolved"
    target = os.path.normpath(target_file)
    for directory in dirs:
        base = os.path.normpath(directory).rstrip(os.sep)
        if target.startswith(base + os.sep):
            return "engine_owned"
    return "ordinary"


def target_engine_ownership(full: str) -> str:
    """`engine_ownership` over the packages this process imported Detective and Wesker from."""
    import Wesker

    wesker_file = getattr(Wesker, "__file__", None) or ""
    engine_dirs = [os.path.dirname(os.path.realpath(__file__))]
    if wesker_file:
        engine_dirs.append(os.path.dirname(os.path.realpath(wesker_file)))
    return engine_ownership(os.path.realpath(full), engine_dirs)


_ENGINE_OWNED_NOTICE = (
    "measured isolated: the target is part of the engine doing the measuring, so an in-process "
    "mutant would run inside the measurement"
)


def engine_owned_notice(ownership: str) -> str:
    """The one line a page prints for `engine_ownership`'s code: the reason for "engine_owned", and
    "" for the codes that changed nothing (a page says nothing about a measurement it did not alter)."""
    return _ENGINE_OWNED_NOTICE if ownership == "engine_owned" else ""


class _ProfilingOptions(TypedDict, total=False):
    widen_tests: list[Callable[..., Any]] | None
    isolated: bool
    worker_mem_limit_mb: int
    observed_return_types: frozenset[str]
    full_matrix: bool


class _CaptureOptions(TypedDict, total=False):
    deadline: float


# The address-space cap, in MB, an isolated worker is started under (Wesker #45). 0 is "no cap requested":
# the workers then run uncapped, which is what an isolated run did before the flag existed. Set once per
# invocation by the CLI (`converge --mem-limit-mb`), read by every isolated `profile` call of that run.
_WORKER_MEM_LIMIT_MB = 0


def set_worker_mem_limit_mb(megabytes: int) -> None:
    """Request (or, with 0, withdraw) the cap isolated workers start under (Wesker #45)."""
    global _WORKER_MEM_LIMIT_MB  # noqa: PLW0603
    _WORKER_MEM_LIMIT_MB = max(0, int(megabytes))


def worker_mem_limit_mb() -> int:
    """The cap this run requested for isolated workers, in MB; 0 when none was."""
    return _WORKER_MEM_LIMIT_MB


@restores_process_state(declared_roots)
def profile(
    file: str,
    function: str,
    project_root: str = ".",
    *,
    is_pure: bool | None = None,
    tests: list[Callable[..., Any]] | None = None,
    budget_ms: float | None = None,
    max_per_category: int = 0,
    pass_index: int = 0,
    extra_test_dirs: tuple[str, ...] = (),
    progress: Callable[[int, int, float], None] | None = None,
    scope_tests: bool = True,
    use_cache: bool = True,
    isolated: bool = False,
    mutant_slice: tuple[int, int] | None = None,
    trace_budget_s: float | None = _WESKER_DEFAULT_TRACE_BUDGET_S,
    trace_progress: Callable[[int, int, float], None] | None = None,
    trace_session_budget_s: float | None = _WESKER_DEFAULT_TRACE_SESSION_BUDGET_S,
    include_shaped: bool = True,
    two_sign: bool = False,
    full_matrix: bool = False,
) -> ProfilingResult:
    """Profile one function with Wesker and return the raw ``ProfilingResult``.

    ``full_matrix`` asks the SAME measurement for the per-test kill relation (#145): every test that
    reaches a mutant is run against it, and the result carries ``kill_relation`` (each killed mutant's
    every killer, with its own reason). It adds a field and changes no verdict, but it runs tests a
    first-killer run skips, so only a caller whose result feeds a cover, a redundant set, a per-test
    discharge or a removal's need asks for it. An engine that cannot offer it leaves the result without
    the field, which `audit.kill_relation_of` names.

    When ``tests`` is None, they are discovered via Wesker's pytest-first backend
    (``discover_test_callables``), so idiomatic parametrized suites are bound and
    run — not skipped. When ``is_pure`` is None it is auto-detected (purity module),
    which lets Wesker drop STATE mutations for pure functions.

    ``extra_test_dirs`` are roots OUTSIDE ``project_root`` to also collect tests
    from — so a re-profile counts tests a caller wrote out-of-tree (converge's
    ``--write-dir`` on a scratch dir). Without it those tests are invisible and the
    kill count is a misleading 0%.
    """
    root = os.path.abspath(project_root)
    full = file if os.path.isabs(file) else os.path.join(root, file)
    if _session_baseline_scope_for(full) == "foreign_file":
        # The live baseline never traced this file (#103): measure on the per-function baseline the
        # seam documents as the fallback, with the session's holder withdrawn for this call only.
        from Wesker.engine import _SESSION_BASELINE

        token = _SESSION_BASELINE.set(None)
        try:
            return profile(
                file,
                function,
                project_root,
                is_pure=is_pure,
                tests=tests,
                budget_ms=budget_ms,
                max_per_category=max_per_category,
                pass_index=pass_index,
                extra_test_dirs=extra_test_dirs,
                progress=progress,
                scope_tests=scope_tests,
                use_cache=use_cache,
                isolated=isolated,
                mutant_slice=mutant_slice,
                trace_budget_s=trace_budget_s,
                trace_progress=trace_progress,
                trace_session_budget_s=trace_session_budget_s,
                include_shaped=include_shaped,
                two_sign=two_sign,
                full_matrix=full_matrix,
            )
        finally:
            _SESSION_BASELINE.reset(token)
    # A target inside the engine doing the measuring is measured isolated, whatever the caller asked: an
    # in-process mutant would run inside the measurement (`engine_ownership`). Decided BEFORE the cache
    # gate below, which an isolated run bypasses.
    _ownership = target_engine_ownership(full)
    if _ownership == "engine_owned":
        isolated = True
    # Before ANY import can touch the target — test discovery and the traced
    # baseline both import it transitively — retire a possibly-stale bytecode
    # cache, or every number below describes a file no longer on disk.
    _purge_stale_bytecode(full)
    with open(full, encoding="utf-8") as fh:
        tree = ast.parse(fh.read(), filename=full)

    qualname, node = _resolve(tree, function)
    if node is None:
        raise LookupError(f"function {function!r} not found in {file}")

    pure = _is_pure(node, is_method="." in (qualname or "")) if is_pure is None else is_pure
    # AsyncFunctionDef has the same shape Wesker's mutators walk. two_sign opts the codomain
    # operator μ⁻ (MutationCategory.OUTPUT) into the universe — the two-sign contract
    # σ(P, μ ∪ μ⁻); off by default, so the one-sign universe and its policy id are unchanged.
    categories = filter_categories(node, pure, two_sign=two_sign)  # type: ignore[arg-type]
    rel = os.path.relpath(full, root)
    func_key = f"{rel}::{qualname}"

    if tests is None:
        tests = _discover_profile_tests(root, rel, tree, extra_test_dirs)

    # The budgets above default to the ENGINE's, imported — not to `None`. `None` is a real
    # value meaning "unbounded", so restating the session default as None claimed every
    # library/MCP run was unbounded when the baseline had actually used the engine's 300s. The
    # key then recorded `∞` for a bounded run — a false statement about how the verdict was
    # measured — and, because the key differs, the CLI (`:50,300`) and every library caller
    # (`:50,∞`) wrote SEPARATE rows for the identical question. Neither could ever warm the
    # other: alternating the two surfaces paid the full cold trace every time, ~100x, silently,
    # and it read as "the tool is slow". One number, one owner; a default that disagrees with
    # the engine's is a second copy wearing a default's clothes.
    #
    # Content-hashed verdict cache: an unchanged function + unchanged exercising
    # tests + same sampling params + same trace budgets yield the same profile, so serve it
    # from disk instead of re-running every mutant — the re-audit-while-editing win. Keyed on
    # the function's AST dump (position-independent: editing OTHER functions never
    # invalidates this one) + the tests' sources + (max_per_category, pass_index) + the trace
    # budgets, which decide how much of the baseline was measured at all and therefore what
    # `truncated`/`line_coverage` say. Scope-invariant: scoped and full runs are proven
    # verdict-identical, so `paths`-scoped collection does NOT belong in the key.
    from . import verdict_cache

    # Which budgets actually produced this verdict? Inside a live session, NOT these arguments:
    # `_build_test_scope` prefers the session baseline and never consults them, so the suite is
    # traced under the SEAM's budgets and `truncated`/`line_coverage` follow from those. Keying on
    # the arguments instead states a number that had no bearing on the answer — and every caller
    # that does not thread budgets through (audit_suite, converge, certify, decompose_apply,
    # classify_survivors, and this package's MCP surface) then writes its result under the
    # DEFAULTS' key, so a tightly-budgeted run's under-count is served to a later default run as
    # if it were whole. Ask the session what it measured under; fall back to the arguments only
    # outside one, where they do drive the per-function trace and the key is honest again.
    # Non-forcing by construction: this must not build the baseline a cache hit exists to skip.
    try:
        from Wesker.engine import session_budgets as _session_budgets

        _measured_under = _session_budgets()
    except ImportError:  # older Wesker without the accessor — the arguments are all there is
        _measured_under = None

    # The pytest REGIME this verdict is measured under (#63): plugins / import-mode / rootdir / ini.
    # Read non-forcingly from the session holder (like the budgets above), so a warm verdict measured
    # under one regime is not served under another. Empty outside a session or on an older Wesker —
    # `cache_key` then leaves the key byte-identical, never invalidating on unknown-regime.
    try:
        from Wesker.engine import session_regime_digest as _session_regime

        _regime = _session_regime()
    except ImportError:  # older Wesker without the accessor — regime unknown, key unchanged
        _regime = ""
    # Inside a live session, an empty regime means at least one plugin/config identity was not
    # observable. Two unknown regimes must never compare equal: bypass both verdict-cache read and
    # write. Outside a session `_measured_under is None`; the historical standalone cache remains.
    # An isolated proof observation is always fresh; an in-process cache entry is not its evidence.
    _cache_allowed = use_cache and not isolated and not (_measured_under is not None and not _regime)

    ck = verdict_cache.cache_key(
        func_key,
        ast.dump(node),
        tests,
        max_per_category,
        pass_index,
        _measured_under if _measured_under is not None else (trace_budget_s, trace_session_budget_s),
        _regime,
        include_shaped=include_shaped,
        two_sign=two_sign,
        full_matrix=full_matrix,
    )
    if _cache_allowed:
        hit = verdict_cache.get(root, ck)
        if hit is not None:
            # A cached verdict is a real ProfilingResult; attach the basis fresh (the cache serializes
            # known fields, not this Detective-side object) so a warm run reads it too (#X4).
            hit.measurement_basis = ck  # ty: ignore[unresolved-attribute]
            hit.profile_extra_test_dirs = extra_test_dirs  # ty: ignore[unresolved-attribute]
            hit.engine_ownership = _ownership  # ty: ignore[unresolved-attribute]
            return _attach_function_basis(hit, root, node)

    # Pass the live target so Wesker seeds the mutant namespace from its
    # __globals__ (module helpers/constants/imports resolve inside the mutant).
    original = _load_original(full, qualname or function)

    # TARGET-FIRST. In a live session, fork a per-function baseline holder, SEED it with the
    # tests that statically name THIS target, and hand the rest to Wesker for lazy widening on a
    # survivor (or an uncovered line). The fork means seeding this function cannot corrupt a sibling
    # profiled in the same session. A LEAF ORPHAN (nothing reaches the target) SYNTHESIZES from an
    # empty baseline instead of tracing the suite (the synthesis floor, TEST_BASIS); the full-baseline
    # path is kept only when a reacher exists but nothing is deferred. Routing is the APPLICABILITY
    # BOUND (founder ruling 2026-09-05), not a speedup, so a failure in this block is NAMED and runs
    # nothing (#91, `routing_outcome`) — it used to "degrade to the ordinary full run", which is the
    # whole collection, silently.
    _seed_token = None
    _widen_tests: list[Callable[..., Any]] | None = None
    _session_baseline = None
    _routing_counts: dict[str, int] = {}
    # The tests this run may EXECUTE for this function, once routing has decided them; None = routing
    # was not attempted (no live session, unscoped, an engine without target-first) and the collection
    # stands. A routing FAILURE is not None: it is the empty pool, below.
    _pool: list[Callable[..., Any]] | None = None
    _impossible_ids: set[int] = set()
    _dynamic_ids: tuple[str, ...] = ()
    _route_attempted = False
    _route_raised = False
    _route_error = ""
    if _WESKER_TARGET_FIRST and scope_tests and tests:
        from Wesker.engine import _SESSION_BASELINE as _session_baseline

        # A ContextVar read with a default cannot raise, so it sits outside the guarded block: whether
        # routing was ATTEMPTED must be known even when the attempt fails.
        _holder = _session_baseline.get()
        _route_attempted = _holder is not None
        try:
            if _holder is not None:
                _target_name = (qualname or function).split(".")[-1]
                _route_budgets = (
                    _measured_under
                    if _measured_under is not None
                    else (trace_budget_s, trace_session_budget_s)
                )
                # ONE router for the widen and the capture harvest (`_route_tests`): static item /
                # fixture / caller evidence (the one-hop backward slice, #15 B — a test of a public
                # caller that never names the private target routes as `caller_reaches`) plus observed
                # reach from the persistent trace cache. An older Wesker raises ImportError inside it,
                # caught below — the same degradation to the full run as before.
                _cands, _unknowns, _impossible, _observed, _caller_names = _route_tests(
                    root,
                    full,
                    tree,
                    _target_name,
                    tests,
                    set(_executable_lines(node)),
                    _route_budgets,
                    _regime,
                )
                _routing_counts = {
                    "candidate": len(_cands),
                    "unknown": len(_unknowns),
                    "impossible": len(_impossible),
                    "observed": len(_observed),
                }
                # A proof-grade impossible test (observed non-reach under a complete regime) provably
                # cannot kill any of this target's mutants, so it leaves the POOL entirely (#D3, §14),
                # not merely the widen list — else it re-enters through every `_tests_for` fallback and
                # is run for nothing. Sound: a non-reacher's exclusion is a Layer-3 observation.
                _impossible_ids = {id(t) for t in _impossible}
                # A reacher must exist for an empty seed to be productive: a direct/fixture candidate,
                # or a caller-reaching test (#15 B — a test whose body names a production caller of the
                # target). A LEAF ORPHAN (no candidate, no tested caller) has no reacher, so it
                # SYNTHESIZES from an empty baseline — it NEVER traces the suite (the synthesis floor).
                # The route code travels WITH each unknown now (#D3), so read `caller_reaches` off the
                # tag instead of re-parsing every unknown's body a second time.
                _has_caller_reacher = bool(_caller_names) and any(
                    code == "caller_reaches" for _, code in _unknowns
                )
                _disposition = _activate_target_first(
                    len(_cands), _has_caller_reacher, len(_unknowns), len(_impossible)
                )
                if _disposition == "seed":
                    _seeded = _holder.fork()
                    _seeded.seed(_cands)
                    _seed_token = _session_baseline.set(_seeded)
                    # THE POOL IS THE CONSULTED SET — the candidates, then the widen-admitted,
                    # shape-admitted unknowns (`_consulted_pool`, which says why each stratum is in or
                    # out). One derivation, shared with the two-sign codomain fallback (#92).
                    _pool, _widen_tests, _not_consulted, _deferred_shaped = _consulted_pool(
                        _cands, _unknowns, include_shaped
                    )
                    # Disclose only when there IS a deferral — a zero would clutter the census and
                    # break its exact-partition consumers for the hermetic common case.
                    if _deferred_shaped:
                        _routing_counts["deferred_shaped"] = _deferred_shaped
                    if _not_consulted:
                        _routing_counts["not_consulted"] = _not_consulted
                    _dynamic_ids = _dynamic_unconsulted(_unknowns)
                elif _disposition == "synthesize":
                    # Seed EMPTY (the forked baseline traces nothing) and profile against NO tests, so
                    # every mutant survives and routes to the existing synthesis pass. Disposition-exact:
                    # a true orphan's whole suite kills zero of its mutants, identical to the empty set.
                    _seeded = _holder.fork()
                    _seeded.seed([])
                    _seed_token = _session_baseline.set(_seeded)
                    _widen_tests = []
                    _pool = []
                    # A leaf orphan traces nothing: every unknown is unconsulted, and the census says so.
                    if _unknowns:
                        _routing_counts["not_consulted"] = len(_unknowns)
        # BLE001: routing is the applicability bound (#91) — its failure is caught to be NAMED, never widened
        except Exception as exc:  # noqa: BLE001
            # A raise AFTER the seed was installed (the shape admission below `.set` can raise) must not
            # leave this function's seeded fork in the session's context: `reset` restores exactly the
            # holder the call found. The token used to be dropped un-reset, so the fork outlived the call.
            if _seed_token is not None and _session_baseline is not None:
                _session_baseline.reset(_seed_token)
                _seed_token = None
            _route_raised = True
            _route_error = _routing_error_text(exc)
    _routing = routing_outcome(_route_attempted, _route_raised)
    if _routing == ROUTING_FAILED and _session_baseline is not None:
        # The bound is unknown, so NO test is authorised: the empty pool, no widen, and no census — the
        # partition, if one was half-computed, did not decide what runs. And NO HOLDER for the call: the
        # session's shared holder builds its baseline over the whole collection on first read, which is
        # the widening this exists to stop, so the engine sees no session baseline and traces the empty
        # pool. The finally below restores the holder. The result is cut `routing_failed` (validity).
        _pool, _widen_tests, _routing_counts = [], [], {}
        _seed_token = _session_baseline.set(None)
    _prof_kwargs: _ProfilingOptions = {"widen_tests": _widen_tests} if _WESKER_TARGET_FIRST else {}
    if isolated:
        _prof_kwargs["isolated"] = True
        if _WORKER_MEM_LIMIT_MB:
            _prof_kwargs["worker_mem_limit_mb"] = _WORKER_MEM_LIMIT_MB
    if full_matrix and _WESKER_FULL_MATRIX:
        _prof_kwargs["full_matrix"] = True
    from Wesker.ci import _PROJECT_ROOT

    _root_token = _PROJECT_ROOT.set(root)
    try:
        _engine_budget_ms = budget_ms
        if two_sign:
            from .capture import capture_return_types

            # The harvest shares the execution allowance. Its failure must also
            # restore the seeded holder, so it belongs inside this finally scope.
            _harvest_t0 = time.monotonic()
            _capture_kwargs: _CaptureOptions = (
                {"deadline": _harvest_t0 + max(0.0, budget_ms) / 1000.0} if budget_ms is not None else {}
            )
            _prof_kwargs["observed_return_types"] = capture_return_types(
                original,
                _pool if _pool is not None else [t for t in tests if id(t) not in _impossible_ids],
                **_capture_kwargs,
            )
            _engine_budget_ms = remaining_budget_ms(budget_ms, (time.monotonic() - _harvest_t0) * 1000.0)
        result = run_function_profiling(  # type: ignore[arg-type]
            node,
            func_key,
            categories,
            _pool if _pool is not None else [t for t in tests if id(t) not in _impossible_ids],
            original,
            budget_ms=_engine_budget_ms,
            max_per_category=max_per_category,
            pass_index=pass_index,
            progress=progress,
            scope_tests=scope_tests,
            mutant_slice=mutant_slice,
            trace_budget_s=trace_budget_s,
            trace_progress=trace_progress,
            trace_session_budget_s=trace_session_budget_s,
            **_prof_kwargs,
        )
    finally:
        _PROJECT_ROOT.reset(_root_token)
        if _seed_token is not None and _session_baseline is not None:
            _session_baseline.reset(_seed_token)
    if full_matrix and not _WESKER_FULL_MATRIX:
        # Asked for and not offered (an older Wesker): the result carries no relation, and says so by
        # name rather than by an absence a reader could take for "nothing was killed" (#145).
        result.kill_relation_standing = "absent"  # type: ignore[attr-defined]  # ty: ignore[unresolved-attribute]
    if _routing_counts:
        result.test_routing = _routing_counts
    # The tests not consulted BECAUSE their dispatch is dynamic (#107, #77): named, so a page can say which
    # and why instead of calling a line they might execute "uncovered". Carried with the cached row.
    result.not_consulted_dynamic = _dynamic_ids  # ty: ignore[unresolved-attribute]
    # The routing outcome travels WITH the measurement it bounded (#91), the same Detective-side
    # convention as test_routing: `validity.normalize_validity` consumes the code — a `routing_failed`
    # run is cut, so it is never cached or certified — and the report and --json carry the error as the
    # evidence for the remedy. Absent on a cache hit, which returned above: a cut run is never stored.
    result.routing_outcome = _routing  # ty: ignore[unresolved-attribute]
    result.routing_error = _route_error  # ty: ignore[unresolved-attribute]
    if two_sign:
        # Carry the observed codomain (μ⁻ Fork 2) as a Detective-side attribute — the same
        # convention as test_routing / function_basis — so classify_survivors can regenerate the
        # SAME content-addressed OUTPUT mutants (its by_id) that it must witness-search. Computed ONCE
        # (#92): the verdict cache stores it with the row and restores it on a hit, so a warm run
        # carries the cold run's observation; only a row cached before that lacks it, and
        # `codomain_source` then observes over the consulted pool, never the collection.
        result.observed_return_types = _prof_kwargs.get("observed_return_types")  # type: ignore[attr-defined]  # ty: ignore[unresolved-attribute]
    # Collection completeness (the "degrade loudly" enforcement for the test FLOOR). Tests that failed
    # to COLLECT (an import error — a torch dep, a broken conftest) are silently absent from the routed
    # suite, so a mutant only their tests would kill reads as candidate-equivalent and the COMPLETE
    # claim is unsafe. The runner captured the erroring node-ids during THIS profiling's collection
    # (Wesker `last_collection_errors`, live in this context); attach them the same way as test_routing
    # so `normalize_validity` cuts the run. Attached even when empty (collection observed, 0 errors), so
    # a clean run reads "observed, none" rather than "absent" — a cache hit returns above and stays
    # absent, correctly, because it re-collected nothing.
    from Wesker.pytest_discovery import last_collection_errors as _last_collection_errors

    result.collection_errors = _last_collection_errors()  # type: ignore[attr-defined]  # ty: ignore[unresolved-attribute]
    # Only cache COMPLETE runs — a budget/memory-exhausted partial must not be served
    # later as if it were the whole profile.
    # Admit on the engine's OWN validity verdict, not a correlate of it (#60). `not
    # budget_exhausted` answers a narrower question: a budget overrun is one way a measurement
    # becomes invalid, and the engine also refuses to gate on an uncontained worker or a cut
    # phase — reporting those as `is_gateable=False` with `budget_exhausted` still False. Every
    # such result was cached here and later served as a verdict, its invalidity discarded at the
    # one point downstream code could no longer recover it. Wesker #19 made that state MORE
    # reachable by clearing gateability from the baseline trace.
    # Normalized ONCE, at the adapter boundary, rather than re-read field by field here (#60).
    # This site used to do its own `getattr(result, "is_gateable", sentinel)` dance, which is the
    # same reconstruction performed in a second place — and a second place is where the two
    # answers drift. `admits_certificate` is absorbing and strictly stronger than the old
    # conjunction: a result the engine calls gateable but whose coverage depth is `cut` is now
    # refused here too, which is the "truncated depth cannot satisfy completeness" requirement.
    # Detective-side attributes, deliberately not ProfilingResult fields: the verdict cache stores the
    # declared fields (`asdict`), and these describe THIS measurement, not the verdict it caches.
    result.measurement_basis = ck  # ty: ignore[unresolved-attribute]
    result.profile_extra_test_dirs = extra_test_dirs  # ty: ignore[unresolved-attribute]
    result.engine_ownership = _ownership  # ty: ignore[unresolved-attribute]
    _validity = normalize_validity(result)
    if _cache_allowed and verdict_cache.proof_cache_admits(
        gateable=_validity.admits_certificate,
        budget_exhausted=result.budget_exhausted,
        engine_reports_gateable=_validity.engine_reports_gateable,
    ):
        verdict_cache.put(root, ck, verdict_cache.key_prefix(func_key), result)
    return _attach_function_basis(result, root, node)


@dataclasses.dataclass(frozen=True)
class TraceTier:
    """Tier 1 (issue #52): what the BASELINE TRACE alone knows — no mutation. `tests_reaching` /
    `tests_total` is the fan-in (how many discovered tests execute a line of this function); the
    line counts are the coverage; `mutant_count` is the universe size the mutation tier WOULD run,
    generated from the AST without executing anything. The cheap-honest answer `audit --plan` reports
    to decide whether the mutation budget is worth spending — every field is available before the
    first mutant, and it proves nothing about behaviour on its own."""

    function: str
    tests_reaching: int
    tests_total: int
    executable_lines: int
    covered_lines: int
    mutant_count: int
    # The mutation POLICY ``mutant_count`` was estimated under (#127): one-sign by default. Under
    # ``two_sign`` it counts the static universe only; the type-conditional OUTPUT mutants need the
    # codomain the run observes, so it is a lower bound there.
    two_sign: bool = False


@restores_process_state(declared_roots)
def trace_tier(
    file: str,
    function: str,
    project_root: str = ".",
    *,
    trace_progress: Callable[[int, int, float], None] | None = None,
    two_sign: bool = False,
) -> TraceTier:
    """Compute :class:`TraceTier` — the trace-only tier (issue #52), reusing the exact discovery and
    trace primitives ``profile`` does but STOPPING before mutation. No kills, no verdict; the fan-in,
    the line coverage, and the mutant-universe size, which is all the mutation budget decision needs."""
    root = os.path.abspath(project_root)
    full = file if os.path.isabs(file) else os.path.join(root, file)
    _purge_stale_bytecode(full)
    with open(full, encoding="utf-8") as fh:
        tree = ast.parse(fh.read(), filename=full)
    qualname, node = _resolve(tree, function)
    if node is None:
        raise LookupError(f"function {function!r} not found in {file}")
    rel = os.path.relpath(full, root)
    func_names = [qn for qn, _ in walk_functions(tree)]
    # Match `profile`'s universe (§4.6, E1): scope discovery to the regime's testpaths, or the
    # trace-only tier predicts fan-in / mutant-budget over a BROADER set than the mutation tier runs —
    # `audit --plan`'s numbers would describe a different universe than the profile they inform (e.g.
    # counting `.venv*` test files a declared testpaths excludes). One of the five call sites #4.6
    # named as not threading the regime; this is the trace tier's.
    from .regime import resolve_regime

    testpaths = resolve_regime(root).testpaths
    tests = discover_test_callables(root, rel, func_names, testpaths=testpaths)
    original = _load_original(full, qualname or function)
    exec_lines = set(_executable_lines(node))  # type: ignore[arg-type]
    coverage = (
        _trace_line_coverage(tests, original, exec_lines, progress=trace_progress)
        if tests and original is not None and exec_lines
        else {}
    )
    covered = {ln for lines in coverage.values() for ln in lines}
    pure = _is_pure(node, is_method="." in (qualname or ""))
    # The run's POLICY (#127): `filter_categories` opts the μ⁻ OUTPUT operators in under two-sign, so the
    # estimate counts the universe the audit it prices will measure, not always the one-sign one.
    categories = filter_categories(node, pure, two_sign=two_sign)  # type: ignore[arg-type]
    mutant_count = sum(1 for _ in generate_mutants(node, categories))
    return TraceTier(
        function=f"{rel}::{qualname}",
        tests_reaching=sum(1 for lines in coverage.values() if lines),
        tests_total=len(tests),
        executable_lines=len(exec_lines),
        covered_lines=len(exec_lines & covered),
        mutant_count=mutant_count,
        two_sign=two_sign,
    )


def _count_decompose_seams(file: str, function: str, project_root: str = ".") -> int:
    """ACTIONABLE structural extraction candidates for ``function`` — single-exit, small-interface,
    AND worth applying — the STRUCTURAL decomposability signal, read from the AST alone (no tests).

    Single-sources the actionable-seam predicate with ``apply_decomposition`` (issue #33): it counts
    only candidates that also pass the wrapper / body-fraction value gate apply trials, so a diagnose
    that reports a 'clean seam' and routes to ``decompose --apply`` cannot land on a candidate apply
    then declines as low-value. Best-effort: any failure returns 0, so a structural read never breaks
    a diagnose. Paired with regime B in the CLI as the convergent flag.
    """
    try:
        from .decompose_apply import actionable_seam_count

        root = os.path.abspath(project_root)
        full = file if os.path.isabs(file) else os.path.join(root, file)
        with open(full, encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=full)
        _, node = _resolve(tree, function)
        return actionable_seam_count(node) if node is not None else 0
    # BLE001: a structural read must never fail a diagnose
    except Exception:  # noqa: BLE001
        return 0


def _parsimony_signals(
    file: str, function: str, scope: ScopeMap, project_root: str = "."
) -> ParsimonySignals | None:
    """The SICP parsimony advisory read for ``function`` — cohesion / complexity / interface width
    (from the AST) fused with the overload / regime / seam lenses off ``scope`` (from the mutation
    profile). Advisory ONLY, never a proof, and never drives the ``DO THIS`` action. Best-effort:
    any failure returns None, so the stylistic read never breaks a diagnose — the same discipline
    as :func:`_count_decompose_seams`. Takes ``scope`` already carrying ``decompose_seams`` so the
    seam / regime lenses read the finished map."""
    try:
        from .parsimony import parsimony_from_function

        root = os.path.abspath(project_root)
        full = file if os.path.isabs(file) else os.path.join(root, file)
        with open(full, encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=full)
        _, node = _resolve(tree, function)
        if node is None:
            return None
        line_span = (node.end_lineno or node.lineno) - node.lineno + 1
        return parsimony_from_function(node, scope, line_span)  # type: ignore[arg-type]
    # BLE001: an advisory read must never fail a diagnose
    except Exception:  # noqa: BLE001
        return None


@restores_process_state(declared_roots)
def diagnose(
    file: str,
    function: str,
    project_root: str = ".",
    *,
    is_pure: bool | None = None,
    tests: list[Callable[..., Any]] | None = None,
    budget_ms: float | None = None,
    progress: Callable[[int, int, float], None] | None = None,
    trace_budget_s: float | None = _WESKER_DEFAULT_TRACE_BUDGET_S,
    trace_progress: Callable[[int, int, float], None] | None = None,
    trace_session_budget_s: float | None = _WESKER_DEFAULT_TRACE_SESSION_BUDGET_S,
    include_shaped: bool = True,
    two_sign: bool = False,
) -> ScopeMap:
    """Profile ``function`` and reshape the result into a behavioral-scope map.

    Always attaches the STRUCTURAL decomposition signal (``decompose_seams``) so the CLI can
    pair it with regime B — the convergent "really two things" flag.
    """
    result = profile(
        file,
        function,
        project_root,
        is_pure=is_pure,
        tests=tests,
        budget_ms=budget_ms,
        progress=progress,
        trace_budget_s=trace_budget_s,
        trace_progress=trace_progress,
        trace_session_budget_s=trace_session_budget_s,
        include_shaped=include_shaped,
        two_sign=two_sign,
    )
    scope = scope_from_profiling(result)

    from dataclasses import replace

    # WHY DIAGNOSE PROBES THE IMPORT, when converge and audit do not have to. `load_failed` is not a
    # Wesker fact — `validity.normalize_validity`'s docstring says so in as many words: the engine
    # profiles fine because mutants come from the AST without importing anything, and the failure is
    # discovered later by `classify_survivors`. Converge and audit run that; diagnose does not, so
    # the signal was simply absent here, and the report attributed a 0-pin run to ABSENT TESTS on a
    # module that never imported — then routed to a `converge` that exits 3 for the import.
    #
    # The SAME derivation those two use, never a second one that can drift from it.
    #
    # GATED so the healthy path never pays: a mutant killed by a test is proof the module imported,
    # so the probe only runs when nothing was value-killed. That is also the condition
    # `classify_survivors` itself uses (`if unclassified_descs`), for the same reason.
    if not result.value_killed:
        _full = file if os.path.isabs(file) else os.path.join(project_root, file)
        scope = replace(scope, load_failure=_load_failure_reason(_full) or "")

    # Attach the structural seam count FIRST, then the parsimony read — its seam / regime lenses
    # read the finished map (§ the advisory is a superset of the seam+regime "is this >1 thing").
    scope = replace(scope, decompose_seams=_count_decompose_seams(file, function, project_root))
    return replace(scope, parsimony=_parsimony_signals(file, function, scope, project_root))


def _compile_mutant(mutant: Any, original: Callable[..., Any]) -> Callable[..., Any] | None:
    """Compile a mutant's AST into a callable, seeded with the original's globals so
    it resolves sibling helpers/constants/imports. None if it won't build.

    A μ⁻ Form-B wrapper mutant has no compilable AST — its codomain is delivered otherwise than by
    the return value (a generator's yields), so it is a RUNTIME wrapper of the original. Build it by
    calling the factory, exactly as Wesker's ``evaluate_mutant`` does, so its survivors are
    witness-searched here too rather than dropped as un-buildable."""
    if getattr(mutant, "wrapper_factory", None) is not None:
        try:
            return mutant.wrapper_factory(original) if original is not None else None
        # BLE001: a wrapper that won't build simply cannot be witnessed
        except Exception:  # noqa: BLE001
            return None
    try:
        module_ast = ast.Module(body=[mutant.mutated_node], type_ignores=[])
        ast.fix_missing_locations(module_ast)
        code = compile(module_ast, "<mutant>", "exec")
        namespace: dict[str, Any] = dict(getattr(original, "__globals__", None) or {})
        # S102: # nosec B102 — intentional: compiling an AST mutant
        exec(code, namespace)  # noqa: S102
        name = getattr(mutant.mutated_node, "name", None)
        return namespace.get(name) if name else None
    # BLE001: a mutant that won't compile simply cannot be witnessed
    except Exception:  # noqa: BLE001
        return None


_SCALAR_SAMPLE: dict[str, Any] = {
    "int": 1,
    "str": "x",
    "float": 1.0,
    "bool": True,
    "tuple": (1,),
    "list": [1],
    "dict": {},
}


def _field_type_name(field: Any) -> str | None:
    """Base type name of a dataclass field, whether its annotation is a live type or
    a string (``from __future__ import annotations`` makes them strings)."""
    ann = field.type
    if isinstance(ann, str):
        return ann.split("|")[0].split("[")[0].strip() or None
    return getattr(ann, "__name__", None)


def _synth_value(type_name: str | None, namespace: dict, depth: int = 0) -> Any:
    """One representative value for a bare type NAME (used for dataclass fields,
    whose annotations arrive as strings): a scalar sample, or a dataclass instance
    with each field recursively synthesized. None when not constructible."""
    if type_name in _SCALAR_SAMPLE:
        return _SCALAR_SAMPLE[type_name]
    cls = namespace.get(type_name) if type_name else None
    if depth < 4 and isinstance(cls, type) and dataclasses.is_dataclass(cls):
        try:
            return cls(**{f.name: _synth_field(f, namespace, depth + 1) for f in dataclasses.fields(cls)})
        # BLE001: an unconstructible field just yields no instance
        except Exception:  # noqa: BLE001
            return None
    return None


def _synth_field(field: Any, namespace: dict, depth: int) -> Any:
    """Synthesize one dataclass field, honoring PARAMETRIZED annotations
    (``tuple[str, str]`` -> ``('x', 'x')``, ``list[int]`` -> ``[1]``, ``X | None``) by
    parsing the annotation string and routing through ``_synth_from_ann`` — not just the
    coarse base type name, which would give a bare ``(1,)`` for ``tuple[str, str]`` and
    break callers that unpack it."""
    ann = field.type
    if isinstance(ann, str):
        try:
            return _synth_from_ann(ast.parse(ann, mode="eval").body, namespace, depth)
        except (SyntaxError, ValueError):
            return _synth_value(_field_type_name(field), namespace, depth)
    return _synth_value(getattr(ann, "__name__", None), namespace, depth)


def _dataclass_field_variants(value: Any, cap: int = 4) -> list:
    """A few variants of a synthesized dataclass INSTANCE that differ in their bool and
    Optional fields — so branches that test those fields (``if x.flag``, ``if x.opt is
    not None``) are exercised, and mutants on them are distinguished. The base instance
    plus, per bool field, a flipped copy and, per Optional-typed field, a ``None`` copy;
    capped. Returns ``[value]`` unchanged when ``value`` is not a dataclass instance."""
    if not (dataclasses.is_dataclass(value) and not isinstance(value, type)):
        return [value]
    variants = [value]
    for f in dataclasses.fields(value):
        if len(variants) >= cap:
            break
        cur = getattr(value, f.name)
        ann = f.type if isinstance(f.type, str) else getattr(f.type, "__name__", "")
        if isinstance(cur, bool):
            variants.append(dataclasses.replace(value, **{f.name: not cur}))
        elif isinstance(ann, str) and "None" in ann and cur is not None:
            variants.append(dataclasses.replace(value, **{f.name: None}))
    return variants


def distinct_field_value(current: Any) -> Any:
    """A value guaranteed ``!= current`` and of a compatible shape, or ``None`` when none can
    be synthesized from the value alone (#67 B2, pure — pinned).

    The DIFFERENTIAL half of domain-object synthesis. B0 (topology) and B1 (guard) get a survivor
    REACHED; this VARIES a synthesized dataclass field so a mutation that READS that field is
    distinguished. ``_dataclass_field_variants`` already flips bool fields and nulls Optionals — this
    extends the same idea to the VALUE-bearing fields (str / int / float / list / tuple) whose specific
    content a ``serialize_rule``-style mutation reads and which the bool/None grid never moves: the §6
    band-2 (expressible-but-hard) increment, the differential ``p_field`` of Def. 11.8(vi).

    ``bool`` is tested BEFORE ``int`` because it is an ``int`` subclass and the two mean different
    fences (a flipped flag vs a boundary step); collapsing them was the recurring conflation bug. The
    string prefix and the list/tuple length change are chosen only to GUARANTEE distinctness from
    ``current`` — the down-payment B0/B1 also make (a fixed candidate that may or may not distinguish;
    the search adopts it only on a NEW kill). ``None`` return is the honest limit: a dict / set /
    nested-object field, or a ``None`` current (which the annotation-driven Optional path already
    covers), yields no value-only variant, so such a residual stays a fixture hand-back rather than a
    fabricated — and possibly cross-field-invalid — object.
    """
    if isinstance(current, bool):
        return not current
    if isinstance(current, int):
        return current + 1
    if isinstance(current, float):
        return current + 1.0
    if isinstance(current, str):
        return "x" + current
    if isinstance(current, (list, tuple)):
        rest = list(current)[1:] if current else ["x"]
        return type(current)(rest)
    return None


def _synth_from_ann(ann, namespace: dict, depth: int = 0) -> Any:
    """One representative value for an annotation NODE, recursing into container
    element types (``list[str]`` -> ``['x']``, ``dict[str, int]`` -> ``{'x': 1}``)
    and ``X | None`` unions, then falling back to name-based scalar/dataclass synth.

    An ``ast.*``-typed parameter yields a :class:`SourceExpr` (a parsed node paired
    with the source that rebuilds it), so AST-consuming functions become exercisable
    and round-trip into a runnable test."""
    ast_input = synth_ast_input(_type_of(ann))
    if ast_input is not None:
        return ast_input
    if depth < 5 and isinstance(ann, ast.Subscript) and isinstance(ann.value, ast.Name):
        container, elt = ann.value.id, ann.slice
        if container in ("dict", "Dict", "Mapping") and isinstance(elt, ast.Tuple) and len(elt.elts) == 2:
            return {
                _synth_from_ann(elt.elts[0], namespace, depth + 1): _synth_from_ann(
                    elt.elts[1], namespace, depth + 1
                )
            }
        if container in ("list", "List", "Sequence", "Iterable"):
            return [_synth_from_ann(elt, namespace, depth + 1)]
        if container in ("set", "Set", "frozenset"):
            return {_synth_from_ann(elt, namespace, depth + 1)}
        if container in ("tuple", "Tuple"):
            elts = elt.elts if isinstance(elt, ast.Tuple) else [elt]
            return tuple(
                _synth_from_ann(e, namespace, depth + 1)
                for e in elts
                if not (isinstance(e, ast.Constant) and e.value is Ellipsis)
            )
        if container == "Optional":
            return _synth_from_ann(elt, namespace, depth + 1)
    if isinstance(ann, ast.BinOp) and isinstance(ann.op, ast.BitOr):
        for side in (ann.left, ann.right):  # X | None -> synth X
            if not (isinstance(side, ast.Constant) and side.value is None):
                return _synth_from_ann(side, namespace, depth + 1)
    return _synth_value(_type_of(ann), namespace, depth)


def _literal_values(node: ast.AST) -> list:
    """The constant value(s) a comparator denotes: a bare literal, or the elements of a
    literal tuple/list/set (``x in ("a", "b")``). A non-literal yields nothing."""
    if isinstance(node, ast.Constant):
        return [node.value]
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return [e.value for e in node.elts if isinstance(e, ast.Constant)]
    return []


def _compared_literals(node: ast.AST) -> dict[str, list]:
    """Per parameter, the literal values the function's own body tests it AGAINST.

    ``if plan == "pro"`` is not a semantic prior. The domain of ``plan`` is written in the
    source — it is a fact in the symbol table, free to read. Without this an unannotated
    string-dispatch parameter fell to the int grid, every candidate died on the function's
    own ``raise ValueError(f"unknown plan: {plan}")``, and the CLI handed the user a
    ``--input`` residual for a value the AST already held. §10 counted that as the Zone-3
    domain-value boundary; it is not one. The boundary is where a value appears NOWHERE in
    the text — a valid ProfilingResult, a domain object — not where the function spells its
    own domain out in equality tests.

    Only equality/membership ops: ``>``/``>=`` describe an ORDER, not a domain, and belong
    to the BOUNDARY mutator, which already names the edge it needs.
    """
    found: dict[str, list] = {}
    for cmp_node in ast.walk(node):
        if not isinstance(cmp_node, ast.Compare) or not isinstance(cmp_node.left, ast.Name):
            continue
        name = cmp_node.left.id
        for op, comparator in zip(cmp_node.ops, cmp_node.comparators, strict=False):
            if not isinstance(op, (ast.Eq, ast.NotEq, ast.In, ast.NotIn)):
                continue
            for value in _literal_values(comparator):
                bucket = found.setdefault(name, [])
                if value not in bucket:
                    bucket.append(value)
    return found


def _neighbor_inputs(supplied: list[tuple]) -> list[tuple]:
    """±1 neighbors of each numeric coordinate of a SUPPLIED input, one coordinate at a time.

    A human supplies an input because its region matters — almost always a boundary the
    synthesized grids cannot reach — and a boundary mutant can differ only one step PAST the
    supplied edge: `quantity >= 50` mutated to `quantity == 50` agrees at the supplied
    `(50, …)` and differs at `(51, …)`. The neighbors are OURS, not the human's — they are
    fabrications, and the caller must gate them behind the same world-effects check as every
    other invented value. Bounded by |supplied| × arity × 2.
    """
    out: list[tuple] = []
    for args in supplied:
        for i, v in enumerate(args):
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                continue
            for nv in (v - 1, v + 1):
                cand = args[:i] + (nv,) + args[i + 1 :]
                if cand not in out and cand not in supplied:
                    out.append(cand)
    return out


def _ordering_edge_values(node: ast.AST) -> dict[str, list]:
    """Per parameter, the ordering-comparison edges the body tests it against — each integer
    edge bracketed by its neighbors.

    `_compared_literals` deliberately stops at equality/membership: `>= 50` describes an
    ORDER, not a domain. But the order's EDGE is still where behavior changes, and the
    witness search can only distinguish a boundary mutant if some candidate lands on each
    side of it. `quantity >= 50` mutated to `quantity == 50` differs only STRICTLY ABOVE
    the edge — a value the built-in integer grid (±3) can never reach when the edge is 50,
    so the mutant read "candidate-equivalent" while `quantity == 51` kills it. For an
    integer edge C: C-1, C, C+1 (one candidate on each side plus the edge itself, which
    brackets every one-sided mutation of the comparison); a float edge contributes itself.
    """
    found: dict[str, list] = {}
    for cmp_node in ast.walk(node):
        if not isinstance(cmp_node, ast.Compare) or not isinstance(cmp_node.left, ast.Name):
            continue
        name = cmp_node.left.id
        for op, comparator in zip(cmp_node.ops, cmp_node.comparators, strict=False):
            if not isinstance(op, (ast.Lt, ast.LtE, ast.Gt, ast.GtE)):
                continue
            for value in _literal_values(comparator):
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    continue
                neighbors = [value - 1, value, value + 1] if isinstance(value, int) else [value]
                bucket = found.setdefault(name, [])
                for v in neighbors:
                    if v not in bucket:
                        bucket.append(v)
    return found


def _input_grids(node: ast.FunctionDef | ast.AsyncFunctionDef, namespace: dict) -> list[list]:
    """Per-parameter candidate value lists: the literals the function tests the parameter
    against (its own declared domain) first, then a built-in grid for scalars; for an
    AST-typed param a GRID of real nodes; for a sequence param a set of LENGTH VARIANTS
    (empty / single / two field-variant elements); for a bare dataclass param its FIELD
    VARIANTS (bool flipped, Optional None); else the integer fallback — so functions
    taking structured inputs become exercisable and their field/length branches are all
    covered.
    """
    from .array_inputs import array_grid

    domain = _compared_literals(node)
    edges = _ordering_edge_values(node)
    grids: list[list] = []
    for arg in node.args.args:
        if arg.arg in ("self", "cls"):
            continue
        arrays = array_grid(arg.annotation, namespace)
        if arrays is not None:
            grids.append(arrays)
            continue
        name = _type_of(arg.annotation)
        if name is not None and name.startswith("ast."):
            # An AST parameter needs MANY nodes, not one. Going through
            # ``_synth_from_ann`` yields a single representative, and one input can only
            # distinguish a mutant on a line it happens to reach — every other survivor
            # is then reported "equivalent but UNPROVEN", which is a fact about the
            # synthesizer masquerading as a fact about the code. Measured on Wesker's
            # ``_deletable_stmt_ids``: 64 of 68 behaviors unprovable from one sample.
            grid = list(ast_grid(name))
        elif name is not None and not is_scalar_type(name):
            variants = _seq_length_variants(arg.annotation, namespace)
            if variants is not None:
                grid = variants
            else:
                value = _synth_from_ann(arg.annotation, namespace)
                grid = _dataclass_field_variants(value) if value is not None else _grid_for(name)
        else:
            grid = _grid_for(name)
        # The function's own equality literals LEAD: they are the values it actually
        # distinguishes between, and a synthesized int can only ever reach the else/raise.
        # Ordering EDGES (with their integer neighbors) follow — the values that put a
        # candidate on each side of every boundary the body draws.
        lead = domain.get(arg.arg, []) + [
            v for v in edges.get(arg.arg, []) if v not in domain.get(arg.arg, [])
        ]
        if lead:
            grid = lead + [v for v in grid if v not in lead]
        grids.append(grid)
    return grids


def _seq_length_variants(ann: ast.AST | None, namespace: dict) -> list | None:
    """For a ``list``/``Sequence`` annotation, candidate values at lengths 0, 1, and 2 —
    the length-2 case pairing two field-variant elements so branches that depend on both
    sequence LENGTH (empty/single/2+) and on the ELEMENTS' bool/Optional fields are all
    exercised. None when the annotation is not a recognized sequence.

    ``ann`` is Optional because an UNANNOTATED parameter has ``arg.annotation is None``, and
    that is one of the "not a recognized sequence" cases this already answers — the isinstance
    below rejects it on the first line. The signature said otherwise until the callers were
    narrowed to real function nodes and the mismatch stopped being hidden behind a blanket
    ``type: ignore``."""
    if not (isinstance(ann, ast.Subscript) and isinstance(ann.value, ast.Name)):
        return None
    if ann.value.id not in ("list", "List", "Sequence", "Iterable"):
        return None
    elem = _synth_from_ann(ann.slice, namespace, depth=1)
    if elem is None:
        return None
    variants = _dataclass_field_variants(elem)
    v0 = variants[0]
    v1 = variants[1] if len(variants) > 1 else v0
    return [[], [v0], [v0, v1]]


# B0 (#15 F0): the fixed cross-referential topology library — index-valid adjacency lists a scalar
# or length-variant grid cannot construct. Each inner integer is a VALID index into the outer list
# for that list's own length, so a worklist/fixpoint target (structural_input_difficulty ==
# "deep_structural") is actually driven through its recursive states rather than skimming the
# empty/single/pair length branches _seq_length_variants already covers. Small and fixed on purpose:
# a bounded down-payment on routing the un-killed residual to synthesis (F0's tractable case), NOT
# general worklist synthesis — arbitrary depth and arbitrary cross-reference stay the open frontier.
# All are --input-expressible, so a witness found here still renders as a pasteable nested list.
_ADJACENCY_TOPOLOGIES: list[list[list[int]]] = [
    [[0]],  # one node, self-loop
    [[1], [0]],  # two-node cycle
    [[1], [2], []],  # three-node chain, terminating
    [[], []],  # two nodes, no edges (disconnected)
    [[1, 2], [2], []],  # branch with a shared successor
]

_NESTED_SEQ = ("list", "List", "Sequence", "Iterable", "tuple", "Tuple")


def _is_nested_int_container(ann: ast.AST | None) -> bool:
    """True for a ``list[list[int]]`` / ``list[tuple[int, ...]]`` style annotation — a sequence whose
    element is itself a sequence of ``int``. Restricted to an ``int`` leaf on purpose: the topology
    trick is that the inner values are valid INDICES back into the outer list, so a non-int leaf is
    not indexable that way and stays ordinary synthesis's job.
    """

    def _seq_over(n: ast.AST | None) -> ast.AST | None:
        if isinstance(n, ast.Subscript) and isinstance(n.value, ast.Name) and n.value.id in _NESTED_SEQ:
            inner = n.slice
            # tuple[X, ...] carries an ast.Tuple slice; the element type is its first entry.
            if isinstance(inner, ast.Tuple) and inner.elts:
                inner = inner.elts[0]
            return inner
        return None

    inner = _seq_over(ann)
    leaf = _seq_over(inner)
    return isinstance(leaf, ast.Name) and leaf.id == "int"


def _nested_int_container_positions(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[int]:
    """Indices — in the SAME ``self``/``cls``-skipped order :func:`_input_grids` builds its grids in —
    of positional parameters annotated as a nested integer container: the slots an adjacency topology
    fills, aligned so the caller can swap them into the grid list position-for-position.
    """
    positions: list[int] = []
    idx = 0
    for arg in node.args.args:
        if arg.arg in ("self", "cls"):
            continue
        if _is_nested_int_container(arg.annotation):
            positions.append(idx)
        idx += 1
    return positions


def _structural_topology_inputs(node: ast.FunctionDef | ast.AsyncFunctionDef, namespace: dict) -> list[tuple]:
    """B0 (#15 F0): full positional-argument tuples that place a cross-referential adjacency topology
    in every nested-int-container slot and the ordinary synthesized grid in every other, for a
    ``deep_structural`` (worklist) target. Empty when the target has no such parameter.

    These are OUR fabrications, so the caller applies the same world-effects gate the rest of the
    fabricated pool obeys; the search is positive-only, so a topology that distinguishes a survivor
    upgrades it to a proven KILL and one that does not leaves the residual exactly as it was.
    """
    positions = _nested_int_container_positions(node)
    if not positions:
        return []
    grids = _input_grids(node, namespace)
    for i in positions:
        if i < len(grids):
            grids[i] = list(_ADJACENCY_TOPOLOGIES)
    return bounded_product(grids)


def _referential_inputs(node: ast.FunctionDef | ast.AsyncFunctionDef, namespace: dict) -> list[tuple]:
    """B-ref (#67): coupling-aware inputs for a value-referential CONDITIONING EDGE. When
    :func:`conditioning_edge` finds a dict keyed on a collection parameter's field and a SECOND
    parameter whose values key into it, fill the collection slot with cross-referential records
    (:func:`coupled_topologies`) and the referencing slot with keys that name INTO them — the tie an
    independent grid cannot build, which is why a coupled survivor reads as unreached. Every other
    slot takes the ordinary grid default. Empty when there is no edge.

    Positive-only, exactly as B0/B1: these are OUR fabrications, applied through the same world-effects
    gate, and adopted only where they prove a NEW kill — a coupling that distinguishes a survivor
    upgrades it to a proven KILL, one that does not leaves the residual exactly as it was. The records
    and seeds are ``--input``-expressible (str / list[str]), so a coupling kill still renders as a
    pasteable ``--input``.
    """
    edge = conditioning_edge(node)
    if edge is None:
        return []
    coll_idx, key_field, ref_idx = edge
    grids = _input_grids(node, namespace)
    n = len(grids)
    if not (0 <= coll_idx < n and 0 <= ref_idx < n and coll_idx != ref_idx):
        return []
    arity = max(_record_arity(node), key_field + 1)
    out: list[tuple] = []
    for records, seeds in coupled_topologies(arity, key_field, _dep_field(node)):
        row = [grids[i][0] if grids[i] else None for i in range(n)]
        row[coll_idx] = records
        row[ref_idx] = seeds
        out.append(tuple(row))
    return out


def representative_site(node: ast.FunctionDef | ast.AsyncFunctionDef, namespace: dict) -> list[dict]:
    """Golden call sites: a base site (numeric/unannotated params get 1, 2, 3… for
    order-distinction, other scalars a sample value, container/dataclass params a
    synthesized value), PLUS a variant site for each param whose domain has genuinely
    distinct shapes — a length-2 value for a sequence param, each further grid node for
    an AST param. Golden capture pins the output at each; the minimize/audit pass then
    keeps only the sites that uniquely cover a kill or a line — so the suite stays
    minimal without a per-grid explosion.

    AST PARAMS NEED VARIANTS FOR THE SAME REASON SEQUENCES DO. A sequence param's
    length-2 variant exists because empty/single/many are different branches; an AST
    param's node shapes are different branches in exactly the same way (a tuple-unpack
    target, an except handler, a ``*args`` signature), and one representative reaches
    none of them. Without this the witness search could PROVE a mutant killable while
    the written tests never executed the line it lives on — measured on Wesker's
    ``_deletable_stmt_ids``: 29 mutants proven killable, a 22-line gap that would not
    close, and 11/68 killed no matter how rich the grid got, because generation drew
    one input while classification drew eight.
    """
    base: list = []
    variant_sites: list[tuple[int, Any]] = []  # (arg index, alternative value for it)
    n = 1
    for arg in node.args.args:
        if arg.arg in ("self", "cls"):
            continue
        name = _type_of(arg.annotation)
        if name in (None, "int"):
            base.append(repr(n))
            n += 1
        elif is_scalar_type(name):
            base.append(repr(_grid_for(name)[-1]))
        elif name is not None and name.startswith("ast."):
            grid = ast_grid(name)
            if not grid:
                base.append(repr(n))
                n += 1
                continue
            # A SourceExpr passes through as the OBJECT (eval_call_site skips
            # non-strings), so it reaches capture intact and renders as its
            # constructor source.
            base.append(grid[0])
            variant_sites.extend((len(base) - 1, alt) for alt in grid[1:])
        else:
            value = _synth_from_ann(arg.annotation, namespace)
            base.append(value if isinstance(value, SourceExpr) else repr(value if value is not None else n))
            variants = _seq_length_variants(arg.annotation, namespace)
            if variants is not None and variants[-1]:  # the [elem, elem] length-2 variant
                variant_sites.append((len(base) - 1, repr(variants[-1])))
    sites = [{"positional_args": base}]
    for idx, alt in variant_sites:
        variant = list(base)
        variant[idx] = alt
        sites.append({"positional_args": variant})
    return sites


def _unreachable_inputs_note(
    node: ast.AST,
    qualname: str,
    inferred: dict[str, str] | None = None,
    effects: tuple[str, ...] = (),
) -> str:
    """Actionable Zone-3 message when synthesized inputs can't exercise a function.

    ``effects`` changes the REASON, and the reason is the whole message. When the function
    escapes the process we did not try the grids and find them wanting — we refused to invent a
    value at all. Saying "every candidate raised" there would be a plain lie about our own
    behaviour, and it would send someone hunting for a type problem that does not exist.

    The opaque "candidate inputs don't exercise this function" leaves the user with
    nothing to do. Per the three-zone contract, an un-exercisable function is a
    handoff, not a dead end: name each parameter and its declared type (``unannotated``
    when the signature omits it, or the call-site-inferred type when we recovered one)
    and say exactly how to supply a real sample, so the user can resolve the tiny
    fraction the deterministic layer provably cannot.
    """
    inferred = inferred or {}
    params: list[str] = []
    args = getattr(node, "args", None)
    for a in getattr(args, "args", []) or []:
        if a.arg in ("self", "cls"):
            continue
        if a.annotation is not None:
            ann = ast.unparse(a.annotation)
        elif a.arg in inferred:
            ann = f"{inferred[a.arg]} (inferred from call site)"
        else:
            ann = "unannotated"
        params.append(f"{a.arg}: {ann}")
    sig = ", ".join(params) if params else "no positional params"
    if effects:
        return (
            f"{qualname}({sig}) {effects[0]}, so NO input was invented for it — a fabricated "
            "value for a function that escapes this process is not a guess, it is damage. "
            "Only a real sample can classify these: supply an --input, or add a test that "
            "calls it (its arguments are then evidence, and are used)"
        )
    return (
        f"synthesized inputs don't exercise {qualname}({sig}) — every candidate raised; "
        "provide a real sample (pass call_site_inputs to converge, or add a literal "
        "call site) so killability can be determined"
    )


def _resolve_class(type_name: str, project_root: str) -> type | None:
    """Resolve a type NAME (``ScopeMap``; ``list[X]`` -> ``list``, so pass a base name)
    to its class object by finding the ``class`` definition in the repo and importing that
    module. Synthesis then runs in the DEFINING module's namespace, where the class AND its
    sibling nested types resolve — the target's own module usually does not import them, so
    synthesizing there returns None. None if the class is not found or not importable."""
    base = type_name.split("[")[0].split("|")[0].strip()
    if not base.isidentifier():
        return None
    root = os.path.abspath(project_root)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d != "__pycache__"]
        for fn in filenames:
            if not fn.endswith(".py"):
                continue
            path = os.path.join(dirpath, fn)
            try:
                with open(path, encoding="utf-8") as fh:
                    src = fh.read()
            except OSError:
                continue
            if f"class {base}" not in src:  # cheap prefilter before parsing
                continue
            try:
                tree = ast.parse(src)
            except SyntaxError:
                continue
            if any(isinstance(n, ast.ClassDef) and n.name == base for n in tree.body):
                obj = _load_original(path, base)
                if isinstance(obj, type):
                    return obj
    return None


def _synth_inferred_inputs(
    node: ast.AST, qualname: str, project_root: str, namespace: dict
) -> tuple[list[tuple], dict[str, str]]:
    """One correlated input tuple for a function whose UNANNOTATED params have types
    recoverable from call sites ([[infer_param_types]]). Each inferred type is resolved to
    its defining module and synthesized there (so nested dataclass / ``list[Dataclass]``
    fields build correctly); an annotated param synthesizes from its annotation; anything
    left over gets an integer. Returns ``([tuple] or [], inferred_types)`` — the tuple
    exercises the formatter/domain-object functions the per-parameter integer grids cannot,
    and the types feed the actionable note even when a value cannot be built.
    """
    args = [a for a in getattr(getattr(node, "args", None), "args", []) or [] if a.arg not in ("self", "cls")]
    inferred = infer_param_types(qualname, project_root, [a.arg for a in args])
    if not inferred:
        return [], {}
    values: list[Any] = []
    for a in args:
        if a.annotation is not None:
            values.append(_synth_from_ann(a.annotation, namespace))
        elif a.arg in inferred:
            cls = _resolve_class(inferred[a.arg], project_root)
            mod = sys.modules.get(cls.__module__) if cls is not None else None
            value = _synth_value(cls.__name__, vars(mod)) if (cls is not None and mod is not None) else None
            if value is None:
                return [], inferred  # type known (for the note) but no value could be built
            values.append(value)
        else:
            values.append(1)
    return [tuple(values)], inferred


def _is_identical_mutant(mutant: Any) -> bool:
    """Whether a Wesker mutant's tree is its original's (D#142 item 2): object handling around
    `mutant_identity`. A mutant that is absent, or whose trees cannot be dumped, is not identical."""
    if mutant is None:
        return False
    try:
        dumps = (ast.dump(mutant.original_node), ast.dump(mutant.mutated_node))
    # BLE001: a tree that cannot be dumped is "unknown", which is not identity
    except Exception:  # noqa: BLE001
        return False
    standing = mutant_identity(*dumps)
    if standing == "identical":
        return True
    if standing == "unknown":
        return False  # a missing tree says nothing: not identity
    return False  # "differs"


def _args_among(args: tuple, calls: Sequence[tuple]) -> bool:
    """Whether ``args`` equals one of ``calls`` (D#140 item 6, pure — pinned). Equality, with a value that
    cannot be compared (an array, an object raising in ``__eq__``) counting as different: the answer only
    ever withholds an ask, so an unsure "no" keeps the ask."""
    for call in calls:
        try:
            if tuple(call) == tuple(args):
                return True
        # BLE001: an incomparable value is "not the same input", never a failure of the page
        except Exception:  # noqa: BLE001
            continue
    return False


def _safely_fresh(candidate: tuple, pool: Sequence[tuple]) -> bool:
    """True when ``candidate`` is not already in ``pool`` — surviving hostile ``__eq__``.

    Membership runs ``==`` between CAPTURED user values and pool inputs; a captured object
    whose comparison raises (a test double asserting "never compare me") took down the whole
    converge run at the dedup step. A raising comparison means "not provably a duplicate":
    keep the candidate — the worst case is one redundant classification pass, not a crash.
    """
    try:
        return candidate not in pool
    # BLE001: any raising __eq__/__contains__ counts as "fresh"
    except Exception:  # noqa: BLE001
        return True


def rescue_disposition(
    expressible: bool, rescuable: bool, has_inexpressible_witness: bool, takes_arguments: bool = True
) -> str:
    """Whether the pool-poverty rescue — an expensive capture that RUNS the covering tests — is
    worth running, or the run should terminate early and ask for ``--input`` (pure — pinned).

    The rescue's value is STRUCTURED inputs a grid cannot fabricate ("a domain-object parameter no
    grid can build", "a witness only a test can build"). When the function is grid-FRIENDLY —
    ``exercising`` is a literal input (``expressible``) and no killable witness is inexpressible —
    captures cannot supply what the grid could not, so running the whole suite to hunt a
    distinguishing literal is futile (it burned the full --deadline on ARC-scale suites). The honest,
    fast path is to ask the human for the value only they know — the same "supply what only you know"
    contract as elsewhere. A named code, never a bool:

      "nothing"         not rescuable — no residual to rescue
      "no_input"        the function takes no arguments (D#140): its one call is every input there is,
                        so there is nothing to ask for, and the suite's calls are that same call
      "skip_ask_input"  grid-friendly + no inexpressible witness — skip the capture, ask for --input
      "run"             a non-literal (structured/object) input is in play — the capture may help
    """
    if not rescuable:
        return "nothing"
    if not takes_arguments:
        return "no_input"
    if expressible and not has_inexpressible_witness:
        return "skip_ask_input"
    return "run"


def structural_retry_gate(
    is_deep_structural: bool,
    has_persisting_candidate: bool,
    has_effects: bool,
    wall_exhausted: bool,
) -> str:
    """B0 (#15 F0, pure — pinned): whether to retry classification over the cross-referential
    topology library after the first pass (and any capture-rescue) still leaves a candidate-
    equivalent survivor on a ``deep_structural`` (worklist/fixpoint) target.

    The topologies are FABRICATED inputs, so the retry obeys the same two gates the fabricated grid
    pool does: never on an effectful target — a fabricated adjacency list is damage, not a guess —
    and never once the aggregate wall is gone (#31: a cut run keeps its first-pass verdicts rather
    than starting a search it cannot finish). And there is nothing to gain when no candidate-
    equivalent residual remains to upgrade. A named code, never a bool:

      "skip"  not deep_structural, nothing left to upgrade, effectful, or wall exhausted
      "run"   a worklist target still has a candidate-equivalent residual and the search is safe
    """
    if not is_deep_structural:
        return "skip"
    if not has_persisting_candidate:
        return "skip"
    if has_effects:
        return "skip"
    if wall_exhausted:
        return "skip"
    return "run"


def guard_comparison_target(op: str, const: int) -> int | None:
    """The integer a variable must take to satisfy a simple comparison guard ``<var> OP const``
    (B1 guard-directed synthesis, #15 F0 — pure, pinned).

    A reachability-identified survivor sits behind a branch the grid never entered; the branch's OWN
    guard names the reaching condition, so for a comparison against a constant we synthesize the single
    adjacent integer that satisfies it. For ``len(<var>) OP const`` the same target is the LENGTH the
    container must have (the caller builds a list of it). None when the operator is not one a single
    adjacent integer satisfies — the honest limit that keeps this bounded, leaving the survivor a caveat
    rather than a fabricated kill.

      ">": const+1   "<": const-1   ">=": const   "<=": const   "==": const   "!=": const+1
    """
    if op == ">":
        return const + 1
    if op == "<":
        return const - 1
    if op in (">=", "==", "<="):
        return const
    if op == "!=":
        return const + 1
    return None


def guard_retry_gate(has_candidate_equivalent: bool, has_effects: bool, wall_exhausted: bool) -> str:
    """Whether to run the B1 guard-directed retry after the first pass (and B0) left a candidate-
    equivalent (#15 F0, pure — pinned). A named code, never a bool.

    Like B0's gate, the synthesized inputs are OUR fabrications, so the retry obeys the same two gates
    the fabricated grid pool does: never on an effectful target — a guard-satisfying value CALLS the
    target, damage not a guess — and never once the aggregate wall is gone (#31: a cut run keeps its
    first-pass verdicts). And there is nothing to gain when no candidate-equivalent remains to upgrade.

      "run"   a candidate-equivalent remains and the search is safe
      "skip"  nothing left to upgrade, effectful, or wall exhausted
    """
    if not has_candidate_equivalent:
        return "skip"
    if has_effects:
        return "skip"
    if wall_exhausted:
        return "skip"
    return "run"


def domain_variant_retry_gate(has_candidate_equivalent: bool, has_effects: bool, wall_exhausted: bool) -> str:
    """Whether to run the B2 domain-object differential retry after B0/B1 left a candidate-equivalent
    (#67, pure — pinned). A named code, never a bool.

    Same three gates every fabricated-pool retry obeys, kept a SEPARATE symbol from B1's
    ``guard_retry_gate`` so the B2 stage is independently tunable and independently disablable in a
    test (the B0/B1 precedent: each active-search stage owns its gate). The synthesized dataclass
    variants CALL the target, so never on an effectful one (damage, not a guess); never once the
    aggregate wall is gone (#31: a cut run keeps its first-pass verdicts); nothing to gain when no
    candidate-equivalent remains to upgrade.

      "run"   a candidate-equivalent remains and the search is safe
      "skip"  nothing left to upgrade, effectful, or wall exhausted
    """
    if not has_candidate_equivalent:
        return "skip"
    if has_effects:
        return "skip"
    if wall_exhausted:
        return "skip"
    return "run"


_GUARD_OPS: dict[type, str] = {
    ast.Gt: ">",
    ast.Lt: "<",
    ast.GtE: ">=",
    ast.LtE: "<=",
    ast.Eq: "==",
    ast.NotEq: "!=",
}


def _guard_pins(node: ast.AST, lineno: int, params: list[str]) -> dict[int, Any]:
    """B1: {param-index -> a value that satisfies the SIMPLE comparison guard gating ``lineno``}.

    Handles ``<param> OP const`` (the param, an int, takes the adjacent value) and ``len(<param>) OP
    const`` (the param, a list, takes ``[1..target]`` — a non-trivial list of the target length, so a
    value-mutant on its elements is distinguishable, not zeroed out). Only the branch tests that ENCLOSE
    ``lineno`` (``if``/``while`` whose body spans it), matching :func:`_line_guards`. Anything else — a
    boolean op, a call, a non-int constant, a comparison against a non-param — is left un-pinned: the
    honest bound that keeps a survivor a caveat rather than a fabricated kill.
    """

    def _spans(stmts: list) -> bool:
        return any(
            getattr(s, "lineno", 1 << 30) <= lineno <= getattr(s, "end_lineno", getattr(s, "lineno", -1))
            for s in stmts
        )

    pins: dict[int, Any] = {}
    for n in ast.walk(node):
        body = getattr(n, "body", None)
        if not (isinstance(n, (ast.If, ast.While)) and body and _spans(body)):
            continue
        test = n.test
        if not (isinstance(test, ast.Compare) and len(test.ops) == 1 and len(test.comparators) == 1):
            continue
        op = _GUARD_OPS.get(type(test.ops[0]))
        right = test.comparators[0]
        if op is None or not (isinstance(right, ast.Constant) and isinstance(right.value, int)):
            continue
        left = test.left
        target = guard_comparison_target(op, right.value)
        if target is None:
            continue
        if isinstance(left, ast.Name) and left.id in params:
            pins[params.index(left.id)] = target
        elif (
            isinstance(left, ast.Call)
            and isinstance(left.func, ast.Name)
            and left.func.id == "len"
            and len(left.args) == 1
            and isinstance(left.args[0], ast.Name)
            and left.args[0].id in params
            and target >= 0
        ):
            pins[params.index(left.args[0].id)] = list(range(1, target + 1))
    return pins


def _guard_directed_inputs(
    node: ast.FunctionDef | ast.AsyncFunctionDef, namespace: dict, target_lines: frozenset[int]
) -> list[tuple]:
    """B1 (#15 F0): full positional-arg tuples that satisfy the simple comparison guard gating each
    target line, so a reachability-identified survivor behind ``len(x) > 5`` / ``x == 42`` is actually
    REACHED. Each tuple pins the guarded parameter(s) to a satisfying value and takes the ordinary grid
    default elsewhere. Empty when no target line has a synthesizable guard — the honest limit.

    These are OUR fabrications, so the caller applies the same world-effects gate the rest of the
    fabricated pool obeys; the search is positive-only, so an input that distinguishes a survivor
    upgrades it to a proven KILL and one that does not leaves the residual exactly as it was.
    """
    params = [
        a.arg for a in getattr(getattr(node, "args", None), "args", []) or [] if a.arg not in ("self", "cls")
    ]
    if not params:
        return []
    grids = _input_grids(node, namespace)
    base = [g[0] if g else 0 for g in grids]
    seen: set[tuple] = set()
    out: list[tuple] = []
    for ln in target_lines:
        pins = _guard_pins(node, ln, params)
        if not pins:
            continue
        args = list(base)
        for i, v in pins.items():
            if i < len(args):
                args[i] = v
        try:
            key = tuple(tuple(a) if isinstance(a, list) else a for a in args)
        except TypeError:
            key = None
        if key is not None and key in seen:
            continue
        if key is not None:
            seen.add(key)
        out.append(tuple(args))
    return out


def boundary_probe_gate(residual: int, has_effects: bool, expressible: bool, wall_exhausted: bool) -> str:
    """Whether the boundary-probe pass runs over a survivor residual, and if not, WHY (#71, pure — pinned).

    The residual on a ``✓ COMPLETE modulo N`` was read as an undecidability frontier, and measurement
    says much of it was search budget (§R5b, five for five). The probes are boundary values of a
    FULLY-EXPRESSIBLE signature (:func:`equivalence.boundary_probe_values`), so the pass obeys the gates
    every fabricated pool obeys — and its code travels to the report, because "probed, nothing
    distinguished them" and "never probed" warrant different sentences beside a `flag`:

      "run"                 a residual remains, every parameter has a literal probe domain, it is safe
      "skip_no_residual"    nothing to probe: no candidate-equivalent, crash-only or flagged survivor
      "skip_effects"        the target escapes the process — a fabricated probe CALLS it, damage not a
                            guess (the same gate as the grid); its residual is UNPROBED
      "skip_inexpressible"  some parameter has no literal probe domain (a domain object): no ``--input``
                            spells a probe, so the residual is the fixture caveat's, UNPROBED here
      "skip_wall"           the aggregate deadline is gone (#31): keep the verdicts, say UNPROBED

    Ordered so the reason reported is the binding one: with no residual nothing else matters; an
    effectful target is never probed even if its inputs could be typed.
    """
    if residual <= 0:
        return "skip_no_residual"
    if has_effects:
        return "skip_effects"
    if not expressible:
        return "skip_inexpressible"
    if wall_exhausted:
        return "skip_wall"
    return "run"


def _probe_constant_values(node: ast.AST) -> list:
    """The literal value(s) a comparison operand denotes — a constant, a signed constant, or the
    constants of a literal tuple/list/set (``x in ("a", "b")``). A non-literal yields nothing."""
    try:
        value = ast.literal_eval(node)
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        return []
    if isinstance(value, (tuple, list, set, frozenset)):
        return [v for v in value if isinstance(v, (bool, int, float, str, type(None)))]
    return [value] if isinstance(value, (bool, int, float, str, type(None))) else []


def _compared_constants(node: ast.AST) -> dict[str, list]:
    """Per parameter NAME, the literals the body compares it against — equality, membership AND
    ordering, the name on either side, in source order (#71). `_compared_literals` stops at equality
    and `_ordering_edge_values` reads only a left-hand name; the boundary probe wants every edge."""
    found: dict[str, list] = {}
    for cmp_node in ast.walk(node):
        if not isinstance(cmp_node, ast.Compare):
            continue
        operands = [cmp_node.left, *cmp_node.comparators]
        for left, right in zip(operands, operands[1:], strict=False):
            for name_side, value_side in ((left, right), (right, left)):
                if isinstance(name_side, ast.Name):
                    bucket = found.setdefault(name_side.id, [])
                    for value in _probe_constant_values(value_side):
                        if (type(value), value) not in {(type(b), b) for b in bucket}:
                            bucket.append(value)
    return found


def _table_keys(node: ast.AST, namespace: dict) -> dict[str, list]:
    """Per parameter NAME, the keys of a TABLE the body indexes with it (#71): ``{"a": …}.get(p, …)``,
    ``{"a": …}[p]``, or the same through a module-level dict (``_TABLE.get(p)``). A string-dispatch
    parameter's domain is written in the table, not in a comparison — `line_gap_why`'s shape — and a
    probe that never lands on a key leaves every entry but the default unreached."""
    found: dict[str, list] = {}

    def keys_of(table: ast.AST) -> list:
        if isinstance(table, ast.Dict):
            return [v for k in table.keys if k is not None for v in _probe_constant_values(k)]
        if isinstance(table, ast.Name) and isinstance(namespace.get(table.id), dict):
            return [k for k in namespace[table.id] if isinstance(k, (bool, int, float, str))]
        return []

    for n in ast.walk(node):
        if (
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr == "get"
            and n.args
            and isinstance(n.args[0], ast.Name)
        ):
            table, key = n.func.value, n.args[0].id
        elif isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Name):
            table, key = n.value, n.slice.id
        else:
            continue
        bucket = found.setdefault(key, [])
        for value in keys_of(table):
            if value not in bucket:
                bucket.append(value)
    return found


def _read_keys(node: ast.AST, limit: int = 6) -> list[str]:
    """String keys the body reads off a mapping, in source order (#71): ``d.get("k")``, ``d["k"]``,
    ``"k" in d``, and the members of a literal key set it tests (``k not in ("a", "b")``). Bounded, so
    a dict-heavy body cannot multiply the probe pool."""
    keys: list[str] = []

    def add(value: object) -> None:
        if isinstance(value, str) and value not in keys and len(keys) < limit:
            keys.append(value)

    for n in ast.walk(node):
        if (
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr == "get"
            and n.args
            and isinstance(n.args[0], ast.Constant)
        ):
            add(n.args[0].value)
        elif isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Constant):
            add(n.slice.value)
        elif (
            isinstance(n, ast.Compare)
            and len(n.ops) == 1
            and isinstance(n.ops[0], (ast.In, ast.NotIn))
            and isinstance(n.left, (ast.Name, ast.Constant))
        ):
            # `"k" in d` names a key; `k not in ("a", "b")` names the key set a loop variable is
            # tested against. A CALL's result tested for membership (`decide(...) in ("x", "y")`) is a
            # code, not a key, and is left out.
            for operand in (n.left, *n.comparators):
                for value in _probe_constant_values(operand):
                    add(value)
    return keys


def _is_optional_annotation(ann: ast.AST | None) -> bool:
    """``X | None``, ``Optional[X]`` or ``Union[..., None]`` — a parameter whose ``None`` is a member."""
    if isinstance(ann, ast.BinOp) and isinstance(ann.op, ast.BitOr):
        return any(
            (isinstance(side, ast.Constant) and side.value is None) or _is_optional_annotation(side)
            for side in (ann.left, ann.right)
        )
    if isinstance(ann, ast.Subscript) and isinstance(ann.value, ast.Name):
        if ann.value.id == "Optional":
            return True
        if ann.value.id == "Union":
            members = ann.slice.elts if isinstance(ann.slice, ast.Tuple) else [ann.slice]
            return any(isinstance(m, ast.Constant) and m.value is None for m in members)
    return False


def _mapping_value_type(ann: ast.AST | None) -> str:
    """The declared VALUE type of a ``dict[K, V]`` / ``Mapping[K, V]`` annotation (through ``| None``),
    or "" when undeclared."""
    if isinstance(ann, ast.BinOp) and isinstance(ann.op, ast.BitOr):
        return _mapping_value_type(ann.left) or _mapping_value_type(ann.right)
    if (
        isinstance(ann, ast.Subscript)
        and isinstance(ann.value, ast.Name)
        and ann.value.id in ("dict", "Dict", "Mapping", "Optional")
    ):
        if ann.value.id == "Optional":
            return _mapping_value_type(ann.slice)
        if isinstance(ann.slice, ast.Tuple) and len(ann.slice.elts) == 2:
            return _type_of(ann.slice.elts[1]) or ""
    return ""


def _boundary_probe_inputs(node: ast.FunctionDef | ast.AsyncFunctionDef, namespace: dict) -> list[tuple]:
    """B4 (#71): the boundary-probe pool — every positional parameter's probes
    (:func:`equivalence.boundary_probe_values`), crossed by :func:`equivalence.probe_rows`.

    A parameter whose type has no probe domain of its own (a list, an AST node) takes its ordinary grid
    — with ``None`` in front when it is Optional — provided every value there is ``--input``-expressible.
    If ANY parameter cannot be probed with expressible values the signature is not fully expressible and
    this returns ``[]``: the domain-object passes (B2/B3) and the fixture caveat own that residual.
    """
    params = [a for a in node.args.args if a.arg not in ("self", "cls")]
    if not params:
        return [()]  # the whole input domain of a no-argument call — already tried, so nothing new
    constants = _compared_constants(node)
    for name, table_keys in _table_keys(node, namespace).items():
        bucket = constants.setdefault(name, [])
        bucket.extend(k for k in table_keys if (type(k), k) not in {(type(b), b) for b in bucket})
    keys = _read_keys(node)
    ordinary: list[list] | None = None
    grids: list[list] = []
    for index, arg in enumerate(params):
        optional = _is_optional_annotation(arg.annotation)
        probes = boundary_probe_values(
            _type_of(arg.annotation) or "",
            optional,
            constants.get(arg.arg, []),
            keys,
            _mapping_value_type(arg.annotation),
        )
        if probes is None:
            if ordinary is None:
                ordinary = _input_grids(node, namespace)
            fallback = list(ordinary[index]) if index < len(ordinary) else []
            probes = ([None] if optional else []) + fallback
        if not probes or not all(is_expressible(v) for v in probes):
            return []
        grids.append(probes)
    return probe_rows(grids)


def result_killers(result: Any) -> dict[str, list[str]]:
    """Every test known to kill each mutant of the profile ``result`` (#145): `minimize.known_killers`
    over the result's first-killer credit and, when it carries one, its per-test relation.

    For what a proof is verified against (the exact tests a certificate rests on), where any real killer
    is a sound member and the relation's rows make the basis independent of the order the tests ran. A
    relation the engine calls partial still lists only tests it saw kill, so it is used as far as it goes.
    """
    relation = {
        mutant: sorted(tests) for mutant, tests in (getattr(result, "kill_relation", None) or {}).items()
    }
    return known_killers(dict(getattr(result, "kill_matrix", None) or {}), relation)


def _detecting_test(kill_matrix: dict[str, list[str]], rec: dict) -> str:
    """The test a page names when it says a current test detects this mutant ("" for none) (D#110, D#113).

    ``kill_matrix`` is the map of EVERY test known to kill each mutant (`result_killers`: the profile's
    per-test relation joined with its first-killer credit, #145), so the name is a function of the suite
    and not of the order the tests ran; `minimize.detecting_test_name` picks the smallest id AS DISPLAYED,
    with Wesker's internal ``legacy:`` namespace stripped, so converge and ``flag`` name a test the same
    way. Looked up by the record's ``mutant`` (the matrix's key), then by the id's ``"<id>: "`` prefix,
    the two spellings the engine and Wesker's matrices have used."""
    tests = kill_matrix.get(str(rec.get("mutant", "") or ""))
    if not tests:
        prefix = f"{rec.get('mutant_id', '')}: "
        tests = next((t for k, t in kill_matrix.items() if k.startswith(prefix)), None)
    return detecting_test_name(list(tests or ()))


def _adopt_probe_verdicts(
    verdicts: list[MutantVerdict], manual: list[str], fence: list[str], probed: list[MutantVerdict]
) -> tuple[list[MutantVerdict], list[str], list[str]]:
    """Merge the boundary-probe pass's verdicts into the first pass's (#71) — POSITIVE-ONLY.

    ``probed`` holds the probe pool's verdicts for the residual records only. A probe value witness
    upgrades a candidate-equivalent OR a crash-only mutant to killable; a probe crash witness upgrades
    a candidate-equivalent to crash-only (it is then distinguished, so no longer an equivalence
    candidate); anything else leaves the first-pass verdict, its ``searched`` count extended by the
    probes it also survived — "no distinguishing input in N tried" then counts what was tried. A
    verdict for a FLAGGED record arrives only when the probe found a value witness (the classifier's
    ``contract_disposition`` routes it ``killable`` — proof outranks the flag), and moves the mutant
    out of the flagged bucket. Never a downgrade: a probe that times out yields no verdict here.
    """
    by_id = {p.mutant_id: p for p in probed}
    merged: list[MutantVerdict] = []
    for v in verdicts:
        p = by_id.pop(v.mutant_id, None)
        if p is None or v.killable:
            merged.append(v)
            continue
        searched = v.searched + p.searched
        if p.killable or (p.crash_only and not v.crash_only):
            merged.append(dataclasses.replace(p, searched=searched))
        else:
            merged.append(dataclasses.replace(v, searched=searched))
    manual_left, fence_left = list(manual), list(fence)
    for p in by_id.values():
        # A crash-only probe verdict also leaves a flagged bucket (D#110): it is the flag's
        # contradiction, not a candidate's upgrade.
        if not (p.killable or (p.crash_only and p.flag_contradicted_by)):
            continue
        for bucket in (manual_left, fence_left):
            if p.diff_summary in bucket:
                bucket.remove(p.diff_summary)
                break
        merged.append(p)
    return merged, manual_left, fence_left


# The recursion cap for nested-dataclass constructor rendering (#68a). A generous bound: real domain
# objects nest a handful deep; beyond it we abstain to a fixture hand-back rather than risk a cyclic
# or pathologically deep render. NOT a fitted number — a structural backstop against runaway/cycle.
_DOMAIN_NEST_CAP = 5


def domain_import_disposition(imports: tuple[str, ...]) -> str:
    """Whether a recursively-collected constructor import set renders unambiguously (#68a, pure — pinned).

    A nested-dataclass witness renders as ``Outer(child=Inner(...))`` (dataclass ``repr`` is recursive
    and round-trippable), and every class it names needs an import in the generated test header. Those
    imports are safe ONLY if each imported NAME binds to ONE source: two distinct
    ``from <mod> import <Name>`` lines with the SAME trailing ``Name`` collide, the second shadows the
    first, and the bare ``Name(...)`` in the repr then binds to the wrong class — a silently wrong test.

      ``"ok"``        every imported name binds a single source; the ``SourceExpr`` renders.
      ``"collision"`` two DISTINCT sources bind the same name — abstain to a fixture hand-back (#68b).

    A named code, never a bool: "renders" and "must abstain for a nameable reason" are different facts,
    and only the collision case is a genuine representation limit (never a synthesis-tractability one).
    Identical imports (the same class reached twice) are NOT a collision.
    """
    bound: dict[str, str] = {}
    for imp in imports:
        name = imp.rsplit(" import ", 1)[-1]  # "from <mod> import <Name>" -> the referenced Name
        if name in bound and bound[name] != imp:
            return "collision"
        bound[name] = imp
    return "ok"


def _domain_constructor_imports(instance: Any, _depth: int = 0) -> tuple[str, ...] | None:
    """Recursively collect the imports a dataclass instance's constructor ``repr`` needs (#68a).

    ``None`` (an honest fixture hand-back) when a field is neither expressible NOR a nested dataclass
    (a non-introspectable / built object — #68b's irreducible core), or nesting exceeds
    :data:`_DOMAIN_NEST_CAP`. Otherwise the union of ``from <mod> import <Head>`` over the instance and
    every nested dataclass it holds — the head name because a dataclass ``repr`` uses ``__qualname__``.
    """
    if _depth > _DOMAIN_NEST_CAP:
        return None
    if not (dataclasses.is_dataclass(instance) and not isinstance(instance, type)):
        return None
    cls = type(instance)
    top = cls.__qualname__.split(".")[0]  # dataclass repr uses __qualname__; import its head name
    imports: list[str] = (
        [] if cls.__module__ in ("builtins", None) else [f"from {cls.__module__} import {top}"]
    )
    for f in dataclasses.fields(instance):
        value = getattr(instance, f.name)
        if is_expressible(value):
            continue
        if dataclasses.is_dataclass(value) and not isinstance(value, type):
            nested = _domain_constructor_imports(value, _depth + 1)
            if nested is None:
                return None  # a deeper field is inexpressible / too deep — the whole render abstains
            imports.extend(nested)
        else:
            return None  # a non-expressible, non-dataclass leaf — the genuine fixture residual (#68b)
    return tuple(imports)


def _as_domain_source(instance: Any) -> SourceExpr | None:
    """A synthesized dataclass INSTANCE as a :class:`SourceExpr` — the live value plus the constructor
    ``repr`` and the imports that name its class(es) — so a B2/B3 witness renders as ``Cls(field=...)``,
    now RECURSIVELY through nested-dataclass fields (#67 B2; #68a nested-object closure).

    A standard dataclass ``repr`` IS its own constructor source and is recursive
    (``Outer(child=Inner(...))``), so ``expr`` needs no change; the nested case was blocked only by the
    flat expressibility gate and the single-class import. This walks the instance
    (:func:`_domain_constructor_imports`) to union every nested class's import, then gates on
    :func:`domain_import_disposition` for name collisions. ``None`` remains the honest residual — a
    fixture hand-back — for a non-introspectable / built leaf (#68b) or an ambiguous import set.
    """
    from .array_inputs import array_source

    array = array_source(instance)
    if array is not None:
        return array
    imports = _domain_constructor_imports(instance)
    if imports is None:
        return None
    if domain_import_disposition(imports) != "ok":
        return None  # ambiguous import names — abstain rather than emit a silently-wrong constructor
    deduped = tuple(dict.fromkeys(imports))  # order-preserving unique
    return SourceExpr(value=instance, expr=repr(instance), imports=deduped)


def _domain_variants(value: Any, cap: int = 4) -> list | None:
    """SourceExpr variants of a synthesized dataclass instance that differ in ONE value-bearing field
    each (via :func:`distinct_field_value`), plus the base — or ``None`` when ``value`` is not a
    renderable dataclass instance (#67 B2). This is the differential grid B0's topologies and B1's
    scalar guards do not build: the field a ``serialize_rule``-style mutation reads is varied so the
    mutation is distinguished. Capped, like ``_dataclass_field_variants`` (which varies only bool /
    Optional fields — this extends the same idea to str / int / float / list / tuple content).
    """
    base = _as_domain_source(value)
    if base is None:
        return None
    out = [base]
    for f in dataclasses.fields(value):
        if len(out) >= cap:
            break
        alt = distinct_field_value(getattr(value, f.name))
        if alt is None:
            continue
        try:
            varied = _as_domain_source(dataclasses.replace(value, **{f.name: alt}))
        # BLE001: a replace a field validator rejects just yields no variant
        except Exception:  # noqa: BLE001
            varied = None
        if varied is not None:
            out.append(varied)
    return out


def _domain_object_variant_inputs(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    namespace: dict,
    qualname: str,
    project_root: str,
) -> list[tuple]:
    """B2 (#67): full positional-arg tuples that place FIELD-VARIED dataclass instances in every
    domain-object slot and the ordinary grid elsewhere, so a candidate-equivalent behind a
    domain-object parameter — one whose VALUE-bearing field a mutation reads — is distinguished.

    The differential generalization of B0 (nested-int topologies) and B1 (scalar guards): synthesis
    already REACHES the object (``_synth_from_ann`` from an annotation, or ``_synth_value`` from a
    call-site-inferred type — the ``serialize_rule`` case is unannotated), so this VARIES one field
    per variant and lets the search find the differentiator. Each variant is a SourceExpr constructor,
    so a kill renders as ``Cls(field=...)`` — never an ``--input`` literal (a constructor is outside
    the allowlist), never a flag. Empty when no parameter resolves to a renderable dataclass — the
    honest limit (a non-introspectable or cross-field-invariant object stays a fixture hand-back).

    OUR fabrications, so the caller applies the same world-effects gate the fabricated pool obeys;
    positive-only, so a variant that distinguishes a survivor upgrades it to a proven KILL and one
    that does not leaves the residual exactly as it was.
    """
    args = [a for a in getattr(getattr(node, "args", None), "args", []) or [] if a.arg not in ("self", "cls")]
    if not args:
        return []
    grids = _input_grids(node, namespace)
    inferred = infer_param_types(qualname, project_root, [a.arg for a in args])
    replaced = False
    for i, a in enumerate(args):
        if i >= len(grids):
            continue
        if a.annotation is not None:
            value = _synth_from_ann(a.annotation, namespace)
        elif a.arg in inferred:
            cls = _resolve_class(inferred[a.arg], project_root)
            mod = sys.modules.get(cls.__module__) if cls is not None else None
            value = _synth_value(cls.__name__, vars(mod)) if (cls is not None and mod is not None) else None
        else:
            value = None
        variants = _domain_variants(value) if value is not None else None
        if variants is not None:
            grids[i] = variants
            replaced = True
    if not replaced:
        return []
    return bounded_product(grids)


def _captured_domain_variant_inputs(captured: Sequence[tuple], cap: int = 24) -> list[tuple]:
    """B3 (#67): field-varied `SourceExpr` variants of the REAL dataclass instances the covering tests
    already built — the closure for the CROSS-FIELD-INVARIANT object B2 cannot reach.

    B2 varies a from-SCRATCH synth, which for an object whose fields are COUPLED (a `Rel` whose `args`
    must all be declared) builds an instance the function rejects — it raises, so no witness. A
    *captured* instance is VALID by construction (the test built it and the original ran on it), so
    varying ONE field (`distinct_field_value`) keeps the invariant by LOCALITY while still
    differentiating; each variant is carried as a constructor `SourceExpr` so a kill renders. The base
    captured instance is included too, so a target the pool-poverty rescue skipped (an `else`-branch
    scalar made it look `expressible`) still gets its real valid input tried. Positive-only: a variant
    that DOES break the invariant makes the original raise and is dropped, never a false COMPLETE.

    Empty when nothing captured holds a dataclass instance — the honest limit (a non-introspectable /
    opaque object has no field to vary and no constructor `repr` to render, and stays a fixture).
    """
    out: list[tuple] = []
    seen: set[str] = set()
    for row in captured:
        for i, arg in enumerate(row):
            variants = _domain_variants(arg)
            if variants is None:
                continue
            for var in variants:
                new_row = tuple(var if j == i else row[j] for j in range(len(row)))
                try:
                    key = repr(new_row)
                # BLE001: an unrepr-able row counts as fresh and never crashes
                except Exception:  # noqa: BLE001
                    key = None
                if key is not None and key in seen:
                    continue
                if key is not None:
                    seen.add(key)
                out.append(new_row)
                if len(out) >= cap:
                    return out
    return out


def search_pool_admission(is_hermetic: bool, include_shaped: bool) -> str:
    """Whether a candidate test enters the SPECULATIVE widen pool — the converge/diagnose
    kill-measurement that speculatively traces unconfirmed reachers (shaped-defer, pure — pinned).

    A shape-hazardous test (non-hermetic per ``fast_mode_standing`` — it spawns a subprocess, starts
    a thread, signals, or needs a custom collector) forces the expensive isolation path: ONE such
    test in the scope drags the whole run out of ``in_process`` and pays a subprocess per mutant, so a
    50s live-game system test traced per widen step dominates cost. Those tests are almost never the
    minimal distinguishing witness for a unit-level mutant. So by DEFAULT they are DEFERRED from the
    speculative pool — never silently: the caller counts them and the report discloses the count with
    a ``--include-shaped`` opt-in that forces them back in. A hermetic test is always admitted; this
    touches ONLY the speculative widen/capture, never the scoped baseline (which already ran them if
    they reached). A named code, never a bool:

      "admit"        — hermetic; always searched
      "admit_shaped" — non-hermetic but the caller opted in (--include-shaped)
      "defer_shaped" — non-hermetic and not opted in — deferred, DISCLOSED, never silently dropped
    """
    if is_hermetic:
        return "admit"
    return "admit_shaped" if include_shaped else "defer_shaped"


WIDEN = "widen"
NOT_CONSULTED = "not_consulted"


def widen_admission(route_code: str) -> str:
    """Whether a routed UNKNOWN enters the speculative widen at all (pure — pinned).

    The widen exists to DISCOVER the tests applicable to ONE function — an efficiency device for the
    floor measurement (the sandwich unit: one function's operators, one function's tests) — never to
    prove a negative by tracing the suite. Its stop rule declares a gap only once the eligible list is
    exhausted, so WHAT is eligible decides the cost: with every collected test eligible, one unkillable
    survivor turned discovery into a whole-suite trace (measured 2026-09-05 on this repo: 1,584
    single-test widen steps for a one-line function whose live partition was 3 candidates and 1,812
    tests with no static path at all). A test with no static path to the target cannot be DISCOVERED
    by tracing it; it can only be found to not reach, at the price of running it. A named code:

      "widen"          — ``caller_reaches``: the item's own body names a production caller of the
                          target (the same-module backward slice) — it plausibly reaches the target
                          without naming it, and is the one stratum worth a trace
      "not_consulted"  — ``file_peer`` (a SIBLING test in the file names the target; this item does
                          not), ``unknown_dynamic``, ``unknown_no_path``, and any unrecognised code:
                          no evidence THIS item reaches the target. Counted and DISCLOSED on the
                          result (`test_routing["not_consulted"]` → `ConvergeResult.not_consulted`),
                          never traced.

    Founder ruling 2026-09-05: file_peer is dropped (a sibling's name is no evidence about this item)
    and there is no opt-in to trace the unconsulted set. Certificate-safe by direction: a missed
    dynamic reacher UNDER-counts the floor, so the worst case is one redundant synthesized test —
    never a false COMPLETE. Candidates (static / fixture / observed) are the seed and never pass
    through here; a proof-grade impossible left the pool before routing.
    """
    return WIDEN if route_code == "caller_reaches" else NOT_CONSULTED


def _callable_is_hermetic(c: Callable[..., Any]) -> bool:
    """Whether a test callable is in_process-safe (hermetic), RESILIENT to the live-session path.

    ``callable_shape_hazards`` reads the ``__wesker_shape__`` stamp ``_build_callables`` sets at
    non-live collection. But converge/diagnose run through a LIVE pytest session, and those callables
    carry NO stamp — so a stamped read defaults every hazard to hermetic and NOTHING would ever defer
    (measured: a subprocess-spawning widen reacher read hermetic in a live session). So when the stamp
    is absent, RE-DERIVE the source-detectable hazards (#19's ``scan_source_hazards``) from the
    callable's own source, which the live path DOES expose via ``__wrapped__``. Unreadable source →
    hermetic (conservative: never defer a test we cannot classify). The source scan recovers
    subprocess / thread / signal — the isolation-forcing hazards; ``custom_collector`` is only caught
    when the stamp is present, an accepted gap in the live path.
    """
    stamped = getattr(c, "__wesker_shape__", None)
    if isinstance(stamped, dict):
        return fast_mode_standing(**callable_shape_hazards(c)) == "hermetic"
    real = getattr(c, "__wrapped__", c)
    try:
        src = inspect.getsource(real)
    except (OSError, TypeError):
        return True
    return not scan_source_hazards(src)


def _admit_search_pool(
    candidates: list[Callable[..., Any]], include_shaped: bool
) -> tuple[list[Callable[..., Any]], int]:
    """Partition a speculative-search candidate list into ``(admitted, deferred_count)`` by shape
    admission (shaped-defer). A test is deferred iff it is non-hermetic (:func:`_callable_is_hermetic`,
    resilient to the live-session path) and the caller did not opt in. The count is RETURNED so the
    caller can disclose it; deferral is never a silent drop.
    """
    admitted: list[Callable[..., Any]] = []
    deferred = 0
    for c in candidates:
        if search_pool_admission(_callable_is_hermetic(c), include_shaped) == "defer_shaped":
            deferred += 1
        else:
            admitted.append(c)
    return admitted, deferred


def _consulted_pool(
    cands: list[Callable[..., Any]],
    unknowns: list[tuple[Callable[..., Any], str]],
    include_shaped: bool,
) -> tuple[list[Callable[..., Any]], list[Callable[..., Any]], int, int]:
    """The tests one function's run may EXECUTE once routing has partitioned them — ``(pool, widen,
    not_consulted, deferred_shaped)``. ONE derivation for `profile`'s pool and for the two-sign codomain
    fallback (#92), so a cold and a warm run observe the codomain over the same tests.

    THE POOL IS THE CONSULTED SET, not merely the traced one. Seeding traces only the candidates, but
    whatever is in the pool is RUN wherever the engine cannot scope a mutant — a mutant off the body's
    lines (a default, an annotation on the `def` line), or no line data at all — because `_tests_for`
    falls back to the WHOLE pool there. Leaving the not-consulted and shape-deferred tests in it made
    that fallback the whole-suite run the applicability ruling (2026-09-05) exists to forbid: measured
    2026-09-27, one annotation mutant of `Wesker/monitoring.py::step_budget_verdict` ran 694 tests, two
    of them traced, and one of the rest ran the engine inside the engine and orphaned its execution lock.

    The strata: the candidates (static / fixture / observed) always; of the unknowns, only those
    `widen_admission` admits — the caller-reaching stratum, the one with a positive static signal; the
    rest carry no evidence of reaching THIS function, are never traced, and are counted as
    ``not_consulted`` (discovery finds the tests applicable to one function; it does not prove a negative
    over the suite — the 1,584-step whole-suite widen of 2026-09-05 was exactly that inversion). The
    admitted unknowns are then shape-filtered (shaped-defer): a non-hermetic test forces the expensive
    isolation path and is almost never the minimal witness for a unit mutant, so it is deferred and
    counted unless ``include_shaped``. The proof-grade impossibles left before routing returned. For a
    leaf orphan (no candidate, no caller-reacher) this is the empty pool, and with nothing deferred it is
    the candidates — every routed test — so it agrees with all three `_activate_target_first` codes.
    """
    applicable = [c for c, code in unknowns if widen_admission(code) == WIDEN]
    widen, deferred = _admit_search_pool(applicable, include_shaped)
    return [*cands, *widen], widen, len(unknowns) - len(applicable), deferred


ROUTED = "routed"
UNROUTED = "unrouted"
# The same word as the cut reason it becomes (`validity.CUT_REASONS`) — one name for one fact.
ROUTING_FAILED = "routing_failed"


def routing_outcome(attempted: bool, raised: bool) -> str:
    """What routing established about the tests one run may EXECUTE for one function (#91, pure — pinned).

    Under the founder's 2026-09-05 ruling routing is the APPLICABILITY BOUND — the set of tests a run
    may consult for one function — not an optimisation. Its failure was nonetheless handled as one:
    `profile` caught any exception ("target-first is an optimisation; never fail the run") and
    `_applicable_harvest_pool` caught ImportError, and both then ran the WHOLE collection. "Routing was
    never attempted" and "routing raised" collapsed into one state — `profile`'s `_pool = None`, the
    collection stands — so a failure silently authorised every not-consulted test. Measured: an injected
    `_route_tests` failure ran a no-path test 4 times for one function, with an empty census and no cut
    reason, and the verdict came back gateable and cacheable. Three codes, because they are three facts:

      "routed"          routing ran: the pool is exactly the set it consulted (`profile`'s seed /
                        synthesize / full_baseline; the harvest's candidates and caller-reachers).
      "unrouted"        routing was not attempted — no live session holds a collection to route (a
                        standalone profile), the caller asked for no scoping, the engine predates
                        target-first, or nothing was collected. The tests handed in stand, scoped by the
                        engine's own per-function trace: the contract from before target-first, unchanged.
      "routing_failed"  routing was attempted and RAISED. The bound is unknown, so NO test is authorised:
                        the run measures the empty pool and is cut `routing_failed` (`validity`), with the
                        error carried for the remedy. Never the old silent widening to the collection.

    ``raised`` is read only once routing was ``attempted``: nothing can fail that did not run.
    """
    if not attempted:
        return UNROUTED
    return ROUTING_FAILED if raised else ROUTED


def _routing_error_text(exc: Exception) -> str:
    """A routing failure's evidence, for its remedy: the exception type and its message's first line —
    enough to report or act on, and never a multi-line traceback inside a one-line report row."""
    lines = str(exc).strip().splitlines()
    return f"{type(exc).__name__}: {lines[0]}" if lines else type(exc).__name__


def _test_side_reachers(
    root: str, full: str, target_name: str, scoped_files: list[str]
) -> tuple[list[str], list[dict]]:
    """``(global names, module facts)``: the names through which a test reaches the target without
    naming it, closed over the target's own module and the files that merely HOLD a reference (an alias,
    a re-export, a registry) — `reachability.project_reacher_names`. The test side (helpers) closes per
    test file in `_retag_unconsulted`: one function's tests, never a repo-scale call graph (#107, #77).
    Cached per file on (mtime, size), so a route over an unchanged tree parses each file once."""
    from .reachability import project_reacher_names

    support: set[str] = set()
    root_real = os.path.realpath(root)
    for origin in scoped_files:
        d = os.path.dirname(os.path.realpath(origin))
        while d.startswith(root_real + os.sep) and d not in support:
            support.add(d)
            d = os.path.dirname(d)
    return project_reacher_names(root, full, target_name, tuple(sorted(support)))


# Constructs by which a test names a function WITHOUT a name a static scan can follow.
_DYNAMIC_DISPATCH = frozenset({"getattr", "__import__", "import_module", "eval", "exec", "globals", "vars"})


def unconsulted_standing(
    body_idents: list[str],
    body_strings: list[str],
    file_idents: list[str],
    reachers: list[str],
    module_stem: str,
) -> str:
    """What a test with no static name-path to the target is, for the page (#107, #77, pure — pinned).

    Static routing is a cost optimisation over the truth ("which tests execute this function"), so a
    static miss is never "no test": it is one of three facts with three remedies.

      "named_by_string"  the test spells a name that reaches the target as a string literal
                         (``getattr(m, "f")``): the name IS static evidence. It is consulted.
      "dynamic"          the test dispatches by a name the scan cannot see (``getattr``, ``importlib``,
                         ``eval``…) AND its file mentions the target's module: it MAY execute the
                         function. Not consulted, and NAMED.
      "no_path"          no name, no dynamic dispatch toward this module: no static path. Counted.
    """
    if not set(body_strings).isdisjoint(reachers):
        return "named_by_string"
    if not set(body_idents).isdisjoint(_DYNAMIC_DISPATCH) and module_stem in set(file_idents):
        return "dynamic"
    return "no_path"


def _item_facts(call: Callable[..., Any]) -> tuple[list[str], list[str]]:
    """``(identifiers, string literals)`` of a collected test's own source; empty when unreadable."""
    real = getattr(call, "__wrapped__", call)
    try:
        tree = ast.parse(textwrap.dedent(inspect.getsource(real)))
    except (OSError, TypeError, SyntaxError, ValueError):
        return [], []
    idents = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {
        n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
    }
    strings = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    return sorted(idents), sorted(strings)


def _retag_unconsulted(
    unknowns: list[tuple[Callable[..., Any], str]],
    target_name: str,
    global_names: list[str],
    modules: list[dict],
    full: str,
) -> list[tuple[Callable[..., Any], str]]:
    """Re-tag the unknowns the router left as ``file_peer`` / ``unknown_no_path`` (#107, #77).

    A test whose body names a helper of its own file (or one it imports, or a conftest above it) that
    reaches the target is ``caller_reaches`` — consulted. Otherwise `unconsulted_standing` decides: a
    string-named reacher joins the consulted stratum, a dynamic dispatcher is ``unknown_dynamic`` (not
    consulted, and named by `profile`). A file whose identifiers share nothing with the reach names or
    the dynamic constructs is skipped without parsing its tests."""
    from Wesker.ci import callable_origin

    from .reachability import file_reacher_names

    stem = os.path.splitext(os.path.basename(full))[0]
    idents_of = {m["path"]: m["idents"] for m in modules}
    per_file: dict[str, list[str]] = {}
    out: list[tuple[Callable[..., Any], str]] = []
    for call, code in unknowns:
        if code in ("file_peer", "unknown_no_path"):
            origin = os.path.realpath(callable_origin(call) or "")
            if origin not in per_file:
                per_file[origin] = [
                    *global_names,
                    *file_reacher_names(origin, [target_name, *global_names], modules),
                ]
            names = per_file[origin]
            file_idents = idents_of.get(origin, frozenset())
            if not file_idents.isdisjoint(names) or not file_idents.isdisjoint(_DYNAMIC_DISPATCH):
                idents, strings = _item_facts(call)
                if not set(idents).isdisjoint(names):
                    code = "caller_reaches"
                else:
                    standing = unconsulted_standing(
                        idents, strings, sorted(file_idents), [target_name, *names], stem
                    )
                    if standing == "named_by_string":
                        code = "caller_reaches"
                    elif standing == "dynamic":
                        code = "unknown_dynamic"
        out.append((call, code))
    return out


def _dynamic_unconsulted(unknowns: list[tuple[Callable[..., Any], str]]) -> tuple[str, ...]:
    """The test ids of the unknowns tagged ``unknown_dynamic``: not consulted, and named (#107, #77)."""
    from Wesker.ci import callable_test_id

    return tuple(sorted(callable_test_id(c) for c, code in unknowns if code == "unknown_dynamic"))


def _route_tests(
    root: str,
    full: str,
    tree: ast.Module,
    target_name: str,
    tests: list[Callable[..., Any]],
    exec_lines: set[int],
    budgets: tuple[float | None, float | None],
    regime: str,
) -> tuple[
    list[Callable[..., Any]], list[tuple[Callable[..., Any], str]], list[Callable[..., Any]], dict, set
]:
    """Partition the collected tests for ONE target — ``(candidates, tagged unknowns, impossible,
    observed reach, caller names)`` — exactly as target-first routes them: static item / fixture /
    caller evidence plus observed reach from the persistent trace cache (#15). ONE owner for both the
    speculative widen (`profile`) and the capture harvest (`classify_survivors`), so the two cannot
    disagree about which tests are applicable to the function. Raises ImportError on a Wesker without
    routing; each caller names any raise as `routing_failed` (#91, `routing_outcome`) and runs nothing."""
    from Wesker.ci import callable_origin, partition_live_callables
    from Wesker.trace_cache import observed_function_reach

    scoped_files = list({o for t in tests if (o := callable_origin(t))})
    observed = observed_function_reach(root, {full}, budgets, regime, tests, full, exec_lines)
    reachers, modules = _test_side_reachers(root, full, target_name, scoped_files)
    caller_names = _module_callers_of(tree, target_name) | set(reachers)
    cands, unknowns, impossible = partition_live_callables(
        tests, scoped_files, target_name, [target_name], observed, caller_names
    )
    unknowns = _retag_unconsulted(unknowns, target_name, reachers, modules, full)
    return cands, unknowns, impossible, observed, caller_names


def _applicable_harvest_pool(
    tests: list[Callable[..., Any]],
    root: str,
    full: str,
    tree: ast.Module,
    target_name: str,
    exec_lines: set[int],
    trace_budget_s: float | None = _WESKER_DEFAULT_TRACE_BUDGET_S,
    trace_session_budget_s: float | None = _WESKER_DEFAULT_TRACE_SESSION_BUDGET_S,
) -> tuple[list[Callable[..., Any]], int, str]:
    """The tests the capture HARVEST may run — ``(pool, not_consulted, routing_error)`` — under the SAME
    applicability bound the widen obeys (`widen_admission`): the routed candidates (static / fixture /
    observed) plus the caller-reaching unknowns, in that order. Only a test that reaches the function
    can capture its inputs, so the no-path strata are zero-yield by construction; running them was the
    whole-suite trace the discovery device exists to avoid (the 51-minute witness pass, 2026-09-05).

    A routing failure is a NAMED outcome (#91, `routing_outcome` → ``routing_failed``): the pool is
    EMPTY and ``routing_error`` carries the evidence for the caller to report. It used to return the
    whole pool on ImportError — the very widening routing exists to forbid, and silent. Any raise, not
    only ImportError: the floor Wesker has routing, so an ImportError here is a broken install, and a
    failure of any other type propagated out of classification as a crash. ``routing_error`` is ``""``
    when routing ran."""
    budgets, regime = _routing_keys(trace_budget_s, trace_session_budget_s)
    try:
        cands, unknowns, _impossible, _observed, _callers = _route_tests(
            root, full, tree, target_name, tests, exec_lines, budgets, regime
        )
    # BLE001: routing is the applicability bound (#91) — its failure is caught to be NAMED, never widened
    except Exception as exc:  # noqa: BLE001
        return [], 0, _routing_error_text(exc)
    pool = list(cands) + [c for c, code in unknowns if widen_admission(code) == WIDEN]
    return pool, len(tests) - len(pool), ""


def _routing_keys(
    trace_budget_s: float | None = _WESKER_DEFAULT_TRACE_BUDGET_S,
    trace_session_budget_s: float | None = _WESKER_DEFAULT_TRACE_SESSION_BUDGET_S,
) -> tuple[tuple[float | None, float | None], str]:
    """The ``(budgets, regime)`` routing's observed reach is keyed on: the live session's own, read
    non-forcingly (the same accessors `profile` keys its verdict on) — outside a session, the given
    defaults and an unknown regime."""
    try:
        from Wesker.engine import session_budgets as _session_budgets
        from Wesker.engine import session_regime_digest as _session_regime

        measured_under = _session_budgets()
        regime = _session_regime()
    except ImportError:  # older Wesker without the accessors — outside a session, the defaults
        measured_under, regime = None, ""
    budgets = measured_under if measured_under is not None else (trace_budget_s, trace_session_budget_s)
    return budgets, regime


def _consulted_codomain(
    original: Callable[..., Any] | None,
    root: str,
    full: str,
    tree: ast.Module,
    target_name: str,
    exec_lines: set[int],
    extra_test_dirs: tuple[str, ...],
    include_shaped: bool,
    *,
    deadline: float | None = None,
) -> tuple[frozenset[str], str]:
    """The codomain observation when none travels with the result (#92, `codomain_source` →
    ``harvest_consulted``) — ``(observed, routing_error)`` — over exactly the tests `profile` would have
    consulted for this function, by `profile`'s own derivation: the same discovery
    (`_discover_profile_tests`) and, where `profile` routes — a live session — the same routing
    (`_route_tests`) and pool (`_consulted_pool`). Where `profile` does not route, neither does this:
    the discovered tests stand for both. A routing failure observes nothing and is named (#91).

    It replaced a capture over `discover_test_callables(...)` with no bound at all — in a live session
    the WHOLE collection, run on every warm two-sign classification.
    """
    from Wesker.engine import _SESSION_BASELINE

    from .capture import capture_return_types

    tests = _discover_profile_tests(root, os.path.relpath(full, root), tree, extra_test_dirs)
    # `profile`'s own condition, with its default `scope_tests=True` (the one classification uses).
    attempted = _WESKER_TARGET_FIRST and bool(tests) and _SESSION_BASELINE.get() is not None
    raised = False
    error = ""
    consulted: list[Callable[..., Any]] = []
    if attempted:
        budgets, regime = _routing_keys()
        try:
            cands, unknowns, _impossible, _observed, _callers = _route_tests(
                root, full, tree, target_name, tests, exec_lines, budgets, regime
            )
            consulted = _consulted_pool(cands, unknowns, include_shaped)[0]
        # BLE001: routing is the applicability bound (#91) — its failure is caught to be NAMED, never widened
        except Exception as exc:  # noqa: BLE001
            raised, error = True, _routing_error_text(exc)
    outcome = routing_outcome(attempted, raised)
    if outcome == ROUTING_FAILED:
        return frozenset(), error
    capture_kwargs: _CaptureOptions = {"deadline": deadline} if deadline is not None else {}
    if outcome == ROUTED:
        return capture_return_types(original, consulted, **capture_kwargs), ""
    # UNROUTED: `profile` routed nothing either, so the discovered tests stood for its capture — and here.
    return capture_return_types(original, tests, **capture_kwargs), ""


CODOMAIN_NOT_NEEDED = "not_needed"
CODOMAIN_CARRIED = "carried"
CODOMAIN_HARVEST = "harvest_consulted"


def codomain_source(two_sign: bool, carried: bool) -> str:
    """Where classification's observed codomain comes from (#92, pure — pinned).

    Under the two-sign contract the profile OBSERVES the codomain — the return types its covering tests
    see (μ⁻ Fork 2) — and generates the type-conditional OUTPUT mutants from it. Classification
    regenerates the same content-addressed mutants to witness-search them, so it needs the SAME
    observation. It was a Detective stash the verdict cache dropped (the cache stores `asdict`, fields
    only), so every warm two-sign run re-captured it over `discover_test_callables(...)` — in a live
    session the WHOLE collection: not-consulted tests executed (the 2026-09-05 ruling), and a second
    derivation of a value the cold run had already computed over the consulted pool (invariant 8).
    Measured: a warm classification ran a no-path test the cold one never touched. Named codes:

      "not_needed"         one-sign: the universe has no μ⁻ operator, so nothing is observed
      "carried"            the profile's own observation travels with the result — fresh, or restored by
                           the verdict cache with the verdict it was computed under. Used as is, EMPTY
                           included: an empty codomain is an observation (nothing reached the function, or
                           it only returned None), not an absence, and is never re-harvested
      "harvest_consulted"  two-sign, and nothing travels with the result — a row cached before the
                           codomain was carried, or a foreign result. Observed again over the tests
                           `profile` itself would consult (`_consulted_codomain`), never the collection

    ``carried`` is whether the result HAS the observation — never whether it is non-empty: reading an
    absent one as empty would drop the type-conditional survivors' ids and send them to `unclassified`.
    """
    if not two_sign:
        return CODOMAIN_NOT_NEEDED
    return CODOMAIN_CARRIED if carried else CODOMAIN_HARVEST


# The `killed_by` values on a value-survivor record that make it `MutantVerdict.suite_detected`: a
# crash-survivor record is a reshaped KILL record and carries `killed_by`, a true survivor carries none,
# and a timeout or divergence does not show crash detection (#80). One spelling, read by
# `classify_survivors` and by audit's classification fallback, so the page's crash count is the same fact
# whether or not the classification ran (#101).
SUITE_DETECTION_KILLS: tuple[str, ...] = ("crash", "exception")


@restores_process_state(declared_roots)
def classify_survivors(
    file: str,
    function: str,
    project_root: str = ".",
    *,
    max_int: int = 3,
    call_site_inputs: list[tuple] | None = None,
    extra_test_dirs: tuple[str, ...] = (),
    deadline_s: float | None = None,
    receiver_factory: ReceiverFactory | None = None,
    profile_result: ProfilingResult | None = None,
    include_shaped: bool = True,
    two_sign: bool = False,
    authored: dict[str, dict[str, tuple[str, ...]]] | None = None,
) -> SurvivorReport:
    """Classify each surviving mutant as killable (with a distinguishing witness),
    equivalent-candidate, or unclassified — by running the original against the
    mutant over candidate integer inputs.

    ``call_site_inputs`` are user-SUPPLIED positional-argument tuples — the Zone-2
    residual filled in through the CLI when deterministic synthesis provably could not
    exercise a degree of freedom. They are tried FIRST, so a human-provided sample can
    kill a mutant that would otherwise read as candidate-equivalent. The human supplies
    only the input; the witness search and test generation stay deterministic.

    Every survivor is accounted for: a mutant that can't be built lands in
    ``unclassified``; when the integer inputs don't *exercise* the function (it
    takes strings, or it's a method needing ``self``) the whole run is unclassified
    with a ``note``, because a verdict there would be a false "equivalent".

    ``authored`` is the contract's declared fences and equivalences, keyed by qualname:
    ``{qualname: {"authored_fences": (operator, ...), "equivalences": (operator, ...)}}``. It is
    consulted before the flag store, by operator: a survivor whose operator is a declared fence is
    reported as an authored fence, one whose operator is a declared equivalence as manually
    equivalent. A killable survivor keeps its witness and is unaffected.
    """
    root = os.path.abspath(project_root)
    full = file if os.path.isabs(file) else os.path.join(root, file)
    # Before ANY import can touch the target — test discovery and the traced
    # baseline both import it transitively — retire a possibly-stale bytecode
    # cache, or every number below describes a file no longer on disk.
    _purge_stale_bytecode(full)
    # The classification phase (issue #31, phase 4) draws from the caller's aggregate wall.
    # #42 bounds each individual witness ``_outcome`` at 5s so no single mutant hangs; the
    # DEADLINE bounds the SEARCH ACROSS survivors, so a countdown with many non-terminating
    # mutants (each paying its 5s classifier timeout) cannot sum past the command budget.
    # When the wall runs out mid-search the survivors not yet reached become ``unclassified``
    # (honest uncertainty), never a false candidate-equivalent. ``deadline_s`` None = unbounded.
    # None = unbounded; any number (INCLUDING 0.0) = that many ms remain. This is a computed
    # REMAINING budget from the caller, so 0.0 means EXHAUSTED — search nothing — NOT the CLI's
    # "--deadline 0 = unbounded" opt-out, which the command layer already mapped to None before
    # it ever reaches here. Conflating the two let an exhausted wall run the classifier unbounded.
    _cls_deadline_ms = None if deadline_s is None else max(0.0, deadline_s * 1000.0)
    _cls_t0 = time.monotonic()
    # Absolute monotonic cutoff handed to the per-mutant witness search, so it stops mid-pool
    # (a non-terminating mutant costs 5s PER input) rather than only between survivors.
    _cls_abs_deadline = None if _cls_deadline_ms is None else _cls_t0 + _cls_deadline_ms / 1000.0

    def _cls_budget_ms() -> float | None:
        return remaining_budget_ms(_cls_deadline_ms, (time.monotonic() - _cls_t0) * 1000.0)

    def _cls_exhausted() -> bool:
        # The pattern the other three sites drifted from; now all four read one owner.
        return budget_is_exhausted(_cls_budget_ms())

    with open(full, encoding="utf-8") as fh:
        tree = ast.parse(fh.read(), filename=full)
    qualname, node = _resolve(tree, function)
    if node is None:
        raise LookupError(f"function {function!r} not found in {file}")
    # Whether a call can carry any input at all (D#140): with no parameter whatever, the one call is every
    # input there is, and no page may ask for an --input. A method's receiver COUNTS: a receiver factory
    # and the receiver-state search both vary it, and `Basket.total(self)` read "its one call is every
    # input there is" over survivors a different receiver reaches (measured 2026-10-25).
    _arguments = node.args
    _takes_arguments = bool(
        _arguments.posonlyargs
        or _arguments.args
        or _arguments.vararg
        or _arguments.kwonlyargs
        or _arguments.kwarg
    )

    _constant_return = returns_one_constant(node)

    # Human equivalence flags (the oracle execution cannot be) — keyed by the
    # mutation diff, which embeds the code, so a flag applies only to the exact
    # version it was made on. A flagged survivor is treated as equivalent UNLESS a
    # real distinguishing witness is found (proof outranks the flag).
    from .equivalents import (
        authored_verdict,
        contract_disposition,
        contradicting_fact,
        flag_verdict,
        load_flags,
    )

    flags = load_flags(root)
    func_key = f"{os.path.relpath(full, root)}::{qualname}"
    # The contract's authored declaration for THIS function (5.1-U2a), looked up by qualname as the file
    # is keyed. No entry declares nothing: both tuples are empty, and `authored_verdict` answers "" for
    # every survivor.
    _authored_entry = (authored or {}).get(qualname, {})
    _authored_fences = tuple(_authored_entry.get("authored_fences", ()))
    _authored_equivs = tuple(_authored_entry.get("equivalences", ()))

    def _fv(rec: dict) -> str:
        # The authored declaration is the source, keyed by the survivor's OPERATOR, and it is consulted
        # first: it is NOT gated by the flag store being empty. Then the recorded flag verdict ("" /
        # "equivalent" / "fence"), keyed by the exact mutation diff. A `fence` is an authored MUST-NOT
        # (Def. 12.1 `invalid`), NEVER collapsed into "equivalent" (Q8).
        _authored = authored_verdict(rec.get("operator") or "", _authored_fences, _authored_equivs)
        if _authored:
            return _authored
        return flag_verdict(flags, func_key, rec.get("diff_summary", "")) if flags else ""

    def _sign_of(rec: dict) -> dict[str, str]:
        """The μ⁻ sign one survivor record carries, as one entry of an unclassified carrier (Slice 1,
        the unclassified sign carrier). Read off the record; "" where the record carried none
        (unknown, never guessed)."""
        return {
            "mutant_id": rec.get("mutant_id") or "",
            "polarity": rec.get("polarity") or "",
            "operator": rec.get("operator") or "",
            "mode": rec.get("mode") or "",
        }

    def _split(
        recs: list[dict],
    ) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...], tuple[dict, ...]]:
        """(still unclassified, flagged-equivalent diffs, flagged-fence diffs, the signs of the still
        unclassified) — the NO-VERDICT partition (execution could not run at all), routed by the flag
        alone. contract_disposition with buildable=killable=blocked=False decides, so a fence is never
        suppressed as equivalent. The signs are one per still-unclassified record, in its order, so they
        stay parallel to the first tuple."""
        _u: list[str] = []
        _e: list[str] = []
        _f: list[str] = []
        _us: list[dict] = []
        for r in recs:
            disp = contract_disposition(False, False, False, _fv(r))
            if disp == "equivalent":
                _e.append(r.get("diff_summary", ""))
            elif disp == "fence":
                _f.append(r.get("diff_summary", ""))
            else:  # "unclassified" — no flag speaks for it
                _u.append(r.get("mutant", r.get("mutant_id", "?")))
                _us.append(_sign_of(r))
        return tuple(_u), tuple(_e), tuple(_f), tuple(_us)

    # Count survivors against the SAME test set the caller's headline profile used (#65). audit_suite
    # computes ONE profile for its `total`/`value_killed` counts and passes it here as
    # `profile_result`; classifying its survivors from THAT object binds the counts and the survivor
    # buckets to one measurement. Re-profiling with "the same args" — the old approach — could still
    # discover a different test set under a cold-collection race, so the two measurements disagreed by
    # a mutant and the audit partition assertion crashed the tool with a raw traceback. Reuse only
    # when the passed result is for THIS target and no out-of-tree dirs are in play (a pre-computed
    # result cannot reflect an extra_test_dirs the caller adds here); otherwise re-profile as before.
    if (
        profile_result is not None
        and profile_result.function_key == func_key
        and tuple(getattr(profile_result, "profile_extra_test_dirs", ())) == tuple(extra_test_dirs)
    ):
        result = profile_result
    else:
        result = profile(
            file,
            function,
            project_root,
            budget_ms=_cls_budget_ms(),
            isolated=True,
            extra_test_dirs=extra_test_dirs,
            include_shaped=include_shaped,
            two_sign=two_sign,
        )
    # Value-survivors: true survivors PLUS crash/timeout kills — the mutants whose RETURN
    # VALUE no test pins. Classifying THESE is how a crash-killed mutant gets a real
    # value-distinguishing witness (or is judged equivalent), instead of being silently
    # treated as specified because the code merely raised under some test.
    survivors = result.value_survivor_records
    _kill_matrix = result_killers(result)
    validity = normalize_validity(result)
    # A RUN-level refusal blocks every witness; a reason that names only some mutants (a wall bound,
    # a step budget) does not — the other survivors are classified beside it (#80/#126), and the
    # report stays `measurement_valid=False` so nothing downstream certifies on it.
    from .validity import classification_standing

    _standing = classification_standing(list(validity.cut_reasons))
    if _standing == "blocked":
        from .validity import cut_reason_sentence

        return SurvivorReport(
            (),
            tuple(r.get("mutant_id", "?") for r in survivors),
            note="; ".join(cut_reason_sentence(reason) for reason in validity.cut_reasons),
            unclassified_signs=tuple(_sign_of(r) for r in survivors),
            measurement_valid=False,
        )
    # Every report below carries the standing: under per-mutant reasons a valid-looking report would
    # let a consumer (verify-rewrite) certify over mutants that reached no verdict.
    _certifiable = _standing == "classify"
    if not survivors:
        return SurvivorReport((), (), None, measurement_valid=_certifiable)

    original = _load_original(full, qualname or function)
    if original is None:
        unclassified_descs, manual_eq, fence_eq, unclassified_signs = _split(survivors)
        # NAME why the load failed (a missing dep, a broken sibling) so the next action can route to
        # "run under the venv that has it", not the `regime --migrate` a bare "could not be loaded"
        # invites — migrate cannot fix an import. `reason is None` means the module DID import and
        # only the ATTRIBUTE was absent (a renamed/stale symbol): not a load-failure, so `load_failed`
        # stays False and it does not route to the dependency remedy.
        reason = _load_failure_reason(full) if unclassified_descs else None
        if not unclassified_descs:
            note = None
        elif reason:
            note = f"the live original could not be loaded: {reason}"
        else:
            note = "the live original could not be loaded"
        return SurvivorReport(
            (),
            unclassified_descs,
            note=note,
            manual_equivalent=manual_eq,
            authored_fence=fence_eq,
            load_failed=reason is not None,
            unclassified_signs=unclassified_signs,
            measurement_valid=_certifiable,
        )

    # METHOD BINDING (issue #25): `_load_original` returns the UNBOUND method, so the witness search
    # would call it with `self`/`cls` fed a grid value — `_search_witness` correctly SKIPS that via
    # `_binds` (leaving a `0/N killed` residual). `original_call` prepends a FRESH receiver per call
    # so the search actually exercises the method; `original` (unbound) is kept for `_compile_mutant`,
    # which seeds each mutant from `original.__globals__`. A property or a constructor that needs
    # arguments is a NAMED refusal here, not a silent all-survive.
    exb = resolve_execution(node, qualname or function, original, factory=receiver_factory)
    if exb.refusal is not None:
        unclassified_descs, manual_eq, fence_eq, unclassified_signs = _split(survivors)
        note = exb.refusal if unclassified_descs else None
        return SurvivorReport(
            (),
            unclassified_descs,
            note=note,
            manual_equivalent=manual_eq,
            authored_fence=fence_eq,
            unclassified_signs=unclassified_signs,
            measurement_valid=_certifiable,
        )
    original_call = wrap_callable(exb.underlying, exb.make_receiver)

    # Typed + dataclass-synthesized inputs from annotations, so a str/typed/object
    # function is exercised with type-appropriate values (not integers) — otherwise
    # its killable mutants read as false "equivalent".
    # Real call-site inputs FIRST — the honest record of how the function is actually
    # called, which exercises list/dict/unannotated arguments the per-parameter grids
    # cannot synthesize — then the synthesized grids. Discovery proposes; the soundness
    # gate below disposes (a spurious match just raises and is dropped).
    ns = getattr(original, "__globals__", {}) or {}
    discovered = discover_call_site_inputs(qualname or function, project_root)
    # Inputs whose TYPE is recovered from call sites even though the signature is
    # unannotated (formatters/domain-object fns) — synthesized in the type's defining
    # module so nested dataclass fields build. Placed after the real call-sites, before
    # the integer grids, so a genuine sample still wins.
    inferred_tuples, inferred_types = _synth_inferred_inputs(node, qualname or function, project_root, ns)
    # User-SUPPLIED inputs FIRST — the Zone-2 residual filled through the CLI. A
    # human-provided sample is ground truth for a DOF deterministic synthesis could not
    # exercise, so it wins over discovery, inferred-type synth, and the integer grids.
    # D#110: the samples remembered for this function are part of the pool EVERY verb classifies over,
    # not converge's alone. Converge unions them before it calls here; audit, flag and rewrite did not,
    # so one mutant a recalled `--input` crashes read crash-only on converge's page and unproven-
    # equivalent on audit's. Remembered first, then what the caller passed, de-duplicated by repr.
    from . import samples as _samples

    _seen_inputs: set[str] = set()
    supplied = []
    for _args in [*_samples.load(root, func_key), *(call_site_inputs or [])]:
        if repr(tuple(_args)) not in _seen_inputs:
            _seen_inputs.add(repr(tuple(_args)))
            supplied.append(tuple(_args))
    # NEVER FABRICATE AN INPUT FOR A FUNCTION THAT ESCAPES THE PROCESS. The search below CALLS
    # the target — original and mutant — on every candidate, so for a function that writes files
    # a fabricated value is not a guess, it is damage. Measured, on this repo: the str grid is
    # `["", "a", "abc"]`, and `_declare_pythonpath("")` resolved `pyproject.toml` against the CWD
    # and rewrote Detective's own config, during classification AND in the test then emitted.
    #
    # The line is EVIDENCE vs INVENTION, not safe vs unsafe. `supplied` is a value a human typed;
    # `discovered`/`captured` are calls the repo already makes, so their effects already happen
    # when the suite runs. The grids and the inferred-type synthesis are ours, and ours are the
    # only ones that can surprise someone. Dropping them costs the search on effectful code — the
    # residual says so and asks for `--input`, which is the same "you supply what only you know"
    # contract as everywhere else, and it keeps the dangerous value one a human chose.
    effects = world_effects(node)
    # Neighbors of the supplied inputs rank just behind the evidence (supplied + discovered)
    # and ahead of the grids: they are the region a human just said matters, stepped one past
    # its edges. They are still OUR fabrications, so they obey the world-effects gate.
    fabricated = (
        []
        if effects
        else _neighbor_inputs(supplied) + inferred_tuples + bounded_product(_input_grids(node, ns))
    )
    inputs = supplied + discovered + fabricated

    # When deterministic synthesis provably can't exercise the function — every
    # candidate raises, i.e. a domain-object parameter no grid can fabricate — reuse
    # a REAL input the covering tests already pass: capture the actual arguments at
    # every entry to the target while the discovered tests run, and retry. This
    # closes structured-input functions to a verdict WITHOUT ever fabricating an
    # input (the abstention below stays the honest fallback when even the tests do
    # not exercise the DOF). Captured real inputs rank just behind a human-supplied
    # residual and ahead of the synthesized grids.
    # THE CAPTURE HARVEST — one definition for its three users below (the exercise fallback, the
    # pool-poverty rescue, B3). Bounded by APPLICABILITY first (`_applicable_harvest_pool`: the routed
    # candidates plus the caller-reaching unknowns — the same bound the widen obeys, founder ruling
    # 2026-09-05; only a test that reaches the function can capture its inputs), by SHAPE second
    # (shaped-defer, disclosed, `--include-shaped`), and by the aggregate wall as the BACKSTOP between
    # tests (`capture.harvest_disposition`). It used to run every discovered test with no check
    # anywhere — the 51-minute silent witness pass of 2026-09-05, its wall long gone.
    _harvest_not_consulted = 0
    _harvest_unarmed: tuple[str, ...] = ()
    # A classification harvest's routing failure (#91) — the input harvest's, or the codomain fallback's
    # (#92): its evidence, "" while routing ran. A failed harvest runs no test, so its emptiness says
    # nothing about what the covering tests pass — carried on the report so the caller cuts the
    # measurement (`normalize_validity(routing_failed=...)`) rather than let a starved search stand as a
    # claim about the code.
    _harvest_routing_error = ""
    _harvest_contained = True

    def _harvest() -> list[tuple]:
        nonlocal _deferred_shaped_capture, _harvest_not_consulted, _harvest_routing_error, _harvest_contained
        nonlocal _harvest_unarmed
        func_names = [qn for qn, _ in walk_functions(tree)]
        discovered = discover_test_callables(
            root, os.path.relpath(full, root), func_names, extra_dirs=list(extra_test_dirs) or None
        )
        pool, skipped, routing_error = _applicable_harvest_pool(
            discovered, root, full, tree, (qualname or function).split(".")[-1], set(_executable_lines(node))
        )
        _harvest_routing_error = _harvest_routing_error or routing_error
        _harvest_not_consulted = max(_harvest_not_consulted, skipped)
        pool, _hd = _admit_search_pool(pool, include_shaped)
        _deferred_shaped_capture = max(_deferred_shaped_capture, _hd)
        res = capture_call_inputs(original, pool, deadline=_cls_abs_deadline)
        if hasattr(res, "contained") and not res.contained:
            _harvest_contained = False
        # The tests the loop budget could not bound ran unarmed under the wall (Detective#80): a fact for
        # the report, not a cut.
        _harvest_unarmed = tuple(dict.fromkeys((*_harvest_unarmed, *getattr(res, "unarmed", ()))))
        return list(res)

    def _first_exercising(candidates: list[tuple]) -> tuple | None:
        """The first input the ORIGINAL does not raise on — i.e. the one that actually
        reaches the function's body. Returned rather than discarded, because WHICH input
        works decides the next action: one a user can type is an `--input`, one only their
        tests can build is a request for a test."""
        for args in candidates:
            if not _outcome(original_call, args).startswith("<raised"):
                return args
        return None

    _deferred_shaped_capture = 0
    exercising = _first_exercising(inputs)
    if exercising is None:
        # A captured REAL input from a test that reaches the function — never a fabrication, and never
        # the whole suite: applicability-bounded and shaped-deferred (see `_harvest`).
        captured = _harvest()
        inputs = supplied + captured + inputs
        exercising = _first_exercising(inputs)
    # Whether the working input has a literal form. Computed HERE, where the input that
    # actually ran is in hand; a renderer downstream can only guess at it from the signature,
    # which is unannotated in exactly the cases this decides.
    expressible = None if exercising is None else all(is_expressible(a) for a in exercising)
    # Soundness gate: if the original STILL raises on every candidate input, the
    # inputs don't fit this function — any "equivalent" verdict would be spurious.
    if exercising is None:
        # Execution can't run here — but a manual flag stands regardless.
        unclassified_descs, manual_eq, fence_eq, unclassified_signs = _split(survivors)
        note = (
            _unreachable_inputs_note(node, qualname or function, inferred_types, effects)
            if unclassified_descs
            else None
        )
        return SurvivorReport(
            (),
            unclassified_descs,
            note=note,
            manual_equivalent=manual_eq,
            authored_fence=fence_eq,
            inputs_expressible=None,  # nothing exercised it; `note` carries the reason
            deferred_shaped=_deferred_shaped_capture,
            not_consulted=_harvest_not_consulted,
            routing_error=_harvest_routing_error,
            unclassified_signs=unclassified_signs,
            measurement_valid=_harvest_contained and _certifiable,
        )

    pure = _is_pure(node, is_method="." in (qualname or ""))
    # by_id maps a survivor's content-addressed id to its mutant object, so it MUST regenerate under
    # the same policy the profile used — else an OUTPUT (μ⁻) survivor's id is absent, it reads as
    # "un-buildable", and falls to `unclassified` instead of being witness-searched (the Fork-2 →abs
    # gap this closes). Under the two-sign contract, regenerate WITH two_sign and the profile's observed
    # codomain, so the OUTPUT mutant ids match: the observation the profile made, carried with the
    # verdict through the cache (#92), or — for a row cached before that, or a foreign result — observed
    # again over the tests the profile would consult, never the collection (`codomain_source`). The
    # one-sign default stays byte-identical and passes no newer kwarg, so it still resolves against a
    # pre-two-sign Wesker.
    _carried = getattr(result, "observed_return_types", None)
    _codomain = codomain_source(two_sign, _carried is not None)
    if _codomain == CODOMAIN_NOT_NEEDED:
        by_id = {
            m.mutant_id: m
            for m in generate_mutants(node, filter_categories(node, pure))  # type: ignore[arg-type]
        }
    else:
        if _codomain == CODOMAIN_CARRIED:
            _observed = _carried
        else:
            _observed, _codomain_routing_error = _consulted_codomain(
                original,
                root,
                full,
                tree,
                (qualname or function).split(".")[-1],
                set(_executable_lines(node)),
                extra_test_dirs,
                include_shaped,
                deadline=_cls_abs_deadline,
            )
            # A codomain harvest that could not route observed nothing (#91): the same named failure as
            # the input harvest's, carried on the report so the caller cuts the run.
            _harvest_routing_error = _harvest_routing_error or _codomain_routing_error
        by_id = {
            m.mutant_id: m
            for m in generate_mutants(
                node,
                filter_categories(node, pure, two_sign=True),  # type: ignore[arg-type]
                observed_return_types=_observed,
            )
        }

    # Survivors whose search the function's own file writes (#105) or process effects (D#141) refused,
    # by the id `unclassified` carries, each with `(mutant_id, mutant, change, killed_by, cause)` from its
    # record: what a person needs to pin it, whether the suite already detects it (``mutant`` is the
    # kill matrix's key), and what was refused ("write", or the refused events). Gathered across every
    # pool and narrowed to the FINAL unclassified list below, so a retry that classifies one drops it.
    _write_refused_ids: dict[str, tuple[str, str, str, str, str]] = {}
    # Why each unclassified survivor's search could not run, by the same id (Detective#80):
    # `(mutant_id, cause)`, a `BLOCKED_CAUSES` code.
    _blocked_cause_ids: dict[str, tuple[str, str]] = {}
    # The μ⁻ sign of each unclassified survivor, by the same id, read off its record (Slice 1, the
    # unclassified sign carrier). Gathered beside `_blocked_cause_ids` in every pool and narrowed to the
    # FINAL unclassified list at the build, so it stays one entry per unclassified survivor, in its order,
    # however many pools a retry ran. A plain list would keep the entries of pools a retry discarded.
    _unclassified_signs: dict[str, dict[str, str]] = {}

    def _classify_pool(
        pool: list[tuple],
        records: list[dict] | None = None,
    ) -> tuple[list[MutantVerdict], list[str], list[str], list[str]]:
        # `records` narrows the classification to a subset of the survivors — the boundary-probe
        # pass (#71) re-searches only the RESIDUAL, never a mutant already proven killable or one the
        # search could not classify (a non-terminating mutant would pay its timeout on every probe).
        _verdicts: list[MutantVerdict] = []
        _unclassified: list[str] = []
        _manual: list[str] = []
        _fence: list[str] = []

        def _route(disp: str, rec: dict, verdict: MutantVerdict | None) -> None:
            # contract_disposition's named code → the terminal bucket. `killable`/`candidate`/`diverged`
            # arise on the buildable path, where `verdict` is never None (the guard is type-honesty).
            if disp in ("killable", "candidate", "diverged") and verdict is not None:
                _verdicts.append(verdict)
            elif disp == "equivalent":
                _manual.append(rec.get("diff_summary", ""))
            elif disp == "contradicted" and verdict is not None:
                # D#110: flagged equivalent, yet an execution on record tells it from the original. The
                # flag is not deleted; the mutant keeps the state its observation gives it (crash-only),
                # carrying the fact that contradicts the flag for the page to name.
                _verdicts.append(verdict)
            elif disp == "fence":
                _fence.append(rec.get("diff_summary", ""))
            else:  # "unclassified" — no verdict to trust and no flag speaks for it
                _unclassified.append(rec.get("mutant", rec.get("mutant_id", "?")))
                _unclassified_signs[_unclassified[-1]] = _sign_of(rec)
                if verdict is not None and verdict.blocked_cause:
                    _blocked_cause_ids[_unclassified[-1]] = (
                        str(rec.get("mutant_id", "") or ""),
                        verdict.blocked_cause,
                    )
                if verdict is not None and (verdict.write_refused or verdict.refused_effects):
                    _write_refused_ids[_unclassified[-1]] = (
                        str(rec.get("mutant_id", "") or ""),
                        str(rec.get("mutant", "") or ""),
                        str(rec.get("change", "") or ""),
                        str(rec.get("killed_by", "") or ""),
                        ", ".join((("write",) if verdict.write_refused else ()) + verdict.refused_effects),
                    )

        for rec in survivors if records is None else records:
            # Aggregate wall exhausted (issue #31): stop starting new witness searches. Every
            # survivor not yet classified is UNCLASSIFIED — honest uncertainty, the same bucket
            # #42's per-mutant timeout uses — never defaulted to a false candidate-equivalent.
            if _cls_exhausted():
                _unclassified.append(rec.get("mutant", rec.get("mutant_id", "?")))
                _blocked_cause_ids[_unclassified[-1]] = (
                    str(rec.get("mutant_id", "") or ""),
                    BLOCKED_DEADLINE,
                )
                _unclassified_signs[_unclassified[-1]] = _sign_of(rec)
                continue
            mutant = by_id.get(rec.get("mutant_id", ""))
            # Compile the mutant from the UNBOUND original (its `__globals__` seeds the mutant's
            # namespace), then receiver-bind it with the SAME plan as the original so the two are
            # arity-symmetric — both called `fn(fresh_receiver, *args)` (issue #25).
            mutant_fn = _compile_mutant(mutant, original) if mutant is not None else None
            if mutant_fn is not None:
                mutant_fn = wrap_callable(mutant_fn, exb.make_receiver)
            if mutant_fn is None:
                # Un-buildable: no execution verdict; the flag alone decides (a fence stays a fence,
                # never suppressed as equivalent — the Q8 soundness split).
                _route(contract_disposition(False, False, False, _fv(rec)), rec, None)
                continue
            verdict = classify_survivor(
                rec.get("mutant_id", ""),
                rec.get("category", ""),
                rec.get("diff_summary", ""),
                original_call,
                mutant_fn,
                pool,
                form_b=form_b_mode(rec.get("mode") or ""),
                identical=_is_identical_mutant(mutant),
                takes_arguments=_takes_arguments,
                constant_return=_constant_return,
                dimension=rec.get("dimension") or "",
                polarity=rec.get("polarity") or "",
                operator=rec.get("operator") or "",
                mode=rec.get("mode") or "",
                suite_detected=rec.get("killed_by") in SUITE_DETECTION_KILLS,
                deadline=_cls_abs_deadline,
            )
            # D#110: name WHICH test detects it, and whether the recorded `equivalent` flag is contradicted
            # by the execution on record. One fact (`distinguishing_fact`) feeds both, so no surface
            # re-derives a narrower one.
            _fact = distinguishing_fact(
                verdict.killable, verdict.crash_witness is not None, verdict.suite_detected
            )
            verdict = dataclasses.replace(
                verdict,
                detecting_test=_detecting_test(_kill_matrix, rec) if verdict.suite_detected else "",
                flag_contradicted_by=(
                    "" if verdict.blocked or verdict.diverged else contradicting_fact(_fv(rec), _fact)
                ),
            )
            # A real witness is PROOF of killability and outranks the flag (contract_disposition
            # returns "killable"); a flag on a no-witness survivor is honored by its verdict —
            # "equivalent" suppressed, "fence" reported as an unenforced must-not, "diverged" → verdict,
            # "blocked" → unclassified.
            _route(
                contract_disposition(
                    True,
                    verdict.killable,
                    verdict.blocked,
                    _fv(rec),
                    diverged=verdict.diverged,
                    distinguished=verdict.crash_only,
                ),
                rec,
                verdict,
            )
        return _verdicts, _unclassified, _manual, _fence

    verdicts, unclassified, manual_equivalent, fence = _classify_pool(inputs)
    final_pool = inputs  # the pool the FINAL verdicts were classified over; updated when a retry adopts
    note: str | None = None

    # B4 (#71): BOUNDARY PROBES over a fully-expressible signature, before anything reads the residual.
    # The witness search under-searched domains it could fully express — `bounded_product` truncates
    # a 50-row (int, int, bool) product to 15 rotations, an `int | None` parameter never gets its None,
    # and no float grid value lands inside (-1, 0) — so `✓ COMPLETE modulo N` read as a frontier when
    # it was search budget (§R5b; five targets of five). Probing runs first because what follows asks
    # "can a LITERAL distinguish this?" (`rescue_disposition`'s skip_ask_input) — a question the probes
    # answer by trying. Positive-only and residual-only: a probe that distinguishes a candidate makes
    # it killable or crash-only; one that distinguishes a crash-only mutant by VALUE makes it killable;
    # one that distinguishes a FLAGGED mutant overturns the flag (proof outranks judgement — a flag
    # authored on the old DONE wording is exactly the certificate-weakening #71 names). Nothing
    # already decided is re-searched, and nothing is ever downgraded.
    probes_tried: list[tuple] = []
    _killable_ids = {v.mutant_id for v in verdicts if v.killable}
    _unclassified_descs = set(unclassified)
    _residual_recs = [
        r
        for r in survivors
        if r.get("mutant_id") not in _killable_ids
        and r.get("mutant", r.get("mutant_id", "?")) not in _unclassified_descs
    ]
    # The sign of every number is an edge too (D#140 item 5): `abs` of a function whose every tried input is
    # positive is indistinguishable, so the mirror of each tried input joins the probes.
    _probe_inputs = [] if effects else [*_boundary_probe_inputs(node, ns), *mirrored_inputs(inputs)]
    boundary_probe = boundary_probe_gate(
        len(_residual_recs), bool(effects), bool(_probe_inputs), _cls_exhausted()
    )
    if boundary_probe == "run":
        probes_tried = [t for t in _probe_inputs if _safely_fresh(t, inputs)]
        if probes_tried:
            verdicts, manual_equivalent, fence = _adopt_probe_verdicts(
                verdicts, manual_equivalent, fence, _classify_pool(probes_tried, _residual_recs)[0]
            )
            # Every later retry re-classifies ALL survivors over `supplied + its own + inputs` and adopts
            # on a higher kill count — so the probes join `inputs`, or a retry that gains two kills
            # elsewhere could silently drop one the probes proved.
            inputs = inputs + probes_tried
            final_pool = inputs

    # POOL-POVERTY RESCUE. The capture fallback above triggers on "every candidate
    # RAISES" — reachability. But a total function can be reached by a degenerate
    # input and still never be DISCRIMINATED by one: `callable_origin(1)` returns
    # None just like every mutant of it, so ints exercise it, the raise-gate stays
    # quiet, and survivors file as candidate-equivalent — a claim about the input
    # pool wearing the costume of a claim about the code. The rescue used to fire
    # only when NO survivor proved killable; the field case (issue #22) is PARTIAL
    # poverty — some survivors proven by synthetic inputs while others filed
    # candidate-equivalent, or proved killable with witnesses only a test can
    # build, while the covering tests were constructing the real objects all
    # along. So it now fires when ANY residual is rescuable: a non-crash-only
    # unprovable (crash-only is a terminal per-semantics verdict richer inputs
    # cannot move), or a killable whose witness cannot be rendered as a
    # paste-able `--input`. Captures rank ahead of synthetics in the retry pool,
    # so a witness that CAN come from a suite-built value does. Adopt the retry
    # only if it improved something: more kills, or same kills with witnesses
    # the renderer can actually hand back.
    def _inexpressible_witness(v: MutantVerdict) -> bool:
        return v.killable and v.witness is not None and not all(is_expressible(a) for a in v.witness.args)

    # The rescue re-runs the whole classification over a richer pool — real work, so it is
    # skipped once the aggregate wall is gone (issue #31): a cut run keeps its first-pass
    # verdicts rather than starting a second search it cannot finish.
    # An identical mutant (D#142 item 2) is equivalent by identity: no richer input rescues it.
    rescuable = any(
        (not v.killable and not v.crash_only and not v.identical) or _inexpressible_witness(v)
        for v in verdicts
    )
    _rescue = rescue_disposition(
        bool(expressible), rescuable, any(_inexpressible_witness(v) for v in verdicts), _takes_arguments
    )
    if _rescue == "skip_ask_input":
        # Grid-friendly survivors no synthesized input discriminates: the distinguishing value is a
        # literal only the caller knows. Running the covering suite to hunt it is futile — it burned
        # the full --deadline on ARC-scale suites — so ask for --input, the fast honest path.
        note = (
            "no synthesized input discriminates the remaining survivor(s), and their inputs are "
            "expressible as literals — supply the distinguishing value(s) with --input rather than "
            "searching the covering suite"
        )
    elif _rescue == "run" and not _cls_exhausted():
        captured = _harvest()
        fresh = [t for t in captured if _safely_fresh(t, inputs)]
        if fresh:
            retry = _classify_pool(supplied + fresh + inputs)
            before_kills = sum(1 for v in verdicts if v.killable)
            after_kills = sum(1 for v in retry[0] if v.killable)
            improved = after_kills > before_kills or (
                after_kills == before_kills
                and sum(1 for v in retry[0] if _inexpressible_witness(v))
                < sum(1 for v in verdicts if _inexpressible_witness(v))
            )
            if improved:
                verdicts, unclassified, manual_equivalent, fence = retry
                final_pool = supplied + fresh + inputs
                # Expressibility must be judged on the WITNESS inputs, not the first
                # input that merely exercised the function: a captured function object
                # discriminates but cannot be typed, and the renderer's contract is
                # that any `--input` it prints can be pasted and will parse.
                witness_args = [v.witness.args for v in verdicts if v.killable and v.witness is not None]
                if witness_args:
                    expressible = all(is_expressible(a) for args in witness_args for a in args)
            elif after_kills == 0:
                note = (
                    f"no candidate input discriminates any survivor — pool included "
                    f"{len(fresh)} captured real input(s) from the covering tests"
                )
        elif _harvest_routing_error:
            # The sentence below would claim the covering tests were RUN and passed nothing new. They
            # were not run at all: routing failed, so no test was authorised (#91). Say that instead.
            note = (
                f"the capture harvest could not be routed ({_harvest_routing_error}), so no covering "
                "test was run for a real input — the survivors were classified over synthesized inputs only"
            )
        elif not any(v.killable for v in verdicts):
            note = (
                "no candidate input discriminates any survivor, and the covering tests "
                "never call this function with inputs beyond the synthesized pool — "
                "equivalence here is a claim about the input pool, not the code"
            )

    # B0 (#15 F0): active structural search — the tractable half of routing the un-killed residual
    # to synthesis. A deep_structural (worklist/fixpoint) target whose residual neither the scalar
    # grid nor the capture-rescue killed may still be killable by a CROSS-REFERENTIAL input: an
    # index-valid adjacency topology that the length-variant grid (default inner values) and a
    # captured real call do not construct. Retry ONCE over the topology library through the same
    # _classify_pool machinery, and adopt only if it proved a NEW kill (positive-only, so this can
    # never manufacture a false COMPLETE). General worklist synthesis stays the open frontier.
    _struct = structural_retry_gate(
        structural_input_difficulty(**structural_shape(node)) == "deep_structural",
        any(not v.killable and not v.crash_only for v in verdicts),
        bool(effects),
        _cls_exhausted(),
    )
    if _struct == "run":
        struct_inputs = _structural_topology_inputs(node, ns)
        fresh = [t for t in struct_inputs if _safely_fresh(t, inputs)]
        if fresh:
            retry = _classify_pool(supplied + fresh + inputs)
            if sum(1 for v in retry[0] if v.killable) > sum(1 for v in verdicts if v.killable):
                verdicts, unclassified, manual_equivalent, fence = retry
                final_pool = supplied + fresh + inputs
                # A "no input discriminates / equivalence is about the pool" note set above is
                # falsified by the new kill — clear it rather than ship a stale claim.
                note = None
                # Topology witnesses are nested lists, which is_expressible accepts, so a topology
                # kill still renders as a pasteable --input. Recompute on the WITNESS args.
                witness_args = [v.witness.args for v in verdicts if v.killable and v.witness is not None]
                if witness_args:
                    expressible = all(is_expressible(a) for args in witness_args for a in args)

    # The mutated line of each survivor — shared by the B1 guard-directed search and the reachability pass.
    # A Form B mutant wraps the whole definition, so Wesker files it on the def line, which no call
    # executes: its reach is the function's ENTRY (D#140 item 1), the first statement a call runs.
    _entry_line = entry_statement_line(node)
    _id_line = {
        r.get("mutant_id"): (_entry_line if form_b_mode(r.get("mode") or "") else r.get("mutated_line"))
        for r in survivors
    }

    # B1 (#15 F0): guard-directed active search — the generalization of B0 from a fixed topology library
    # to the SIMPLE comparison guard a candidate-equivalent sits behind (``len(x) > 5``, ``x == 42``). The
    # scalar grid never entered that branch, so the mutation is unreached; an input satisfying the guard,
    # read off the branch's OWN AST, reaches it. Retry positive-only through _classify_pool (adopt only a
    # NEW kill, so never a false COMPLETE). The differential / domain-object reach stays the open frontier
    # (a fixture caveat), exactly as B0 left general worklist synthesis.
    _guard = guard_retry_gate(
        any(not v.killable and not v.crash_only for v in verdicts), bool(effects), _cls_exhausted()
    )
    if _guard == "run":
        _cand_lines = frozenset(
            ln
            for v in verdicts
            if not v.killable and not v.crash_only and (ln := _id_line.get(v.mutant_id)) is not None
        )
        guard_inputs = _guard_directed_inputs(node, ns, _cand_lines)
        fresh = [t for t in guard_inputs if _safely_fresh(t, inputs)]
        if fresh:
            retry = _classify_pool(supplied + fresh + inputs)
            if sum(1 for v in retry[0] if v.killable) > sum(1 for v in verdicts if v.killable):
                verdicts, unclassified, manual_equivalent, fence = retry
                final_pool = supplied + fresh + inputs
                note = None
                witness_args = [v.witness.args for v in verdicts if v.killable and v.witness is not None]
                if witness_args:
                    expressible = all(is_expressible(a) for args in witness_args for a in args)

    # B-ref (#67): coupling-aware active search — the generalization past B0/B1 to a value-referential
    # CONDITIONING EDGE between two parameters: a dict keyed on collection A's field, and a SECOND
    # parameter B whose values are used as its keys. Independent sampling never ties B's values to A's
    # key field, so the coupled survivor is unreached and reads as a candidate-equivalent;
    # `conditioning_edge` extracts the edge as a dataflow fact and `_referential_inputs` builds the tie
    # (cross-referential records + seeds that name into them). Retry positive-only through _classify_pool
    # (adopt only a NEW kill, so never a false COMPLETE). The extraction is decidable for this bounded
    # grammar (dict-comprehension key + membership/subscript lookup); arbitrary conditioning stays open.
    _ref = guard_retry_gate(
        any(not v.killable and not v.crash_only for v in verdicts), bool(effects), _cls_exhausted()
    )
    if _ref == "run":
        ref_inputs = _referential_inputs(node, ns)
        fresh = [t for t in ref_inputs if _safely_fresh(t, inputs)]
        if fresh:
            retry = _classify_pool(supplied + fresh + inputs)
            if sum(1 for v in retry[0] if v.killable) > sum(1 for v in verdicts if v.killable):
                verdicts, unclassified, manual_equivalent, fence = retry
                final_pool = supplied + fresh + inputs
                note = None
                witness_args = [v.witness.args for v in verdicts if v.killable and v.witness is not None]
                if witness_args:
                    expressible = all(is_expressible(a) for args in witness_args for a in args)

    # B2 (#67): domain-object differential search — the generalization of B0/B1 from nested-int
    # topologies and scalar guards to a DATACLASS parameter whose VALUE-bearing field a mutation reads.
    # Synthesis already REACHES the object (a Relation is constructed); the differential grid VARIES one
    # field per variant (distinct_field_value) so the mutation is distinguished, each carried as a
    # SourceExpr constructor so a kill renders as `Cls(field=...)` — never an --input, never a flag.
    # Retry positive-only through _classify_pool (adopt only a NEW kill, so never a false COMPLETE). The
    # cross-field-invariant and non-introspectable objects stay a fixture hand-back — the honest residual.
    _domain = domain_variant_retry_gate(
        any(not v.killable and not v.crash_only for v in verdicts), bool(effects), _cls_exhausted()
    )
    if _domain == "run":
        domain_inputs = _domain_object_variant_inputs(node, ns, qualname or function, project_root)
        fresh = [t for t in domain_inputs if _safely_fresh(t, inputs)]
        if fresh:
            retry = _classify_pool(supplied + fresh + inputs)
            if sum(1 for v in retry[0] if v.killable) > sum(1 for v in verdicts if v.killable):
                verdicts, unclassified, manual_equivalent, fence = retry
                final_pool = supplied + fresh + inputs
                note = None
                # A domain-object witness is a SourceExpr constructor (is_expressible False by design —
                # a constructor is not an --input literal), so expressibility stays False; the kill
                # renders via the SourceExpr source, not a paste-able literal. Recompute on witnesses.
                witness_args = [v.witness.args for v in verdicts if v.killable and v.witness is not None]
                if witness_args:
                    expressible = all(is_expressible(a) for args in witness_args for a in args)

    # B3 (#67): captured-instance differential — B2 over a REAL valid base, the CROSS-FIELD-INVARIANT
    # closure. A from-scratch synth builds an instance the invariant rejects (it raises); the covering
    # tests built a VALID one, so harvest it and vary ONE field (invariant preserved by locality), retry
    # positive-only. Also recovers the raw captured input the pool-poverty rescue skipped when an
    # else-branch scalar made the target look `expressible`. Same effects + wall gates as B2.
    _b3 = domain_variant_retry_gate(
        any(not v.killable and not v.crash_only for v in verdicts), bool(effects), _cls_exhausted()
    )
    if _b3 == "run":
        b3_inputs = _captured_domain_variant_inputs(_harvest())
        fresh = [t for t in b3_inputs if _safely_fresh(t, inputs)]
        if fresh:
            retry = _classify_pool(supplied + fresh + inputs)
            if sum(1 for v in retry[0] if v.killable) > sum(1 for v in verdicts if v.killable):
                verdicts, unclassified, manual_equivalent, fence = retry
                final_pool = supplied + fresh + inputs
                note = None
                witness_args = [v.witness.args for v in verdicts if v.killable and v.witness is not None]
                if witness_args:
                    expressible = all(is_expressible(a) for args in witness_args for a in args)

    # A stale mutant's pair is searched per pool, and the pools differ by stage (the first pass, the boundary
    # probes, each retry): a pair may need an input from one and an input from another (D#140 item 1), so
    # the ones still without a pair are searched once more over everything tried.
    if any(v.history == "needs_second_call" for v in verdicts) and not _cls_exhausted():
        _everything = [*final_pool, *(t for t in probes_tried if _safely_fresh(t, final_pool))]
        _pair = search_history_pair(original_call, _everything, deadline=_cls_abs_deadline)
        if _pair is not None:
            verdicts = [
                dataclasses.replace(v, history="second_call_pair", history_pair=_pair)
                if v.history == "needs_second_call"
                else v
                for v in verdicts
            ]

    # Reachability (RIP-R, §6 door 2 / Def. 1.4): a candidate-equivalent whose mutated line was never
    # EXECUTED by the final pool is killable with a reaching input the search did not construct — not an
    # equivalence. Trace the ORIGINAL over the pool once and mark each such verdict, so the renderer's
    # `residual_disposition` routes it to a caveat, never a flag. Skipped when the wall is gone (#31:
    # keep the flag-safe reached=True default) or nothing is candidate-equivalent (no flag to guard).
    _cand = [v for v in verdicts if not v.killable and not v.crash_only]
    if _cand and not _cls_exhausted():
        _want = frozenset(ln for v in _cand if (ln := _id_line.get(v.mutant_id)) is not None)
        _fname = getattr(getattr(original, "__code__", None), "co_filename", None)
        if _want and _fname is not None:
            _reach_budget = (
                5.0 if _cls_abs_deadline is None else max(0.0, min(5.0, _cls_abs_deadline - time.monotonic()))
            )
            # The boundary probes were tried on every residual mutant too, so a line they reach is reached
            # (they are already in `final_pool` unless a later retry adopted its own pool).
            _reached = _reached_lines(
                original_call,
                [*final_pool, *(t for t in probes_tried if _safely_fresh(t, final_pool))],
                _fname,
                _want,
                _reach_budget,
            )
            verdicts = [
                dataclasses.replace(v, reached=(_id_line.get(v.mutant_id) in _reached))
                if (not v.killable and not v.crash_only and _id_line.get(v.mutant_id) is not None)
                else v
                for v in verdicts
            ]

    # A killable witness at an input the suite's own calls already use is not an input to ask for
    # (D#140 item 6): mark it, so the page routes it to a test to write instead of a loop.
    verdicts = [
        dataclasses.replace(v, witness_in_suite=True)
        if v.killable and v.witness is not None and _args_among(v.witness.args, discovered)
        else v
        for v in verdicts
    ]

    return SurvivorReport(
        tuple(verdicts),
        tuple(unclassified),
        note,
        takes_arguments=_takes_arguments,
        write_refused=tuple(u for u in unclassified if u in _write_refused_ids),
        write_refused_records=tuple(_write_refused_ids[u] for u in unclassified if u in _write_refused_ids),
        blocked_causes=tuple(_blocked_cause_ids[u] for u in unclassified if u in _blocked_cause_ids),
        unclassified_signs=tuple(_unclassified_signs[u] for u in unclassified),
        unarmed_harvest=_harvest_unarmed,
        manual_equivalent=tuple(manual_equivalent),
        authored_fence=tuple(fence),
        inputs_expressible=expressible,
        deferred_shaped=_deferred_shaped_capture,
        not_consulted=_harvest_not_consulted,
        boundary_probe=boundary_probe,
        boundary_probes=len(probes_tried),
        routing_error=_harvest_routing_error,
        measurement_valid=_harvest_contained and _certifiable,
    )
