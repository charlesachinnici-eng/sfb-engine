from pathlib import Path

from fastapi.testclient import TestClient

import server.main as main_mod
from server.room_manager import RoomManager


def test_match_survives_full_server_restart(tmp_path: Path):
    db_file = tmp_path / "sfb_restart_test.db"

    # --- Server Instance #1: play through Phase 1, 6B launch, and 6D fire ---
    rm1 = RoomManager(db_path=db_file)
    room1 = rm1.get_or_create("persist-01", enable_seeking_weapons=True)

    fed_token = room1.issue_or_verify_token("FED", None)
    kli_token = room1.issue_or_verify_token("KLINGON", None)

    # Illegal EAF must NOT be persisted
    bad = room1.handle_command("FED", "SUBMIT_EAF", {"life_support": "0", "warp_movement": "99"})
    assert bad["type"] == "EAF_INVALID"

    eaf = {"life_support": "1", "phasers": "6", "warp_movement": "10", "specific_reinforcement": {1: "4"}}
    assert room1.handle_command("FED", "SUBMIT_EAF", eaf)["type"] == "ACK"
    assert room1.handle_command("KLINGON", "SUBMIT_EAF", eaf)["type"] == "ACK"
    assert room1.engine.phase == "6B_IMPULSE_ACTIVITY"

    # Launch a Klingon drone in 6B on Impulse 1
    assert room1.handle_command("FED", "COMMIT_IMPULSE_ACTIVITY", {"launches": []})["type"] == "ACK"
    assert room1.handle_command(
        "KLINGON",
        "COMMIT_IMPULSE_ACTIVITY",
        {"launches": [{"rack_id": "drone_a", "target_id": "fed_ca_1"}]},
    )["type"] == "ACK"
    assert room1.engine.phase == "6D_DIRECT_FIRE"

    # Fire Fed ph1_1 at Klingon D7 in 6D -> resolves RNG roll and advances to Impulse 2
    assert room1.handle_command(
        "FED",
        "COMMIT_DIRECT_FIRE",
        {"orders": [{"weapon_id": "ph1_1", "target_id": "klingon_d7_1"}]},
    )["type"] == "ACK"
    assert room1.handle_command("KLINGON", "COMMIT_DIRECT_FIRE", {"orders": []})["type"] == "ACK"

    snap_before_fed = room1.engine.project_for("FED")
    snap_before_kli = room1.engine.project_for("KLINGON")
    snap_before_tbl = room1.engine.project_for("TABLE")
    log_before_fed = room1.engine.get_combat_log("FED")
    rm1.close()

    # --- Server Instance #2: simulate cold restart from SQLite file ---
    rm2 = RoomManager(db_path=db_file)
    room2 = rm2.get_or_create("persist-01", enable_seeking_weapons=True)

    # Tokens survive restart
    assert room2.issue_or_verify_token("FED", fed_token) == fed_token
    assert room2.issue_or_verify_token("KLINGON", kli_token) == kli_token

    # Replayed state, RNG results, active drones, and fog-of-war logs match identically
    assert room2.engine.project_for("FED") == snap_before_fed
    assert room2.engine.project_for("KLINGON") == snap_before_kli
    assert room2.engine.project_for("TABLE") == snap_before_tbl
    assert room2.engine.get_combat_log("FED") == log_before_fed
    assert len(room2.engine.seeking_weapons) == 1
    rm2.close()


def test_rest_matches_log_export_and_reset(tmp_path: Path, monkeypatch):
    test_rooms = RoomManager(db_path=tmp_path / "api_test.db")
    monkeypatch.setattr(main_mod, "rooms", test_rooms)
    client = TestClient(main_mod.app)

    room = test_rooms.get_or_create("api-01")
    room.handle_command("FED", "SUBMIT_EAF", {"life_support": "1", "warp_movement": "8", "specific_reinforcement": {1: "5"}})

    # 1. List matches endpoint
    matches_resp = client.get("/api/matches")
    assert matches_resp.status_code == 200
    assert any(m["match_id"] == "api-01" and m["command_count"] == 1 for m in matches_resp.json()["matches"])

    # 2. Log endpoint enforces fog-of-war (FED sees reinforcement; TABLE sees redacted)
    fed_log = client.get("/api/matches/api-01/log?role=FED").json()
    tbl_log = client.get("/api/matches/api-01/log?role=TABLE").json()
    fed_eaf = [e for e in fed_log["events"] if e["category"] == "EAF"][0]
    tbl_eaf = [e for e in tbl_log["events"] if e["category"] == "EAF"][0]
    assert not fed_eaf["redacted"] and fed_eaf["data"]["specific_reinforcement"] == {"1": "5"}
    assert tbl_eaf["redacted"] and "specific_reinforcement" not in tbl_eaf["data"]

    # 3. Plain-text downloadable transcript
    txt_resp = client.get("/api/matches/api-01/log?role=FED&format=txt")
    assert txt_resp.status_code == 200
    assert "SFB Combat Log" in txt_resp.text and "[EAF]" in txt_resp.text

    # 4. Reset wipes persisted commands cleanly
    reset_resp = client.post("/api/matches/api-01/reset")
    assert reset_resp.status_code == 200
    assert test_rooms.store.load_commands("api-01") == []
    test_rooms.close()