"""Temple Guard dashboard API — mounted at /api/plugins/temple_guard/.

Every route reads or logs. None of them runs an action: taps record intent and
answer "v2", and the only writes are to the user's own config and the audit log.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)
router = APIRouter()


class TapBody(BaseModel):
    id: str = Field(min_length=1)
    action: str = Field(min_length=1)


class WatchBody(BaseModel):
    on: bool


class EgressBody(BaseModel):
    mode: Optional[str] = None


class ModelOffer(BaseModel):
    model: Optional[str] = None


class ModelPin(BaseModel):
    pin: Optional[dict[str, Any]] = None


@router.get("/status")
def get_status() -> dict[str, Any]:
    from plugins.temple_guard import service

    return service.status()


@router.post("/scan")
def post_scan(force: bool = False) -> dict[str, Any]:
    from plugins.temple_guard import service

    return service.run_cycle(force=force)


@router.get("/alerts")
def get_alerts() -> dict[str, Any]:
    from plugins.temple_guard import service

    status = service.status()
    return {"alerts": status["alerts"], "generated": status["alerts_generated"]}


@router.post("/tap")
def post_tap(body: TapBody) -> dict[str, Any]:
    from plugins.temple_guard import service

    return service.tap(body.id, body.action)


@router.get("/chain")
def get_chain() -> dict[str, Any]:
    from plugins.temple_guard import audit

    return audit.verify().as_dict()


@router.post("/chain/check")
def post_chain_check() -> dict[str, Any]:
    from plugins.temple_guard import service

    return service.verify_chain()


@router.post("/watch")
def post_watch(body: WatchBody) -> dict[str, Any]:
    from plugins.temple_guard import service

    return service.set_watch(body.on)


@router.post("/egress")
def post_egress(body: EgressBody) -> dict[str, Any]:
    from plugins.temple_guard import service

    result = service.set_egress(body.mode)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error"))
    return result


@router.post("/model/offer")
def post_model_offer(body: Optional[ModelOffer] = None) -> dict[str, Any]:
    from plugins.temple_guard import service

    return service.stage_model_update(body.model if body else None)


@router.post("/model/pin")
def post_model_pin(body: ModelPin) -> dict[str, Any]:
    from plugins.temple_guard import service

    result = service.set_model_pin(body.pin)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail="; ".join(result.get("reasons") or []))
    return result


@router.get("/start-check")
def get_start_check() -> dict[str, Any]:
    from plugins.temple_guard import service

    return service.verify_start()
