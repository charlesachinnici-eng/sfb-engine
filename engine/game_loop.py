from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any, Literal

from engine.combat import (
    DamageReport,
    DiceRoller,
    apply_damage_volley,
    lookup_heavy_weapon_hit,
    lookup_phaser_damage,
)
from engine.eaf import (
    EAFSubmission,
    FireControlLevel,
    ShipTurnContext,
    validate_eaf,
)
from engine.hex_grid import (
    Facing,
    FiringArc,
    Hex,
    in_firing_arc,
    line_of_fire,
    resolve_shield_hit,
)
from engine.scenario_loader import ScenarioTemplate, load_scenario_template
from engine.ship_loader import ShipTemplate, load_ship_template
from engine.tables import (
    TURN_MODE_RANK,
    get_turn_mode,
    load_dac_table,
    load_heavy_weapons_table,
    load_phaser_table,
    load_seeking_weapons_table,
    next_mover_for_lookahead,
    will_move_on_impulse,
)

Owner = str
Role = str
Phase = Literal[
    "1_ENERGY_ALLOCATION",
    "6A_MOVEMENT",
    "6B_IMPULSE_ACTIVITY",
    "6D_DIRECT_FIRE",
    "GAME_OVER",
]
EventCategory = Literal[
    "SYSTEM",
    "EAF",
    "SPEED",
    "MOVE",
    "MANEUVER",
    "SHIELD",
    "REPAIR",
    "TRACTOR",
    "SHUTTLE",
    "TRANSPORTER",
    "LAB",
    "ACTIVITY_LOCK",
    "DRONE_LAUNCH",
    "DRONE_MOVE",
    "DRONE_IMPACT",
    "DRONE_INERT",
    "FIRE_LOCK",
    "FIRE_SHOT",
    "DAMAGE",
    "TURN",
    "GAME_OVER",
]

PHASER_TYPES = ("PH1", "PH2", "PH3", "PH4")
PLASMA_TYPES = ("PLASMA_F", "PLASMA_G", "PLASMA_S", "PLASMA_R")
HEAVY_TYPES = ("PHOTON", "DISRUPTOR") + PLASMA_TYPES
SEEKING_LAUNCHER_TYPES = ("DRONE_RACK",)
ADD_TYPES = ("ADD",)
SHUTTLE_TYPES = ("SHUTTLE_ADMIN", "SHUTTLE_SUICIDE", "WILD_WEASEL")
STATIC_COUNTER_TYPES = SHUTTLE_TYPES + ("TBOMB",)


def ew_die_roll_shift(net_ecm: int) -> int:
    """SFB Electronic Warfare die-roll shift (D6.32)."""
    if net_ecm <= 0:
        return 0
    if net_ecm <= 3:
        return 1
    if net_ecm <= 5:
        return 2
    if net_ecm <= 8:
        return 3
    return 4


def get_repair_cost(target_type: str) -> int:
    """Standard SFB Damage Control repair cost per box (G17.3)."""
    if target_type in ("fwd_hull", "aft_hull", "armor", "cargo", "PH3"):
        return 2
    if target_type in ("DRONE_RACK", "ADD"):
        return 3
    if target_type in ("PH1", "PH2"):
        return 4
    if target_type in ("left_warp", "center_warp", "right_warp", "impulse", "reactors", "batteries"):
        return 5
    if target_type in HEAVY_TYPES:
        return 6
    return 4


# ---------------------------------------------------------------------------
# Structured Combat Log & Fog-of-War Projection (B2.4, B3.5, D3.347, D4.14)
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class LogEvent:
    """Immutable structured combat log entry with public and owner-private views."""

    seq: int
    turn: int
    impulse: int
    phase: Phase
    category: EventCategory
    public_text: str
    public_data: dict[str, Any]
    owner: Owner | None = None
    private_text: str | None = None
    private_data: dict[str, Any] | None = None

    def project(self, role: Role, reveal_all: bool = False) -> dict[str, Any]:
        show_private = (
            self.private_text is not None
            and (reveal_all or (self.owner is not None and role == self.owner))
        )
        return {
            "seq": self.seq,
            "turn": self.turn,
            "impulse": self.impulse,
            "phase": self.phase,
            "category": self.category,
            "owner": self.owner,
            "redacted": bool(self.private_text is not None and not show_private),
            "text": self.private_text if show_private else self.public_text,
            "data": dict(
                self.private_data
                if (show_private and self.private_data is not None)
                else self.public_data
            ),
        }


class CombatLog:
    """Append-only structured event store with per-role projection."""

    def __init__(self) -> None:
        self._events: list[LogEvent] = []
        self._next_seq: int = 1

    @property
    def latest_seq(self) -> int:
        return self._next_seq - 1

    @property
    def raw_events(self) -> list[LogEvent]:
        return list(self._events)

    def append(
        self,
        *,
        turn: int,
        impulse: int,
        phase: Phase,
        category: EventCategory,
        public_text: str,
        public_data: dict[str, Any] | None = None,
        owner: Owner | None = None,
        private_text: str | None = None,
        private_data: dict[str, Any] | None = None,
    ) -> LogEvent:
        ev = LogEvent(
            seq=self._next_seq,
            turn=turn,
            impulse=impulse,
            phase=phase,
            category=category,
            public_text=public_text,
            public_data=dict(public_data or {}),
            owner=owner,
            private_text=private_text,
            private_data=dict(private_data) if private_data is not None else None,
        )
        self._events.append(ev)
        self._next_seq += 1
        return ev

    def project(
        self,
        role: Role,
        *,
        after_seq: int = 0,
        limit: int | None = None,
        reveal_all: bool = False,
    ) -> list[dict[str, Any]]:
        filtered = [e for e in self._events if e.seq > after_seq]
        if limit is not None:
            filtered = filtered[-limit:]
        return [e.project(role, reveal_all=reveal_all) for e in filtered]


# ---------------------------------------------------------------------------
# Ship, Weapon & Seeking Weapon / Shuttle / T-Bomb Runtime Models
# ---------------------------------------------------------------------------

