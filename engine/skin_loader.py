from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

SKINS_DIR = Path(__file__).resolve().parent.parent / "data" / "skins"

SKIN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

DEFAULT_SKIN_COLORS: dict[str, str] = {
    "bg": "#0b1120",
    "bg-deep": "#060a14",
    "panel": "#111827",
    "card": "#0f172a",
    "card-alt": "#111827",
    "control": "#1e293b",
    "border": "#1e293b",
    "border-strong": "#334155",
    "text": "#e2e8f0",
    "text-strong": "#f8fafc",
    "muted": "#94a3b8",
    "dim": "#64748b",
    "accent": "#38bdf8",
    "ok": "#34d399",
    "warn": "#fbbf24",
    "danger": "#f87171",
    "purple": "#c084fc",
    "hex-fill": "#0f172a",
    "hex-stroke": "#1e293b",
    "hex-label": "#475569",
    "highlight": "#facc15",
    "planet": "#1d4ed8",
    "planet-edge": "#93c5fd",
    "asteroid": "#78716c",
    "asteroid-edge": "#d6d3d1",
    "plasma": "#f97316",
}

ALLOWED_COLOR_KEYS = set(DEFAULT_SKIN_COLORS.keys())


class SkinTemplate(BaseModel):
    skin_id: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=80)
    species: str = Field(default="Generic", max_length=64)
    description: str = Field(default="", max_length=240)
    empires: list[str] = Field(default_factory=list)
    colors: dict[str, str] = Field(default_factory=lambda: dict(DEFAULT_SKIN_COLORS))
    font: Literal["mono", "sans", "condensed", "serif", "display"] = "mono"
    radius: int = Field(default=6, ge=0, le=20)
    border_width: int = Field(default=1, ge=1, le=3)
    glow: int = Field(default=0, ge=0, le=24)
    header_style: Literal["plain", "underline", "bar", "filled"] = "plain"
    header_case: Literal["upper", "normal"] = "upper"
    pattern: Literal["none", "grid", "hex", "scanlines", "dots"] = "none"

    @field_validator("skin_id")
    @classmethod
    def _validate_skin_id(cls, value: str) -> str:
        val = value.strip().lower()
        if not SKIN_ID_RE.match(val):
            raise ValueError(
                "skin_id must contain only lowercase letters, digits, hyphens, or underscores (1-64 chars)."
            )
        return val

    @field_validator("empires")
    @classmethod
    def _normalize_empires(cls, value: list[str]) -> list[str]:
        out: list[str] = []
        for item in value:
            cleaned = str(item).strip().upper()
            if cleaned and cleaned not in out:
                out.append(cleaned)
        return out

    @field_validator("colors")
    @classmethod
    def _validate_colors(cls, value: dict[str, str]) -> dict[str, str]:
        unknown = sorted(set(value.keys()) - ALLOWED_COLOR_KEYS)
        if unknown:
            raise ValueError(f"Unknown color token(s): {', '.join(unknown)}")
        merged = dict(DEFAULT_SKIN_COLORS)
        for key, hex_val in value.items():
            s = str(hex_val).strip()
            if not HEX_COLOR_RE.match(s):
                raise ValueError(f"Color token {key!r} must be a 6-digit hex color like #38bdf8, got {hex_val!r}.")
            merged[key] = s.lower()
        return merged


def _load_skin_file(path: Path) -> SkinTemplate:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return SkinTemplate.model_validate(raw)


def load_skin_catalog(skins_dir: Path | None = None) -> dict[str, tuple[SkinTemplate, str]]:
    """Load built-in skins from data/skins/ and custom skins from data/skins/custom/.

    Custom skins with the same skin_id override built-in skins so designers can
    iterate on standard species skins without modifying built-in files directly.
    Returns a mapping of skin_id -> (SkinTemplate, source) where source is 'builtin' or 'custom'.
    """
    folder = skins_dir or SKINS_DIR
    catalog: dict[str, tuple[SkinTemplate, str]] = {}
    if not folder.exists():
        return catalog

    for json_path in sorted(folder.glob("*.json")):
        tpl = _load_skin_file(json_path)
        catalog[tpl.skin_id] = (tpl, "builtin")

    custom_dir = folder / "custom"
    if custom_dir.exists():
        for json_path in sorted(custom_dir.glob("*.json")):
            tpl = _load_skin_file(json_path)
            catalog[tpl.skin_id] = (tpl, "custom")

    return catalog


def load_skin_template(skin_id: str, skins_dir: Path | None = None) -> tuple[SkinTemplate, str]:
    catalog = load_skin_catalog(skins_dir=skins_dir)
    key = skin_id.strip().lower()
    if key in catalog:
        return catalog[key]
    raise FileNotFoundError(f"Skin {skin_id!r} not found.")


def skin_to_dict(tpl: SkinTemplate, source: str) -> dict[str, Any]:
    data = tpl.model_dump(mode="json")
    data["source"] = source
    return data


def save_custom_skin(template: SkinTemplate, *, skins_dir: Path | None = None) -> Path:
    """Validate and save a designer-created skin to data/skins/custom/{skin_id}.json."""
    root = skins_dir or SKINS_DIR
    custom_dir = root / "custom"
    custom_dir.mkdir(parents=True, exist_ok=True)
    target = custom_dir / f"{template.skin_id}.json"
    target.write_text(
        json.dumps(template.model_dump(mode="json"), indent=2) + "\n",
        encoding="utf-8",
    )
    return target


def delete_custom_skin(skin_id: str, *, skins_dir: Path | None = None) -> bool:
    """Delete a custom skin file from data/skins/custom/. Returns True if deleted."""
    val = skin_id.strip().lower()
    if not SKIN_ID_RE.match(val):
        raise ValueError(f"Invalid skin_id: {skin_id!r}")
    root = skins_dir or SKINS_DIR
    target = root / "custom" / f"{val}.json"
    if not target.exists():
        return False
    target.unlink()
    return True
