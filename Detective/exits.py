"""B-exit: one per-cause exit table, by the owner of the remedy (COMMUNICATING_DETERMINISM §4).

    "Exit codes are epistemics, not pass/fail. `0` clean · `1` a measured gap or a typed refusal ·
    `2` the world is wrong, fix that and not the code · `3` the measurement cannot be trusted,
    re-run" — and "a verb may exit 0 **only because it names the cause**".

Every Detective verb observes CAUSES (named strings) and asks :func:`exit_code`; no verb keeps exit
arithmetic of its own. The table below is the one place a cause gets its code, and the `--json`
`exit_meaning`, the CLI's `EXIT CODES` epilog and every verb's status derive from it.

The founder's rulings (build-to-the-thesis `design.md` §6, B-exit; ledger entries 31, 34, 66, 136, 176):
  - one code per CAUSE, by the owner of the remedy; no fifth code;
  - precedence when several causes are present: ``2`` > a WITNESSED ``1`` (its evidence survives any
    cut) > ``3`` (the measurement is untrustworthy) > an UNWITNESSED ``1`` (it may be the cut, not a
    hole) > ``0``;
  - ``--check-strict`` additionally refuses an unflagged candidate-equivalent (``1``); plain ``--check``
    passes it, named (``0``). The two read the same table and differ only there.

A row is ``cause -> (tier, owner, held_for)``:
  - ``tier`` places the cause in the precedence order, and the code is a function of the tier;
  - ``owner`` names the build item (or ruling) that owns the row;
  - ``held_for`` names the later item that RECLASSIFIES the cause ("" when the row is final). A held
    row is the code the verb's CURRENT page agrees with; the owning item changes the classification,
    and the ruled future cause already has its own row, wired to no verb yet.

Typed refusals have no ruled rank. Each is placed by the ruling's own rationale: evidence that
survives a cut is in the witnessed tier; an absence (nothing searched, nothing measured) is in the
unwitnessed tier. Those rows say ``rank not ruled`` in their owner column.
"""

from __future__ import annotations

# The five tiers, in precedence order (highest first). The code is a function of the tier.
WORLD = "world"
WITNESSED_GAP = "witnessed_gap"
RUN_CUT = "run_cut"
UNWITNESSED_GAP = "unwitnessed_gap"
NAMED_ZERO = "named_zero"

TIER_ORDER: tuple[str, ...] = (WORLD, WITNESSED_GAP, RUN_CUT, UNWITNESSED_GAP, NAMED_ZERO)
TIER_CODE: dict[str, int] = {WORLD: 2, WITNESSED_GAP: 1, RUN_CUT: 3, UNWITNESSED_GAP: 1, NAMED_ZERO: 0}

_B = "B-exit"
_NR = "B-exit (rank not ruled)"
_UNDECIDED = "undecided (no ruling covers it; current code kept)"

