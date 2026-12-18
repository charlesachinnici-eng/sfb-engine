from pathlib import Path

from fastapi.testclient import TestClient

import server.main as main_mod
from server.room_manager import RoomManager


def _send_and_expect_broadcast(sender, other, command: str, payload: dict):
    """Send a command and verify the sender received a broadcast before reading the other client."""
    sender.send_json({"type": "COMMAND", "command": command, "payload": payload})
    sender_msg = sender.receive_json()
    assert sender_msg["type"] == "STATE_SNAPSHOT", (
        f"Command {command} did not broadcast; server replied: {sender_msg}"
    )
    other_msg = other.receive_json()
    assert other_msg["type"] == "STATE_SNAPSHOT", (
        f"Unexpected message on other client: {other_msg}"
    )
    return sender_msg, other_msg


def test_fog_of_war_eaf_activity_and_fire_barriers(tmp_path: Path, monkeypatch):
    test_rooms = RoomManager(db_path=tmp_path / "ws_test.db")
    monkeypatch.setattr(main_mod, "rooms", test_rooms)

    try:
        with TestClient(main_mod.app) as client:
            with (
                client.websocket_connect("/ws/ws-cadet3-test?role=FED") as fed_ws,
                client.websocket_connect("/ws/ws-cadet3-test?role=KLINGON") as kli_ws,
            ):
                assert fed_ws.receive_json()["type"] == "WELCOME"
                fed_snap = fed_ws.receive_json()
                assert kli_ws.receive_json()["type"] == "WELCOME"
                kli_snap = kli_ws.receive_json()

                # Fog of war: private capacitor/reinforcement/ammo only visible to owner
                fed_units = {u["unit_id"]: u for u in fed_snap["units"]}
                assert "private" in fed_units["fed_ca_1"]
                assert "private" not in fed_units["klingon_d7_1"]
                assert fed_units["fed_ca_1"]["private"]["weapons"]["drone_a"]["ammo_remaining"] == 4
                assert fed_snap["phase"] == "1_ENERGY_ALLOCATION"

                # Lock Phase 1 EAF -> Speed 10 -> Imp 1 enters 6B (racks ready)
                eaf_payload = {"life_support": "1", "phasers": "6", "warp_movement": "10"}
                _send_and_expect_broadcast(fed_ws, kli_ws, "SUBMIT_EAF", eaf_payload)
                kli_s, fed_s = _send_and_expect_broadcast(kli_ws, fed_ws, "SUBMIT_EAF", eaf_payload)
                assert fed_s["phase"] == "6B_IMPULSE_ACTIVITY" and kli_s["impulse"] == 1

                # 6B Barrier: Klingon launches drone_a, Fed passes -> spawns 1 drone and enters 6D
                _, fed_wait = _send_and_expect_broadcast(
                    kli_ws,
                    fed_ws,
                    "COMMIT_IMPULSE_ACTIVITY",
                    {"launches": [{"rack_id": "drone_a", "target_id": "fed_ca_1"}]},
                )
                assert fed_wait["phase"] == "6B_IMPULSE_ACTIVITY"
                assert fed_wait["seeking_weapons"] == []

                fed_6d, kli_6d = _send_and_expect_broadcast(
                    fed_ws, kli_ws, "COMMIT_IMPULSE_ACTIVITY", {"launches": []}
                )
                assert fed_6d["phase"] == "6D_DIRECT_FIRE"
                assert len(fed_6d["seeking_weapons"]) == 1
                assert len(kli_6d["seeking_weapons"]) == 1

                # 6D Barrier: both pass -> advances to Impulse 2
                _send_and_expect_broadcast(fed_ws, kli_ws, "COMMIT_DIRECT_FIRE", {"orders": []})
                kli_2, fed_2 = _send_and_expect_broadcast(
                    kli_ws, fed_ws, "COMMIT_DIRECT_FIRE", {"orders": []}
                )
                assert fed_2["impulse"] == 2
                assert kli_2["impulse"] == 2
    finally:
        test_rooms.close()