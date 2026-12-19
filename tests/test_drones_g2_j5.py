from __future__ import annotations

from engine.game_loop import GameEngine, SeekingWeaponRuntime


def _setup_engine() -> tuple[GameEngine, object, object]:
    eng = GameEngine(match_id="test-g2-j5")
    fed = next(u for u in eng.units.values() if u.owner == "FED")
    kln = next(u for u in eng.units.values() if u.owner != "FED")
    return eng, fed, kln


def test_g2_0_sensor_damage_forces_excess_drones_inert():
    eng, fed, kln = _setup_engine()
    fed.sensor_rating = 6

    for i in range(5):
        did = f"drone_test_{i}"
        eng.seeking_weapons[did] = SeekingWeaponRuntime(
            unit_id=did,
            name=f"D{i}",
            owner=fed.owner,
            color=fed.color,
            launcher_id=fed.unit_id,
            target_id=kln.unit_id,
            weapon_type="DRONE",
            pos=fed.pos,
            facing=fed.facing,
        )

    assert len(eng._active_controlled_drones(fed)) == 5

    # Sensor rating drops to 3 -> 2 excess drones must become inert
    fed.sensor_rating = 3
    overflow = eng._enforce_drone_control_limit(fed)
    assert overflow == 2
    assert len(eng._active_controlled_drones(fed)) == 3


def test_j5_0_scatter_pack_2_impulse_delay_and_g2_control_cap():
    eng, fed, kln = _setup_engine()
    eng.phase = "6B_IMPULSE_ACTIVITY"
    fed.sensor_rating = 4  # Only 4 of the 6 drones can be controlled

    res = eng.launch_shuttle(
        fed.owner,
        {"unit_id": fed.unit_id, "shuttle_type": "SCATTER_PACK", "target_id": kln.unit_id},
    )
    assert res["type"] == "ACK"

    sp = next(sw for sw in eng.seeking_weapons.values() if sw.weapon_type == "SCATTER_PACK")
    assert sp.scatter_pack_deploy_tick == eng.current_tick + 2

    # 1 impulse later: still arming, should NOT deploy yet
    eng.impulse += 1
    eng._process_scatter_packs()
    assert sp.destroyed is False

    # 2 impulses later: deploys 6 drones (4 controlled, 2 inert due to G2.0)
    eng.impulse += 1
    eng._process_scatter_packs()
    assert sp.destroyed is True

    drones = [sw for sw in eng.seeking_weapons.values() if sw.weapon_type == "DRONE"]
    assert len(drones) == 6
    assert sum(1 for d in drones if not d.inert) == 4
    assert sum(1 for d in drones if d.inert) == 2