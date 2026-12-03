"""Late Sogni delivery: keep the project id after wait expiry, fetch once in the background,
and wake the same chat via Hermes notify_on_complete so the girl can post MEDIA."""
from __future__ import annotations

import json
import logging
import os
import shlex
import sys
import threading
from pathlib import Path

from .errors import LateFetchError
from .jobs import run_child
from .output import require_result

logger = logging.getLogger(__name__)

# project id -> Hermes process session id (or "starting" while spawn is in flight)
_IN_FLIGHT = {}
_LOCK = threading.Lock()

PENDING_MESSAGE = "still painting, I'll show you the moment it's ready"
COMPLETION_OUTPUT_CHARS = 4000
# Background late fetch is outside the image_generate tool budget; keep a hard ceiling.
MAX_LATE_FETCH_S = 3600


def follow_up_argv(cli, project, dest, wait_s):
    return [*cli, "-q", "--result", project, "--wait", "-t", str(int(wait_s)), "-o", str(dest)]


def pending_response(*, provider, prompt, aspect_ratio, project, dest, session_id, model=None):
    payload = {
        "success": True,
        "pending": True,
        "image": None,
        "provider": provider,
        "prompt": prompt,
        "aspect_ratio": aspect_ratio,
        "project_id": project,
        "dest": str(dest),
        "late_fetch_session_id": session_id,
        "message": PENDING_MESSAGE,
    }
    if model:
        payload["model"] = model
    return payload


def existing_live_fetch(project):
    """Return the Hermes session id if a late fetch for this project is still running."""
    with _LOCK:
        session_id = _IN_FLIGHT.get(project)
    if not session_id:
        return None
    if session_id == "starting":
        return session_id
    try:
        from tools.process_registry import process_registry
        session = getattr(process_registry, "_running", {}).get(session_id)
        if session is not None and not getattr(session, "exited", False):
            return session_id
    except Exception as exc:
        logger.debug("late-fetch live check for %s failed: %s", project, exc)
    with _LOCK:
        if _IN_FLIGHT.get(project) == session_id:
            _IN_FLIGHT.pop(project, None)
    return None


def claim_project(project):
    """Reserve a project for one late fetch. Returns existing session id if already claimed."""
    with _LOCK:
        existing = _IN_FLIGHT.get(project)
        if existing is not None:
            return existing
        _IN_FLIGHT[project] = "starting"
        return None


def bind_project(project, session_id):
    with _LOCK:
        _IN_FLIGHT[project] = session_id


def release_project(project, session_id=None):
    with _LOCK:
        current = _IN_FLIGHT.get(project)
        if session_id is None or current in (session_id, "starting", None):
            _IN_FLIGHT.pop(project, None)


def clear_in_flight():
    """Test helper: drop every claim."""
    with _LOCK:
        _IN_FLIGHT.clear()


def run_late_fetch(*, cli, project, dest, wait_s, env, runner=run_child):
    """Synchronous --result follow-up. Used by tests and the background worker."""
    if not project or project == "unknown":
        raise LateFetchError("late fetch needs a Sogni project id")
    if not dest:
        raise LateFetchError("late fetch needs an output path")
    wait = int(wait_s)
    if wait <= 0:
        raise LateFetchError("late fetch wait must be > 0")
    dest_path = Path(dest)
    if dest_path.is_file() and dest_path.stat().st_size > 0:
        return require_result(dest)
    argv = follow_up_argv(cli, project, dest, wait)
    try:
        result = runner(argv, env, wait + 30)
    except TimeoutError as exc:
        Path(dest).unlink(missing_ok=True)
        raise LateFetchError(f"Sogni late fetch timed out for project {project}: {exc}") from None
    if result.returncode == 0 and Path(dest).is_file() and Path(dest).stat().st_size > 0:
        return require_result(dest)
    Path(dest).unlink(missing_ok=True)
    text = f"{result.stdout}\n{result.stderr}".strip()
    last = [line.strip() for line in text.splitlines() if line.strip()]
    detail = last[-1][:300] if last else "no output"
    raise LateFetchError(f"Sogni late fetch failed for project {project}: {detail}")


def ready_notice(path, project):
    path = str(Path(path).resolve())
    return (
        f"[force-media late fetch]\n"
        f"status: ready\n"
        f"project: {project}\n"
        f"path: {path}\n"
        f"\n"
        f"Your Sogni picture from earlier is ready. Reply to the user now with this exact MEDIA line "
        f"so the image shows in chat (do not call image_generate again, do not re-fetch):\n"
        f"\n"
        f"MEDIA:{path}\n"
        f"\n"
        f"One short line like \"your picture from earlier is ready\" is enough.\n"
    )


def failed_notice(project, error):
    return (
        f"[force-media late fetch]\n"
        f"status: failed\n"
        f"project: {project}\n"
        f"error: {error}\n"
        f"\n"
        f"Tell the user the late picture failed: {error}. Do not pretend it arrived.\n"
    )


def bash_spawn_safe_path(value):
    """Path form that survives Hermes ``bash -lic`` spawn on Windows.

    The Windows/MSYS argv transport halves backslashes inside the ``-c`` script,
    so JSON path escapes lose a level in transit and become invalid. Forward
    slashes are accepted by Win32 and node; use them in every path we embed in
    the spawn command, especially inside ``--cli-json``.
    """
    return str(value).replace("\\", "/")

def shell_command(argv):
    """Quote argv for Hermes' bash -lic spawn."""
    return " ".join(shlex.quote(str(part)) for part in argv)


