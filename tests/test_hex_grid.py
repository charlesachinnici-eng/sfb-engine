import pytest
from engine.hex_grid import (
    Facing,
    FiringArc,
    Hex,
    NextMover,
    in_firing_arc,
    line_of_fire,
    raw_shield_candidates,
    resolve_shield_hit,
)


def test_c121_basic_directions():
    # (C1.21) 0608 facing A -> 0607; 2210 facing C -> 2311
    assert Hex.from_sfb("0608").step(Facing.A).to_sfb() == "0607"
    assert Hex.from_sfb("2210").step(Facing.C).to_sfb() == "2311"


def test_c132_klingon_hook():
    # (C1.32) Starting in 1021, plot (4C, 2B, 2A, 2F)
    pos = Hex.from_sfb("1021")
    plot = [Facing.C] * 4 + [Facing.B] * 2 + [Facing.A] * 2 + [Facing.F] * 2
    path = []
    for direction in plot:
        pos = pos.step(direction)
        path.append(pos.to_sfb())

    assert path == [
        "1122", "1222", "1323", "1423",
        "1523", "1622", "1621", "1620",
        "1520", "1419",
    ]


def test_c433_sideslips_and_turns():
    # (C4.33) Ship in 1119 facing A
    start = Hex.from_sfb("1119")
    assert start.step(Facing.A).to_sfb() == "1118"
    assert start.sideslip(Facing.A, "R").to_sfb() == "1218"
    assert start.sideslip(Facing.A, "L").to_sfb() == "1018"


def test_a50_sample_game_ranges():
    # (A5.0) Turn 1: D7 in 3009, CA in 1128 -> Range 28
    assert Hex.from_sfb("3009").distance_to(Hex.from_sfb("1128")) == 28
    # (A5.0) Turn 2 Imp 30: CA in 2120, D7 in 2414 -> Range 7
    assert Hex.from_sfb("2120").distance_to(Hex.from_sfb("2414")) == 7


def test_d212_rf_firing_arc():
    # (D2.12) Ship in 0925 facing C; check RF arc inclusion/exclusion
    ship = Hex.from_sfb("0925")
    for code in ("1132", "1229", "1430", "1831", "0927", "1528", "1628", "0932"):
        assert in_firing_arc(ship, Facing.C, Hex.from_sfb(code), FiringArc.RF), code
    for code in ("0716", "2610", "0924"):
        assert not in_firing_arc(ship, Facing.C, Hex.from_sfb(code), FiringArc.RF), code


def test_d311_and_d3402_shields():
    # (D3.11) Ship in 0202 facing A: #1->0201, #2->0302, #5->0103
    ship = Hex.from_sfb("0202")
    assert raw_shield_candidates(ship, Facing.A, Hex.from_sfb("0201")) == (1,)
    assert raw_shield_candidates(ship, Facing.A, Hex.from_sfb("0302")) == (2,)
    assert raw_shield_candidates(ship, Facing.A, Hex.from_sfb("0103")) == (5,)

    # (D3.402) Attacked from 0305 -> Shield #4
    res = resolve_shield_hit(ship, Facing.A, Hex.from_sfb("0305"), Facing.A)
    assert res.resolved_shield == 4


def test_d3411_spine_lookahead():
    # (D3.41 / D3.411) Target in 0202 facing A, attacker in 0304 facing A
    # Exact #3/#4 spine; if attacker moves next (to 0303), Shield #3 takes damage
    res = resolve_shield_hit(
        target_pos=Hex.from_sfb("0202"),
        target_facing=Facing.A,
        attacker_pos=Hex.from_sfb("0304"),
        attacker_facing=Facing.A,
        next_mover=NextMover.ATTACKER,
    )
    assert res.candidates == (3, 4)
    assert res.resolved_shield == 3


def test_d3412_parallel_opposite_simultaneous():
    # (D3.412) Parallel opposite ships: 0304 facing A vs 0202 facing D
    # Initial LoF is on the #1/#6 spine; simultaneous move jumps to #5,
    # so D3.43-A resolves to #6 ("tending toward").
    res = resolve_shield_hit(
        target_pos=Hex.from_sfb("0304"),
        target_facing=Facing.A,
        attacker_pos=Hex.from_sfb("0202"),
        attacker_facing=Facing.D,
        next_mover=NextMover.BOTH,
    )
    assert res.candidates == (1, 6)
    assert res.resolved_shield == 6


def test_line_of_fire_detects_spine():
    # LoF from 0202 to 0304 runs along the shared edge of 0203 and 0303
    lof = line_of_fire(Hex.from_sfb("0202"), Hex.from_sfb("0304"))
    assert len(lof) == 2
    assert set(lof[0]) == {Hex.from_sfb("0203"), Hex.from_sfb("0303")}
    assert lof[1] == (Hex.from_sfb("0304"),)