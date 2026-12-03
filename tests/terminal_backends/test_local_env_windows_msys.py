"""Tests for the Windows / Git Bash MSYS-path normalization in
``LocalEnvironment``.

Background
----------
On Windows, ``pwd -P`` inside Git Bash emits paths like
``/c/Users/NVIDIA``. ``subprocess.Popen(..., cwd=...)`` only accepts
native Windows paths (``C:\\Users\\NVIDIA``), and the validation done
by ``_resolve_safe_cwd`` was also checking the MSYS form against
``os.path.isdir``, which returns ``False`` on Windows. The combined
effect was a warning logged on every single terminal call:

    LocalEnvironment cwd '/c/Users/NVIDIA' is missing on disk;
    falling back to '/' so terminal commands keep working.

Platform gating
---------------
These tests used to fake Windows on Linux CI by patching
``local_mod._IS_WINDOWS`` (and sometimes ``os.path.isdir``) so an MSYS
path tested as "missing" exactly like on the real OS. That inverted the
thing under test: the bug was that ``os.path.isdir("/c/Users/x")`` is
False *on Windows*, and the fake had to recreate that condition by hand
on a host where the path semantics, the drive letters, the path
separator, and Git Bash itself are all absent.

So the Windows-behaviour tests are ``platforms("windows")`` and run on the
Windows CI job against a real Git Bash layout. The "no-op off Windows"
cases assert genuine POSIX behaviour and are ``platforms("linux")`` — on that
host ``_IS_WINDOWS`` is already False, so no patching is needed at all.
"""

import os
from unittest.mock import patch

import pytest

from terminal_backends.environment import BaseEnvironment
from terminal_backends import local as local_mod
from terminal_backends.local import (
    LocalEnvironment,
    _bash_safe_path,
    _git_bash_bin_dirs,
    _make_run_env,
    _msys_to_windows_path,
    _quote_bash_path,
    _resolve_safe_cwd,
    _sanitize_subprocess_env,
    _windows_to_msys_path,
    hermes_subprocess_env,
)


# ---------------------------------------------------------------------------
# _msys_to_windows_path — pure-function unit tests
# ---------------------------------------------------------------------------

class TestMsysToWindowsPath:
    @pytest.mark.platforms("linux")
    def test_noop_on_non_windows(self):
        # On a non-Windows host the function must never rewrite the path
        # — POSIX-style paths are real paths there.
        assert _msys_to_windows_path("/c/Users/NVIDIA") == "/c/Users/NVIDIA"
        assert _msys_to_windows_path("/home/teknium") == "/home/teknium"

    @pytest.mark.platforms("windows")
    def test_translates_drive_path(self):
        assert _msys_to_windows_path("/c/Users/NVIDIA") == r"C:\Users\NVIDIA"
        assert _msys_to_windows_path("/d/Projects/foo bar") == r"D:\Projects\foo bar"

    @pytest.mark.platforms("windows")
    def test_empty_string(self):
        assert _msys_to_windows_path("") == ""


# ---------------------------------------------------------------------------
# _windows_to_msys_path — reverse translation for bash builtin cd
# ---------------------------------------------------------------------------

class TestWindowsToMsysPath:
    @pytest.mark.platforms("linux")
    def test_noop_on_non_windows(self):
        assert _windows_to_msys_path(r"C:\Users\NVIDIA") == r"C:\Users\NVIDIA"

    @pytest.mark.platforms("windows")
    def test_does_not_translate_non_drive_path(self):
        assert _windows_to_msys_path("/tmp/foo") == "/tmp/foo"
        assert _windows_to_msys_path(r"\\server\share") == r"\\server\share"


# ---------------------------------------------------------------------------
# _bash_safe_path / _quote_bash_path — shell-script interpolation
# ---------------------------------------------------------------------------

@pytest.mark.platforms("windows")
class TestBashSafePath:
    def test_native_windows_path_becomes_msys(self):
        assert _bash_safe_path(r"C:\Users\alice\notes.txt") == "/c/Users/alice/notes.txt"

    def test_quote_bash_path_quotes_mixed_windows_path(self):
        quoted = _quote_bash_path(
            r"C:\Users\Alexander\AppData\Local\Temp\hermes-snap-abc.sh"
        )
        assert "/c/Users/Alexander/AppData/Local/Temp/hermes-snap-abc.sh" in quoted
        assert "\\" not in quoted


