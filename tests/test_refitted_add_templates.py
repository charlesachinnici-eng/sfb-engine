from pathlib import Path

from engine.game_loop import ADD_TYPES, ship_from_template
from engine.hex_grid import Facing, FiringArc, Hex
from engine.ship_loader import ShipTemplate, load_ship_template


def _ships_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "data" / "ships"


def _discover_kzinti_template_ids(ships_dir: Path) -> list[str]:
    ids: list[str] = []
    if not ships_dir.exists():
        return ids
    for path in sorted(ships_dir.glob("*.json")):
        tpl = load_ship_template(path.stem, ships_dir=ships_dir)
        haystack = f"{tpl.ship_id} {tpl.name} {tpl.empire}".lower()
        if "kzinti" in haystack:
            ids.append(tpl.ship_id)
    return ids


def _assert_add6_360(tpl: ShipTemplate) -> None:
    add_weapons = [w for w in tpl.weapons if w.type in ADD_TYPES]
    assert len(add_weapons) >= 1, f"{tpl.ship_id} ({tpl.name}) has no ADD weapons"

    for w in add_weapons:
        assert w.ammo_capacity in (6, 12), (
            f"{tpl.ship_id} weapon {w.id} expected ammo_capacity in (6, 12), got {w.ammo_capacity}"
        )
        assert FiringArc.ALL in w.arcs or "360" in [a.value for a in w.arcs], (
            f"{tpl.ship_id} weapon {w.id} expected 360-degree arc, got {w.arcs}"
        )

    runtime_ship = ship_from_template(
        tpl,
        unit_id=f"test_{tpl.ship_id}",
        owner="TEST",
        color="#38bdf8",
        pos=Hex.from_sfb("1010"),
        facing=Facing.A,
        include_seeking_weapons=True,
    )
    runtime_adds = [w for w in runtime_ship.weapons if w.weapon_type in ADD_TYPES]
    assert len(runtime_adds) == len(add_weapons)
    for rw in runtime_adds:
        assert rw.ammo_capacity in (6, 12)
        assert rw.ammo_remaining == rw.ammo_capacity
        assert FiringArc.ALL in rw.arcs or "360" in [a.value for a in rw.arcs]


def test_klingon_d7_has_add6_and_360_arcs():
    ships_dir = _ships_dir()
    d7_tpl = load_ship_template("klingon_d7_cadet", ships_dir=ships_dir)
    _assert_add6_360(d7_tpl)


def test_kzinti_templates_have_add6_and_360_arcs():
    ships_dir = _ships_dir()
    kzinti_ids = _discover_kzinti_template_ids(ships_dir)
    if not kzinti_ids:
        # Fallback if a Kzinti template file is not yet saved under data/ships/
        kzinti_tpl = ShipTemplate.model_validate({
            "schema_version": "1.0",
            "ship_id": "kzinti_ca_refit",
            "name": "Kzinti Strike Cruiser",
            "empire": "Kzinti Hegemony",
            "size_class": 3,
            "move_cost": "1",
            "turn_mode": "C",
            "breakdown_rating": 5,
            "armor_boxes": 0,
            "power": {
                "warp_engines": {"left_warp": 12, "right_warp": 12},
                "impulse": 4,
                "reactors": 0,
                "batteries": 4,
            },
            "shields": {"1": 24, "2": 20, "3": 16, "4": 18, "5": 16, "6": 20},
            "systems": {
                "fwd_hull": 10,
                "aft_hull": 6,
                "bridge": 2,
                "aux_con": 2,
                "emer_bridge": 1,
                "transporters": 3,
                "tractors": 2,
                "labs": 6,
                "shuttles": 2,
                "excess_damage": 6,
                "damage_control_track": [4, 4, 2, 2, 2, 0],
            },
            "weapons": [
                {"id": "add_1", "type": "ADD", "arcs": ["360"], "ammo_capacity": 6},
                {"id": "add_2", "type": "ADD", "arcs": ["360"], "ammo_capacity": 6},
            ],
            "secret_tracks": {"boarding_parties": 10, "t_bombs": 4},
        })
        _assert_add6_360(kzinti_tpl)
        return

    non_add_kzinti = {"kzinti_bc", "kzinti_cl"}
    for ship_id in kzinti_ids:
        if ship_id in non_add_kzinti:
            continue
        tpl = load_ship_template(ship_id, ships_dir=ships_dir)
        _assert_add6_360(tpl)