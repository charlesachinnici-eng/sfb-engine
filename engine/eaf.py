from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from fractions import Fraction
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, Field


def _to_fraction(value: object) -> Fraction:
    if isinstance(value, Fraction):
        return value
    if isinstance(value, (int, str)):
        return Fraction(value)
    if isinstance(value, float):
        return Fraction(str(value))
    raise TypeError(f"Cannot convert {value!r} to Fraction")


Energy = Annotated[Fraction, BeforeValidator(_to_fraction)]


# Lookup tables from (B3.3) and (D3.32)
LIFE_SUPPORT_COST: dict[int, Fraction] = {
    1: Fraction(3),
    2: Fraction(3, 2),
    3: Fraction(1),
    4: Fraction(1, 2),
    5: Fraction(0),
}

SHIELD_COSTS: dict[int, tuple[Fraction, Fraction]] = {
    # size_class: (minimum_cost, full_total_cost)
    1: (Fraction(2), Fraction(7)),
    2: (Fraction(1), Fraction(4)),
    3: (Fraction(1), Fraction(2)),
    4: (Fraction(1, 2), Fraction(1)),
    5: (Fraction(1, 2), Fraction(1)),
}


class ShieldLevel(str, Enum):
    OFF = "OFF"
    MINIMUM = "MINIMUM"
    FULL = "FULL"


class FireControlLevel(str, Enum):
    INACTIVE = "INACTIVE"
    LOW_POWERED = "LOW_POWERED"  # 0.5 energy (D6.7)
    ACTIVE = "ACTIVE"            # 1.0 energy (D6.6)


class WeaponAllocation(BaseModel):
    weapon_id: str
    energy: Energy = Field(default=Fraction(0), ge=0)
    uses_warp_power: bool = False


class EAFSubmission(BaseModel):
    """Player's secret Phase 1 Energy Allocation submission (B3.1)."""

    turn: int = Field(ge=1)
    life_support: Energy = Field(default=Fraction(0), ge=0)
    fire_control: FireControlLevel = FireControlLevel.ACTIVE
    phasers: Energy = Field(default=Fraction(0), ge=0)
    heavy_weapons: list[WeaponAllocation] = Field(default_factory=list)

    shield_level: ShieldLevel = ShieldLevel.FULL
    general_reinforcement: Energy = Field(default=Fraction(0), ge=0)
    specific_reinforcement: dict[int, Energy] = Field(default_factory=dict)

    warp_movement: Energy = Field(default=Fraction(0), ge=0)
    impulse_movement: Energy = Field(default=Fraction(0), ge=0)
    direction: Literal["FORWARD", "REVERSE"] = "FORWARD"
    braking_warp: Energy = Field(default=Fraction(0), ge=0)
    braking_impulse: Energy = Field(default=Fraction(0), ge=0)

    warp_tac_count: int = Field(default=0, ge=0, le=4)
    sublight_tac: bool = False
    het_count: int = Field(default=0, ge=0, le=4)

    damage_control: Energy = Field(default=Fraction(0), ge=0)
    tractor: Energy = Field(default=Fraction(0), ge=0)
    recharge_batteries: Energy = Field(default=Fraction(0), ge=0)
    reserve_power: Energy = Field(default=Fraction(0), ge=0)
    ecm: Energy = Field(default=Fraction(0), ge=0)
    eccm: Energy = Field(default=Fraction(0), ge=0)
    cloak: bool = False
    cloak_energy: Energy = Field(default=Fraction(0), ge=0)
    damage_control: Energy = Field(default=Fraction(0), ge=0)
    tractors: Energy = Field(default=Fraction(0), ge=0)
    transporters: Energy = Field(default=Fraction(0), ge=0)
    misc: dict[str, Energy] = Field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ShipTurnContext:
    """Authoritative ship state snapshot at the start of Phase 1."""

    size_class: int
    move_cost: Fraction
    available_warp: int
    available_impulse: int
    available_reactor: int
    charged_batteries: Fraction
    discharged_battery_capacity: Fraction
    prev_practical_speed: int
    prev_direction: Literal["FORWARD", "REVERSE"]
    shield_boxes_remaining: dict[int, int]
    dropped_shields: set[int] = field(default_factory=set)
    is_crippled: bool = False
    fractional_accounting: bool = False  # (B3.2) Advanced toggle
    warp_only_weapon_ids: set[str] = field(default_factory=set)


@dataclass(frozen=True, slots=True)
class EAFValidationResult:
    valid: bool
    errors: list[str]
    practical_speed: int
    total_power_used: Fraction
    generated_power: Fraction
    battery_power_used: Fraction
    general_reinforcement_points: int