# ---------------------------------------------------------------------------
# _resolve_safe_cwd — Windows fast path
# ---------------------------------------------------------------------------

@pytest.mark.platforms("windows")
class TestResolveSafeCwdWindows:
    def test_msys_path_resolves_to_native_when_native_exists(self, tmp_path):
        """The whole point of this fix: a Git Bash ``/c/Users/x`` value
        should resolve to its native equivalent if that native dir exists,
        WITHOUT falling back to the temp dir.

        ``tmp_path`` is a real native directory on the Windows runner, so
        its MSYS spelling is a genuine round-trip rather than a stubbed
        translation.
        """
        native = str(tmp_path)
        msys = _windows_to_msys_path(native)
        assert msys != native, "expected a drive-letter path to translate"
        assert _resolve_safe_cwd(msys) == native


# ---------------------------------------------------------------------------
# End-to-end: _update_cwd via stdout marker
# ---------------------------------------------------------------------------

@pytest.mark.platforms("windows")
class TestUpdateCwdWindowsMsys:
    def test_marker_output_msys_path_stored_in_native_form(self, tmp_path):
        """When Git Bash emits ``/c/Users/x`` in the cwd marker on Windows,
        ``_update_cwd`` must translate to native form before
        validating and storing — otherwise ``os.path.isdir`` rejects a
        perfectly real directory."""
        original = tmp_path / "starting"
        original.mkdir()

        with patch.object(
            LocalEnvironment, "init_session", autospec=True, return_value=None
        ):
            env = LocalEnvironment(cwd=str(original), timeout=10)

        new_dir = tmp_path / "next"
        new_dir.mkdir()
        marker = env._cwd_marker
        # The real MSYS spelling of a real native dir — what Git Bash
        # actually writes into the marker.
        msys_new = _windows_to_msys_path(str(new_dir))

        env._update_cwd(
            {
                "output": f"x\n{marker}{msys_new}{marker}\n",
                "returncode": 0,
            }
        )

        assert env.cwd == str(new_dir)


# ---------------------------------------------------------------------------
# End-to-end: _update_cwd rejects a stale marker when marker is invalid
# ---------------------------------------------------------------------------

@pytest.mark.platforms("windows")
class TestExtractCwdFromOutputWindowsMsys:
    def test_stale_msys_marker_does_not_clobber_cwd(self, tmp_path):
        """When the cwd marker in stdout points at a non-existent path,
        ``LocalEnvironment._update_cwd`` must keep
        the previous cwd instead of propagating a bad value."""
        original = tmp_path / "starting"
        original.mkdir()

        with patch.object(
            LocalEnvironment, "init_session", autospec=True, return_value=None
        ):
            env = LocalEnvironment(cwd=str(original), timeout=10)

        marker = env._cwd_marker
        gone = _windows_to_msys_path(str(tmp_path / "definitely-does-not-exist"))
        result = {
            "output": f"some command output\n{marker}{gone}{marker}\n",
            "returncode": 0,
        }

        env._update_cwd(result)

        assert env.cwd == str(original)

    def test_valid_msys_marker_normalized_to_native(self, tmp_path):
        original = tmp_path / "starting"
        original.mkdir()
        new_dir = tmp_path / "next"
        new_dir.mkdir()

        with patch.object(
            LocalEnvironment, "init_session", autospec=True, return_value=None
        ):
            env = LocalEnvironment(cwd=str(original), timeout=10)

        marker = env._cwd_marker
        msys_new = _windows_to_msys_path(str(new_dir))
        result = {
            "output": f"x\n{marker}{msys_new}{marker}\n",
            "returncode": 0,
        }

        env._update_cwd(result)

        assert env.cwd == str(new_dir)


# ---------------------------------------------------------------------------
# MSYS_NO_PATHCONV — native Windows command flags (#56700)
# ---------------------------------------------------------------------------

