from itertools import chain, repeat

from engine.game_loop import GameEngine
from engine.hex_grid import Facing, Hex


def test_photon_proximity_fuse_range_validation_and_half_damage():
    eng = GameEngine(seed=50, enable_seeking_weapons=False)
    fed = eng.units["fed_ca_1"]
    kli = eng.units["klingon_d7_1"]
    fed.pos, fed.facing = Hex.from_sfb("0510"), Facing.B
    kli.pos, kli.facing = Hex.from_sfb("1505"), Facing.E  # Range 10

    phot = next(w for w in fed.weapons if w.weapon_id == "phot_a")
    phot.arming_stage = 2
    phot.energy_loaded = 4
    phot.armed = True
    phot.is_overloaded = False

    assert eng.submit_eaf("FED", {"life_support": "1", "heavy_weapons": [{"weapon_id": "phot_a", "energy": "1"}]})["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {"life_support": "1"})["type"] == "ACK"

    # At Range 10 (9-12 bracket), standard photon hits on <=2; Proximity Fuse hits on <=3 for 4 dmg
    rolls = chain([3], repeat(1))
    eng.rng.d6 = lambda: next(rolls)  # type: ignore[method-assign]
    start_sh1 = kli.shields[1]

    assert eng.commit_direct_fire("FED", {
        "orders": [{"weapon_id": "phot_a", "target_id": "klingon_d7_1", "proximity": True}]
    })["type"] == "ACK"
    assert eng.commit_direct_fire("KLINGON", {"orders": []})["type"] == "ACK"

    assert kli.shields[1] == start_sh1 - 4

    kli.pos = Hex.from_sfb("1008")  # Range 5
    phot.fired_this_turn = False
    phot.next_fireable_tick = 1
    phot.armed = True
    phot.energy_loaded = 4
    err = eng.commit_direct_fire("FED", {
        "orders": [{"weapon_id": "phot_a", "target_id": "klingon_d7_1", "proximity": True}]
    })
    assert err["type"] == "ERROR"


def test_klingon_uim_bonus_burnout_and_derfacs():
    eng = GameEngine(seed=51, enable_seeking_weapons=False)
    fed = eng.units["fed_ca_1"]
    kli = eng.units["klingon_d7_1"]
    fed.pos, fed.facing = Hex.from_sfb("0410"), Facing.B
    kli.pos, kli.facing = Hex.from_sfb("2201"), Facing.E  # Range 18 (DERFACS -> R15)

    assert kli.has_uim is True
    assert kli.has_derfacs is True
    assert fed.has_uim is False

    assert eng.submit_eaf("FED", {"life_support": "1"})["type"] == "ACK"
    assert eng.submit_eaf("KLINGON", {
        "life_support": "1",
        "heavy_weapons": [{"weapon_id": "disr_a", "energy": "2"}],
    })["type"] == "ACK"

    # Roll 5 for shot (with -1 UIM -> 4, hits at DERFACS R15), then roll 6 for UIM burnout
    rolls = chain([5, 6], repeat(1))
    eng.rng.d6 = lambda: next(rolls)  # type: ignore[method-assign]
    start_sh1 = fed.shields[1]

    assert eng.commit_direct_fire("FED", {"orders": []})["type"] == "ACK"
    assert eng.commit_direct_fire("KLINGON", {
        "orders": [{"weapon_id": "disr_a", "target_id": "fed_ca_1", "use_uim": True}]
    })["type"] == "ACK"

    assert fed.shields[1] < start_sh1
    assert kli.uim_burned_out is True

    disr = next(w for w in kli.weapons if w.weapon_id == "disr_a")
    disr.fired_this_turn = False
    disr.next_fireable_tick = 1
    disr.armed = True
    err = eng.commit_direct_fire("KLINGON", {
        "orders": [{"weapon_id": "disr_a", "target_id": "fed_ca_1", "use_uim": True}]
    })
    assert err["type"] == "ERROR"