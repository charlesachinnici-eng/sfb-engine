from fractions import Fraction

from engine.game_loop import GameEngine
from engine.hex_grid import Facing


def test_het_consumes_reserve_power_and_applies_breakdown_bonus():
    eng = GameEngine(seed=1, enable_seeking_weapons=False)
    fed = eng.units["fed_ca_1"]

    # Allocate 5 Reserve Power + Speed 10 (moves on Impulse 4)
    assert eng.submit_eaf("FED", {
        "life_support": "1",
        "warp_movement": "10",
        "reserve_power": "5",
    })["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {
        "life_support": "1",
        "warp_movement": "0",
    })["type"] == "ACK"

    # Advance past impulses 1-3 (no movement) to Impulse 4 where Fed moves
    for _ in range(3):
        eng.commit_direct_fire("FED", {"orders": []})
        eng.commit_direct_fire("KLINGON", {"orders": []})

    assert eng.impulse == 4 and eng.phase == "6A_MOVEMENT"
    assert fed.reserve_power == Fraction(5)

    # First HET gets the -2 HET bonus -> even a 6 becomes 4 (< breakdown_rating 5), so guaranteed success
    res = eng.submit_move("FED", {"unit_id": "fed_ca_1", "action": "HET", "new_facing": "E"})
    assert res["type"] == "ACK"
    assert fed.facing == Facing.E
    assert fed.reserve_power == Fraction(0)
    assert fed.het_bonus_used is True
    assert fed.practical_speed == 10  # Did not break down


def test_emergency_deceleration_drops_speed_to_zero():
    eng = GameEngine(seed=2, enable_seeking_weapons=False)
    fed = eng.units["fed_ca_1"]

    assert eng.submit_eaf("FED", {
        "life_support": "1",
        "warp_movement": "10",
        "reserve_power": "4",
    })["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {"life_support": "1", "warp_movement": "0"})["type"] == "ACK"

    assert fed.practical_speed == 10
    res = eng.declare_emergency_decel("FED", {"unit_id": "fed_ca_1"})
    assert res["type"] == "ACK"
    assert fed.practical_speed == 0
    assert fed.reserve_power == Fraction(0)
    assert fed.em_decel_active is True


def test_voluntary_shield_drop_allows_internals_through_dropped_facing():
    eng = GameEngine(seed=3, enable_seeking_weapons=False)
    fed = eng.units["fed_ca_1"]

    assert eng.drop_shield("FED", {"unit_id": "fed_ca_1", "shield": 1, "drop": True})["type"] == "ACK"
    assert 1 in fed.dropped_shields

    assert eng.drop_shield("FED", {"unit_id": "fed_ca_1", "shield": 1, "drop": False})["type"] == "ACK"
    assert 1 not in fed.dropped_shields