@pytest.mark.platforms("windows")
class TestWindowsMsysPathconvDefaults:
    def test_make_run_env_does_not_disable_conversion_globally(self):
        """A plain command must keep Git Bash's path conversion: the blanket
        opt-out is what turned ``/s/...`` arguments into ``S:\\s\\...``."""
        run_env = _make_run_env({})
        assert run_env.get("MSYS_NO_PATHCONV") is None
        assert run_env.get("MSYS2_ARG_CONV_EXCL") is None

    def test_make_run_env_respects_user_override(self):
        run_env = _make_run_env({"MSYS_NO_PATHCONV": "1"})
        assert run_env.get("MSYS_NO_PATHCONV") == "1"

    def test_sanitize_subprocess_env_sets_msys_no_pathconv_on_windows(self):
        env = _sanitize_subprocess_env({})
        assert env.get("MSYS_NO_PATHCONV") == "1"

    def test_hermes_subprocess_env_sets_msys_no_pathconv_on_windows(self):
        env = hermes_subprocess_env()
        assert env.get("MSYS_NO_PATHCONV") == "1"

    def test_msys2_arg_conv_excl_respects_user_override(self):
        run_env = _make_run_env({"MSYS2_ARG_CONV_EXCL": "/custom"})
        assert run_env.get("MSYS2_ARG_CONV_EXCL") == "/custom"


# ---------------------------------------------------------------------------
# Git Bash coreutils on PATH — non-login ``bash -c`` fallback (empty
# write_file error / terminal exit 127 when login bash is broken)
# ---------------------------------------------------------------------------

class TestGitBashCoreutilsOnPath:
    def _fake_isdir(self, existing):
        existing = {e.replace("\\", "/") for e in existing}
        return lambda p: p.replace("\\", "/") in existing

    @pytest.mark.platforms("windows")
    def test_derives_dirs_from_portablegit_layout(self, monkeypatch):
        """The PortableGit layout probe, run on the real OS.

        ``_find_bash`` and ``os.path.isdir`` are still stubbed — the point of
        this test is the *derivation* (which sibling dirs we compute from a
        bash path, and in what order), and hard-coding a fake tree keeps it
        independent of which Git flavour the runner happens to have installed.
        What is no longer faked is the host: the ``_IS_WINDOWS`` gate this
        function opens with is genuinely True here.
        """
        monkeypatch.setattr(local_mod, "_git_bash_bin_dirs_cache", None)
        monkeypatch.setattr(local_mod, "_find_bash", lambda: "/pg/bin/bash.exe")
        existing = {"/pg/mingw64/bin", "/pg/usr/bin", "/pg/bin"}
        monkeypatch.setattr(local_mod.os.path, "isdir", self._fake_isdir(existing))

        dirs = _git_bash_bin_dirs()

        # Compare separator-agnostically: the derivation uses os.path.join, so
        # on real Windows these come back with backslashes ("/pg\\usr\\bin").
        # The subject is WHICH dirs are derived and in what ORDER, not which
        # separator the host's os.path uses.
        norm = [d.replace("\\", "/") for d in dirs]

        # usr/bin is the load-bearing coreutils dir; mingw64 precedes it.
        assert "/pg/usr/bin" in norm
        assert norm.index("/pg/mingw64/bin") < norm.index("/pg/usr/bin")
        # Non-existent dirs (mingw32, usr/local/bin) are excluded.
        assert "/pg/mingw32/bin" not in norm

    @pytest.mark.platforms("windows")
    def test_derives_ucrt64_dirs_from_portablegit_2_56_layout(self, monkeypatch):
        """Git for Windows 2.56 moved the MSYS2 tree from mingw64/ to ucrt64/."""
        monkeypatch.setattr(local_mod, "_git_bash_bin_dirs_cache", None)
        monkeypatch.setattr(local_mod, "_find_bash", lambda: "/pg/usr/bin/bash.exe")
        existing = {"/pg/ucrt64/bin", "/pg/usr/bin", "/pg/bin"}
        monkeypatch.setattr(local_mod.os.path, "isdir", self._fake_isdir(existing))

        norm = [d.replace("\\", "/") for d in _git_bash_bin_dirs()]

        assert norm.index("/pg/ucrt64/bin") < norm.index("/pg/usr/bin")

    @pytest.mark.platforms("linux")
    def test_empty_off_windows(self, monkeypatch):
        monkeypatch.setattr(local_mod, "_git_bash_bin_dirs_cache", None)
        assert _git_bash_bin_dirs() == []

    @pytest.mark.platforms("linux")
    def test_make_run_env_noop_on_posix(self, monkeypatch):
        monkeypatch.setattr(local_mod, "_git_bash_bin_dirs_cache", None)
        run_env = _make_run_env({"PATH": "/usr/bin:/bin"})
        # No Windows git dirs injected on POSIX.
        assert "mingw64" not in run_env["PATH"]


