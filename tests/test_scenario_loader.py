from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

import server.main as main_mod
from engine.game_loop import GameEngine
from engine.scenario_loader import (
    ScenarioTemplate,
    load_scenario_catalog,
    save_custom_scenario,
)
from server.room_manager import RoomManager


def test_load_default_scenarios():
    catalog = load_scenario_catalog()
    assert "cadet_duel" in catalog
    assert "cruiser_squadron" in catalog
    assert len(catalog["cruiser_squadron"].units) == 4


def test_custom_scenario_validation_and_multi_ship_engine(tmp_path: Path):
    # Invalid: out-of-bounds hex
    with pytest.raises(ValidationError):
        ScenarioTemplate.model_validate({
            "scenario_id": "bad_bounds",
            "title": "Bad",
            "map_cols": 20,
            "map_rows": 15,
            "units": [
                {"unit_id": "a1", "ship_id": "fed_ca_cadet", "owner": "FED", "hex": "2505", "facing": "B"},
                {"unit_id": "b1", "ship_id": "klingon_d7_cadet", "owner": "KLINGON", "hex": "1005", "facing": "E"},
            ],
        })

    # Valid 2v1 custom scenario saved to tmp_path/custom/
    tpl = ScenarioTemplate.model_validate({
        "scenario_id": "two_vs_one",
        "title": "Two Fed CAs vs One D7",
        "map_cols": 24,
        "map_rows": 16,
        "rules": {"enable_seeking_weapons": False, "turn_limit": 5},
        "units": [
            {"unit_id": "fed_1", "ship_id": "fed_ca_cadet", "owner": "FED", "hex": "0808", "facing": "B", "initial_speed": 10},
            {"unit_id": "fed_2", "ship_id": "fed_ca_cadet", "owner": "FED", "hex": "0810", "facing": "B", "initial_speed": 10},
            {"unit_id": "kli_1", "ship_id": "klingon_d7_cadet", "owner": "KLINGON", "hex": "1409", "facing": "E", "initial_speed": 10},
        ],
    })
    saved = save_custom_scenario(tpl, scenarios_dir=tmp_path)
    assert saved.exists()

    eng = GameEngine(seed=11, scenario_id="two_vs_one", scenarios_dir=tmp_path)
    assert len(eng.units) == 3 and eng.turn_limit == 5

    # Both Federation ships AND the Klingon ship must lock Phase 1 EAF
    eaf = {"life_support": "1", "phasers": "6", "warp_movement": "10"}
    assert eng.submit_eaf("FED", {**eaf, "unit_id": "fed_1"})["type"] == "ACK"
    assert eng.phase == "1_ENERGY_ALLOCATION"
    assert eng.submit_eaf("KLINGON", {**eaf, "unit_id": "kli_1"})["type"] == "ACK"
    assert eng.phase == "1_ENERGY_ALLOCATION"  # Still waiting on fed_2
    assert eng.submit_eaf("FED", {**eaf, "unit_id": "fed_2"})["type"] == "ACK"
    assert eng.phase == "6D_DIRECT_FIRE" and eng.impulse == 1

    # Both Fed ships can fire their own ph1_1 in the same 6D impulse
    assert eng.commit_direct_fire("FED", {
        "orders": [
            {"unit_id": "fed_1", "weapon_id": "ph1_1", "target_id": "kli_1"},
            {"unit_id": "fed_2", "weapon_id": "ph1_1", "target_id": "kli_1"},
        ]
    })["type"] == "ACK"
    assert eng.commit_direct_fire("KLINGON", {"orders": []})["type"] == "ACK"
    assert eng.impulse == 2


def test_scenario_api_and_sqlite_restart(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "scen_test.db"
    test_rooms = RoomManager(db_path=db_file)
    monkeypatch.setattr(main_mod, "rooms", test_rooms)
    client = TestClient(main_mod.app)

    # List scenarios
    resp = client.get("/api/scenarios")
    assert resp.status_code == 200
    ids = {s["scenario_id"] for s in resp.json()["scenarios"]}
    assert {"cadet_duel", "cruiser_squadron"}.issubset(ids)

    # Create a match with cruiser_squadron
    m_resp = client.post("/api/matches", json={"match_id": "sq-01", "scenario_id": "cruiser_squadron"})
    assert m_resp.status_code == 201
    assert m_resp.json()["scenario_id"] == "cruiser_squadron"
    test_rooms.close()

    # Cold restart verifies scenario_id & 4 ships reload from SQLite
    reloaded = RoomManager(db_path=db_file)
    room = reloaded.get_or_create("sq-01")
    assert room.engine.scenario_id == "cruiser_squadron"
    assert len(room.engine.units) == 4
    reloaded.close()
    
def test_scenariobuilder_page_and_get_endpoint():
    client = TestClient(main_mod.app)
    assert client.get("/scenariobuilder").status_code == 200
    resp = client.get("/api/scenarios/cadet_duel")
    assert resp.status_code == 200 and resp.json()["scenario_id"] == "cadet_duel"