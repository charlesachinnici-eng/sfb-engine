from engine.game_loop import GameEngine
from engine.tables import get_turn_mode, will_move_on_impulse


def test_impulse_chart_matches_rulebook_examples():
    # (C1.44) Speed 11 moves on 3, 6, 9, 12; Speed 8 on 4, 8, 12; Speed 7 on 5, 10
    assert [i for i in range(1, 13) if will_move_on_impulse(11, i)] == [3, 6, 9, 12]
    assert [i for i in range(1, 13) if will_move_on_impulse(8, i)] == [4, 8, 12]
    assert [i for i in range(1, 13) if will_move_on_impulse(7, i)] == [5, 10]
    # (C8.102) Speed 16 moves on 16 & 18 (not 17); Speed 17 moves on 17
    assert will_move_on_impulse(16, 16) and not will_move_on_impulse(16, 17)
    assert will_move_on_impulse(17, 17)
    # (C3.33) Speed 1 moves only on Impulse 32 with Turn Mode 0
    assert [i for i in range(1, 33) if will_move_on_impulse(1, i)] == [32]
    assert get_turn_mode("D", 1, impulse=32) == 0


def test_full_cadet_impulse_precedence_and_combat():
    eng = GameEngine(seed=42)
    assert eng.phase == "1_ENERGY_ALLOCATION"

    # Both ships allocate Speed 10 -> CA (Turn Mode D=3) must move BEFORE D7 (Turn Mode B=2)
    res_f = eng.submit_eaf("FED", {
        "life_support": "1", "phasers": "6", "warp_movement": "10",
        "specific_reinforcement": {1: "2"},
    })
    assert res_f["type"] == "ACK"
    assert eng.phase == "1_ENERGY_ALLOCATION"

    res_k = eng.submit_eaf("KLINGON", {
        "life_support": "1", "phasers": "6", "warp_movement": "10",
        "general_reinforcement": "4",  # 2 general reinforcement points (D3.341)
    })
    assert res_k["type"] == "ACK"

    # Impulses 1-3 have no movers at Speed 10 -> engine starts straight in 6D
    for imp in (1, 2, 3):
        assert eng.impulse == imp and eng.phase == "6D_DIRECT_FIRE"
        eng.commit_direct_fire("FED", {"orders": []})
        eng.commit_direct_fire("KLINGON", {"orders": []})

    # Impulse 4: Speed 10 moves! (C1.313) Fed CA (D) precedes Klingon D7 (B)
    assert eng.impulse == 4 and eng.phase == "6A_MOVEMENT"
    assert eng.move_batches == [["fed_ca_1"], ["klingon_d7_1"]]

    # Starting from Speed 0, CA cannot turn or sideslip on its first hex (C3.43)
    assert eng.submit_move("FED", {"unit_id": "fed_ca_1", "action": "TURN_LEFT"})["type"] == "ERROR"
    assert eng.submit_move("FED", {"unit_id": "fed_ca_1", "action": "FORWARD"})["type"] == "ACK"

    # Now D7 moves
    assert eng.submit_move("KLINGON", {"unit_id": "klingon_d7_1", "action": "FORWARD"})["type"] == "ACK"
    assert eng.phase == "6D_DIRECT_FIRE"

    # Both fire forward phasers simultaneously at Range 8
    d7 = eng.units["klingon_d7_1"]
    ca = eng.units["fed_ca_1"]
    assert ca.pos.distance_to(d7.pos) == 8

    eng.commit_direct_fire("FED", {
        "orders": [
            {"weapon_id": "ph1_1", "target_id": "klingon_d7_1"},
            {"weapon_id": "ph1_2", "target_id": "klingon_d7_1"},
        ]
    })
    # Damage must NOT apply until Klingon also locks in (B2.4)
    assert d7.general_reinforcement_pts == 2
    assert eng.impulse == 4

    eng.commit_direct_fire("KLINGON", {
        "orders": [{"weapon_id": "ph2_f1", "target_id": "fed_ca_1"}]
    })
    assert eng.impulse == 5
    assert ca.capacitor_energy == 4  # 6 - 2 phaser-1s fired
    assert d7.capacitor_energy == 5  # 6 - 1 phaser-2 fired