# ---------------------------------------------------------------------------
# Command wrapping — native Windows cwd must be Git Bash-friendly for cd
# ---------------------------------------------------------------------------

@pytest.mark.platforms("windows")
class TestWrapCommandWindowsNativeCwd:
    def test_wrap_command_converts_native_cwd_for_builtin_cd(self):
        with patch.object(
            LocalEnvironment, "init_session", autospec=True, return_value=None
        ):
            env = LocalEnvironment(cwd=r"C:\Users\liush", timeout=10)

        env._snapshot_ready = True
        wrapped = env._wrap_command("pwd", r"C:\Users\liush")

        assert "builtin cd -- /c/Users/liush " in wrapped
        assert r"builtin cd -- C:\Users\liush" not in wrapped

    def test_init_session_bootstrap_rewrites_backslash_snapshot_paths(self, monkeypatch):
        captured = {}

        def fake_run_bash(self, cmd_string, *, login=False, timeout=120, stdin_data=None):
            captured.setdefault("script", cmd_string)  # bootstrap only; ignore the failure-path probe
            raise RuntimeError("stop after capturing bootstrap")

        monkeypatch.setattr(LocalEnvironment, "_run_bash", fake_run_bash)

        snap = r"C:\Users\Alexander\AppData\Local\Temp\hermes-snap-deadbeef.sh"
        with patch.object(LocalEnvironment, "__init__", lambda self, **kw: None):
            env = LocalEnvironment.__new__(LocalEnvironment)
            BaseEnvironment.__init__(
                env,
                cwd=r"C:\Users\Alexander\Documents",
                timeout=10,
            )
            env._snapshot_path = snap
            env._cwd_file = snap + ".cwd"
            env.init_session()

        script = captured["script"]
        assert "/c/Users/Alexander/AppData/Local/Temp/hermes-snap-deadbeef.sh" in script
        assert r"C:\Users\Alexander\AppData" not in script


def test_git_bash_dirs_stay_first_when_hermes_tools_move_behind_the_users(monkeypatch):
    """Git Bash's coreutils are store dirs too, but bash must find them before System32's."""
    import pm.install
    from terminal_backends import local as local_mod

    bash_dir, node_dir, system32 = "/store/git/usr/bin", "/store/node", "/windows/system32"
    monkeypatch.setattr(pm.install, "_store_path_dirs", lambda: [bash_dir, node_dir])
    monkeypatch.setattr(local_mod, "_git_bash_bin_dirs", lambda: [bash_dir])
    path = os.pathsep.join([bash_dir, node_dir, system32])
    assert local_mod._user_tools_first(path).split(os.pathsep) == [bash_dir, system32, node_dir]


# ---------------------------------------------------------------------------
# Path conversion ON for native programs, OFF only for slash-switch tools
# ---------------------------------------------------------------------------

def _native_program(tmp_path):
    """A native program that writes its argv as JSON (no shell involved)."""
    script = tmp_path / "argv_echo.py"
    out = tmp_path / "argv.json"
    script.write_text(
        "import json, sys\n"
        f"open(r'{out.as_posix()}', 'w', encoding='utf-8').write(json.dumps(sys.argv[1:]))\n",
        encoding="utf-8",
    )
    return script


