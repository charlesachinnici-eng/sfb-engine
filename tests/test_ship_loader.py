import json
from fractions import Fraction
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from engine.game_loop import GameEngine
from engine.ship_loader import load_ship_catalog, load_ship_file, load_ship_template
from server.main import app


def test_load_default_ship_catalog():
    catalog = load_ship_catalog()
    assert "fed_ca_cadet" in catalog
    assert "klingon_d7_cadet" in catalog

    fed = catalog["fed_ca_cadet"]
    assert fed.power.total_warp == 30
    assert fed.move_cost == Fraction(1)
    assert fed.turn_mode_category == "D"
    assert fed.system_box_counts()["sensor"] == 6


def test_custom_fractional_move_cost_ship_in_game_engine(tmp_path: Path):
    """Drop a new JSON ship (Klingon F5, move_cost 1/2 per B3.1) and run Phase 1 EAF."""
    # Copy fed_ca into tmp_path so both duelists exist in the temp catalog
    fed_src = Path("data/ships/fed_ca.json").read_text(encoding="utf-8")
    (tmp_path / "fed_ca.json").write_text(fed_src, encoding="utf-8")

    f5_data = {
        "schema_version": "1.0",
        "ship_id": "klingon_f5_custom",
        "empire": "Klingon",
        "class_abbr": "F5",
        "name": "Klingon F5 Frigate",
        "size_class": 4,
        "move_cost": "1/2",
        "turn_mode_category": "A",
        "breakdown_rating": 5,
        "nimble": True,
        "armor_boxes": 0,
        "shields": {"1": 20, "2": 15, "3": 12, "4": 10, "5": 12, "6": 15},
        "power": {
            "warp_engines": {"left_warp": 6, "right_warp": 6, "center_warp": 4},
            "impulse": 2,
            "reactors": 2,
            "batteries": 2,
            "battery_capacity": "1",
        },
        "weapons": [
            {"id": "ph2_f1", "type": "PH2", "arcs": ["FX"]},
            {"id": "disr_a", "type": "DISRUPTOR", "arcs": ["FA"]},
            {"id": "drone_a", "type": "DRONE_RACK", "arcs": ["360"], "ammo_capacity": 4},
        ],
        "systems": {
            "fwd_hull": 4, "aft_hull": 3, "bridge": 1,
            "sensor_track": [6, 6, 5], "scanner_track": [0, 0, 1],
            "damage_control_track": [2, 2, 0], "excess_damage": 4,
        },
    }
    (tmp_path / "klingon_f5.json").write_text(json.dumps(f5_data), encoding="utf-8")

    eng = GameEngine(
        seed=99,
        enable_seeking_weapons=True,
        fed_ship_id="fed_ca_cadet",
        klingon_ship_id="klingon_f5_custom",
        ships_dir=tmp_path,
    )
    f5 = eng.units["klingon_d7_1"]
    assert f5.name == "Klingon F5 Frigate"
    assert f5.move_cost == Fraction(1, 2)
    assert f5.size_class == 4
    assert f5.systems["sensor"] == 3

    # 5 warp power at 1/2 move_cost -> Speed 10 (legal Turn 1 acceleration from Speed 0)
    assert eng.submit_eaf("FED", {"life_support": "1", "warp_movement": "10"})["type"] == "ACK"
    res_f5 = eng.submit_eaf("KLINGON", {
        "life_support": "1",
        "warp_movement": "5",
        "shield_level": "FULL",
    })
    assert res_f5["type"] == "ACK"
    assert f5.practical_speed == 10


def test_invalid_ssd_json_rejected(tmp_path: Path):
    bad_file = tmp_path / "bad_ship.json"
    bad_file.write_text(
        json.dumps({
            "schema_version": "1.0",
            "ship_id": "bad_ship",
            "empire": "Orion",
            "class_abbr": "CR",
            "name": "Broken Ship",
            "size_class": 4,
            "move_cost": "1/2",
            "turn_mode_category": "A",
            "breakdown_rating": 5,
            "shields": {"1": 10, "2": 10},  # Missing shields 3..6
            "power": {"warp_engines": {"left": 8}, "impulse": 2, "reactors": 0, "batteries": 1},
            "weapons": [],
        }),
        encoding="utf-8",
    )
    with pytest.raises(ValidationError):
        load_ship_file(bad_file)


def test_api_ships_endpoint():
    client = TestClient(app)
    resp = client.get("/api/ships")
    assert resp.status_code == 200
    ship_ids = {s["ship_id"] for s in resp.json()["ships"]}
    assert {"fed_ca_cadet", "klingon_d7_cadet"}.issubset(ship_ids)
    

def test_save_custom_ship_and_api_roundtrip(tmp_path: Path, monkeypatch):
    from engine.ship_loader import ShipTemplate, save_custom_ship

    custom_tpl = ShipTemplate.model_validate({
        "ship_id": "custom_test_dd",
        "empire": "Federation",
        "class_abbr": "DD",
        "name": "USS Custom",
        "size_class": 4,
        "move_cost": "1/2",
        "turn_mode_category": "C",
        "breakdown_rating": 4,
        "shields": {"1": 22, "2": 18, "3": 16, "4": 16, "5": 16, "6": 18},
        "power": {"warp_engines": {"center_warp": 16}, "impulse": 4, "reactors": 0, "batteries": 2},
        "weapons": [
            {"id": "ph1_1", "type": "PH1", "arcs": ["FX"]},
            {"id": "phot_a", "type": "PHOTON", "arcs": ["FA"]},
        ],
        "systems": {"fwd_hull": 6, "aft_hull": 4, "bridge": 2, "excess_damage": 5},
    })

    saved_path = save_custom_ship(custom_tpl, ships_dir=tmp_path)
    assert saved_path.exists()
    assert "custom_test_dd" in load_ship_catalog(ships_dir=tmp_path)

    # Duplicate without overwrite raises FileExistsError
    with pytest.raises(FileExistsError):
        save_custom_ship(custom_tpl, ships_dir=tmp_path, overwrite=False)

    # Overwrite succeeds
    save_custom_ship(custom_tpl, ships_dir=tmp_path, overwrite=True)

    # Shipbuilder page and GET /api/ships/{ship_id} respond 200
    client = TestClient(app)
    assert client.get("/shipbuilder").status_code == 200
    resp = client.get("/api/ships/fed_ca_cadet")
    assert resp.status_code == 200 and resp.json()["ship_id"] == "fed_ca_cadet"