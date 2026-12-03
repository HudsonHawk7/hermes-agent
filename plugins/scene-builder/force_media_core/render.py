"""The chat tool's picture outside a chat, for a profile's own scripts (her nightly routine), so both make the same
picture: same settings, same key, same child environment.

  <hermes venv python> -m force_media_core.render --profile <profile> --aspect portrait --prompt "<text>"
      [--reference <picture>] ...

Run it from the installed plugin folder (``profiles/<p>/plugins/image_gen/sogni``) under Hermes' own Python. Prints
only the saved file's absolute path; on failure prints "<error type>: <message>" to stderr and exits 1 (a usage error
exits 2)."""
import argparse
import os
import sys

from . import sogni
from .errors import error_type
from .jobs import run_child

ASPECTS = ("portrait", "landscape", "square")


def hermes_profile(profile):
    """Config, key reader and child environment through Hermes' own modules, as the provider gets them in a routed
    gateway turn: the profile folder from Hermes' validated name, and secrets from that profile's own scope only,
    never from this process's environment (a Windows user variable must not stand in for the profile's key)."""
    from hermes_cli.profiles import get_profile_dir

    home = get_profile_dir(profile)
    if not (home / "config.yaml").is_file():
        raise FileNotFoundError(f"profile {profile} has no config.yaml at {home}")
    os.environ["HERMES_HOME"] = str(home)
    from agent.secret_scope import build_profile_secret_scope
    from hermes_cli.config import load_config_readonly
    from tools.environments.local import build_subprocess_env

    secrets = build_profile_secret_scope(home)

    def child_env(key):
        return sogni.child_environment(build_subprocess_env(scrub_secrets=True, strip_launch_profile=True), home, key)

    return load_config_readonly(), str(home), lambda name: secrets.get(name, ""), child_env


def main(argv=None, *, load=hermes_profile, cli=None, runner=run_child):
    parser = argparse.ArgumentParser(prog="python -m force_media_core.render", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--aspect", required=True, choices=ASPECTS)
    parser.add_argument("--prompt", required=True, help="use --prompt=<text> when the text starts with a dash")
    parser.add_argument("--reference", action="append", default=[], help="a local picture; repeat for a second")
    args = parser.parse_args(argv)
    if not args.prompt.strip():
        parser.error("--prompt is empty")
    try:
        cfg, profile_home, read_secret, child_env = load(args.profile)
        picture = sogni.make_picture(cfg, profile_home, read_secret, child_env, prompt=args.prompt.strip(),
                                     aspect=args.aspect, reference_image_urls=args.reference, cli=cli,
                                     runner=runner)
    except Exception as exc:
        print(f"{error_type(exc)}: {exc}", file=sys.stderr)
        return 1
    print(picture["path"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
