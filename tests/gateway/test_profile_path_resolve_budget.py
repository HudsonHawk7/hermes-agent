"""The gateway's profile-folder reads must not re-resolve the filesystem on every call.

``member_roster``, ``local_bots``, ``_is_process_home`` and ``profile_name_for_home`` run
thousands of times a second on an idle gateway, and each of them used to call ``Path.resolve()``
(``ntpath.realpath``: a chain of opens) per home, per call. The path memo answers from one
``os.stat``. This test pins that a warm sweep stays warm on an unchanged tree, and that the
number of resolves is a small constant rather than a function of how often the gateway polls.
"""

from __future__ import annotations

import os

import pytest

from persistence_assembly import close_stores_under
from tests.gateway.test_session_authorities_multiplex import _reserve_homes, _runner

# The card's 20-profile tree: the default home plus 19 named profiles.
NAMES = tuple(f"bot{n:02d}" for n in range(19))


@pytest.mark.asyncio
async def test_resolve_calls_are_bounded_on_the_hot_path(tmp_path, monkeypatch):
    from agent.secret_scope import _is_process_home
    from gateway.run_runtime import initialize_gateway_runtime
    from gateway.runtime_ownership import process_ownership
    from gateway.session_authorities import authority_for_home, local_bots
    from gateway.session_hosted_members import member_roster
    from hermes_constants import profile_name_for_home

    root, homes = _reserve_homes(tmp_path, monkeypatch, names=NAMES)
    assert len(homes) == 20
    process_ownership.reserve([home for _, home in homes])
    runner = _runner(root, homes)
    try:
        await initialize_gateway_runtime(runner)
        launch = authority_for_home(runner, root)

        def sweep() -> None:
            local_bots(runner)
            member_roster(launch)
            for _name, home in homes:
                _is_process_home(home)
                profile_name_for_home(home)

        sweep()  # every path resolves once while the memo fills

        import traceback

        realpath = os.path.realpath
        calls = {"n": 0}

        def counting_realpath(path, *args, **kwargs):
            # The pytest harness resolves every path it audits (tests/home_io_guard.py); that is
            # the harness asking, not Hermes paying for a lookup, so its frames are not counted.
            for frame in traceback.extract_stack(limit=8):
                if frame.filename.endswith("home_io_guard.py"):
                    return realpath(path, *args, **kwargs)
            calls["n"] += 1
            return realpath(path, *args, **kwargs)

        monkeypatch.setattr(os.path, "realpath", counting_realpath)
        sweep()
        first = calls["n"]
        for _ in range(199):
            sweep()
        assert calls["n"] == first, (
            f"{calls['n'] - first} extra realpath calls over 199 unchanged sweeps of a 20-profile tree"
        )
        assert first <= 64, f"a warm sweep still resolved {first} paths"
    finally:
        for authority in list(getattr(runner, "session_authorities", []) or []):
            close_stores_under(authority.persistence.scope.profile_dir)
        for _, home in homes:
            process_ownership.release(home)


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
