from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, IntEnum
from typing import Callable, Iterable, Literal


class Facing(IntEnum):
    """Map directions A-F clockwise starting from North (C1.21)."""

    A = 0  # North      (0, -1, +1)
    B = 1  # Northeast  (+1, -1, 0)
    C = 2  # Southeast  (+1, 0, -1)
    D = 3  # South      (0, +1, -1)
    E = 4  # Southwest  (-1, +1, 0)
    F = 5  # Northwest  (-1, 0, +1)

    def turn_right(self, steps: int = 1) -> Facing:
        return Facing((int(self) + steps) % 6)

    def turn_left(self, steps: int = 1) -> Facing:
        return Facing((int(self) - steps) % 6)

    def opposite(self) -> Facing:
        return Facing((int(self) + 3) % 6)

    @classmethod
    def from_str(cls, label: str) -> Facing:
        return cls[label.strip().upper()]


# Cube direction vectors matching Facing.A through Facing.F
_DIR_VECTORS: tuple[tuple[int, int, int], ...] = (
    (0, -1, 1),   # A (Shield #1)
    (1, -1, 0),   # B (Shield #2)
    (1, 0, -1),   # C (Shield #3)
    (0, 1, -1),   # D (Shield #4)
    (-1, 1, 0),   # E (Shield #5)
    (-1, 0, 1),   # F (Shield #6)
)


@dataclass(frozen=True, slots=True)
class Hex:
    """Immutable axial/cube hex coordinate (q + r + s == 0).

    Standard SFB maps place odd-numbered columns ABOVE even-numbered
    columns (A3.221), which corresponds to flat-top 'even-q' offset coordinates.
    """

    q: int
    r: int

    @property
    def s(self) -> int:
        return -self.q - self.r

    @classmethod
    def from_offset(cls, col: int, row: int) -> Hex:
        """Convert SFB odd-up (col, row) to axial (q, r)."""
        q = col
        r = row - (col + (col & 1)) // 2
        return cls(q, r)

    @classmethod
    def from_sfb(cls, code: str) -> Hex:
        """Parse a 4-digit SFB hex string like '0925' or '4002'."""
        cleaned = code.strip()
        if len(cleaned) != 4 or not cleaned.isdigit():
            raise ValueError(f"Invalid SFB hex code: {code!r}")
        return cls.from_offset(int(cleaned[:2]), int(cleaned[2:]))

    def to_offset(self) -> tuple[int, int]:
        """Convert axial (q, r) back to SFB odd-up (col, row)."""
        col = self.q
        row = self.r + (self.q + (self.q & 1)) // 2
        return col, row

    def to_sfb(self) -> str:
        """Format as standard 4-digit SFB coordinate (e.g., '0925')."""
        col, row = self.to_offset()
        return f"{col:02d}{row:02d}"

    def __add__(self, other: Hex) -> Hex:
        return Hex(self.q + other.q, self.r + other.r)

    def __sub__(self, other: Hex) -> Hex:
        return Hex(self.q - other.q, self.r - other.r)

    def distance_to(self, other: Hex) -> int:
        """True range in hexes (D1.4)."""
        dq = self.q - other.q
        dr = self.r - other.r
        ds = self.s - other.s
        return max(abs(dq), abs(dr), abs(ds))

    def step(self, facing: Facing, distance: int = 1) -> Hex:
        """Move forward along facing (C1.22)."""
        dq, dr, _ = _DIR_VECTORS[int(facing)]
        return Hex(self.q + dq * distance, self.r + dr * distance)

    def step_reverse(self, facing: Facing, distance: int = 1) -> Hex:
        """Move in reverse without changing facing (C3.5)."""
        return self.step(facing.opposite(), distance)

    def sideslip(self, facing: Facing, side: Literal["L", "R"]) -> Hex:
        """Sideslip one hex forward-left or forward-right while keeping facing (C4.2)."""
        slip_dir = facing.turn_left(1) if side == "L" else facing.turn_right(1)
        return self.step(slip_dir, 1)

    def rotate_ccw(self, steps: int) -> Hex:
        """Rotate this relative vector counter-clockwise by steps * 60 degrees."""
        q, r, s = self.q, self.r, self.s
        for _ in range(steps % 6):
            q, r, s = -s, -q, -r
        return Hex(q, r)

    def to_local(self, origin: Hex, origin_facing: Facing) -> Hex:
        """Transform self into origin's local frame as if origin faced A."""
        rel = self - origin
        return rel.rotate_ccw(int(origin_facing))


# ---------------------------------------------------------------------------
# Line of Fire (D1.4)
# ---------------------------------------------------------------------------

def _cube_round(fq: float, fr: float, fs: float) -> Hex:
    rq, rr, rs = round(fq), round(fr), round(fs)
    dq, dr, ds = abs(rq - fq), abs(rr - fr), abs(rs - fs)
    if dq > dr and dq > ds:
        rq = -rr - rs
    elif dr > ds:
        rr = -rq - rs
    return Hex(rq, rr)


