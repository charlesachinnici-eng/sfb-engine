from engine.game_loop import GameEngine
from engine.hex_grid import Facing, Hex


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


def test_wild_weasel_decoys_drone_and_restores_fc_after_impact():
    eng = GameEngine(seed=20, enable_seeking_weapons=True)
    fed = eng.units["fed_ca_1"]
    kli = eng.units["klingon_d7_1"]
    fed.pos, fed.facing = Hex.from_sfb("1010"), Facing.B
    kli.pos, kli.facing = Hex.from_sfb("1209"), Facing.E  # Range 2

    start_shuttles = fed.shuttles_available
    start_sh1 = fed.shields[1]

    # Fed moves at Speed 10 with 2 reserve power; Klingon stationary
    assert eng.submit_eaf("FED", {
        "life_support": "1",
        "warp_movement": "10",
        "phasers": "6",
        "reserve_power": "2",
    })["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {"life_support": "1"})["type"] == "ACK"

    # Klingon launches a drone at Fed CA in 6B on Impulse 1
    assert eng.commit_impulse_activity("FED", {"launches": []})["type"] == "ACK"
    assert eng.commit_impulse_activity("KLINGON", {
        "launches": [{"rack_id": "drone_a", "target_id": "fed_ca_1"}]
    })["type"] == "ACK"

    drone = eng._active_drones()[0]
    assert drone.target_id == "fed_ca_1"

    # Fed deploys Wild Weasel -> costs 2 reserve, caps speed to 4, turns off FC, decoys drone
    res = eng.launch_shuttle("FED", {"unit_id": "fed_ca_1", "shuttle_type": "WILD_WEASEL"})
    assert res["type"] == "ACK"
    assert fed.shuttles_available == start_shuttles - 1
    assert fed.practical_speed == 4
    assert fed.sensor_lock_on is False
    assert fed.active_weasel_id is not None
    assert drone.target_id == fed.active_weasel_id

    # Cannot fire weapons while Wild Weasel is active
    fire_err = eng.commit_direct_fire("FED", {"orders": [{"weapon_id": "ph1_1", "target_id": "klingon_d7_1"}]})
    assert fire_err["type"] == "ERROR"

    # Let the drone fly 2 hexes and impact the Wild Weasel instead of Fed CA
    while not drone.destroyed and eng.turn == 1:
        _pass_impulse(eng)

    assert drone.impacted is True
    assert fed.shields[1] == start_sh1  # Fed CA took zero damage!
    assert fed.active_weasel_id is None
    assert fed.sensor_lock_on is True  # Fire control restored


def test_suicide_shuttle_tracks_and_impacts_for_18_damage():
    eng = GameEngine(seed=21, enable_seeking_weapons=True)
    fed = eng.units["fed_ca_1"]
    kli = eng.units["klingon_d7_1"]
    fed.pos, fed.facing = Hex.from_sfb("1010"), Facing.B
    kli.pos, kli.facing = Hex.from_sfb("1209"), Facing.E  # Range 2

    start_sh1 = fed.shields[1]
    assert eng.submit_eaf("FED", {"life_support": "1"})["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {"life_support": "1"})["type"] == "ACK"

    res = eng.launch_shuttle("KLINGON", {
        "unit_id": "klingon_d7_1",
        "shuttle_type": "SUICIDE",
        "target_id": "fed_ca_1",
    })
    assert res["type"] == "ACK"
    ss = eng._active_drones()[0]
    assert ss.weapon_type == "SHUTTLE_SUICIDE" and ss.speed == 6 and ss.warhead == 18

    # Advance until Speed 6 suicide shuttle crosses 2 hexes and impacts Fed CA
    while not ss.destroyed and eng.turn == 1:
        _pass_impulse(eng)

    assert ss.impacted is True
    assert fed.shields[1] == start_sh1 - 18


def test_admin_shuttle_and_cancel_weasel():
    eng = GameEngine(seed=22, enable_seeking_weapons=False)
    fed = eng.units["fed_ca_1"]
    start_shuttles = fed.shuttles_available

    assert eng.submit_eaf("FED", {"life_support": "1", "reserve_power": "2"})["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {"life_support": "1"})["type"] == "ACK"

    # Launch Admin Shuttle
    assert eng.launch_shuttle("FED", {"unit_id": "fed_ca_1", "shuttle_type": "ADMIN"})["type"] == "ACK"
    assert fed.shuttles_available == start_shuttles - 1

    # Deploy Wild Weasel then manually cancel it
    assert eng.launch_shuttle("FED", {"unit_id": "fed_ca_1", "shuttle_type": "WILD_WEASEL"})["type"] == "ACK"
    assert fed.active_weasel_id is not None and fed.sensor_lock_on is False

    assert eng.cancel_weasel("FED", {"unit_id": "fed_ca_1"})["type"] == "ACK"
    assert fed.active_weasel_id is None and fed.sensor_lock_on is True