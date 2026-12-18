from engine.game_loop import GameEngine


def test_damage_control_rating_allocation_and_box_repair():
 eng = GameEngine(seed=5, enable_seeking_weapons=False)
 fed = eng.units["fed_ca_1"]

 # Fed CA starts with damage_control_track [4, 4, 2, 2, 2, 0] -> rating 4
 assert fed.damage_control_rating == 4

 # Allocating above rating (5 > 4) is rejected
 bad = eng.submit_eaf("FED", {"life_support": "1", "damage_control": "5"})
 assert bad["type"] == "EAF_INVALID"

 # Simulate battle damage: 1 left_warp box and 1 PH-1 destroyed
 fed.destroy_dac_box("left_warp")
 fed.destroy_dac_box("phasers")
 assert fed.warp_engines["left_warp"] == 14
 assert fed.weapons[0].destroyed is True

 # Allocate 4 DC energy -> banks 4 repair points
 assert eng.submit_eaf("FED", {"life_support": "1", "damage_control": "4"})["type"] == "ACK"
 assert eng.submit_eaf("KLINGON", {"life_support": "1"})["type"] == "ACK"
 assert fed.repair_points == 4

 # Cannot repair left_warp yet (needs 5 pts, only have 4)
 err = eng.repair_system("FED", {"unit_id": "fed_ca_1", "target": "left_warp"})
 assert err["type"] == "ERROR"

 # Can repair destroyed PH-1 (costs 4 pts)
 ok = eng.repair_system("FED", {"unit_id": "fed_ca_1", "target": f"weapon:{fed.weapons[0].weapon_id}"})
 assert ok["type"] == "ACK"
 assert fed.weapons[0].destroyed is False
 assert fed.repair_points == 0

 # Losing 2 damage_control boxes drops rating from 4 to 2
 fed.destroy_dac_box("damage_control")
 fed.destroy_dac_box("damage_control")
 assert fed.damage_control_rating == 2