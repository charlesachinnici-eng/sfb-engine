from __future__ import annotations

import os
import secrets
import sys
import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from engine.scenario_loader import (
    ScenarioTemplate,
    load_scenario_catalog,
    load_scenario_template,
    save_custom_scenario,
)
from engine.ship_loader import (
    ShipTemplate,
    load_ship_catalog,
    load_ship_template,
    save_custom_ship,
)
from engine.skin_loader import (
    SkinTemplate,
    delete_custom_skin,
    load_skin_catalog,
    load_skin_template,
    save_custom_skin,
    skin_to_dict,
)
from server.room_manager import RoomManager

BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
WEB_DIR = BASE_DIR / "web"

app = FastAPI(title="Star Fleet Battles Engine")
app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

_db_path = os.getenv("SFB_DB_PATH")
rooms = RoomManager(db_path=_db_path if _db_path else None)

# Map web/app.js shorthand command names onto MatchRoom's canonical SQLite-persisted commands
WS_COMMAND_ALIASES: dict[str, str] = {
    "SUBMIT_MOVE": "MOVE_UNIT",
    "COMMIT_ACTIVITY": "COMMIT_IMPULSE_ACTIVITY",
    "COMMIT_FIRE": "COMMIT_DIRECT_FIRE",
    "DECLARE_EMERGENCY_DECEL": "EMERGENCY_DECEL",
    "DECLARE_ERRATIC_MANEUVER": "ERRATIC_MANEUVER",
    "LOCK_TRACTOR": "ESTABLISH_TRACTOR",
    "IDENTIFY_SEEKING_WEAPON": "IDENTIFY_SEEKING",
    "LAB_SCAN": "IDENTIFY_SEEKING",
    "TAC": "TACTICAL_MANEUVER",
}


class CreateMatchRequest(BaseModel):
    match_id: str | None = Field(default=None, min_length=1, max_length=64)
    scenario_id: str | None = Field(default=None, max_length=64)
    enable_seeking_weapons: bool = True


def _ship_summary(tpl: ShipTemplate) -> dict[str, Any]:
    if hasattr(tpl, "summary_dict"):
        return tpl.summary_dict()
    return {
        "ship_id": tpl.ship_id,
        "name": tpl.name,
        "empire": tpl.empire,
        "size_class": tpl.size_class,
    }


# ---------------------------------------------------------------------------
# Health & HTML Page Routes
# ---------------------------------------------------------------------------

@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/")
async def index_page() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.get("/shipbuilder")
async def shipbuilder_page() -> FileResponse:
    return FileResponse(WEB_DIR / "shipbuilder.html")


@app.get("/scenariobuilder")
async def scenariobuilder_page() -> FileResponse:
    return FileResponse(WEB_DIR / "scenariobuilder.html")


@app.get("/skinbuilder")
async def skinbuilder_page() -> FileResponse:
    return FileResponse(WEB_DIR / "skinbuilder.html")


# ---------------------------------------------------------------------------
# UI Skin Catalog & Designer REST API
# ---------------------------------------------------------------------------

@app.get("/api/skins")
async def list_skins() -> dict[str, Any]:
    """List all built-in and custom species UI skins from data/skins/."""
    catalog = load_skin_catalog()
    return {"skins": [skin_to_dict(tpl, src) for tpl, src in catalog.values()]}


