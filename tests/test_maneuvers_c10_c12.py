from fractions import Fraction

from engine.game_loop import GameEngine


def test_erratic_maneuvers_cost_and_fire_shifts():
    eng = GameEngine(seed=30, enable_seeking_weapons=False)
    fed = eng.units["fed_ca_1"]
    kli = eng.units["klingon_d7_1"]

    # Fed moves at Speed 8 with 4 reserve power; Klingon stationary
    assert eng.submit_eaf("FED", {
        "life_support": "1",
        "warp_movement": "8",
        "reserve_power": "4",
    })["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {"life_support": "1"})["type"] == "ACK"

    # Stationary Klingon cannot engage Erratic Maneuvers
    err = eng.declare_erratic_maneuver("KLINGON", {"unit_id": "klingon_d7_1", "active": True})
    assert err["type"] == "ERROR"

    # Fed engages Erratic Maneuvers (costs 4 * move_cost(1) = 4 reserve power)
    res = eng.declare_erratic_maneuver("FED", {"unit_id": "fed_ca_1", "active": True})
    assert res["type"] == "ACK"
    assert fed.erratic_maneuvers is True
    assert fed.reserve_power == Fraction(0)

    # Preview shows +1 shift both defensively (Klingon -> Fed) and offensively (Fed -> Klingon)
    def_preview = eng.preview_shot({"shooter_id": "klingon_d7_1", "target_id": "fed_ca_1", "arc": "FA"})
    off_preview = eng.preview_shot({"shooter_id": "fed_ca_1", "target_id": "klingon_d7_1", "arc": "FA"})
    assert def_preview["ew_shift"] == 1
    assert off_preview["ew_shift"] == 1

    # Cancel Erratic Maneuvers clears both shifts
    assert eng.declare_erratic_maneuver("FED", {"unit_id": "fed_ca_1", "active": False})["type"] == "ACK"
    assert fed.erratic_maneuvers is False
    assert eng.preview_shot({"shooter_id": "klingon_d7_1", "target_id": "fed_ca_1", "arc": "FA"})["ew_shift"] == 0


def test_mid_turn_speed_change_accel_decel_and_limits():
    eng = GameEngine(seed=31, enable_seeking_weapons=False)
    fed = eng.units["fed_ca_1"]
    kli = eng.units["klingon_d7_1"]

    # Fed at Speed 10 with 5 reserve power; Klingon at Speed 10 with 0 reserve
    assert eng.submit_eaf("FED", {
        "life_support": "1",
        "warp_movement": "10",
        "reserve_power": "5",
    })["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {
        "life_support": "1",
        "warp_movement": "10",
    })["type"] == "ACK"

    # Cannot exceed +/- 10 in one mid-turn speed change
    too_fast = eng.change_speed("FED", {"unit_id": "fed_ca_1", "new_speed": 22})
    assert too_fast["type"] == "ERROR"

    # Fed accelerates +5 (10 -> 15), spending 5 reserve power
    ok_accel = eng.change_speed("FED", {"unit_id": "fed_ca_1", "new_speed": 15})
    assert ok_accel["type"] == "ACK"
    assert fed.practical_speed == 15
    assert fed.reserve_power == Fraction(0)

    # Second speed change in the same turn is rejected
    second = eng.change_speed("FED", {"unit_id": "fed_ca_1", "new_speed": 10})
    assert second["type"] == "ERROR"

    # Klingon decelerates -6 (10 -> 4) for free
    ok_decel = eng.change_speed("KLINGON", {"unit_id": "klingon_d7_1", "new_speed": 4})
    assert ok_decel["type"] == "ACK"
    assert kli.practical_speed == 4