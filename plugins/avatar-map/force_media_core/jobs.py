import json
import os
import signal
import subprocess
import tempfile
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

DOWNLOAD_MAX_BYTES = 200 * 1024 * 1024
DOWNLOAD_BLOCK_BYTES = 64 * 1024
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


@dataclass(frozen=True)
class ChildResult:
    returncode: int
    stdout: str
    stderr: str


class ChildTimeout(TimeoutError):
    """The child ran past its limit and was stopped. ``output`` is what it printed before that, so a caller
    can still read what it had started (e.g. the Sogni project id of a render it had already paid for)."""

    def __init__(self, message, output=""):
        super().__init__(message)
        self.output = output


def _kill_tree(process):
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW, check=False)
    else:
        os.killpg(process.pid, signal.SIGKILL)


def run_child(argv, base_env, timeout_s):
    """``base_env`` is the complete child environment (the adapter builds it from Hermes' scrubbed env)."""
    options = {"env": dict(base_env), "shell": False, "stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
    if os.name == "nt":
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
    else:
        # detached-spawn: ok — the child is awaited with a hard timeout that kills its group
        options["start_new_session"] = True
    process = subprocess.Popen(list(argv), **options)
    try:
        stdout, stderr = process.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        _kill_tree(process)
        stdout, stderr = process.communicate()
        output = f"{(stdout or b'').decode('utf-8', 'replace')}\n{(stderr or b'').decode('utf-8', 'replace')}"
        raise ChildTimeout(f"child process did not finish within {timeout_s} seconds", output) from None
    return ChildResult(process.returncode, stdout.decode("utf-8", "replace"), stderr.decode("utf-8", "replace"))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, location):
        return None


def no_proxy_opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def http_json(method, url, headers, body, timeout_s):
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    with no_proxy_opener().open(request, timeout=timeout_s) as response:
        return response.status, json.loads(response.read().decode("utf-8"))


def upload(url, data, headers, timeout_s):
    request = urllib.request.Request(url, data=data, method="PUT", headers=headers)
    with no_proxy_opener().open(request, timeout=timeout_s) as response:
        if response.status not in (200, 201, 204):
            raise RuntimeError(f"upload failed with HTTP {response.status}")


def is_safe_url(url):
    """https anywhere, plain http only to this machine (the test servers): keys and results never cross the network
    in clear, and file:// or other schemes are never opened."""
    parsed = urlparse(url)
    return parsed.scheme == "https" or (parsed.scheme == "http" and parsed.hostname in LOOPBACK_HOSTS)


def download(url, dest, timeout_s, max_bytes=DOWNLOAD_MAX_BYTES):
    """``timeout_s`` bounds the whole download, not just each read."""
    if not is_safe_url(url):
        raise RuntimeError("the result link is not https; it was not downloaded")
    target = Path(dest)
    target.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout_s
    problem = ""
    with no_proxy_opener().open(url, timeout=timeout_s) as response:
        with tempfile.NamedTemporaryFile(delete=False, dir=target.parent, suffix=".part") as temporary:
            name = temporary.name
            total = 0
            while True:
                block = response.read(DOWNLOAD_BLOCK_BYTES)
                if not block:
                    break
                total += len(block)
                if total > max_bytes:
                    problem = "download exceeds the size cap"
                    break
                if time.monotonic() > deadline:
                    problem = f"download took longer than {timeout_s} seconds"
                    break
                temporary.write(block)
    if not problem and total == 0:
        problem = "download was empty"
    if problem:
        Path(name).unlink(missing_ok=True)
        raise RuntimeError(problem)
    os.replace(name, target)
    return str(target.resolve())


def without_secret_names(env, names):
    """The child gets no secret of this package or this profile, whatever Hermes' own scrub kept: Hermes strips only
    the names it declares itself, and under the multiplexed gateway it adds the routed profile's whole .env first."""
    folded = {name.upper() for name in names}
    return {key: value for key, value in env.items() if key.upper() not in folded}


def dotenv_names(path):
    names = []
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return names
    for line in lines:
        text = line.strip()
        if text.startswith("export "):
            text = text[len("export "):].strip()
        if text and not text.startswith("#") and "=" in text:
            names.append(text.split("=", 1)[0].strip())
    return names


def poll(check, budget_s, interval_s):
    deadline = time.monotonic() + budget_s
    while True:
        value = check()
        if value is not None:
            return value
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        time.sleep(min(interval_s, remaining))