def worker_command(*, python, cli, project, dest, wait_s):
    """Run as ``python -B -m force_media_core.late_fetch`` so package imports resolve.

    Do not use ``-I`` (isolated mode). ``_spawn_env`` puts the plugin root on
    PYTHONPATH so ``force_media_core`` imports under the live plugin layout;
    isolated mode ignores PYTHONPATH and the worker dies before worker_main
    (no failed_notice, muted chat wake, no MEDIA).

    CLI paths are forward-slashed before JSON so ``--cli-json`` survives the
    live Windows bash spawn (backslashes are halved in transit).
    """
    safe_cli = [bash_spawn_safe_path(part) for part in cli]
    return [
        bash_spawn_safe_path(python), "-B", "-m", "force_media_core.late_fetch",
        "run",
        "--project", str(project),
        "--dest", bash_spawn_safe_path(dest),
        "--wait", str(int(wait_s)),
        "--cli-json", json.dumps(safe_cli),
    ]


def _package_root(worker_path=None):
    """Directory that contains the ``force_media_core`` package (plugin root or monorepo Tools root)."""
    here = Path(worker_path or Path(__file__).resolve())
    return here.parent.parent if here.name.endswith(".py") else here.parent


def _spawn_env(env, package_root):
    """Child env for process_registry: force-pass the Sogni key (Hermes strips bare secrets) + PYTHONPATH."""
    from tools.environments.local_env_policy import _HERMES_PROVIDER_ENV_FORCE_PREFIX as FORCE

    out = {}
    for key, value in dict(env or {}).items():
        if value is None:
            continue
        text = str(value)
        if key in ("SOGNI_API_KEY", "FORCE_HIGGSFIELD_API_KEY", "HOLOCRON_AGENT_TOKEN"):
            out[f"{FORCE}{key}"] = text
        else:
            out[key] = text
    root = str(package_root)
    existing = out.get("PYTHONPATH", "")
    out["PYTHONPATH"] = root if not existing else f"{root}{os.pathsep}{existing}"
    out["PYTHONUNBUFFERED"] = "1"
    return out


def schedule_via_hermes(*, cli, project, dest, wait_s, env, python=None, worker_path=None, cwd=None):
    """Start one background --result with notify_on_complete into the current chat.

    Returns the Hermes process session id. Raises LateFetchError on spawn failure.
    """
    if not project or project == "unknown":
        raise LateFetchError("late fetch needs a Sogni project id")
    live = existing_live_fetch(project)
    if live and live != "starting":
        return live
    claimed = claim_project(project)
    if claimed is not None and claimed != "starting":
        return claimed

    python = python or sys.executable
    package_root = _package_root(worker_path)
    wait = int(wait_s)
    if wait <= 0 or wait > MAX_LATE_FETCH_S:
        release_project(project)
        raise LateFetchError(f"late_fetch_seconds must be 1..{MAX_LATE_FETCH_S}, got {wait}")

    command = shell_command(worker_command(
        python=python, cli=cli, project=project, dest=dest, wait_s=wait))
    try:
        from gateway.session_context import get_session_env
        from tools.process_registry import process_registry
        from tools.terminal_tool_background import (
            _apply_async_support,
            _register_completion_watcher,
        )
    except Exception as exc:
        release_project(project)
        raise LateFetchError(f"Hermes background path is not available: {exc}") from None

    session_key = get_session_env("HERMES_SESSION_KEY", "") or get_session_env("HERMES_SESSION_ID", "")
    task_id = get_session_env("HERMES_SESSION_ID", "") or "force-media-late-fetch"
    try:
        proc = process_registry.spawn_local(
            command=command,
            cwd=str(cwd) if cwd else None,
            task_id=f"sogni-late-{project}",
            owner_task_id=task_id,
            session_key=session_key,
            env_vars=_spawn_env(env, package_root),
            use_pty=False,
            persist_on_release=True,
        )
        result_data = {}
        notify, _ = _apply_async_support(proc, result_data, True, None)
        if not notify:
            logger.warning(
                "late fetch %s: async delivery unsupported; process %s runs without chat wake",
                project, proc.id)
        else:
            proc.notify_on_complete = True
            proc.completion_output_chars = COMPLETION_OUTPUT_CHARS
            if getattr(proc, "watcher_platform", None):
                _register_completion_watcher(process_registry, proc, session_key)
        bind_project(project, proc.id)

        def _release_when_done():
            try:
                proc._completion_event.wait(timeout=wait + 120)
            except Exception:
                pass
            release_project(project, proc.id)

        threading.Thread(target=_release_when_done, name=f"sogni-late-release-{project}", daemon=True).start()
        return proc.id
    except Exception as exc:
        release_project(project)
        raise LateFetchError(f"could not start late fetch for project {project}: {exc}") from None


def worker_main(argv=None):
    """CLI entry for the background child: run --result and print a MEDIA delivery notice."""
    import argparse

    parser = argparse.ArgumentParser(prog="force_media_core.late_fetch")
    parser.add_argument("action", choices=["run"])
    parser.add_argument("--project", required=True)
    parser.add_argument("--dest", required=True)
    parser.add_argument("--wait", type=int, required=True)
    parser.add_argument("--cli-json", required=True)
    args = parser.parse_args(argv)
    try:
        cli = json.loads(args.cli_json)
    except json.JSONDecodeError as exc:
        print(failed_notice(args.project, f"invalid --cli-json: {exc}"), flush=True)
        return 2
    if not isinstance(cli, list) or not all(isinstance(part, str) for part in cli):
        print(failed_notice(args.project, "invalid --cli-json"), flush=True)
        return 2
    env = dict(os.environ)
    try:
        path = run_late_fetch(cli=cli, project=args.project, dest=args.dest, wait_s=args.wait, env=env)
    except Exception as exc:
        print(failed_notice(args.project, str(exc)), flush=True)
        return 1
    print(ready_notice(path, args.project), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(worker_main())
