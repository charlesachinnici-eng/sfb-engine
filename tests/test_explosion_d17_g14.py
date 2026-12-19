from __future__ import annotations

from engine.game_loop import Facing, GameEngine, Hex, SeekingWeaponRuntime


def _setup_engine():
    eng = GameEngine(match_id="test-d17-g14")
    fed = next(u for u in eng.units.values() if u.owner == "FED")
    kln = next(u for u in eng.units.values() if u.owner != "FED")
    fed.pos, fed.facing = Hex.from_sfb("1010"), Facing.B
    kln.pos, kln.facing = Hex.from_sfb("1110"), Facing.E  # Range 1
    eng.phase = "6B_IMPULSE_ACTIVITY"
    return eng, fed, kln


def test_d17_0_ship_explosion_damages_nearby_ship_and_destroys_drone():
    eng, fed, kln = _setup_engine()
    fed.systems["warp"] = 30  # Strength 30 -> Range 1 = 15 dmg

    # Place a drone at Range 1 (4 HP -> destroyed by 15 dmg)
    eng.seeking_weapons["d1"] = SeekingWeaponRuntime(
        unit_id="d1",
        name="D1",
        owner=kln.owner,
        color=kln.color,
        launcher_id=kln.unit_id,
        target_id=fed.unit_id,
        weapon_type="DRONE",
        pos=kln.pos,
        facing=kln.facing,
        hp=4,
        max_hp=4,
    )

    facing_shield = eng._resolve_target_shield(fed, kln)
    start_shield = kln.shields[facing_shield]

    result = eng._trigger_ship_explosion(fed, reason="Test Detonation")
    assert fed.destroyed is True
    assert fed.exploded is True
    assert result["explosion_strength"] == 30
    assert len(result["ships_hit"]) == 1
    assert result["ships_hit"][0]["damage"] == 15
    assert kln.shields[facing_shield] == max(0, start_shield - 15)
    assert eng.seeking_weapons["d1"].destroyed is True


def test_g14_0_self_destruct_arm_cancel_and_detonate():
    eng, fed, kln = _setup_engine()
    fed.systems["warp"] = 20

    # Arm with 2-impulse delay
    res_arm = eng.initiate_self_destruct("FED", {"unit_id": fed.unit_id, "delay": 2})
    assert res_arm["type"] == "ACK"
    assert fed.self_destruct_tick == eng.current_tick + 2

    # Cancel before detonation
    res_cancel = eng.initiate_self_destruct("FED", {"unit_id": fed.unit_id, "cancel": True})
    assert res_cancel["type"] == "ACK"
    assert fed.self_destruct_tick is None

    # Re-arm with 2-impulse delay and advance ticks
    assert eng.initiate_self_destruct("FED", {"unit_id": fed.unit_id, "delay": 2})["type"] == "ACK"

    eng.impulse += 1
    eng._process_self_destructs()
    assert fed.destroyed is False

    eng.impulse += 1
    eng._process_self_destructs()
    assert fed.destroyed is True
    assert fed.exploded is True
    
def test_self_destruct_last_ship_triggers_game_over() -> None:
    eng = GameEngine()

    units = list(eng.units.values())
    doomed = units[0]
    for u in units[1:]:
        if u.owner == doomed.owner:
            u.destroyed = True

    eng.turn = 1
    eng.impulse = 1
    doomed.self_destruct_tick = 1

    eng._process_self_destructs()

    assert doomed.destroyed is True
    assert eng.phase == "GAME_OVER"
    assert eng.project_for(doomed.owner)["phase"] == "GAME_OVER"