# cause -> (tier, owner, held_for)
EXIT_TABLE: dict[str, tuple[str, str, str]] = {
    # ---- 2, the world: fix that, not the code ----------------------------------------------------
    "target_load_failed": (WORLD, _B, ""),  # the target will not import (every gating verb)
    "target_unparseable": (WORLD, _B, ""),  # the target will not parse (was 1)
    "target_not_found": (WORLD, _B, ""),  # the named file or function does not exist (usage; was 1)
    "usage_error": (WORLD, _B, ""),  # argparse, a malformed target or --input, a missing id or line
    "regime_conflict": (WORLD, _B, ""),
    "wrong_interpreter": (WORLD, _B, ""),
    "monitoring_unavailable": (WORLD, _B, ""),
    "collection_errors": (WORLD, _B, ""),  # no test collected: the suite could not be collected at all
    "store_refuse_unreadable": (WORLD, _B, ""),
    "store_refuse_unmoved": (WORLD, _B, ""),
    "setup_fault": (WORLD, _B, ""),  # a live setup fault (doctor; a signposted verb, both channels)
    "errored_test": (WORLD, _B, ""),  # a fixture errored in setup or teardown
    "untyped_test": (WORLD, _B, ""),
    "uncopyable_input": (WORLD, _B, ""),  # an input the search cannot copy
    "needs_two_sign": (WORLD, _B, ""),  # the id exists only under --two-sign: the command is wrong
    "no_such_function": (WORLD, _B, ""),
    "nothing_to_read": (WORLD, _B, ""),  # plan: no Python function under the path (entry 144)
    "survey_unexamined": (WORLD, _B, ""),  # survey: a file could not be read or parsed
    # verify-rewrite's receipt refusals (CD §3.1, row 2): regenerate the receipt
    "receipt_invalid": (WORLD, _B, ""),
    "receipt_stale": (WORLD, _B, ""),
    "receipt_basis_moved": (WORLD, _B, ""),
    "receipt_policy_moved": (WORLD, _B, ""),
    # ABSTAIN causes, each by its owner (entry 151): re-take the receipt, or fix the environment
    "receipt_unfrozen": (WORLD, _NR, ""),
    "receipt_policy_unestablished": (WORLD, _NR, ""),
    "receipt_order_unrecorded": (WORLD, _NR, ""),
    "order_census_unavailable": (WORLD, _NR, ""),
    "classification_load_failed": (WORLD, _B, ""),  # the rewritten source will not import
    # ruled, wired to no verb yet: a memory cap below the tests' legitimate need
    "memory_cap_below_need": (WORLD, "B-memory", ""),
    # ---- 1, a WITNESSED gap or a determined refusal: its evidence survives any cut ---------------
    "killable_witnessed": (WITNESSED_GAP, _B, ""),  # a killable mutant with its distinguishing input
    "floor_failing": (WITNESSED_GAP, _B, ""),  # a test that reaches the function fails on current code
    "original_also_fails_failing_test": (WITNESSED_GAP, _B, ""),  # IS the failing floor (entries 70, 77)
    "original_also_fails": (WITNESSED_GAP, _NR, ""),  # no cause established; its page routes to the floor
    "uncovered_line": (WITNESSED_GAP, _B, ""),  # a measured uncovered line, no run-level cut present
    "authored_fence": (WITNESSED_GAP, _NR, ""),  # an authored must-not no test enforces
    "blocked_unsafe": (WITNESSED_GAP, _B, ""),  # decompose --apply: a block could not be safely extracted
    "flag_unknown_mutant": (WITNESSED_GAP, _B, ""),
    "flag_unscored_mutant": (WITNESSED_GAP, _B, ""),
    "flag_distinguished_mutant": (WITNESSED_GAP, _B, ""),
    "flag_not_candidate": (WITNESSED_GAP, _B, ""),  # diverged / timed out / identical: never a candidate
    "flag_line_unknown": (WITNESSED_GAP, _NR, ""),  # flag-line: no record at that line, or not a statement
    "rewrite_changed": (WITNESSED_GAP, _B, ""),
    "rewrite_unreviewed": (WITNESSED_GAP, _B, ""),
    "receipt_floor_failing": (WITNESSED_GAP, _B, ""),
    "removal_gap_new": (WITNESSED_GAP, _B, ""),  # audit --remove: a re-check found an obligation newly open
    "generated_suite_collision": (WITNESSED_GAP, _UNDECIDED, ""),
    "audit_accounting_error": (WITNESSED_GAP, _UNDECIDED, ""),
    "rewrite_unknown_verdict": (WITNESSED_GAP, _UNDECIDED, ""),  # a verdict this build does not know: a bug
    # ---- 3, the measurement cannot be trusted: re-run ---------------------------------------------
    "stale_target": (RUN_CUT, _B, ""),
    "budget_exhausted": (RUN_CUT, _B, ""),
    "routing_failed": (RUN_CUT, _B, ""),
    "uncontained_worker": (RUN_CUT, _B, ""),
    "containment_unknown": (RUN_CUT, _B, ""),
    "coverage_truncated": (RUN_CUT, _B, ""),
    "sampled_universe": (RUN_CUT, _B, ""),
    "collection_incomplete": (RUN_CUT, _B, ""),  # a test file failed to collect (0.18)
    "ambiguous_module_identity": (RUN_CUT, _B, ""),
    "nondeterministic_baseline": (RUN_CUT, _B, ""),
    "refuse_signal": (RUN_CUT, _B, ""),
    "refuse_subprocess": (RUN_CUT, _B, ""),
    "refuse_thread": (RUN_CUT, _B, ""),
    "refuse_collector": (RUN_CUT, _B, ""),
    "refuse_fixture": (RUN_CUT, _B, ""),
    "nested_measurement": (RUN_CUT, _B, ""),
    "nonreproducible_in_process": (RUN_CUT, _B, ""),
    "invalid_verification": (RUN_CUT, _B, ""),
    "cached_verification": (RUN_CUT, _B, ""),
    "unknown_verification_basis": (RUN_CUT, _B, ""),
    "verification_basis_changed": (RUN_CUT, _B, ""),
    "verification_failed": (RUN_CUT, _B, ""),
    "verification_universe_changed": (RUN_CUT, _B, ""),
    "mutant_construction_failed": (RUN_CUT, _B, ""),
    "mutant_not_installed": (RUN_CUT, _B, ""),
    "mutant_not_entered": (RUN_CUT, _B, ""),
    "mutant_not_entered_decorator_wrapper": (RUN_CUT, _B, ""),
    "mutant_not_entered_captured_at_import": (RUN_CUT, _B, ""),
    "mutant_not_entered_pre_bound_reference": (RUN_CUT, _B, ""),
    "mutant_not_entered_holder_not_found": (RUN_CUT, _B, ""),
    "mutant_not_entered_no_reach_data": (RUN_CUT, _B, ""),
    "engine_refused_unspecified": (RUN_CUT, _B, ""),
    "unverified": (RUN_CUT, _B, ""),  # converge: the written proof basis did not verify green
    "observation_incomplete": (RUN_CUT, _B, ""),  # an observation the run could not complete
    "execution_lock_unavailable": (RUN_CUT, _B, ""),
    "hang_backstop": (RUN_CUT, _B, ""),
    "proof_cut": (RUN_CUT, _B, ""),  # decompose: the proof converge hit the wall
    "removal_refused": (RUN_CUT, _B, ""),  # audit --remove: re-measure the target first
    "receipt_proof_not_passed": (RUN_CUT, _B, ""),
    "classification_unavailable": (RUN_CUT, _B, ""),
    "classification_invalid_measurement": (RUN_CUT, _B, ""),
    # a per-mutant wall, while the wall is machine-relative; B-effort makes it a no-progress detector
    "mutant_wall_undetermined": (RUN_CUT, _B, "B-effort"),
    "classifier_wall_undetermined": (RUN_CUT, _B, "B-effort"),
    # held at 3, NOT the ruled 2: the attribution is unmeasured and grounding measured it FALSE (LEDGER
    # grounding rows 0.8, 0.9: the test kept its writes in tmp_path and the MUTANT wrote outside; only mutants
    # write the "shared" state). A 2 would tell CI "your test is wrong", a false cause, which is worse than
    # silence (CD §3.1). The ruled 2 ("a test writing outside its authority"; "failing on the original" in
    # the control) applies only to the case the owning item attributes to the TEST: B-write observes the
    # original's writes on the same test, B-control runs the control from the authored state. Until then the
    # measurement cannot be trusted: 3, on every verb that emits them (converge, audit plain and strict).
    "write_outside_authority": (RUN_CUT, "B-write", "B-write"),
    "original_also_fails_shared_state": (RUN_CUT, "B-control", "B-control"),
    # held: converge's standing classifies these UNGATEABLE today, and its page says so
    "ungateable_step_budget_exceeded": (RUN_CUT, "B-diverged", "B-diverged"),
    "ungateable_memory_cut": (RUN_CUT, "B-memory", "B-memory"),
    # an ABSTAIN decided only by unresolved residuals carries no abstain_reason code
    "abstain_unresolved_residual": (RUN_CUT, _UNDECIDED, ""),
    # ---- 1, an UNWITNESSED gap or a refusal over an absence: it may be the cut, not a hole --------
    "killable_unwitnessed": (UNWITNESSED_GAP, _B, ""),  # the classification fallback: no search behind it
    "uncovered_line_unwitnessed": (UNWITNESSED_GAP, _B, ""),  # under a run-level cut, or reach unknown
    "unclassified_survivor": (UNWITNESSED_GAP, _NR, ""),  # no search verdict, no named cause (entry 34)
    "refused_survivor": (UNWITNESSED_GAP, _NR, "B-sandbox"),  # a test closes it, until B-sandbox
    "instrument_limit": (UNWITNESSED_GAP, _NR, ""),  # truncated-iterator, payload-missing
    "budget_unmeasurable": (UNWITNESSED_GAP, _NR, ""),  # verify-rewrite --budget payoff (entry 136)
    "preservation_unproven": (UNWITNESSED_GAP, _NR, ""),  # decompose --apply: supply the residual --input
    "candidate_unflagged_strict": (UNWITNESSED_GAP, _NR, ""),  # --check-strict only
    # flag (B-classes): no verdict establishes that nothing distinguishes the mutant — classification failed,
    # the search could not run on it, or a fact this build does not recognise. An absence, so refused here,
    # never admitted by default (entry 54)
    "flag_unclassified_mutant": (UNWITNESSED_GAP, "B-classes (rank not ruled)", ""),
    # --check-strict only: a stale-return candidate is unflagged too, and `flag` is never offered for it
    "history_unflagged_strict": (UNWITNESSED_GAP, _NR, ""),
    "mutant_not_entered_not_reached": (UNWITNESSED_GAP, _NR, ""),  # no test calls it (a reach gap)
    "receipt_incomplete": (UNWITNESSED_GAP, _NR, ""),
    "baseline_order_withheld": (UNWITNESSED_GAP, _NR, ""),
    # ---- 0, with the cause named --------------------------------------------------------------
    "clean": (NAMED_ZERO, _B, ""),
    "candidate_unflagged": (NAMED_ZERO, _B, ""),  # COMPLETE modulo candidates (plain --check, converge)
    "candidate_flagged": (NAMED_ZERO, _B, ""),  # a recorded, defeasible claim
    "proven_equivalent": (NAMED_ZERO, _B, ""),  # identical to the original: no condition
    "crash_class": (NAMED_ZERO, _B, ""),  # crash-only, or a survivor the step budget stopped
    "step_budget_exceeded": (NAMED_ZERO, "B-diverged", ""),  # the ruled crash class (a per-mutant bound)
    "memory_cap_exceeded": (NAMED_ZERO, "B-memory", ""),  # ruled, wired to no verb yet
    "effort_exceeded": (NAMED_ZERO, "B-effort", ""),  # ruled, wired to no verb yet
    # held: audit cannot split a memory stop yet; its gate names it and never fails on it
    "memory_cut": (NAMED_ZERO, "B-memory", "B-memory"),
    # a stale-return candidate under every reader but --check-strict: passed, named, like any candidate
    "history_dependent": (NAMED_ZERO, _B, ""),
    "redundant_tests": (
        NAMED_ZERO,
        _B,
        "",
    ),  # tests that pin nothing another does not: a proposal, never a gap
    "reported": (NAMED_ZERO, _B, ""),  # a reporting verb (bare audit, diagnose) names what it found
    "proposed": (NAMED_ZERO, _B, ""),  # decompose without --apply: advisory, never a gate
    "applied": (NAMED_ZERO, _B, ""),
    "already_atomic": (NAMED_ZERO, _B, ""),
    "rewrite_preserved": (NAMED_ZERO, _B, ""),
}


