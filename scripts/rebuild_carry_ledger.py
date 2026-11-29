#!/usr/bin/env python3
"""Rebuild CARRY.md's ledger table from carry.d fragments.

Each PR adds one file under carry.d/ and does not edit the table.
CI runs this after a fragment lands on force/carry.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

BEGIN = "<!-- carry-ledger:begin -->"
END = "<!-- carry-ledger:end -->"
GENERATED = (
    "<!-- Generated from carry.d/*.md by scripts/rebuild_carry_ledger.py. "
    "Do not edit these rows. Add a fragment instead. -->"
)
HEADER = "| Commit | What | Notes |"
SEPARATOR = "|--------|------|-------|"
ROW_RE = re.compile(r"^\| ([0-9a-f]{7,40}) \|")
ORDER_RE = re.compile(r"<!--\s*order:\s*(\d+)\s*-->")
OLD_HINT = "Add new rows here before pushing a carry."
NEW_HINT = (
    "Add one new file `carry.d/<card-or-branch>.md` with this PR's row. "
    "Do not edit the table above, and do not edit another PR's fragment. "
    "CI rebuilds the table on force/carry after the fragment merges."
)
UNORDERED = 10**9
NO_TIME = 10**12


def repo_root(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).resolve()
    return Path(__file__).resolve().parent.parent


def _git(root: Path, *args: str) -> str:
    try:
        out = subprocess.run(
            ["git", "-C", str(root), *args],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "").strip()
        raise SystemExit(f"git {' '.join(args)} failed: {detail}") from exc
    return out.stdout


def cells(line: str) -> tuple[str, str, str]:
    parts = [part.strip() for part in line.strip().strip("|").split("|")]
    if len(parts) != 3:
        raise SystemExit(f"ledger row does not have 3 cells: {line}")
    if not ROW_RE.match(line.strip()):
        raise SystemExit(f"ledger row has no commit sha: {line}")
    return parts[0], parts[1], parts[2]


def parse_fragment(path: Path) -> list[dict[str, object]]:
    order: int | None = None
    rows: list[dict[str, object]] = []
    index = 0
    for raw in path.read_text(encoding="utf-8").splitlines():
        match = ORDER_RE.search(raw)
        if match:
            order = int(match.group(1))
            continue
        line = raw.strip()
        if not line.startswith("|") or "---" in line or line.startswith(HEADER):
            continue
        if not ROW_RE.match(line):
            continue
        cells(line)
        rows.append({"line": line, "order": order, "index": index, "path": path})
        index += 1
    return rows


def git_time(root: Path, path: Path) -> int | None:
    rel = path.relative_to(root).as_posix()
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "log", "-1", "--format=%ct", "--", rel],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError:
        return None
    text = out.stdout.strip()
    if not text:
        return None
    return int(text)


def load_rows(root: Path) -> list[dict[str, object]]:
    folder = root / "carry.d"
    if not folder.is_dir():
        raise SystemExit(f"missing {folder}")
    rows: list[dict[str, object]] = []
    seen: dict[str, Path] = {}
    for path in sorted(folder.glob("*.md")):
        if path.name.lower() == "readme.md":
            continue
        parsed = parse_fragment(path)
        if not parsed:
            raise SystemExit(f"{path} has no ledger row")
        when = git_time(root, path)
        for row in parsed:
            sha = str(row["line"]).split("|")[1].strip()
            prior = seen.get(sha)
            if prior is not None:
                raise SystemExit(f"commit {sha} is in {prior} and {path}")
            seen[sha] = path
            row["git_time"] = when
            rows.append(row)
    return rows


def sort_key(row: dict[str, object]) -> tuple[int, int, str, int]:
    order = row["order"]
    when = row["git_time"]
    path = row["path"]
    assert isinstance(path, Path)
    return (
        order if isinstance(order, int) else UNORDERED,
        when if isinstance(when, int) else NO_TIME,
        path.name,
        int(row["index"]),  # type: ignore[arg-type]
    )


def render(rows: list[dict[str, object]]) -> str:
    lines = [GENERATED, HEADER, SEPARATOR]
    lines.extend(str(row["line"]) for row in sorted(rows, key=sort_key))
    return "\n".join(lines) + "\n"


def splice(text: str, block: str) -> str:
    if BEGIN not in text or END not in text:
        raise SystemExit(
            "CARRY.md is missing the carry-ledger markers. Run --migrate once."
        )
    if text.count(BEGIN) != 1 or text.count(END) != 1:
        raise SystemExit("CARRY.md must contain each carry-ledger marker once")
    pre, rest = text.split(BEGIN, 1)
    _old, post = rest.split(END, 1)
    if not block.endswith("\n"):
        block += "\n"
    return f"{pre}{BEGIN}\n{block}{END}{post}"


def between(text: str) -> str:
    if BEGIN not in text or END not in text:
        return ""
    return text.split(BEGIN, 1)[1].split(END, 1)[0]


def read_carry(root: Path) -> str:
    path = root / "CARRY.md"
    if not path.is_file():
        raise SystemExit(f"missing {path}")
    return path.read_text(encoding="utf-8")


def write_carry(root: Path, text: str) -> None:
    (root / "CARRY.md").write_text(text, encoding="utf-8", newline="\n")


def cmd_write(root: Path) -> int:
    updated = splice(read_carry(root), render(load_rows(root)))
    write_carry(root, updated)
    return 0


def cmd_check(root: Path) -> int:
    text = read_carry(root).replace("\r\n", "\n")
    updated = splice(text, render(load_rows(root))).replace("\r\n", "\n")
    if updated != text:
        print("CARRY.md does not match carry.d. Run --write.", file=sys.stderr)
        return 1
    print("CARRY.md matches carry.d")
    return 0


def _row_sha(row: dict[str, object]) -> str:
    return str(row["line"]).split("|")[1].strip()


def cmd_check_pr(root: Path) -> int:
    """Pass when the table is a lagging subset of the fragments.

    A pull request adds a fragment and leaves the generated table alone.
    Extra fragments are expected. A table SHA missing from every fragment,
    or a table whose rows are out of rebuild order, fails.
    """
    rows = load_rows(root)
    text = read_carry(root).replace("\r\n", "\n")
    if BEGIN not in text or END not in text:
        print("CARRY.md has no ledger markers", file=sys.stderr)
        return 1
    found: list[str] = []
    for line in between(text).splitlines():
        match = ROW_RE.match(line.strip())
        if match:
            found.append(match.group(1))
    present = set(found)
    expected = [
        _row_sha(row)
        for row in sorted(rows, key=sort_key)
        if _row_sha(row) in present
    ]
    if found != expected:
        print(
            "CARRY.md table is not a lagging subset of carry.d",
            file=sys.stderr,
        )
        return 1
    print("ledger table may lag new fragments")
    return 0


def table_rows(text: str) -> list[str]:
    lines = text.splitlines()
    start = None
    for index, line in enumerate(lines):
        if line.strip() == HEADER:
            start = index
            break
    if start is None:
        raise SystemExit("CARRY.md has no current-carries table")
    rows: list[str] = []
    for line in lines[start + 1 :]:
        stripped = line.strip()
        if not stripped.startswith("|"):
            break
        if stripped == SEPARATOR or stripped.startswith("|---"):
            continue
        if ROW_RE.match(stripped):
            cells(stripped)
            rows.append(stripped)
    if not rows:
        raise SystemExit("current-carries table has no rows")
    return rows


def wrap_markers(text: str) -> str:
    if BEGIN in text and END in text:
        return text
    lines = text.splitlines(keepends=True)
    start = None
    for index, line in enumerate(lines):
        if line.strip() == HEADER:
            start = index
            break
    if start is None:
        raise SystemExit("CARRY.md has no current-carries table")
    end = start + 1
    while end < len(lines) and lines[end].lstrip().startswith("|"):
        end += 1
    block = f"{BEGIN}\n{END}\n"
    return "".join(lines[:start]) + block + "".join(lines[end:])


def cmd_migrate(root: Path) -> int:
    text = read_carry(root)
    if BEGIN in text and END in text:
        source = [
            line.strip()
            for line in between(text).splitlines()
            if ROW_RE.match(line.strip())
        ]
    else:
        source = table_rows(text)
    folder = root / "carry.d"
    folder.mkdir(exist_ok=True)
    owned: set[str] = set()
    for path in folder.glob("*.md"):
        if path.name.lower() == "readme.md":
            continue
        for row in parse_fragment(path):
            owned.add(str(row["line"]).split("|")[1].strip())
    created = 0
    for index, line in enumerate(source, start=1):
        sha = line.split("|")[1].strip()
        if sha in owned:
            continue
        dest = folder / f"{sha}.md"
        if dest.exists():
            raise SystemExit(f"{dest} exists but does not contain {sha}")
        body = f"<!-- order: {index} -->\n{line}\n"
        dest.write_text(body, encoding="utf-8", newline="\n")
        created += 1
        owned.add(sha)
    text = wrap_markers(read_carry(root).replace(OLD_HINT, NEW_HINT))
    write_carry(root, text)
    cmd_write(root)
    print(f"migrated {created} fragment(s)")
    return 0


def cmd_reject(root: Path, base_ref: str) -> int:
    merge_base = _git(root, "merge-base", base_ref, "HEAD").strip()
    base = _git(root, "show", f"{merge_base}:CARRY.md")
    if BEGIN not in base:
        print("base has no generated ledger; hand-edit guard skipped")
        return 0
    head = read_carry(root).replace("\r\n", "\n")
    if between(base.replace("\r\n", "\n")) != between(head):
        print(
            "CARRY.md's generated table changed. "
            "Add a fragment at carry.d/<card-or-branch>.md "
            "and do not edit the table. CI rebuilds it after merge.",
            file=sys.stderr,
        )
        return 1
    print("generated ledger table was not hand-edited")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Rebuild CARRY.md from carry.d fragments."
    )
    parser.add_argument("--root", default=None)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--check-pr", action="store_true")
    parser.add_argument("--migrate", action="store_true")
    parser.add_argument("--reject-hand-edit", metavar="BASE")
    args = parser.parse_args(argv)
    modes = [
        args.write,
        args.check,
        args.check_pr,
        args.migrate,
        bool(args.reject_hand_edit),
    ]
    if sum(bool(mode) for mode in modes) > 1:
        parser.error("pick one mode")
    root = repo_root(args.root)
    if args.write:
        return cmd_write(root)
    if args.migrate:
        return cmd_migrate(root)
    if args.reject_hand_edit:
        return cmd_reject(root, args.reject_hand_edit)
    if args.check_pr:
        return cmd_check_pr(root)
    return cmd_check(root)


if __name__ == "__main__":
    raise SystemExit(main())
