"""Pick the eval copy's look before the call opens (t_87bb7820, case c).

Looks shipped with the 11/28 install: the call page only loads a set when a look
is picked, and the call never writes one itself (avatar_map/look.py). A sandbox
that has never picked one opens the call on "Pick a look", "Her moves · 0 ready"
and no video, so the call frame can never become ready.

A real, already set-up Desktop has a look. This seeds the same thing through the
product's own writer (look.pick_look), so an unknown id or a skin with no ready
clip is refused before any store is created.

usage: seed-look.py <media_root> <hermes_home> <library_dir> <look_id>
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


def _import_avatar_map(media_root: Path) -> None:
    """The checkout keeps force_media_core beside avatar_map; install.py copies it inside.
    Give the package its runtime shape so the product's own modules import here too."""
    core = media_root / "force_media_core"
    if not core.is_dir():
        raise SystemExit(f"no force_media_core under {media_root}")
    if str(media_root) not in sys.path:
        sys.path.insert(0, str(media_root))
    name = "avatar_map.force_media_core"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, core / "__init__.py",
                                                      submodule_search_locations=[str(core)])
        if spec is None or spec.loader is None:
            raise SystemExit(f"could not load {core}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    import avatar_map
    setattr(avatar_map, "force_media_core", sys.modules[name])


def pick(media_root: Path, home: Path, library_dir: Path, look: str) -> str:
    _import_avatar_map(media_root)
    from avatar_map.look import LookRefused, PICK_A_LOOK, list_skin_ids, pick_look, read_picked, skin_ready
    from avatar_map.ops import OpStore

    # Validate before the store exists: a refused pick must leave no ops.db behind.
    if not look:
        raise SystemExit(PICK_A_LOOK)
    if look not in list_skin_ids(library_dir):
        raise SystemExit(f"No look named {look}")
    if not skin_ready(library_dir, look):
        raise SystemExit("no clips yet: make a still pack in this look")

    store = OpStore(home / "avatar-map" / "ops.db")
    try:
        pick_look(store, library_dir, look)
    except LookRefused as exc:
        raise SystemExit(str(exc)) from None
    picked = read_picked(store)
    if picked != look:
        raise SystemExit(f"the store did not keep the pick (wrote {picked!r})")
    return look


def main() -> None:
    if len(sys.argv) != 5:
        raise SystemExit("usage: seed-look.py <media_root> <hermes_home> <library_dir> <look_id>")
    media_root, home, library_dir, look = (Path(sys.argv[1]), Path(sys.argv[2]),
                                            Path(sys.argv[3]), sys.argv[4])
    print(pick(media_root, home, library_dir, look))


if __name__ == "__main__":
    main()
