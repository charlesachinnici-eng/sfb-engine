from engine.game_loop import GameEngine
from engine.hex_grid import Facing, Hex


def _step_passive(eng: GameEngine) -> None:
    """Advance one phase step passively without firing or launching."""
    if eng.phase == "6A_MOVEMENT":
        for uid in list(eng.move_batches[0]):
            owner = eng.units[uid].owner
            eng.submit_move(owner, {"unit_id": uid, "action": "FORWARD"})
    elif eng.phase == "6B_IMPULSE_ACTIVITY":
        for owner in ("FED", "KLINGON"):
            if owner not in eng.pending_activity:
                eng.commit_impulse_activity(owner, {"launches": []})
    elif eng.phase == "6D_DIRECT_FIRE":
        for owner in ("FED", "KLINGON"):
            if owner not in eng.pending_fire:
                eng.commit_direct_fire(owner, {"orders": []})


def test_drone_launch_tracking_and_impact():
    eng = GameEngine(seed=42, enable_seeking_weapons=True)
    # Position D7 3 hexes directly in front of Fed CA's #1 shield (Facing B)
    eng.units["fed_ca_1"].pos = Hex.from_sfb("1010")
    eng.units["fed_ca_1"].facing = Facing.B
    eng.units["klingon_d7_1"].pos = Hex.from_sfb("1309")
    eng.units["klingon_d7_1"].facing = Facing.E

    eng.submit_eaf("FED", {"life_support": "1", "warp_movement": "0"})
    eng.submit_eaf("KLINGON", {"life_support": "1", "warp_movement": "0"})
    assert eng.phase == "6B_IMPULSE_ACTIVITY" and eng.impulse == 1

    # Fog-of-war: ammo count is private (D4.14)
    fed_snap = eng.project_for("FED")
    d7_pub = next(u for u in fed_snap["units"] if u["unit_id"] == "klingon_d7_1")
    assert "private" not in d7_pub

    # Klingon launches 1 drone from drone_a on Impulse 1; Fed passes
    assert eng.commit_impulse_activity("FED", {"launches": []})["type"] == "ACK"
    assert eng.commit_impulse_activity("KLINGON", {
        "launches": [{"rack_id": "drone_a", "target_id": "fed_ca_1"}]
    })["type"] == "ACK"

    assert eng.phase == "6D_DIRECT_FIRE"
    assert len(eng._active_drones()) == 1
    drone = eng._active_drones()[0]
    assert drone.speed == 20 and drone.warhead == 12 and drone.hp == 4

    # Pass 6D on Imp 1 and let the Speed 20 drone fly 3 hexes (moves on Imp 2, 4, 5 -> impacts on Imp 5!)
    start_sh1 = eng.units["fed_ca_1"].shields[1]
    while not drone.destroyed and eng.turn == 1:
        _step_passive(eng)

    assert drone.impacted and drone.destroyed
    assert eng.units["fed_ca_1"].shields[1] == start_sh1 - 12  # 12 warhead dmg on Shield #1


def test_point_defense_phaser_destroys_drone():
    eng = GameEngine(seed=1, enable_seeking_weapons=True)
    # Place D7 at Range 1 from Fed CA so Phaser-1 deals 4-8 dmg on any d6 roll (guaranteed kill)
    eng.units["fed_ca_1"].pos = Hex.from_sfb("1010")
    eng.units["fed_ca_1"].facing = Facing.B
    eng.units["klingon_d7_1"].pos = Hex.from_sfb("1110")
    eng.units["klingon_d7_1"].facing = Facing.E

    eng.submit_eaf("FED", {"life_support": "1", "phasers": "6", "warp_movement": "0"})
    eng.submit_eaf("KLINGON", {"life_support": "1", "warp_movement": "0"})

    eng.commit_impulse_activity("FED", {"launches": []})
    eng.commit_impulse_activity("KLINGON", {
        "launches": [{"rack_id": "drone_a", "target_id": "fed_ca_1"}]
    })
    drone = eng._active_drones()[0]

    # Fed fires ph1_1 at the drone in 6D on Impulse 1 before it moves on Impulse 2
    assert eng.commit_direct_fire("FED", {
        "orders": [{"weapon_id": "ph1_1", "target_id": drone.unit_id}]
    })["type"] == "ACK"
    assert eng.commit_direct_fire("KLINGON", {"orders": []})["type"] == "ACK"

    assert drone.destroyed and not drone.impacted and drone.hp == 0


def test_drone_rack_eight_impulse_cross_turn_cooldown():
    """(A4.3) Launching from drone_a on Turn 1 Imp 28 blocks drone_a until Turn 2 Imp 4."""
    eng = GameEngine(seed=5, enable_seeking_weapons=True)
    eng.submit_eaf("FED", {"life_support": "1", "warp_movement": "0"})
    eng.submit_eaf("KLINGON", {"life_support": "1", "warp_movement": "0"})

    while not (eng.impulse == 28 and eng.phase == "6B_IMPULSE_ACTIVITY"):
        _step_passive(eng)

    # Launch on Turn 1 Imp 28 from drone_a (and Fed launches too so both racks are on cooldown)
    assert eng.commit_impulse_activity("FED", {
        "launches": [{"rack_id": "drone_a", "target_id": "klingon_d7_1"}]
    })["type"] == "ACK"
    assert eng.commit_impulse_activity("KLINGON", {
        "launches": [{"rack_id": "drone_a", "target_id": "fed_ca_1"}]
    })["type"] == "ACK"

    # Finish Turn 1
    while eng.phase != "1_ENERGY_ALLOCATION":
        _step_passive(eng)
    assert eng.turn == 2

    eng.submit_eaf("FED", {"life_support": "1", "warp_movement": "0"})
    eng.submit_eaf("KLINGON", {"life_support": "1", "warp_movement": "0"})

    # Turn 2 Imp 1-3: drone_a is on cooldown (Klingon still has drone_b ready so 6B prompts)
    for imp in (1, 2, 3):
        assert eng.impulse == imp and eng.phase == "6B_IMPULSE_ACTIVITY"
        blocked = eng.commit_impulse_activity("KLINGON", {
            "launches": [{"rack_id": "drone_a", "target_id": "fed_ca_1"}]
        })
        assert blocked["type"] == "ERROR" and "cooldown" in blocked["message"]
        _step_passive(eng)  # Pass 6B
        _step_passive(eng)  # Pass 6D

    # Turn 2 Imp 4: 8 impulses elapsed since T1.I28 -> drone_a can launch again
    assert eng.impulse == 4 and eng.phase == "6B_IMPULSE_ACTIVITY"
    assert eng.commit_impulse_activity("KLINGON", {
        "launches": [{"rack_id": "drone_a", "target_id": "fed_ca_1"}]
    })["type"] == "ACK"