@dataclass
class WeaponRuntime:
    weapon_id: str
    weapon_type: str  # "PH1", "PH2", "PH3", "PHOTON", "DISRUPTOR", "DRONE_RACK", "ADD", "PLASMA_*"
    arcs: tuple[FiringArc, ...]
    requires_warp_power: bool = False
    destroyed: bool = False
    fired_this_turn: bool = False
    next_fireable_tick: int = 1  # Enforces 8-impulse firing/launch cooldown (A4.3, A5.0)

    # Secret heavy-weapon arming & rack ammo state (hidden per B3.1 / D4.14)
    arming_stage: int = 0
    energy_loaded: int = 0
    armed: bool = False
    is_overloaded: bool = False
    ammo_remaining: int = 0
    ammo_capacity: int = 0

    def clear_charge(self) -> None:
        self.arming_stage = 0
        self.energy_loaded = 0
        self.armed = False
        self.is_overloaded = False

    def legal_eaf_options(
        self,
        heavy_table: dict[str, dict[str, Any]],
        seeking_table: dict[str, dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """Return valid Phase 1 energy allocations for a heavy weapon."""
        if self.destroyed or self.weapon_type not in HEAVY_TYPES:
            return []

        if self.weapon_type == "PHOTON":
            spec = heavy_table["PHOTON"]
            if self.armed:
                hold = int(spec["hold_cost_overload"] if self.is_overloaded else spec["hold_cost_standard"])
                dmg = self.energy_loaded * int(spec["damage_per_energy"])
                mode = "OVLD" if self.is_overloaded else "STD"
                return [
                    {"energy": 0, "label": f"Dump {mode} (0)"},
                    {"energy": hold, "label": f"Hold {mode} {dmg}dmg ({hold}W)"},
                ]
            if self.arming_stage == 1:
                opts = [
                    {"energy": 0, "label": "Dump T1 Charge (0)"},
                    {"energy": int(spec["turn2_standard_cost"]), "label": f"Arm Std 8dmg ({spec['turn2_standard_cost']}W)"},
                ]
                for add_e in range(
                    int(spec["turn2_overload_min_cost"]),
                    int(spec["turn2_overload_max_cost"]) + 1,
                ):
                    total_e = self.energy_loaded + add_e
                    dmg = total_e * int(spec["damage_per_energy"])
                    opts.append({"energy": add_e, "label": f"Overload {dmg}dmg ({add_e}W)"})
                return opts
            t1 = int(spec["turn1_cost"])
            return [
                {"energy": 0, "label": "Off (0)"},
                {"energy": t1, "label": f"Arm Turn 1 ({t1}W)"},
            ]

        if self.weapon_type == "DISRUPTOR":
            spec = heavy_table["DISRUPTOR"]
            std = int(spec["standard_cost"])
            ovl = int(spec["overload_cost"])
            return [
                {"energy": 0, "label": "Off (0)"},
                {"energy": std, "label": f"Arm Std ({std})"},
                {"energy": ovl, "label": f"Overload R<=8 ({ovl})"},
            ]

        if self.weapon_type in PLASMA_TYPES and seeking_table and self.weapon_type in seeking_table:
            spec = seeking_table[self.weapon_type]
            schedule: list[int] = [int(x) for x in spec["arming_schedule"]]
            hold = int(spec["hold_cost"])
            if self.armed:
                return [
                    {"energy": 0, "label": "Dump Plasma (0)"},
                    {"energy": hold, "label": f"Hold {self.weapon_type} ({hold})"},
                ]
            next_cost = schedule[self.arming_stage]
            stage_num = self.arming_stage + 1
            return [
                {"energy": 0, "label": "Off / Dump (0)"},
                {"energy": next_cost, "label": f"Arm T{stage_num}/{len(schedule)} ({next_cost})"},
            ]

        return []


@dataclass
class SeekingWeaponRuntime:
    """Active seeking weapon, shuttle, or T-Bomb counter on the map."""

    unit_id: str
    name: str
    owner: Owner
    color: str
    launcher_id: str
    target_id: str
    weapon_type: str  # "DRONE", "PLASMA_*", "SHUTTLE_ADMIN", "SHUTTLE_SUICIDE", "WILD_WEASEL", "TBOMB"
    pos: Hex
    facing: Facing
    speed: int = 20
    hp: int = 4
    max_hp: int = 4
    warhead: int = 12
    hexes_traveled: int = 0
    damage_taken: int = 0
    launch_tick: int = 1
    expires_at_tick: int = 97
    hexes_since_turn: int = 1
    hexes_since_slip: int = 1
    moved_this_impulse_from: Hex | None = None
    tractored_by_id: str | None = None
    is_pseudo: bool = False
    identified_by: set[Owner] = field(default_factory=set)
    inert: bool = False
    scatter_pack_deploy_tick: int | None = None
    scatter_pack_target_id: str | None = None    
    destroyed: bool = False
    impacted: bool = False

    def public_dict(self, viewer_role: Role | None = None) -> dict[str, Any]:
        knows_truth = (
            viewer_role is not None
            and (viewer_role == self.owner or viewer_role in self.identified_by)
        )
        return {
            "unit_id": self.unit_id,
            "name": self.name,
            "owner": self.owner,
            "color": self.color,
            "launcher_id": self.launcher_id,
            "target_id": self.target_id,
            "weapon_type": self.weapon_type,
            "hex": self.pos.to_sfb(),
            "col": self.pos.to_offset()[0],
            "row": self.pos.to_offset()[1],
            "facing": self.facing.name,
            "facing_index": int(self.facing),
            "speed": self.speed,
            "hp": self.hp,
            "max_hp": self.max_hp,
            "warhead": self.warhead,
            "hexes_traveled": self.hexes_traveled,
            "tractored_by_id": self.tractored_by_id,
            "is_pseudo": self.is_pseudo if knows_truth else False,
            "identified": knows_truth and (viewer_role in self.identified_by),
            "destroyed": self.destroyed,
            "impacted": self.impacted,
        }


@dataclass
class ShipRuntime:
    unit_id: str
    name: str
    owner: Owner
    color: str
    size_class: int
    move_cost: Fraction
    turn_mode_category: str
    pos: Hex
    facing: Facing

    shields: dict[int, int]
    max_shields: dict[int, int]
    warp_engines: dict[str, int]
    impulse_boxes: int
    reactor_boxes: int
    battery_boxes: int
    weapons: list[WeaponRuntime]
    systems: dict[str, int]
    armor_boxes: int = 0
    breakdown_rating: int = 5
    cloak_cost: int = 0
    cloaked: bool = False
    ecm: int = 0
    eccm: int = 0
    damage_control_track: list[int] = field(default_factory=list)
    repair_points: int = 0
    tractor_energy: Fraction = Fraction(0)
    tractor_target_id: str | None = None
    tractored_by_id: str | None = None
    tractor_power_committed: int = 0
    active_weasel_id: str | None = None
    boarding_parties: int = 10
    t_bombs_available: int = 4
    transporters_used_this_turn: int = 0
    labs_used_this_turn: int = 0
    reserve_power: Fraction = Fraction(0)
    het_bonus_used: bool = False
    em_decel_active: bool = False
    erratic_maneuvers: bool = False
    mid_turn_speed_changed: bool = False
    has_uim: bool = False
    uim_burned_out: bool = False
    has_derfacs: bool = False
    het_count_this_turn: int = 0        # C6.5: +1 per extra HET in the same turn
    het_broken_down: bool = False       # C6.5: True until next Energy Allocation Phase
    tac_used_this_impulse: bool = False # C5.12: max 1 TAC per impulse
    boarding_parties: int = 10                                              # D7.0: friendly Marine squads aboard
    enemy_boarding_parties: dict[Owner, int] = field(default_factory=dict)  # D7.0: hostile squads aboard by faction
    self_destruct_tick: int | None = None   # G14.0: tick when self-destruct detonates
    exploded: bool = False                  # D17.0: prevents double-detonation

    charged_batteries: Fraction = Fraction(0)
    capacitor_energy: Fraction = Fraction(0)
    shield_level: str = "FULL"
    dropped_shields: set[int] = field(default_factory=set)
    fire_control: str = "ACTIVE"
    sensor_lock_on: bool = True

    practical_speed: int = 0
    warp_mp: int = 0
    direction: Literal["FORWARD", "REVERSE"] = "FORWARD"
    prev_practical_speed: int = 0
    prev_direction: Literal["FORWARD", "REVERSE"] = "FORWARD"

    hexes_since_turn: int = 0
    hexes_since_slip: int = 0

    general_reinforcement_pts: int = 0
    specific_reinforcement: dict[int, int] = field(default_factory=dict)
    destroyed: bool = False
    disengaged: bool = False
    abandoned: bool = False                                                 # G16.0: crew evacuated (derelict)
    
    probes_remaining: int = 5
    probe_fired_this_turn: bool = False

    # Starting box totals & shuttle count
    max_warp_engines: dict[str, int] = field(init=False)
    max_impulse_boxes: int = field(init=False)
    max_reactor_boxes: int = field(init=False)
    max_battery_boxes: int = field(init=False)
    max_systems: dict[str, int] = field(init=False)
    shuttles_available: int = field(init=False)

    def __post_init__(self) -> None:
        if self.charged_batteries == 0 and self.battery_boxes > 0:
            self.charged_batteries = Fraction(self.battery_boxes)
        self.max_warp_engines = dict(self.warp_engines)
        self.max_impulse_boxes = self.impulse_boxes
        self.max_reactor_boxes = self.reactor_boxes
        self.max_battery_boxes = self.battery_boxes
        self.max_systems = dict(self.systems)
        self.shuttles_available = int(self.systems.get("shuttles", 0))

    @property
    def total_warp(self) -> int:
        return sum(self.warp_engines.values())

    @property
    def max_capacitor(self) -> Fraction:
        total = Fraction(0)
        for w in self.weapons:
            if not w.destroyed and w.weapon_type in PHASER_TYPES:
                total += Fraction(2) if w.weapon_type == "PH4" else (Fraction(1, 2) if w.weapon_type == "PH3" else Fraction(1))
        return total

    @property
    def damage_control_rating(self) -> int:
        """Current Damage Control rating based on remaining damage_control boxes (G17.1)."""
        cur_boxes = self.systems.get("damage_control", 0)
        if cur_boxes <= 0:
            return 0
        if self.damage_control_track:
            max_boxes = self.max_systems.get("damage_control", len(self.damage_control_track))
            boxes_lost = max(0, max_boxes - cur_boxes)
            idx = min(boxes_lost, len(self.damage_control_track) - 1)
            return int(self.damage_control_track[idx])
        return max(2, cur_boxes)

    def repairable_targets(self) -> list[dict[str, Any]]:
        """List all currently damaged boxes and weapons with their G17.3 repair costs."""
        targets: list[dict[str, Any]] = []
        for nacelle, mx in self.max_warp_engines.items():
            cur = self.warp_engines.get(nacelle, 0)
            if cur < mx:
                targets.append({
                    "target": nacelle,
                    "label": f"{nacelle.replace('_', ' ').title()} ({cur}/{mx})",
                    "cost": get_repair_cost(nacelle),
                })
        if self.impulse_boxes < self.max_impulse_boxes:
            targets.append({
                "target": "impulse",
                "label": f"Impulse ({self.impulse_boxes}/{self.max_impulse_boxes})",
                "cost": get_repair_cost("impulse"),
            })
        if self.reactor_boxes < self.max_reactor_boxes:
            targets.append({
                "target": "reactors",
                "label": f"Reactors ({self.reactor_boxes}/{self.max_reactor_boxes})",
                "cost": get_repair_cost("reactors"),
            })
        if self.battery_boxes < self.max_battery_boxes:
            targets.append({
                "target": "batteries",
                "label": f"Batteries ({self.battery_boxes}/{self.max_battery_boxes})",
                "cost": get_repair_cost("batteries"),
            })
        for w in self.weapons:
            if w.destroyed:
                targets.append({
                    "target": f"weapon:{w.weapon_id}",
                    "label": f"{w.weapon_id} ({w.weapon_type})",
                    "cost": get_repair_cost(w.weapon_type),
                })
        for sys_key, mx in self.max_systems.items():
            if sys_key == "excess_damage":
                continue
            cur = self.systems.get(sys_key, 0)
            if cur < mx:
                targets.append({
                    "target": sys_key,
                    "label": f"{sys_key.replace('_', ' ').title()} ({cur}/{mx})",
                    "cost": get_repair_cost(sys_key),
                })
        return targets

    def ready_drone_racks(self, current_tick: int) -> list[WeaponRuntime]:
        if self.destroyed or not self.sensor_lock_on or self.cloaked:
            return []
        return [
            w for w in self.weapons
            if not w.destroyed
            and not w.fired_this_turn
            and current_tick >= w.next_fireable_tick
            and (
                (w.weapon_type in SEEKING_LAUNCHER_TYPES and w.ammo_remaining > 0)
                or (w.weapon_type in PLASMA_TYPES)
            )
        ]

    @property
    def total_reserve_available(self) -> Fraction:
        return self.reserve_power + self.charged_batteries

    @property
    def total_tractor_available(self) -> Fraction:
        return self.tractor_energy + self.reserve_power + self.charged_batteries

    def spend_reserve_power(self, cost: Fraction) -> bool:
        """Spend from Phase 1 Reserve Power first, then charged batteries (H7.0)."""
        if self.total_reserve_available < cost:
            return False
        from_res = min(self.reserve_power, cost)
        self.reserve_power -= from_res
        remainder = cost - from_res
        if remainder > 0:
            self.charged_batteries -= remainder
        return True

    def spend_tractor_power(self, cost: Fraction) -> bool:
        """Spend from Phase 1 Tractor Energy first, then Reserve Power / Batteries (G7.1)."""
        if self.total_tractor_available < cost:
            return False
        from_trc = min(self.tractor_energy, cost)
        self.tractor_energy -= from_trc
        remainder = cost - from_trc
        if remainder > 0:
            return self.spend_reserve_power(remainder)
        return True

    def to_turn_context(self, fractional_accounting: bool = False) -> ShipTurnContext:
        discharged = max(Fraction(0), Fraction(self.battery_boxes) - self.charged_batteries)
        return ShipTurnContext(
            size_class=self.size_class,
            move_cost=self.move_cost,
            available_warp=self.total_warp,
            available_impulse=self.impulse_boxes,
            available_reactor=self.reactor_boxes,
            charged_batteries=self.charged_batteries,
            discharged_battery_capacity=discharged,
            prev_practical_speed=self.prev_practical_speed,
            prev_direction=self.prev_direction,
            shield_boxes_remaining=dict(self.shields),
            dropped_shields=set(self.dropped_shields),
            fractional_accounting=fractional_accounting,
            warp_only_weapon_ids={
                w.weapon_id for w in self.weapons if w.requires_warp_power
            },
        )

    def destroy_dac_box(self, category: str) -> str | None:
        """Destroy one SSD box matching a DAC category (D4.21)."""
        if category in self.warp_engines and self.warp_engines[category] > 0:
            self.warp_engines[category] -= 1
            return category
        if category == "impulse" and self.impulse_boxes > 0:
            self.impulse_boxes -= 1
            return "impulse"
        if category == "reactors" and self.reactor_boxes > 0:
            self.reactor_boxes -= 1
            return "reactors"
        if category == "batteries" and self.battery_boxes > 0:
            self.battery_boxes -= 1
            self.charged_batteries = min(self.charged_batteries, Fraction(self.battery_boxes))
            return "batteries"
        if category == "phasers":
            for w in self.weapons:
                if not w.destroyed and w.weapon_type in PHASER_TYPES:
                    w.destroyed = True
                    self.capacitor_energy = min(self.capacitor_energy, self.max_capacitor)
                    return w.weapon_id
            return None
        if category == "torpedoes":
            for w in self.weapons:
                if not w.destroyed and w.weapon_type in HEAVY_TYPES:
                    w.destroyed = True
                    w.clear_charge()
                    return w.weapon_id
            return None
        if category == "drone_racks":
            for w in self.weapons:
                if not w.destroyed and w.weapon_type in (SEEKING_LAUNCHER_TYPES + ADD_TYPES):
                    w.destroyed = True
                    w.ammo_remaining = 0
                    return w.weapon_id
            return None
        if self.systems.get(category, 0) > 0:
            self.systems[category] -= 1
            if category == "shuttles":
                self.shuttles_available = min(self.shuttles_available, self.systems["shuttles"])
            return category
        return None

    def legal_moves(self, impulse: int) -> list[str]:
        if self.destroyed or self.practical_speed <= 0 or self.tractored_by_id is not None:
            return []
        tm = get_turn_mode(self.turn_mode_category, self.practical_speed, impulse)
        moves = ["FORWARD"]
        if self.hexes_since_turn >= tm:
            moves.extend(["TURN_LEFT", "TURN_RIGHT"])
        if self.hexes_since_slip >= 1:
            moves.extend(["SLIP_LEFT", "SLIP_RIGHT"])
        return moves

    def public_dict(self, impulse: int) -> dict[str, Any]:
        tm = get_turn_mode(self.turn_mode_category, self.practical_speed, impulse)
        return {
            "unit_id": self.unit_id,
            "name": self.name,
            "owner": self.owner,
            "color": self.color,
            "hex": self.pos.to_sfb(),
            "col": self.pos.to_offset()[0],
            "row": self.pos.to_offset()[1],
            "facing": self.facing.name,
            "facing_index": int(self.facing),
            "speed": self.practical_speed,
            "direction": self.direction,
            "turn_mode_category": self.turn_mode_category,
            "turn_mode_req": None if tm >= 999 else tm,
            "hexes_since_turn": self.hexes_since_turn,
            "hexes_since_slip": self.hexes_since_slip,
            "shield_level": self.shield_level,
            "dropped_shields": sorted(self.dropped_shields),
            "boarding_parties": self.boarding_parties,
            "enemy_boarding_parties": dict(self.enemy_boarding_parties),
            "breakdown_rating": self.breakdown_rating,
            "damage_control_rating": self.damage_control_rating,
            "tractor_target_id": self.tractor_target_id,
            "tractored_by_id": self.tractored_by_id,
            "tractor_power_committed": self.tractor_power_committed,
            "shuttles_available": self.shuttles_available,
            "active_weasel_id": self.active_weasel_id,
            "erratic_maneuvers": self.erratic_maneuvers,
            "het_broken_down": self.het_broken_down,
            "tac_used_this_impulse": self.tac_used_this_impulse,
            "mid_turn_speed_changed": self.mid_turn_speed_changed,
            "has_uim": self.has_uim,
            "uim_burned_out": self.uim_burned_out,
            "has_derfacs": self.has_derfacs,
            "cloak_cost": self.cloak_cost,
            "cloaked": self.cloaked,
            "ecm": self.ecm,
            "eccm": self.eccm,
            "shields": dict(self.shields),
            "max_shields": dict(self.max_shields),
            "warp_engines": dict(self.warp_engines),
            "impulse_boxes": self.impulse_boxes,
            "reactor_boxes": self.reactor_boxes,
            "battery_boxes": self.battery_boxes,
            "systems": dict(self.systems),
            "self_destruct_tick": self.self_destruct_tick,
            "exploded": self.exploded,
            "max_warp_engines": dict(self.max_warp_engines),
            "max_impulse_boxes": self.max_impulse_boxes,
            "max_reactor_boxes": self.max_reactor_boxes,
            "max_battery_boxes": self.max_battery_boxes,
            "max_systems": dict(self.max_systems),
            "destroyed": self.destroyed,
            "disengaged": self.disengaged,
            "abandoned": self.abandoned,
            "weapons": [
                {
                    "weapon_id": w.weapon_id,
                    "type": w.weapon_type,
                    "arcs": [a.value for a in w.arcs],
                    "destroyed": w.destroyed,
                    "fired_this_turn": w.fired_this_turn,
                }
                for w in self.weapons
            ],
        }

    def private_dict(
        self,
        current_tick: int,
        heavy_table: dict[str, dict[str, Any]],
        seeking_table: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        weapon_priv: dict[str, Any] = {}
        for w in self.weapons:
            on_cooldown = current_tick < w.next_fireable_tick
            can_launch = False

            if self.cloaked:
                can_fire = False
                can_launch = False
                status = "CLOAKED"
            elif self.active_weasel_id is not None:
                can_fire = False
                can_launch = False
                status = "WEASEL (NO FC)"
            elif w.weapon_type in PHASER_TYPES:
                cost = Fraction(2) if w.weapon_type == "PH4" else (Fraction(1, 2) if w.weapon_type == "PH3" else Fraction(1))
                can_fire = (
                    not w.destroyed
                    and not w.fired_this_turn
                    and not on_cooldown
                    and self.capacitor_energy >= cost
                )
                status = "READY" if can_fire else ("COOLDOWN" if on_cooldown else "UNAVAILABLE")
            elif w.weapon_type in SEEKING_LAUNCHER_TYPES:
                can_fire = False
                can_launch = (
                    self.sensor_lock_on
                    and not w.destroyed
                    and not w.fired_this_turn
                    and not on_cooldown
                    and w.ammo_remaining > 0
                )
                if w.destroyed:
                    status = "DESTROYED"
                elif w.ammo_remaining <= 0:
                    status = "EMPTY (0)"
                elif w.fired_this_turn:
                    status = f"LAUNCHED ({w.ammo_remaining} left)"
                elif on_cooldown:
                    status = f"COOLDOWN {w.next_fireable_tick - current_tick}imp ({w.ammo_remaining} left)"
                elif not self.sensor_lock_on:
                    status = f"NO FC ({w.ammo_remaining} left)"
                else:
                    status = f"READY ({w.ammo_remaining}/{w.ammo_capacity})"
            elif w.weapon_type in ADD_TYPES:
                can_launch = False
                can_fire = (
                    self.sensor_lock_on
                    and not w.destroyed
                    and w.ammo_remaining > 0
                )
                if w.destroyed:
                    status = "DESTROYED"
                elif w.ammo_remaining <= 0:
                    status = "EMPTY (0)"
                elif not self.sensor_lock_on:
                    status = f"NO FC ({w.ammo_remaining} left)"
                else:
                    status = f"READY ({w.ammo_remaining}/{w.ammo_capacity})"
            else:
                can_fire = (
                    not w.destroyed
                    and not w.fired_this_turn
                    and not on_cooldown
                    and w.armed
                )
                can_launch = can_fire and (w.weapon_type in PLASMA_TYPES)
                if w.destroyed:
                    status = "DESTROYED"
                elif w.fired_this_turn:
                    status = "FIRED"
                elif on_cooldown and w.armed:
                    status = f"COOLDOWN ({w.next_fireable_tick - current_tick} imp)"
                elif w.armed:
                    if w.weapon_type == "PHOTON":
                        dmg = w.energy_loaded * int(heavy_table["PHOTON"]["damage_per_energy"])
                        status = f"ARMED {'OVLD' if w.is_overloaded else 'STD'} ({dmg}dmg)"
                    elif w.weapon_type in PLASMA_TYPES:
                        status = f"ARMED {w.weapon_type}"
                    else:
                        status = "ARMED OVLD (R<=8)" if w.is_overloaded else "ARMED STD"
                elif w.arming_stage > 0:
                    if w.weapon_type in PLASMA_TYPES:
                        status = f"ARMING T{w.arming_stage} ({w.energy_loaded})"
                    else:
                        status = f"ARMING T1 ({w.energy_loaded}W)"
                else:
                    status = "UNARMED"

            weapon_priv[w.weapon_id] = {
                "arming_stage": w.arming_stage,
                "energy_loaded": w.energy_loaded,
                "armed": w.armed,
                "is_overloaded": w.is_overloaded,
                "ammo_remaining": w.ammo_remaining if w.weapon_type in (SEEKING_LAUNCHER_TYPES + ADD_TYPES) else None,
                "ammo_capacity": w.ammo_capacity if w.weapon_type in (SEEKING_LAUNCHER_TYPES + ADD_TYPES) else None,
                "on_cooldown": on_cooldown,
                "cooldown_remaining": max(0, w.next_fireable_tick - current_tick),
                "can_fire_now": can_fire,
                "can_launch_now": can_launch,
                "status_label": status,
                "eaf_options": w.legal_eaf_options(heavy_table, seeking_table),
            }

        return {
            "capacitor_energy": str(self.capacitor_energy),
            "max_capacitor": str(self.max_capacitor),
            "charged_batteries": str(self.charged_batteries),
            "reserve_power": str(self.reserve_power),
            "tractor_energy": str(self.tractor_energy),
            "het_bonus_used": self.het_bonus_used,
            "erratic_maneuvers": self.erratic_maneuvers,
            "mid_turn_speed_changed": self.mid_turn_speed_changed,
            "ecm": self.ecm,
            "eccm": self.eccm,
            "cloaked": self.cloaked,
            "shuttles_available": self.shuttles_available,
            "active_weasel_id": self.active_weasel_id,
            "boarding_parties": self.boarding_parties,
            "t_bombs_available": self.t_bombs_available,
            "transporters_remaining": max(0, self.systems.get("transporters", 0) - self.transporters_used_this_turn),
            "labs_remaining": max(0, self.systems.get("labs", 0) - self.labs_used_this_turn),
            "repair_points": self.repair_points,
            "damage_control_rating": self.damage_control_rating,
            "repairable_targets": self.repairable_targets(),
            "general_reinforcement_pts": self.general_reinforcement_pts,
            "specific_reinforcement": dict(self.specific_reinforcement),
            "fire_control": self.fire_control,
            "weapons": weapon_priv,
        }


def ship_from_template(
    template: ShipTemplate,
    *,
    unit_id: str,
    owner: Owner,
    color: str,
    pos: Hex,
    facing: Facing,
    include_seeking_weapons: bool = False,
) -> ShipRuntime:
    """Instantiate a live ShipRuntime from a validated JSON ShipTemplate."""
    weapons: list[WeaponRuntime] = []
    for w in template.weapons:
        if w.type in SEEKING_LAUNCHER_TYPES and not include_seeking_weapons:
            continue
        ammo = 6 if (w.type in ADD_TYPES and w.ammo_capacity is None) else (w.ammo_capacity or 0)
        weapons.append(
            WeaponRuntime(
                weapon_id=w.id,
                weapon_type=w.type,
                arcs=tuple(w.arcs),
                requires_warp_power=w.requires_warp_power,
                ammo_remaining=ammo,
                ammo_capacity=ammo,
            )
        )

    cloak_cost = int(template.secret_tracks.get("cloak_cost", 0) or 0)
    bp_count = int(template.secret_tracks.get("boarding_parties", 10) or 10)
    tbomb_count = int(template.secret_tracks.get("t_bombs", 4) or 4)
    raw_dc = (
        template.systems.get("damage_control_track")
        if isinstance(template.systems, dict)
        else getattr(template.systems, "damage_control_track", None)
    )
    dc_track = [int(x) for x in raw_dc] if isinstance(raw_dc, list) else []

    is_klingon = "klingon" in template.empire.lower()
    has_uim = bool(template.secret_tracks.get("uim", is_klingon))
    has_derfacs = bool(template.secret_tracks.get("derfacs", is_klingon))

    return ShipRuntime(
        unit_id=unit_id,
        name=template.name,
        owner=owner,
        color=color,
        size_class=template.size_class,
        move_cost=template.move_cost,
        turn_mode_category=template.turn_mode_category,
        pos=pos,
        facing=facing,
        shields=dict(template.shields),
        max_shields=dict(template.shields),
        warp_engines=dict(template.power.warp_engines),
        impulse_boxes=template.power.impulse,
        reactor_boxes=template.power.reactors,
        battery_boxes=template.power.batteries,
        weapons=weapons,
        systems=template.system_box_counts(),
        armor_boxes=template.armor_boxes,
        breakdown_rating=template.breakdown_rating,
        cloak_cost=cloak_cost,
        damage_control_track=dc_track,
        boarding_parties=bp_count,
        t_bombs_available=tbomb_count,
        has_uim=has_uim,
        has_derfacs=has_derfacs,
    )


def build_cadet_duel_ships(
    enable_seeking_weapons: bool = False,
    *,
    fed_ship_id: str = "fed_ca_cadet",
    klingon_ship_id: str = "klingon_d7_cadet",
    ships_dir: Path | None = None,
) -> dict[str, ShipRuntime]:
    """Load both duelists from data/ships/*.json."""
    fed_tpl = load_ship_template(fed_ship_id, ships_dir=ships_dir)
    kli_tpl = load_ship_template(klingon_ship_id, ships_dir=ships_dir)

    fed = ship_from_template(
        fed_tpl,
        unit_id="fed_ca_1",
        owner="FED",
        color="#38bdf8",
        pos=Hex.from_sfb("0811"),
        facing=Facing.B,
        include_seeking_weapons=enable_seeking_weapons,
    )
    klingon = ship_from_template(
        kli_tpl,
        unit_id="klingon_d7_1",
        owner="KLINGON",
        color="#f87171",
        pos=Hex.from_sfb("1807"),
        facing=Facing.E,
        include_seeking_weapons=enable_seeking_weapons,
    )
    return {fed.unit_id: fed, klingon.unit_id: klingon}


def build_units_from_scenario(
    scenario: ScenarioTemplate,
    *,
    ships_dir: Path | None = None,
) -> dict[str, ShipRuntime]:
    """Instantiate all ships defined in a validated ScenarioTemplate."""
    units: dict[str, ShipRuntime] = {}
    for placement in scenario.units:
        tpl = load_ship_template(placement.ship_id, ships_dir=ships_dir)
        ship = ship_from_template(
            tpl,
            unit_id=placement.unit_id,
            owner=placement.owner,
            color=placement.color,
            pos=placement.to_hex(),
            facing=placement.to_facing(),
            include_seeking_weapons=scenario.rules.enable_seeking_weapons,
        )
        if placement.name:
            ship.name = placement.name
        if placement.initial_speed > 0:
            ship.prev_practical_speed = placement.initial_speed
            ship.prev_direction = placement.initial_direction
        units[ship.unit_id] = ship
    return units


# ---------------------------------------------------------------------------
# Authoritative Sequence of Play Engine (B2.2)
# ---------------------------------------------------------------------------

class GameEngine:
    """Authoritative SFB Sequence of Play state machine (B2.2)."""

    def __init__(
        self,
        match_id: str = "cadet-01",
        map_cols: int = 28,
        map_rows: int = 18,
        seed: int | None = None,
        enable_seeking_weapons: bool = False,
        fed_ship_id: str = "fed_ca_cadet",
        klingon_ship_id: str = "klingon_d7_cadet",
        ships_dir: Path | None = None,
        scenario: ScenarioTemplate | None = None,
        scenario_id: str | None = None,
        scenarios_dir: Path | None = None,
    ) -> None:
        if scenario is None and scenario_id is not None:
            scenario = load_scenario_template(scenario_id, scenarios_dir=scenarios_dir)

        self.scenario_id: str | None = scenario.scenario_id if scenario else None
        self.turn_limit: int | None = scenario.rules.turn_limit if scenario else None
        self.match_id = match_id
        self.map_cols = scenario.map_cols if scenario else map_cols
        self.map_rows = scenario.map_rows if scenario else map_rows
        self.enable_seeking_weapons = (
            scenario.rules.enable_seeking_weapons if scenario else enable_seeking_weapons
        )
        self.rng = DiceRoller(seed=seed)
        self.phaser_table = load_phaser_table()
        self.heavy_table = load_heavy_weapons_table()
        self.seeking_table = load_seeking_weapons_table()
        self.dac_table = load_dac_table()

        if scenario is not None:
            self.units = build_units_from_scenario(scenario, ships_dir=ships_dir)
        else:
            self.units = build_cadet_duel_ships(
                enable_seeking_weapons=self.enable_seeking_weapons,
                fed_ship_id=fed_ship_id,
                klingon_ship_id=klingon_ship_id,
                ships_dir=ships_dir,
            )

        self.seeking_weapons: dict[str, SeekingWeaponRuntime] = {}
        self._next_drone_num: int = 1

        self.turn: int = 1
        self.impulse: int = 1
        self.phase: Phase = "1_ENERGY_ALLOCATION"

        self.pending_eafs: dict[str, tuple[EAFSubmission, Any]] = {}
        self.move_batches: list[list[str]] = []
        self.pending_moves: dict[str, str] = {}
        self._ship_moved_from: dict[str, Hex] = {}
        self.pending_activity: dict[Owner, list[dict[str, str]]] = {}
        self.pending_fire: dict[Owner, list[dict[str, str]]] = {}
        self.end_game_proposals: set[Owner] = set()

        self.auto_pass_above_range: dict[Owner, int | None] = {}
        self.same_hex_bearings: dict[tuple[str, str], Facing] = {}
        self.terrain: dict[str, str] = (
            scenario.normalized_terrain() if scenario is not None else {}
        )
        self.combat_log = CombatLog()

        title = (
            scenario.title
            if scenario
            else ("Cadet Seeking Weapons" if self.enable_seeking_weapons else "Cadet Heavy Weapons")
        )
        self._emit(
            category="SYSTEM",
            public_text=f"Scenario started: {title}.",
            public_data={
                "scenario": self.scenario_id or ("cadet_3" if self.enable_seeking_weapons else "cadet_2"),
                "units": list(self.units.keys()),
            },
        )

    @property
    def current_tick(self) -> int:
        return (self.turn - 1) * 32 + self.impulse
   
    def _emit(
        self,
        *,
        category: EventCategory,
        public_text: str,
        public_data: dict[str, Any] | None = None,
        owner: Owner | None = None,
        private_text: str | None = None,
        private_data: dict[str, Any] | None = None,
    ) -> LogEvent:
        return self.combat_log.append(
            turn=self.turn,
            impulse=self.impulse,
            phase=self.phase,
            category=category,
            public_text=public_text,
            public_data=public_data,
            owner=owner,
            private_text=private_text,
            private_data=private_data,
        )

    def _active_owners(self) -> set[Owner]:
        return {u.owner for u in self.units.values() if self._is_ship_on_board(u)}

    def _units_for_owner(self, owner: Owner) -> list[ShipRuntime]:
        return [u for u in self.units.values() if u.owner == owner and self._is_ship_on_board(u)]

    def _unit_for_owner(self, owner: Owner) -> ShipRuntime | None:
        owned = self._units_for_owner(owner)
        return owned[0] if owned else None

    def _active_unit_ids(self) -> set[str]:
        return {u.unit_id for u in self.units.values() if self._is_ship_on_board(u)}

    def _eaf_locked_roles(self) -> list[str]:
        locked: list[str] = []
        for owner in sorted(self._active_owners()):
            owner_units = self._units_for_owner(owner)
            if owner_units and all(u.unit_id in self.pending_eafs for u in owner_units):
                locked.append(owner)
        return locked

    def _resolve_owner_weapon(
        self, owner: Owner, weapon_id: str, unit_id: str | None = None
    ) -> tuple[ShipRuntime, WeaponRuntime] | None:
        if unit_id is not None:
            candidate = self.units.get(unit_id)
            if candidate is None or candidate.destroyed or candidate.owner != owner:
                return None
            for w in candidate.weapons:
                if w.weapon_id == weapon_id:
                    return candidate, w
            return None

        for ship in self._units_for_owner(owner):
            for w in ship.weapons:
                if w.weapon_id == weapon_id:
                    return ship, w
        return None

    def _active_drones(self) -> list[SeekingWeaponRuntime]:
        return [d for d in self.seeking_weapons.values() if not d.destroyed]

    def _in_bounds(self, h: Hex) -> bool:
        col, row = h.to_offset()
        return 1 <= col <= self.map_cols and 1 <= row <= self.map_rows

    def _terrain_at(self, h: Hex) -> str | None:
        return self.terrain.get(h.to_sfb())

    def _has_planet_on_lof(self, origin: Hex, target: Hex) -> bool:
        """Return True if a PLANET hex lies strictly between origin and target."""
        if origin == target:
            return False
        for step_hexes in line_of_fire(origin, target):
            for h in step_hexes:
                if h != origin and h != target and self._terrain_at(h) == "PLANET":
                    return True
        return False

    def _asteroid_fire_shift(self, origin: Hex, target: Hex) -> int:
        """Return +1 obscuration shift when firing into or across an ASTEROID hex (P2.0)."""
        shift = 0
        if self._terrain_at(target) == "ASTEROID":
            shift += 1
        for step_hexes in line_of_fire(origin, target):
            for h in step_hexes:
                if h != origin and h != target and self._terrain_at(h) == "ASTEROID":
                    shift += 1
                    break
        return shift

    def _emergency_decel_cost(self, ship: ShipRuntime) -> Fraction:
        return Fraction(max(2, (5 - ship.size_class) * 2))

    def _has_passable_move(self, ship: ShipRuntime) -> bool:
        """Return True if at least one legal standard move stays in bounds and avoids PLANET hexes."""
        for candidate in ship.legal_moves(self.impulse):
            dest, _ = self._compute_move_destination(ship, candidate)
            if self._in_bounds(dest) and self._terrain_at(dest) != "PLANET":
                return True
        return False

    def _can_escape_planet_collision(self, ship: ShipRuntime) -> bool:
        """Return True if the ship can avoid a planet via standard move, HET (C6.0), or Emergency Decel (C8.0)."""
        if self._has_passable_move(ship):
            return True
        min_escape_power = min(Fraction(5), self._emergency_decel_cost(ship))
        return ship.total_reserve_available >= min_escape_power

    def _remove_unit_from_move_batches(self, unit_id: str) -> None:
        """Remove a halted/tractored ship from pending 6A_MOVEMENT batches so the phase cannot deadlock."""
        if self.phase != "6A_MOVEMENT" or not self.move_batches:
            return
        self.pending_moves.pop(unit_id, None)
        cleaned: list[list[str]] = []
        for batch in self.move_batches:
            remaining = [uid for uid in batch if uid != unit_id]
            if remaining:
                cleaned.append(remaining)
        self.move_batches = cleaned

        if not self.move_batches:
            self.pending_moves.clear()
            self._finish_movement_segment()
            return

        current_batch = self.move_batches[0]
        if all(uid in self.pending_moves for uid in current_batch):
            self._execute_move_batch(current_batch)
            self.move_batches.pop(0)
            self.pending_moves.clear()
            if not self.move_batches:
                self._finish_movement_segment()

    def _resolve_planet_collision(self, ship: ShipRuntime, planet_hex: Hex) -> None:
        """(P2.1) Destroy a ship forced into a PLANET hex with no legal escape."""
        origin_hex = ship.pos.to_sfb()
        ship.pos = planet_hex
        ship.practical_speed = 0
        ship.destroyed = True
        ship.erratic_maneuvers = False
        ship.cloaked = False
        if ship.tractor_target_id:
            self._clear_tractor_link(ship)
        if ship.active_weasel_id:
            weasel = self.seeking_weapons.get(ship.active_weasel_id)
            if weasel and not weasel.destroyed:
                weasel.destroyed = True
                self._deactivate_weasel(weasel, "parent ship destroyed on planetary impact")
            else:
                ship.active_weasel_id = None

        self._emit(
            category="DAMAGE",
            owner=ship.owner,
            public_text=(
                f"{ship.name} cannot avoid Planet {planet_hex.to_sfb()} from {origin_hex} "
                f"and is DESTROYED on planetary impact (P2.1)!"
            ),
            public_data={
                "unit_id": ship.unit_id,
                "from_hex": origin_hex,
                "planet_hex": planet_hex.to_sfb(),
                "target_destroyed": True,
                "cause": "PLANET_COLLISION",
            },
        )
        
    def _best_initial_facing(self, origin: Hex, target: Hex, fallback: Facing) -> Facing:
        if origin == target:
            return fallback
        return min(Facing, key=lambda f: origin.step(f).distance_to(target))

    def _clear_tractor_link(self, holder: ShipRuntime) -> None:
        if holder.tractor_target_id:
            tgt = self._lookup_target(holder.tractor_target_id)
            if tgt and tgt.tractored_by_id == holder.unit_id:
                tgt.tractored_by_id = None
        holder.tractor_target_id = None
        holder.tractor_power_committed = 0

    def _prune_invalid_tractors(self) -> None:
        for ship in self.units.values():
            if not ship.tractor_target_id:
                continue
            tgt = self._lookup_target(ship.tractor_target_id)
            broken = (
                ship.destroyed
                or ship.cloaked
                or ship.systems.get("tractors", 0) <= 0
                or tgt is None
                or tgt.destroyed
                or ship.pos.distance_to(tgt.pos) > 3
            )
            if broken:
                self._clear_tractor_link(ship)

    def _deactivate_weasel(self, weasel: SeekingWeaponRuntime, reason: str) -> None:
        launcher = self.units.get(weasel.launcher_id)
        if launcher and launcher.active_weasel_id == weasel.unit_id:
            launcher.active_weasel_id = None
            launcher.fire_control = "ACTIVE"
            launcher.sensor_lock_on = True
            self._emit(
                category="SHUTTLE",
                owner=launcher.owner,
                public_text=f"{launcher.name}'s Wild Weasel ends ({reason}); Fire Control restored.",
                public_data={"unit_id": launcher.unit_id, "weasel_id": weasel.unit_id, "reason": reason},
            )

    def _shield_is_down(self, ship: ShipRuntime, shield_num: int) -> bool:
        return (
            ship.shield_level == "OFF"
            or shield_num in ship.dropped_shields
            or ship.shields.get(shield_num, 0) <= 0
        )

    def _total_fire_shift(self, shooter: ShipRuntime, target: ShipRuntime | SeekingWeaponRuntime) -> int:
        """Combined EW (D6.32) + Erratic Maneuvers (C10.2) + Asteroid (P2.0) die-roll shift."""
        shift = 1 if shooter.erratic_maneuvers else 0
        if isinstance(target, ShipRuntime):
            shift += ew_die_roll_shift(target.ecm - shooter.eccm)
            if target.erratic_maneuvers:
                shift += 1
        shift += self._asteroid_fire_shift(shooter.pos, target.pos)
        return shift

    def _drone_control_limit(self, ship: Any) -> int:
        """G2.0: Max active drones a ship can control equals its current Sensor rating."""
        if ship.destroyed:
            return 0
        if hasattr(ship, "current_sensor_rating"):
            return int(ship.current_sensor_rating)
        if hasattr(ship, "sensor_rating"):
            return int(ship.sensor_rating)
        # Fallback: count undamaged SENSOR boxes if stored on ship.systems / ship.ssd
        return int(getattr(ship, "sensors", 6))

    def _active_controlled_drones(self, ship: Any) -> list[SeekingWeaponRuntime]:
        """Return all live, non-inert drones currently controlled by this ship."""
        return [
            sw
            for sw in self.seeking_weapons.values()
            if not sw.destroyed
            and not sw.inert
            and sw.weapon_type.upper().startswith("DRONE")
            and sw.launcher_id == ship.unit_id
        ]

    def _enforce_drone_control_limit(self, ship: Any) -> int:
        """G2.1: If active drones exceed sensor rating (e.g. after damage), excess become inert."""
        limit = self._drone_control_limit(ship)
        controlled = self._active_controlled_drones(ship)
        overflow = len(controlled) - limit
        if overflow <= 0:
            return 0

        for drone in controlled[-overflow:]:
            drone.inert = True
            self._emit(
                category="DRONE_INERT",
                owner=ship.owner,
                public_text=(
                    f"(G2.0) {ship.name} exceeds drone control limit ({limit}); "
                    f"{drone.unit_id} loses guidance and goes inert."
                ),
                public_data={
                    "unit_id": ship.unit_id,
                    "drone_id": drone.unit_id,
                    "limit": limit,
                },
            )
        return overflow

    def _process_scatter_packs(self) -> None:
        """J5.0: Deploy armed Scatter-Pack shuttles into 6 drones after 2-impulse delay."""
        tick = self.current_tick
        for shuttle in list(self.seeking_weapons.values()):
            if shuttle.destroyed or shuttle.weapon_type != "SCATTER_PACK":
                continue
            if shuttle.scatter_pack_deploy_tick is None or tick < shuttle.scatter_pack_deploy_tick:
                continue

            parent = self.units.get(shuttle.launcher_id)
            target_id = shuttle.scatter_pack_target_id or ""
            shuttle.destroyed = True

            limit = self._drone_control_limit(parent) if parent else 0
            currently_controlled = len(self._active_controlled_drones(parent)) if parent else 0
            available_slots = max(0, limit - currently_controlled)

            spawned_ids: list[str] = []
            for i in range(6):
                drone_id = f"drone_{self._next_drone_num}"
                self._next_drone_num += 1
                is_inert = i >= available_slots
                drone = SeekingWeaponRuntime(
                    unit_id=drone_id,
                    name=f"{shuttle.name} D{i + 1}",
                    owner=shuttle.owner,
                    color=shuttle.color,
                    launcher_id=shuttle.launcher_id,
                    target_id=target_id,
                    weapon_type="DRONE",
                    pos=shuttle.pos,
                    facing=shuttle.facing,
                    speed=20,
                    hp=4,
                    max_hp=4,
                    warhead=12,
                    launch_tick=tick,
                    expires_at_tick=tick + 96,
                    inert=is_inert,
                )
                self.seeking_weapons[drone_id] = drone
                spawned_ids.append(drone_id)

            controlled_count = min(6, available_slots)
            inert_count = max(0, 6 - available_slots)
            self._emit(
                category="DRONE_LAUNCH",
                owner=shuttle.owner,
                public_text=(
                    f"(J5.0) Scatter-Pack {shuttle.unit_id} deploys 6 drones at {shuttle.pos.to_sfb()} "
                    f"({controlled_count} controlled, {inert_count} inert)."
                ),
                public_data={
                    "shuttle_id": shuttle.unit_id,
                    "drone_ids": spawned_ids,
                    "controlled": controlled_count,
                    "inert": inert_count,
                },
            )
               
    # ------------------------------------------------------------------
    # Phase 1: Energy Allocation, EW (D6.0), Cloaking (G13.0), DC (G17.0)
    # ------------------------------------------------------------------
    def _validate_heavy_weapon_eaf(self, ship: ShipRuntime, eaf: EAFSubmission) -> list[str]:
        errors: list[str] = []
        weapons_by_id = {w.weapon_id: w for w in ship.weapons}
        seen: set[str] = set()

        for alloc in eaf.heavy_weapons:
            wid = alloc.weapon_id
            if wid in seen:
                errors.append(f"Duplicate heavy weapon allocation for {wid}.")
                continue
            seen.add(wid)

            w = weapons_by_id.get(wid)
            if not w or w.weapon_type not in HEAVY_TYPES:
                errors.append(f"Unknown heavy weapon {wid!r}.")
                continue
            if w.destroyed and alloc.energy > 0:
                errors.append(f"Weapon {wid} is destroyed and cannot receive power.")
                continue
            if alloc.energy.denominator != 1:
                errors.append(f"Weapon {wid} requires whole-number energy (got {alloc.energy}).")
                continue

            allowed = {opt["energy"] for opt in w.legal_eaf_options(self.heavy_table, self.seeking_table)}
            if int(alloc.energy) not in allowed:
                errors.append(
                    f"({w.weapon_type}) Illegal energy {alloc.energy} for {wid}; "
                    f"allowed values now: {sorted(allowed)}."
                )
        return errors

    def _validate_ew_cloak_dc_eaf(self, ship: ShipRuntime, eaf: EAFSubmission) -> list[str]:
        errors: list[str] = []
        if eaf.ecm.denominator != 1 or eaf.eccm.denominator != 1:
            errors.append("(D6.3) ECM and ECCM require whole-number energy allocations.")
        if eaf.ecm + eaf.eccm > Fraction(6):
            errors.append(f"(D6.31) Self-generated ECM + ECCM cannot exceed 6 (allocated {eaf.ecm + eaf.eccm}).")
        if eaf.cloak and ship.cloak_cost <= 0:
            errors.append(f"(G13.0) {ship.name} is not equipped with a Cloaking Device.")
        if eaf.damage_control.denominator != 1:
            errors.append("(G17.2) Damage Control requires whole-number energy.")
        if eaf.damage_control > Fraction(ship.damage_control_rating):
            errors.append(
                f"(G17.2) Damage Control allocation ({eaf.damage_control}) exceeds "
                f"current rating ({ship.damage_control_rating})."
            )
        if eaf.tractor > 0 and ship.systems.get("tractors", 0) <= 0:
            errors.append(f"(G7.1) {ship.name} has no undamaged tractor beam boxes.")
        return errors

    def submit_eaf(self, role: Owner, payload: dict[str, Any]) -> dict[str, Any]:
        if self.phase != "1_ENERGY_ALLOCATION":
            return {"type": "ERROR", "message": f"Cannot submit EAF during {self.phase}."}

        owned = self._units_for_owner(role)
        if not owned:
            return {"type": "ERROR", "message": "No active ship for this role."}

        req_uid = payload.get("unit_id")
        ship: ShipRuntime | None = None
        if req_uid:
            for u in owned:
                if u.unit_id == req_uid:
                    ship = u
                    break
            if ship is None:
                return {"type": "ERROR", "message": f"Unit {req_uid!r} is not an active unit for {role}."}
        else:
            for u in owned:
                if u.unit_id not in self.pending_eafs:
                    ship = u
                    break
            if ship is None:
                ship = owned[0]

        payload_with_turn = {**payload, "turn": self.turn}
        if payload_with_turn.get("cloak") and ship.cloak_cost > 0:
            payload_with_turn["cloak_energy"] = str(ship.cloak_cost)
            payload_with_turn["shield_level"] = "OFF"
        else:
            payload_with_turn["cloak_energy"] = "0"

        try:
            eaf = EAFSubmission.model_validate(payload_with_turn)
        except Exception as exc:
            return {"type": "ERROR", "message": f"Invalid EAF format: {exc}"}

        hw_errors = self._validate_heavy_weapon_eaf(ship, eaf)
        extra_errors = self._validate_ew_cloak_dc_eaf(ship, eaf)
        ctx = ship.to_turn_context()
        result = validate_eaf(eaf, ctx)
        all_errors = hw_errors + extra_errors + result.errors
        if all_errors:
            return {"type": "EAF_INVALID", "errors": all_errors}

        self.pending_eafs[ship.unit_id] = (eaf, result)

        spec_reinf = {str(k): str(v) for k, v in eaf.specific_reinforcement.items() if v > 0}
        hw_summary = {a.weapon_id: str(a.energy) for a in eaf.heavy_weapons if a.energy > 0}
        cloak_tag = f", CLOAK ({eaf.cloak_energy})" if eaf.cloak else ""
        dc_tag = f", DC {eaf.damage_control}" if eaf.damage_control > 0 else ""
        trc_tag = f", Trc {eaf.tractor}" if eaf.tractor > 0 else ""
        self._emit(
            category="EAF",
            owner=role,
            public_text=f"{ship.name} locked Phase 1 Energy Allocation.",
            public_data={"unit_id": ship.unit_id, "owner": role, "locked": True},
            private_text=(
                f"{ship.name} EAF locked: Spd {result.practical_speed} ({eaf.direction[0]}), "
                f"Phaser {eaf.phasers}, Heavy {hw_summary or '{}'}, "
                f"EW {eaf.ecm}/{eaf.eccm}, Reserve {eaf.reserve_power}{trc_tag}{dc_tag}{cloak_tag}, "
                f"Shields {eaf.shield_level.value}, "
                f"GenReinf {eaf.general_reinforcement} ({result.general_reinforcement_points}pt), "
                f"SpecReinf {spec_reinf or '{}'}, "
                f"Power {result.total_power_used}/{result.generated_power} "
                f"(Bat {result.battery_power_used})"
            ),
            private_data={
                "unit_id": ship.unit_id,
                "owner": role,
                "practical_speed": result.practical_speed,
                "direction": eaf.direction,
                "warp_movement": str(eaf.warp_movement),
                "impulse_movement": str(eaf.impulse_movement),
                "phasers": str(eaf.phasers),
                "heavy_weapons": hw_summary,
                "ecm": str(eaf.ecm),
                "eccm": str(eaf.eccm),
                "cloak": eaf.cloak,
                "cloak_energy": str(eaf.cloak_energy),
                "damage_control": str(eaf.damage_control),
                "tractor": str(eaf.tractor),
                "reserve_power": str(eaf.reserve_power),
                "shield_level": eaf.shield_level.value,
                "general_reinforcement": str(eaf.general_reinforcement),
                "general_reinforcement_pts": result.general_reinforcement_points,
                "specific_reinforcement": spec_reinf,
                "total_power_used": str(result.total_power_used),
                "generated_power": str(result.generated_power),
                "battery_power_used": str(result.battery_power_used),
            },
        )

        if self._active_unit_ids().issubset(self.pending_eafs.keys()):
            self._finalize_energy_allocation()
        return {"type": "ACK", "broadcast": True}

    def _apply_heavy_weapon_arming(self, ship: ShipRuntime, eaf: EAFSubmission) -> None:
        alloc_map = {a.weapon_id: int(a.energy) for a in eaf.heavy_weapons}
        for w in ship.weapons:
            if w.destroyed or w.weapon_type not in HEAVY_TYPES:
                continue
            energy = alloc_map.get(w.weapon_id, 0)

            if w.weapon_type == "PHOTON":
                spec = self.heavy_table["PHOTON"]
                if w.armed:
                    hold_cost = int(spec["hold_cost_overload"] if w.is_overloaded else spec["hold_cost_standard"])
                    if energy != hold_cost:
                        w.clear_charge()
                elif w.arming_stage == 1:
                    if energy == 0:
                        w.clear_charge()
                    else:
                        w.arming_stage = 2
                        w.energy_loaded += energy
                        w.armed = True
                        w.is_overloaded = energy > int(spec["turn2_standard_cost"])
                else:
                    if energy == int(spec["turn1_cost"]):
                        w.arming_stage = 1
                        w.energy_loaded = energy
                        w.armed = False
                        w.is_overloaded = False
                    else:
                        w.clear_charge()

            elif w.weapon_type == "DISRUPTOR":
                spec = self.heavy_table["DISRUPTOR"]
                if energy == int(spec["standard_cost"]):
                    w.arming_stage = 1
                    w.energy_loaded = energy
                    w.armed = True
                    w.is_overloaded = False
                elif energy == int(spec["overload_cost"]):
                    w.arming_stage = 1
                    w.energy_loaded = energy
                    w.armed = True
                    w.is_overloaded = True
                else:
                    w.clear_charge()

            elif w.weapon_type in PLASMA_TYPES:
                pspec = self.seeking_table[w.weapon_type]
                schedule = [int(x) for x in pspec["arming_schedule"]]
                hold = int(pspec["hold_cost"])
                if w.armed:
                    if energy != hold:
                        w.clear_charge()
                else:
                    needed = schedule[w.arming_stage]
                    if energy == needed:
                        w.arming_stage += 1
                        w.energy_loaded += energy
                        if w.arming_stage >= len(schedule):
                            w.armed = True
                    else:
                        w.clear_charge()

    def _finalize_energy_allocation(self) -> None:
        speed_parts: list[str] = []
        announced: dict[str, dict[str, Any]] = {}

        for unit_id, (eaf, res) in sorted(self.pending_eafs.items()):
            ship = self.units.get(unit_id)
            if not ship or ship.destroyed:
                continue

            ship.cloaked = bool(eaf.cloak)
            ship.shield_level = "OFF" if ship.cloaked else eaf.shield_level.value
            if ship.active_weasel_id is None:
                ship.fire_control = eaf.fire_control.value
                ship.sensor_lock_on = eaf.fire_control != FireControlLevel.INACTIVE
            ship.ecm = int(eaf.ecm)
            ship.eccm = int(eaf.eccm)
            ship.repair_points += int(eaf.damage_control)
            ship.tractor_energy = eaf.tractor

            ship.capacitor_energy = min(ship.max_capacitor, ship.capacitor_energy + eaf.phasers)
            self._apply_heavy_weapon_arming(ship, eaf)

            ship.charged_batteries = min(
                Fraction(ship.battery_boxes),
                ship.charged_batteries - res.battery_power_used + eaf.recharge_batteries,
            )
            ship.reserve_power = eaf.reserve_power
            ship.em_decel_active = False
            ship.erratic_maneuvers = False
            ship.mid_turn_speed_changed = False

            ship.general_reinforcement_pts = res.general_reinforcement_points
            ship.specific_reinforcement = {
                int(k): int(v) for k, v in eaf.specific_reinforcement.items() if v > 0
            }

            reversing = (
                ship.prev_practical_speed > 0
                and res.practical_speed > 0
                and eaf.direction != ship.prev_direction
            )
            if res.practical_speed == 0 or reversing:
                ship.hexes_since_turn = 0
                ship.hexes_since_slip = 0

            ship.practical_speed = res.practical_speed
            if ship.active_weasel_id is not None:
                ship.practical_speed = min(ship.practical_speed, 4)
            ship.warp_mp = int(eaf.warp_movement / ship.move_cost) if ship.move_cost > 0 else 0
            ship.direction = eaf.direction

            ew_tag = f" EW {ship.ecm}/{ship.eccm}" if (ship.ecm or ship.eccm) else ""
            cloak_tag = " [CLOAKED]" if ship.cloaked else ""
            speed_parts.append(f"{ship.name}: Speed {ship.practical_speed} ({ship.direction[0]}){ew_tag}{cloak_tag}")
            announced[ship.unit_id] = {
                "name": ship.name,
                "speed": ship.practical_speed,
                "direction": ship.direction,
                "shield_level": ship.shield_level,
                "ecm": ship.ecm,
                "eccm": ship.eccm,
                "cloaked": ship.cloaked,
            }

        self.pending_eafs.clear()
        self.impulse = 1
        self._emit(
            category="SPEED",
            public_text="Phase 2 Speeds -> " + ", ".join(speed_parts),
            public_data={"speeds": announced},
        )
        self._prune_inert_drones()
        self._prune_invalid_tractors()
        self._begin_impulse(1)

    # ------------------------------------------------------------------
    # Phase 6A: Ship Movement (Step 2) -> Seeking Weapons / Shuttles (Step 5)
    # ------------------------------------------------------------------
    def _begin_impulse(self, imp: int) -> None:
        self.impulse = imp
        self._process_self_destructs()
        if self.phase == "GAME_OVER":
            return
        self._process_scatter_packs()
        self.pending_moves.clear()
        self._ship_moved_from.clear()
        self.pending_activity.clear()
        self.pending_fire.clear()
        self._prune_invalid_tractors()

        for d in self._active_drones():
            d.moved_this_impulse_from = None

        movers = [
            u for u in self.units.values()
            if self._is_ship_on_board(u)
            and u.tractored_by_id is None
            and will_move_on_impulse(u.practical_speed, imp)
        ]
        if not movers:
            self._finish_movement_segment()
            return

        grouped: dict[tuple[int, int, int], list[str]] = defaultdict(list)
        for u in movers:
            speed1_warp = 1 if (u.practical_speed == 1 and u.warp_mp == 1) else 0
            key = (u.practical_speed, speed1_warp, -TURN_MODE_RANK[u.turn_mode_category])
            grouped[key].append(u.unit_id)

        self.move_batches = [grouped[k] for k in sorted(grouped.keys())]
        self.phase = "6A_MOVEMENT"

    def submit_tactical_maneuver(self, role: Owner, payload: dict[str, Any]) -> dict[str, Any]:
        """C5.0: Turn 60 degrees in place at Speed 0 or 1 using Reserve Power."""
        unit_id = payload.get("unit_id")
        direction = str(payload.get("direction", "")).upper()

        if direction not in ("LEFT", "RIGHT"):
            return {"type": "ERROR", "message": "(C5.0) TAC direction must be LEFT or RIGHT."}

        ship = self.units.get(unit_id)
        if not ship or ship.owner != role or ship.destroyed:
            return {"type": "ERROR", "message": f"Invalid unit: {unit_id}"}

        if ship.het_broken_down:
            return {"type": "ERROR", "message": f"(C6.5) {ship.name} is broken down and cannot perform a TAC."}
        if ship.em_decel_active or ship.erratic_maneuvers:
            return {"type": "ERROR", "message": "(C5.0) Cannot perform a TAC under Emergency Decel or Erratic Maneuvers."}
        if ship.tac_used_this_impulse:
            return {"type": "ERROR", "message": "(C5.12) Only one Tactical Maneuver is allowed per impulse."}
        if ship.practical_speed > 1:
            return {"type": "ERROR", "message": f"(C5.0) TAC requires Speed 0 or 1 (current speed: {ship.practical_speed})."}

        move_cost = Fraction(getattr(ship, "move_cost", Fraction(1)))
        if ship.total_reserve_available < move_cost:
            return {
                "type": "ERROR",
                "message": f"(C5.0) TAC requires {move_cost} Reserve Power (have {ship.total_reserve_available}).",
            }

        ship.spend_reserve_power(move_cost)
        facings = list(Facing)
        idx = facings.index(ship.facing)
        delta = -1 if direction == "LEFT" else 1
        ship.facing = facings[(idx + delta) % len(facings)]
        ship.tac_used_this_impulse = True

        self._emit(
            category="MANEUVER",
            owner=ship.owner,
            public_text=(
                f"{ship.name} performs C5.0 TAC {direction} to facing {ship.facing.name} "
                f"at {ship.pos.to_sfb()} (cost {move_cost} reserve)."
            ),
            public_data={
                "unit_id": ship.unit_id,
                "maneuver": "TAC",
                "direction": direction,
                "facing": ship.facing.name,
                "cost": str(move_cost),
            },
        )
        return {"type": "ACK", "broadcast": True}
    
    def submit_move(self, role: Owner, payload: dict[str, Any]) -> dict[str, Any]:
        if self.phase != "6A_MOVEMENT":
            return {"type": "ERROR", "message": f"Cannot move during {self.phase}."}
        if not self.move_batches:
            return {"type": "ERROR", "message": "No movement pending."}

        unit_id = payload.get("unit_id", "")
        action = payload.get("action", "")
        current_batch = self.move_batches[0]
        if unit_id not in current_batch:
            return {"type": "ERROR", "message": "Not this unit's turn in (C1.313) Order of Precedence."}

        ship = self.units[unit_id]
        if ship.owner != role:
            return {"type": "ERROR", "message": "You do not control that unit."}

        if action == "HET":
            new_facing_str = str(payload.get("new_facing", "")).upper()
            if new_facing_str not in Facing.__members__:
                return {"type": "ERROR", "message": "HET requires a valid 'new_facing' (A-F)."}
            if ship.total_reserve_available < Fraction(5):
                return {
                    "type": "ERROR",
                    "message": f"(C6.0) HET requires 5 Reserve Power (have {ship.total_reserve_available}).",
                }
            self.pending_moves[unit_id] = f"HET:{new_facing_str}"
            if all(uid in self.pending_moves for uid in current_batch):
                self._execute_move_batch(current_batch)
                self.move_batches.pop(0)
                self.pending_moves.clear()
                if not self.move_batches:
                    self._finish_movement_segment()
            return {"type": "ACK", "broadcast": True}

        legal = ship.legal_moves(self.impulse)
        if action not in legal:
            return {
                "type": "ERROR",
                "message": f"Illegal move {action!r}. Legal moves now: {legal} (C3.2/C4.1).",
            }

        dest, _ = self._compute_move_destination(ship, action)
        if self._in_bounds(dest) and self._terrain_at(dest) == "PLANET":
            if self._has_passable_move(ship):
                return {
                    "type": "ERROR",
                    "message": f"(P2.1) Hex {dest.to_sfb()} contains a Planet and cannot be entered.",
                }
            if self._can_escape_planet_collision(ship):
                em_cost = self._emergency_decel_cost(ship)
                return {
                    "type": "ERROR",
                    "message": (
                        f"(P2.1) Hex {dest.to_sfb()} contains a Planet and cannot be entered voluntarily; "
                        f"use HET (5 pwr) or Emergency Deceleration ({em_cost} pwr) to avoid collision."
                    ),
                }

        self.pending_moves[unit_id] = action
        if all(uid in self.pending_moves for uid in current_batch):
            self._execute_move_batch(current_batch)
            self.move_batches.pop(0)
            self.pending_moves.clear()
            if not self.move_batches:
                self._finish_movement_segment()

        return {"type": "ACK", "broadcast": True}

    def _compute_move_destination(self, ship: ShipRuntime, action: str) -> tuple[Hex, Facing]:
        move_step = ship.pos.step_reverse if ship.direction == "REVERSE" else ship.pos.step
        if action == "FORWARD":
            return move_step(ship.facing), ship.facing
        if action == "TURN_LEFT":
            nf = ship.facing.turn_left(1)
            return (ship.pos.step_reverse(nf) if ship.direction == "REVERSE" else ship.pos.step(nf)), nf
        if action == "TURN_RIGHT":
            nf = ship.facing.turn_right(1)
            return (ship.pos.step_reverse(nf) if ship.direction == "REVERSE" else ship.pos.step(nf)), nf
        if action == "SLIP_LEFT":
            return ship.pos.sideslip(ship.facing, "L"), ship.facing
        if action == "SLIP_RIGHT":
            return ship.pos.sideslip(ship.facing, "R"), ship.facing
        raise ValueError(f"Unknown move action: {action}")

    def _execute_move_batch(self, batch: list[str]) -> None:
        prev_positions = {uid: self.units[uid].pos for uid in batch}
        for uid in batch:
            ship = self.units[uid]
            action = self.pending_moves[uid]

            if action.startswith("HET:"):
                new_facing = Facing[action.split(":", 1)[1]]
                ship.spend_reserve_power(Fraction(5))
                raw_roll = self.rng.d6()
                bonus = 2 if not ship.het_bonus_used else 0
                extra_penalty = ship.het_count_this_turn
                ship.het_bonus_used = True
                ship.het_count_this_turn += 1
                mod_roll = raw_roll - bonus + extra_penalty
                breakdown = mod_roll >= ship.breakdown_rating

                ship.facing = new_facing
                ship.hexes_since_turn = 0
                ship.hexes_since_slip = 0
                if breakdown:
                    ship.het_broken_down = True
                    ship.practical_speed = 0
                    ship.erratic_maneuvers = False

                status = (
                    f"BREAKDOWN! (d6={raw_roll}, mod={mod_roll} >= {ship.breakdown_rating}) -> Speed 0"
                    if breakdown
                    else f"SUCCESS (d6={raw_roll}, mod={mod_roll} < {ship.breakdown_rating})"
                )
                self._emit(
                    category="MANEUVER",
                    owner=ship.owner,
                    public_text=f"{ship.name} executes HET to facing {new_facing.name} at {ship.pos.to_sfb()}: {status}",
                    public_data={
                        "unit_id": ship.unit_id,
                        "maneuver": "HET",
                        "facing": new_facing.name,
                        "die_roll": raw_roll,
                        "modified_roll": mod_roll,
                        "breakdown": breakdown,
                    },
                )
                continue

            origin_hex = ship.pos.to_sfb()
            dest, new_facing = self._compute_move_destination(ship, action)
            if not self._in_bounds(dest):
                ship.disengaged = True
                ship.speed = 0
                ship.practical_speed = 0
                ship.self_destruct_tick = None
                self._prune_invalid_tractors()
                self._emit(
                    category="MOVE",
                    owner=ship.owner,
                    public_text=f"{ship.name} disengages by flying off the map edge from {ship.pos.to_sfb()}.",
                    public_data={"unit_id": ship.unit_id, "disengaged": True},
                )
                self._check_game_over()
                continue

            if self._terrain_at(dest) == "PLANET":
                self._resolve_planet_collision(ship, dest)
                continue
            
            self._ship_moved_from[uid] = ship.pos
            ship.pos = dest
            ship.facing = new_facing

            if action == "FORWARD":
                ship.hexes_since_turn += 1
                ship.hexes_since_slip += 1
            elif action in ("TURN_LEFT", "TURN_RIGHT"):
                ship.hexes_since_turn = 1
                ship.hexes_since_slip = 1
            elif action in ("SLIP_LEFT", "SLIP_RIGHT"):
                ship.hexes_since_turn += 1
                ship.hexes_since_slip = 0

            for other in self.units.values():
                if other.unit_id != ship.unit_id and not other.destroyed and other.pos == ship.pos:
                    prev_hex = prev_positions[uid]
                    for f in Facing:
                        if ship.pos.step(f) == prev_hex:
                            self.same_hex_bearings[(other.unit_id, ship.unit_id)] = f
                            self.same_hex_bearings[(ship.unit_id, other.unit_id)] = f.opposite()
                            break

            self._emit(
                category="MOVE",
                owner=ship.owner,
                public_text=f"{ship.name} {action}: {origin_hex} -> {ship.pos.to_sfb()} ({ship.facing.name})",
                public_data={
                    "unit_id": ship.unit_id,
                    "action": action,
                    "from_hex": origin_hex,
                    "to_hex": ship.pos.to_sfb(),
                    "facing": ship.facing.name,
                },
            )

            # Asteroid hazard roll on entering an ASTEROID hex (P2.2)
            if self._terrain_at(ship.pos) == "ASTEROID":
                hazard_roll = self.rng.d6()
                if hazard_roll >= 5:
                    dmg = 4
                    shield_num = 4 if ship.direction == "REVERSE" else 1
                    shield_was_down = self._shield_is_down(ship, shield_num)
                    self._emit(
                        category="DAMAGE",
                        owner=ship.owner,
                        public_text=(
                            f"{ship.name} strikes an asteroid in {ship.pos.to_sfb()} "
                            f"[d6={hazard_roll}] -> {dmg} dmg to S#{shield_num} (P2.2)!"
                        ),
                        public_data={
                            "unit_id": ship.unit_id,
                            "hex": ship.pos.to_sfb(),
                            "die_roll": hazard_roll,
                            "damage": dmg,
                        },
                    )
                    rep = apply_damage_volley(ship, shield_num, dmg, self.rng, self.dac_table)
                    self._emit_damage_event(ship, rep, shield_was_down)
                else:
                    self._emit(
                        category="MOVE",
                        owner=ship.owner,
                        public_text=(
                            f"{ship.name} navigates asteroid hex {ship.pos.to_sfb()} "
                            f"safely [d6={hazard_roll}] (P2.2)."
                        ),
                        public_data={
                            "unit_id": ship.unit_id,
                            "hex": ship.pos.to_sfb(),
                            "die_roll": hazard_roll,
                        },
                    )

            # Check for T-Bomb detonation when entering a mined hex (M2.3)
            for mine in list(self._active_drones()):
                if mine.weapon_type == "TBOMB" and mine.pos == ship.pos:
                    mine.impacted = True
                    mine.destroyed = True
                    shield_num = 4 if ship.direction == "REVERSE" else 1
                    shield_was_down = self._shield_is_down(ship, shield_num)
                    self._emit(
                        category="DRONE_IMPACT",
                        owner=mine.owner,
                        public_text=f"{mine.name} detonates under {ship.name} S#{shield_num} for {mine.warhead} dmg (M2.3)!",
                        public_data={
                            "drone_id": mine.unit_id,
                            "target_id": ship.unit_id,
                            "shield": shield_num,
                            "damage": mine.warhead,
                        },
                    )
                    rep = apply_damage_volley(ship, shield_num, mine.warhead, self.rng, self.dac_table)
                    self._emit_damage_event(ship, rep, shield_was_down)

            # Moving >1 hex away breaks an active Wild Weasel (J3.22)
            if ship.active_weasel_id:
                weasel = self.seeking_weapons.get(ship.active_weasel_id)
                if weasel and not weasel.destroyed and ship.pos.distance_to(weasel.pos) > 1:
                    weasel.destroyed = True
                    self._deactivate_weasel(weasel, "parent ship moved >1 hex away (J3.22)")

        self._prune_invalid_tractors()

    def _finish_movement_segment(self) -> None:
        if self.phase == "GAME_OVER":
            return
        """Execute Step 5 seeking weapon & shuttle movement (C1.313) and resolve impacts."""
        self.phase = "6A_MOVEMENT"
        self._prune_inert_drones()
        self._prune_invalid_tractors()
        self._move_seeking_weapons()
        self._resolve_seeking_impacts()
        self._prune_invalid_tractors()

        if len(self._active_owners()) <= 1:
            self.phase = "GAME_OVER"
            survivors = [u.name for u in self.units.values() if not u.destroyed]
            self._emit(
                category="GAME_OVER",
                public_text=f"Battle concluded. Surviving unit(s): {survivors or ['None']}. Full EAF audit unlocked (B3.5).",
                public_data={"survivors": survivors},
            )
            return

        self._enter_impulse_activity()

    def _plasma_warhead_at_range(self, weapon_type: str, rng_dist: int) -> int:
        for bracket in self.seeking_table[weapon_type]["warhead_by_range"]:
            if rng_dist <= int(bracket["max_range"]):
                return int(bracket["warhead"])
        return 0

    def _plasma_bolt_to_hit(self, weapon_type: str, rng_dist: int) -> int:
        for bracket in self.seeking_table[weapon_type]["bolt_to_hit"]:
            if rng_dist <= int(bracket["max_range"]):
                return int(bracket["max_roll"])
        return 0

    def _prune_inert_drones(self) -> None:
        tick = self.current_tick
        for d in self._active_drones():
            launcher = self.units.get(d.launcher_id)
            target = self._lookup_target(d.target_id) if d.target_id else None
            is_plasma = d.weapon_type in PLASMA_TYPES
            is_static = d.weapon_type in STATIC_COUNTER_TYPES
            reason: str | None = None

            if is_static:
                if tick >= d.expires_at_tick:
                    reason = "endurance exhausted"
                elif d.weapon_type == "SHUTTLE_SUICIDE":
                    if not target or target.destroyed:
                        reason = "target destroyed"
                    elif isinstance(target, ShipRuntime) and target.cloaked:
                        reason = "target cloaked (G13.3)"
            else:
                if is_plasma and d.warhead <= 0:
                    reason = "warhead dissipated"
                elif tick >= d.expires_at_tick:
                    reason = "endurance exhausted"
                elif not target or target.destroyed:
                    reason = "target destroyed"
                elif isinstance(target, ShipRuntime) and target.cloaked:
                    reason = "target cloaked (G13.3)"
                elif not is_plasma and (not launcher or launcher.destroyed or not launcher.sensor_lock_on):
                    reason = "lost guidance control (B3.1 #8)"

            if reason:
                d.destroyed = True
                if d.weapon_type == "WILD_WEASEL":
                    self._deactivate_weasel(d, reason)
                else:
                    self._emit(
                        category="DRONE_INERT",
                        owner=d.owner,
                        public_text=f"{d.name} goes inert ({reason}) and is removed.",
                        public_data={"drone_id": d.unit_id, "reason": reason},
                    )

    def _choose_drone_step(self, d: SeekingWeaponRuntime, target_pos: Hex) -> tuple[str, Hex, Facing]:
        candidates: list[tuple[int, str, Hex, Facing]] = [
            (0, "FORWARD", d.pos.step(d.facing), d.facing),
        ]
        if d.hexes_since_turn >= 1:
            lf = d.facing.turn_left(1)
            rf = d.facing.turn_right(1)
            candidates.append((1, "TURN_LEFT", d.pos.step(lf), lf))
            candidates.append((1, "TURN_RIGHT", d.pos.step(rf), rf))
        if d.hexes_since_slip >= 1:
            candidates.append((2, "SLIP_LEFT", d.pos.sideslip(d.facing, "L"), d.facing))
            candidates.append((2, "SLIP_RIGHT", d.pos.sideslip(d.facing, "R"), d.facing))

        passable = [c for c in candidates if self._in_bounds(c[2]) and self._terrain_at(c[2]) != "PLANET"]
        pool = passable or [c for c in candidates if self._in_bounds(c[2])] or candidates

        def score(item: tuple[int, str, Hex, Facing]) -> tuple[int, int, int]:
            prio, _, dest, nf = item
            return (dest.distance_to(target_pos), dest.step(nf).distance_to(target_pos), prio)

        _, best_action, best_dest, best_facing = min(pool, key=score)
        return best_action, best_dest, best_facing

    def _resolve_seeking_asteroid_hazard(self, d: SeekingWeaponRuntime) -> bool:
        """(P2.2) Resolve asteroid hazard roll when a drone, plasma torpedo, or shuttle enters an ASTEROID hex."""
        if d.destroyed or self._terrain_at(d.pos) != "ASTEROID":
            return d.destroyed

        hazard_roll = self.rng.d6()
        if hazard_roll >= 5:
            dmg = 4
            if d.weapon_type in PLASMA_TYPES:
                d.damage_taken += dmg
                base_wh = self._plasma_warhead_at_range(d.weapon_type, d.hexes_traveled)
                d.warhead = max(0, base_wh - (d.damage_taken // 2))
                if d.warhead <= 0:
                    d.destroyed = True
                    outcome = "DISSIPATED!"
                else:
                    outcome = f"warhead reduced to {d.warhead}"
                self._emit(
                    category="DAMAGE",
                    owner=d.owner,
                    public_text=(
                        f"{d.name} strikes an asteroid in {d.pos.to_sfb()} "
                        f"[d6={hazard_roll}] -> {dmg} dmg ({outcome}) (P2.2)!"
                    ),
                    public_data={
                        "target_id": d.unit_id,
                        "drone_id": d.unit_id,
                        "weapon_type": d.weapon_type,
                        "hex": d.pos.to_sfb(),
                        "die_roll": hazard_roll,
                        "damage": dmg,
                        "warhead_remaining": d.warhead,
                        "target_destroyed": d.destroyed,
                        "cause": "ASTEROID_HAZARD",
                    },
                )
            else:
                d.hp = max(0, d.hp - dmg)
                if d.hp <= 0:
                    d.destroyed = True
                    outcome = "DESTROYED!"
                else:
                    outcome = f"{d.hp}/{d.max_hp} HP remaining"
                self._emit(
                    category="DAMAGE",
                    owner=d.owner,
                    public_text=(
                        f"{d.name} strikes an asteroid in {d.pos.to_sfb()} "
                        f"[d6={hazard_roll}] -> {dmg} dmg ({outcome}) (P2.2)!"
                    ),
                    public_data={
                        "target_id": d.unit_id,
                        "drone_id": d.unit_id,
                        "weapon_type": d.weapon_type,
                        "hex": d.pos.to_sfb(),
                        "die_roll": hazard_roll,
                        "damage": dmg,
                        "hp_remaining": d.hp,
                        "target_destroyed": d.destroyed,
                        "cause": "ASTEROID_HAZARD",
                    },
                )
        else:
            self._emit(
                category="MOVE",
                owner=d.owner,
                public_text=(
                    f"{d.name} navigates asteroid hex {d.pos.to_sfb()} "
                    f"safely [d6={hazard_roll}] (P2.2)."
                ),
                public_data={
                    "drone_id": d.unit_id,
                    "weapon_type": d.weapon_type,
                    "hex": d.pos.to_sfb(),
                    "die_roll": hazard_roll,
                    "cause": "ASTEROID_HAZARD",
                },
            )
        return d.destroyed
    
    def _move_seeking_weapons(self) -> None:
        for d in self._active_drones():
            if d.tractored_by_id is not None or d.speed <= 0:
                continue
            if not will_move_on_impulse(d.speed, self.impulse):
                continue

            if d.weapon_type == "SHUTTLE_ADMIN":
                dest = d.pos.step(d.facing)
                if not self._in_bounds(dest) or self._terrain_at(dest) == "PLANET":
                    continue
                origin_hex = d.pos.to_sfb()
                d.moved_this_impulse_from = d.pos
                d.pos = dest
                d.hexes_traveled += 1
                self._emit(
                    category="DRONE_MOVE",
                    owner=d.owner,
                    public_text=f"{d.name} FORWARD: {origin_hex} -> {d.pos.to_sfb()} ({d.facing.name})",
                    public_data={
                        "drone_id": d.unit_id,
                        "action": "FORWARD",
                        "from_hex": origin_hex,
                        "to_hex": d.pos.to_sfb(),
                        "facing": d.facing.name,
                    },
                )
                self._resolve_seeking_asteroid_hazard(d)
                continue

            target = self._lookup_target(d.target_id)
            if not target or target.destroyed or d.pos == target.pos:
                continue

            origin_hex = d.pos.to_sfb()
            action, dest, new_facing = self._choose_drone_step(d, target.pos)
            if self._terrain_at(dest) == "PLANET":
                continue
            d.moved_this_impulse_from = d.pos
            d.pos = dest
            d.facing = new_facing
            d.hexes_traveled += 1

            if action == "FORWARD":
                d.hexes_since_turn += 1
                d.hexes_since_slip += 1
            elif action in ("TURN_LEFT", "TURN_RIGHT"):
                d.hexes_since_turn = 1
                d.hexes_since_slip = 1
            else:
                d.hexes_since_turn += 1
                d.hexes_since_slip = 0

            if d.weapon_type in PLASMA_TYPES:
                base_wh = self._plasma_warhead_at_range(d.weapon_type, d.hexes_traveled)
                d.warhead = max(0, base_wh - (d.damage_taken // 2))
                if d.warhead <= 0:
                    d.destroyed = True
                    self._emit(
                        category="DRONE_INERT",
                        owner=d.owner,
                        public_text=f"{d.name} dissipates after {d.hexes_traveled} hexes.",
                        public_data={"drone_id": d.unit_id, "reason": "dissipated"},
                    )
                    continue

            self._emit(
                category="DRONE_MOVE",
                owner=d.owner,
                public_text=f"{d.name} {action}: {origin_hex} -> {d.pos.to_sfb()} ({d.facing.name})",
                public_data={
                    "drone_id": d.unit_id,
                    "action": action,
                    "from_hex": origin_hex,
                    "to_hex": d.pos.to_sfb(),
                    "facing": d.facing.name,
                },
            )
            self._resolve_seeking_asteroid_hazard(d)

    def _drone_impact_shield(self, d: SeekingWeaponRuntime, target: ShipRuntime) -> int:
        if d.moved_this_impulse_from is not None and d.moved_this_impulse_from != target.pos:
            for f in Facing:
                if target.pos.step(f) == d.moved_this_impulse_from:
                    return ((int(f) - int(target.facing)) % 6) + 1

        ship_prev = self._ship_moved_from.get(target.unit_id)
        if ship_prev is not None and ship_prev != target.pos:
            for f in Facing:
                if ship_prev.step(f) == target.pos:
                    return ((int(f) - int(target.facing)) % 6) + 1

        bearing = self.same_hex_bearings.get((target.unit_id, d.launcher_id), target.facing)
        return ((int(bearing) - int(target.facing)) % 6) + 1

    def _resolve_seeking_impacts(self) -> None:
        ship_volleys: dict[tuple[str, int], int] = defaultdict(int)
        weasel_volleys: dict[str, int] = defaultdict(int)

        for d in self._active_drones():
            if d.tractored_by_id is not None or d.warhead <= 0 or not d.target_id:
                continue
            target = self._lookup_target(d.target_id)
            if not target or target.destroyed or d.pos != target.pos:
                continue

            if d.is_pseudo:
                d.impacted = True
                d.destroyed = True
                self._emit(
                    category="DRONE_IMPACT",
                    owner=d.owner,
                    public_text=f"{d.name} impacts {target.name} and dissipates harmlessly — PSEUDO-PLASMA (FP7.0)!",
                    public_data={"drone_id": d.unit_id, "target_id": target.unit_id, "is_pseudo": True, "damage": 0},
                )
                continue

            if isinstance(target, SeekingWeaponRuntime):
                d.impacted = True
                d.destroyed = True
                weasel_volleys[target.unit_id] += d.warhead
                self._emit(
                    category="DRONE_IMPACT",
                    owner=d.owner,
                    public_text=f"{d.name} impacts decoy {target.name} for {d.warhead} dmg (J3.2)!",
                    public_data={
                        "drone_id": d.unit_id,
                        "target_id": target.unit_id,
                        "damage": d.warhead,
                    },
                )
            else:
                shield_num = self._drone_impact_shield(d, target)
                d.impacted = True
                d.destroyed = True
                ship_volleys[(target.unit_id, shield_num)] += d.warhead

                self._emit(
                    category="DRONE_IMPACT",
                    owner=d.owner,
                    public_text=f"{d.name} impacts {target.name} S#{shield_num} for {d.warhead} dmg!",
                    public_data={
                        "drone_id": d.unit_id,
                        "target_id": target.unit_id,
                        "shield": shield_num,
                        "damage": d.warhead,
                    },
                )

        for weasel_id, total_dmg in weasel_volleys.items():
            weasel = self.seeking_weapons[weasel_id]
            weasel.hp = max(0, weasel.hp - total_dmg)
            if weasel.hp <= 0:
                weasel.destroyed = True
                self._deactivate_weasel(weasel, "destroyed absorbing seeking weapon impact")

        for (target_id, shield_num), total_dmg in ship_volleys.items():
            target = self.units[target_id]
            shield_was_down = self._shield_is_down(target, shield_num)
            rep = apply_damage_volley(target, shield_num, total_dmg, self.rng, self.dac_table)
            self._emit_damage_event(target, rep, shield_was_down)

    # ------------------------------------------------------------------
    # Phase 6B: Impulse Activity Segment — Seeking Weapon Launches (B2.3 #6B)
    # ------------------------------------------------------------------
    def _enter_impulse_activity(self) -> None:
        if not self.enable_seeking_weapons:
            self._enter_direct_fire()
            return

        self.phase = "6B_IMPULSE_ACTIVITY"
        self.pending_activity.clear()
        tick = self.current_tick

        for owner in self._active_owners():
            if not any(u.ready_drone_racks(tick) for u in self._units_for_owner(owner)):
                self.pending_activity[owner] = []

        if self._active_owners().issubset(self.pending_activity.keys()):
            self.pending_activity.clear()
            self._enter_direct_fire()

    def commit_impulse_activity(self, role: Owner, payload: dict[str, Any]) -> dict[str, Any]:
        
        if self.phase != "6B_IMPULSE_ACTIVITY":
            return {"type": "ERROR", "message": f"Cannot commit 6B activity during {self.phase}."}
        owned = self._units_for_owner(role)
        if not owned:
            return {"type": "ERROR", "message": "No active ship for this role."}

        launches = payload.get("launches", [])
        err = self._validate_drone_launches(role, launches)
        if err:
            return {"type": "ERROR", "message": err}

        self.pending_activity[role] = launches

        if launches:
            summary = ", ".join(f"{l['rack_id']}->{l['target_id']}" for l in launches)
            priv_text = f"{role} locked 6B launches: {summary}"
        else:
            priv_text = f"{role} locked 6B PASS."

        self._emit(
            category="ACTIVITY_LOCK",
            owner=role,
            public_text=f"{role} locked 6B activity.",
            public_data={"owner": role, "locked": True},
            private_text=priv_text,
            private_data={"owner": role, "launches": list(launches)},
        )

        if self._active_owners().issubset(self.pending_activity.keys()):
            self._resolve_impulse_activity()
        return {"type": "ACK", "broadcast": True}

    def _validate_drone_launches(self, role: Owner, launches: list[dict[str, Any]]) -> str | None:
        if not launches:
            return None

        seen: set[str] = set()
        tick = self.current_tick

        for item in launches:
            rid = item.get("rack_id", "")
            tid = item.get("target_id", "")
            uid = item.get("unit_id")
            key = f"{uid or ''}::{rid}"
            if key in seen:
                return f"Duplicate launch order for launcher {rid}."
            seen.add(key)

            resolved = self._resolve_owner_weapon(role, rid, uid)
            if not resolved:
                return f"Unknown seeking launcher {rid!r}."
            ship, rack = resolved
            if ship.cloaked:
                return f"(G13.33) {ship.name} cannot launch seeking weapons while cloaked."
            if not ship.sensor_lock_on:
                return "(B3.1 #8) Fire control is inactive; cannot launch seeking weapons."
            if rack.destroyed:
                return f"Launcher {rid} is destroyed."
            if rack.fired_this_turn:
                return f"(A4.3) Launcher {rid} already launched this turn."
            if tick < rack.next_fireable_tick:
                wait = rack.next_fireable_tick - tick
                return f"(A4.3) Launcher {rid} is on 8-impulse launch cooldown ({wait} imp left)."

            if rack.weapon_type.upper().startswith("DRONE"):
                limit = self._drone_control_limit(ship)
                if len(self._active_controlled_drones(ship)) >= limit:
                    return f"(G2.0) {ship.name} is at its drone control limit ({limit})."

            target = self.units.get(tid)
            if not target or target.destroyed or target.owner == role:
                return f"Invalid target {tid!r}."
            if target.cloaked:
                return f"(G13.3) Cannot launch seeking weapons at cloaked target {target.name}."

            if rack.weapon_type in SEEKING_LAUNCHER_TYPES:
                if rack.ammo_remaining <= 0:
                    return f"Drone rack {rid} has no drones remaining."
            elif rack.weapon_type in PLASMA_TYPES:
                is_pseudo = bool(item.get("pseudo", False))
                if not is_pseudo and not rack.armed:
                    return f"({rack.weapon_type}) Launcher {rid} is not fully armed yet."
                if not in_firing_arc(ship.pos, ship.facing, target.pos, rack.arcs):
                    return f"(FP0.0) Target {target.name} is outside {rid}'s launch arc."
            else:
                return f"Weapon {rid!r} cannot launch seeking weapons."
        return None

    def _resolve_impulse_activity(self) -> None:
        tick = self.current_tick

        for owner in sorted(self.pending_activity.keys()):
            for item in self.pending_activity[owner]:
                resolved = self._resolve_owner_weapon(owner, item["rack_id"], item.get("unit_id"))
                if not resolved:
                    continue
                ship, rack = resolved
                target = self.units[item["target_id"]]
                actual_target_id = target.active_weasel_id or target.unit_id

                drone_id = f"drone_{self._next_drone_num}"
                self._next_drone_num += 1
                facing = self._best_initial_facing(ship.pos, target.pos, ship.facing)

                if rack.weapon_type in PLASMA_TYPES:
                    is_pseudo = bool(item.get("pseudo", False))
                    pspec = self.seeking_table[rack.weapon_type]
                    if not is_pseudo:
                        rack.clear_charge()
                    rack.fired_this_turn = True
                    rack.next_fireable_tick = tick + 8

                    warhead = self._plasma_warhead_at_range(rack.weapon_type, 0)
                    torp = SeekingWeaponRuntime(
                        unit_id=drone_id,
                        name=f"{ship.name} {rack.weapon_type}",
                        owner=ship.owner,
                        color=ship.color,
                        launcher_id=ship.unit_id,
                        target_id=actual_target_id,
                        weapon_type=rack.weapon_type,
                        pos=ship.pos,
                        facing=facing,
                        speed=int(pspec["speed"]),
                        hp=999,
                        max_hp=999,
                        warhead=warhead,
                        is_pseudo=is_pseudo,
                        launch_tick=tick,
                        expires_at_tick=tick + 96,
                    )
                    self.seeking_weapons[drone_id] = torp

                    self._emit(
                        category="DRONE_LAUNCH",
                        owner=ship.owner,
                        public_text=(
                            f"{ship.name} launches {torp.name} from {rack.weapon_id} at {target.name} "
                            f"from {ship.pos.to_sfb()} (Spd {torp.speed}, {torp.warhead}dmg)"
                        ),
                        public_data={
                            "drone_id": torp.unit_id,
                            "launcher_id": ship.unit_id,
                            "rack_id": rack.weapon_id,
                            "target_id": actual_target_id,
                            "weapon_type": rack.weapon_type,
                            "hex": ship.pos.to_sfb(),
                            "speed": torp.speed,
                            "warhead": torp.warhead,
                        },
                        private_text=(
                            f"{ship.name} launches PSEUDO {torp.name} from {rack.weapon_id} at {target.name} "
                            f"from {ship.pos.to_sfb()} (FP7.0)"
                        ) if is_pseudo else None,
                        private_data={
                            "drone_id": torp.unit_id,
                            "is_pseudo": True,
                        } if is_pseudo else None,
                    )
                else:
                    spec = self.seeking_table["DRONE"]
                    rack.ammo_remaining -= 1
                    rack.fired_this_turn = True
                    rack.next_fireable_tick = tick + int(spec["launch_cooldown_impulses"])

                    drone = SeekingWeaponRuntime(
                        unit_id=drone_id,
                        name=f"{ship.name} D{drone_id.split('_')[1]}",
                        owner=ship.owner,
                        color=ship.color,
                        launcher_id=ship.unit_id,
                        target_id=actual_target_id,
                        weapon_type="DRONE",
                        pos=ship.pos,
                        facing=facing,
                        speed=int(spec["speed"]),
                        hp=int(spec["hp"]),
                        max_hp=int(spec["hp"]),
                        warhead=int(spec["warhead"]),
                        launch_tick=tick,
                        expires_at_tick=tick + int(spec["endurance_impulses"]),
                    )
                    self.seeking_weapons[drone_id] = drone

                    self._emit(
                        category="DRONE_LAUNCH",
                        owner=ship.owner,
                        public_text=(
                            f"{ship.name} launches {drone.name} from {rack.weapon_id} at {target.name} "
                            f"from {ship.pos.to_sfb()} (Spd {drone.speed})"
                        ),
                        public_data={
                            "drone_id": drone.unit_id,
                            "launcher_id": ship.unit_id,
                            "rack_id": rack.weapon_id,
                            "target_id": actual_target_id,
                            "weapon_type": "DRONE",
                            "hex": ship.pos.to_sfb(),
                            "speed": drone.speed,
                        },
                    )

        self.pending_activity.clear()
        self._enter_direct_fire()

    # ------------------------------------------------------------------
    # Phase 6D: Direct-Fire, Tactical Commands, Maneuvers (C8/C10/C12)
    # ------------------------------------------------------------------
    def _enter_direct_fire(self) -> None:
        self.phase = "6D_DIRECT_FIRE"
        self.pending_fire.clear()

        active = list(self._active_owners())
        for owner in active:
            threshold = self.auto_pass_above_range.get(owner)
            if threshold is None:
                continue
            owned = self._units_for_owner(owner)
            if not owned:
                continue
            enemy_positions = [
                o.pos for o in self.units.values() if o.owner != owner and not o.destroyed
            ] + [
                d.pos for d in self._active_drones() if d.owner != owner
            ]
            min_enemy_dist = min(
                (u.pos.distance_to(p) for u in owned for p in enemy_positions),
                default=999,
            )
            if min_enemy_dist > threshold:
                self.pending_fire[owner] = []

        if self._active_owners().issubset(self.pending_fire.keys()):
            self._resolve_direct_fire()

    def set_auto_pass(self, role: Owner, max_range: int | None) -> dict[str, Any]:
        self.auto_pass_above_range[role] = max_range
        if self.phase == "6D_DIRECT_FIRE":
            self._enter_direct_fire()
        return {"type": "ACK", "broadcast": True}

    def declare_emergency_decel(self, role: Owner, payload: dict[str, Any]) -> dict[str, Any]:
        """(C8.0) Spend Reserve Power to immediately drop speed to 0."""
        if self.phase not in ("6A_MOVEMENT", "6B_IMPULSE_ACTIVITY", "6D_DIRECT_FIRE"):
            return {"type": "ERROR", "message": f"Cannot declare Emergency Deceleration during {self.phase}."}

        uid = payload.get("unit_id")
        owned = self._units_for_owner(role)
        ship = next((u for u in owned if u.unit_id == uid), owned[0] if owned else None)
        if not ship:
            return {"type": "ERROR", "message": "No active ship for this role."}
        if ship.practical_speed == 0:
            return {"type": "ERROR", "message": f"{ship.name} is already at Speed 0."}

        cost = self._emergency_decel_cost(ship)
        if not ship.spend_reserve_power(cost):
            return {
                "type": "ERROR",
                "message": f"(C8.0) Emergency Deceleration requires {cost} Reserve Power (have {ship.total_reserve_available}).",
            }

        old_speed = ship.practical_speed
        ship.practical_speed = 0
        ship.em_decel_active = True
        ship.erratic_maneuvers = False
        ship.hexes_since_turn = 0
        ship.hexes_since_slip = 0

        self._emit(
            category="MANEUVER",
            owner=ship.owner,
            public_text=f"{ship.name} executes Emergency Deceleration ({cost} power): Speed {old_speed} -> 0.",
            public_data={"unit_id": ship.unit_id, "maneuver": "EMERGENCY_DECEL", "cost": str(cost)},
        )
        self._remove_unit_from_move_batches(ship.unit_id)
        return {"type": "ACK", "broadcast": True}

    def declare_erratic_maneuver(self, role: Owner, payload: dict[str, Any]) -> dict[str, Any]:
        """(C10.0) Engage or cancel Erratic Maneuvers (+1 defensive shift, +1 offensive penalty)."""
        if self.phase not in ("6A_MOVEMENT", "6B_IMPULSE_ACTIVITY", "6D_DIRECT_FIRE"):
            return {"type": "ERROR", "message": f"Cannot declare Erratic Maneuvers during {self.phase}."}

        uid = payload.get("unit_id")
        owned = self._units_for_owner(role)
        ship = next((u for u in owned if u.unit_id == uid), owned[0] if owned else None)
        if not ship:
            return {"type": "ERROR", "message": "No active ship for this role."}

        active = bool(payload.get("active", True))
        if not active:
            if not ship.erratic_maneuvers:
                return {"type": "ERROR", "message": f"{ship.name} is not currently performing Erratic Maneuvers."}
            ship.erratic_maneuvers = False
            self._emit(
                category="MANEUVER",
                owner=ship.owner,
                public_text=f"{ship.name} cancels Erratic Maneuvers (C10.0).",
                public_data={"unit_id": ship.unit_id, "maneuver": "ERRATIC_MANEUVER", "active": False},
            )
            return {"type": "ACK", "broadcast": True}

        if ship.erratic_maneuvers:
            return {"type": "ERROR", "message": f"{ship.name} is already performing Erratic Maneuvers."}
        if ship.practical_speed <= 0:
            return {"type": "ERROR", "message": f"(C10.1) {ship.name} must be moving (Speed > 0) for Erratic Maneuvers."}
        if ship.cloaked:
            return {"type": "ERROR", "message": f"(G13.33) {ship.name} cannot perform Erratic Maneuvers while cloaked."}
        if ship.tractored_by_id is not None:
            return {"type": "ERROR", "message": f"(C10.1) {ship.name} cannot perform Erratic Maneuvers while tractored."}

        cost = ship.move_cost * 4
        if not ship.spend_reserve_power(cost):
            return {
                "type": "ERROR",
                "message": f"(C10.1) Erratic Maneuvers require {cost} Reserve Power (have {ship.total_reserve_available}).",
            }

        ship.erratic_maneuvers = True
        self._emit(
            category="MANEUVER",
            owner=ship.owner,
            public_text=f"{ship.name} engages Erratic Maneuvers ({cost} power): +1 def / +1 off shift (C10.0).",
            public_data={"unit_id": ship.unit_id, "maneuver": "ERRATIC_MANEUVER", "active": True, "cost": str(cost)},
        )
        return {"type": "ACK", "broadcast": True}

    def change_speed(self, role: Owner, payload: dict[str, Any]) -> dict[str, Any]:
        """(C12.0) Mid-turn speed change (+/- 10 max, once per turn; accel costs Reserve Power)."""
        if self.phase not in ("6A_MOVEMENT", "6B_IMPULSE_ACTIVITY", "6D_DIRECT_FIRE"):
            return {"type": "ERROR", "message": f"Cannot change speed during {self.phase}."}

        uid = payload.get("unit_id")
        owned = self._units_for_owner(role)
        ship = next((u for u in owned if u.unit_id == uid), owned[0] if owned else None)
        if not ship:
            return {"type": "ERROR", "message": "No active ship for this role."}
        if ship.mid_turn_speed_changed:
            return {"type": "ERROR", "message": f"(C12.1) {ship.name} already performed a mid-turn speed change this turn."}
        if ship.em_decel_active:
            return {"type": "ERROR", "message": f"(C8.0) {ship.name} cannot change speed after Emergency Deceleration."}
        if ship.tractored_by_id is not None:
            return {"type": "ERROR", "message": f"(G7.2) {ship.name} cannot change speed while tractored."}

        try:
            new_speed = int(payload.get("new_speed", -1))
        except (TypeError, ValueError):
            return {"type": "ERROR", "message": "Invalid 'new_speed' value."}

        if new_speed < 0 or new_speed > 31:
            return {"type": "ERROR", "message": f"(C12.0) Speed must be between 0 and 31 (got {new_speed})."}
        if ship.active_weasel_id is not None and new_speed > 4:
            return {"type": "ERROR", "message": "(J3.2) Speed cannot exceed 4 while a Wild Weasel is active."}

        delta = new_speed - ship.practical_speed
        if delta == 0:
            return {"type": "ERROR", "message": f"{ship.name} is already at Speed {new_speed}."}
        if abs(delta) > 10:
            return {
                "type": "ERROR",
                "message": f"(C12.2) Mid-turn speed change is limited to +/- 10 (requested {delta:+d}).",
            }

        cost = Fraction(0)
        if delta > 0:
            cost = Fraction(delta) * ship.move_cost
            if not ship.spend_reserve_power(cost):
                return {
                    "type": "ERROR",
                    "message": f"(C12.2) Accelerating by +{delta} requires {cost} Reserve Power (have {ship.total_reserve_available}).",
                }

        old_speed = ship.practical_speed
        ship.practical_speed = new_speed
        ship.mid_turn_speed_changed = True
        if new_speed == 0:
            ship.erratic_maneuvers = False
            ship.hexes_since_turn = 0
            ship.hexes_since_slip = 0

        cost_note = f" ({cost} power)" if cost > 0 else " (free)"
        self._emit(
            category="MANEUVER",
            owner=ship.owner,
            public_text=f"{ship.name} changes speed mid-turn: Speed {old_speed} -> {new_speed}{cost_note} (C12.0).",
            public_data={
                "unit_id": ship.unit_id,
                "maneuver": "CHANGE_SPEED",
                "old_speed": old_speed,
                "new_speed": new_speed,
                "cost": str(cost),
            },
        )
        if not will_move_on_impulse(ship.practical_speed, self.impulse):
            self._remove_unit_from_move_batches(ship.unit_id)
        return {"type": "ACK", "broadcast": True}

    def decloak(self, role: Owner, payload: dict[str, Any]) -> dict[str, Any]:
        """(G13.2) Drop cloaking device immediately to bring weapons and shields online."""
        if self.phase not in ("6A_MOVEMENT", "6B_IMPULSE_ACTIVITY", "6D_DIRECT_FIRE"):
            return {"type": "ERROR", "message": f"Cannot decloak during {self.phase}."}

        uid = payload.get("unit_id")
        owned = self._units_for_owner(role)
        ship = next((u for u in owned if u.unit_id == uid), owned[0] if owned else None)
        if not ship:
            return {"type": "ERROR", "message": "No active ship for this role."}
        if not ship.cloaked:
            return {"type": "ERROR", "message": f"{ship.name} is not currently cloaked."}

        ship.cloaked = False
        ship.shield_level = "FULL"
        self._emit(
            category="MANEUVER",
            owner=ship.owner,
            public_text=f"{ship.name} decloaks (G13.2)! Weapons and shields are back online.",
            public_data={"unit_id": ship.unit_id, "maneuver": "DECLOAK"},
        )
        return {"type": "ACK", "broadcast": True}

    def drop_shield(self, role: Owner, payload: dict[str, Any]) -> dict[str, Any]:
        """(D3.5) Voluntarily drop (or raise) a specific shield facing 1-6."""
        if self.phase == "GAME_OVER":
            return {"type": "ERROR", "message": "Match is already over."}

        uid = payload.get("unit_id")
        owned = self._units_for_owner(role)
        ship = next((u for u in owned if u.unit_id == uid), owned[0] if owned else None)
        if not ship:
            return {"type": "ERROR", "message": "No active ship for this role."}

        try:
            shield_num = int(payload.get("shield", 0))
        except (TypeError, ValueError):
            shield_num = 0
        if shield_num not in (1, 2, 3, 4, 5, 6):
            return {"type": "ERROR", "message": "Shield must be an integer 1..6."}

        drop = bool(payload.get("drop", True))
        if drop:
            ship.dropped_shields.add(shield_num)
            verb = "drops"
        else:
            ship.dropped_shields.discard(shield_num)
            verb = "raises"

        self._emit(
            category="SHIELD",
            owner=ship.owner,
            public_text=f"{ship.name} voluntarily {verb} Shield #{shield_num} (D3.5).",
            public_data={"unit_id": ship.unit_id, "shield": shield_num, "dropped": drop},
        )
        return {"type": "ACK", "broadcast": True}

    def submit_probe(self, role: Owner, payload: dict[str, Any]) -> dict[str, Any]:
        """(G5.0) Launch an Information Probe (G5.2) or Weapon Probe (G5.3)."""
        if self.phase == "GAME_OVER":
            return {"type": "ERROR", "message": "Game is already over."}

        unit_id = str(payload.get("unit_id", ""))
        mode = str(payload.get("mode", "INFO")).upper()
        target_id = str(payload.get("target_id", ""))

        ship = self.units.get(unit_id)
        if not ship or ship.owner != role or not self._is_ship_on_board(ship):
            return {"type": "ERROR", "message": "Invalid or inactive launching ship."}
        if ship.probe_fired_this_turn:
            return {"type": "ERROR", "message": "(G5.0) Probe launcher already fired this turn."}
        if ship.probes_remaining <= 0:
            return {"type": "ERROR", "message": "(G5.0) No probes remaining."}
        if mode not in {"INFO", "WEAPON"}:
            return {"type": "ERROR", "message": f"(G5.0) Invalid probe mode {mode!r}."}

        # Resolve target (ship or seeking weapon)
        target_ship = self.units.get(target_id)
        target_sw = self.seeking_weapons.get(target_id)
        if target_ship and self._is_ship_on_board(target_ship):
            target_pos = target_ship.pos
            target_name = target_ship.name
        elif target_sw and not target_sw.destroyed and mode == "INFO":
            target_pos = target_sw.pos
            target_name = target_sw.weapon_id
        else:
            return {"type": "ERROR", "message": "(G5.0) Invalid probe target."}

        dist = ship.pos.distance_to(target_pos)
        max_range = 20 if mode == "INFO" else 5
        if dist > max_range:
            return {"type": "ERROR", "message": f"(G5.0) Target out of range ({dist} > {max_range})."}

        power_cost = Fraction(1) if mode == "INFO" else Fraction(2)
        if ship.total_reserve_available < power_cost:
            return {
                "type": "ERROR",
                "message": f"(G5.0) {mode} probe requires {power_cost} Reserve Power (have {ship.total_reserve_available}).",
            }

        ship.spend_reserve_power(power_cost)
        ship.probes_remaining -= 1
        ship.probe_fired_this_turn = True

        if mode == "INFO":
            if target_sw:
                target_sw.identified_by.add(role)
                reveal = "PSEUDO-PLASMA" if getattr(target_sw, "is_pseudo", False) else target_sw.weapon_type
                self._emit(
                    category="SYSTEM",
                    owner=role,
                    public_text=f"(G5.2) {ship.name} launches an Info Probe at {target_name} (range {dist}).",
                    private_text=f"(G5.2) Probe scan of {target_name}: {reveal}.",
                    public_data={"unit_id": ship.unit_id, "target_id": target_id, "mode": "INFO"},
                )
            else:
                self._emit(
                    category="SYSTEM",
                    owner=role,
                    public_text=f"(G5.2) {ship.name} launches an Info Probe at {target_name} (range {dist}).",
                    private_text=(
                        f"(G5.2) Probe scan of {target_name}: Speed {target_ship.practical_speed}, "
                        f"Shields {target_ship.shields}, Cloak={'ON' if getattr(target_ship, 'cloaked', False) else 'OFF'}."
                    ),
                    public_data={"unit_id": ship.unit_id, "target_id": target_id, "mode": "INFO"},
                )
            return {"type": "ACK", "broadcast": True}

        # Weapon Probe (G5.3)
        to_hit = 4 if dist <= 1 else (3 if dist <= 3 else 2)
        roll = self.rng.d6()
        hit = roll <= to_hit
        if hit:
            shield_num = self._resolve_target_shield(ship, target_ship)
            shield_was_down = target_ship.shields[shield_num] <= 0
            rep = apply_damage_volley(target_ship, shield_num, 8, self.rng, self.dac_table)
            self._emit_damage_event(target_ship, rep, shield_was_down)
            self._check_game_over()

        self._emit(
            category="FIRE",
            owner=role,
            public_text=(
                f"(G5.3) {ship.name} fires a Weapon Probe at {target_name} (range {dist}, "
                f"need <= {to_hit}, rolled {roll}): {'HIT for 8 damage!' if hit else 'MISS.'}"
            ),
            public_data={"unit_id": ship.unit_id, "target_id": target_id, "mode": "WEAPON", "roll": roll, "hit": hit},
        )
        return {"type": "ACK", "broadcast": True}

    def hit_and_run(self, role: Owner, payload: dict[str, Any]) -> dict[str, Any]:
        """(G8.0 / D7.8) Beam a boarding party through down shields (Range <= 5) to sabotage a system."""
        if self.phase not in ("6A_MOVEMENT", "6B_IMPULSE_ACTIVITY", "6D_DIRECT_FIRE"):
            return {"type": "ERROR", "message": f"Cannot launch Hit-and-Run raid during {self.phase}."}

        uid = payload.get("unit_id")
        owned = self._units_for_owner(role)
        ship = next((u for u in owned if u.unit_id == uid), owned[0] if owned else None)
        if not ship:
            return {"type": "ERROR", "message": "No active ship for this role."}
        if ship.cloaked:
            return {"type": "ERROR", "message": f"(G13.33) {ship.name} cannot use transporters while cloaked."}
        if not ship.sensor_lock_on:
            return {"type": "ERROR", "message": "(G8.0) Fire control is inactive; cannot transport."}

        trans_boxes = ship.systems.get("transporters", 0)
        if trans_boxes <= 0 or ship.transporters_used_this_turn >= trans_boxes:
            return {"type": "ERROR", "message": f"(G8.0) {ship.name} has no available transporters this turn."}
        if ship.boarding_parties <= 0:
            return {"type": "ERROR", "message": f"(D7.8) {ship.name} has no boarding parties remaining."}

        tid = str(payload.get("target_id", "")).strip()
        target = self.units.get(tid)
        if not target or target.destroyed or target.owner == role:
            return {"type": "ERROR", "message": f"Invalid Hit-and-Run target {tid!r}."}
        if target.cloaked:
            return {"type": "ERROR", "message": f"(G13.3) Cannot transport onto cloaked target {target.name}."}

        dist = ship.pos.distance_to(target.pos)
        if dist > 5:
            return {"type": "ERROR", "message": f"(G8.2) Transporter max range is 5 (target at range {dist})."}

        shooter_sh = self._resolve_target_shield(target, ship)
        target_sh = self._resolve_target_shield(ship, target)
        if not self._shield_is_down(ship, shooter_sh):
            return {"type": "ERROR", "message": f"(G8.2) Your facing Shield #{shooter_sh} must be down/dropped to transport."}
        if not self._shield_is_down(target, target_sh):
            return {"type": "ERROR", "message": f"(G8.2) Target {target.name}'s facing Shield #{target_sh} is still up."}

        target_sys = str(payload.get("target_system", "")).strip()
        if not target_sys:
            return {"type": "ERROR", "message": "Missing 'target_system' for Hit-and-Run raid."}

        if target_sys.startswith("weapon:"):
            wid = target_sys.split(":", 1)[1]
            wpn = next((w for w in target.weapons if w.weapon_id == wid and not w.destroyed), None)
            if not wpn:
                return {"type": "ERROR", "message": f"Target weapon {wid!r} is not intact."}
        elif target_sys in target.warp_engines:
            if target.warp_engines[target_sys] <= 0:
                return {"type": "ERROR", "message": f"Target {target_sys} has no intact boxes."}
        elif target_sys == "impulse":
            if target.impulse_boxes <= 0:
                return {"type": "ERROR", "message": "Target impulse has no intact boxes."}
        elif target_sys == "reactors":
            if target.reactor_boxes <= 0:
                return {"type": "ERROR", "message": "Target reactors has no intact boxes."}
        elif target_sys == "batteries":
            if target.battery_boxes <= 0:
                return {"type": "ERROR", "message": "Target batteries has no intact boxes."}
        elif target.systems.get(target_sys, 0) <= 0:
            return {"type": "ERROR", "message": f"Target system {target_sys!r} has no intact boxes."}

        ship.transporters_used_this_turn += 1
        roll = self.rng.d6()

        if roll <= 2:
            if target_sys.startswith("weapon:"):
                wid = target_sys.split(":", 1)[1]
                wpn = next(w for w in target.weapons if w.weapon_id == wid)
                wpn.destroyed = True
                wpn.clear_charge()
                if wpn.weapon_type in PHASER_TYPES:
                    target.capacitor_energy = min(target.capacitor_energy, target.max_capacitor)
            else:
                target.destroy_dac_box(target_sys)
            outcome = f"SUCCESS! Destroyed 1 {target_sys} box"
            success = True
            party_lost = False
        elif roll <= 4:
            outcome = "REPELLED (party returned)"
            success = False
            party_lost = False
        else:
            ship.boarding_parties -= 1
            outcome = "REPELLED (1 boarding party lost)"
            success = False
            party_lost = True

        self._emit(
            category="TRANSPORTER",
            owner=ship.owner,
            public_text=(
                f"{ship.name} launches Hit-and-Run raid on {target.name} ({target_sys}) "
                f"[R{dist}, d6={roll}] -> {outcome} (D7.8)."
            ),
            public_data={
                "unit_id": ship.unit_id,
                "target_id": target.unit_id,
                "target_system": target_sys,
                "range": dist,
                "die_roll": roll,
                "success": success,
                "party_lost": party_lost,
            },
        )
        return {"type": "ACK", "broadcast": True}

    def send_boarding_party(self, role: Owner, payload: dict[str, Any]) -> dict[str, Any]:
        """(D7.0) Beam boarding parties onto an enemy ship via transporters."""
        if self.phase not in ("6B_IMPULSE_ACTIVITY", "6D_DIRECT_FIRE"):
            return {"type": "ERROR", "message": f"(D7.0) Cannot beam boarding parties during {self.phase}."}

        uid = payload.get("unit_id")
        tid = payload.get("target_id")
        count = int(payload.get("count", 1))

        if count <= 0:
            return {"type": "ERROR", "message": "(D7.0) Boarding party count must be at least 1."}

        owned = self._units_for_owner(role)
        ship = next((u for u in owned if u.unit_id == uid), owned[0] if owned else None)
        if not ship or ship.destroyed:
            return {"type": "ERROR", "message": "No active ship for this role."}
        if ship.cloaked:
            return {"type": "ERROR", "message": f"(G13.33) {ship.name} cannot use transporters while cloaked."}
        if not ship.sensor_lock_on:
            return {"type": "ERROR", "message": "(D7.0) Fire control must be active to beam boarding parties."}

        target = self.units.get(tid)
        if not target or target.destroyed or target.owner == role:
            return {"type": "ERROR", "message": f"Invalid boarding target: {tid!r}."}
        if target.cloaked:
            return {"type": "ERROR", "message": f"(G13.3) Cannot beam boarding parties onto cloaked target {target.name}."}

        dist = ship.pos.distance_to(target.pos)
        if dist > 5:
            return {"type": "ERROR", "message": f"(D7.1) Target {target.name} is out of transporter range ({dist} > 5)."}

        facing_shield = self._resolve_target_shield(ship, target)
        if not self._shield_is_down(target, facing_shield):
            return {
                "type": "ERROR",
                "message": f"(D7.1) Target {target.name}'s facing shield #{facing_shield} must be down (0) to beam aboard.",
            }

        total_transporters = int(ship.systems.get("transporters", 0))
        available_transporters = max(0, total_transporters - ship.transporters_used_this_turn)
        if count > available_transporters:
            return {
                "type": "ERROR",
                "message": f"(D7.1) Need {count} available transporter(s) (have {available_transporters}).",
            }
        if count > ship.boarding_parties:
            return {
                "type": "ERROR",
                "message": f"(D7.1) {ship.name} only has {ship.boarding_parties} boarding party(s) available.",
            }

        ship.transporters_used_this_turn += count
        ship.boarding_parties -= count
        target.enemy_boarding_parties[role] = target.enemy_boarding_parties.get(role, 0) + count

        self._emit(
            category="TRANSPORTER",
            owner=role,
            public_text=(
                f"(D7.0) {ship.name} beams {count} boarding party(s) aboard {target.name} "
                f"through down shield #{facing_shield} (Range {dist})."
            ),
            public_data={
                "unit_id": ship.unit_id,
                "target_id": target.unit_id,
                "count": count,
                "shield": facing_shield,
                "range": dist,
            },
        )
        return {"type": "ACK", "broadcast": True}

    def _resolve_boarding_combat(self) -> None:
        """(D7.3 / D7.5) Resolve end-of-turn Marine combat and check for ship capture."""
        for ship in self.units.values():
            if ship.destroyed or not ship.enemy_boarding_parties:
                continue

            for attacker_owner in list(ship.enemy_boarding_parties.keys()):
                atk_bp = ship.enemy_boarding_parties.get(attacker_owner, 0)
                if atk_bp <= 0:
                    ship.enemy_boarding_parties.pop(attacker_owner, None)
                    continue

                def_bp = ship.boarding_parties
                atk_roll = self.rng.d6()
                def_roll = self.rng.d6()

                # D7.31: Casualties scale with force size and 1d6 roll (1-2: 0, 3-4: 1, 5-6: 2 per 4 BP, min 1 on 5-6)
                def _casualties(force: int, roll: int) -> int:
                    if force <= 0 or roll <= 2:
                        return 0
                    base = max(1, (force + 3) // 4)
                    return base if roll <= 4 else base * 2

                def_losses = min(def_bp, _casualties(atk_bp, atk_roll))
                atk_losses = min(atk_bp, _casualties(def_bp, def_roll))

                ship.boarding_parties = max(0, def_bp - def_losses)
                remaining_atk = max(0, atk_bp - atk_losses)

                if remaining_atk > 0:
                    ship.enemy_boarding_parties[attacker_owner] = remaining_atk
                else:
                    ship.enemy_boarding_parties.pop(attacker_owner, None)

                self._emit(
                    category="TRANSPORTER",
                    owner=attacker_owner,
                    public_text=(
                        f"(D7.3) Boarding combat aboard {ship.name}: "
                        f"{attacker_owner} (d6={atk_roll}) inflicts {def_losses} loss(es); "
                        f"{ship.owner} (d6={def_roll}) inflicts {atk_losses} loss(es). "
                        f"Remaining: {remaining_atk} atk vs {ship.boarding_parties} def."
                    ),
                    public_data={
                        "unit_id": ship.unit_id,
                        "attacker": attacker_owner,
                        "defender": ship.owner,
                        "atk_roll": atk_roll,
                        "def_roll": def_roll,
                        "atk_losses": atk_losses,
                        "def_losses": def_losses,
                        "atk_remaining": remaining_atk,
                        "def_remaining": ship.boarding_parties,
                    },
                )

                # D7.5: Ship Capture when all defenders are eliminated and attackers survive
                if ship.boarding_parties == 0 and remaining_atk > 0:
                    prev_owner = ship.owner
                    ship.owner = attacker_owner
                    ship.boarding_parties = remaining_atk
                    ship.enemy_boarding_parties.pop(attacker_owner, None)
                    self._clear_tractor_link(ship)

                    self._emit(
                        category="SYSTEM",
                        owner=attacker_owner,
                        public_text=(
                            f"(D7.5) CAPTURE! {attacker_owner} boarding parties capture {ship.name} "
                            f"from {prev_owner} with {remaining_atk} Marine(s) remaining!"
                        ),
                        public_data={
                            "unit_id": ship.unit_id,
                            "captured_by": attacker_owner,
                            "previous_owner": prev_owner,
                            "garrison": remaining_atk,
                        },
                    )
                    break
    
    def submit_abandon_ship(self, role: Owner, payload: dict[str, Any]) -> dict[str, Any]:
        """(G16.0) Evacuate crew and abandon ship, leaving it an inactive derelict."""
        if self.phase == "GAME_OVER":
            return {"type": "ERROR", "message": "Game is already over."}

        unit_id = str(payload.get("unit_id", ""))
        ship = self.units.get(unit_id)
        if not ship or ship.owner != role or not self._is_ship_on_board(ship):
            return {"type": "ERROR", "message": "(G16.0) Invalid or inactive ship."}

        ship.abandoned = True
        ship.boarding_parties = 0
        ship.practical_speed = 0
        self._emit(
            category="SYSTEM",
            owner=role,
            public_text=f"(G16.0) Crew abandons {ship.name}! The ship is now a derelict.",
            public_data={"unit_id": ship.unit_id, "abandoned": True},
        )
        self._check_game_over()
        return {"type": "ACK", "broadcast": True}
    
    def _ship_explosion_strength(self, ship: Any) -> int:
        """(D17.1) Base explosion strength equals the ship's warp engine capacity."""
        if hasattr(ship, "explosion_strength"):
            return int(ship.explosion_strength)
        if hasattr(ship, "max_systems") and "warp" in ship.max_systems:
            return int(ship.max_systems["warp"])
        return max(10, int(ship.systems.get("warp", 30)))
    
    def _is_ship_on_board(self, ship: ShipRuntime) -> bool:
        return not ship.destroyed and not ship.disengaged and not ship.abandoned

    def _check_game_over(self) -> bool:
        
        """End the game only when one (or both) sides have no ships left on the board."""
        if self.phase == "GAME_OVER":
            return True

        alive_owners = sorted(self._active_owners())
        if len(alive_owners) > 1:
            return False

        self.phase = "GAME_OVER"
        winner = alive_owners[0] if len(alive_owners) == 1 else "DRAW"
        if hasattr(self, "winner"):
            self.winner = winner

        survivors = [u.name for u in self.units.values() if self._is_ship_on_board(u)]
        self._emit(
            category="GAME_OVER",
            owner=winner if winner != "DRAW" else None,
            public_text=f"Battle concluded. Surviving unit(s): {survivors or ['None']}. Full EAF audit unlocked (B3.5).",
            public_data={"winner": winner},
        )
        return True
    
    def submit_end_game_proposal(self, role: Owner, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Propose, accept, or withdraw a mutual-agreement end of game."""
        if self.phase == "GAME_OVER":
            return {"type": "ERROR", "message": "Game is already over."}

        active = self._active_owners()
        if role not in active:
            return {"type": "ERROR", "message": "Only active factions on the board can propose ending the game."}

        action = str((payload or {}).get("action", "PROPOSE")).upper()
        if action == "CANCEL":
            self.end_game_proposals.discard(role)
            self._emit(
                category="SYSTEM",
                owner=role,
                public_text=f"{role} withdrew their end-game proposal.",
                public_data={"end_game_proposals": sorted(self.end_game_proposals)},
            )
            return {"type": "ACK", "broadcast": True}

        self.end_game_proposals.add(role)

        if active.issubset(self.end_game_proposals):
            self.phase = "GAME_OVER"
            if hasattr(self, "winner"):
                self.winner = "MUTUAL_AGREEMENT"
            survivors = [u.name for u in self.units.values() if self._is_ship_on_board(u)]
            self._emit(
                category="GAME_OVER",
                public_text=(
                    f"GAME OVER — Players agreed to end the battle. "
                    f"Surviving unit(s): {survivors or ['None']}. Full EAF audit unlocked (B3.5)."
                ),
                public_data={"winner": "MUTUAL_AGREEMENT", "reason": "MUTUAL_AGREEMENT"},
            )
            return {"type": "ACK", "broadcast": True}

        self._emit(
            category="SYSTEM",
            owner=role,
            public_text=f"{role} proposes ending the game by mutual agreement.",
            public_data={"end_game_proposals": sorted(self.end_game_proposals)},
        )
        return {"type": "ACK", "broadcast": True}
    
    def _trigger_ship_explosion(self, ship: Any, reason: str = "Destroyed") -> dict[str, Any]:
        """(D17.0) Detonate a destroyed ship and apply shock damage to nearby units."""
        if ship.exploded:
            return {"explosion_strength": 0, "ships_hit": [], "seeking_hit": []}

        ship.destroyed = True
        ship.exploded = True
        ship.self_destruct_tick = None
        self._clear_tractor_link(ship)
        self._enforce_drone_control_limit(ship)

        strength = self._ship_explosion_strength(ship)
        ships_hit: list[dict[str, Any]] = []
        seeking_hit: list[dict[str, Any]] = []

        # 1. Shock damage to nearby ships (Range 0: 100%, Range 1: 50%, Range 2: 25%)
        for other in list(self.units.values()):
            if other.unit_id == ship.unit_id or other.destroyed:
                continue
            dist = ship.pos.distance_to(other.pos)
            if dist > 2:
                continue

            dmg = strength if dist == 0 else (strength // 2 if dist == 1 else strength // 4)
            if dmg <= 0:
                continue

            shield_num = self._resolve_target_shield(ship, other)
            shield_hp = 0 if self._shield_is_down(other, shield_num) else other.shields.get(shield_num, 0)
            absorbed = min(shield_hp, dmg)
            other.shields[shield_num] = max(0, other.shields.get(shield_num, 0) - absorbed)
            internals = dmg - absorbed

            if internals > 0:
                # Apply overflow damage to hull/systems if helper exists, else track on hull
                if hasattr(self, "_apply_internal_damage"):
                    self._apply_internal_damage(other, internals)
                else:
                    hull = other.systems.get("hull", 0)
                    other.systems["hull"] = max(0, hull - internals)

            ships_hit.append({
                "unit_id": other.unit_id,
                "range": dist,
                "shield": shield_num,
                "damage": dmg,
                "shield_absorbed": absorbed,
                "internals": internals,
            })

        # 2. Shock damage to nearby seeking weapons & shuttles
        for sw in list(self.seeking_weapons.values()):
            if sw.destroyed:
                continue
            dist = ship.pos.distance_to(sw.pos)
            if dist > 2:
                continue

            dmg = strength if dist == 0 else (strength // 2 if dist == 1 else strength // 4)
            if dmg <= 0:
                continue

            sw.hp = max(0, sw.hp - dmg)
            if sw.hp <= 0:
                sw.destroyed = True
            seeking_hit.append({
                "unit_id": sw.unit_id,
                "range": dist,
                "damage": dmg,
                "destroyed": sw.destroyed,
            })

        self._emit(
            category="DAMAGE",
            owner=ship.owner,
            public_text=(
                f"(D17.0) {ship.name} EXPLODES at {ship.pos.to_sfb()} ({reason}, Strength {strength})! "
                f"Hit {len(ships_hit)} ship(s) and {len(seeking_hit)} seeking/shuttle unit(s)."
            ),
            public_data={
                "unit_id": ship.unit_id,
                "reason": reason,
                "strength": strength,
                "ships_hit": ships_hit,
                "seeking_hit": seeking_hit,
            },
        )
        self._check_game_over()
        return {"explosion_strength": strength, "ships_hit": ships_hit, "seeking_hit": seeking_hit}

    def initiate_self_destruct(self, role: Owner, payload: dict[str, Any]) -> dict[str, Any]:
        """(G14.0) Arm or cancel a ship's 32-impulse (1-turn) self-destruct sequence."""
        if self.phase not in ("6B_IMPULSE_ACTIVITY", "6D_DIRECT_FIRE"):
            return {"type": "ERROR", "message": f"(G14.0) Cannot toggle self-destruct during {self.phase}."}

        uid = payload.get("unit_id")
        cancel = bool(payload.get("cancel", False))
        delay = int(payload.get("delay", 32))

        owned = self._units_for_owner(role)
        ship = next((u for u in owned if u.unit_id == uid), owned[0] if owned else None)
        if not ship or ship.destroyed:
            return {"type": "ERROR", "message": "No active ship for this role."}

        if cancel:
            if ship.self_destruct_tick is None:
                return {"type": "ERROR", "message": f"(G14.0) {ship.name} does not have self-destruct armed."}
            ship.self_destruct_tick = None
            self._emit(
                category="SYSTEM",
                owner=role,
                public_text=f"(G14.0) {ship.name} CANCELS self-destruct sequence.",
                public_data={"unit_id": ship.unit_id, "armed": False},
            )
            return {"type": "ACK", "broadcast": True}

        if ship.self_destruct_tick is not None:
            return {"type": "ERROR", "message": f"(G14.0) {ship.name} self-destruct is already armed."}

        ship.self_destruct_tick = self.current_tick + max(1, delay)
        self._emit(
            category="SYSTEM",
            owner=role,
            public_text=(
                f"(G14.0) {ship.name} ARMS self-destruct! Detonation in {max(1, delay)} impulse(s) "
                f"(tick {ship.self_destruct_tick})."
            ),
            public_data={
                "unit_id": ship.unit_id,
                "armed": True,
                "detonate_tick": ship.self_destruct_tick,
            },
        )
        return {"type": "ACK", "broadcast": True}

    def _process_self_destructs(self) -> None:
        """(G14.1) Detonate any ships whose self-destruct countdown has reached 0."""
        tick = self.current_tick
        for ship in list(self.units.values()):
            if ship.destroyed or ship.self_destruct_tick is None:
                continue
            if tick >= ship.self_destruct_tick:
                self._trigger_ship_explosion(ship, reason="G14.0 Self-Destruct")
                
    def lay_tbomb(self, role: Owner, payload: dict[str, Any]) -> dict[str, Any]:
        """(M2.0) Transport a T-Bomb mine into a target hex within Range 5."""
        if self.phase not in ("6A_MOVEMENT", "6B_IMPULSE_ACTIVITY", "6D_DIRECT_FIRE"):
            return {"type": "ERROR", "message": f"Cannot lay T-Bomb during {self.phase}."}

        uid = payload.get("unit_id")
        owned = self._units_for_owner(role)
        ship = next((u for u in owned if u.unit_id == uid), owned[0] if owned else None)
        if not ship:
            return {"type": "ERROR", "message": "No active ship for this role."}
        if ship.cloaked:
            return {"type": "ERROR", "message": f"(G13.33) {ship.name} cannot lay T-Bombs while cloaked."}
        if not ship.sensor_lock_on:
            return {"type": "ERROR", "message": "(M2.0) Fire control is inactive; cannot transport T-Bomb."}

        trans_boxes = ship.systems.get("transporters", 0)
        if trans_boxes <= 0 or ship.transporters_used_this_turn >= trans_boxes:
            return {"type": "ERROR", "message": f"(G8.0) {ship.name} has no available transporters this turn."}
        if ship.t_bombs_available <= 0:
            return {"type": "ERROR", "message": f"(M2.0) {ship.name} has no T-Bombs remaining."}

        hex_str = str(payload.get("hex", "")).strip()
        try:
            dest = Hex.from_sfb(hex_str)
        except Exception:
            return {"type": "ERROR", "message": f"Invalid target hex {hex_str!r}."}

        if not self._in_bounds(dest):
            return {"type": "ERROR", "message": f"Target hex {hex_str} is off the map."}
        if self._terrain_at(dest) == "PLANET":
            return {"type": "ERROR", "message": f"(P2.1) Cannot place T-Bomb on Planet hex {hex_str}."}
        dist = ship.pos.distance_to(dest)
        if dist > 5:
            return {"type": "ERROR", "message": f"(M2.2) T-Bomb max transport range is 5 (hex at range {dist})."}

        ship.transporters_used_this_turn += 1
        ship.t_bombs_available -= 1
        tick = self.current_tick
        mine_id = f"tbomb_{self._next_drone_num}"
        self._next_drone_num += 1

        mine = SeekingWeaponRuntime(
            unit_id=mine_id,
            name=f"{ship.name} T-Bomb",
            owner=ship.owner,
            color=ship.color,
            launcher_id=ship.unit_id,
            target_id="",
            weapon_type="TBOMB",
            pos=dest,
            facing=Facing.A,
            speed=0,
            hp=1,
            max_hp=1,
            warhead=10,
            launch_tick=tick,
            expires_at_tick=tick + 96,
        )
        self.seeking_weapons[mine_id] = mine

        self._emit(
            category="TRANSPORTER",
            owner=ship.owner,
            public_text=f"{ship.name} transports a T-Bomb into hex {dest.to_sfb()} (M2.0).",
            public_data={"unit_id": ship.unit_id, "mine_id": mine_id, "hex": dest.to_sfb()},
        )
        return {"type": "ACK", "broadcast": True}

    def identify_seeking_weapon(self, role: Owner, payload: dict[str, Any]) -> dict[str, Any]:
        """(G4.0) Use 1 Lab box to attempt identification of an enemy Plasma Torpedo."""
        if self.phase not in ("6A_MOVEMENT", "6B_IMPULSE_ACTIVITY", "6D_DIRECT_FIRE"):
            return {"type": "ERROR", "message": f"Cannot use Labs during {self.phase}."}

        uid = payload.get("unit_id")
        owned = self._units_for_owner(role)
        ship = next((u for u in owned if u.unit_id == uid), owned[0] if owned else None)
        if not ship:
            return {"type": "ERROR", "message": "No active ship for this role."}
        if ship.cloaked:
            return {"type": "ERROR", "message": f"(G13.33) {ship.name} cannot use Labs while cloaked."}
        if not ship.sensor_lock_on:
            return {"type": "ERROR", "message": "(G4.0) Fire control is inactive; cannot scan with Labs."}

        lab_boxes = ship.systems.get("labs", 0)
        if lab_boxes <= 0 or ship.labs_used_this_turn >= lab_boxes:
            return {"type": "ERROR", "message": f"(G4.0) {ship.name} has no available Lab boxes this turn."}

        tid = str(payload.get("target_id", "")).strip()
        target = self.seeking_weapons.get(tid)
        if not target or target.destroyed or target.owner == role or target.weapon_type not in PLASMA_TYPES:
            return {"type": "ERROR", "message": f"Invalid enemy plasma target {tid!r}."}
        if role in target.identified_by:
            return {"type": "ERROR", "message": f"{target.name} has already been identified."}

        dist = ship.pos.distance_to(target.pos)
        if dist <= 5:
            threshold = 5
        elif dist <= 10:
            threshold = 4
        elif dist <= 15:
            threshold = 3
        elif dist <= 25:
            threshold = 2
        else:
            threshold = 1

        ship.labs_used_this_turn += 1
        roll = self.rng.d6()
        success = roll <= threshold

        if success:
            target.identified_by.add(role)
            verdict = "PSEUDO-PLASMA (decoy!)" if target.is_pseudo else f"REAL {target.weapon_type} ({target.warhead}dmg)"
            priv_text = f"{ship.name} Lab scan of {target.name} [R{dist}, d6={roll}/<={threshold}] -> IDENTIFIED: {verdict} (G4.2)."
        else:
            priv_text = f"{ship.name} Lab scan of {target.name} [R{dist}, d6={roll}/<={threshold}] -> INCONCLUSIVE (G4.2)."

        self._emit(
            category="LAB",
            owner=ship.owner,
            public_text=f"{ship.name} conducts a Lab scan on {target.name} (G4.0).",
            public_data={"unit_id": ship.unit_id, "target_id": target.unit_id, "range": dist},
            private_text=priv_text,
            private_data={
                "unit_id": ship.unit_id,
                "target_id": target.unit_id,
                "range": dist,
                "die_roll": roll,
                "threshold": threshold,
                "success": success,
                "is_pseudo": target.is_pseudo if success else None,
            },
        )
        return {"type": "ACK", "broadcast": True}

    def launch_shuttle(self, role: Owner, payload: dict[str, Any]) -> dict[str, Any]:
        """(J1.0 / J3.0) Launch an Administrative Shuttle, Suicide Shuttle, or Wild Weasel."""
        if self.phase not in ("6A_MOVEMENT", "6B_IMPULSE_ACTIVITY", "6D_DIRECT_FIRE"):
            return {"type": "ERROR", "message": f"Cannot launch shuttle during {self.phase}."}

        uid = payload.get("unit_id")
        owned = self._units_for_owner(role)
        ship = next((u for u in owned if u.unit_id == uid), owned[0] if owned else None)
        if not ship:
            return {"type": "ERROR", "message": "No active ship for this role."}
        if ship.cloaked:
            return {"type": "ERROR", "message": f"(G13.33) {ship.name} cannot launch shuttles while cloaked."}
        if ship.systems.get("shuttles", 0) <= 0 or ship.shuttles_available <= 0:
            return {"type": "ERROR", "message": f"(J1.0) {ship.name} has no available shuttles to launch."}

        stype = str(payload.get("shuttle_type", "ADMIN")).upper()
        if stype not in ("ADMIN", "SUICIDE", "WILD_WEASEL", "SCATTER_PACK"):
         return {
             "type": "ERROR",
             "message": f"Invalid shuttle_type {stype!r}; use ADMIN, SUICIDE, WILD_WEASEL, or SCATTER_PACK.",
         }

        tick = self.current_tick
        shuttle_id = f"shuttle_{self._next_drone_num}"
        self._next_drone_num += 1

        if stype == "SCATTER_PACK":
         ship.shuttles_available -= 1
         target_id = str(payload.get("target_id", ""))
         sp = SeekingWeaponRuntime(
             unit_id=shuttle_id,
             name=f"{ship.name} SP",
             owner=ship.owner,
             color=ship.color,
             launcher_id=ship.unit_id,
             target_id=target_id,
             weapon_type="SCATTER_PACK",
             pos=ship.pos,
             facing=ship.facing,
             speed=6,
             hp=6,
             max_hp=6,
             warhead=0,
             launch_tick=tick,
             expires_at_tick=tick + 32,
             scatter_pack_deploy_tick=tick + 2,
             scatter_pack_target_id=target_id,
         )
         self.seeking_weapons[shuttle_id] = sp
         self._emit(
             category="SHUTTLE",
             owner=ship.owner,
             public_text=(
                 f"(J5.0) {ship.name} launches Scatter-Pack {shuttle_id} at {ship.pos.to_sfb()} "
                 f"(deploys in 2 impulses)."
             ),
             public_data={
                 "unit_id": ship.unit_id,
                 "shuttle_id": shuttle_id,
                 "shuttle_type": "SCATTER_PACK",
                 "deploy_tick": sp.scatter_pack_deploy_tick,
                 "target_id": target_id,
             },
         )
         return {"type": "ACK", "broadcast": True}
        
        if stype == "WILD_WEASEL":
            if ship.active_weasel_id is not None:
                return {"type": "ERROR", "message": f"(J3.2) {ship.name} already has an active Wild Weasel."}
            if not ship.spend_reserve_power(Fraction(2)):
                return {
                    "type": "ERROR",
                    "message": f"(J3.2) Wild Weasel launch requires 2 Reserve/Battery power (have {ship.total_reserve_available}).",
                }
            ship.shuttles_available -= 1
            ship.active_weasel_id = shuttle_id
            ship.fire_control = "INACTIVE"
            ship.sensor_lock_on = False
            ship.practical_speed = min(ship.practical_speed, 4)
            if ship.tractor_target_id:
                self._clear_tractor_link(ship)

            weasel = SeekingWeaponRuntime(
                unit_id=shuttle_id,
                name=f"{ship.name} WW",
                owner=ship.owner,
                color=ship.color,
                launcher_id=ship.unit_id,
                target_id="",
                weapon_type="WILD_WEASEL",
                pos=ship.pos,
                facing=ship.facing,
                speed=0,
                hp=6,
                max_hp=6,
                warhead=0,
                launch_tick=tick,
                expires_at_tick=tick + 32,
            )
            self.seeking_weapons[shuttle_id] = weasel

            decoyed = 0
            for d in self._active_drones():
                if d.owner != ship.owner and d.target_id == ship.unit_id and d.weapon_type not in STATIC_COUNTER_TYPES:
                    d.target_id = shuttle_id
                    decoyed += 1

            self._emit(
                category="SHUTTLE",
                owner=ship.owner,
                public_text=(
                    f"{ship.name} deploys Wild Weasel at {ship.pos.to_sfb()} (2 pwr, Spd<=4, FC OFF) — "
                    f"decoys {decoyed} seeking weapon(s) (J3.2)!"
                ),
                public_data={
                    "unit_id": ship.unit_id,
                    "shuttle_id": shuttle_id,
                    "shuttle_type": "WILD_WEASEL",
                    "decoyed_count": decoyed,
                },
            )
            return {"type": "ACK", "broadcast": True}

        if stype == "SUICIDE":
            tid = str(payload.get("target_id", "")).strip()
            target = self.units.get(tid)
            if not target or target.destroyed or target.owner == role:
                return {"type": "ERROR", "message": f"Invalid Suicide Shuttle target {tid!r}."}
            if target.cloaked:
                return {"type": "ERROR", "message": f"(G13.3) Cannot target cloaked ship {target.name}."}

            ship.shuttles_available -= 1
            facing = self._best_initial_facing(ship.pos, target.pos, ship.facing)
            suicide = SeekingWeaponRuntime(
                unit_id=shuttle_id,
                name=f"{ship.name} SS{shuttle_id.split('_')[1]}",
                owner=ship.owner,
                color=ship.color,
                launcher_id=ship.unit_id,
                target_id=target.unit_id,
                weapon_type="SHUTTLE_SUICIDE",
                pos=ship.pos,
                facing=facing,
                speed=6,
                hp=6,
                max_hp=6,
                warhead=18,
                launch_tick=tick,
                expires_at_tick=tick + 96,
            )
            self.seeking_weapons[shuttle_id] = suicide
            self._emit(
                category="SHUTTLE",
                owner=ship.owner,
                public_text=(
                    f"{ship.name} launches Suicide Shuttle {suicide.name} at {target.name} "
                    f"from {ship.pos.to_sfb()} (Spd 6, 18dmg) (J1.5)."
                ),
                public_data={
                    "unit_id": ship.unit_id,
                    "shuttle_id": shuttle_id,
                    "shuttle_type": "SUICIDE",
                    "target_id": target.unit_id,
                },
            )
            return {"type": "ACK", "broadcast": True}

        ship.shuttles_available -= 1
        admin = SeekingWeaponRuntime(
            unit_id=shuttle_id,
            name=f"{ship.name} Sh{shuttle_id.split('_')[1]}",
            owner=ship.owner,
            color=ship.color,
            launcher_id=ship.unit_id,
            target_id="",
            weapon_type="SHUTTLE_ADMIN",
            pos=ship.pos,
            facing=ship.facing,
            speed=6,
            hp=6,
            max_hp=6,
            warhead=0,
            launch_tick=tick,
            expires_at_tick=tick + 192,
        )
        self.seeking_weapons[shuttle_id] = admin
        self._emit(
            category="SHUTTLE",
            owner=ship.owner,
            public_text=f"{ship.name} launches Admin Shuttle {admin.name} at {ship.pos.to_sfb()} (Spd 6) (J1.0).",
            public_data={"unit_id": ship.unit_id, "shuttle_id": shuttle_id, "shuttle_type": "ADMIN"},
        )
        return {"type": "ACK", "broadcast": True}

    def cancel_weasel(self, role: Owner, payload: dict[str, Any]) -> dict[str, Any]:
        """(J3.2) Voluntarily terminate an active Wild Weasel and restore Fire Control."""
        if self.phase == "GAME_OVER":
            return {"type": "ERROR", "message": "Match is already over."}

        uid = payload.get("unit_id")
        owned = self._units_for_owner(role)
        ship = next((u for u in owned if u.unit_id == uid), owned[0] if owned else None)
        if not ship:
            return {"type": "ERROR", "message": "No active ship for this role."}
        if not ship.active_weasel_id:
            return {"type": "ERROR", "message": f"{ship.name} has no active Wild Weasel."}

        weasel = self.seeking_weapons.get(ship.active_weasel_id)
        if weasel:
            weasel.destroyed = True
            self._deactivate_weasel(weasel, "canceled by captain")
        else:
            ship.active_weasel_id = None
            ship.fire_control = "ACTIVE"
            ship.sensor_lock_on = True
        return {"type": "ACK", "broadcast": True}

    def establish_tractor(self, role: Owner, payload: dict[str, Any]) -> dict[str, Any]:
        """(G7.2) Lock a tractor beam onto an enemy ship or seeking weapon within Range 3."""
        if self.phase not in ("6A_MOVEMENT", "6B_IMPULSE_ACTIVITY", "6D_DIRECT_FIRE"):
            return {"type": "ERROR", "message": f"Cannot establish tractor beam during {self.phase}."}

        uid = payload.get("unit_id")
        owned = self._units_for_owner(role)
        ship = next((u for u in owned if u.unit_id == uid), owned[0] if owned else None)
        if not ship:
            return {"type": "ERROR", "message": "No active ship for this role."}
        if ship.cloaked:
            return {"type": "ERROR", "message": f"(G13.33) {ship.name} cannot use tractor beams while cloaked."}
        if not ship.sensor_lock_on:
            return {"type": "ERROR", "message": "(G7.1) Fire control is inactive; cannot establish tractor beam."}
        if ship.systems.get("tractors", 0) <= 0:
            return {"type": "ERROR", "message": f"(G7.1) {ship.name} has no undamaged tractor beam boxes."}

        target_id = str(payload.get("target_id", "")).strip()
        target = self._lookup_target(target_id)
        if not target or target.destroyed or target.unit_id == ship.unit_id:
            return {"type": "ERROR", "message": f"Invalid tractor target {target_id!r}."}
        if isinstance(target, ShipRuntime) and target.cloaked:
            return {"type": "ERROR", "message": f"(G13.3) Cannot tractor cloaked target {target.name}."}

        dist = ship.pos.distance_to(target.pos)
        if dist > 3:
            return {"type": "ERROR", "message": f"(G7.2) Tractor beam max range is 3 (target at range {dist})."}

        try:
            power = int(payload.get("power", 1))
        except (TypeError, ValueError):
            power = 1
        if power < 1:
            return {"type": "ERROR", "message": "(G7.2) Tractor beam requires at least 1 point of power."}
        if not ship.spend_tractor_power(Fraction(power)):
            return {
                "type": "ERROR",
                "message": f"(G7.2) Insufficient tractor/reserve power (need {power}, have {ship.total_tractor_available}).",
            }

        if ship.tractor_target_id:
            self._clear_tractor_link(ship)

        ship.tractor_target_id = target.unit_id
        ship.tractor_power_committed = power
        target.tractored_by_id = ship.unit_id
        if isinstance(target, ShipRuntime):
            target.erratic_maneuvers = False

        self._emit(
            category="TRACTOR",
            owner=ship.owner,
            public_text=f"{ship.name} locks Tractor Beam onto {target.name} at R{dist} ({power} power) (G7.2).",
            public_data={
                "unit_id": ship.unit_id,
                "target_id": target.unit_id,
                "range": dist,
                "power": power,
            },
        )
        if isinstance(target, ShipRuntime):
            self._remove_unit_from_move_batches(target.unit_id)
        return {"type": "ACK", "broadcast": True}

    def release_tractor(self, role: Owner, payload: dict[str, Any]) -> dict[str, Any]:
        """(G7.3) Voluntarily release a held tractor beam, or break free from an enemy tractor."""
        if self.phase == "GAME_OVER":
            return {"type": "ERROR", "message": "Match is already over."}

        uid = payload.get("unit_id")
        owned = self._units_for_owner(role)
        ship = next((u for u in owned if u.unit_id == uid), owned[0] if owned else None)
        if not ship:
            return {"type": "ERROR", "message": "No active ship for this role."}

        if ship.tractor_target_id and not payload.get("break_free", False):
            target = self._lookup_target(ship.tractor_target_id)
            t_name = target.name if target else ship.tractor_target_id
            self._clear_tractor_link(ship)
            self._emit(
                category="TRACTOR",
                owner=ship.owner,
                public_text=f"{ship.name} releases Tractor Beam on {t_name} (G7.3).",
                public_data={"unit_id": ship.unit_id, "released": True},
            )
            return {"type": "ACK", "broadcast": True}

        if ship.tractored_by_id:
            holder = self.units.get(ship.tractored_by_id)
            if not holder:
                ship.tractored_by_id = None
                return {"type": "ACK", "broadcast": True}

            needed = holder.tractor_power_committed + 1
            try:
                power = int(payload.get("power", needed))
            except (TypeError, ValueError):
                power = needed

            if power < needed:
                return {
                    "type": "ERROR",
                    "message": f"(G7.3) Breaking free from {holder.name} requires > {holder.tractor_power_committed} power (need {needed}).",
                }
            if not ship.spend_tractor_power(Fraction(power)):
                return {
                    "type": "ERROR",
                    "message": f"(G7.3) Insufficient tractor/reserve power to break free (need {power}, have {ship.total_tractor_available}).",
                }

            self._clear_tractor_link(holder)
            self._emit(
                category="TRACTOR",
                owner=ship.owner,
                public_text=f"{ship.name} breaks free from {holder.name}'s Tractor Beam ({power} power) (G7.3)!",
                public_data={"unit_id": ship.unit_id, "holder_id": holder.unit_id, "power": power},
            )
            return {"type": "ACK", "broadcast": True}

        return {"type": "ERROR", "message": f"{ship.name} has no active tractor beam to release."}

    def repair_system(self, role: Owner, payload: dict[str, Any]) -> dict[str, Any]:
        """(G17.3) Spend banked Damage Control repair points to restore one destroyed box."""
        if self.phase == "GAME_OVER":
            return {"type": "ERROR", "message": "Match is already over."}

        uid = payload.get("unit_id")
        owned = self._units_for_owner(role)
        ship = next((u for u in owned if u.unit_id == uid), owned[0] if owned else None)
        if not ship:
            return {"type": "ERROR", "message": "No active ship for this role."}

        target_key = str(payload.get("target", "")).strip()
        if not target_key:
            return {"type": "ERROR", "message": "Missing 'target' system to repair."}

        if target_key.startswith("weapon:"):
            wid = target_key.split(":", 1)[1]
            w = next((x for x in ship.weapons if x.weapon_id == wid), None)
            if not w or not w.destroyed:
                return {"type": "ERROR", "message": f"Weapon {wid!r} is not destroyed."}
            cost = get_repair_cost(w.weapon_type)
            if ship.repair_points < cost:
                return {
                    "type": "ERROR",
                    "message": f"(G17.3) Repairing {wid} needs {cost} repair pts (have {ship.repair_points}).",
                }
            ship.repair_points -= cost
            w.destroyed = False
            w.clear_charge()
            label = f"{w.weapon_id} ({w.weapon_type})"
        elif target_key in ship.max_warp_engines:
            if ship.warp_engines.get(target_key, 0) >= ship.max_warp_engines[target_key]:
                return {"type": "ERROR", "message": f"{target_key} is already at full strength."}
            cost = get_repair_cost(target_key)
            if ship.repair_points < cost:
                return {
                    "type": "ERROR",
                    "message": f"(G17.3) Repairing {target_key} needs {cost} repair pts (have {ship.repair_points}).",
                }
            ship.repair_points -= cost
            ship.warp_engines[target_key] = ship.warp_engines.get(target_key, 0) + 1
            label = target_key
        elif target_key == "impulse":
            if ship.impulse_boxes >= ship.max_impulse_boxes:
                return {"type": "ERROR", "message": "Impulse is already at full strength."}
            cost = get_repair_cost("impulse")
            if ship.repair_points < cost:
                return {"type": "ERROR", "message": f"(G17.3) Repairing impulse needs {cost} repair pts (have {ship.repair_points})."}
            ship.repair_points -= cost
            ship.impulse_boxes += 1
            label = "impulse"
        elif target_key == "reactors":
            if ship.reactor_boxes >= ship.max_reactor_boxes:
                return {"type": "ERROR", "message": "Reactors are already at full strength."}
            cost = get_repair_cost("reactors")
            if ship.repair_points < cost:
                return {"type": "ERROR", "message": f"(G17.3) Repairing reactors needs {cost} repair pts (have {ship.repair_points})."}
            ship.repair_points -= cost
            ship.reactor_boxes += 1
            label = "reactors"
        elif target_key == "batteries":
            if ship.battery_boxes >= ship.max_battery_boxes:
                return {"type": "ERROR", "message": "Batteries are already at full strength."}
            cost = get_repair_cost("batteries")
            if ship.repair_points < cost:
                return {"type": "ERROR", "message": f"(G17.3) Repairing batteries needs {cost} repair pts (have {ship.repair_points})."}
            ship.repair_points -= cost
            ship.battery_boxes += 1
            label = "batteries"
        elif target_key in ship.max_systems and target_key != "excess_damage":
            if ship.systems.get(target_key, 0) >= ship.max_systems[target_key]:
                return {"type": "ERROR", "message": f"{target_key} is already at full strength."}
            cost = get_repair_cost(target_key)
            if ship.repair_points < cost:
                return {
                    "type": "ERROR",
                    "message": f"(G17.3) Repairing {target_key} needs {cost} repair pts (have {ship.repair_points}).",
                }
            ship.repair_points -= cost
            ship.systems[target_key] = ship.systems.get(target_key, 0) + 1
            label = target_key
        else:
            return {"type": "ERROR", "message": f"Unknown or non-repairable target {target_key!r}."}

        self._emit(
            category="REPAIR",
            owner=ship.owner,
            public_text=f"{ship.name} repairs 1 {label} box (G17.3).",
            public_data={"unit_id": ship.unit_id, "target": target_key, "cost": cost},
            private_text=f"{ship.name} repairs 1 {label} box (-{cost} pts, {ship.repair_points} remaining).",
            private_data={"unit_id": ship.unit_id, "target": target_key, "cost": cost, "repair_points": ship.repair_points},
        )
        return {"type": "ACK", "broadcast": True}

    def commit_direct_fire(self, role: Owner, payload: dict[str, Any]) -> dict[str, Any]:
        if self.phase != "6D_DIRECT_FIRE":
            return {"type": "ERROR", "message": f"Cannot commit direct fire during {self.phase}."}
        if not self._units_for_owner(role):
            return {"type": "ERROR", "message": "No active ship for this role."}

        orders = payload.get("orders", [])
        err = self._validate_fire_orders(role, orders)
        if err:
            return {"type": "ERROR", "message": err}

        self.pending_fire[role] = orders

        if orders:
            wpn_summary = ", ".join(f"{o['weapon_id']}->{o['target_id']}" for o in orders)
            priv_text = f"{role} locked 6D fire: {wpn_summary}"
        else:
            priv_text = f"{role} locked 6D PASS."

        self._emit(
            category="FIRE_LOCK",
            owner=role,
            public_text=f"{role} locked 6D orders.",
            public_data={"owner": role, "locked": True},
            private_text=priv_text,
            private_data={"owner": role, "orders": list(orders)},
        )

        if self._active_owners().issubset(self.pending_fire.keys()):
            self._resolve_direct_fire()
        return {"type": "ACK", "broadcast": True}

    def _lookup_target(self, target_id: str) -> ShipRuntime | SeekingWeaponRuntime | None:
        if target_id in self.units:
            return self.units[target_id]
        return self.seeking_weapons.get(target_id)

    def _validate_fire_orders(self, role: Owner, orders: list[dict[str, Any]]) -> str | None:
        if not orders:
            return None

        seen: set[str] = set()
        cap_needed_by_ship: dict[str, Fraction] = defaultdict(Fraction)
        tick = self.current_tick

        for order in orders:
            wid = order.get("weapon_id", "")
            tid = order.get("target_id", "")
            uid = order.get("unit_id")

            resolved = self._resolve_owner_weapon(role, wid, uid)
            if not resolved:
                return f"Weapon {wid} is unavailable or destroyed."
            ship, w = resolved

            key = f"{ship.unit_id}::{wid}"
            if key in seen:
                return f"Duplicate firing order for weapon {wid}."
            seen.add(key)

            if ship.cloaked:
                return f"(G13.33) {ship.name} cannot fire weapons while cloaked."
            if not ship.sensor_lock_on:
                return "(D6.1/B3.1 #8) Fire control is inactive; cannot fire weapons."
            if w.destroyed or w.weapon_type in SEEKING_LAUNCHER_TYPES:
                return f"Weapon {wid} is unavailable or destroyed."
            if w.weapon_type not in ADD_TYPES:
                if w.fired_this_turn:
                    return f"Weapon {wid} already fired this turn."
                if tick < w.next_fireable_tick:
                    wait = w.next_fireable_tick - tick
                    return f"(A5.0) Weapon {wid} is on 8-impulse firing cooldown ({wait} impulse(s) remaining)."

            target = self._lookup_target(tid)
            if not target or target.destroyed:
                return f"Invalid target {tid!r}."
            if isinstance(target, ShipRuntime) and target.owner == role:
                return f"Invalid target {tid!r}."

            bearing = self.same_hex_bearings.get((ship.unit_id, target.unit_id))
            if isinstance(target, SeekingWeaponRuntime) and ship.pos == target.pos and bearing is None:
                bearing = ship.facing
            if not in_firing_arc(ship.pos, ship.facing, target.pos, w.arcs, same_hex_bearing=bearing):
                return f"(D2.0) Target {target.name} is outside {wid}'s firing arc."
            if self._has_planet_on_lof(ship.pos, target.pos):
                return f"(P2.1) Line of fire from {ship.name} to {target.name} is blocked by a Planet."

            if w.weapon_type in PHASER_TYPES:
                cap_needed_by_ship[ship.unit_id] += Fraction(2) if w.weapon_type == "PH4" else (Fraction(1, 2) if w.weapon_type == "PH3" else Fraction(1))
            elif w.weapon_type in ADD_TYPES:
                if w.ammo_remaining <= 0:
                    return f"(E7.1) ADD rack {wid} is out of ammunition."
                if not isinstance(target, SeekingWeaponRuntime) or target.weapon_type not in (
                    "DRONE", "SHUTTLE_SUICIDE", "SHUTTLE_ADMIN"
                ):
                    return f"(E7.2) ADD rack {wid} can only target Drones or Shuttles (cannot target {target.name})."
                rng_dist = ship.pos.distance_to(target.pos)
                if rng_dist > 5:
                    return f"(E7.3) ADD rack {wid} max range is 5 (target at R{rng_dist})."
            elif w.weapon_type in HEAVY_TYPES:
                if not w.armed:
                    return f"({w.weapon_type}) Weapon {wid} is not fully armed yet."
                rng_dist = ship.pos.distance_to(target.pos)
                eff_dist = rng_dist + (5 if isinstance(target, ShipRuntime) and target.cloaked else 0)

                if order.get("proximity"):
                    if w.weapon_type != "PHOTON":
                        return f"(E3.3) Only Photon Torpedoes can use Proximity Fuses (got {w.weapon_type})."
                    if w.is_overloaded:
                        return f"(E3.3) Overloaded Photon {wid} cannot use a Proximity Fuse."
                    if eff_dist < 9 or eff_dist > 30:
                        return f"(E3.3) Proximity Fuse requires effective range 9-30 (got R{eff_dist})."

                if order.get("use_uim"):
                    if w.weapon_type != "DISRUPTOR":
                        return f"(E4.4) UIM only applies to Disruptors (got {w.weapon_type})."
                    if not ship.has_uim:
                        return f"(E4.4) {ship.name} is not equipped with a Klingon UIM."
                    if ship.uim_burned_out:
                        return f"(E4.4) {ship.name}'s UIM is burned out."

                if w.is_overloaded:
                    max_ovl = int(self.heavy_table[w.weapon_type]["max_overload_range"])
                    if eff_dist > max_ovl:
                        return (
                            f"(A4.2/A5.0) Overloaded {wid} max range is {max_ovl} "
                            f"(effective range {eff_dist})."
                        )

        for ship_id, needed in cap_needed_by_ship.items():
            ship = self.units[ship_id]
            if needed > ship.capacitor_energy:
                return f"(H6.0) Phaser orders need {needed} capacitor energy (have {ship.capacitor_energy})."
        return None

    def _resolve_direct_fire(self) -> None:
        """Reveal and resolve all committed 6D shots simultaneously (B2.3 #6D, D4.22, D6.32, C10.2, G13.3)."""
        ship_volleys: dict[tuple[str, int], int] = defaultdict(int)
        drone_damage: dict[str, int] = defaultdict(int)
        tick = self.current_tick

        for owner in sorted(self.pending_fire.keys()):
            for order in self.pending_fire[owner]:
                resolved = self._resolve_owner_weapon(owner, order["weapon_id"], order.get("unit_id"))
                if not resolved:
                    continue
                ship, w = resolved
                target = self._lookup_target(order["target_id"])
                if not target:
                    continue

                raw_dist = ship.pos.distance_to(target.pos)
                is_ship = isinstance(target, ShipRuntime)
                is_cloaked = is_ship and target.cloaked
                eff_dist = raw_dist + (5 if is_cloaked else 0)
                shift = self._total_fire_shift(ship, target)

                shield_num = self._resolve_target_shield(ship, target) if is_ship else None
                raw_roll = self.rng.d6()
                mod_roll = raw_roll + shift

                if w.weapon_type not in ADD_TYPES:
                    w.fired_this_turn = True
                    w.next_fireable_tick = tick + 8

                mod_tag = f" +{shift}shift={mod_roll}" if shift else ""
                cloak_tag = f" [Cloak R{eff_dist}]" if is_cloaked else ""
                loc = f"S#{shield_num}" if is_ship else "(seeking)"

                if w.weapon_type in PHASER_TYPES:
                    cost = Fraction(2) if w.weapon_type == "PH4" else (Fraction(1, 2) if w.weapon_type == "PH3" else Fraction(1))
                    ship.capacitor_energy -= cost
                    dmg = 0 if mod_roll > 6 else lookup_phaser_damage(w.weapon_type, eff_dist, mod_roll, self.phaser_table)
                    if is_cloaked:
                        dmg //= 2
                    if dmg > 0:
                        if is_ship and shield_num is not None:
                            ship_volleys[(target.unit_id, shield_num)] += dmg
                        else:
                            drone_damage[target.unit_id] += dmg

                    self._emit(
                        category="FIRE_SHOT",
                        owner=ship.owner,
                        public_text=(
                            f"{ship.name} fires {w.weapon_id} ({w.weapon_type}) at {target.name} "
                            f"{loc}{cloak_tag} [R{raw_dist}, d6={raw_roll}{mod_tag}] -> {dmg} dmg"
                        ),
                        public_data={
                            "shooter_id": ship.unit_id,
                            "target_id": target.unit_id,
                            "weapon_id": w.weapon_id,
                            "weapon_type": w.weapon_type,
                            "shield": shield_num,
                            "range": raw_dist,
                            "effective_range": eff_dist,
                            "die_roll": raw_roll,
                            "ew_shift": shift,
                            "damage": dmg,
                        },
                    )
                elif w.weapon_type in ADD_TYPES:
                    w.ammo_remaining -= 1
                    to_hit = 5 if raw_dist <= 1 else (4 if raw_dist <= 3 else 3)
                    hit = raw_roll <= to_hit
                    dmg = (target.hp if target.weapon_type == "DRONE" else 4) if hit else 0
                    if hit and dmg > 0:
                        drone_damage[target.unit_id] += dmg

                    outcome = f"HIT ({dmg} dmg)" if hit else "MISS"
                    self._emit(
                        category="FIRE_SHOT",
                        owner=ship.owner,
                        public_text=(
                            f"{ship.name} fires {w.weapon_id} (ADD) at {target.name} "
                            f"[R{raw_dist}, d6={raw_roll}/<={to_hit}] -> {outcome} ({w.ammo_remaining} left)"
                        ),
                        public_data={
                            "shooter_id": ship.unit_id,
                            "target_id": target.unit_id,
                            "weapon_id": w.weapon_id,
                            "weapon_type": "ADD",
                            "range": raw_dist,
                            "die_roll": raw_roll,
                            "to_hit_needed": to_hit,
                            "hit": hit,
                            "damage": dmg,
                            "ammo_remaining": w.ammo_remaining,
                        },
                    )
                elif w.weapon_type in PLASMA_TYPES:
                    to_hit = self._plasma_bolt_to_hit(w.weapon_type, eff_dist)
                    hit = to_hit > 0 and mod_roll <= to_hit
                    bolt_dmg = (self._plasma_warhead_at_range(w.weapon_type, eff_dist) // 2) if hit else 0
                    if is_cloaked:
                        bolt_dmg //= 2
                    w.clear_charge()

                    if hit and bolt_dmg > 0:
                        if is_ship and shield_num is not None:
                            ship_volleys[(target.unit_id, shield_num)] += bolt_dmg
                        else:
                            drone_damage[target.unit_id] += bolt_dmg

                    outcome = f"HIT for {bolt_dmg} dmg" if hit else "MISS"
                    self._emit(
                        category="FIRE_SHOT",
                        owner=ship.owner,
                        public_text=(
                            f"{ship.name} fires {w.weapon_id} ({w.weapon_type} BOLT) at "
                            f"{target.name} {loc}{cloak_tag} [R{raw_dist}, d6={raw_roll}{mod_tag}/<={to_hit}] -> {outcome}"
                        ),
                        public_data={
                            "shooter_id": ship.unit_id,
                            "target_id": target.unit_id,
                            "weapon_id": w.weapon_id,
                            "weapon_type": f"{w.weapon_type}_BOLT",
                            "shield": shield_num,
                            "range": raw_dist,
                            "effective_range": eff_dist,
                            "die_roll": raw_roll,
                            "ew_shift": shift,
                            "to_hit_needed": to_hit,
                            "hit": hit,
                            "damage": bolt_dmg,
                        },
                    )
                else:
                    was_ovl = w.is_overloaded
                    loaded = w.energy_loaded
                    is_prox = bool(order.get("proximity")) and w.weapon_type == "PHOTON"
                    use_uim = bool(order.get("use_uim")) and w.weapon_type == "DISRUPTOR" and ship.has_uim and not ship.uim_burned_out
                    use_derfacs = w.weapon_type == "DISRUPTOR" and ship.has_derfacs and eff_dist > 15

                    lookup_dist = max(1, eff_dist - 3) if use_derfacs else eff_dist
                    shot = lookup_heavy_weapon_hit(
                        weapon_type=w.weapon_type,
                        effective_range=lookup_dist,
                        die_roll=1,
                        is_overloaded=was_ovl,
                        energy_loaded=loaded,
                        heavy_table=self.heavy_table,
                    )
                    w.clear_charge()

                    to_hit = min(5, shot.to_hit_needed + 1) if (is_prox and shot.to_hit_needed > 0) else shot.to_hit_needed
                    uim_mod = -1 if use_uim else 0
                    eff_roll = mod_roll + uim_mod
                    hit = to_hit > 0 and (eff_roll <= to_hit)

                    base_dmg = (shot.damage // 2) if is_prox else shot.damage
                    final_dmg = (base_dmg // 2 if is_cloaked else base_dmg) if hit else 0
                    if hit and final_dmg > 0:
                        if is_ship and shield_num is not None:
                            ship_volleys[(target.unit_id, shield_num)] += final_dmg
                        else:
                            drone_damage[target.unit_id] += final_dmg

                    mode_parts = ["OVLD" if was_ovl else ("PROX" if is_prox else "STD")]
                    if use_uim:
                        mode_parts.append("UIM")
                    if use_derfacs:
                        mode_parts.append("DERFACS")
                    mode_tag = " ".join(mode_parts)
                    uim_tag = " -1UIM" if use_uim else ""
                    outcome = f"HIT for {final_dmg} dmg" if hit else "MISS"

                    self._emit(
                        category="FIRE_SHOT",
                        owner=ship.owner,
                        public_text=(
                            f"{ship.name} fires {w.weapon_id} ({w.weapon_type} {mode_tag}) at "
                            f"{target.name} {loc}{cloak_tag} [R{raw_dist}, d6={raw_roll}{mod_tag}{uim_tag}/<={to_hit}] -> {outcome}"
                        ),
                        public_data={
                            "shooter_id": ship.unit_id,
                            "target_id": target.unit_id,
                            "weapon_id": w.weapon_id,
                            "weapon_type": w.weapon_type,
                            "overloaded": was_ovl,
                            "proximity": is_prox,
                            "use_uim": use_uim,
                            "use_derfacs": use_derfacs,
                            "energy_loaded": loaded,
                            "shield": shield_num,
                            "range": raw_dist,
                            "effective_range": eff_dist,
                            "die_roll": raw_roll,
                            "ew_shift": shift,
                            "to_hit_needed": to_hit,
                            "hit": hit,
                            "damage": final_dmg,
                        },
                    )

                    if use_uim and not ship.uim_burned_out:
                        burn_roll = self.rng.d6()
                        if burn_roll == 6:
                            ship.uim_burned_out = True
                            self._emit(
                                category="SYSTEM",
                                owner=ship.owner,
                                public_text=f"{ship.name}'s Klingon UIM BURNS OUT (burnout roll={burn_roll}) (E4.42)!",
                                public_data={"unit_id": ship.unit_id, "uim_burned_out": True, "die_roll": burn_roll},
                            )

        # Apply direct-fire damage to drones, plasma torpedoes, shuttles, and T-Bombs
        for drone_id, dmg in drone_damage.items():
            d = self.seeking_weapons[drone_id]
            if d.weapon_type in PLASMA_TYPES:
                d.damage_taken += dmg
                base_wh = self._plasma_warhead_at_range(d.weapon_type, d.hexes_traveled)
                d.warhead = max(0, base_wh - (d.damage_taken // 2))
                if d.warhead <= 0:
                    d.destroyed = True
                    text = f"{d.name} takes {dmg} dmg -> DISSIPATED!"
                else:
                    text = f"{d.name} takes {dmg} dmg (warhead reduced to {d.warhead})"
                self._emit(
                    category="DAMAGE",
                    owner=d.owner,
                    public_text=text,
                    public_data={
                        "target_id": d.unit_id,
                        "incoming_damage": dmg,
                        "warhead_remaining": d.warhead,
                        "target_destroyed": d.destroyed,
                    },
                )
            else:
                d.hp = max(0, d.hp - dmg)
                if d.hp <= 0:
                    d.destroyed = True
                    text = f"{d.name} takes {dmg} dmg -> DESTROYED!"
                else:
                    text = f"{d.name} takes {dmg} dmg ({d.hp}/{d.max_hp} HP remaining)"
                self._emit(
                    category="DAMAGE",
                    owner=d.owner,
                    public_text=text,
                    public_data={
                        "target_id": d.unit_id,
                        "incoming_damage": dmg,
                        "hp_remaining": d.hp,
                        "target_destroyed": d.destroyed,
                    },
                )
                if d.destroyed and d.weapon_type == "WILD_WEASEL":
                    self._deactivate_weasel(d, "destroyed by direct fire")

        for (target_id, shield_num), total_dmg in ship_volleys.items():
            target = self.units[target_id]
            shield_was_down = self._shield_is_down(target, shield_num)
            rep = apply_damage_volley(target, shield_num, total_dmg, self.rng, self.dac_table)
            self._emit_damage_event(target, rep, shield_was_down)

        self.pending_fire.clear()
        self._prune_inert_drones()
        self._prune_invalid_tractors()

        if len(self._active_owners()) <= 1:
            self.phase = "GAME_OVER"
            survivors = [u.name for u in self.units.values() if not u.destroyed]
            self._emit(
                category="GAME_OVER",
                public_text=f"Battle concluded. Surviving unit(s): {survivors or ['None']}. Full EAF audit unlocked (B3.5).",
                public_data={"survivors": survivors},
            )
            return

        if self.impulse < 32:
            self._begin_impulse(self.impulse + 1)
        else:
            self._end_turn()

    def _emit_damage_event(
        self,
        target: ShipRuntime,
        rep: DamageReport,
        shield_was_down: bool,
    ) -> None:
        internals_list = [h["system"] for h in rep.internal_hits]
        internals_str = f", {len(internals_list)} internal [{', '.join(internals_list)}]" if internals_list else ""

        priv_parts: list[str] = []
        if rep.absorbed_by_general:
            priv_parts.append(f"-{rep.absorbed_by_general} gen reinf")
        if rep.absorbed_by_specific:
            priv_parts.append(f"-{rep.absorbed_by_specific} spec reinf")
        if rep.shield_damage or not priv_parts:
            priv_parts.append(f"-{rep.shield_damage} shd")
        if rep.armor_damage:
            priv_parts.append(f"-{rep.armor_damage} armor")
        private_text = (
            f"{target.name} S#{rep.shield_num} volley ({rep.incoming_damage} dmg): "
            f"{', '.join(priv_parts)}{internals_str}"
        )

        if shield_was_down:
            pub_parts: list[str] = []
            if rep.absorbed_by_general:
                pub_parts.append(f"{rep.absorbed_by_general} blocked by general reinforcement")
            if rep.armor_damage:
                pub_parts.append(f"-{rep.armor_damage} armor")
            if not pub_parts and not internals_list:
                pub_parts.append("no effect")
            public_text = (
                f"{target.name} S#{rep.shield_num} (down) volley ({rep.incoming_damage} dmg): "
                f"{', '.join(pub_parts)}{internals_str}"
            )
        else:
            if rep.shield_damage == 0 and rep.armor_damage == 0 and not internals_list:
                public_text = f"{target.name} S#{rep.shield_num} volley ({rep.incoming_damage} dmg): shield undamaged"
            else:
                pub_parts = [f"-{rep.shield_damage} shd"]
                if rep.armor_damage:
                    pub_parts.append(f"-{rep.armor_damage} armor")
                public_text = (
                    f"{target.name} S#{rep.shield_num} volley ({rep.incoming_damage} dmg): "
                    f"{', '.join(pub_parts)}{internals_str}"
                )

        public_data: dict[str, Any] = {
            "target_id": target.unit_id,
            "shield": rep.shield_num,
            "incoming_damage": rep.incoming_damage,
            "shield_damage": rep.shield_damage,
            "armor_damage": rep.armor_damage,
            "internal_hits": list(rep.internal_hits),
            "target_destroyed": rep.target_destroyed,
        }
        if shield_was_down and rep.absorbed_by_general:
            public_data["absorbed_by_general"] = rep.absorbed_by_general

        private_data = {
            **public_data,
            "absorbed_by_general": rep.absorbed_by_general,
            "absorbed_by_specific": rep.absorbed_by_specific,
        }

        has_hidden_reinf = (rep.absorbed_by_specific > 0) or (rep.absorbed_by_general > 0 and not shield_was_down)
        self._emit(
            category="DAMAGE",
            owner=target.owner,
            public_text=public_text,
            public_data=public_data,
            private_text=private_text if has_hidden_reinf else None,
            private_data=private_data if has_hidden_reinf else None,
        )

    def _resolve_target_shield(self, shooter: ShipRuntime, target: ShipRuntime) -> int:
        if shooter.pos == target.pos:
            bearing = self.same_hex_bearings.get((target.unit_id, shooter.unit_id), Facing.A)
            rel = (int(bearing) - int(target.facing)) % 6
            return rel + 1

        nm = next_mover_for_lookahead(
            current_impulse=self.impulse,
            target_speed=target.practical_speed,
            attacker_speed=shooter.practical_speed,
            target_turn_cat=target.turn_mode_category,
            attacker_turn_cat=shooter.turn_mode_category,
        )
        res = resolve_shield_hit(
            target_pos=target.pos,
            target_facing=target.facing,
            attacker_pos=shooter.pos,
            attacker_facing=shooter.facing,
            next_mover=nm,
            target_reversing=(target.direction == "REVERSE"),
            attacker_reversing=(shooter.direction == "REVERSE"),
        )
        if res.resolved_shield is not None:
            return res.resolved_shield
        return max(res.candidates, key=lambda s: target.shields.get(s, 0))

    def _end_turn(self) -> None:
        completed_turn = self.turn
        for ship in self.units.values():
            ship.prev_practical_speed = ship.practical_speed
            ship.prev_direction = ship.direction
            ship.reserve_power = Fraction(0)
            ship.tractor_energy = Fraction(0)
            ship.transporters_used_this_turn = 0
            ship.labs_used_this_turn = 0
            self._clear_tractor_link(ship)
            self._resolve_boarding_combat()
            ship.em_decel_active = False
            ship.erratic_maneuvers = False
            ship.mid_turn_speed_changed = False
            ship.het_count_this_turn = 0
            ship.het_broken_down = False
            ship.tac_used_this_impulse = False
            ship.ecm = 0
            ship.eccm = 0
            ship.general_reinforcement_pts = 0
            ship.specific_reinforcement.clear()
            for w in ship.weapons:
                w.fired_this_turn = False
                if w.weapon_type == "DISRUPTOR":
                    w.clear_charge()

        if self.turn_limit is not None and completed_turn >= self.turn_limit:
            self.phase = "GAME_OVER"
            survivors = [u.name for u in self.units.values() if not u.destroyed]
            self._emit(
                category="GAME_OVER",
                public_text=f"Turn limit ({self.turn_limit}) reached. Surviving unit(s): {survivors or ['None']}. Full EAF audit unlocked (B3.5).",
                public_data={"survivors": survivors, "turn_limit": self.turn_limit},
            )
            return

        self.turn += 1
        self.impulse = 1
        self.phase = "1_ENERGY_ALLOCATION"
        self._emit(
            category="TURN",
            public_text=f"Turn {completed_turn} complete. Begin Turn {self.turn} Energy Allocation.",
            public_data={"completed_turn": completed_turn, "next_turn": self.turn},
        )

    # ------------------------------------------------------------------
    # Log Queries, Shot Preview & Fog-of-War Snapshot Projection
    # ------------------------------------------------------------------
    def get_combat_log(
        self,
        role: Role,
        *,
        after_seq: int = 0,
        limit: int | None = None,
        reveal_all: bool | None = None,
    ) -> list[dict[str, Any]]:
        unseal = (self.phase == "GAME_OVER") if reveal_all is None else reveal_all
        return self.combat_log.project(role, after_seq=after_seq, limit=limit, reveal_all=unseal)

    def preview_shot(self, payload: dict[str, Any]) -> dict[str, Any]:
        shooter = self.units.get(payload.get("shooter_id", ""))
        target = self._lookup_target(payload.get("target_id", ""))
        arc = FiringArc(payload.get("arc", "FA"))
        if not shooter or not target:
            return {"type": "ERROR", "message": "Invalid shooter or target ID."}

        dist = shooter.pos.distance_to(target.pos)
        lof = [h.to_sfb() for step in line_of_fire(shooter.pos, target.pos) for h in step] or [shooter.pos.to_sfb()]
        shift = self._total_fire_shift(shooter, target)
        blocked_planet = self._has_planet_on_lof(shooter.pos, target.pos)
        asteroid_shift = self._asteroid_fire_shift(shooter.pos, target.pos)

        if isinstance(target, SeekingWeaponRuntime):
            bearing = shooter.facing if dist == 0 else None
            return {
                "type": "SHOT_PREVIEW",
                "range": dist,
                "effective_range": dist,
                "ew_shift": shift,
                "blocked_by_planet": blocked_planet,
                "asteroid_shift": asteroid_shift,
                "target_cloaked": False,
                "arc": arc.value,
                "in_arc": in_firing_arc(shooter.pos, shooter.facing, target.pos, arc, bearing),
                "shield_hit": None,
                "shield_candidates": [],
                "shield_rule": "SEEKING_NO_SHIELDS (D3.0)",
                "lof_hexes": lof,
            }

        eff_dist = dist + (5 if target.cloaked else 0)
        bearing = self.same_hex_bearings.get((shooter.unit_id, target.unit_id))
        if dist == 0:
            return {
                "type": "SHOT_PREVIEW",
                "range": 0,
                "effective_range": eff_dist,
                "ew_shift": shift,
                "blocked_by_planet": blocked_planet,
                "asteroid_shift": asteroid_shift,
                "target_cloaked": target.cloaked,
                "arc": arc.value,
                "in_arc": True if bearing is None else in_firing_arc(shooter.pos, shooter.facing, target.pos, arc, bearing),
                "shield_hit": self._resolve_target_shield(shooter, target),
                "shield_rule": "D3.42",
                "lof_hexes": [shooter.pos.to_sfb()],
            }

        nm = next_mover_for_lookahead(
            self.impulse,
            target.practical_speed,
            shooter.practical_speed,
            target.turn_mode_category,
            shooter.turn_mode_category,
        )
        res = resolve_shield_hit(
            target.pos, target.facing, shooter.pos, shooter.facing, next_mover=nm,
            target_reversing=(target.direction == "REVERSE"),
            attacker_reversing=(shooter.direction == "REVERSE"),
        )
        return {
            "type": "SHOT_PREVIEW",
            "range": dist,
            "effective_range": eff_dist,
            "ew_shift": shift,
            "blocked_by_planet": blocked_planet,
            "asteroid_shift": asteroid_shift,
            "target_cloaked": target.cloaked,
            "arc": arc.value,
            "in_arc": in_firing_arc(shooter.pos, shooter.facing, target.pos, arc),
            "shield_candidates": list(res.candidates),
            "shield_hit": res.resolved_shield,
            "shield_rule": res.rule_applied,
            "lof_hexes": lof,
        }

    def project_for(self, role: Role) -> dict[str, Any]:
        projected_units = []
        active_batch = self.move_batches[0] if (self.phase == "6A_MOVEMENT" and self.move_batches) else []
        tick = self.current_tick

        for u in self.units.values():
            data = u.public_dict(self.impulse)
            if role == u.owner:
                data["private"] = u.private_dict(tick, self.heavy_table, self.seeking_table)
                if u.unit_id in active_batch and u.unit_id not in self.pending_moves:
                    data["legal_moves"] = u.legal_moves(self.impulse)
                else:
                    data["legal_moves"] = []
            projected_units.append(data)

        return {
            "type": "STATE_SNAPSHOT",
            "match_id": self.match_id,
            "scenario_id": self.scenario_id,
            "factions": sorted(self._active_owners()),
            "role": role,
            "map": {"cols": self.map_cols, "rows": self.map_rows},
            "terrain": dict(self.terrain),
            "turn": self.turn,
            "impulse": self.impulse,
            "phase": self.phase,
            "units": projected_units,
            "seeking_weapons": [d.public_dict(role) for d in self._active_drones()],
            "active_movers": active_batch,
            "eaf_locked_roles": self._eaf_locked_roles(),
            "eaf_locked_units": sorted(self.pending_eafs.keys()),
            "activity_barrier": {
                "locked_roles": sorted(self.pending_activity.keys()),
                "my_launches": self.pending_activity.get(role) if role != "TABLE" else None,
            },
            "fire_barrier": {
                "locked_roles": sorted(self.pending_fire.keys()),
                "my_orders": self.pending_fire.get(role) if role != "TABLE" else None,
            },
            "auto_pass_above_range": self.auto_pass_above_range.get(role) if role != "TABLE" else None,
            "latest_event_seq": self.combat_log.latest_seq,
            "recent_events": self.get_combat_log(role, limit=25),
            "end_game_proposals": sorted(self.end_game_proposals),
        }