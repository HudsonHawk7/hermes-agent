"""Bounded git calls for the upstream sync: every call has a timeout and no visible console."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from hermes_cli._subprocess_compat import bounded_probe_run, no_prompt_git_kwargs
from hermes_cli.carry_merge import _redact, command_text

LOCAL_TIMEOUT = 300.0
MERGE_TIMEOUT = 1800.0
NETWORK_TIMEOUT = 1800.0


class GitError(Exception):
    """A git call the sync needed exited non-zero or ran past its timeout."""


@dataclass(frozen=True)
class Git:
    """Runs git in the repo or in one of its worktrees. Network calls never prompt."""

    repo: Path

    def run(
        self, where: Path, *args: str, timeout: float = LOCAL_TIMEOUT, network: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        """The finished call, whatever its exit code. A timeout is a :class:`GitError`.

        A hung call is tree-killed: ``subprocess.run`` would kill only git and then wait without a
        bound on a helper (``git-remote-https``, a credential helper) that still holds the pipes,
        and the sync would sit on its run lock for good.
        """
        argv = ["git", "-C", str(where), *args]
        env = no_prompt_git_kwargs()["env"] if network else None
        proc = bounded_probe_run(argv, timeout=timeout, env=env, raise_on_spawn_failure=True)
        if proc is None:
            raise GitError(f"{command_text(argv)} did not finish in {timeout:.0f}s and was stopped")
        return proc

    def out(self, where: Path, *args: str, timeout: float = LOCAL_TIMEOUT, network: bool = False) -> str:
        """Stdout of a call that must succeed."""
        proc = self.run(where, *args, timeout=timeout, network=network)
        if proc.returncode != 0:
            detail = _redact((proc.stderr or proc.stdout or "").strip())
            raise GitError(f"{command_text(['git', '-C', str(where), *args])} exited {proc.returncode}. {detail}")
        return (proc.stdout or "").strip()

    def lines(self, where: Path, *args: str) -> list[str]:
        return [line for line in self.out(where, *args).splitlines() if line.strip()]

    def sha(self, where: Path, ref: str) -> str:
        return self.out(where, "rev-parse", "--verify", f"{ref}^{{commit}}")

    def has(self, where: Path, ref: str) -> bool:
        return self.run(where, "rev-parse", "-q", "--verify", f"{ref}^{{commit}}").returncode == 0

    def is_ancestor(self, where: Path, older: str, newer: str) -> bool:
        proc = self.run(where, "merge-base", "--is-ancestor", older, newer)
        if proc.returncode not in (0, 1):
            raise GitError(f"Could not compare {older} with {newer}. {_redact((proc.stderr or '').strip())}")
        return proc.returncode == 0