def _round_cost(cost: Fraction, fractional_accounting: bool) -> Fraction:
    """Without (B3.2), individual fractional energy outlays round up (B3.21)."""
    if fractional_accounting or cost.denominator == 1:
        return cost
    return Fraction(math.ceil(cost))


def validate_eaf(eaf: EAFSubmission, ctx: ShipTurnContext) -> EAFValidationResult:
    """Validate an Energy Allocation Form against SFB Phase 1 rules."""
    errors: list[str] = []
    fa = ctx.fractional_accounting
    generated = Fraction(ctx.available_warp + ctx.available_impulse + ctx.available_reactor)

    # 1. Life Support (B3.1 #7, B3.3)
    req_ls = Fraction(0) if ctx.is_crippled else _round_cost(LIFE_SUPPORT_COST[ctx.size_class], fa)
    if generated >= req_ls and eaf.life_support < req_ls:
        errors.append(f"(B3.3) Life support requires {req_ls} power (allocated {eaf.life_support}).")

    # 2. Fire Control (B3.1 #8, D6.6, D6.7)
    fc_cost_map = {
        FireControlLevel.INACTIVE: Fraction(0),
        FireControlLevel.LOW_POWERED: _round_cost(Fraction(1, 2), fa),
        FireControlLevel.ACTIVE: Fraction(1),
    }
    fc_cost = fc_cost_map[eaf.fire_control]

    # 3. Shields & Reinforcement (D3.32, D3.34)
    min_sh, full_sh = SHIELD_COSTS[ctx.size_class]
    if eaf.shield_level == ShieldLevel.OFF:
        shield_cost = Fraction(0)
        if eaf.general_reinforcement > 0 or any(v > 0 for v in eaf.specific_reinforcement.values()):
            errors.append("(D3.34) Shields must be at least MINIMUM to allocate reinforcement.")
    elif eaf.shield_level == ShieldLevel.MINIMUM:
        shield_cost = _round_cost(min_sh, fa)  # Matches (D3.321) for SC 4-5
    else:
        shield_cost = full_sh

    for sh_num, amt in eaf.specific_reinforcement.items():
        if sh_num not in range(1, 7):
            errors.append(f"(D3.11) Invalid shield number: {sh_num}.")
            continue
        if amt < 0:
            errors.append(f"(D3.342) Negative reinforcement on shield #{sh_num}.")
        elif amt > 0:
            if ctx.shield_boxes_remaining.get(sh_num, 0) <= 0 or sh_num in ctx.dropped_shields:
                errors.append(f"(D3.343) Shield #{sh_num} is down or dropped and cannot be reinforced.")

    # 4. Impulse Movement / Braking / Sublight TAC cap (C2.111, C5.12)
    impulse_sublight_tac = Fraction(1) if eaf.sublight_tac else Fraction(0)
    impulse_move_total = eaf.impulse_movement + eaf.braking_impulse + impulse_sublight_tac
    if impulse_move_total > 1:
        errors.append("(C2.111) Max 1 impulse energy total for movement, braking, and sublight TAC.")
    if impulse_move_total > ctx.available_impulse:
        errors.append(f"(C2.11) Impulse movement/TAC ({impulse_move_total}) exceeds impulse boxes ({ctx.available_impulse}).")
    if eaf.impulse_movement not in (Fraction(0), Fraction(1)):
        errors.append("(C2.111) Impulse movement allocation must be 0 or 1.")

    # 5. Warp Movement & Practical Speed (C2.112, C2.12, C2.16, C2.21)
    if ctx.move_cost == 0:
        if eaf.warp_movement > 0:
            errors.append("Stationary units (move_cost 0) cannot allocate warp movement.")
        warp_mp_raw = Fraction(0)
    else:
        warp_mp_raw = eaf.warp_movement / ctx.move_cost
    if warp_mp_raw.denominator != 1:
        errors.append(
            f"(C2.12) Warp movement energy ({eaf.warp_movement}) must produce a whole number "
            f"of hexes at movement cost {ctx.move_cost}."
        )
    warp_mp = int(warp_mp_raw)
    if warp_mp > 30:
        errors.append(f"(C2.112) Warp engines cannot generate more than 30 movement points (got {warp_mp}).")

    practical_speed = warp_mp + int(eaf.impulse_movement)
    if practical_speed > 31:
        errors.append(f"(C2.16) Practical speed cannot exceed 31 (got {practical_speed}).")

    if (eaf.warp_tac_count > 0 or eaf.sublight_tac) and practical_speed > 0:
        errors.append("(C5.41) Tactical maneuvers require a practical speed of 0.")

    # 6. Direction Reversal & Acceleration Limits (C2.21, C3.52)
    reversing_now = (
        ctx.prev_practical_speed > 0
        and practical_speed > 0
        and eaf.direction != ctx.prev_direction
    )
    braking_warp_hexes = (eaf.braking_warp / ctx.move_cost) if ctx.move_cost > 0 else Fraction(0)
    braking_hexes = braking_warp_hexes + eaf.braking_impulse
    if reversing_now:
        req_braking_warp_eq = Fraction(ctx.prev_practical_speed) * ctx.move_cost
        # 1 point of braking may come from impulse (worth 1 hex regardless of move_cost)
        braking_hexes = (eaf.braking_warp / ctx.move_cost) + eaf.braking_impulse
        if braking_hexes < ctx.prev_practical_speed:
            errors.append(
                f"(C3.52) Reversing from speed {ctx.prev_practical_speed} requires "
                f"{ctx.prev_practical_speed} movement points of braking energy "
                f"(or use Quick Reverse C3.6)."
            )
        base_speed_for_accel = 0  # (C2.232)
    else:
        base_speed_for_accel = ctx.prev_practical_speed

    max_accel_speed = min(31, base_speed_for_accel + max(base_speed_for_accel, 10))
    if practical_speed > max_accel_speed:
        errors.append(
            f"(C2.21) Practical speed {practical_speed} exceeds acceleration limit "
            f"{max_accel_speed} from previous speed {base_speed_for_accel}."
        )

    # 7. Warp-Only Power Budget (C2.11, C5.22, C6.21, A5.0)
    warp_tac_energy = Fraction(eaf.warp_tac_count) * ctx.move_cost
    het_energy = Fraction(eaf.het_count * 5) * ctx.move_cost
    warp_weapon_energy = Fraction(0)
    total_heavy_weapon_energy = Fraction(0)
    for w in eaf.heavy_weapons:
        w_energy = _round_cost(w.energy, fa)
        total_heavy_weapon_energy += w_energy
        if w.uses_warp_power or w.weapon_id in ctx.warp_only_weapon_ids:
            warp_weapon_energy += w_energy

    warp_only_total = (
        eaf.warp_movement
        + eaf.braking_warp
        + warp_tac_energy
        + het_energy
        + warp_weapon_energy
    )
    if warp_only_total > ctx.available_warp:
        errors.append(
            f"(C2.11/C6.22) Warp-only allocations ({warp_only_total}) exceed "
            f"available warp engines ({ctx.available_warp})."
        )

    # 8. Battery Recharge & Grand Total Check (B3.1 #5, #6, #16, #20, #21)
    if eaf.recharge_batteries > ctx.discharged_battery_capacity:
        errors.append(
            f"(B3.1 #16) Battery recharge ({eaf.recharge_batteries}) exceeds "
            f"discharged capacity ({ctx.discharged_battery_capacity})."
        )

    specific_reinf_total = sum(eaf.specific_reinforcement.values(), Fraction(0))
    misc_total = sum((_round_cost(v, fa) for v in eaf.misc.values()), Fraction(0))

    total_used = (
        _round_cost(eaf.life_support, fa)
        + fc_cost
        + _round_cost(eaf.phasers, fa)
        + total_heavy_weapon_energy
        + shield_cost
        + _round_cost(eaf.general_reinforcement, fa)
        + specific_reinf_total
        + eaf.warp_movement
        + eaf.impulse_movement
        + eaf.braking_warp
        + eaf.braking_impulse
        + warp_tac_energy
        + impulse_sublight_tac
        + het_energy
        + _round_cost(eaf.damage_control, fa)
        + eaf.recharge_batteries
        + eaf.reserve_power
        + eaf.ecm
        + eaf.eccm
        + eaf.cloak_energy
        + eaf.damage_control
        + eaf.tractor
        + _round_cost(eaf.tractors, fa)
        + _round_cost(eaf.transporters, fa)
        + misc_total
    )

    battery_used = max(Fraction(0), total_used - generated)
    if battery_used > 0 and eaf.recharge_batteries > 0:
        errors.append("(H5.0) Cannot simultaneously discharge and recharge batteries in the same phase.")
    if battery_used > ctx.charged_batteries:
        errors.append(
            f"(B3.1 #20) Total energy ({total_used}) exceeds generated power ({generated}) "
            f"+ charged batteries ({ctx.charged_batteries})."
        )

    # General reinforcement provides 1 shield point per 2 energy, rounded down (D3.341)
    gen_reinf_points = int(eaf.general_reinforcement // 2)

    return EAFValidationResult(
        valid=len(errors) == 0,
        errors=errors,
        practical_speed=practical_speed,
        total_power_used=total_used,
        generated_power=generated,
        battery_power_used=battery_used,
        general_reinforcement_points=gen_reinf_points,
    )