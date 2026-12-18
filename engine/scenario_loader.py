from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from engine.hex_grid import Facing, Hex

DEFAULT_SCENARIOS_DIR = Path(__file__).resolve().parent.parent / "data" / "scenarios"


class ScenarioRules(BaseModel):
    enable_seeking_weapons: bool = False
    turn_limit: int | None = Field(default=None, ge=1, le=200)


class ScenarioUnitPlacement(BaseModel):
    unit_id: str = Field(..., min_length=1, max_length=64)
    ship_id: str = Field(..., min_length=1, max_length=64)
    owner: str = Field(..., min_length=1, max_length=32)
    name: str | None = Field(default=None, max_length=80)
    color: str = Field(default="#38bdf8", min_length=4, max_length=16)
    hex: str = Field(..., min_length=3, max_length=8)
    facing: str = Field(default="A")
    initial_speed: int = Field(default=0, ge=0, le=31)
    initial_direction: Literal["FORWARD", "REVERSE"] = "FORWARD"

    @field_validator("facing")
    @classmethod
    def _validate_facing(cls, v: str) -> str:
        up = v.strip().upper()
        if up not in Facing.__members__:
            raise ValueError(f"Invalid facing {v!r}; expected one of {list(Facing.__members__.keys())}.")
        return up

    @field_validator("hex")
    @classmethod
    def _validate_hex(cls, v: str) -> str:
        Hex.from_sfb(v.strip())
        return v.strip().zfill(4)

    def to_hex(self) -> Hex:
        return Hex.from_sfb(self.hex)

    def to_facing(self) -> Facing:
        return Facing[self.facing]


class ScenarioTemplate(BaseModel):
    schema_version: Literal["1.0"] = "1.0"
    scenario_id: str = Field(..., min_length=1, max_length=64)
    title: str = Field(..., min_length=1, max_length=120)
    description: str = Field(default="", max_length=600)
    map_cols: int = Field(default=28, ge=6, le=80)
    map_rows: int = Field(default=18, ge=6, le=80)
    rules: ScenarioRules = Field(default_factory=ScenarioRules)
    terrain: dict[str, Literal["PLANET", "ASTEROID"]] = Field(default_factory=dict)
    units: list[ScenarioUnitPlacement] = Field(..., min_length=1, max_length=32)

    @field_validator("terrain")
    @classmethod
    def _validate_terrain(
        cls, v: dict[str, Literal["PLANET", "ASTEROID"]]
    ) -> dict[str, Literal["PLANET", "ASTEROID"]]:
        out: dict[str, Literal["PLANET", "ASTEROID"]] = {}
        for raw_hex, ttype in v.items():
            key = Hex.from_sfb(str(raw_hex).strip()).to_sfb()
            out[key] = ttype
        return out

    @field_validator("units")
    @classmethod
    def _validate_units(cls, units: list[ScenarioUnitPlacement]) -> list[ScenarioUnitPlacement]:
        seen_ids: set[str] = set()
        owners: set[str] = set()
        for u in units:
            if u.unit_id in seen_ids:
                raise ValueError(f"Duplicate unit_id {u.unit_id!r} in scenario.")
            seen_ids.add(u.unit_id)
            owners.add(u.owner)
        if len(owners) < 2:
            raise ValueError("Scenario must include at least two distinct factions/owners.")
        return units

    @model_validator(mode="after")
    def _validate_bounds(self) -> "ScenarioTemplate":
        for u in self.units:
            col, row = u.to_hex().to_offset()
            if not (1 <= col <= self.map_cols and 1 <= row <= self.map_rows):
                raise ValueError(
                    f"Unit {u.unit_id!r} hex {u.hex} ({col},{row}) is outside map bounds "
                    f"{self.map_cols}x{self.map_rows}."
                )
        for raw_hex in self.terrain:
            col, row = Hex.from_sfb(raw_hex).to_offset()
            if not (1 <= col <= self.map_cols and 1 <= row <= self.map_rows):
                raise ValueError(
                    f"Terrain hex {raw_hex} ({col},{row}) is outside map bounds "
                    f"{self.map_cols}x{self.map_rows}."
                )
        return self

    def normalized_terrain(self) -> dict[str, Literal["PLANET", "ASTEROID"]]:
        return {
            Hex.from_sfb(str(raw_hex).strip()).to_sfb(): ttype
            for raw_hex, ttype in self.terrain.items()
        }

    def summary_dict(self) -> dict[str, Any]:
        return {
            "scenario_id": self.scenario_id,
            "title": self.title,
            "description": self.description,
            "map_cols": self.map_cols,
            "map_rows": self.map_rows,
            "enable_seeking_weapons": self.rules.enable_seeking_weapons,
            "turn_limit": self.rules.turn_limit,
            "terrain_count": len(self.terrain),
            "unit_count": len(self.units),
        }


def list_scenario_templates(scenarios_dir: Path | None = None) -> list[dict[str, Any]]:
    catalog = load_scenario_catalog(scenarios_dir=scenarios_dir)
    return [tpl.summary_dict() for tpl in catalog.values()]


def load_scenario_catalog(scenarios_dir: Path | None = None) -> dict[str, ScenarioTemplate]:
    directory = scenarios_dir or DEFAULT_SCENARIOS_DIR
    if not directory.exists():
        return {}
    out: dict[str, ScenarioTemplate] = {}
    for path in sorted(directory.glob("*.json")):
        try:
            tpl = ScenarioTemplate.model_validate_json(path.read_text(encoding="utf-8"))
            out[tpl.scenario_id] = tpl
        except Exception:
            continue
    return out


def load_scenario_template(scenario_id: str, scenarios_dir: Path | None = None) -> ScenarioTemplate:
    directory = scenarios_dir or DEFAULT_SCENARIOS_DIR
    path = directory / f"{scenario_id}.json"
    if not path.exists():
        raise FileNotFoundError(f"Scenario template {scenario_id!r} not found at {path}.")
    return ScenarioTemplate.model_validate_json(path.read_text(encoding="utf-8"))


def save_scenario_template(template: ScenarioTemplate, scenarios_dir: Path | None = None) -> Path:
    directory = scenarios_dir or DEFAULT_SCENARIOS_DIR
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{template.scenario_id}.json"
    path.write_text(json.dumps(template.model_dump(mode="json"), indent=2) + "\n", encoding="utf-8")
    return path


def save_custom_scenario(
    template: ScenarioTemplate,
    scenarios_dir: Path | None = None,
) -> Path:
    return save_scenario_template(template, scenarios_dir=scenarios_dir)