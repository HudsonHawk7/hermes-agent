#!/usr/bin/env python3
"""Fail when a ``config.yaml`` is written by anything but the comment-preserving writer.

Every writer of ``~/.hermes/config.yaml`` (and ``profiles/*/config.yaml``) must go through
``hermes_cli.config.atomic_config_write`` (safe) or ``atomic_config_replace`` (explicit full-state)
→ ``utils.atomic_roundtrip_yaml_save`` (ruamel
round-trip). A PyYAML dump (``yaml.dump`` / ``yaml.safe_dump`` / ``utils.atomic_yaml_write``)
of a config path re-serialises the parsed dict and destroys every user comment — the #92554
class, which regressed several times because each new writer picked the plain dumper again.

Flags, in the scanned trees:

* a call to ``atomic_yaml_write`` / ``yaml.dump`` / ``yaml.safe_dump`` / ``safe_dump`` whose
  first argument names a config path (``config_path``, ``cfg_path``, ``config.yaml``,
  ``get_config_path()``, ``_active_config_path()``, ``live_path``);
* ``<config path>.write_text(... dump(...) ...)``;
* any ``yaml.dump`` / ``yaml.safe_dump`` / ``atomic_yaml_write`` call inside ``hermes_cli/config.py``
  or ``hermes_cli/config_*.py`` (the config system has exactly one on-disk primitive).

Suppress a true false positive with ``# config-writer: ok — <why>`` on the call's line.

``scripts/config_yaml_writers_baseline.json`` grandfathers the findings the tree already has,
counted per file and per rule, so a whole-tree run (which is what the pre-push hook escalates
to on a large merge) fails only on new ones. Regenerate it with ``--write-baseline``; never
hand-edit. ``--no-baseline`` reports every finding, ``--strict-baseline`` also fails when the
list overstates the tree.

Usage: python3 scripts/check_config_yaml_writers.py [paths...] [--write-baseline] [--no-baseline]
"""
from __future__ import annotations

import argparse
import ast
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(ROOT))
from hermes_agent.compat.paths import current_path, original_path

from scripts import check_baseline

BASELINE_PATH = ROOT / "scripts" / "config_yaml_writers_baseline.json"
DEFAULT_TREES = ("hermes_cli", "agent", "gateway", "tui_gateway", "cron", "plugins", "tools", "browser", "speech", "approval", "bots", "terminal_backends", "cli.py", "utils")
# The config writer module and the on-disk primitive it wraps.
ALLOWED_FILES = {ROOT / current_path("utils/files.py")}
DUMPERS = {"atomic_yaml_write", "safe_dump", "dump"}
CONFIG_PATH_RE = re.compile(
    r"config_path|cfg_path|config\.yaml|get_config_path\(\)|_active_config_path\(\)|\blive_path\b")
_CONFIG_PATH_NEEDLES = ("config_path", "cfg_path", "config.yaml", "live_path")
CONFIG_MODULE_RE = re.compile(r"^hermes_cli/config(_[a-z_]+)?\.py$")
SUPPRESS = "# config-writer: ok"


def _may_contain_config_write(src: str, in_config_module: bool) -> bool:
    haystack = src if src.isascii() else unicodedata.normalize("NFKD", src)
    if "dump" not in haystack and "atomic_yaml_write" not in haystack:
        return False
    return in_config_module or any(needle in haystack for needle in _CONFIG_PATH_NEEDLES)


def _func_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    return None


def _is_yaml_dump(call: ast.Call, src: str) -> bool:
    name = _func_name(call.func)
    if name == "atomic_yaml_write":
        return True
    if name in ("safe_dump", "dump"):
        # ``yaml.dump`` / ``yaml.safe_dump`` / ``yaml_rt.dump``; plain ``json.dump`` is not YAML.
        receiver = ast.get_source_segment(src, call.func.value) if isinstance(call.func, ast.Attribute) else ""
        return "yaml" in (receiver or "").lower() or name == "safe_dump"
    return False


Finding = tuple[str, int, str, str]  # (repo-relative path, line, rule, message)


def scan_file(path: Path, *, src: str | None = None, tree: ast.Module | None = None) -> list[Finding]:
    if src is None:
        src = path.read_text(encoding="utf-8-sig")
    rel = path.relative_to(ROOT).as_posix()
    in_config_module = bool(CONFIG_MODULE_RE.match(original_path(rel)))
    if not _may_contain_config_write(src, in_config_module):
        return []
    if tree is None:
        try:
            tree = ast.parse(src)
        except SyntaxError:
            return []
    lines = src.splitlines()
    findings: list[Finding] = []

    def flag(node: ast.Call, why: str, rule: str) -> None:
        line = lines[node.lineno - 1]
        if SUPPRESS in line:
            return
        findings.append(
            (rel, node.lineno, rule,
             f"{rel}:{node.lineno}: {why} — route it through the hermes_cli.config writer seam"))

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if _is_yaml_dump(node, src):
            if in_config_module:
                flag(node, "PyYAML dump inside the config system", "config-module-dump")
                continue
            first = ast.get_source_segment(src, node.args[0]) if node.args else ""
            if first and CONFIG_PATH_RE.search(first):
                flag(node, f"PyYAML dump of a config path ({first})", "dump-of-config-path")
        elif _func_name(node.func) == "write_text" and isinstance(node.func, ast.Attribute):
            receiver = ast.get_source_segment(src, node.func.value) or ""
            body = ast.get_source_segment(src, node) or ""
            if CONFIG_PATH_RE.search(receiver) and "dump(" in body:
                flag(node, f"write_text of a YAML dump onto a config path ({receiver})", "write_text-of-dump")
    return findings


