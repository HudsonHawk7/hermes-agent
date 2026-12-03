"""One exclusive lock across threads and processes: a thread lock, then a one-byte range lock on a lock file
(``fcntl.flock`` on POSIX, ``msvcrt.locking`` on Windows), the pattern ``agent/vault_store.py`` uses.

The dashboard and a plugin host can both serve the desk, so a thread lock alone would not keep two processes
apart. A lock that does not free in time is a ``KalshiError`` 503 with the caller's own words, never a hang.
"""
from __future__ import annotations

from contextlib import contextmanager, suppress

from .errors import KalshiError

msvcrt = None
try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    with suppress(ImportError):
        import msvcrt


@contextmanager
def exclusive(lock_path, thread_lock, busy_message, field):
    """Hold ``thread_lock`` and the OS lock on ``lock_path``. ``msvcrt.locking`` retries for about 10 s, then
    raises; ``busy_message`` is what the caller says then."""
    from hermes_dir_acl import make_user_dir
    with thread_lock:
        make_user_dir(lock_path.parent, mode=0o700, parents=True, exist_ok=True)
        if msvcrt:
            # msvcrt locks a byte range, so byte 0 must exist. Append mode never truncates: a "w" open here would
            # cut the byte another process (or thread) already holds locked and fail with a raw PermissionError.
            with open(lock_path, "a", encoding="utf-8") as seed:
                if seed.tell() == 0:
                    seed.write(" ")
        with open(lock_path, "r+" if msvcrt else "a+", encoding="utf-8") as fd:
            try:
                if fcntl:
                    fcntl.flock(fd, fcntl.LOCK_EX)
                elif msvcrt:
                    fd.seek(0)
                    msvcrt.locking(fd.fileno(), msvcrt.LK_LOCK, 1)
            except OSError:
                raise KalshiError(503, busy_message, field=field) from None
            try:
                yield
            finally:
                with suppress(OSError):
                    if fcntl:
                        fcntl.flock(fd, fcntl.LOCK_UN)
                    elif msvcrt:
                        fd.seek(0)
                        msvcrt.locking(fd.fileno(), msvcrt.LK_UNLCK, 1)