@app.post("/api/skins/validate")
async def validate_skin(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        tpl = SkinTemplate.model_validate(payload)
    except ValidationError as exc:
        return {"valid": False, "errors": exc.errors(include_context=False)}
    return {"valid": True, "skin_id": tpl.skin_id, "name": tpl.name, "species": tpl.species}


@app.get("/api/skins/{skin_id}")
async def get_skin(skin_id: str) -> dict[str, Any]:
    try:
        tpl, src = load_skin_template(skin_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return skin_to_dict(tpl, src)


@app.post("/api/skins")
async def create_or_update_skin(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        tpl = SkinTemplate.model_validate(payload)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors(include_context=False)) from exc
    saved_path = save_custom_skin(tpl)
    return {
        "saved": True,
        "skin_id": tpl.skin_id,
        "path": str(saved_path),
        "skin": skin_to_dict(tpl, "custom"),
    }


@app.delete("/api/skins/{skin_id}")
async def remove_custom_skin(skin_id: str) -> dict[str, Any]:
    try:
        deleted = delete_custom_skin(skin_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Custom skin {skin_id!r} not found.")
    return {"deleted": True, "skin_id": skin_id.strip().lower()}


# ---------------------------------------------------------------------------
# Scenario Catalog & Builder REST API
# ---------------------------------------------------------------------------

@app.get("/api/scenarios")
async def list_scenarios() -> dict[str, Any]:
    """List all built-in and custom scenarios from data/scenarios/."""
    catalog = load_scenario_catalog()
    return {"scenarios": [s.summary_dict() for s in catalog.values()]}


@app.post("/api/scenarios/validate")
async def validate_scenario(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        tpl = ScenarioTemplate.model_validate(payload)
    except ValidationError as exc:
        return {"valid": False, "errors": exc.errors()}
    return {"valid": True, "summary": tpl.summary_dict()}


@app.get("/api/scenarios/{scenario_id}")
async def get_scenario(scenario_id: str) -> dict[str, Any]:
    try:
        tpl = load_scenario_template(scenario_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return tpl.model_dump(mode="json")


@app.post("/api/scenarios")
async def create_or_update_scenario(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        tpl = ScenarioTemplate.model_validate(payload)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors()) from exc
    saved_path = save_custom_scenario(tpl)
    return {
        "saved": True,
        "scenario_id": tpl.scenario_id,
        "path": str(saved_path),
        "summary": tpl.summary_dict(),
    }


# ---------------------------------------------------------------------------
# Ship Catalog & Shipbuilder REST API
# ---------------------------------------------------------------------------

@app.get("/api/ships")
async def list_ships() -> dict[str, Any]:
    """List all built-in and custom ship templates from data/ships/."""
    catalog = load_ship_catalog()
    return {"ships": [_ship_summary(s) for s in catalog.values()]}


@app.post("/api/ships/validate")
async def validate_ship(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        tpl = ShipTemplate.model_validate(payload)
    except ValidationError as exc:
        return {"valid": False, "errors": exc.errors()}
    return {"valid": True, "summary": _ship_summary(tpl)}


@app.get("/api/ships/{ship_id}")
async def get_ship(ship_id: str) -> dict[str, Any]:
    try:
        tpl = load_ship_template(ship_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return tpl.model_dump(mode="json")


@app.post("/api/ships")
async def create_or_update_ship(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        tpl = ShipTemplate.model_validate(payload)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors()) from exc
    saved_path = save_custom_ship(tpl)
    return {
        "saved": True,
        "ship_id": tpl.ship_id,
        "path": str(saved_path),
        "summary": _ship_summary(tpl),
    }


# ---------------------------------------------------------------------------
# Match Lobby, Reset & Combat Log REST API
# ---------------------------------------------------------------------------

@app.get("/api/matches")
async def list_matches() -> dict[str, Any]:
    return {"matches": rooms.list_matches()}


@app.post("/api/matches", status_code=201)
async def create_match(req: CreateMatchRequest) -> dict[str, Any]:
    match_id = req.match_id or f"match-{secrets.token_hex(3)}"
    try:
        room = rooms.get_or_create(
            match_id=match_id,
            enable_seeking_weapons=req.enable_seeking_weapons,
            scenario_id=req.scenario_id,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    eng = room.engine
    return {
        "match_id": eng.match_id,
        "scenario_id": eng.scenario_id,
        "turn": eng.turn,
        "impulse": eng.impulse,
        "phase": eng.phase,
    }


@app.post("/api/matches/{match_id}/reset")
async def reset_match(match_id: str) -> dict[str, Any]:
    room = await rooms.reset_match(match_id)
    eng = room.engine
    return {
        "reset": True,
        "match_id": eng.match_id,
        "turn": eng.turn,
        "impulse": eng.impulse,
        "phase": eng.phase,
    }


@app.get("/api/matches/{match_id}/log", response_model=None)
async def get_match_log(
    match_id: str,
    role: str = Query(default="TABLE"),
    after_seq: int = Query(default=0, ge=0),
    limit: int | None = Query(default=None, ge=1),
    format: str = Query(default="json"),
) -> dict[str, Any] | PlainTextResponse:
    room = rooms.get_or_create(match_id)
    norm_role = role.upper()
    events = room.engine.get_combat_log(norm_role, after_seq=after_seq, limit=limit)

    if format.lower() in ("txt", "text"):
        header = f"SFB Combat Log — Match {match_id} ({norm_role})"
        lines = [header, "=" * len(header)]
        for ev in events:
            lines.append(
                f"#{ev['seq']:04d} [T{ev['turn']}.{ev['impulse']:02d} {ev['phase']}] "
                f"[{ev['category']}] {ev['text']}"
            )
        return PlainTextResponse(
            content="\n".join(lines) + "\n",
            headers={
                "Content-Disposition": f'attachment; filename="{match_id}_{norm_role.lower()}_log.txt"'
            },
        )

    return {
        "match_id": match_id,
        "role": norm_role,
        "events": events,
    }


# ---------------------------------------------------------------------------
# Authoritative WebSocket Endpoints (MatchRoom + SQLite Event Sourcing)
# ---------------------------------------------------------------------------

async def _handle_match_websocket(
    websocket: WebSocket,
    match_id: str,
    role: str,
    token: str | None = None,
    scenario_id: str | None = None,
) -> None:
    await websocket.accept()
    room = rooms.get_or_create(match_id, scenario_id=scenario_id)
    conn = await room.connect(websocket, role.upper(), token)
    try:
        while True:
            data = await websocket.receive_json()
            raw_type = str(data.get("type", "")).upper()
            raw_cmd = str(data.get("command", "")).upper() if raw_type == "COMMAND" else raw_type
            command = WS_COMMAND_ALIASES.get(raw_cmd, raw_cmd)
            if isinstance(data.get("payload"), dict):
                payload = data["payload"]
            else:
                payload = {k: v for k, v in data.items() if k not in ("type", "command")}

            result = room.handle_command(conn.role, command, payload)
            if result.get("broadcast"):
                await room.broadcast_state()
            else:
                await websocket.send_json(result)
    except WebSocketDisconnect:
        room.disconnect(websocket)


@app.websocket("/ws/{match_id}")
async def ws_match_query(
    websocket: WebSocket,
    match_id: str,
    role: str = Query(default="FED"),
    token: str | None = Query(default=None),
    scenario_id: str | None = Query(default=None),
) -> None:
    await _handle_match_websocket(websocket, match_id, role, token=token, scenario_id=scenario_id)


@app.websocket("/ws/{match_id}/{role}")
async def ws_match_path(
    websocket: WebSocket,
    match_id: str,
    role: str,
    token: str | None = Query(default=None),
    scenario_id: str | None = Query(default=None),
) -> None:
    await _handle_match_websocket(websocket, match_id, role, token=token, scenario_id=scenario_id)
    
@app.get("/api/reference")
async def get_reference_tables():
    data_dir = Path(__file__).resolve().parent.parent / "data"
    weapons_dir = data_dir / "weapons"
    out = {}
    for name in ("phasers", "heavy_weapons", "seeking_weapons"):
        p = weapons_dir / f"{name}.json"
        if p.exists():
            out[name] = json.loads(p.read_text(encoding="utf-8"))
    dac_path = data_dir / "dac.json"
    if dac_path.exists():
        out["dac"] = json.loads(dac_path.read_text(encoding="utf-8"))
    return out