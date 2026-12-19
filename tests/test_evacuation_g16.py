from engine.game_loop import GameEngine


def test_abandon_ship_marks_derelict_and_triggers_game_over() -> None:
    eng = GameEngine()
    units = list(eng.units.values())
    doomed = units[0]
    for u in units[1:]:
        if u.owner == doomed.owner:
            u.destroyed = True

    res = eng.submit_abandon_ship(doomed.owner, {"unit_id": doomed.unit_id})
    assert res.get("type") == "ACK", f"Expected ACK, got: {res}"
    assert doomed.abandoned is True
    assert doomed.destroyed is False
    assert doomed.boarding_parties == 0
    assert eng.phase == "GAME_OVER"

    snap = eng.project_for(doomed.owner)
    proj = next(u for u in snap["units"] if u["unit_id"] == doomed.unit_id)
    assert proj["abandoned"] is True