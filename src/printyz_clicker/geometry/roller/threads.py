"""Printed trapezoidal threads (manifold3d), for parts that screw together standing up, without supports.

A single-start thread is a twisted extrusion: the cross-section perpendicular to the axis is a polar
curve r(theta) (the axial tooth profile f(u) read around one turn), and extruding it with a twist of
360 deg per pitch sweeps it into a helix. Male and female use the same twist, so they always mate; the
female hole is the male profile dilated by an axial and a radial clearance.

Profile f(u), u in [0, pitch): root flat, rising flank (15 deg from radial, 30 deg included angle),
crest flat, falling flank.
"""

from __future__ import annotations

import math

import numpy as np

SEGMENTS = 360              # points around one turn of the cross-section
DIVISIONS_PER_TURN = 48     # extra slices per pitch along the axis (keeps the twist smooth)
FLANK_DEG = 15.0            # half of the 30 deg included angle


def tooth_profile(u: np.ndarray, r_root: float, depth: float, pitch: float) -> np.ndarray:
    """Radius at axial position u (mod pitch) of a male trapezoidal thread."""
    w = depth * math.tan(math.radians(FLANK_DEG))
    flat = (pitch - 2 * w) / 2
    u = np.mod(u, pitch)
    r = np.full_like(u, r_root, dtype=float)
    rise = (u >= flat) & (u < flat + w)
    r[rise] = r_root + depth * (u[rise] - flat) / w
    crest = (u >= flat + w) & (u < 2 * flat + w)
    r[crest] = r_root + depth
    fall = u >= 2 * flat + w
    r[fall] = r_root + depth * (1 - (u[fall] - 2 * flat - w) / w)
    return r


def _section(radius_of_u, pitch: float):
    import manifold3d as m

    th = np.linspace(0, 2 * math.pi, SEGMENTS, endpoint=False)
    r = radius_of_u(-pitch * th / (2 * math.pi))
    return m.CrossSection([np.c_[r * np.cos(th), r * np.sin(th)].tolist()], m.FillRule.Positive)


def _twisted(section, length: float, pitch: float):
    turns = length / pitch
    return section.extrude(length, n_divisions=max(2, int(turns * DIVISIONS_PER_TURN)),
                           twist_degrees=360.0 * turns)


def _revolved(profile_rz: list[tuple[float, float]]):
    """A solid of revolution around Z from a closed (r, z) outline."""
    import manifold3d as m

    return m.CrossSection([profile_rz], m.FillRule.Positive).revolve(SEGMENTS // 3)


def male_thread(r_root: float, depth: float, pitch: float, length: float, chamfer: bool = True):
    """Threaded rod from z=0 to z=length (solid; subtract a bore yourself). The ends are chamfered at
    45 deg down to the root, so the first turn starts cleanly and prints without a sharp edge."""
    rod = _twisted(_section(lambda u: tooth_profile(u, r_root, depth, pitch), pitch), length, pitch)
    if not chamfer:
        return rod
    r_top = r_root + depth
    env = _revolved([(0, -0.01), (r_root, -0.01), (r_top + 0.01, depth + 0.01 - 0.01),
                     (r_top + 0.01, length - depth), (r_root, length + 0.01), (0, length + 0.01)])
    return rod ^ env


def female_cut(r_root: float, depth: float, pitch: float, length: float, radial: float, axial: float,
               lead_in: bool = True):
    """The hole (to subtract) that a male_thread(r_root, depth, pitch) screws into, from z=0 to z=length.
    Dilated by `axial` along the axis (each flank) and by `radial`. A 45 deg lead-in at z=0."""
    us = np.linspace(-axial, axial, 13)

    def g(u):
        return np.max([tooth_profile(u + d, r_root, depth, pitch) for d in us], axis=0) + radial

    hole = _twisted(_section(g, pitch), length, pitch)
    if lead_in:
        r_out = r_root + depth + radial
        hole = hole + _revolved([(0, -0.01), (r_out + 0.6, -0.01), (r_out - depth, depth + 0.6), (0, depth + 0.6)])
    return hole


def major_radius(r_root: float, depth: float) -> float:
    return r_root + depth
