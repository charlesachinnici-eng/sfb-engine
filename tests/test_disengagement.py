from engine.game_loop import GameEngine
from engine.hex_grid import Facing, Hex


def test_map_edge_disengagement_triggers_game_over() -> None:
    eng = GameEngine()

    units = list(eng.units.values())
    retreating = units[0]
    for u in units[1:]:
        if u.owner == retreating.owner:
            u.destroyed = True

    retreating.pos = Hex.from_offset(1, 1)
    retreating.facing = Facing.A
    retreating.speed = 8
    retreating.practical_speed = 8
    retreating.turn_mode_elapsed = 99
    retreating.sideslip_elapsed = 99

    eng.phase = "6A_MOVEMENT"
    eng.impulse = 1
    eng.move_batches = [[retreating.unit_id]]
    eng.pending_moves.clear()

    res = eng.submit_move(
        retreating.owner,
        {"unit_id": retreating.unit_id, "action": "FORWARD"},
    )

    assert res.get("type") == "ACK", f"Expected ACK, got: {res}"
    assert retreating.disengaged is True
    assert retreating.destroyed is False
    assert eng.phase == "GAME_OVER"

    snap = eng.project_for(retreating.owner)
    proj_unit = next(u for u in snap["units"] if u["unit_id"] == retreating.unit_id)
    assert proj_unit["disengaged"] is True


def test_mutual_agreement_end_game_propose_cancel_accept() -> None:
    eng = GameEngine()
    owners = sorted(eng._active_owners())
    assert len(owners) >= 2, "Expected at least two active factions"
    p1, p2 = owners[0], owners[1]

    # 1. Player 1 proposes ending the game -> pending, not GAME_OVER yet
    res = eng.submit_end_game_proposal(p1, {"action": "PROPOSE"})
    assert res.get("type") == "ACK"
    assert p1 in eng.end_game_proposals
    assert eng.phase != "GAME_OVER"
    assert eng.project_for(p2)["end_game_proposals"] == [p1]

    # 2. Player 1 cancels the proposal -> cleared
    res = eng.submit_end_game_proposal(p1, {"action": "CANCEL"})
    assert res.get("type") == "ACK"
    assert eng.end_game_proposals == set()
    assert eng.phase != "GAME_OVER"
    assert eng.project_for(p2)["end_game_proposals"] == []

    # 3. Player 1 proposes again, then all remaining active factions accept -> GAME_OVER
    res = eng.submit_end_game_proposal(p1, {"action": "PROPOSE"})
    assert res.get("type") == "ACK"
    assert eng.phase != "GAME_OVER"

    for other in owners[1:]:
        res = eng.submit_end_game_proposal(other, {"action": "PROPOSE"})
        assert res.get("type") == "ACK"

    assert eng.phase == "GAME_OVER"
    assert eng.project_for(p1)["phase"] == "GAME_OVER"