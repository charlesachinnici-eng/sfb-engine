from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, Protocol


class DiceRoller:
    """Deterministic 6-sided RNG (A3.20: never use non-d6 dice)."""

    def __init__(self, seed: int | None = None) -> None:
        self._rng = random.Random(seed)

    def d6(self) -> int:
        return self._rng.randint(1, 6)

    def d2d6(self) -> tuple[int, int, int]:
        a, b = self.d6(), self.d6()
        return a, b, a + b


class DamageableShip(Protocol):
    unit_id: str
    name: str
    shields: dict[int, int]
    max_shields: dict[int, int]
    dropped_shields: set[int]
    shield_level: str
    general_reinforcement_pts: int
    specific_reinforcement: dict[int, int]
    armor_boxes: int
    destroyed: bool

    def destroy_dac_box(self, category: str) -> str | None: ...


@dataclass
class DamageReport:
    target_id: str
    shield_num: int
    incoming_damage: int
    absorbed_by_general: int = 0
    absorbed_by_specific: int = 0
    shield_damage: int = 0
    armor_damage: int = 0
    internal_hits: list[dict[str, Any]] = field(default_factory=list)
    target_destroyed: bool = False


@dataclass(frozen=True, slots=True)
class HeavyShotResult:
    hit: bool
    damage: int
    to_hit_needed: int  # 0 means out of range


def lookup_phaser_damage(
    weapon_type: str,
    effective_range: int,
    die_roll: int,
    phaser_table: dict[str, list[dict[str, Any]]],
) -> int:
    """Look up phaser damage for (weapon_type, range, 1d6)."""
    brackets = phaser_table.get(weapon_type, [])
    for bracket in brackets:
        if effective_range <= bracket["max_range"]:
            return int(bracket["damage_by_roll"][die_roll - 1])
    return 0


def lookup_heavy_weapon_hit(
    weapon_type: str,
    effective_range: int,
    die_roll: int,
    is_overloaded: bool,
    energy_loaded: int,
    heavy_table: dict[str, dict[str, Any]],
) -> HeavyShotResult:
    """Resolve Photon Torpedo (E4.0) or Disruptor (E3.0) to-hit and damage."""
    spec = heavy_table.get(weapon_type)
    if not spec:
        return HeavyShotResult(hit=False, damage=0, to_hit_needed=0)

    if weapon_type == "PHOTON":
        table_key = "overload_to_hit" if is_overloaded else "standard_to_hit"
        for bracket in spec[table_key]:
            if effective_range <= bracket["max_range"]:
                needed = int(bracket["max_roll"])
                hit = die_roll <= needed
                dmg = (energy_loaded * int(spec["damage_per_energy"])) if hit else 0
                return HeavyShotResult(hit=hit, damage=dmg, to_hit_needed=needed)
        return HeavyShotResult(hit=False, damage=0, to_hit_needed=0)

    if weapon_type == "DISRUPTOR":
        table_key = "overload_table" if is_overloaded else "standard_table"
        for bracket in spec[table_key]:
            if effective_range <= bracket["max_range"]:
                needed = int(bracket["max_roll"])
                hit = die_roll <= needed
                dmg = int(bracket["damage"]) if hit else 0
                return HeavyShotResult(hit=hit, damage=dmg, to_hit_needed=needed)
        return HeavyShotResult(hit=False, damage=0, to_hit_needed=0)

    return HeavyShotResult(hit=False, damage=0, to_hit_needed=0)


def _active_shield_boxes(ship: DamageableShip, shield_num: int) -> int:
    """Active shield capacity accounting for OFF/MINIMUM/FULL and dropped status (D3.33)."""
    if ship.shield_level == "OFF" or shield_num in ship.dropped_shields:
        return 0
    remaining = ship.shields.get(shield_num, 0)
    if ship.shield_level == "FULL":
        return remaining
    damage_taken = ship.max_shields.get(shield_num, remaining) - remaining
    return max(0, min(remaining, 5 - damage_taken))


def apply_damage_volley(
    target: DamageableShip,
    shield_num: int,
    damage_points: int,
    rng: DiceRoller,
    dac_table: dict[int, list[str]],
) -> DamageReport:
    """Resolve one damage volley against a single shield facing (D3.3411, D4.22)."""
    report = DamageReport(
        target_id=target.unit_id,
        shield_num=shield_num,
        incoming_damage=damage_points,
    )
    rem = damage_points
    if rem <= 0 or target.destroyed:
        return report

    # 1. General Reinforcement must be consumed first (D3.3411)
    if target.general_reinforcement_pts > 0:
        absorbed = min(rem, target.general_reinforcement_pts)
        target.general_reinforcement_pts -= absorbed
        report.absorbed_by_general = absorbed
        rem -= absorbed

    # 2. Specific Shield Reinforcement (only if shield is active/not dropped)
    active_boxes = _active_shield_boxes(target, shield_num)
    if rem > 0 and active_boxes > 0:
        spec = target.specific_reinforcement.get(shield_num, 0)
        if spec > 0:
            absorbed = min(rem, spec)
            target.specific_reinforcement[shield_num] = spec - absorbed
            report.absorbed_by_specific = absorbed
            rem -= absorbed

    # 3. Shield Boxes (D3.21, D3.33)
    if rem > 0 and active_boxes > 0:
        sh_dmg = min(rem, active_boxes)
        target.shields[shield_num] -= sh_dmg
        report.shield_damage = sh_dmg
        rem -= sh_dmg

    # 4. Armor (D4.12)
    if rem > 0 and target.armor_boxes > 0:
        arm_dmg = min(rem, target.armor_boxes)
        target.armor_boxes -= arm_dmg
        report.armor_damage = arm_dmg
        rem -= arm_dmg

    # 5. Internal Hits via DAC (D4.13, D4.21)
    while rem > 0 and not target.destroyed:
        d1, d2, total = rng.d2d6()
        priorities = dac_table.get(total, ["excess_damage"])
        hit_label: str | None = None
        for category in priorities:
            hit_label = target.destroy_dac_box(category)
            if hit_label is not None:
                break
        if hit_label is None:
            target.destroyed = True
            report.target_destroyed = True
            report.internal_hits.append({"roll": total, "dice": [d1, d2], "system": "DESTROYED"})
            break
        report.internal_hits.append({"roll": total, "dice": [d1, d2], "system": hit_label})
        rem -= 1

    return report