@pytest.mark.platforms("windows")
class TestNativeProgramGetsWindowsPaths:
    def test_posix_drive_and_tmp_paths_reach_native_program_as_windows_paths(self, tmp_path):
        """The literal bug: /s/..., /c/... and /tmp arguments must not reach a native
        program unchanged. Windows reads them as folders on the current drive
        (S:\\s, S:\\c, S:\\tmp), which is what created 3.3 GB of junk."""
        import json
        import sys

        script = _native_program(tmp_path)
        out = tmp_path / "argv.json"
        env = LocalEnvironment(cwd=str(tmp_path), timeout=60)

        result = env.execute(
            f'"{sys.executable}" "{script.as_posix()}" /s/ForceAgents/x /c/Users/judso/y /tmp/z',
            allow_cwd_fallback=True,
        )

        assert result.get("returncode") == 0, result.get("output")
        argv = json.loads(out.read_text(encoding="utf-8"))
        assert len(argv) == 3, argv
        assert not argv[0].startswith("/s/"), f"native program got a POSIX path: {argv[0]!r}"
        assert not argv[1].startswith("/c/"), f"native program got a POSIX path: {argv[1]!r}"
        assert not argv[2].startswith("/tmp"), f"native program got a POSIX path: {argv[2]!r}"
        assert argv[0].startswith("S:") and "ForceAgents" in argv[0], argv[0]
        assert argv[1].startswith("C:") and "Users" in argv[1], argv[1]
        assert os.path.isabs(argv[2].replace("/", os.sep)), argv[2]

    def test_guarded_command_does_not_disable_conversion_for_later_commands(self, tmp_path):
        """One slash-switch command must not leave conversion off afterwards."""
        import json
        import sys

        script = _native_program(tmp_path)
        out = tmp_path / "argv.json"
        env = LocalEnvironment(cwd=str(tmp_path), timeout=60)

        env.execute(f'"{sys.executable}" "{script.as_posix()}" /s/one', allow_cwd_fallback=True)
        assert json.loads(out.read_text(encoding="utf-8"))[0].startswith("S:")
        env.execute('cmd.exe /d /c "echo x"', allow_cwd_fallback=True)
        env.execute(f'"{sys.executable}" "{script.as_posix()}" /s/two', allow_cwd_fallback=True)
        assert json.loads(out.read_text(encoding="utf-8"))[0].startswith("S:"), (
            "a guarded command left path conversion off for later commands"
        )


@pytest.mark.platforms("windows")
class TestSlashSwitchToolsStillProtected:
    """#56700 / #56147 must stay fixed: these tools take their own flags as paths."""

    def test_tasklist_fo_is_not_mangled_by_conversion(self, tmp_path):
        import shutil

        if shutil.which("tasklist") is None:
            pytest.skip("tasklist is not on PATH")
        env = LocalEnvironment(cwd=str(tmp_path), timeout=60)
        result = env.execute("tasklist /FO CSV /NH", allow_cwd_fallback=True)
        output = result.get("output") or ""
        assert "Invalid argument/option" not in output, output[:400]
        assert '"' in output, output[:400]

    def test_cmd_c_still_runs_its_command_line(self, tmp_path):
        import shutil

        if shutil.which("cmd") is None:
            pytest.skip("cmd.exe is not on PATH")
        env = LocalEnvironment(cwd=str(tmp_path), timeout=60)
        result = env.execute('cmd.exe /d /c "echo hermes-cmd-ok"', allow_cwd_fallback=True)
        assert result.get("returncode") == 0, result.get("output")
        assert "hermes-cmd-ok" in (result.get("output") or "")

    def test_tasklist_exe_fo_is_not_mangled_by_conversion(self, tmp_path):
        """#56700 also hits the .exe form. A bare-name guard is not enough."""
        env = LocalEnvironment(cwd=str(tmp_path), timeout=60)
        result = env.execute("tasklist.exe /FO CSV /NH", allow_cwd_fallback=True)
        output = result.get("output") or ""
        assert "Invalid argument/option" not in output, output[:400]
        assert '"' in output, output[:400]

    def test_tasklist_inside_command_substitution_is_not_mangled(self, tmp_path):
        """An env prefix outside $(...) does not apply to the command inside it."""
        env = LocalEnvironment(cwd=str(tmp_path), timeout=60)
        result = env.execute("echo $(tasklist.exe /FO CSV /NH)", allow_cwd_fallback=True)
        output = result.get("output") or ""
        assert "Invalid argument/option" not in output, output[:400]
        assert '"' in output, output[:400]

    def test_tasklist_inside_brace_group_is_not_mangled(self, tmp_path):
        """Brace groups are a real command position; first-word `{` must not skip the guard.

        Live hole at 961d94a9: ``{ tasklist /FO CSV /NH; }`` came back as #56700
        (``Invalid argument/option - '.../FO'``) because the guard only looked at
        the first word of each segment and never skipped ``{``.
        """
        env = LocalEnvironment(cwd=str(tmp_path), timeout=60)
        result = env.execute("{ tasklist /FO CSV /NH; }", allow_cwd_fallback=True)
        output = result.get("output") or ""
        assert "Invalid argument/option" not in output, output[:400]
        assert '"' in output, output[:400]

    def test_cmd_c_inside_brace_group_still_runs(self, tmp_path):
        """Same hole for cmd /c: brace form must echo the marker, not the Windows banner."""
        env = LocalEnvironment(cwd=str(tmp_path), timeout=60)
        result = env.execute(
            '{ cmd.exe /d /c "echo hermes-brace-ok"; }',
            allow_cwd_fallback=True,
        )
        assert result.get("returncode") == 0, result.get("output")
        assert "hermes-brace-ok" in (result.get("output") or ""), result.get("output")

    def test_tasklist_after_bang_is_not_mangled(self, tmp_path):
        """Pipeline-not bang is another command-position prefix the guard must skip."""
        env = LocalEnvironment(cwd=str(tmp_path), timeout=60)
        result = env.execute("! tasklist /FO CSV /NH", allow_cwd_fallback=True)
        output = result.get("output") or ""
        assert "Invalid argument/option" not in output, output[:400]
        assert '"' in output, output[:400]

    def test_tasklist_after_compound_background_rewrite_is_not_mangled(self, tmp_path):
        """``A && B &`` becomes ``A && { B & }`` before the guard; that brace shape must stay safe.

        Backgrounding drops B's stdout, so this runs the same brace group the
        rewrite emits but with ``;`` so tasklist output is still captured.
        """
        from terminal_backends.sudo import _rewrite_compound_background

        rewritten = _rewrite_compound_background("echo ok && tasklist /FO CSV /NH &")
        assert rewritten == "echo ok && { tasklist /FO CSV /NH & }", rewritten
        # Same brace position the rewrite produces; foreground so CSV is visible.
        foreground = "echo ok && { tasklist /FO CSV /NH; }"
        env = LocalEnvironment(cwd=str(tmp_path), timeout=60)
        result = env.execute(foreground, allow_cwd_fallback=True)
        output = result.get("output") or ""
        assert "Invalid argument/option" not in output, output[:400]
        assert '"' in output, output[:400]