def exit_code(causes: list[str]) -> int:
    """The exit code for every cause a verb observed, by precedence (B-exit, pure — pinned).

    Every cause present is computed BEFORE this is asked; a verb never chooses an exit from the first
    cause it happened to meet. The highest tier present decides:

      2  ``world``            the world is wrong: fix that, not the code
      1  ``witnessed_gap``    a gap or refusal whose evidence survives any cut
      3  ``run_cut``          the measurement cannot be trusted: re-run
      1  ``unwitnessed_gap``  a gap or refusal over an absence: it may be the cut, not a hole
      0  ``named_zero``       clean, or the cause named

    A cause this table does not know is a ``run_cut``: an unknown is never read as success, and it
    never outranks a witnessed gap or the world. No cause at all is ``0`` — a clean run.
    """
    tiers = set()
    for cause in causes:
        row = EXIT_TABLE.get(cause)
        tiers.add(row[0] if row is not None else RUN_CUT)
    for tier in TIER_ORDER:
        if tier in tiers:
            return TIER_CODE[tier]
    return 0


# What each code MEANS, derived from the tiers that reach it. ``0`` is never "clean" over a named
# condition: it reads "clean, or the cause named".
CODE_MEANING: dict[int, str] = {
    0: "clean_or_cause_named",
    1: "gap_or_refusal",
    2: "conflict_or_precondition",
    3: "invalid_measurement_rerun",
}

