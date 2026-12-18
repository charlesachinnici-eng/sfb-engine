from engine.game_loop import GameEngine
from engine.hex_grid import Hex


def _skip_remaining_turn(eng: GameEngine) -> None:
    """Pass all remaining 6D impulses (and move forward if needed) until next Phase 1."""
    while eng.phase != "1_ENERGY_ALLOCATION":
        if eng.phase == "6A_MOVEMENT":
            for uid in list(eng.move_batches[0]):
                owner = eng.units[uid].owner
                eng.submit_move(owner, {"unit_id": uid, "action": "FORWARD"})
        elif eng.phase == "6D_DIRECT_FIRE":
            eng.commit_direct_fire("FED", {"orders": []})
            eng.commit_direct_fire("KLINGON", {"orders": []})


def test_photon_two_turn_arming_overload_and_holding():
    eng = GameEngine(seed=1)

    # Turn 1: Fed puts 2W into phot_a and phot_b (arming stage 1); Klingon arms 2 standard disruptors
    assert eng.submit_eaf("FED", {
        "life_support": "1",
        "warp_movement": "0",
        "heavy_weapons": [
            {"weapon_id": "phot_a", "energy": "2"},
            {"weapon_id": "phot_b", "energy": "2"},
        ],
    })["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {
        "life_support": "1",
        "warp_movement": "0",
        "heavy_weapons": [
            {"weapon_id": "disr_a", "energy": "2"},
            {"weapon_id": "disr_b", "energy": "4"},  # Overloaded
        ],
    })["type"] == "ACK"

    # Fog-of-war check: Klingon must NOT see Fed's private arming state
    kli_view = eng.project_for("KLINGON")
    fed_pub = next(u for u in kli_view["units"] if u["unit_id"] == "fed_ca_1")
    assert "private" not in fed_pub

    # Turn 1 Impulse 1: Fed photons are only at Turn-1 charge -> cannot fire yet
    err = eng.commit_direct_fire("FED", {
        "orders": [{"weapon_id": "phot_a", "target_id": "klingon_d7_1"}]
    })
    assert err["type"] == "ERROR" and "not fully armed" in err["message"]

    # Range is 10 -> Klingon's overloaded disr_b cannot fire beyond range 8 (A4.2)
    err_ovl = eng.commit_direct_fire("KLINGON", {
        "orders": [{"weapon_id": "disr_b", "target_id": "fed_ca_1"}]
    })
    assert err_ovl["type"] == "ERROR" and "max range is 8" in err_ovl["message"]

    # Finish Turn 1 without firing disruptors -> disruptors lose charge at end of turn (E3.24)
    _skip_remaining_turn(eng)
    assert eng.turn == 2 and eng.phase == "1_ENERGY_ALLOCATION"
    d7 = eng.units["klingon_d7_1"]
    assert not any(w.armed for w in d7.weapons if w.weapon_type == "DISRUPTOR")

    # Turn 2: Fed completes phot_a as standard (+2W -> 8dmg) and phot_b as full overload (+6W -> 16dmg)
    # Place ships at Range 6 so overloads are in range
    eng.units["fed_ca_1"].pos = Hex.from_sfb("1010")
    eng.units["klingon_d7_1"].pos = Hex.from_sfb("1607")
    assert eng.units["fed_ca_1"].pos.distance_to(eng.units["klingon_d7_1"].pos) == 6

    assert eng.submit_eaf("FED", {
        "life_support": "1",
        "warp_movement": "0",
        "heavy_weapons": [
            {"weapon_id": "phot_a", "energy": "2"},
            {"weapon_id": "phot_b", "energy": "6"},
        ],
    })["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {"life_support": "1", "warp_movement": "0"})["type"] == "ACK"

    fed = eng.units["fed_ca_1"]
    phot_a = next(w for w in fed.weapons if w.weapon_id == "phot_a")
    phot_b = next(w for w in fed.weapons if w.weapon_id == "phot_b")
    assert phot_a.armed and not phot_a.is_overloaded and phot_a.energy_loaded == 4
    assert phot_b.armed and phot_b.is_overloaded and phot_b.energy_loaded == 8

    # Fire phot_b (overloaded) on Turn 2 Imp 1, keep phot_a armed for Turn 3 hold
    assert eng.commit_direct_fire("FED", {
        "orders": [{"weapon_id": "phot_b", "target_id": "klingon_d7_1"}]
    })["type"] == "ACK"
    assert eng.commit_direct_fire("KLINGON", {"orders": []})["type"] == "ACK"
    assert not phot_b.armed and phot_a.armed

    # Advance to Turn 3 and verify holding phot_a costs 1 warp power
    _skip_remaining_turn(eng)
    assert eng.turn == 3
    assert eng.submit_eaf("FED", {
        "life_support": "1",
        "warp_movement": "0",
        "heavy_weapons": [{"weapon_id": "phot_a", "energy": "1"}],
    })["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {"life_support": "1", "warp_movement": "0"})["type"] == "ACK"
    assert phot_a.armed and phot_a.energy_loaded == 4


def test_impulse_of_decision_eight_impulse_cooldown():
    """(A5.0) A weapon fired on Turn 1 Imp 30 cannot fire again until Turn 2 Imp 6."""
    eng = GameEngine(seed=10)
    eng.units["fed_ca_1"].pos = Hex.from_sfb("1010")
    eng.units["klingon_d7_1"].pos = Hex.from_sfb("1508")  # Range 5

    eng.submit_eaf("FED", {"life_support": "1", "phasers": "6", "warp_movement": "0"})
    eng.submit_eaf("KLINGON", {
        "life_support": "1", "warp_movement": "0",
        "heavy_weapons": [{"weapon_id": "disr_a", "energy": "2"}],
    })

    # Fast-forward to Impulse 30
    while eng.impulse < 30:
        eng.commit_direct_fire("FED", {"orders": []})
        eng.commit_direct_fire("KLINGON", {"orders": []})
    assert eng.impulse == 30

    # Klingon fires disr_a on Turn 1 Impulse 30
    assert eng.commit_direct_fire("FED", {"orders": []})["type"] == "ACK"
    assert eng.commit_direct_fire("KLINGON", {
        "orders": [{"weapon_id": "disr_a", "target_id": "fed_ca_1"}]
    })["type"] == "ACK"

    _skip_remaining_turn(eng)
    assert eng.turn == 2

    # Turn 2: Klingon re-arms disr_a, but cannot fire on Impulses 1-5
    eng.submit_eaf("FED", {"life_support": "1", "warp_movement": "0"})
    eng.submit_eaf("KLINGON", {
        "life_support": "1", "warp_movement": "0",
        "heavy_weapons": [{"weapon_id": "disr_a", "energy": "2"}],
    })

    for imp in range(1, 6):
        assert eng.impulse == imp
        blocked = eng.commit_direct_fire("KLINGON", {
            "orders": [{"weapon_id": "disr_a", "target_id": "fed_ca_1"}]
        })
        assert blocked["type"] == "ERROR" and "cooldown" in blocked["message"]
        eng.commit_direct_fire("FED", {"orders": []})
        eng.commit_direct_fire("KLINGON", {"orders": []})

    # Impulse 6: cooldown expires -> fire succeeds
    assert eng.impulse == 6
    assert eng.commit_direct_fire("KLINGON", {
        "orders": [{"weapon_id": "disr_a", "target_id": "fed_ca_1"}]
    })["type"] == "ACK"