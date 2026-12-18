from engine.game_loop import GameEngine, WeaponRuntime
from engine.hex_grid import Facing, FiringArc, Hex


def test_add_destroys_drone_fires_consecutive_impulses_and_validates_targets():
    eng = GameEngine(seed=60, enable_seeking_weapons=True)
    fed = eng.units["fed_ca_1"]
    kli = eng.units["klingon_d7_1"]
    fed.pos, fed.facing = Hex.from_sfb("1010"), Facing.B
    kli.pos, kli.facing = Hex.from_sfb("1309"), Facing.E  # Range 3

    # Mount an ADD-6 rack on Fed CA
    add_rack = WeaponRuntime(
        weapon_id="add_1",
        weapon_type="ADD",
        arcs=(FiringArc("360"),),
        ammo_remaining=6,
        ammo_capacity=6,
    )
    fed.weapons.append(add_rack)

    assert eng.submit_eaf("FED", {"life_support": "1"})["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {"life_support": "1"})["type"] == "ACK"

    # Klingon launches a drone in 6B on Impulse 1
    assert eng.commit_impulse_activity("FED", {"launches": []})["type"] == "ACK"
    assert eng.commit_impulse_activity("KLINGON", {
        "launches": [{"rack_id": "drone_a", "target_id": "fed_ca_1"}]
    })["type"] == "ACK"

    drone = eng._active_drones()[0]

    # ADD cannot target enemy ships (E7.2)
    ship_err = eng.commit_direct_fire("FED", {
        "orders": [{"weapon_id": "add_1", "target_id": "klingon_d7_1"}]
    })
    assert ship_err["type"] == "ERROR"

    # Impulse 1: ADD fires at Range 3 (needs <= 4); roll 5 -> MISS, ammo drops to 5
    eng.rng.d6 = lambda: 5  # type: ignore[method-assign]
    assert eng.commit_direct_fire("FED", {
        "orders": [{"weapon_id": "add_1", "target_id": drone.unit_id}]
    })["type"] == "ACK"
    assert eng.commit_direct_fire("KLINGON", {"orders": []})["type"] == "ACK"
    assert add_rack.ammo_remaining == 5
    assert drone.destroyed is False

    # Impulse 2: ADD can fire again immediately (no 8-impulse cooldown); roll 3 -> HIT & DESTROYED
    if eng.phase == "6B_IMPULSE_ACTIVITY":
        for owner in sorted(eng._active_owners()):
            if owner not in eng.pending_activity:
                eng.commit_impulse_activity(owner, {"launches": []})

    eng.rng.d6 = lambda: 3  # type: ignore[method-assign]
    assert eng.commit_direct_fire("FED", {
        "orders": [{"weapon_id": "add_1", "target_id": drone.unit_id}]
    })["type"] == "ACK"
    assert eng.commit_direct_fire("KLINGON", {"orders": []})["type"] == "ACK"
    assert add_rack.ammo_remaining == 4
    assert drone.destroyed is True