class TestMangledFolderDetection:
    def test_suspicious_names(self):
        from terminal_backends.mangled_paths import is_suspicious_root_name

        for name in ("c", "s", "d", "tmp", "dev", "srv", "usr", "nope", "fake", "TMP"):
            assert is_suspicious_root_name(name), name
        for name in ("Windows", "Users", "ForceAgents", "Program Files", "tempfiles", "tmpl"):
            assert not is_suspicious_root_name(name), name

    @pytest.mark.platforms("windows")
    def test_scan_reports_only_new_mangled_folders(self, tmp_path):
        from pathlib import Path

        from terminal_backends.mangled_paths import find_new_mangled_roots

        (tmp_path / "s").mkdir()
        (tmp_path / "tmp").mkdir()
        (tmp_path / "Windows").mkdir()
        found = find_new_mangled_roots([str(tmp_path)], set())
        assert sorted(Path(p).name for p in found) == ["s", "tmp"], found

        baseline = set(found)
        (tmp_path / "c").mkdir()
        found = find_new_mangled_roots([str(tmp_path)], baseline)
        assert [Path(p).name for p in found] == ["c"], found

    def test_command_guard_is_a_noop_for_plain_commands(self):
        from terminal_backends.msys_paths import guard_slash_switch_commands

        assert guard_slash_switch_commands("git status --short") == "git status --short"
        assert guard_slash_switch_commands("python tool.py /s/ForceAgents/x") == (
            "python tool.py /s/ForceAgents/x"
        )

    def test_command_guard_prefixes_only_the_tool_segment(self):
        from terminal_backends.msys_paths import guard_slash_switch_commands

        guarded = guard_slash_switch_commands("cd /s/ForceAgents && tasklist /FO CSV")
        assert guarded.startswith("cd /s/ForceAgents && MSYS_NO_PATHCONV=1"), guarded
        assert guarded.count("MSYS_NO_PATHCONV=1") == 1
        assert "MSYS2_ARG_CONV_EXCL=*" in guarded

    def test_command_guard_leaves_quoted_tool_names_alone(self):
        from terminal_backends.msys_paths import guard_slash_switch_commands

        cmd = "grep -rn 'cmd /c' docs/"
        assert guard_slash_switch_commands(cmd) == cmd

    def test_command_guard_covers_exe_path_net_and_substitutions(self):
        """Probe's holes: .exe, a path ending in .exe, net, $(...), and backticks."""
        from terminal_backends.msys_paths import guard_slash_switch_commands

        prefix = "MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL=* "
        cases = {
            "tasklist.exe /FO CSV": prefix + "tasklist.exe /FO CSV",
            "TASKLIST.EXE /FO CSV": prefix + "TASKLIST.EXE /FO CSV",
            "C:/Windows/System32/tasklist.exe /FO CSV": (
                prefix + "C:/Windows/System32/tasklist.exe /FO CSV"
            ),
            "net stop spooler /y": prefix + "net stop spooler /y",
            "$(tasklist /FO CSV)": "$(MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL=* tasklist /FO CSV)",
            "echo $(tasklist /FO CSV)": (
                "echo $(MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL=* tasklist /FO CSV)"
            ),
            "`tasklist /FO CSV`": "`MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL=* tasklist /FO CSV`",
            'echo "$(tasklist /FO CSV)"': (
                'echo "$(MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL=* tasklist /FO CSV)"'
            ),
        }
        for raw, expected in cases.items():
            assert guard_slash_switch_commands(raw) == expected, raw
        # net must not swallow netsh/netstat, and a later convertible command stays open.
        chained = guard_slash_switch_commands(
            "tasklist.exe /FO CSV && git status /s/ForceAgents/x"
        )
        assert chained.count("MSYS_NO_PATHCONV=1") == 1, chained
        assert chained.endswith("git status /s/ForceAgents/x"), chained
        assert guard_slash_switch_commands("netstat -an") == "netstat -an"
        quoted = "grep -rn '$(tasklist /FO)' docs/"
        assert guard_slash_switch_commands(quoted) == quoted
        quoted_bt = "grep -rn '`tasklist /FO`' docs/"
        assert guard_slash_switch_commands(quoted_bt) == quoted_bt
        assert guard_slash_switch_commands("netsh interface show") == "netsh interface show"

    def test_command_guard_covers_brace_group_bang_and_compound_background(self):
        """Brace / bang / rewritten ``A && B &`` must put the opt-out on the tool word."""
        from terminal_backends.msys_paths import guard_slash_switch_commands
        from terminal_backends.sudo import _rewrite_compound_background

        prefix = "MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL=* "
        cases = {
            "{ tasklist /FO CSV /NH; }": "{ " + prefix + "tasklist /FO CSV /NH; }",
            "! tasklist /FO CSV /NH": "! " + prefix + "tasklist /FO CSV /NH",
            "{ ! tasklist /FO CSV /NH; }": "{ ! " + prefix + "tasklist /FO CSV /NH; }",
            "{ cmd.exe /d /c echo x; }": "{ " + prefix + "cmd.exe /d /c echo x; }",
            "( tasklist /FO CSV )": "( " + prefix + "tasklist /FO CSV )",
            # First word is echo; the tool sits inside the brace the rewrite emits.
            "echo ok && { tasklist /FO CSV & }": (
                "echo ok && { " + prefix + "tasklist /FO CSV & }"
            ),
        }
        for raw, expected in cases.items():
            assert guard_slash_switch_commands(raw) == expected, (raw, expected)

        rewritten = _rewrite_compound_background("echo ok && tasklist /FO CSV &")
        assert rewritten == "echo ok && { tasklist /FO CSV & }", rewritten
        guarded = guard_slash_switch_commands(rewritten)
        assert guarded == "echo ok && { " + prefix + "tasklist /FO CSV & }", guarded
        assert guarded.count("MSYS_NO_PATHCONV=1") == 1
        # Direct form stays as before — do not weaken it.
        assert guard_slash_switch_commands("tasklist /FO CSV") == prefix + "tasklist /FO CSV"

    def test_terminal_tool_json_carries_mangled_paths(self):
        import json

        from tools.terminal_tool_result import finalize_foreground_result

        common: dict = dict(
            env=None, env_type="local", effective_task_id="t", task_id="t",
            session_id="s", session_key="k", workdir=None, command_cwd=None,
            approval_note=None,
        )
        flagged = json.loads(finalize_foreground_result(
            command="git worktree add /s/ForceAgents/x",
            result={"output": "", "returncode": 0, "mangled_paths": [r"S:\s"]},
            **common,
        ))
        assert flagged["mangled_paths"] == [r"S:\s"]
        clean = json.loads(finalize_foreground_result(
            command="echo hi",
            result={"output": "hi", "returncode": 0},
            **common,
        ))
        assert "mangled_paths" not in clean

    @pytest.mark.platforms("windows")
    def test_a_command_that_leaves_a_mangled_folder_is_flagged(self, tmp_path, monkeypatch):
        """A folder that already exists is not blamed on the next command. A folder
        this command creates is named on it, and the same folder is not reported twice."""
        import terminal_backends.mangled_paths as mp

        root = tmp_path / "drive"
        root.mkdir()
        monkeypatch.setattr(mp, "fixed_drive_roots", lambda: [str(root)])

        env = LocalEnvironment(cwd=str(tmp_path), timeout=60)
        mp.reset_for_tests()
        first = env.execute("echo baseline", allow_cwd_fallback=True)
        assert not first.get("mangled_paths"), first

        (root / "s").mkdir()
        second = env.execute("echo after", allow_cwd_fallback=True)
        assert not second.get("mangled_paths"), (
            "a folder that already existed is not this command's"
        )

        made = root / "tmp"
        third = env.execute(f'mkdir "{made.as_posix()}"', allow_cwd_fallback=True)
        assert third.get("mangled_paths") == [str(made)], third

        fourth = env.execute("echo again", allow_cwd_fallback=True)
        assert not fourth.get("mangled_paths"), "the same folder must not be reported twice"

    @pytest.mark.platforms("windows")
    def test_the_creating_command_is_named_on_the_first_call_and_inside_the_window(
        self, tmp_path, monkeypatch, caplog,
    ):
        """Snapshot before, scan after. The first command is named, and a second
        command inside the old 10s window is named too — not the one that follows."""
        import logging

        import terminal_backends.mangled_paths as mp

        root = tmp_path / "drive"
        root.mkdir()
        monkeypatch.setattr(mp, "fixed_drive_roots", lambda: [str(root)])
        mp.reset_for_tests()
        caplog.set_level(logging.WARNING, logger="hermes.terminal.mangled_paths")
        env = LocalEnvironment(cwd=str(tmp_path), timeout=60)

        first_dir = root / "s"
        first_cmd = f'mkdir "{first_dir.as_posix()}"'
        first = env.execute(first_cmd, allow_cwd_fallback=True)
        assert first.get("returncode") == 0, first.get("output")
        assert first.get("mangled_paths") == [str(first_dir)], first
        assert first_cmd in caplog.text

        caplog.clear()
        second_dir = root / "tmp"
        second_cmd = f'mkdir "{second_dir.as_posix()}"'
        second = env.execute(second_cmd, allow_cwd_fallback=True)
        assert second.get("mangled_paths") == [str(second_dir)], second
        assert second_cmd in caplog.text
        assert first_cmd not in caplog.text

        third = env.execute("echo innocent", allow_cwd_fallback=True)
        assert not third.get("mangled_paths"), third

    @pytest.mark.platforms("windows")
    def test_background_completion_names_the_command_that_created_the_folder(
        self, tmp_path, monkeypatch,
    ):
        """A background session snapped before it starts names itself when it exits."""
        import terminal_backends.mangled_paths as mp
        from terminal_backends.process_registry import ProcessRegistry, ProcessSession

        root = tmp_path / "drive"
        root.mkdir()
        monkeypatch.setattr(mp, "fixed_drive_roots", lambda: [str(root)])
        mp.reset_for_tests()
        session = ProcessSession(id="proc_test", command="mkdir /tmp/x")
        ProcessRegistry._stamp_mangled_before(session)
        made = root / "tmp"
        made.mkdir()
        ProcessRegistry._attach_mangled_paths(session)
        assert ProcessRegistry._mangled_completion_fields(session) == {
            "mangled_paths": [str(made)],
        }
        ProcessRegistry._attach_mangled_paths(session)
        assert session.mangled_paths == [str(made)]

