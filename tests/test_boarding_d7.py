from __future__ import annotations

from engine.game_loop import Facing, GameEngine, Hex


class FixedRNG:
    def __init__(self, rolls: list[int]) -> None:
        self._rolls = list(rolls)

    def d6(self) -> int:
        return self._rolls.pop(0)


def _setup_boarding_scenario(rolls: list[int] | None = None):
    eng = GameEngine(match_id="test-d7")
    if rolls is not None:
        eng.rng = FixedRNG(rolls)
    fed = next(u for u in eng.units.values() if u.owner == "FED")
    kln = next(u for u in eng.units.values() if u.owner != "FED")
    fed.pos, fed.facing = Hex.from_sfb("1010"), Facing.B
    kln.pos, kln.facing = Hex.from_sfb("1309"), Facing.E  # Range 3
    eng.phase = "6B_IMPULSE_ACTIVITY"
    return eng, fed, kln


def test_d7_1_boarding_validation_range_and_shields():
    eng, fed, kln = _setup_boarding_scenario()

    # Shield up -> must reject
    res_shield = eng.send_boarding_party(
        "FED", {"unit_id": fed.unit_id, "target_id": kln.unit_id, "count": 1}
    )
    assert res_shield["type"] == "ERROR"
    assert "shield" in res_shield["message"].lower()

    # Drop all target shields, move out of range (> 5) -> must reject
    for s in kln.shields:
        kln.shields[s] = 0
    kln.pos = Hex.from_sfb("2010")
    res_range = eng.send_boarding_party(
        "FED", {"unit_id": fed.unit_id, "target_id": kln.unit_id, "count": 1}
    )
    assert res_range["type"] == "ERROR"
    assert "range" in res_range["message"].lower()


def test_d7_3_and_d7_5_boarding_combat_and_ship_capture():
    # Attacker rolls 6 (2x casualties), Defender rolls 1 (0 casualties)
    eng, fed, kln = _setup_boarding_scenario(rolls=[6, 1])
    for s in kln.shields:
        kln.shields[s] = 0

    fed.boarding_parties = 6
    kln.boarding_parties = 2
    fed.systems["transporters"] = 3

    res = eng.send_boarding_party(
        "FED", {"unit_id": fed.unit_id, "target_id": kln.unit_id, "count": 3}
    )
    assert res["type"] == "ACK"
    assert fed.boarding_parties == 3
    assert fed.transporters_used_this_turn == 3
    assert kln.enemy_boarding_parties["FED"] == 3

    # End-of-turn combat: 3 FED Marines (d6=6 -> 2 kills) vs 2 KLN Marines (d6=1 -> 0 kills) -> CAPTURE!
    eng._resolve_boarding_combat()
    assert kln.owner == "FED"
    assert kln.boarding_parties == 3
    assert not kln.enemy_boarding_parties