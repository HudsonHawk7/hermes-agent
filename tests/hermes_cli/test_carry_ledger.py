"""Per-PR carry fragments merge cleanly; the shared ledger does not.

Two open PRs that both append a row to CARRY.md conflict. Two PRs that
each add their own file under carry.d/ do not. The rebuild script turns
those files back into the readable table.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "rebuild_carry_ledger.py"
BEGIN = "<!-- carry-ledger:begin -->"
END = "<!-- carry-ledger:end -->"

SEED = f"""\
# policy

{BEGIN}
| Commit | What | Notes |
|--------|------|-------|
{END}

Add a fragment, not a row.
"""

LEGACY = """\
# policy

## Current carries

| Commit | What | Notes |
|--------|------|-------|
| aaaaaaaaaaa | what a | note a |
| bbbbbbbbbbb | what b | note b |

Add new rows here before pushing a carry.
"""


def _run(
    root: Path,
    *args: str,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(args),
        cwd=root,
        check=check,
        capture_output=True,
        text=True,
    )


def _init(root: Path, carry: str = SEED) -> None:
    root.mkdir()
    _run(root, "git", "init", "-b", "main")
    _run(root, "git", "config", "user.email", "carry-test@example.com")
    _run(root, "git", "config", "user.name", "carry-test")
    _run(root, "git", "config", "commit.gpgsign", "false")
    _run(root, "git", "config", "core.autocrlf", "false")
    (root / "CARRY.md").write_text(carry, encoding="utf-8", newline="\n")
    _run(root, "git", "add", "CARRY.md")
    _run(root, "git", "commit", "-m", "seed")


def _commit_fragment(root: Path, name: str, sha: str, what: str) -> None:
    folder = root / "carry.d"
    folder.mkdir(exist_ok=True)
    line = f"| {sha} | {what} | notes for {name} |\n"
    (folder / name).write_text(line, encoding="utf-8", newline="\n")
    _run(root, "git", "add", f"carry.d/{name}")
    _run(root, "git", "commit", "-m", f"add {name}")


def _commit_at(root: Path, rel: str, message: str, stamp: int) -> None:
    """Commit one path at a distinct second so git-time sort is stable."""
    _run(root, "git", "add", rel)
    env = os.environ.copy()
    when = f"{stamp} +0000"
    env["GIT_AUTHOR_DATE"] = when
    env["GIT_COMMITTER_DATE"] = when
    ran = subprocess.run(
        ["git", "commit", "-m", message],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr


def _script(*args: str) -> subprocess.CompletedProcess[str]:
    assert SCRIPT.is_file(), f"missing rebuild script: {SCRIPT}"
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        check=False,
        capture_output=True,
        text=True,
    )


def test_shared_ledger_file_conflicts(tmp_path: Path) -> None:
    """The bug: two branches appending a row to CARRY.md cannot merge."""
    root = tmp_path / "shared"
    _init(root)
    _run(root, "git", "checkout", "-b", "left")
    text = (root / "CARRY.md").read_text(encoding="utf-8")
    text = text.replace(
        "|--------|------|-------|\n",
        "|--------|------|-------|\n| aaaaaaaaaaa | left | left |\n",
        1,
    )
    (root / "CARRY.md").write_text(text, encoding="utf-8", newline="\n")
    _run(root, "git", "add", "CARRY.md")
    _run(root, "git", "commit", "-m", "left row")
    _run(root, "git", "checkout", "main")
    _run(root, "git", "checkout", "-b", "right")
    text = (root / "CARRY.md").read_text(encoding="utf-8")
    text = text.replace(
        "|--------|------|-------|\n",
        "|--------|------|-------|\n| bbbbbbbbbbb | right | right |\n",
        1,
    )
    (root / "CARRY.md").write_text(text, encoding="utf-8", newline="\n")
    _run(root, "git", "add", "CARRY.md")
    _run(root, "git", "commit", "-m", "right row")
    merged = _run(root, "git", "merge", "left", "-m", "merge left", check=False)
    combined = merged.stdout + merged.stderr
    assert merged.returncode != 0
    assert "CONFLICT" in combined


def test_two_fragment_branches_merge_and_rebuild(tmp_path: Path) -> None:
    """Two fragment files merge with no conflict, and both rows rebuild."""
    root = tmp_path / "fragments"
    _init(root)
    _run(root, "git", "branch", "branch-a")
    _run(root, "git", "checkout", "-b", "branch-b")
    _commit_fragment(root, "t_bbbb.md", "bbbbbbbbbbb", "from branch b")
    _run(root, "git", "checkout", "branch-a")
    _commit_fragment(root, "t_aaaa.md", "aaaaaaaaaaa", "from branch a")
    merged = _run(root, "git", "merge", "branch-b", "-m", "merge b")
    assert "CONFLICT" not in merged.stdout
    assert (root / "carry.d" / "t_aaaa.md").is_file()
    assert (root / "carry.d" / "t_bbbb.md").is_file()
    rebuilt = _script("--write", "--root", str(root))
    assert rebuilt.returncode == 0, rebuilt.stderr
    ledger = (root / "CARRY.md").read_text(encoding="utf-8")
    assert "aaaaaaaaaaa" in ledger
    assert "bbbbbbbbbbb" in ledger
    assert "<<<<<<<" not in ledger


def test_hand_edit_of_generated_table_is_rejected(tmp_path: Path) -> None:
    root = tmp_path / "guard"
    _init(root)
    _commit_fragment(root, "t_aaaa.md", "aaaaaaaaaaa", "kept")
    wrote = _script("--write", "--root", str(root))
    assert wrote.returncode == 0, wrote.stderr
    _run(root, "git", "add", "CARRY.md", "carry.d/t_aaaa.md")
    _run(root, "git", "commit", "-m", "ledger")
    _run(root, "git", "checkout", "-b", "prose")
    text = (root / "CARRY.md").read_text(encoding="utf-8")
    text = text.replace("Add a fragment, not a row.", "Add a fragment.")
    (root / "CARRY.md").write_text(text, encoding="utf-8", newline="\n")
    _run(root, "git", "add", "CARRY.md")
    _run(root, "git", "commit", "-m", "docs only")
    prose = _script("--reject-hand-edit", "main", "--root", str(root))
    assert prose.returncode == 0, prose.stderr
    _run(root, "git", "checkout", "main")
    _run(root, "git", "checkout", "-b", "hand-edit")
    text = (root / "CARRY.md").read_text(encoding="utf-8")
    text = text.replace("| aaaaaaaaaaa |", "| ccccccccccc |", 1)
    (root / "CARRY.md").write_text(text, encoding="utf-8", newline="\n")
    _run(root, "git", "add", "CARRY.md")
    _run(root, "git", "commit", "-m", "edit the table")
    rejected = _script("--reject-hand-edit", "main", "--root", str(root))
    assert rejected.returncode == 1
    assert "fragment" in (rejected.stdout + rejected.stderr).lower()


def test_guard_skips_when_base_has_no_markers(tmp_path: Path) -> None:
    root = tmp_path / "migrate-pr"
    _init(root, LEGACY)
    _run(root, "git", "checkout", "-b", "split")
    (root / "CARRY.md").write_text(SEED, encoding="utf-8", newline="\n")
    _run(root, "git", "add", "CARRY.md")
    _run(root, "git", "commit", "-m", "introduce markers")
    skipped = _script("--reject-hand-edit", "main", "--root", str(root))
    assert skipped.returncode == 0, skipped.stderr


def test_migrate_splits_the_table_once(tmp_path: Path) -> None:
    root = tmp_path / "legacy"
    _init(root, LEGACY)
    migrated = _script("--migrate", "--root", str(root))
    assert migrated.returncode == 0, migrated.stderr
    folder = root / "carry.d"
    assert (folder / "aaaaaaaaaaa.md").is_file()
    assert (folder / "bbbbbbbbbbb.md").is_file()
    ledger = (root / "CARRY.md").read_text(encoding="utf-8")
    assert BEGIN in ledger and END in ledger
    assert ledger.index("aaaaaaaaaaa") < ledger.index("bbbbbbbbbbb")
    again = _script("--migrate", "--root", str(root))
    assert again.returncode == 0, again.stderr
    names = sorted(path.name for path in folder.glob("*.md"))
    assert names == ["aaaaaaaaaaa.md", "bbbbbbbbbbb.md"]
    checked = _script("--check", "--root", str(root))
    assert checked.returncode == 0, checked.stderr


def test_checked_in_ledger_matches_fragments() -> None:
    """The checked-in table may lag new fragments. It must not invent rows."""
    checked = _script("--check-pr", "--root", str(ROOT))
    assert checked.returncode == 0, checked.stdout + checked.stderr
    ledger = (ROOT / "CARRY.md").read_text(encoding="utf-8")
    assert "force/carry" in ledger
    assert "62a257c2a94" in ledger
    inside = ledger.split(BEGIN, 1)[1].split(END, 1)[0]
    rows = [
        line
        for line in inside.splitlines()
        if line.startswith("| ")
        and not line.startswith("| Commit")
        and "---" not in line
    ]
    fragment_shas: set[str] = set()
    for path in sorted((ROOT / "carry.d").glob("*.md")):
        if path.name.lower() == "readme.md":
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.startswith("| ") or "---" in line:
                continue
            fragment_shas.add(line.split("|")[1].strip())
    assert fragment_shas
    for row in rows:
        assert row.split("|")[1].strip() in fragment_shas
    assert rows[0].startswith("| 8027813a14c |")


def _pr_job_commands(root: Path) -> list[list[str]]:
    """Script lines the Carry ledger pull-request job actually runs."""
    workflow = root / ".github" / "workflows" / "carry-ledger.yml"
    text = workflow.read_text(encoding="utf-8")
    check_job = text.split("  check:", 1)[1].split("  rebuild:", 1)[0]
    assert "--reject-hand-edit" in check_job
    folded = check_job.replace("\\\n", " ")
    commands: list[list[str]] = []
    for line in folded.splitlines():
        if "rebuild_carry_ledger.py" not in line:
            continue
        body = line.split("rebuild_carry_ledger.py", 1)[1]
        quoted = '"origin/${{ github.base_ref }}"'
        body = body.replace(quoted, "main")
        body = body.replace("origin/${{ github.base_ref }}", "main")
        args = body.split()
        strict = " ".join(args).replace("--check-pr", "")
        assert "--check" not in strict, args
        assert "--write" not in args
        commands.append(
            [sys.executable, "scripts/rebuild_carry_ledger.py", *args]
        )
    assert commands, "pull-request job does not run the ledger script"
    return commands


def _assert_push_job_checks_after_write(root: Path) -> None:
    workflow = root / ".github" / "workflows" / "carry-ledger.yml"
    text = workflow.read_text(encoding="utf-8")
    rebuild = text.split("  rebuild:", 1)[1]
    write_at = rebuild.find("--write")
    assert write_at != -1
    strict_at = -1
    for line in rebuild.splitlines():
        if "rebuild_carry_ledger.py" not in line or "--check" not in line:
            continue
        if "--check-pr" in line:
            continue
        strict_at = rebuild.find(line.strip())
        break
    assert strict_at > write_at, "push job must --check after --write"


def test_fragment_only_branch_passes_the_pr_job(tmp_path: Path) -> None:
    """A new fragment with the table left untouched passes the PR job.

    The job is this file's pytest plus the script lines in the pull-request
    job. A hand-edited table still fails that job. Strict --check may fail
    on the lag; the job must not require a rebuilt table.
    """
    if os.environ.get("CARRY_LEDGER_NESTED") == "1":
        return
    root = tmp_path / "pr-job"
    _init(root)
    (root / "CARRY.md").write_text(
        (ROOT / "CARRY.md").read_text(encoding="utf-8"),
        encoding="utf-8",
        newline="\n",
    )
    folder = root / "carry.d"
    folder.mkdir()
    for path in (ROOT / "carry.d").glob("*.md"):
        (folder / path.name).write_text(
            path.read_text(encoding="utf-8"),
            encoding="utf-8",
            newline="\n",
        )
    scripts = root / "scripts"
    scripts.mkdir()
    (scripts / "rebuild_carry_ledger.py").write_text(
        SCRIPT.read_text(encoding="utf-8"),
        encoding="utf-8",
        newline="\n",
    )
    tests = root / "tests" / "hermes_cli"
    tests.mkdir(parents=True)
    (tests / "test_carry_ledger.py").write_text(
        Path(__file__).read_text(encoding="utf-8"),
        encoding="utf-8",
        newline="\n",
    )
    workflow = root / ".github" / "workflows"
    workflow.mkdir(parents=True)
    source = ROOT / ".github" / "workflows" / "carry-ledger.yml"
    (workflow / "carry-ledger.yml").write_text(
        source.read_text(encoding="utf-8"),
        encoding="utf-8",
        newline="\n",
    )
    # One commit for every fragment collapses git time. Unordered rows that
    # are already in the table then sort by filename and fail --check-pr.
    # Commit each fragment on its own second, table order first.
    _run(root, "git", "add", "CARRY.md", "scripts", "tests", ".github")
    readme = folder / "README.md"
    if readme.is_file():
        _run(root, "git", "add", "carry.d/README.md")
    _run(root, "git", "commit", "-m", "base ledger")
    ledger = (root / "CARRY.md").read_text(encoding="utf-8")
    inside = ledger.split(BEGIN, 1)[1].split(END, 1)[0]
    table_shas: list[str] = []
    for line in inside.splitlines():
        if (
            line.startswith("| ")
            and not line.startswith("| Commit")
            and "---" not in line
        ):
            table_shas.append(line.split("|")[1].strip())
    by_sha: dict[str, Path] = {}
    extras: list[Path] = []
    for path in sorted(folder.glob("*.md")):
        if path.name.lower() == "readme.md":
            continue
        sha = None
        for row in path.read_text(encoding="utf-8").splitlines():
            if row.startswith("| ") and "---" not in row:
                sha = row.split("|")[1].strip()
                break
        if sha in table_shas and sha not in by_sha:
            by_sha[sha] = path
        else:
            extras.append(path)
    stamp = 1_700_000_000
    for sha in table_shas:
        path = by_sha.get(sha)
        if path is None:
            continue
        _commit_at(root, f"carry.d/{path.name}", f"add {path.name}", stamp)
        stamp += 1
    for path in extras:
        _commit_at(root, f"carry.d/{path.name}", f"add {path.name}", stamp)
        stamp += 1
    base_table = (root / "CARRY.md").read_bytes()

    _run(root, "git", "checkout", "-b", "fragment-only")
    (folder / "t_new.md").write_text(
        "| ddddddddddd | a new fragment | card t_new |\n",
        encoding="utf-8",
        newline="\n",
    )
    _run(root, "git", "add", "carry.d/t_new.md")
    _run(root, "git", "commit", "-m", "add fragment only")
    assert (root / "CARRY.md").read_bytes() == base_table

    env = os.environ.copy()
    env["CARRY_LEDGER_NESTED"] = "1"
    nested = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests/hermes_cli/test_carry_ledger.py",
            "-q",
            "--noconftest",
            "-k",
            "not fragment_only_branch_passes_the_pr_job",
        ],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    assert nested.returncode == 0, nested.stdout + nested.stderr
    _assert_push_job_checks_after_write(root)

    for command in _pr_job_commands(root):
        ran = subprocess.run(
            command,
            cwd=root,
            check=False,
            capture_output=True,
            text=True,
        )
        assert ran.returncode == 0, ran.stdout + ran.stderr

    strict = _script("--check", "--root", str(root))
    assert strict.returncode == 1

    text = (root / "CARRY.md").read_text(encoding="utf-8")
    text = text.replace("| 8027813a14c |", "| ccccccccccc |", 1)
    (root / "CARRY.md").write_text(text, encoding="utf-8", newline="\n")
    _run(root, "git", "add", "CARRY.md")
    _run(root, "git", "commit", "-m", "hand edit the table")
    failed = False
    for command in _pr_job_commands(root):
        ran = subprocess.run(
            command,
            cwd=root,
            check=False,
            capture_output=True,
            text=True,
        )
        if ran.returncode != 0:
            failed = True
    assert failed
