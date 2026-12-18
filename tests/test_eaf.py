from fractions import Fraction
from engine.eaf import EAFSubmission, ShipTurnContext, WeaponAllocation, validate_eaf


def test_a50_fed_ca_turn1_allocation():
    ctx = ShipTurnContext(
        size_class=3,
        move_cost=Fraction(1),
        available_warp=30,
        available_impulse=4,
        available_reactor=0,
        charged_batteries=Fraction(4),
        discharged_battery_capacity=Fraction(0),
        prev_practical_speed=0,
        prev_direction="FORWARD",
        shield_boxes_remaining={1: 30, 2: 24, 3: 24, 4: 24, 5: 24, 6: 24},
        warp_only_weapon_ids={"phot_a", "phot_b", "phot_c", "phot_d"},
    )
    eaf = EAFSubmission(
        turn=1,
        life_support="1",
        phasers="6",
        heavy_weapons=[
            WeaponAllocation(weapon_id=f"phot_{x}", energy="2")
            for x in ("a", "b", "c", "d")
        ],
        specific_reinforcement={1: "12"},
        warp_movement="4",
    )

    res = validate_eaf(eaf, ctx)
    assert res.valid, res.errors
    assert res.total_power_used == Fraction(34)
    assert res.battery_power_used == Fraction(0)
    assert res.practical_speed == 4