_TIER_SENTENCE: dict[str, str] = {
    WORLD: "the world is wrong — fix that, not the code",
    WITNESSED_GAP: "a witnessed gap or a determined refusal",
    RUN_CUT: "the measurement cannot be trusted — re-run",
    UNWITNESSED_GAP: "an unwitnessed gap or a refusal over an absence",
    NAMED_ZERO: "clean, or the cause named",
}


def exit_meaning(code: int) -> str:
    """The self-describing label `--json` carries beside ``exit_code`` (#16; B-exit, pure — pinned): one
    per code, derived from the table's tiers; ``0`` reads ``clean_or_cause_named``, never ``clean`` over a
    named condition; an out-of-range code is named ``unknown``, never mislabelled."""
    return CODE_MEANING.get(code, "unknown")


def causes_of(code: int) -> tuple[str, ...]:
    """Every cause the table sends to ``code``, in table order (for the epilog and the intent tests)."""
    return tuple(cause for cause, row in EXIT_TABLE.items() if TIER_CODE[row[0]] == code)


def exit_epilog() -> str:
    """The CLI's ``EXIT CODES`` epilog, derived from the table — never written by hand beside it."""
    import textwrap

    lines = [
        "EXIT CODES (one table, cause -> code, by the owner of the remedy; a verdict is also the exit",
        "status — CI branches on the code, --json on exit_code / exit_meaning / exit_causes).",
        "When several causes are present: 2 > a witnessed 1 > 3 > an unwitnessed 1 > 0.",
    ]
    for code in (0, 1, 2, 3):
        tiers = [t for t in TIER_ORDER if TIER_CODE[t] == code]
        lines.append(f"  {code}  " + "; or ".join(_TIER_SENTENCE[t] for t in tiers) + ":")
        names = ", ".join(cause for t in tiers for cause, row in EXIT_TABLE.items() if row[0] == t)
        lines.extend(textwrap.wrap(names, width=96, initial_indent="       ", subsequent_indent="       "))
    lines.append(
        "  --check-strict also refuses an unflagged candidate-equivalent (1); --check passes it (0)."
    )
    return "\n".join(lines)


