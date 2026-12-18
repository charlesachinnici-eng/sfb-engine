from engine.game_loop import GameEngine, ew_die_roll_shift
from engine.hex_grid import Facing, Hex
from engine.scenario_loader import ScenarioTemplate


def test_ew_shift_table_and_max_ew_validation():
    assert ew_die_roll_shift(0) == 0
    assert ew_die_roll_shift(3) == 1
    assert ew_die_roll_shift(4) == 2
    assert ew_die_roll_shift(6) == 3

    eng = GameEngine(seed=1, enable_seeking_weapons=False)

    # Exceeding 6 total self-generated EW is rejected (D6.31)
    bad = eng.submit_eaf("FED", {"life_support": "1", "ecm": "4", "eccm": "3"})
    assert bad["type"] == "EAF_INVALID"

    # Legal EW: Fed 1 ECCM vs Klingon 4 ECM -> net 3 ECM -> +1 die roll shift
    assert eng.submit_eaf("FED", {"life_support": "1", "phasers": "6", "eccm": "1"})["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {"life_support": "1", "ecm": "4"})["type"] == "ACK"

    preview = eng.preview_shot({"shooter_id": "fed_ca_1", "target_id": "klingon_d7_1", "arc": "FA"})
    assert preview["ew_shift"] == 1


def test_romulan_kr_cloak_mechanics_and_decloak():
    scen = ScenarioTemplate.model_validate({
        "scenario_id": "fed_vs_rom_test",
        "title": "Fed CA vs Romulan KR",
        "map_cols": 24,
        "map_rows": 16,
        "rules": {"enable_seeking_weapons": True},
        "units": [
            {"unit_id": "fed_1", "ship_id": "fed_ca_cadet", "owner": "FED", "hex": "0810", "facing": "B"},
            {"unit_id": "rom_1", "ship_id": "romulan_kr", "owner": "ROMULAN", "hex": "1208", "facing": "E"},
        ],
    })
    eng = GameEngine(seed=7, scenario=scen)
    fed = eng.units["fed_1"]
    rom = eng.units["rom_1"]

    # Fed CA has no cloaking device -> rejected
    assert eng.submit_eaf("FED", {"life_support": "1", "cloak": True})["type"] == "EAF_INVALID"

    # Romulan KR engages cloak (cost 20) in Phase 1
    assert eng.submit_eaf("FED", {"life_support": "1", "phasers": "6"})["type"] == "ACK"
    assert eng.submit_eaf("ROMULAN", {"life_support": "1", "cloak": True, "warp_movement": "0"})["type"] == "ACK"

    assert rom.cloaked is True
    assert rom.shield_level == "OFF"

    # Preview shows +5 effective range penalty against cloaked KR
    preview = eng.preview_shot({"shooter_id": "fed_1", "target_id": "rom_1", "arc": "FA"})
    assert preview["target_cloaked"] is True
    assert preview["effective_range"] == preview["range"] + 5

    # Fed cannot launch drones at a cloaked target in 6B
    assert eng.phase == "6B_IMPULSE_ACTIVITY"
    launch_err = eng.commit_impulse_activity("FED", {"launches": [{"rack_id": "drone_a", "target_id": "rom_1"}]})
    assert launch_err["type"] == "ERROR"
    assert eng.commit_impulse_activity("FED", {"launches": []})["type"] == "ACK"

    # In 6D, cloaked KR cannot fire weapons
    assert eng.phase == "6D_DIRECT_FIRE"
    fire_err = eng.commit_direct_fire("ROMULAN", {"orders": [{"weapon_id": "ph1_1", "target_id": "fed_1"}]})
    assert fire_err["type"] == "ERROR"

    # Decloak restores shields and weapon readiness
    assert eng.decloak("ROMULAN", {"unit_id": "rom_1"})["type"] == "ACK"
    assert rom.cloaked is False
    assert rom.shield_level == "FULL"