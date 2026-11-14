"""Inventory every declared pure decision in Detective and Wesker, with the codes it can return and the
commit that introduced it. Read-only over both repositories. Uses Detective's own predicate for what
counts as a declared decision (`consumption.declares_pinned_decision`), not a new one.

Output: one TSV row per decision — introduced date, introducing commit and subject, repo, module.function,
path:line, and the string codes its `return` statements can produce (module-level str constants resolved).
"""

from __future__ import annotations

import ast
import csv
import pathlib
import subprocess
import sys

# This file sits at <Detective>/openspec/changes/build-to-the-thesis/; Wesker is Detective's sibling.
DETECTIVE_ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(DETECTIVE_ROOT))
from Detective.consumption import declares_pinned_decision  # noqa: E402

REPOS = {
    "Detective": DETECTIVE_ROOT,
    "Wesker": DETECTIVE_ROOT.parent / "Wesker",
}


def module_str_constants(tree: ast.Module) -> dict[str, str]:
    out: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            value = node.value
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                for t in targets:
                    if isinstance(t, ast.Name):
                        out[t.id] = value.value
    return out


def returned_codes(fn: ast.FunctionDef, consts: dict[str, str]) -> list[str]:
    codes: list[str] = []

    def collect(expr: ast.expr | None) -> None:
        if expr is None:
            return
        if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
            codes.append(expr.value)
        elif isinstance(expr, ast.Name) and expr.id in consts:
            codes.append(consts[expr.id])
        elif isinstance(expr, ast.IfExp):
            collect(expr.body)
            collect(expr.orelse)
        elif isinstance(expr, ast.Tuple) and expr.elts:
            collect(expr.elts[0])
        elif isinstance(expr, ast.JoinedStr):
            codes.append("<f-string>")

    for node in ast.walk(fn):
        if isinstance(node, ast.Return):
            collect(node.value)
    seen: list[str] = []
    for c in codes:
        if c not in seen:
            seen.append(c)
    return seen


def introduced(repo: pathlib.Path, rel: str, name: str) -> tuple[str, str, str]:
    out = (
        subprocess.run(
            ["git", "-C", str(repo), "log", "--format=%aI\t%h\t%s", "-S", f"def {name}(", "--", rel],
            capture_output=True,
            text=True,
            check=False,
        )
        .stdout.strip()
        .splitlines()
    )
    if not out:
        return ("?", "?", "?")
    date, sha, subject = out[-1].split("\t", 2)
    return (date, sha, subject)


def main() -> None:
    rows = []
    for repo_name, repo in REPOS.items():
        pkg = repo / repo_name
        for path in sorted(pkg.rglob("*.py")):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (SyntaxError, UnicodeDecodeError):
                continue
            consts = module_str_constants(tree)
            for node in tree.body:
                if isinstance(node, ast.FunctionDef) and declares_pinned_decision(
                    ast.get_docstring(node) or ""
                ):
                    rel = str(path.relative_to(repo))
                    date, sha, subject = introduced(repo, rel, node.name)
                    rows.append(
                        [
                            date,
                            sha,
                            subject[:110],
                            repo_name,
                            f"{path.stem}.{node.name}",
                            f"{rel}:{node.lineno}",
                            " | ".join(returned_codes(node, consts)),
                        ]
                    )
    rows.sort(key=lambda r: r[0], reverse=True)
    out = pathlib.Path(__file__).with_name("inventory_decisions.tsv")
    with out.open("w", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(["introduced", "commit", "subject", "repo", "decision", "where", "codes"])
        w.writerows(rows)
    print(f"{len(rows)} declared decisions -> {out}")


if __name__ == "__main__":
    main()
