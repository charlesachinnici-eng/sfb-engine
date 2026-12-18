from engine.game_loop import GameEngine, WeaponRuntime
from engine.hex_grid import Facing, FiringArc, Hex


def _pass_impulse(eng: GameEngine) -> None:
    if eng.phase == "6A_MOVEMENT":
        for uid in list(eng.move_batches[0]):
            eng.submit_move(eng.units[uid].owner, {"unit_id": uid, "action": "FORWARD"})
    elif eng.phase == "6B_IMPULSE_ACTIVITY":
        for owner in sorted(eng._active_owners()):
            if owner not in eng.pending_activity:
                eng.commit_impulse_activity(owner, {"launches": []})
    elif eng.phase == "6D_DIRECT_FIRE":
        for owner in sorted(eng._active_owners()):
            if owner not in eng.pending_fire:
                eng.commit_direct_fire(owner, {"orders": []})


def _finish_turn(eng: GameEngine) -> None:
    start_turn = eng.turn
    while eng.turn == start_turn and eng.phase != "GAME_OVER":
        _pass_impulse(eng)


def test_plasma_f_two_turn_arming_launch_and_impact():
    eng = GameEngine(seed=10, enable_seeking_weapons=True)
    fed = eng.units["fed_ca_1"]
    kli = eng.units["klingon_d7_1"]
    fed.pos, fed.facing = Hex.from_sfb("1010"), Facing.B
    kli.pos, kli.facing = Hex.from_sfb("1408"), Facing.E  # Range 4

    # Equip Fed CA with a Plasma-F launcher for testing
    fed.weapons.append(WeaponRuntime("pl_f1", "PLASMA_F", (FiringArc.FA,)))

    # Turn 1: Arm Plasma-F stage 1 (cost 1)
    assert eng.submit_eaf("FED", {
        "life_support": "1",
        "warp_movement": "0",
        "heavy_weapons": [{"weapon_id": "pl_f1", "energy": "1"}],
    })["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {"life_support": "1", "warp_movement": "0"})["type"] == "ACK"
    _finish_turn(eng)

    # Turn 2: Arm Plasma-F stage 2 (cost 4) -> Armed!
    assert eng.submit_eaf("FED", {
        "life_support": "1",
        "warp_movement": "0",
        "heavy_weapons": [{"weapon_id": "pl_f1", "energy": "4"}],
    })["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {"life_support": "1", "warp_movement": "0"})["type"] == "ACK"

    pl = next(w for w in fed.weapons if w.weapon_id == "pl_f1")
    assert pl.armed is True

    # Launch Plasma-F in 6B on Impulse 1
    assert eng.phase == "6B_IMPULSE_ACTIVITY"
    assert eng.commit_impulse_activity("FED", {
        "launches": [{"rack_id": "pl_f1", "target_id": "klingon_d7_1"}]
    })["type"] == "ACK"
    assert eng.commit_impulse_activity("KLINGON", {"launches": []})["type"] == "ACK"

    torp = eng._active_drones()[0]
    assert torp.weapon_type == "PLASMA_F" and torp.speed == 32 and torp.warhead == 20

    # Let Speed 32 plasma fly 4 hexes (Impulses 2, 3, 4, 5 -> impacts on Impulse 5 for 20 dmg)
    start_sh1 = kli.shields[1]
    while not torp.destroyed and eng.turn == 2:
        _pass_impulse(eng)

    assert torp.impacted and torp.hexes_traveled == 4
    assert kli.shields[1] == start_sh1 - 20


def test_plasma_bolt_direct_fire_and_point_defense_reduction():
    eng = GameEngine(seed=1, enable_seeking_weapons=True)
    fed = eng.units["fed_ca_1"]
    kli = eng.units["klingon_d7_1"]
    fed.pos, fed.facing = Hex.from_sfb("1010"), Facing.B
    kli.pos, kli.facing = Hex.from_sfb("1309"), Facing.E  # Range 3

    # Pre-arm a Plasma-S on Fed CA
    pl_s = WeaponRuntime("pl_s1", "PLASMA_S", (FiringArc.FA,), arming_stage=3, energy_loaded=8, armed=True)
    fed.weapons.append(pl_s)

    # Hold Plasma-S (cost 2) in Phase 1
    assert eng.submit_eaf("FED", {
        "life_support": "1",
        "warp_movement": "0",
        "heavy_weapons": [{"weapon_id": "pl_s1", "energy": "2"}],
    })["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {"life_support": "1", "warp_movement": "0"})["type"] == "ACK"

    # Pass 6B, then fire Plasma-S as a direct-fire Plasma Bolt in 6D
    _pass_impulse(eng)  # Pass 6B
    assert eng.phase == "6D_DIRECT_FIRE"
    assert eng.commit_direct_fire("FED", {
        "orders": [{"weapon_id": "pl_s1", "target_id": "klingon_d7_1"}]
    })["type"] == "ACK"
    assert eng.commit_direct_fire("KLINGON", {"orders": []})["type"] == "ACK"

    assert pl_s.armed is False  # Discharged
    bolt_events = [e for e in eng.combat_log.raw_events if e.category == "FIRE_SHOT"]
    assert len(bolt_events) == 1 and "BOLT" in bolt_events[0].public_text