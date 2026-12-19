from __future__ import annotations

from fractions import Fraction

from engine.game_loop import Facing, GameEngine


class FixedRNG:
    def __init__(self, rolls: list[int]) -> None:
        self._rolls = list(rolls)

    def d6(self) -> int:
        return self._rolls.pop(0)


def _setup_engine(rolls: list[int] | None = None) -> tuple[GameEngine, object]:
    eng = GameEngine(match_id="test-c5-c6")
    if rolls is not None:
        eng.rng = FixedRNG(rolls)
    unit = next(u for u in eng.units.values() if u.owner == "FED")
    return eng, unit


def test_c5_tactical_maneuver_at_speed_0_and_1():
    eng, unit = _setup_engine()
    unit.practical_speed = 0
    unit.reserve_power = Fraction(2)
    facings = list(Facing)
    start_idx = facings.index(unit.facing)

    res = eng.submit_tactical_maneuver("FED", {"unit_id": unit.unit_id, "direction": "RIGHT"})
    assert res["type"] == "ACK"
    assert unit.facing == facings[(start_idx + 1) % len(facings)]
    assert unit.reserve_power == Fraction(1)
    assert unit.tac_used_this_impulse is True

    # Second TAC in the same impulse must be rejected (C5.12)
    res2 = eng.submit_tactical_maneuver("FED", {"unit_id": unit.unit_id, "direction": "LEFT"})
    assert res2["type"] == "ERROR"


def test_c5_tactical_maneuver_rejected_above_speed_1():
    eng, unit = _setup_engine()
    unit.practical_speed = 8
    unit.reserve_power = Fraction(4)

    res = eng.submit_tactical_maneuver("FED", {"unit_id": unit.unit_id, "direction": "LEFT"})
    assert res["type"] == "ERROR"
    assert "Speed 0 or 1" in res["message"]


def test_c6_5_first_het_gets_minus_2_bonus_and_second_het_can_breakdown():
    # breakdown_rating = 5 (breaks down when mod_roll >= 5)
    # 1st HET: d6=6 -> 6 - 2 (first-HET bonus) + 0 = 4 < 5 (SAFE)
    # 2nd HET same turn: d6=4 -> 4 - 0 + 1 (same-turn penalty) = 5 >= 5 (BREAKDOWN!)
    eng, unit = _setup_engine(rolls=[6, 4])
    unit.practical_speed = 12
    unit.reserve_power = Fraction(10)
    unit.breakdown_rating = 5

    # Execute 1st HET through movement resolution
    eng.phase = "6A_MOVEMENT"
    eng.move_batches = [[unit.unit_id]]
    eng.pending_moves.clear()
    res1 = eng.submit_move("FED", {"unit_id": unit.unit_id, "action": "HET", "new_facing": "B"})
    assert res1["type"] == "ACK"
    assert unit.het_bonus_used is True
    assert unit.het_count_this_turn == 1
    assert unit.het_broken_down is False
    assert unit.practical_speed == 12

    # Execute 2nd HET on the same turn
    eng.phase = "6A_MOVEMENT"
    eng.move_batches = [[unit.unit_id]]
    eng.pending_moves.clear()
    res2 = eng.submit_move("FED", {"unit_id": unit.unit_id, "action": "HET", "new_facing": "D"})
    assert res2["type"] == "ACK"
    assert unit.het_count_this_turn == 2
    assert unit.het_broken_down is True
    assert unit.practical_speed == 0

    # Broken-down ship cannot perform a TAC
    tac_res = eng.submit_tactical_maneuver("FED", {"unit_id": unit.unit_id, "direction": "RIGHT"})
    assert tac_res["type"] == "ERROR"