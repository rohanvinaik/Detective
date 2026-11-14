"""Check the ledger against the plan, so the mapping between them is observed, not declared.

Every ledger entry that names a build item (`B-…`) must appear in that item's **Entries:** line in
`design.md`, and every entry a plan row lists should be one the ledger connects to the item.

Usage, from this change's directory:

    python3 crosscheck.py LEDGER.md design.md

Exit codes (COMMUNICATING_DETERMINISM §4):
- `0`: every ledger reference is in its row;
- `1`: a ledger entry names an item whose row omits it, or a ledger item has no row.

The reverse direction (a row listing an entry the ledger does not tag) is printed but not failed. The
ledger's build list, which sits above the entries, cites some entries without tagging them in the entry
itself.
"""

from __future__ import annotations

import pathlib
import re
import sys

# Items merged during the audit: the ledger's older tag -> the item that carries it now.
MERGED = {"B-count": "B-effort", "B-crashclass": "B-classes"}
TAG = re.compile(r"\bB-[a-z][a-z-]*[a-z]\b")
ENTRY_NUMBER = re.compile(r"(?<![§\d.])\b(\d{1,3})\b")


def ledger_tags(text: str) -> dict[int, set[str]]:
    """Entry number -> the build items its text names."""
    parts = re.split(r"(?m)^## (\d+)\. ", text)
    out: dict[int, set[str]] = {}
    for i in range(1, len(parts), 2):
        tags: list[str] = TAG.findall(parts[i + 1])
        out[int(parts[i])] = {MERGED.get(t, t) for t in tags}
    return out


def plan_rows(text: str) -> dict[str, set[int]]:
    """Build item -> the entry numbers on its **Entries:** line."""
    rows: dict[str, set[int]] = {}
    pattern = re.compile(r"\*\*(B-[a-z-]+):.*?\*\*(.*?)(?=\n\*\*B-|\n### |\n---|\Z)", re.S)
    for match in pattern.finditer(text):
        entries = re.search(r"\*\*Entries:\*\*\s*([^\n]*)", match.group(2))
        numbers = {int(n) for n in ENTRY_NUMBER.findall(entries.group(1))} if entries else set()
        rows[match.group(1)] = numbers
    return rows


def main(ledger_path: str, plan_path: str) -> int:
    ledger = ledger_tags(pathlib.Path(ledger_path).read_text(encoding="utf-8"))
    plan = plan_rows(pathlib.Path(plan_path).read_text(encoding="utf-8"))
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
    return 1 if missing or unrowed else 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2]))
