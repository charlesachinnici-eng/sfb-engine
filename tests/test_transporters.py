from engine.game_loop import GameEngine
from engine.hex_grid import Facing, Hex


def test_hit_and_run_requires_down_shields_and_resolves_raid():
    eng = GameEngine(seed=1, enable_seeking_weapons=False)
    fed = eng.units["fed_ca_1"]
    kli = eng.units["klingon_d7_1"]
    fed.pos, fed.facing = Hex.from_sfb("1010"), Facing.B
    kli.pos, kli.facing = Hex.from_sfb("1309"), Facing.E  # Range 3

    assert eng.submit_eaf("FED", {"life_support": "1"})["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {"life_support": "1"})["type"] == "ACK"

    # Fails when shields are up
    err = eng.hit_and_run("FED", {
        "unit_id": "fed_ca_1",
        "target_id": "klingon_d7_1",
        "target_system": "bridge",
    })
    assert err["type"] == "ERROR"

    # Drop both facing shields (#1)
    assert eng.drop_shield("FED", {"unit_id": "fed_ca_1", "shield": 1, "drop": True})["type"] == "ACK"
    assert eng.drop_shield("KLINGON", {"unit_id": "klingon_d7_1", "shield": 1, "drop": True})["type"] == "ACK"

    # Force a successful raid roll (d6 = 2)
    eng.rng.d6 = lambda: 2  # type: ignore[method-assign]
    start_bridge = kli.systems["bridge"]
    res = eng.hit_and_run("FED", {
        "unit_id": "fed_ca_1",
        "target_id": "klingon_d7_1",
        "target_system": "bridge",
    })
    assert res["type"] == "ACK"
    assert kli.systems["bridge"] == start_bridge - 1
    assert fed.transporters_used_this_turn == 1


def test_tbomb_placement_and_detonation_on_ship_entry():
    eng = GameEngine(seed=2, enable_seeking_weapons=False)
    fed = eng.units["fed_ca_1"]
    kli = eng.units["klingon_d7_1"]
    fed.pos, fed.facing = Hex.from_sfb("1010"), Facing.B
    kli.pos, kli.facing = Hex.from_sfb("1309"), Facing.E  # Range 3; Klingon facing E steps into 1209

    start_tbombs = fed.t_bombs_available
    start_sh1 = kli.shields[1]

    # Klingon moves at Speed 10 (moves on Impulse 4)
    assert eng.submit_eaf("FED", {"life_support": "1"})["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {"life_support": "1", "warp_movement": "10"})["type"] == "ACK"

    # Fed lays a T-Bomb in 1209 (Range 2 from Fed, directly in front of Klingon)
    res = eng.lay_tbomb("FED", {"unit_id": "fed_ca_1", "hex": "1209"})
    assert res["type"] == "ACK"
    assert fed.t_bombs_available == start_tbombs - 1
    mine = eng._active_drones()[0]
    assert mine.weapon_type == "TBOMB" and mine.pos == Hex.from_sfb("1209")

    # Advance to Impulse 4 when Klingon moves FORWARD into 1209 -> T-Bomb detonates for 10 dmg!
    while eng.phase != "6A_MOVEMENT":
        eng.commit_direct_fire("FED", {"orders": []})
        eng.commit_direct_fire("KLINGON", {"orders": []})

    assert eng.submit_move("KLINGON", {"unit_id": "klingon_d7_1", "action": "FORWARD"})["type"] == "ACK"
    assert mine.impacted is True and mine.destroyed is True
    assert kli.shields[1] == start_sh1 - 10