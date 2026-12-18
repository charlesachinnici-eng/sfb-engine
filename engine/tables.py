from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from engine.hex_grid import NextMover

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# Best (0) to worst (6) for (C1.313) Order of Precedence
TURN_MODE_RANK: dict[str, int] = {
    "AA": 0,
    "A": 1,
    "B": 2,
    "C": 3,
    "D": 4,
    "E": 5,
    "F": 6,
}

# Exact Turn Mode Chart from (C3.31): category -> list of (turn_mode, min_spd, max_spd)
TURN_MODE_CHART: dict[str, tuple[tuple[int, int, int], ...]] = {
    "AA": ((1, 2, 8), (2, 9, 16), (3, 17, 24), (4, 25, 32)),
    "A":  ((1, 2, 6), (2, 7, 12), (3, 13, 19), (4, 20, 26), (5, 27, 32)),
    "B":  ((1, 2, 5), (2, 6, 10), (3, 11, 15), (4, 16, 21), (5, 22, 28), (6, 29, 32)),
    "C":  ((1, 2, 4), (2, 5, 9),  (3, 10, 14), (4, 15, 20), (5, 21, 27), (6, 28, 32)),
    "D":  ((1, 2, 4), (2, 5, 8),  (3, 9, 12),  (4, 13, 17), (5, 18, 24), (6, 25, 32)),
    "E":  ((1, 2, 3), (2, 4, 6),  (3, 7, 10),  (4, 11, 14), (5, 15, 20), (6, 21, 29), (7, 30, 32)),
    "F":  ((1, 2, 3), (2, 4, 5),  (3, 6, 9),   (4, 10, 13), (5, 14, 17), (6, 18, 23), (7, 24, 29), (8, 30, 32)),
}


def get_turn_mode(category: str, speed: int, impulse: int = 1) -> int:
    """Return required straight-line hexes before a 60-degree turn (C3.31, C3.33)."""
    if speed <= 0:
        return 999
    if speed == 1:
        return 0 if impulse == 32 else 999
    for mode, lo, hi in TURN_MODE_CHART[category]:
        if lo <= speed <= hi:
            return mode
    raise ValueError(f"Invalid speed {speed} for turn mode category {category!r}")


def will_move_on_impulse(speed: int, impulse: int) -> bool:
    """Exact 32-impulse proportional movement schedule (C1.4)."""
    if not 1 <= impulse <= 32:
        raise ValueError(f"Impulse must be 1..32, got {impulse}")
    if speed <= 0:
        return False
    if speed >= 32:
        return True
    return ((impulse * speed) // 32) > (((impulse - 1) * speed) // 32)


def next_mover_for_lookahead(
    current_impulse: int,
    target_speed: int,
    attacker_speed: int,
    target_turn_cat: str,
    attacker_turn_cat: str,
) -> NextMover:
    """Determine which ship moves next after current_impulse for (D3.41) spine ties."""
    if current_impulse >= 32:
        return NextMover.NEITHER

    for imp in range(current_impulse + 1, 33):
        t_moves = will_move_on_impulse(target_speed, imp)
        a_moves = will_move_on_impulse(attacker_speed, imp)
        if t_moves and not a_moves:
            return NextMover.TARGET
        if a_moves and not t_moves:
            return NextMover.ATTACKER
        if t_moves and a_moves:
            if target_speed < attacker_speed:
                return NextMover.TARGET
            if attacker_speed < target_speed:
                return NextMover.ATTACKER
            t_rank = TURN_MODE_RANK[target_turn_cat]
            a_rank = TURN_MODE_RANK[attacker_turn_cat]
            if t_rank > a_rank:
                return NextMover.TARGET
            if a_rank > t_rank:
                return NextMover.ATTACKER
            return NextMover.BOTH

    return NextMover.NEITHER


def load_phaser_table(path: Path | None = None) -> dict[str, list[dict[str, Any]]]:
    target = path or (DATA_DIR / "weapons" / "phasers.json")
    raw = json.loads(target.read_text(encoding="utf-8"))
    return {k: v for k, v in raw.items() if not k.startswith("_")}


def load_heavy_weapons_table(path: Path | None = None) -> dict[str, dict[str, Any]]:
    target = path or (DATA_DIR / "weapons" / "heavy_weapons.json")
    raw = json.loads(target.read_text(encoding="utf-8"))
    return {k: v for k, v in raw.items() if not k.startswith("_")}


def load_dac_table(path: Path | None = None) -> dict[int, list[str]]:
    target = path or (DATA_DIR / "dac.json")
    raw = json.loads(target.read_text(encoding="utf-8"))
    return {int(k): v for k, v in raw.items() if not k.startswith("_")}

def load_seeking_weapons_table(path: Path | None = None) -> dict[str, dict[str, Any]]:
    target = path or (DATA_DIR / "weapons" / "seeking_weapons.json")
    raw = json.loads(target.read_text(encoding="utf-8"))
    return {k: v for k, v in raw.items() if not k.startswith("_")}