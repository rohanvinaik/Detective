"""Check the plan against the ledger and the issue queue, so both mappings are observed, not declared.

Ledger <-> plan:
- every ledger entry that names a build item (`B-…`) must appear on that item's **Entries:** line in
  `design.md`;
- every entry a row lists should be one the ledger connects to the item.

Plan <-> queue (when the queue is given). The queue (`docs/REPAIR_QUEUE_2026-10-24.json`) owns issue
placement; its sync script keeps it equal to both trackers.
- An open issue whose record lists a build item must appear on that item's **Issues:** line.
- An open issue a row lists must have that item in its record's `build_items`.
- A closed issue named on a row is reported, not failed.

Usage, from this change's directory:

    python3 crosscheck.py LEDGER.md design.md
    python3 crosscheck.py LEDGER.md design.md ../../../docs/REPAIR_QUEUE_2026-10-24.json

Exit codes (COMMUNICATING_DETERMINISM §4):
- `0`: every reference agrees;
- `1`: a ledger entry names an item whose row omits it; a ledger item has no row; or the plan and the queue
  disagree about an open issue;
- `2`: the arguments are wrong.

A row listing an entry the ledger does not tag is printed but not failed: the ledger's build list, above the
entries, cites some entries without tagging them in the entry itself.
"""

from __future__ import annotations

import json
import pathlib
import re
import sys

# Items merged during the audit: the ledger's older tag -> the item that carries it now.
MERGED = {"B-count": "B-effort", "B-crashclass": "B-classes"}
TAG = re.compile(r"\bB-[a-z][a-z-]*[a-z]\b")
ENTRY_NUMBER = re.compile(r"(?<![§\d.#])\b(\d{1,3})\b")
ISSUE = re.compile(r"\b([DW])#(\d+)\b")
REPO = {"D": "Detective", "W": "Wesker"}
ROW = re.compile(r"\*\*(B-[a-z-]+):.*?\*\*(.*?)(?=\n\*\*B-|\n### |\n---|\Z)", re.S)


def ledger_tags(text: str) -> dict[int, set[str]]:
    """Entry number -> the build items its text names."""
    parts = re.split(r"(?m)^## (\d+)\. ", text)
    out: dict[int, set[str]] = {}
    for i in range(1, len(parts), 2):
        tags: list[str] = TAG.findall(parts[i + 1])
        out[int(parts[i])] = {MERGED.get(t, t) for t in tags}
    return out


def _line(body: str, label: str) -> str:
    """The text of a row's **label:** line, continuation lines included."""
    found = re.search(r"\*\*" + label + r":\*\*\s*(.*?)(?=\n- \*\*|\n\n|\Z)", body, re.S)
    return found.group(1) if found else ""


def plan_rows(text: str) -> dict[str, set[int]]:
    """Build item -> the entry numbers on its **Entries:** line."""
    return {
        m.group(1): {int(n) for n in ENTRY_NUMBER.findall(_line(m.group(2), "Entries"))}
        for m in ROW.finditer(text)
    }


def plan_issues(text: str) -> dict[str, set[tuple[str, int]]]:
    """Build item -> the issues on its **Issues:** line."""
    return {
        m.group(1): {(REPO[r], int(n)) for r, n in ISSUE.findall(_line(m.group(2), "Issues"))}
        for m in ROW.finditer(text)
    }


def queue_check(plan_text: str, queue_path: str) -> int:
    """Compare the plan's Issues lines with the queue's build_items; return the number of disagreements."""
    records = json.loads(pathlib.Path(queue_path).read_text(encoding="utf-8"))["issues"]
    state = {(r["repository"], r["number"]): r.get("latest_state", "") for r in records}
    queued = {
        (r["repository"], r["number"], item)
        for r in records
        if r.get("latest_state") == "open"
        for item in r.get("build_items") or []
    }
    rows = plan_issues(plan_text)
    listed = {(repo, n, item) for item, issues in rows.items() for repo, n in issues}
    open_listed = {t for t in listed if state.get(t[:2]) == "open"}
    unknown = sorted(t for t in listed if t[:2] not in state)
    closed = sorted(t for t in listed if state.get(t[:2]) == "closed")
    not_in_plan = sorted(queued - open_listed)
    not_in_queue = sorted(open_listed - queued)
    unplaced = sorted(
        (r["repository"], r["number"])
        for r in records
        if r.get("latest_state") == "open" and "build_disposition" not in r
    )
    print(f"queue: {sum(1 for s in state.values() if s == 'open')} open issues")
    for heading, rows_ in (
        ("Open issue whose record names an item, missing from that item's Issues line:", not_in_plan),
        ("Open issue on an Issues line, without that item in its record's build_items:", not_in_queue),
        ("Issue on an Issues line that the queue does not hold:", unknown),
    ):
        print(heading, "none" if not rows_ else "")
        for repo, n, item in rows_:
            print(f"  {repo}#{n} {item}")
    print("Open issue with no build_disposition:", ", ".join(f"{r}#{n}" for r, n in unplaced) or "none")
    print(
        "Closed issue named on an Issues line (informational):",
        ", ".join(f"{r}#{n} {i}" for r, n, i in closed) or "none",
    )
    return len(not_in_plan) + len(not_in_queue) + len(unknown) + len(unplaced)


def main(ledger_path: str, plan_path: str, queue_path: str | None = None) -> int:
    plan_text = pathlib.Path(plan_path).read_text(encoding="utf-8")
    ledger = ledger_tags(pathlib.Path(ledger_path).read_text(encoding="utf-8"))
    plan = plan_rows(plan_text)
    ledger_pairs = {(n, t) for n, tags in ledger.items() for t in tags}
    plan_pairs = {(n, t) for t, numbers in plan.items() for n in numbers}
    missing = sorted(ledger_pairs - plan_pairs)
    unrowed = sorted({t for _, t in ledger_pairs} - set(plan))
    extra = sorted(plan_pairs - ledger_pairs, key=lambda pair: (pair[1], pair[0]))

    print(f"ledger entries: {len(ledger)} (max {max(ledger)}); plan rows: {len(plan)}")
    print("In the ledger but missing from the item's row:", "none" if not missing else "")
    for n, t in missing:
        print(f"  {n:>3} {t}")
    print("Ledger items with no plan row:", ", ".join(unrowed) or "none")
    print("Listed in a row, not tagged in the entry itself (informational):")
    for n, t in extra:
        print(f"  {n:>3} {t}")
    disagreements = queue_check(plan_text, queue_path) if queue_path else 0
    return 1 if missing or unrowed or disagreements else 0


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        print(__doc__)
        sys.exit(2)
    sys.exit(main(*sys.argv[1:]))