def _scan_targets(argv: list[str] | None) -> tuple[list[Path], str | None]:
    """(files to scan, error). A target that moved is an error, never a silent skip."""
    targets = [ROOT / a for a in (argv or [])] or [ROOT / current_path(t) for t in DEFAULT_TREES]
    files: list[Path] = []
    for t in targets:
        if t.is_dir():
            files.extend(p for p in t.rglob("*.py") if "node_modules" not in p.parts)
        elif t.suffix == ".py" and t.exists():
            files.append(t)
        elif not t.exists():
            return [], f"{t} does not exist: a scan target that moved would be skipped in silence"
    return files, None


def _findings(files: list[Path], *, read_text=None, parse_ast=None) -> list[Finding]:
    findings: list[Finding] = []
    for f in sorted(set(files)):
        if f.resolve() in ALLOWED_FILES:
            continue
        src = read_text(f) if read_text is not None else f.read_text(encoding="utf-8-sig")
        rel = f.relative_to(ROOT).as_posix()
        in_config_module = bool(CONFIG_MODULE_RE.match(original_path(rel)))
        if not _may_contain_config_write(src, in_config_module):
            continue
        tree = parse_ast(f) if parse_ast is not None else None
        findings.extend(scan_file(f, src=src, tree=tree))
    return findings


def run_check(
    argv: list[str] | None = None,
    *,
    read_text=None,
    parse_ast=None,
    baseline: dict[tuple[str, str], int] | None = None,
    strict_baseline: bool = False,
) -> tuple[int, str]:
    files, error = _scan_targets(argv)
    if error:
        return 2, error
    if baseline is None:
        try:
            # A tree without a list judges every finding; a list that exists must be readable.
            baseline = check_baseline.read(BASELINE_PATH) if BASELINE_PATH.is_file() else {}
        except check_baseline.BaselineError as exc:
            return 2, f"check_config_yaml_writers: {exc}"
    findings = _findings(files, read_text=read_text, parse_ast=parse_ast)
    counts = check_baseline.tally((rel, rule) for rel, _, rule, _ in findings)
    rc, regressed, advisories = check_baseline.judge(
        counts, baseline, strict_baseline=strict_baseline, tool="check_config_yaml_writers")
    grandfathered = sum(min(count, baseline.get(key, 0)) for key, count in counts.items())
    if not regressed:
        suffix = f"; {grandfathered} grandfathered by {BASELINE_PATH.name}" if grandfathered else ""
        return rc, "\n".join([*advisories, f"check_config_yaml_writers: OK ({len(files)} files{suffix})"])
    beyond = sum(now - allowed for _, _, now, allowed in regressed)
    over = {(rel, rule) for rel, rule, _, _ in regressed}
    lines = [*advisories, "config.yaml must only be written through the comment-preserving writer:"]
    lines.extend(f"  {text}" for rel, _, rule, text in findings if (rel, rule) in over)
    lines.append(f"\n✗ {beyond} finding(s) beyond {BASELINE_PATH.name} ({grandfathered} grandfathered).")
    return 1, "\n".join(lines)


def write_baseline(path: Path) -> int:
    """Regenerate *path* from the whole tree; the only supported way to change the list."""
    files, error = _scan_targets(None)
    if error:
        print(f"check_config_yaml_writers: {error}", file=sys.stderr)
        return 2
    findings = _findings(files)
    counts = check_baseline.tally((rel, rule) for rel, _, rule, _ in findings)
    written = check_baseline.write(
        path, command="scripts/check_config_yaml_writers.py --write-baseline", counts=counts)
    print(f"check_config_yaml_writers: wrote {path} — {written} finding(s) grandfathered across "
          f"{len(counts)} file/rule pair(s) in {len(files)} file(s) scanned.")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("paths", nargs="*", help="files or directories to scan (default: the production trees)")
    check_baseline.add_arguments(ap, default_path=BASELINE_PATH)
    args = ap.parse_args(argv)
    if args.write_baseline:
        return write_baseline(args.baseline or BASELINE_PATH)
    baseline_path = args.baseline or BASELINE_PATH
    if args.no_baseline:
        baseline: dict[tuple[str, str], int] = {}
    elif baseline_path.is_file() or args.baseline:
        try:
            baseline = check_baseline.read(baseline_path)
        except check_baseline.BaselineError as exc:
            print(f"check_config_yaml_writers: {exc}", file=sys.stderr)
            return 2
    else:
        baseline = {}
    rc, output = run_check(args.paths, baseline=baseline, strict_baseline=args.strict_baseline)
    print(output, file=sys.stderr if rc != 0 else sys.stdout)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