# ---- cause derivations the verbs share (pure — each is a lookup over a code) ------------------------

# A cut reason whose CURRENT converge page is UNGATEABLE, though its ruled code differs: the held
# cause the verb emits until the owning item reclassifies it (B-diverged, B-memory).
_UNGATEABLE_HELD: dict[str, str] = {
    "step_budget_exceeded": "ungateable_step_budget_exceeded",
    "memory_cut": "ungateable_memory_cut",
}


def cut_reason_cause(reason: str, page: str) -> str:
    """The exit cause of one `validity` cut reason, on a verb whose page reads it as ``page``.

    ``page`` is ``"ungateable"`` for a verb whose page puts the reason under an UNGATEABLE standing
    (converge, and decompose's proof): a step-budget stop and a memory stop are its held causes there.
    Any other page (audit's, which names them and never gates on them) reads the reason as its own
    cause. Every other reason IS its cause.
    """
    if page == "ungateable":
        return _UNGATEABLE_HELD.get(reason, reason)
    return reason


# `equivalence.BLOCKED_CAUSES` -> the exit cause an unclassified survivor carries.
BLOCKED_EXIT_CAUSE: dict[str, str] = {
    "wall-undetermined": "classifier_wall_undetermined",
    "uncopyable-input": "uncopyable_input",
    "write-refused": "refused_survivor",
    "effect-refused": "refused_survivor",
    "truncated-iterator": "instrument_limit",
    "payload-missing": "instrument_limit",
    "deadline-exhausted": "budget_exhausted",
}


def blocked_exit_cause(blocked: str) -> str:
    """The exit cause of an unclassified survivor whose search named ``blocked``; a survivor with no
    named cause (or one this version does not know) is ``unclassified_survivor``."""
    return BLOCKED_EXIT_CAUSE.get(blocked, "unclassified_survivor")


def unclassified_exit_causes(unclassified: int, blocked: list[str]) -> list[str]:
    """The exit causes of a run's unclassified survivors: one per named blocked cause, and
    ``unclassified_survivor`` for the ones whose search named none."""
    causes = [blocked_exit_cause(cause) for cause in blocked]
    if unclassified > len(blocked):
        causes.append("unclassified_survivor")
    return list(dict.fromkeys(causes))