def line_of_fire(origin: Hex, target: Hex) -> list[tuple[Hex, ...]]:
    """Trace center-to-center Line of Fire from origin to target (D1.4).

    Returns a list of steps (excluding origin, including target). Each step is:
      - a 1-tuple (hex,) when the line passes through the hex interior
      - a 2-tuple (hex_a, hex_b) when the line runs exactly along the shared
        hex side between two hexes (allowing terrain rules to check edge grazing).
    """
    n = origin.distance_to(target)
    if n == 0:
        return []

    # Balanced dual-epsilon nudge (1e-6 + 2e-6 - 3e-6 == 0) catches exact spines
    # across all three cube axes.
    eq, er, es = 1e-6, 2e-6, -3e-6
    steps: list[tuple[Hex, ...]] = []

    for i in range(1, n + 1):
        t = i / n
        fq = origin.q + (target.q - origin.q) * t
        fr = origin.r + (target.r - origin.r) * t
        fs = origin.s + (target.s - origin.s) * t

        h_pos = _cube_round(fq + eq, fr + er, fs + es)
        h_neg = _cube_round(fq - eq, fr - er, fs - es)
        if h_pos == h_neg:
            steps.append((h_pos,))
        else:
            steps.append((h_pos, h_neg))
    return steps


# ---------------------------------------------------------------------------
# Firing Arcs (D2.0)
# ---------------------------------------------------------------------------

class FiringArc(str, Enum):
    """Standard 60-degree, combined, and hemispheric arcs (D2.1, D2.2, D2.31)."""

    LF = "LF"
    RF = "RF"
    L = "L"
    R = "R"
    LR = "LR"
    RR = "RR"

    FA = "FA"    # LF + RF
    FX = "FX"    # L + LF + RF + R
    RA = "RA"    # LR + RR
    RX = "RX"    # L + LR + RR + R
    LS = "LS"    # LF + L + LR
    RS = "RS"    # RF + R + RR
    FH = "FH"    # Front hemisphere (D2.31)
    RH = "RH"    # Rear hemisphere (D2.31)
    ALL = "360"  # 360-degree arc (D2.13)


_BASIC_ARC_CHECKS: dict[FiringArc, Callable[[int, int, int], bool]] = {
    FiringArc.RF: lambda q, r, s: q >= 0 and s >= 0,
    FiringArc.R:  lambda q, r, s: r <= 0 and s <= 0,
    FiringArc.RR: lambda q, r, s: q >= 0 and r >= 0,
    FiringArc.LR: lambda q, r, s: q <= 0 and s <= 0,
    FiringArc.L:  lambda q, r, s: r >= 0 and s >= 0,
    FiringArc.LF: lambda q, r, s: q <= 0 and r <= 0,
}

_COMBINED_ARCS: dict[FiringArc, tuple[FiringArc, ...]] = {
    FiringArc.FA: (FiringArc.LF, FiringArc.RF),
    FiringArc.FX: (FiringArc.L, FiringArc.LF, FiringArc.RF, FiringArc.R),
    FiringArc.RA: (FiringArc.LR, FiringArc.RR),
    FiringArc.RX: (FiringArc.L, FiringArc.LR, FiringArc.RR, FiringArc.R),
    FiringArc.LS: (FiringArc.LF, FiringArc.L, FiringArc.LR),
    FiringArc.RS: (FiringArc.RF, FiringArc.R, FiringArc.RR),
}


def in_firing_arc(
    shooter_pos: Hex,
    shooter_facing: Facing,
    target_pos: Hex,
    arcs: FiringArc | Iterable[FiringArc],
    same_hex_bearing: Facing | None = None,
) -> bool:
    """Return True if target_pos is inside any of the given firing arcs (D2.0).

    For Range 0 (same hex), pass `same_hex_bearing` — the map direction from
    shooter toward target established when the units entered the hex (D3.42).
    """
    arc_list = (arcs,) if isinstance(arcs, FiringArc) else tuple(arcs)
    if FiringArc.ALL in arc_list:
        return True

    if shooter_pos == target_pos:
        if same_hex_bearing is None:
            raise ValueError(
                "same_hex_bearing is required to check firing arcs at Range 0 (D3.42)."
            )
        local = Hex(0, 0).step(same_hex_bearing).rotate_ccw(int(shooter_facing))
    else:
        local = target_pos.to_local(shooter_pos, shooter_facing)

    q, r, s = local.q, local.r, local.s

    for arc in arc_list:
        if arc in _BASIC_ARC_CHECKS:
            if _BASIC_ARC_CHECKS[arc](q, r, s):
                return True
        elif arc in _COMBINED_ARCS:
            if any(_BASIC_ARC_CHECKS[sub](q, r, s) for sub in _COMBINED_ARCS[arc]):
                return True
        elif arc == FiringArc.FH:
            # Horizontal midline has r - s == 0; forward hexes have r - s < 0
            if (r - s) <= 0:
                return True
        elif arc == FiringArc.RH:
            if (r - s) >= 0:
                return True
    return False


# ---------------------------------------------------------------------------
# Shield Facing & Spine Lookahead (D3.11, D3.402, D3.41, D3.43)
# ---------------------------------------------------------------------------

