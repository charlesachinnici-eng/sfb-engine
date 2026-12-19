from engine.game_loop import GameEngine
from engine.hex_grid import Facing, Hex


def test_map_edge_disengagement_triggers_game_over() -> None:
    eng = GameEngine()

    # Grab the first ship from one faction and remove any other ships of that faction
    # so this ship is guaranteed to be its faction's last unit on the board.
    units = list(eng.units.values())
    retreating = units[0]
    for u in units[1:]:
        if u.owner == retreating.owner:
            u.destroyed = True

    # Position the ship on the top edge (col=1, row=1) facing North (off-map on STRAIGHT)
    retreating.pos = Hex.from_offset(1, 1)
    retreating.facing = Facing.A
    retreating.speed = 8
    retreating.practical_speed = 8
    retreating.turn_mode_elapsed = 99
    retreating.sideslip_elapsed = 99

    # Set up a single-ship movement batch in 6A_MOVEMENT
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

    # Verify the web projection exposes disengaged=True
    snap = eng.project_for(retreating.owner)
    proj_unit = next(u for u in snap["units"] if u["unit_id"] == retreating.unit_id)
    assert proj_unit["disengaged"] is True