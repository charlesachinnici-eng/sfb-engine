from engine.game_loop import GameEngine
from engine.hex_grid import Facing, Hex


def _pass_6d(eng: GameEngine) -> None:
    if eng.phase == "6D_DIRECT_FIRE":
        for owner in sorted(eng._active_owners()):
            if owner not in eng.pending_fire:
                eng.commit_direct_fire(owner, {"orders": []})


def test_tractor_beam_halts_seeking_weapon_and_rejects_out_of_range():
    eng = GameEngine(seed=11, enable_seeking_weapons=True)
    fed = eng.units["fed_ca_1"]
    kli = eng.units["klingon_d7_1"]
    fed.pos, fed.facing = Hex.from_sfb("1010"), Facing.B
    kli.pos, kli.facing = Hex.from_sfb("1309"), Facing.E  # Range 3

    assert eng.submit_eaf("FED", {"life_support": "1", "tractor": "2"})["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {"life_support": "1"})["type"] == "ACK"

    # Klingon launches a drone in 6B on Impulse 1
    assert eng.commit_impulse_activity("FED", {"launches": []})["type"] == "ACK"
    assert eng.commit_impulse_activity("KLINGON", {
        "launches": [{"rack_id": "drone_a", "target_id": "fed_ca_1"}]
    })["type"] == "ACK"

    drone = eng._active_drones()[0]
    drone_start_hex = drone.pos

    # Fed grabs the drone at Range 3 with 1 tractor power
    res = eng.establish_tractor("FED", {"unit_id": "fed_ca_1", "target_id": drone.unit_id, "power": 1})
    assert res["type"] == "ACK"
    assert drone.tractored_by_id == "fed_ca_1"

    # Pass impulses 1-4 -> drone would normally move on Impulse 2 & 4, but stays frozen
    for _ in range(3):
        _pass_6d(eng)
    assert drone.pos == drone_start_hex

    # Moving target beyond range 3 fails establish_tractor
    kli.pos = Hex.from_sfb("1508")  # Range 5 from Fed
    err = eng.establish_tractor("FED", {"unit_id": "fed_ca_1", "target_id": "klingon_d7_1", "power": 1})
    assert err["type"] == "ERROR"


def test_tractor_beam_halts_enemy_ship_and_break_free_auction():
    eng = GameEngine(seed=12, enable_seeking_weapons=False)
    fed = eng.units["fed_ca_1"]
    kli = eng.units["klingon_d7_1"]
    fed.pos, fed.facing = Hex.from_sfb("1010"), Facing.B
    kli.pos, kli.facing = Hex.from_sfb("1209"), Facing.E  # Range 2

    # Klingon moves at Speed 10 (legal Turn 1 accel from 0); Fed allocates 2 tractor power
    assert eng.submit_eaf("FED", {"life_support": "1", "tractor": "2"})["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {"life_support": "1", "warp_movement": "10", "reserve_power": "3"})["type"] == "ACK"

    # Fed tractors Klingon with 2 power on Impulse 1
    assert eng.establish_tractor("FED", {"unit_id": "fed_ca_1", "target_id": "klingon_d7_1", "power": 2})["type"] == "ACK"
    assert kli.tractored_by_id == "fed_ca_1"
    assert kli.legal_moves(4) == []

    # Klingon tries to break free with only 2 power -> rejected (must exceed 2)
    fail = eng.release_tractor("KLINGON", {"unit_id": "klingon_d7_1", "break_free": True, "power": 2})
    assert fail["type"] == "ERROR"

    # Klingon spends 3 reserve power -> breaks free!
    ok = eng.release_tractor("KLINGON", {"unit_id": "klingon_d7_1", "break_free": True, "power": 3})
    assert ok["type"] == "ACK"
    assert kli.tractored_by_id is None
    assert fed.tractor_target_id is None