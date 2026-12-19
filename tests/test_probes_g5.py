from fractions import Fraction
from engine.game_loop import GameEngine
from engine.hex_grid import Hex


def _setup_two_ships() -> tuple[GameEngine, object, object]:
    eng = GameEngine()
    owners = sorted(eng._active_owners())
    p1_ship = next(u for u in eng.units.values() if u.owner == owners[0])
    p2_ship = next(u for u in eng.units.values() if u.owner == owners[1])
    p1_ship.pos = Hex.from_offset(10, 10)
    p2_ship.pos = Hex.from_offset(10, 13)  # range 3
    p1_ship.reserve_power = Fraction(4)
    p1_ship.probes_remaining = 5
    p1_ship.probe_fired_this_turn = False
    return eng, p1_ship, p2_ship


def test_info_probe_consumes_ammo_and_blocks_second_launch_same_turn() -> None:
    eng, p1, p2 = _setup_two_ships()

    res = eng.submit_probe(
        p1.owner,
        {"unit_id": p1.unit_id, "mode": "INFO", "target_id": p2.unit_id},
    )
    assert res.get("type") == "ACK", f"Expected ACK, got: {res}"
    assert p1.probes_remaining == 4
    assert p1.probe_fired_this_turn is True

    # Second launch in the same turn must be rejected
    res2 = eng.submit_probe(
        p1.owner,
        {"unit_id": p1.unit_id, "mode": "INFO", "target_id": p2.unit_id},
    )
    assert res2.get("type") == "ERROR"


def test_weapon_probe_range_and_power_checks() -> None:
    eng, p1, p2 = _setup_two_ships()

    # Out of range (> 5) for WEAPON mode
    p2.pos = Hex.from_offset(10, 18)  # range 8
    res_oor = eng.submit_probe(
        p1.owner,
        {"unit_id": p1.unit_id, "mode": "WEAPON", "target_id": p2.unit_id},
    )
    assert res_oor.get("type") == "ERROR"

    # In range (range 3), valid launch
    p2.pos = Hex.from_offset(10, 13)
    res_ok = eng.submit_probe(
        p1.owner,
        {"unit_id": p1.unit_id, "mode": "WEAPON", "target_id": p2.unit_id},
    )
    assert res_ok.get("type") == "ACK", f"Expected ACK, got: {res_ok}"
    assert p1.probes_remaining == 4
    assert p1.probe_fired_this_turn is True