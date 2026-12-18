from fractions import Fraction
import pytest

from engine.game_loop import GameEngine, SeekingWeaponRuntime
from engine.hex_grid import Facing, Hex
from engine.scenario_loader import ScenarioTemplate


def _terrain_scenario() -> ScenarioTemplate:
    return ScenarioTemplate.model_validate({
        "scenario_id": "terrain_p2_test",
        "title": "Terrain P2.0 Skirmish",
        "map_cols": 24,
        "map_rows": 16,
        "terrain": {
            "0910": "PLANET",
            "1110": "ASTEROID",
        },
        "units": [
            {"unit_id": "fed_1", "ship_id": "fed_ca_cadet", "owner": "FED", "hex": "0810", "facing": "B"},
            {"unit_id": "kli_1", "ship_id": "klingon_d7_cadet", "owner": "KLINGON", "hex": "1410", "facing": "E"},
        ],
    })


def _advance_to_phase(eng: GameEngine, target_phase: str, max_steps: int = 300) -> None:
    steps = 0
    while eng.phase != target_phase:
        steps += 1
        assert steps < max_steps, f"Stuck in phase {eng.phase} on impulse {eng.impulse}"
        if eng.phase == "6A_MOVEMENT":
            batch = list(eng.move_batches[0]) if eng.move_batches else []
            for uid in batch:
                if uid not in eng.pending_moves:
                    ship = eng.units[uid]
                    legal = ship.legal_moves(eng.impulse)
                    moved = False
                    for action in ("SLIP_LEFT", "SLIP_RIGHT", "FORWARD", "TURN_LEFT", "TURN_RIGHT"):
                        if action in legal:
                            res = eng.submit_move(ship.owner, {"unit_id": uid, "action": action})
                            if res.get("type") == "ACK":
                                moved = True
                                break
                    assert moved, (
                        f"Unit {uid} at {ship.pos.to_sfb()} ({ship.facing.name}) has no "
                        f"passable move from legal_moves={legal}"
                    )
        elif eng.phase == "6B_IMPULSE_ACTIVITY":
            for owner in sorted(eng._active_owners()):
                if owner not in eng.pending_activity:
                    eng.commit_impulse_activity(owner, {"launches": []})
        elif eng.phase == "6D_DIRECT_FIRE":
            for owner in sorted(eng._active_owners()):
                if owner not in eng.pending_fire:
                    eng.commit_direct_fire(owner, {"orders": []})
        else:
            raise AssertionError(f"Unexpected phase {eng.phase} while advancing to {target_phase}")


