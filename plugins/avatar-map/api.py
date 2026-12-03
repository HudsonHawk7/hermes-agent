"""The plugin's REST side, which Hermes mounts at /api/plugins/avatar-map/ from dashboard/plugin_api.py: the call
screen answers a cue on /ack and reports on /state; Her moves reads /library and keeps named routes on /routes."""
import json
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from .force_media_core.settings import SettingsError
from .manifest import ManifestError
from .routes import RouteRefused
from .library_kind import scope_for
from .service import is_open

# An ack carries an op id, ok, what was queued and a few ids; anything bigger is not an ack.
ACK_MAX_BYTES = 16 * 1024


def _error(status, message):
    return JSONResponse(status_code=status, content={"ok": False, "error": message})


def _status_for(exc):
    if isinstance(exc, SettingsError):
        return 503
    if isinstance(exc, (RouteRefused, ManifestError)) and (
            str(exc).startswith("no set named") or str(exc).startswith("no segment")):
        return 404
    return 400


def make_router(service, *, companions_home=None, companions_root=None):
    router = APIRouter()

    @router.get("/companions")
    def companions():
        home, root = _companion_places(companions_home, companions_root)
        if home is None:
            return _error(503, "companion profiles are not readable")
        return scope_for(home, root)

    @router.post("/ack")
    def ack(payload: dict):
        if len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) > ACK_MAX_BYTES:
            return _error(413, f"the ack is over {ACK_MAX_BYTES // 1024} KB; send only the fields the cue asked for")
        op_id = payload.get("opId")
        if not isinstance(op_id, str) or not service.store.ack(op_id, payload):
            return _error(404, f"no op {op_id} is waiting")
        return {"ok": True}

    @router.get("/state")
    def state():
        current = service.store.state()
        return {"open": is_open(current), "state": current}

    @router.post("/state")
    def set_state(payload: dict):
        return service.state_posted(payload)

    @router.get("/library")
    def library():
        answer = service.library({})
        return answer if answer["ok"] else _error(503 if "is not set" in answer["error"] else 400, answer["error"])

    @router.get("/settings")
    def settings():
        try:
            return service.settings()
        except Exception as exc:  # the config reader is Hermes's; a broken config.yaml must be named, not a 500
            return _error(503, f"this profile's config could not be read: {exc}")

    @router.put("/settings")
    def save_settings(payload: dict):
        try:
            return service.save_settings(payload.get("values"))
        except RouteRefused as exc:
            return _error(400, str(exc))

    @router.get("/looks")
    def looks():
        try:
            return service.looks()
        except (SettingsError, ManifestError, RouteRefused) as exc:
            return _error(_status_for(exc), str(exc))

    @router.put("/look")
    def pick_look(payload: dict):
        if not isinstance(payload, dict) or not isinstance(payload.get("look"), str):
            return _error(400, "give a look")
        try:
            scene = payload.get("sceneSet") if isinstance(payload.get("sceneSet"), str) else None
            return service.pick_look(payload["look"], scene)
        except (SettingsError, ManifestError, RouteRefused) as exc:
            return _error(_status_for(exc), str(exc))

    @router.get("/packs")
    def packs(look: str | None = None):
        try:
            return service.packs(look)
        except (SettingsError, ManifestError, RouteRefused) as exc:
            return _error(_status_for(exc), str(exc))

    @router.post("/packs")
    def make_pack(payload: dict):
        if not isinstance(payload, dict) or not isinstance(payload.get("look"), str):
            return _error(400, "give a look")
        try:
            return service.make_pack(payload["look"], payload.get("name"))
        except (SettingsError, ManifestError, RouteRefused) as exc:
            return _error(_status_for(exc), str(exc))

    @router.post("/packs/still")
    def add_still(payload: dict):
        if not isinstance(payload, dict) or not isinstance(payload.get("look"), str) or not isinstance(payload.get("pack"), str) or not isinstance(payload.get("src"), str):
            return _error(400, "give look, pack and src")
        try:
            return service.add_still(payload["look"], payload["pack"], payload["src"])
        except (SettingsError, ManifestError, RouteRefused) as exc:
            return _error(_status_for(exc), str(exc))

    @router.post("/packs/anchor")
    def pick_anchor(payload: dict):
        if not isinstance(payload, dict) or not isinstance(payload.get("look"), str) or not isinstance(payload.get("pack"), str) or not isinstance(payload.get("still"), str) or not isinstance(payload.get("sceneSet"), str):
            return _error(400, "give look, pack, still and sceneSet")
        try:
            return service.pick_anchor(payload["look"], payload["pack"], payload["still"], payload["sceneSet"])
        except (SettingsError, ManifestError, RouteRefused) as exc:
            return _error(_status_for(exc), str(exc))

    @router.get("/clips")
    def clips(sceneSet: str | None = None, look: str | None = None):
        try:
            return service.clips(sceneSet, look)
        except (SettingsError, ManifestError, RouteRefused) as exc:
            return _error(_status_for(exc), str(exc))

    @router.get("/routes")
    def routes(sceneSet: str):
        try:
            return service.routes(sceneSet)
        except (SettingsError, ManifestError, RouteRefused) as exc:
            return _error(_status_for(exc), str(exc))

    @router.put("/routes")
    def save(payload: dict):
        set_id, named = payload.get("sceneSet"), payload.get("routes")
        if not isinstance(set_id, str) or not isinstance(named, dict):
            return _error(400, "give sceneSet and a routes object")
        try:
            return service.save(set_id, named)
        except (SettingsError, ManifestError, RouteRefused) as exc:
            return _error(_status_for(exc), str(exc))

    @router.post("/segments/approve")
    def approve(payload: dict):
        return _review(service, "approve", payload)

    @router.put("/segments/tags")
    def tags(payload: dict):
        set_id, segment_id = payload.get("sceneSet"), payload.get("segment")
        if not isinstance(set_id, str) or not isinstance(segment_id, str) or not isinstance(payload.get("tags"), dict):
            return _error(400, "give sceneSet, segment and a tags object")
        try:
            return service.tag_clip(set_id, segment_id, payload["tags"])
        except (SettingsError, ManifestError, RouteRefused) as exc:
            return _error(_status_for(exc), str(exc))

    @router.post("/segments/reject")
    def reject(payload: dict):
        return _review(service, "reject", payload)

    @router.post("/moves/queue")
    def queue_take(payload: dict):
        if not isinstance(payload, dict):
            return _error(400, "give words and fromPose")
        answer = service.queue_take(payload)
        if not answer.get("ok"):
            return _error(400, answer.get("error") or "could not queue that take")
        return answer

    @router.get("/moves/chips")
    def call_chips():
        try:
            return service.call_chips()
        except (SettingsError, ManifestError, RouteRefused) as exc:
            return _error(_status_for(exc), str(exc))

    @router.get("/moves/quote")
    def quote_move():
        try:
            return service.quote_move()
        except (SettingsError, ManifestError, RouteRefused) as exc:
            return _error(_status_for(exc), str(exc))

    @router.post("/moves/render")
    def render_move(payload: dict):
        if not isinstance(payload, dict):
            return _error(400, "give words and the price line that was shown")
        answer = service.render_move(payload)
        if not answer.get("ok"):
            return _error(400, answer.get("error") or "could not render that move")
        return answer

    return router


def _companion_places(home, root):
    if home is not None:
        found = Path(home)
        if not found.is_dir():
            return None, None
        return found, Path(root) if root is not None else None
    try:
        from hermes_constants import get_hermes_home
    except ImportError:
        return None, None
    found = Path(get_hermes_home())
    if not found.is_dir():
        return None, None
    parent = found.parent
    return found, parent if parent.name == "profiles" else None


def _review(service, action, payload):
    set_id, segment_id = payload.get("sceneSet"), payload.get("segment")
    if not isinstance(set_id, str) or not isinstance(segment_id, str):
        return _error(400, "give sceneSet and segment")
    words = payload.get("words")
    try:
        if action == "approve":
            return service.review(action, set_id, segment_id, words)
        return service.review(action, set_id, segment_id)
    except (SettingsError, ManifestError, RouteRefused) as exc:
        return _error(_status_for(exc), str(exc))
