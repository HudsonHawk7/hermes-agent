"""HTTP routes for recipes, quote, send, results and swatches.

Hermes mounts this at /api/plugins/scene-builder/. Every folder comes from the
profile's `scene_builder.*` settings through `settings.Settings`; a missing
key answers 503 with the setting's name so the pane can show Not set up.
"""
from fastapi import APIRouter, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
import base64
import json
from pathlib import Path

from . import cast as cast_mod
from .library_kind import is_test_library, scope_for
from .errors import SceneBuilderError
from . import estimate as estimate_mod
from . import limits as limits_mod
from . import options as options_mod
from . import live
from . import quote as quote_mod
from . import refine as refine_mod
from . import recipes
from . import results as results_mod
from . import send as send_mod
from .settings import Settings
from . import style_http
from . import swatches as swatch_mod


def _http(exc: SceneBuilderError):
    return JSONResponse(
        status_code=exc.status,
        content={"error": str(exc), "field": exc.field},
    )


def make_router(config_reader, profile=None, *, limits_reader=None, estimator=None, active_style_writer=None, companions_home=None, companions_root=None):
    """`config_reader()` returns the profile's config dict (hermes `load_config_readonly`).

    ``profile`` is ``(home, read_secret, child_env)`` for the CLI cost estimate (None: the quote names that
    no key is wired). ``limits_reader(model)`` and ``estimator(engine, seconds, refs)`` replace the CLI
    readers in tests. ``active_style_writer(style_id)`` writes `force_media.active_style` (None turns it off).
    """
    settings = Settings(config_reader)
    router = APIRouter()

    @router.get("/companions")
    def companions():
        home, root = _companion_places(companions_home, companions_root)
        if home is None:
            return JSONResponse(status_code=503, content={"ok": False, "error": "companion profiles are not readable"})
        return scope_for(home, root)

    @router.get("/library-kind")
    def library_kind():
        cfg = config_reader() or {}
        avatar = cfg.get("avatar_map") if isinstance(cfg, dict) else None
        directory = avatar.get("library_dir") if isinstance(avatar, dict) else ""
        return {"libraryDir": directory or "", "fixture": is_test_library(directory)}

    read_limits = limits_reader or limits_mod.model_limits

    def default_estimator(engine, seconds, refs, frames=None):
        # Holds (missing face file, unset cast_root with refs) are decided in quote_scene before this
        # runs. This only looks a face up when the cast folder is set, so it never hands the CLI ref=None
        # for a tapped id.
        ref = None
        cfg = settings._cfg()
        if refs and cast_mod.cast_root_of(cfg):
            ref = cast_mod.face_path(cfg, refs[0])
        size = None
        frame = engine.get("size") if isinstance(engine.get("size"), dict) else {}
        for key in ("portrait", "landscape"):
            if engine.get("frame") == key and isinstance(frame.get(key), list) and len(frame[key]) == 2:
                size = frame[key]
        return estimate_mod.cli_estimate(engine, seconds, profile=profile, frames=frames, size=size, ref=ref)

    estimate = estimator or default_estimator

    @router.get("/recipes")
    def list_recipes():
        try:
            store = settings.recipes_root
            src = Path(settings.md_mirror_root)
            if src.is_dir():
                recipes.import_md_folder(src, store)
            return {"recipes": recipes.list_recipes(store)}
        except SceneBuilderError as exc:
            return _http(exc)

    @router.get("/recipes/{rec_id}")
    def get_recipe(rec_id: str):
        try:
            store = settings.recipes_root
            recipes.seed_pinned(store)
            return recipes.load_recipe(store, rec_id)
        except SceneBuilderError as exc:
            return _http(exc)

    @router.post("/recipes")
    async def save_recipe(request: Request):
        try:
            body = await request.json()
            return recipes.save_recipe(body, settings.recipes_root, settings.md_mirror_root)
        except SceneBuilderError as exc:
            return _http(exc)

    @router.post("/recipes/import")
    async def import_recipes(request: Request):
        try:
            body = await request.json()
            src = (body or {}).get("from")
            if not src:
                raise SceneBuilderError(400, "missing required field: from", field="from")
            return recipes.import_md_folder(src, settings.recipes_root)
        except SceneBuilderError as exc:
            return _http(exc)

    @router.post("/quote")
    async def quote(request: Request):
        try:
            body = await request.json()
            return quote_mod.quote_scene(body, limits=read_limits, estimator=estimate, config=settings._cfg())
        except SceneBuilderError as exc:
            return _http(exc)

    @router.get("/limits")
    def limits(model: str = ""):
        try:
            return read_limits(model)
        except SceneBuilderError as exc:
            return _http(exc)

    @router.get("/options")
    def get_options():
        try:
            return options_mod.load_catalog(settings.recipes_root)
        except SceneBuilderError as exc:
            return _http(exc)

    @router.post("/options")
    async def add_option(request: Request):
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise SceneBuilderError(400, "body must be an object")
            return options_mod.add_option(settings.recipes_root, body.get("group"), body.get("label"))
        except SceneBuilderError as exc:
            return _http(exc)

    @router.get("/cast")
    def get_cast():
        return cast_mod.members(settings._cfg())

    @router.get("/cast/{character_id}/face")
    def get_face(character_id: str):
        # JSON, not a raw PNG. The packaged Desktop door (ctx.rest) JSON.parses every body, so a
        # PNG comes back as the parse error and the tile stays "face not shown".
        try:
            data, media = cast_mod.face_bytes(settings._cfg(), character_id)
        except SceneBuilderError as exc:
            return _http(exc)
        return {"media": media, "base64": base64.b64encode(data).decode("ascii")}

    @router.post("/send")
    async def send(request: Request, x_hermes_profile: str | None = Header(default=None)):
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise SceneBuilderError(400, "body must be an object")
            payload = dict(body)
            header = (x_hermes_profile or "").strip()
            if header:
                payload["focusedProfile"] = header
            return send_mod.send_scene(payload, results_root=settings.results_dir, config=settings._cfg(),
                                       limits=read_limits, estimator=estimate)
        except SceneBuilderError as exc:
            return _http(exc)

    @router.post("/refine")
    async def refine(request: Request):
        try:
            body = await request.json()
            return refine_mod.refine_scene(
                body,
                results_root=settings.results_dir,
                limits=read_limits,
                estimator=estimate,
                config=settings._cfg(),
            )
        except SceneBuilderError as exc:
            return _http(exc)

    @router.post("/refine/always")
    async def refine_always(request: Request):
        try:
            body = await request.json()
            return refine_mod.always_do(settings._cfg(), body)
        except SceneBuilderError as exc:
            return _http(exc)

    @router.get("/results")
    def list_results():
        try:
            return {"results": results_mod.list_results(settings.results_dir)}
        except SceneBuilderError as exc:
            return _http(exc)

    @router.get("/swatch-root")
    def swatch_root():
        try:
            root = settings.swatch_root
        except SceneBuilderError as exc:
            return _http(exc)
        as_posix = str(root).replace("\\", "/")
        return {
            "swatchRoot": as_posix,
            "onSharedS": as_posix.lower().startswith("s:/forceagents/shared"),
        }

    @router.get("/swatch-batch/catalog")
    def swatch_catalog():
        return {"items": swatch_mod.catalog()}

    @router.post("/swatch-batch/quote")
    async def swatch_quote(request: Request):
        try:
            body = await request.json()
            if not isinstance(body, dict):
                body = {}
            return swatch_mod.quote_batch(body, swatch_dir=settings.swatch_root, config=settings._cfg())
        except SceneBuilderError as exc:
            return _http(exc)

    @router.post("/swatch-batch/run")
    async def swatch_run(request: Request):
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise SceneBuilderError(400, "body must be an object")
            return swatch_mod.run_batch(body, swatch_dir=settings.swatch_root, config=settings._cfg())
        except SceneBuilderError as exc:
            return _http(exc)

    @router.get("/swatch-batch/ledger")
    def swatch_ledger():
        try:
            return swatch_mod.load_ledger(swatch_dir=settings.swatch_root)
        except SceneBuilderError as exc:
            return _http(exc)

    def _style_cfg():
        return settings._cfg()

    @router.get("/styles")
    def list_styles_route():
        try:
            return style_http.list_payload(_style_cfg())
        except SceneBuilderError as exc:
            return _http(exc)

    @router.get("/styles/{style_id}")
    def get_style(style_id: str):
        try:
            return style_http.detail_payload(_style_cfg(), style_id)
        except SceneBuilderError as exc:
            return _http(exc)

    @router.post("/styles/{style_id}/versions")
    async def post_style_version(style_id: str, request: Request):
        try:
            body = await request.json()
            return style_http.save_next(_style_cfg(), style_id, body)
        except SceneBuilderError as exc:
            return _http(exc)
        except (json.JSONDecodeError, UnicodeDecodeError, RequestValidationError):
            return _http(SceneBuilderError(400, "body must be JSON"))

    @router.post("/active-style")
    async def post_active_style(request: Request):
        try:
            body = await request.json()
            return style_http.set_active(_style_cfg(), body, active_style_writer)
        except SceneBuilderError as exc:
            return _http(exc)
        except (json.JSONDecodeError, UnicodeDecodeError, RequestValidationError):
            return _http(SceneBuilderError(400, "body must be JSON"))

    @router.post("/styles/drafts")
    async def post_style_draft(request: Request):
        try:
            body = await request.json()
            return style_http.post_draft(_style_cfg(), body)
        except SceneBuilderError as exc:
            return _http(exc)
        except (json.JSONDecodeError, UnicodeDecodeError, RequestValidationError):
            return _http(SceneBuilderError(400, "body must be JSON"))

    @router.post("/styles/{style_id}/feedback")
    async def post_style_feedback(style_id: str, request: Request):
        try:
            body = await request.json()
            return style_http.post_feedback(_style_cfg(), style_id, body)
        except SceneBuilderError as exc:
            return _http(exc)
        except (json.JSONDecodeError, UnicodeDecodeError, RequestValidationError):
            return _http(SceneBuilderError(400, "body must be JSON"))

    def _take_quote(args):
        kind = args.get("kind") if isinstance(args, dict) else None
        return live.quote(
            {"kind": kind, "parts": 1},
            settings.recipes_root,
            config=settings._cfg(),
        )

    @router.post("/styles/{style_id}/takes")
    async def post_style_take(style_id: str, request: Request):
        try:
            body = await request.json()
            return style_http.post_take(_style_cfg(), style_id, body, _take_quote, measured=False)
        except SceneBuilderError as exc:
            return _http(exc)
        except (json.JSONDecodeError, UnicodeDecodeError, RequestValidationError):
            return _http(SceneBuilderError(400, "body must be JSON"))

    @router.post("/styles/{style_id}/save")
    async def post_style_save(style_id: str, request: Request):
        try:
            body = await request.json()
            return style_http.save_draft(_style_cfg(), style_id, body)
        except SceneBuilderError as exc:
            return _http(exc)
        except (json.JSONDecodeError, UnicodeDecodeError, RequestValidationError):
            return _http(SceneBuilderError(400, "body must be JSON"))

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