def test_planet_blocks_movement_and_line_of_fire():
    eng = GameEngine(seed=70, scenario=_terrain_scenario())
    fed = eng.units["fed_1"]
    kli = eng.units["kli_1"]

    # Place kli_1 dead-center behind Planet 0910 along Facing B (0810 -> 0910 -> 1009)
    planet_hex = fed.pos.step(fed.facing)
    beyond_hex = planet_hex.step(fed.facing)
    assert planet_hex == Hex.from_sfb("0910")
    kli.pos = beyond_hex

    # Ship is already underway so it can legally sideslip past the planet after FORWARD is rejected
    fed.hexes_since_slip = 1

    assert eng.submit_eaf(
        "FED", {"life_support": "1", "warp_movement": "10", "phasers": "4"}
    )["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {"life_support": "1"})["type"] == "ACK"

    _advance_to_phase(eng, "6A_MOVEMENT")

    # Moving FORWARD from 0810 (Facing B) into Planet 0910 is rejected
    err_move = eng.submit_move("FED", {"unit_id": "fed_1", "action": "FORWARD"})
    assert err_move["type"] == "ERROR"
    assert "P2.1" in err_move["message"]

    # Sideslip around the planet to finish 6A and enter 6D
    assert eng.submit_move("FED", {"unit_id": "fed_1", "action": "SLIP_LEFT"})["type"] == "ACK"
    _advance_to_phase(eng, "6D_DIRECT_FIRE")

    # Restore fed_1 to 0810 facing B so Planet 0910 sits squarely on the LoF to kli_1
    fed.pos, fed.facing = Hex.from_sfb("0810"), Facing.B
    kli.pos = beyond_hex

    prev = eng.preview_shot({"shooter_id": "fed_1", "target_id": "kli_1", "arc": "FA"})
    assert prev["blocked_by_planet"] is True

    err_fire = eng.commit_direct_fire("FED", {
        "orders": [{"weapon_id": "ph1_1", "target_id": "kli_1"}]
    })
    assert err_fire["type"] == "ERROR"
    assert "P2.1" in err_fire["message"]


def test_asteroid_hazard_and_obscuration_shift():
    eng = GameEngine(seed=71, scenario=_terrain_scenario())
    fed = eng.units["fed_1"]
    kli = eng.units["kli_1"]

    fed.pos, fed.facing = Hex.from_sfb("1010"), Facing.B
    kli.pos, kli.facing = Hex.from_sfb("1310"), Facing.E

    assert eng.submit_eaf("FED", {"life_support": "1", "warp_movement": "10"})["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {"life_support": "1"})["type"] == "ACK"

    _advance_to_phase(eng, "6A_MOVEMENT")

    # Force asteroid hazard roll = 6 -> 4 damage to Shield #1
    eng.rng.d6 = lambda: 6  # type: ignore[method-assign]
    start_sh1 = fed.shields[1]
    assert eng.submit_move("FED", {"unit_id": "fed_1", "action": "FORWARD"})["type"] == "ACK"
    assert fed.pos == Hex.from_sfb("1110")
    assert fed.shields[1] == start_sh1 - 4

    prev = eng.preview_shot({"shooter_id": "kli_1", "target_id": "fed_1", "arc": "FA"})
    assert prev["ew_shift"] >= 1
    
    
def test_trapped_ship_with_reserve_power_escapes_via_emergency_decel():
    eng = GameEngine(seed=72, scenario=_terrain_scenario())
    fed = eng.units["fed_1"]

    # Trapped facing Planet 0910: only legal move is FORWARD, but 4 charged batteries can pay EmDecel (4)
    fed.hexes_since_turn = 0
    fed.hexes_since_slip = 0
    assert fed.total_reserve_available >= Fraction(4)

    assert eng.submit_eaf("FED", {"life_support": "1", "warp_movement": "10"})["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {"life_support": "1"})["type"] == "ACK"

    _advance_to_phase(eng, "6A_MOVEMENT")

    # Voluntary crash is still blocked because Emergency Decel is available
    err_move = eng.submit_move("FED", {"unit_id": "fed_1", "action": "FORWARD"})
    assert err_move["type"] == "ERROR"
    assert "P2.1" in err_move["message"]

    # Declaring Emergency Decel drops speed to 0 and clears the 6A move batch cleanly
    assert eng.declare_emergency_decel("FED", {"unit_id": "fed_1"})["type"] == "ACK"
    assert fed.practical_speed == 0
    assert fed.destroyed is False
    assert eng.phase != "6A_MOVEMENT"


def test_trapped_ship_without_reserve_power_collides_with_planet_p2_1():
    eng = GameEngine(seed=73, scenario=_terrain_scenario())
    fed = eng.units["fed_1"]

    # Trapped facing Planet 0910 with no legal turn/slip and zero reserve/battery power
    fed.hexes_since_turn = 0
    fed.hexes_since_slip = 0
    fed.charged_batteries = Fraction(0)

    assert eng.submit_eaf("FED", {"life_support": "1", "warp_movement": "10"})["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {"life_support": "1"})["type"] == "ACK"

    _advance_to_phase(eng, "6A_MOVEMENT")
    assert fed.total_reserve_available == Fraction(0)

    # Forced FORWARD enters Planet 0910, destroys fed_1 under P2.1, and concludes without deadlock
    res = eng.submit_move("FED", {"unit_id": "fed_1", "action": "FORWARD"})
    assert res["type"] == "ACK"
    assert fed.destroyed is True
    assert fed.pos == Hex.from_sfb("0910")
    assert eng.phase == "GAME_OVER"
    assert any(
        ev.category == "DAMAGE" and ev.public_data.get("cause") == "PLANET_COLLISION"
        for ev in eng.combat_log.raw_events
    )
    
    
@pytest.mark.parametrize("weapon_type", ["DRONE", "PLASMA_F"])
def test_seeking_weapons_route_around_planet_hexes(weapon_type: str):
    eng = GameEngine(seed=74, scenario=_terrain_scenario())
    fed = eng.units["fed_1"]
    kli = eng.units["kli_1"]

    # Place Planet 0910 directly between fed_1 (0810) and kli_1 along Facing B
    start_hex = Hex.from_sfb("0810")
    planet_hex = start_hex.step(Facing.B)
    target_hex = planet_hex.step(Facing.B)
    assert planet_hex == Hex.from_sfb("0910")

    fed.pos, fed.facing = start_hex, Facing.B
    kli.pos, kli.facing = target_hex, Facing.E

    # Keep both ships stationary (Speed 0) so seeking movement drives each impulse cleanly
    assert eng.submit_eaf("FED", {"life_support": "1"})["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {"life_support": "1"})["type"] == "ACK"
    assert eng.phase == "6D_DIRECT_FIRE"

    spec = eng.seeking_table[weapon_type]
    is_plasma = weapon_type == "PLASMA_F"
    seeker = SeekingWeaponRuntime(
        unit_id=f"test_{weapon_type.lower()}",
        name=f"Test {weapon_type}",
        owner="FED",
        color="#38bdf8",
        launcher_id="fed_1",
        target_id="kli_1",
        weapon_type=weapon_type,
        pos=start_hex,
        facing=Facing.B,
        speed=int(spec["speed"]),
        hp=999 if is_plasma else int(spec["hp"]),
        max_hp=999 if is_plasma else int(spec["hp"]),
        warhead=(
            eng._plasma_warhead_at_range(weapon_type, 0)
            if is_plasma
            else int(spec["warhead"])
        ),
        launch_tick=eng.current_tick,
        expires_at_tick=eng.current_tick + 96,
    )
    eng.seeking_weapons[seeker.unit_id] = seeker

    visited_hexes: list[str] = []
    for _ in range(15):
        if seeker.impacted or seeker.destroyed or eng.phase == "GAME_OVER":
            break
        if eng.phase == "6B_IMPULSE_ACTIVITY":
            for owner in sorted(eng._active_owners()):
                if owner not in eng.pending_activity:
                    eng.commit_impulse_activity(owner, {"launches": []})
        elif eng.phase == "6D_DIRECT_FIRE":
            for owner in sorted(eng._active_owners()):
                if owner not in eng.pending_fire:
                    eng.commit_direct_fire(owner, {"orders": []})
        else:
            raise AssertionError(f"Unexpected phase {eng.phase} during seeking-weapon routing")
        visited_hexes.append(seeker.pos.to_sfb())

    assert seeker.impacted is True
    assert seeker.destroyed is True
    # Direct distance through the planet is 2; routing around it requires at least 3 hexes
    assert seeker.hexes_traveled >= 3
    assert planet_hex.to_sfb() not in visited_hexes

    move_hexes = [
        ev.public_data["to_hex"]
        for ev in eng.combat_log.raw_events
        if ev.category == "DRONE_MOVE" and ev.public_data.get("drone_id") == seeker.unit_id
    ]
    assert len(move_hexes) >= 3
    assert planet_hex.to_sfb() not in move_hexes
    assert move_hexes[-1] == target_hex.to_sfb()

    impacts = [
        ev
        for ev in eng.combat_log.raw_events
        if ev.category == "DRONE_IMPACT" and ev.public_data.get("drone_id") == seeker.unit_id
    ]
    assert len(impacts) == 1
    assert impacts[0].public_data["target_id"] == "kli_1"
    assert impacts[0].public_data["damage"] > 0
    
def _step_seeking_counter(eng: GameEngine, counter: SeekingWeaponRuntime, max_steps: int = 16) -> None:
    start_traveled = counter.hexes_traveled
    for _ in range(max_steps):
        if counter.hexes_traveled > start_traveled or counter.destroyed or eng.phase == "GAME_OVER":
            return
        if eng.phase == "6B_IMPULSE_ACTIVITY":
            for owner in sorted(eng._active_owners()):
                if owner not in eng.pending_activity:
                    eng.commit_impulse_activity(owner, {"launches": []})
        elif eng.phase == "6D_DIRECT_FIRE":
            for owner in sorted(eng._active_owners()):
                if owner not in eng.pending_fire:
                    eng.commit_direct_fire(owner, {"orders": []})
        else:
            raise AssertionError(f"Unexpected phase {eng.phase} while stepping seeking counter")
    raise AssertionError(f"{counter.unit_id} did not move within {max_steps} steps")


def test_drone_asteroid_hazard_destroys_before_impact_and_allows_safe_passage():
    # Case 1: Roll 6 destroys drone entering asteroid hex 1110 before impacting kli_1 in that hex
    eng = GameEngine(seed=75, scenario=_terrain_scenario())
    fed, kli = eng.units["fed_1"], eng.units["kli_1"]
    start_hex = Hex.from_sfb("1010")
    asteroid_hex = start_hex.step(Facing.B)
    assert asteroid_hex == Hex.from_sfb("1110")

    fed.pos, fed.facing = start_hex, Facing.B
    kli.pos, kli.facing = asteroid_hex, Facing.E
    start_shields = dict(kli.shields)

    assert eng.submit_eaf("FED", {"life_support": "1"})["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {"life_support": "1"})["type"] == "ACK"

    spec = eng.seeking_table["DRONE"]
    drone = SeekingWeaponRuntime(
        unit_id="ast_drone_hit",
        name="Test Drone Hit",
        owner="FED",
        color="#38bdf8",
        launcher_id="fed_1",
        target_id="kli_1",
        weapon_type="DRONE",
        pos=start_hex,
        facing=Facing.B,
        speed=int(spec["speed"]),
        hp=int(spec["hp"]),
        max_hp=int(spec["hp"]),
        warhead=int(spec["warhead"]),
        launch_tick=eng.current_tick,
        expires_at_tick=eng.current_tick + 96,
    )
    eng.seeking_weapons[drone.unit_id] = drone
    eng.rng.d6 = lambda: 6  # type: ignore[method-assign]

    _step_seeking_counter(eng, drone)

    assert drone.pos == asteroid_hex
    assert drone.hp == 0
    assert drone.destroyed is True
    assert drone.impacted is False
    assert kli.shields == start_shields
    assert any(
        ev.category == "DAMAGE"
        and ev.public_data.get("drone_id") == drone.unit_id
        and ev.public_data.get("cause") == "ASTEROID_HAZARD"
        for ev in eng.combat_log.raw_events
    )

    # Case 2: Roll 4 navigates safely without losing HP
    eng_safe = GameEngine(seed=76, scenario=_terrain_scenario())
    eng_safe.units["fed_1"].pos, eng_safe.units["fed_1"].facing = start_hex, Facing.B
    eng_safe.units["kli_1"].pos = Hex.from_sfb("1310")
    assert eng_safe.submit_eaf("FED", {"life_support": "1"})["type"] == "ACK"
    assert eng_safe.submit_eaf("KLINGON", {"life_support": "1"})["type"] == "ACK"

    safe_drone = SeekingWeaponRuntime(
        unit_id="ast_drone_safe",
        name="Test Drone Safe",
        owner="FED",
        color="#38bdf8",
        launcher_id="fed_1",
        target_id="kli_1",
        weapon_type="DRONE",
        pos=start_hex,
        facing=Facing.B,
        speed=int(spec["speed"]),
        hp=int(spec["hp"]),
        max_hp=int(spec["hp"]),
        warhead=int(spec["warhead"]),
        launch_tick=eng_safe.current_tick,
        expires_at_tick=eng_safe.current_tick + 96,
    )
    eng_safe.seeking_weapons[safe_drone.unit_id] = safe_drone
    eng_safe.rng.d6 = lambda: 4  # type: ignore[method-assign]

    _step_seeking_counter(eng_safe, safe_drone)

    assert safe_drone.pos == asteroid_hex
    assert safe_drone.destroyed is False
    assert safe_drone.hp == int(spec["hp"])


def test_plasma_torpedo_asteroid_hazard_reduces_warhead():
    eng = GameEngine(seed=77, scenario=_terrain_scenario())
    start_hex = Hex.from_sfb("1010")
    asteroid_hex = start_hex.step(Facing.B)
    eng.units["fed_1"].pos, eng.units["fed_1"].facing = start_hex, Facing.B
    eng.units["kli_1"].pos = Hex.from_sfb("1310")

    assert eng.submit_eaf("FED", {"life_support": "1"})["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {"life_support": "1"})["type"] == "ACK"

    pspec = eng.seeking_table["PLASMA_F"]
    plasma = SeekingWeaponRuntime(
        unit_id="ast_plasma_f",
        name="Test Plasma-F",
        owner="FED",
        color="#38bdf8",
        launcher_id="fed_1",
        target_id="kli_1",
        weapon_type="PLASMA_F",
        pos=start_hex,
        facing=Facing.B,
        speed=int(pspec["speed"]),
        hp=999,
        max_hp=999,
        warhead=eng._plasma_warhead_at_range("PLASMA_F", 0),
        launch_tick=eng.current_tick,
        expires_at_tick=eng.current_tick + 96,
    )
    eng.seeking_weapons[plasma.unit_id] = plasma
    eng.rng.d6 = lambda: 5  # type: ignore[method-assign]

    _step_seeking_counter(eng, plasma)

    base_wh = eng._plasma_warhead_at_range("PLASMA_F", plasma.hexes_traveled)
    assert plasma.pos == asteroid_hex
    assert plasma.damage_taken == 4
    assert plasma.warhead == max(0, base_wh - 2)
    assert plasma.destroyed is (plasma.warhead <= 0)


@pytest.mark.parametrize("shuttle_type", ["SHUTTLE_ADMIN", "SHUTTLE_SUICIDE"])
def test_shuttles_take_asteroid_hazard_damage_on_entry(shuttle_type: str):
    eng = GameEngine(seed=78, scenario=_terrain_scenario())
    start_hex = Hex.from_sfb("1010")
    asteroid_hex = start_hex.step(Facing.B)
    eng.units["fed_1"].pos, eng.units["fed_1"].facing = start_hex, Facing.B
    eng.units["kli_1"].pos = Hex.from_sfb("1310")

    assert eng.submit_eaf("FED", {"life_support": "1"})["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {"life_support": "1"})["type"] == "ACK"

    shuttle = SeekingWeaponRuntime(
        unit_id=f"ast_{shuttle_type.lower()}",
        name=f"Test {shuttle_type}",
        owner="FED",
        color="#38bdf8",
        launcher_id="fed_1",
        target_id="kli_1" if shuttle_type == "SHUTTLE_SUICIDE" else "",
        weapon_type=shuttle_type,
        pos=start_hex,
        facing=Facing.B,
        speed=6,
        hp=6,
        max_hp=6,
        warhead=18 if shuttle_type == "SHUTTLE_SUICIDE" else 0,
        launch_tick=eng.current_tick,
        expires_at_tick=eng.current_tick + 96,
    )
    eng.seeking_weapons[shuttle.unit_id] = shuttle
    eng.rng.d6 = lambda: 5  # type: ignore[method-assign]

    _step_seeking_counter(eng, shuttle)

    assert shuttle.pos == asteroid_hex
    assert shuttle.hp == 2
    assert shuttle.destroyed is False