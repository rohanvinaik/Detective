# Proposal

## Why

A warrant audit classified every declared decision in Detective and Wesker (399 decisions, 176 ledger entries in
[`LEDGER.md`](LEDGER.md)) against the founder's theory: KNOWABILITY, NEGATIVE_SPECIFICATION, COMMUNICATING_DETERMINISM
and DETERMINISTIC_SICP.

Most decisions are correct. The rest fall into two groups:
- **Incorrect:** a state the theory does not establish, or two states sharing one sign.
- **Not built to the thesis:** a fact declared where the system could observe it. Examples are the cache key, routing
  by name, module identity, wall-clock bounds, and the control in the state the last mutant left.

The founder's method (2026-11-13) is to audit first, then build it right once, as one complete system, with no
stopgaps, deprecations or partial fixes along the way.

## What Changes

[`design.md`](design.md) is the plan. It has 27 build items on four shared substrates, plus one conditional item.

**The substrates:**
1. One owned execution observation: steps, CPU time, environment reads, effects and footprint, from the same execution
   whose outcome admits them.
2. One owned-process primitive: authored state at entry, a disposable write root, children reaped, the run's memory
   cap.
3. One identity-and-universe record: observed module and test identity, regime, plugins, caps, budgets, and an engine
   code digest.
4. One sign derivation: KNOWABILITY §10's three classes kept separate, the crash class, one per-cause exit table, and
   one cross-repository code pairing.

**How items are specified.** Each item quotes its warrant verbatim and names:
- its ledger entries;
- its issues;
- its pure decision;
- its acceptance criterion.

**Ground first.** Findings that were argued but not measured are reproduced first (`design.md` §7), and each has a
conditional home.

## Capabilities

### Modified Capabilities

- Detective's and Wesker's verdict surfaces, exit codes, certificates, cache and routing, per `design.md` §6.

**Signs this build introduces or renames:** listed in `design.md` §4. Each is either an existing code reused, or a new
spelling the founder ruled on 2026-11-14.

## Impact

- **Both repositories.** Built on `main`, one item at a time, in the phase order of `design.md` §5.
- **`complete-paired-repair`.** Superseded where it overlaps. `design.md` §9 gives each of its rows one disposition.
  Rows marked open stay there.
- **Knowability II.** Builds after this, on the corrected baseline, W1 included. Its three contact points were ruled
  on 2026-11-14 (`design.md` §10).
- **No new dependency.** No feature lands default-on without its acceptance measured.
- **Rulings** (`design.md` §11): every ask the plan raised was ruled by the founder on 2026-11-14. New issues are filed
  as each item starts.
