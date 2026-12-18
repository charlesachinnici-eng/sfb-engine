from engine.game_loop import GameEngine
from engine.hex_grid import Facing, Hex
from engine.scenario_loader import ScenarioTemplate


def _gorn_vs_fed_engine(seed: int = 40) -> GameEngine:
    scen = ScenarioTemplate.model_validate({
        "scenario_id": "gorn_pseudo_test",
        "title": "Gorn CA vs Fed CA",
        "map_cols": 24,
        "map_rows": 16,
        "rules": {"enable_seeking_weapons": True},
        "units": [
            {"unit_id": "fed_1", "ship_id": "fed_ca_cadet", "owner": "FED", "hex": "0810", "facing": "B"},
            {"unit_id": "gorn_1", "ship_id": "gorn_ca", "owner": "GORN", "hex": "1109", "facing": "E"},
        ],
    })
    return GameEngine(seed=seed, scenario=scen)


def test_pseudo_plasma_fog_of_war_lab_id_and_zero_damage_impact():
    eng = _gorn_vs_fed_engine(seed=41)
    fed = eng.units["fed_1"]
    gorn = eng.units["gorn_1"]
    start_sh1 = fed.shields[1]

    # Neither ship moves; Gorn does NOT arm pl_s_a (unarmed launcher can still fire Pseudo-Plasma)
    assert eng.submit_eaf("FED", {"life_support": "1"})["type"] == "ACK"
    assert eng.submit_eaf("GORN", {"life_support": "1"})["type"] == "ACK"

    # In 6B, Gorn launches a Pseudo-Plasma from pl_s_a
    assert eng.phase == "6B_IMPULSE_ACTIVITY"
    assert eng.commit_impulse_activity("FED", {"launches": []})["type"] == "ACK"
    assert eng.commit_impulse_activity("GORN", {
        "launches": [{"rack_id": "pl_s_a", "target_id": "fed_1", "pseudo": True}]
    })["type"] == "ACK"

    torp = eng._active_drones()[0]
    assert torp.is_pseudo is True

    # Fog-of-war: Gorn sees is_pseudo=True, Fed sees is_pseudo=False
    gorn_snap = eng.project_for("GORN")["seeking_weapons"][0]
    fed_snap = eng.project_for("FED")["seeking_weapons"][0]
    assert gorn_snap["is_pseudo"] is True
    assert fed_snap["is_pseudo"] is False

    # Fed uses 1 Lab box at Range 3 (needs <= 5); force roll = 2 -> identified!
    eng.rng.d6 = lambda: 2  # type: ignore[method-assign]
    res = eng.identify_seeking_weapon("FED", {"unit_id": "fed_1", "target_id": torp.unit_id})
    assert res["type"] == "ACK"
    assert fed.labs_used_this_turn == 1

    # Now Fed's snapshot exposes is_pseudo=True and identified=True
    fed_snap_after = eng.project_for("FED")["seeking_weapons"][0]
    assert fed_snap_after["is_pseudo"] is True
    assert fed_snap_after["identified"] is True

    # Advance impulses until the Speed 32 Pseudo-Plasma impacts Fed CA -> 0 damage!
    while not torp.destroyed and eng.turn == 1:
        if eng.phase == "6B_IMPULSE_ACTIVITY":
            for owner in sorted(eng._active_owners()):
                if owner not in eng.pending_activity:
                    eng.commit_impulse_activity(owner, {"launches": []})
        elif eng.phase == "6D_DIRECT_FIRE":
            for owner in sorted(eng._active_owners()):
                if owner not in eng.pending_fire:
                    eng.commit_direct_fire(owner, {"orders": []})

    assert torp.impacted is True
    assert fed.shields[1] == start_sh1