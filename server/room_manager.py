from __future__ import annotations

import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import WebSocket

from engine.game_loop import GameEngine, Owner, Role
from server.storage import MatchStore

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "sfb_matches.db"


@dataclass
class ClientConn:
    websocket: WebSocket
    role: Role
    token: str


class MatchRoom:
    def __init__(
        self,
        match_id: str,
        store: MatchStore,
        enable_seeking_weapons: bool = True,
        scenario_id: str | None = None,
    ) -> None:
        self.match_id = match_id
        self.store = store
        self.clients: dict[WebSocket, ClientConn] = {}
        self.tokens: dict[str, Role] = {}

        record = self.store.get_match(match_id)
        if record is None:
            seed = secrets.randbits(31)
            record = self.store.create_match(
                match_id=match_id,
                seed=seed,
                enable_seeking_weapons=enable_seeking_weapons,
                scenario_id=scenario_id,
            )

        self.seed = record.seed
        self.scenario_id = record.scenario_id
        self.enable_seeking_weapons = record.enable_seeking_weapons
        self.engine = GameEngine(
            match_id=match_id,
            seed=self.seed,
            enable_seeking_weapons=self.enable_seeking_weapons,
            scenario_id=self.scenario_id,
        )
        self._load_persisted_state()

    def _load_persisted_state(self) -> None:
        """Restore player session tokens and replay all persisted commands deterministically."""
        stored_tokens = self.store.load_tokens(self.match_id)
        self.tokens = {tok: role for tok, role in stored_tokens.items()}  # type: ignore[misc]

        for entry in self.store.load_commands(self.match_id):
            result = self._dispatch_engine(entry.role, entry.command, entry.payload)  # type: ignore[arg-type]
            if result.get("type") != "ACK":
                raise RuntimeError(
                    f"Replay error in match {self.match_id!r} at cmd #{entry.id} "
                    f"({entry.command}): {result}"
                )

    def reset(
        self,
        enable_seeking_weapons: bool | None = None,
        scenario_id: str | None = None,
    ) -> None:
        """Delete match history from SQLite and start a fresh Turn 1 in-place."""
        seeking = (
            self.enable_seeking_weapons
            if enable_seeking_weapons is None
            else enable_seeking_weapons
        )
        scen = self.scenario_id if scenario_id is None else scenario_id
        self.store.delete_match(self.match_id)
        self.seed = secrets.randbits(31)
        self.scenario_id = scen
        self.enable_seeking_weapons = seeking
        self.store.create_match(
            match_id=self.match_id,
            seed=self.seed,
            enable_seeking_weapons=seeking,
            scenario_id=scen,
        )
        for conn in self.clients.values():
            self.store.save_token(self.match_id, conn.token, conn.role)
        self.tokens = {conn.token: conn.role for conn in self.clients.values()}
        self.engine = GameEngine(
            match_id=self.match_id,
            seed=self.seed,
            enable_seeking_weapons=seeking,
            scenario_id=scen,
        )

    def issue_or_verify_token(self, role: Role, token: str | None) -> str:
        if token and self.tokens.get(token) == role:
            return token
        new_token = secrets.token_urlsafe(16)
        self.tokens[new_token] = role
        self.store.save_token(self.match_id, new_token, role)
        return new_token

    async def connect(self, ws: WebSocket, role: Role, token: str | None) -> ClientConn:
        verified = self.issue_or_verify_token(role, token)
        conn = ClientConn(websocket=ws, role=role, token=verified)
        self.clients[ws] = conn
        await ws.send_json(
            {"type": "WELCOME", "match_id": self.match_id, "role": role, "token": verified}
        )
        await self.send_snapshot(conn)
        return conn

    def disconnect(self, ws: WebSocket) -> None:
        self.clients.pop(ws, None)

    async def send_snapshot(self, conn: ClientConn) -> None:
        await conn.websocket.send_json(self.engine.project_for(conn.role))

    async def broadcast_state(self) -> None:
        stale: list[WebSocket] = []
        for ws, conn in list(self.clients.items()):
            try:
                await self.send_snapshot(conn)
            except Exception:
                stale.append(ws)
        for ws in stale:
            self.disconnect(ws)

    def _dispatch_engine(
        self, role: Role, command: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        if command == "PREVIEW_SHOT":
            return self.engine.preview_shot(payload)

        if role == "TABLE":
            return {"type": "ERROR", "message": "TABLE view is read-only."}

        if command == "END_GAME_PROPOSAL":
            return self.engine.submit_end_game_proposal(owner, payload)

        owner: Owner = role
        if command == "SUBMIT_EAF":
            return self.engine.submit_eaf(owner, payload)
        if command == "MOVE_UNIT":
            return self.engine.submit_move(owner, payload)
        if command == "TACTICAL_MANEUVER":
            return self.engine.submit_tactical_maneuver(owner, payload)
        if command == "LAUNCH_PROBE":
            return self.engine.submit_probe(owner, payload)
        if command == "ABANDON_SHIP":
            return self.engine.submit_abandon_ship(owner, payload)
        if command == "COMMIT_IMPULSE_ACTIVITY":
            return self.engine.commit_impulse_activity(owner, payload)
        if command == "COMMIT_DIRECT_FIRE":
            return self.engine.commit_direct_fire(owner, payload)
        if command == "SET_AUTO_PASS":
            return self.engine.set_auto_pass(owner, payload.get("max_range"))
        if command == "EMERGENCY_DECEL":
            return self.engine.declare_emergency_decel(owner, payload)
        if command == "DECLOAK":
            return self.engine.decloak(owner, payload)
        if command == "DROP_SHIELD":
            return self.engine.drop_shield(owner, payload)
        if command == "REPAIR_SYSTEM":
            return self.engine.repair_system(owner, payload)
        if command == "ESTABLISH_TRACTOR":
            return self.engine.establish_tractor(owner, payload)
        if command == "RELEASE_TRACTOR":
            return self.engine.release_tractor(owner, payload)
        if command == "LAUNCH_SHUTTLE":
            return self.engine.launch_shuttle(owner, payload)
        if command == "CANCEL_WEASEL":
            return self.engine.cancel_weasel(owner, payload)
        if command == "HIT_AND_RUN":
            return self.engine.hit_and_run(owner, payload)
        if command == "BOARDING_PARTY":
            return self.engine.send_boarding_party(owner, payload)
        if command == "SELF_DESTRUCT":
            return self.engine.initiate_self_destruct(owner, payload)
        if command == "LAY_TBOMB":
            return self.engine.lay_tbomb(owner, payload)
        if command == "ERRATIC_MANEUVER":
            return self.engine.declare_erratic_maneuver(owner, payload)
        if command == "CHANGE_SPEED":
            return self.engine.change_speed(owner, payload)
        if command == "IDENTIFY_SEEKING":
            return self.engine.identify_seeking_weapon(owner, payload)
        return {"type": "ERROR", "message": f"Unsupported command: {command}"}

    def handle_command(
        self, role: Role, command: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        result = self._dispatch_engine(role, command, payload)
        if result.get("type") == "ACK":
            self.store.append_command(self.match_id, role, command, payload)
        return result


class RoomManager:
    def __init__(self, db_path: Path | str | None = None) -> None:
        self.store = MatchStore(db_path if db_path is not None else DEFAULT_DB_PATH)
        self._rooms: dict[str, MatchRoom] = {}

    def get_or_create(
        self,
        match_id: str,
        enable_seeking_weapons: bool = True,
        scenario_id: str | None = None,
    ) -> MatchRoom:
        if match_id not in self._rooms:
            self._rooms[match_id] = MatchRoom(
                match_id=match_id,
                store=self.store,
                enable_seeking_weapons=enable_seeking_weapons,
                scenario_id=scenario_id,
            )
        return self._rooms[match_id]

    def list_matches(self) -> list[dict[str, Any]]:
        return self.store.list_matches()

    async def reset_match(self, match_id: str) -> MatchRoom:
        if match_id in self._rooms:
            room = self._rooms[match_id]
            room.reset()
            await room.broadcast_state()
            return room
        self.store.delete_match(match_id)
        return self.get_or_create(match_id)

    def close(self) -> None:
        self.store.close()