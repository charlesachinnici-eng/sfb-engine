import json
from fractions import Fraction
from pathlib import Path
import pytest

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
SHIPS_DIR = DATA_DIR / "ships"

SHIP_FILES = sorted(SHIPS_DIR.glob("*.json"))

REQUIRED_TOP_KEYS = {
    "schema_version",
    "ship_id",
    "empire",
    "class_abbr",
    "name",
    "size_class",
    "move_cost",
    "turn_mode_category",
    "breakdown_rating",
    "nimble",
    "armor_boxes",
    "shields",
    "power",
    "weapons",
    "systems",
    "secret_tracks",
}

REQUIRED_POWER_KEYS = {
    "warp_engines",
    "impulse",
    "reactors",
    "batteries",
    "battery_capacity",
}

REQUIRED_SYSTEM_INT_KEYS = {
    "fwd_hull",
    "aft_hull",
    "bridge",
    "aux_con",
    "emer_bridge",
    "transporters",
    "tractors",
    "labs",
    "shuttles",
    "probes",
    "excess_damage",
}

REQUIRED_SYSTEM_TRACK_KEYS = {
    "sensor_track",
    "scanner_track",
    "damage_control_track",
}

REQUIRED_SECRET_KEYS = {
    "crew_units",
    "boarding_parties",
    "probes_ammo",
    "t_bombs",
}

VALID_TURN_MODES = {"A", "B", "C", "D", "E", "F"}
VALID_ARCS = {"FA", "FX", "FH", "LS", "RS", "RA", "RX", "RH", "360", "LF", "RF", "L", "R", "LR", "RR"}
VALID_WEAPON_TYPES = {
    "PH1",
    "PH2",
    "PH3",
    "PH4",
    "PHOTON",
    "DISRUPTOR",
    "PLASMA_F",
    "PLASMA_G",
    "PLASMA_S",
    "PLASMA_R",
    "DRONE_RACK",
    "ADD",
}


def _parse_fraction(val) -> Fraction | None:
    try:
        return Fraction(str(val))
    except (ValueError, ZeroDivisionError, TypeError):
        return None