def residual_exit_causes(
    plain_candidates: int,
    crash_only: int,
    identical: int,
    history: int,
    flagged: int,
    diverged: int,
    strict: bool,
) -> list[str]:
    """The exit causes of what remains when no killable mutant does (B-exit).

    ``--check-strict`` refuses an UNFLAGGED candidate-equivalent (``candidate_unflagged_strict``, ``1``);
    every other reader passes it, named (``candidate_unflagged``, ``0``). Flagged candidates, the crash
    class (crash-only, or a survivor the step budget stopped) and proven equivalences (identical to the
    original) pass everywhere, named. A stale-return survivor is an unflagged candidate too: strict
    refuses it under its own cause (``history_unflagged_strict``, whose remedy is two inputs with different
    results, never `flag`), and every other reader passes it, named.
    """
    causes: list[str] = []
    if plain_candidates:
        causes.append("candidate_unflagged_strict" if strict else "candidate_unflagged")
    if crash_only or diverged:
        causes.append("crash_class")
    if identical:
        causes.append("proven_equivalent")
    if history:
        causes.append("history_unflagged_strict" if strict else "history_dependent")
    if flagged:
        causes.append("candidate_flagged")
    return causes


def line_exit_cause(standing: str, under_cut: bool) -> str:
    """The exit cause of one open line (`audit.missing_line_standing`'s code).

    A line no test executed, or one only a failing test runs, is a measured gap — witnessed, unless a
    run-level cut stands beside it, where it may be the cut. A line whose reach is unknown (an errored
    or inadmissible run, an unconsulted test, an unobserved reach) is never "uncovered": unwitnessed.
    """
    if standing in ("", "unexecuted", "run_by_failing") and not under_cut:
        return "uncovered_line"
    return "uncovered_line_unwitnessed"


_REWRITE_VERDICT_CAUSE: dict[str, str] = {
    "PRESERVED": "rewrite_preserved",
    "CHANGED": "rewrite_changed",
    "UNREVIEWED": "rewrite_unreviewed",
    "INVALID_RECEIPT": "receipt_invalid",
    "STALE_RECEIPT": "receipt_stale",
    "BASIS_MOVED": "receipt_basis_moved",
    "POLICY_MOVED": "receipt_policy_moved",
}

# `rewrite.abstain_reason` codes -> their owners' causes (entries 70, 136, 151).
_ABSTAIN_REASON_CAUSE: dict[str, str] = {
    "receipt_floor_failing": "receipt_floor_failing",
    "receipt_incomplete": "receipt_incomplete",
    "receipt_proof_not_passed": "receipt_proof_not_passed",
    "receipt_unfrozen": "receipt_unfrozen",
    "receipt_policy_unestablished": "receipt_policy_unestablished",
    "classification_unavailable": "classification_unavailable",
    "classification_load_failed": "classification_load_failed",
    "classification_invalid_measurement": "classification_invalid_measurement",
    "baseline_order_withheld": "baseline_order_withheld",
    "order_census_unavailable": "order_census_unavailable",
    "unrecorded": "receipt_order_unrecorded",
}


def rewrite_exit_cause(verdict: str, reason: str) -> str:
    """The exit cause of one `verify-rewrite` verdict: each ABSTAIN takes its own cause's owner (entry
    151), and an ABSTAIN no `abstain_reason` code decided is ``abstain_unresolved_residual``. A verdict
    this version does not know is ``rewrite_unknown_verdict``: a bug, never a pass."""
    if verdict == "ABSTAIN":
        return _ABSTAIN_REASON_CAUSE.get(reason, "abstain_unresolved_residual")
    return _REWRITE_VERDICT_CAUSE.get(verdict, "rewrite_unknown_verdict")


class Refusal(SystemExit):
    """A refusal that leaves the process with its TABLE code and its message (B-exit).

    ``raise SystemExit("detective: …")`` exits 1 whatever the cause, so a usage error or a target that
    does not exist read as a measured gap. This carries the cause, takes its code from the table, and
    keeps the message (``str``) for `main` to print. A `SystemExit`, so every caller that already lets
    one pass (or catches it) is unchanged.
    """

    def __init__(self, message: str, cause: str):
        super().__init__(exit_code([cause]))
        self.message = message
        self.cause = cause

    def __str__(self) -> str:
        return self.message
