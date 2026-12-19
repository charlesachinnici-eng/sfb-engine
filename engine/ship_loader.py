from __future__ import annotations

import json
from fractions import Fraction
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from engine.eaf import Energy
from engine.hex_grid import FiringArc

SHIPS_DIR = Path(__file__).resolve().parent.parent / "data" / "ships"

TurnModeCategory = Literal["AA", "A", "B", "C", "D", "E", "F"]
WeaponType = Literal[
    "PH1",
    "PH2",
    "PH3",
    "PH4",
    "PHOTON",
    "DISRUPTOR",
    "DRONE_RACK",
    "ADD",
    "PLASMA_R",
    "PLASMA_S",
    "PLASMA_G",
    "PLASMA_F",
]


class PowerSpec(BaseModel):
    warp_engines: dict[str, int] = Field(default_factory=dict)
    impulse: int = Field(default=0, ge=0)
    reactors: int = Field(default=0, ge=0)
    batteries: int = Field(default=0, ge=0)
    battery_capacity: Energy = Field(default=Fraction(1), gt=0)

    @field_validator("warp_engines")
    @classmethod
    def _non_negative_nacelles(cls, v: dict[str, int]) -> dict[str, int]:
        for name, count in v.items():
            if count < 0:
                raise ValueError(f"Warp engine {name!r} cannot have negative boxes ({count}).")
        return v

    @property
    def total_warp(self) -> int:
        return sum(self.warp_engines.values())


class WeaponSpec(BaseModel):
    id: str = Field(min_length=1)
    type: WeaponType
    arcs: list[FiringArc] = Field(min_length=1)
    arc_profile: str | None = None
    requires_warp_power: bool = False
    arming_turns: int = Field(default=1, ge=1)
    standard_cost_per_turn: Energy = Field(default=Fraction(1), ge=0)
    max_overload_total: Energy | None = None
    hold_cost: Energy | None = None
    ammo_capacity: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _apply_weapon_defaults(self) -> WeaponSpec:
        if self.type == "PHOTON":
            self.requires_warp_power = True
        if self.type == "DRONE_RACK" and self.ammo_capacity is None:
            self.ammo_capacity = 4
        return self


class ShipTemplate(BaseModel):
    """Validated JSON Ship Systems Display (SSD) definition."""

    schema_version: Literal["1.0"] = "1.0"
    ship_id: str = Field(pattern=r"^[a-z0-9_]+$")
    empire: str = Field(min_length=1)
    class_abbr: str = Field(min_length=1)
    name: str = Field(min_length=1)
    size_class: int = Field(ge=0)
    move_cost: Energy = Field(ge=0)
    turn_mode_category: TurnModeCategory
    breakdown_rating: int = Field(ge=1, le=6)
    nimble: bool = False
    armor_boxes: int = Field(default=0, ge=0)
    shields: dict[int, int]
    power: PowerSpec
    weapons: list[WeaponSpec] = Field(default_factory=list)
    systems: dict[str, int | list[int]] = Field(default_factory=dict)
    secret_tracks: dict[str, int] = Field(default_factory=dict)

    @field_validator("shields")
    @classmethod
    def _validate_six_shields(cls, v: dict[int, int]) -> dict[int, int]:
        expected = {1, 2, 3, 4, 5, 6}
        if set(v.keys()) != expected:
            raise ValueError(f"Shields must define exactly facings 1..6, got {sorted(v.keys())}.")
        for facing, boxes in v.items():
            if boxes < 0:
                raise ValueError(f"Shield #{facing} cannot be negative ({boxes}).")
        return {i: v[i] for i in range(1, 7)}

    @field_validator("weapons")
    @classmethod
    def _unique_weapon_ids(cls, v: list[WeaponSpec]) -> list[WeaponSpec]:
        seen: set[str] = set()
        for w in v:
            if w.id in seen:
                raise ValueError(f"Duplicate weapon id {w.id!r} in ship SSD.")
            seen.add(w.id)
        return v

    def system_box_counts(self) -> dict[str, int]:
        """Normalize SSD system fields (both integer counts and track arrays) for DAC damage."""
        track_aliases = {
            "sensor_track": "sensor",
            "scanner_track": "scanner",
            "damage_control_track": "damage_control",
        }
        counts: dict[str, int] = {}
        for key, value in self.systems.items():
            if key in track_aliases:
                target_key = track_aliases[key]
                counts[target_key] = len(value) if isinstance(value, list) else int(value)
            elif isinstance(value, list):
                counts[key] = len(value)
            else:
                counts[key] = int(value)
        return counts

    def summary_dict(self) -> dict[str, Any]:
        weapon_counts: dict[str, int] = {}
        for w in self.weapons:
            weapon_counts[w.type] = weapon_counts.get(w.type, 0) + 1
        return {
            "ship_id": self.ship_id,
            "empire": self.empire,
            "class_abbr": self.class_abbr,
            "name": self.name,
            "size_class": self.size_class,
            "move_cost": str(self.move_cost),
            "turn_mode_category": self.turn_mode_category,
            "breakdown_rating": self.breakdown_rating,
            "nimble": self.nimble,
            "total_warp": self.power.total_warp,
            "impulse": self.power.impulse,
            "reactors": self.power.reactors,
            "batteries": self.power.batteries,
            "shields": dict(self.shields),
            "weapons": weapon_counts,
        }


def load_ship_file(path: Path) -> ShipTemplate:
    """Load and validate a single ship SSD JSON file."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    return ShipTemplate.model_validate(raw)


def load_ship_catalog(ships_dir: Path | None = None) -> dict[str, ShipTemplate]:
    """Load all valid *.json ship templates from data/ships/ and data/ships/custom/."""
    folder = ships_dir or SHIPS_DIR
    catalog: dict[str, ShipTemplate] = {}
    if not folder.exists():
        return catalog

    search_dirs = [folder]
    custom_dir = folder / "custom"
    if custom_dir.exists():
        search_dirs.append(custom_dir)

    for directory in search_dirs:
        for json_path in sorted(directory.glob("*.json")):
            template = load_ship_file(json_path)
            if template.ship_id in catalog:
                raise ValueError(
                    f"Duplicate ship_id {template.ship_id!r} found in {json_path.name}."
                )
            catalog[template.ship_id] = template
    return catalog


def load_ship_template(ship_id: str, ships_dir: Path | None = None) -> ShipTemplate:
    """Look up a ship template by ship_id (or filename stem) inside data/ships/."""
    catalog = load_ship_catalog(ships_dir=ships_dir)
    if ship_id in catalog:
        return catalog[ship_id]

    folder = ships_dir or SHIPS_DIR
    direct_path = folder / f"{ship_id}.json"
    if direct_path.exists():
        return load_ship_file(direct_path)

    available = ", ".join(sorted(catalog.keys())) or "none"
    raise KeyError(f"Ship template {ship_id!r} not found in {folder}. Available: {available}")

def save_custom_ship(
    template: ShipTemplate,
    *,
    ships_dir: Path | None = None,
    overwrite: bool = False,
) -> Path:
    """Validate and save a player-built ShipTemplate to data/ships/custom/."""
    root = ships_dir or SHIPS_DIR
    existing = load_ship_catalog(ships_dir=root)
    custom_dir = root / "custom"
    target = custom_dir / f"{template.ship_id}.json"

    if template.ship_id in existing and not (overwrite and target.exists()):
        raise FileExistsError(f"Ship {template.ship_id!r} already exists.")

    custom_dir.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(template.model_dump(mode="json"), indent=2) + "\n",
        encoding="utf-8",
    )
    return target