@pytest.mark.parametrize("ship_path", SHIP_FILES, ids=lambda p: p.name)
def test_ship_json_schema(ship_path: Path):
    errors: list[str] = []

    # 1. Valid JSON syntax
    try:
        data = json.loads(ship_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        pytest.fail(f"Invalid JSON syntax at line {exc.lineno}, col {exc.colno}: {exc.msg}")

    if not isinstance(data, dict):
        pytest.fail("Root JSON element must be an object.")

    # 2. Required top-level keys
    missing_top = REQUIRED_TOP_KEYS - data.keys()
    if missing_top:
        errors.append(f"Missing top-level keys: {sorted(missing_top)}")

    # 3. Core scalar fields
    if "move_cost" in data:
        mc = _parse_fraction(data["move_cost"])
        if mc is None or mc < 0:
            errors.append(f"Invalid move_cost: {data['move_cost']!r}")

    if "turn_mode_category" in data and data["turn_mode_category"] not in VALID_TURN_MODES:
        errors.append(f"Invalid turn_mode_category: {data['turn_mode_category']!r}")

    for int_key in ("size_class", "breakdown_rating", "armor_boxes"):
        if int_key in data and (not isinstance(data[int_key], int) or isinstance(data[int_key], bool)):
            errors.append(f"{int_key} must be an int, got {type(data[int_key]).__name__}")

    if "nimble" in data and not isinstance(data["nimble"], bool):
        errors.append(f"nimble must be bool, got {type(data['nimble']).__name__}")

    # 4. Shields ("1".."6")
    shields = data.get("shields")
    expected_shields = {"1", "2", "3", "4", "5", "6"}
    if not isinstance(shields, dict):
        errors.append("shields must be an object")
    else:
        if set(shields.keys()) != expected_shields:
            errors.append(f"shields keys must be 1..6, got {sorted(shields.keys())}")
        for k, v in shields.items():
            if not isinstance(v, int) or isinstance(v, bool) or v < 0:
                errors.append(f"shield #{k} must be a non-negative int, got {v!r}")

    # 5. Power
    power = data.get("power")
    if not isinstance(power, dict):
        errors.append("power must be an object")
    else:
        missing_pwr = REQUIRED_POWER_KEYS - power.keys()
        if missing_pwr:
            errors.append(f"Missing power keys: {sorted(missing_pwr)}")
        warp = power.get("warp_engines")
        if not isinstance(warp, dict):
            errors.append("power.warp_engines must be an object")
        else:
            for eng, boxes in warp.items():
                if not isinstance(boxes, int) or boxes < 0:
                    errors.append(f"power.warp_engines.{eng} must be int >= 0, got {boxes!r}")
        for pk in ("impulse", "reactors", "batteries"):
            if pk in power and (not isinstance(power[pk], int) or power[pk] < 0):
                errors.append(f"power.{pk} must be int >= 0, got {power[pk]!r}")
        if "battery_capacity" in power and _parse_fraction(power["battery_capacity"]) is None:
            errors.append(f"Invalid power.battery_capacity: {power['battery_capacity']!r}")

    # 6. Weapons
    weapons = data.get("weapons")
    if not isinstance(weapons, list):
        errors.append("weapons must be a list")
    else:
        seen_ids: set[str] = set()
        for idx, w in enumerate(weapons):
            if not isinstance(w, dict):
                errors.append(f"weapons[{idx}] must be an object")
                continue
            wid = w.get("id")
            wtype = w.get("type")
            arcs = w.get("arcs")
            if not wid or not isinstance(wid, str):
                errors.append(f"weapons[{idx}] missing valid string 'id'")
            elif wid in seen_ids:
                errors.append(f"Duplicate weapon id: {wid!r}")
            else:
                seen_ids.add(wid)

            if not wtype or not isinstance(wtype, str):
                errors.append(f"weapons[{idx}] ({wid}) missing valid string 'type'")
            elif wtype not in VALID_WEAPON_TYPES:
                errors.append(f"weapons[{idx}] ({wid}) unknown type {wtype!r}")

            if not isinstance(arcs, list) or not arcs:
                errors.append(f"weapons[{idx}] ({wid}) 'arcs' must be a non-empty list")
            else:
                bad_arcs = [a for a in arcs if a not in VALID_ARCS]
                if bad_arcs:
                    errors.append(f"weapons[{idx}] ({wid}) invalid arcs: {bad_arcs}")

            if "standard_cost_per_turn" in w and _parse_fraction(w["standard_cost_per_turn"]) is None:
                errors.append(f"weapons[{idx}] ({wid}) invalid standard_cost_per_turn: {w['standard_cost_per_turn']!r}")

    # 7. Systems
    systems = data.get("systems")
    if not isinstance(systems, dict):
        errors.append("systems must be an object")
    else:
        missing_sys = (REQUIRED_SYSTEM_INT_KEYS | REQUIRED_SYSTEM_TRACK_KEYS) - systems.keys()
        if missing_sys:
            errors.append(f"Missing systems keys: {sorted(missing_sys)}")
        for sk in REQUIRED_SYSTEM_INT_KEYS:
            if sk in systems and (not isinstance(systems[sk], int) or systems[sk] < 0):
                errors.append(f"systems.{sk} must be int >= 0, got {systems[sk]!r}")
        for tk in REQUIRED_SYSTEM_TRACK_KEYS:
            track = systems.get(tk)
            if not isinstance(track, list) or not track or not all(isinstance(x, int) for x in track):
                errors.append(f"systems.{tk} must be a non-empty list of ints, got {track!r}")

    # 8. Secret tracks
    secret = data.get("secret_tracks")
    if not isinstance(secret, dict):
        errors.append("secret_tracks must be an object")
    else:
        missing_sec = REQUIRED_SECRET_KEYS - secret.keys()
        if missing_sec:
            errors.append(f"Missing secret_tracks keys: {sorted(missing_sec)}")
        for k, v in secret.items():
            if not isinstance(v, int) or v < 0:
                errors.append(f"secret_tracks.{k} must be int >= 0, got {v!r}")

    assert not errors, f"{ship_path.name} failed validation:\n  - " + "\n  - ".join(errors)


def test_unique_ship_ids():
    seen: dict[str, str] = {}
    duplicates: list[str] = []
    for path in SHIP_FILES:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        sid = data.get("ship_id")
        if sid in seen:
            duplicates.append(f"{sid!r} in both {seen[sid]} and {path.name}")
        elif sid:
            seen[sid] = path.name
    assert not duplicates, "Duplicate ship_id values:\n  - " + "\n  - ".join(duplicates)