def _shield_dot(local_vec: Hex, shield: int) -> int:
    """Proportional 2D Euclidean dot product between local_vec and shield 1..6."""
    dq, dr, ds = _DIR_VECTORS[shield - 1]
    return local_vec.q * dq + local_vec.r * dr + local_vec.s * ds


def raw_shield_candidates(
    target_pos: Hex,
    target_facing: Facing,
    attacker_pos: Hex,
) -> tuple[int, ...]:
    """Return the shield(s) (1-6) crossed by the center-to-center line of fire.

    Returns a 1-tuple for an unambiguous hit, or a sorted 2-tuple (e.g. (3, 4))
    when the line of fire runs exactly along a hex spine (D3.41).
    """
    if target_pos == attacker_pos:
        raise ValueError("Use same-hex relative facing rules (D3.42) for Range 0.")

    local = attacker_pos.to_local(target_pos, target_facing)
    scores = {sh: _shield_dot(local, sh) for sh in range(1, 7)}
    best = max(scores.values())
    return tuple(sh for sh in range(1, 7) if scores[sh] == best)


class NextMover(str, Enum):
    TARGET = "TARGET"
    ATTACKER = "ATTACKER"
    BOTH = "BOTH"
    NEITHER = "NEITHER"  # e.g., Impulse #32 or both units stationary (D3.43-C)


@dataclass(frozen=True, slots=True)
class ShieldResolution:
    """Result of resolving which shield takes damage (D3.4)."""

    candidates: tuple[int, ...]
    resolved_shield: int | None  # None means fall back to D3.43-C agreement
    rule_applied: str

    @property
    def is_ambiguous(self) -> bool:
        return self.resolved_shield is None


def resolve_shield_hit(
    target_pos: Hex,
    target_facing: Facing,
    attacker_pos: Hex,
    attacker_facing: Facing,
    next_mover: NextMover = NextMover.NEITHER,
    target_reversing: bool = False,
    attacker_reversing: bool = False,
) -> ShieldResolution:
    """Determine which shield (1-6) of target is struck by direct fire (D3.4).

    Implements:
      - Direct interior hits (D3.402)
      - 1-hex forward lookahead for hex-spine ties (D3.41)
      - Simultaneous movement fallback to target-only movement (D3.43-A)
      - Infinitesimal LoF rotation "crossed first" check (D3.412 / D3.43-B)
      - Explicit ambiguity flag for player/option resolution (D3.43-C)
    """
    candidates = raw_shield_candidates(target_pos, target_facing, attacker_pos)
    if len(candidates) == 1:
        return ShieldResolution(candidates, candidates[0], "D3.402")

    if next_mover == NextMover.NEITHER:
        return ShieldResolution(candidates, None, "D3.43-C")

    t_next = (
        target_pos.step_reverse(target_facing)
        if target_reversing
        else target_pos.step(target_facing)
    )
    a_next = (
        attacker_pos.step_reverse(attacker_facing)
        if attacker_reversing
        else attacker_pos.step(attacker_facing)
    )

    def _check_projected(tp: Hex, ap: Hex) -> int | None:
        if tp == ap:
            return None
        proj = raw_shield_candidates(tp, target_facing, ap)
        if len(proj) == 1 and proj[0] in candidates:
            return proj[0]
        return None

    # 1. Standard 1-hex lookahead (D3.41)
    if next_mover == NextMover.TARGET:
        hit = _check_projected(t_next, attacker_pos)
        if hit is not None:
            return ShieldResolution(candidates, hit, "D3.41")
    elif next_mover == NextMover.ATTACKER:
        hit = _check_projected(target_pos, a_next)
        if hit is not None:
            return ShieldResolution(candidates, hit, "D3.41")
    elif next_mover == NextMover.BOTH:
        hit = _check_projected(t_next, a_next)
        if hit is not None:
            return ShieldResolution(candidates, hit, "D3.41")

        # 2. Simultaneous tie/overshoot fallback: move ONLY target (D3.43-A)
        hit = _check_projected(t_next, attacker_pos)
        if hit is not None:
            return ShieldResolution(candidates, hit, "D3.43-A")

    # 3. Infinitesimal rotation check: which candidate shield is crossed first (D3.43-B)
    #    Relative motion dv = (a_step - t_step) rotated into target's local frame.
    a_step = (a_next - attacker_pos) if next_mover in (NextMover.ATTACKER, NextMover.BOTH) else Hex(0, 0)
    t_step = (t_next - target_pos) if next_mover in (NextMover.TARGET, NextMover.BOTH) else Hex(0, 0)
    dv_local = (a_step - t_step).rotate_ccw(int(target_facing))

    s1, s2 = candidates
    d1, d2 = _shield_dot(dv_local, s1), _shield_dot(dv_local, s2)
    if d1 != d2:
        first_crossed = s1 if d1 > d2 else s2
        return ShieldResolution(candidates, first_crossed, "D3.43-B")

    # 4. Still unresolved (e.g., units moving directly along the spine) -> D3.43-C
    return ShieldResolution(candidates, None, "D3.43-C")