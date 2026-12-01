"""Mechanical profile - DEVELOPER-ONLY dimensions.

All values are in millimetres. Values marked VERIFY are engineering estimates
that must be confirmed against the original reference model / a physical test
print before they are treated as final. Values marked MEASURED come from the
reference model measurements in the specification.

Customers never edit this file's values; the UI exposes it only in Developer Mode.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field, fields


@dataclass(frozen=True)
class SwitchSpec:
    """Cherry-MX compatible switch envelope (used for clearance checks + proxy)."""

    plate_hole: float = 13.90           # MEASURED/CHOSEN: 14.00 was pull-out-able
    plate_thickness: float = 1.50       # MX clip design thickness
    below_plate_depth: float = 5.00     # VERIFY: housing below plate
    pin_length: float = 3.30            # VERIFY: pins below housing
    housing_top_above_plate: float = 6.60  # VERIFY
    bottom_housing_width: float = 14.00    # MX bottom housing passes through the plate cut-out
    travel: float = 4.00                # MX total travel
    # keycap stem bottom rests this far above the housing top (= travel to bottom-out)
    stem_rest_gap: float = 4.00         # VERIFY


@dataclass(frozen=True)
class BodySpec:
    single_outer: float = 23.80         # MEASURED: single-body outer width/length
    height: float = 17.64               # MEASURED: body height
    upper_recess: float = 20.75         # MEASURED: keycap recess opening
    partition: float = 1.75             # wall between key recesses; MEASURED on the MakerWorld clicker model
    floor: float = 2.00                 # design value: closed bottom
    lower_pocket: float = 14.20         # pocket under the plate: straight walls up to the plate, so the
                                        # plate is printed on solid material (no floating ledge)
    lower_pocket_depth: float = 8.50    # floor-top to plate-bottom (switch needs 5.0 housing + 3.3 pins)
    clip_notch_width: float = 6.00      # recesses for the MX clips under the plate (VERIFY with a print)
    clip_notch_depth: float = 0.80
    clip_notch_height: float = 1.70     # vertical part; below it a 45 degree floor (self-supporting)
    clip_notch_sides: str = "ns"        # "ns" = clips on the north/south faces, "ew", or "all"
    outer_corner_radius: float = 3.00
    concave_corner_radius: float = 1.50
    recess_corner_radius: float = 1.00
    pocket_corner_radius: float = 0.50
    edge_fillet: float = 0.80           # top / bottom outer edge rounding
    groove_depth: float = 0.80          # reference groove depth
    groove_width: float = 1.60
    min_wall: float = 1.20              # validation threshold (outer wall)
    min_partition: float = 0.80         # two 0.4 mm extrusion lines

    @property
    def pitch(self) -> float:
        """Centre-to-centre distance between neighbouring keys."""
        return self.upper_recess + self.partition

    @property
    def outer_wall(self) -> float:
        return (self.single_outer - self.upper_recess) / 2.0

    @property
    def plate_bottom_z(self) -> float:
        return self.floor + self.lower_pocket_depth

    @property
    def plate_top_z(self) -> float:
        return self.plate_bottom_z + SwitchSpec().plate_thickness


@dataclass(frozen=True)
class KeycapStyle:
    """Geometry of one keycap style. z=0 is the skirt bottom (keycap local frame)."""

    name: str
    bottom_width: float
    height: float
    taper_deg: float
    wall: float
    top_thickness: float
    corner_radius: float
    top_edge_fillet: float
    stem_offset: float          # skirt bottom -> stem bottom distance (MEASURED on the reference keycap:
                                # the stem runs down to the skirt plane; 9.996 mm from inner top to stem end)
    stem_diameter: float = 5.60
    cross_length: float = 4.15  # VERIFY with a test print
    cross_width: float = 1.30   # VERIFY with a test print
    socket_depth: float = 3.80

    @property
    def top_width(self) -> float:
        return self.bottom_width - 2.0 * self.height * math.tan(math.radians(self.taper_deg))

    def width_at(self, z: float) -> float:
        return self.bottom_width - 2.0 * z * math.tan(math.radians(self.taper_deg))

    @property
    def legend_area(self) -> float:
        """Side length of the flat top area usable for a legend (before margins)."""
        return self.top_width - 2.0 * self.top_edge_fillet

    @property
    def stem_length(self) -> float:
        return self.height - self.top_thickness - self.stem_offset


KEYCAP_STYLES: dict[str, KeycapStyle] = {
    "standard": KeycapStyle(
        name="standard", bottom_width=18.14, height=11.83, taper_deg=6.725,
        wall=1.50, top_thickness=1.80, corner_radius=2.0, top_edge_fillet=0.8,
        stem_offset=0.03,
    ),
    "low_profile": KeycapStyle(
        name="low_profile", bottom_width=18.14, height=8.00, taper_deg=6.725,
        wall=1.50, top_thickness=1.60, corner_radius=2.0, top_edge_fillet=0.6,
        stem_offset=0.03,
    ),
    "thocky": KeycapStyle(
        name="thocky", bottom_width=18.14, height=12.30, taper_deg=6.725,
        wall=2.00, top_thickness=2.50, corner_radius=2.2, top_edge_fillet=1.0,
        stem_offset=0.03,
    ),
}


@dataclass(frozen=True)
class MechanicalProfile:
    name: str = "mx-default-v1"
    switch: SwitchSpec = field(default_factory=SwitchSpec)
    body: BodySpec = field(default_factory=BodySpec)
    min_press_clearance: float = 1.00   # keycap skirt vs plate at bottom-out
    min_side_clearance: float = 0.50    # keycap vs recess wall at bottom-out

    @property
    def plate_top_z(self) -> float:
        return self.body.plate_bottom_z + self.switch.plate_thickness

    def stem_bottom_rest_z(self) -> float:
        return self.plate_top_z + self.switch.housing_top_above_plate + self.switch.stem_rest_gap

    def keycap_rest_z(self, style: KeycapStyle) -> float:
        """World z of the keycap skirt bottom when not pressed."""
        return self.stem_bottom_rest_z() - style.stem_offset

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "MechanicalProfile":
        def build(klass, data):
            names = {f.name for f in fields(klass)}
            return klass(**{k: v for k, v in data.items() if k in names})

        return cls(
            name=d.get("name", "custom"),
            switch=build(SwitchSpec, d.get("switch", {})),
            body=build(BodySpec, d.get("body", {})),
            min_press_clearance=d.get("min_press_clearance", 1.0),
            min_side_clearance=d.get("min_side_clearance", 0.5),
        )


def keycap_with_height(style: KeycapStyle, height: float | None) -> KeycapStyle:
    """Lower a keycap: first shorten stem-to-top (keeping socket depth + 0.3 mm), then the skirt.

    Raising above the style height is not allowed (the socket position is fixed by the switch).
    """
    import dataclasses

    if height is None or height >= style.height:
        return style
    delta = style.height - height
    slack_top = max(0.0, style.stem_length - (style.socket_depth + 0.3))
    from_top = min(delta, slack_top)
    from_skirt = delta - from_top
    if from_skirt > style.stem_offset:
        raise ValueError(f"Keycap height {height:.2f} mm is below the minimum {min_keycap_height(style):.2f} mm")
    return dataclasses.replace(style, height=height, stem_offset=style.stem_offset - from_skirt)


def min_keycap_height(style: KeycapStyle) -> float:
    return style.top_thickness + style.socket_depth + 0.3


DEFAULT_PROFILE = MechanicalProfile()


@dataclass(frozen=True)
class ShapeClickerSpec:
    """Shape clicker: a cup-shaped base and a button in the same shape that slides into it."""

    wall: float = 2.0     # owner choice (reference measures 2.6): cup wall thickness around the button
    gap: float = 0.5      # VERIFY: clearance between the button and the cup wall (each side)
    shell: float = 1.4          # MEASURED on the reference Bambu clicker button: button side wall
    top: float = 2.3            # MEASURED on the reference Bambu clicker button: top thickness (room for
                                # a flush logo / lettering inlay)
    skirt_depth: float = 5.0    # VERIFY: how deep the button's walls reach into the cup at rest


SHAPE_CLICKER = ShapeClickerSpec()


@dataclass(frozen=True)
class RollerSpec:
    """Marker-fed roller stamp: the fixed kit (head with fork, handle, rear cap, axle pin) around a bought
    paint marker, and the wheel the customer designs. The marker's own sizes live in its MarkerProfile
    (geometry/roller/markers.py); everything here is shared by all markers."""

    fit: float = 0.30               # VERIFY: general clearance for printed sliding fits (per side)
    marker_clearance: float = 0.60  # VERIFY: bore = marker diameter + this (total, not per side)
    wall: float = 2.4               # VERIFY: minimum wall of the head / handle / cap
    thread_pitch: float = 3.0       # VERIFY: printed trapezoidal thread (head <-> handle, handle <-> cap)
    thread_depth: float = 1.2       # VERIFY: radial depth of the thread
    thread_clearance: float = 0.40  # VERIFY: radial clearance between male and female thread
    thread_length: float = 10.0     # VERIFY: engaged thread length (3+ turns)
    thread_root_wall: float = 1.6   # VERIFY: tube wall under the male thread root
    # wheel = hub (honeycomb web, turns on the pin) + sleeve (the customer's design, printed separately,
    # keyed onto the hub's rim; the fork arms keep it from sliding off)
    sleeve_wall: float = 1.6        # VERIFY: sleeve wall under the relief
    relief: float = 1.5             # VERIFY: relief height of the design on the sleeve
    sleeve_fit: float = 0.0         # VERIFY: radial clearance sleeve <-> hub rim: 0 = press fit (0.15 was loose)
    sleeve_key_fit: float = 0.05    # VERIFY: clearance around the hub's lugs in the sleeve's slots (each side)
    hub_rim: float = 1.6            # VERIFY: hub rim thickness
    hub_keys: int = 6               # lugs on the hub rim / slots in the sleeve (stop the sleeve turning)
    hub_key_w: float = 3.0          # VERIFY: lug width (tangential)
    hub_key_h: float = 1.0          # VERIFY: lug height (radial, into the sleeve)
    hub_web: float = 1.0            # VERIFY: honeycomb wall thickness
    hub_cell: float = 5.0           # VERIFY: honeycomb cell size (across flats)
    hub_boss_wall: float = 2.5      # VERIFY: material around the axle hole
    hub_boss_extra: float = 0.0     # a boss standing out of the hub would leave the rim floating above the
                                    # plate when printed flat - keep the hub flat on both sides
    # axle = printed screw: smooth shank in the free hole of the +x fork arm, a thread that screws into the
    # hub (the hub and the screw turn together), a thinner tip in the -x arm's hole, a hex head outside
    axle_major: float = 8.0         # VERIFY: screw thread outer diameter
    axle_pitch: float = 1.75        # VERIFY
    axle_depth: float = 0.8         # VERIFY: thread depth (radial)
    axle_thread_fit: float = 0.08   # VERIFY: radial play screw <-> hub thread (tight, not loose)
    axle_thread_axial: float = 0.04 # VERIFY: axial play per flank
    axle_tip_d: float = 6.2         # VERIFY: smooth tip, passes through the hub's thread, turns in the -x arm
    axle_head_af: float = 12.0      # VERIFY: hex head across flats
    axle_head_h: float = 2.4        # VERIFY
    # lock nut on the far end: a small thread past the -x arm; the nut jams on the step at the end of the
    # smooth tip (lock_gap outside the arm), so it locks the screw without clamping the fork (the wheel turns)
    lock_major: float = 5.0         # VERIFY
    lock_pitch: float = 1.25        # VERIFY
    lock_depth: float = 0.6         # VERIFY
    lock_gap: float = 0.3           # VERIFY: nut <-> fork arm
    nut_af: float = 9.0             # VERIFY: hex nut across flats
    nut_h: float = 4.0              # VERIFY
    tip_preload: float = 0.5        # VERIFY: nominal: the tip pressed this far into the wheel
    marker_travel: float = 1.5      # VERIFY: the marker can move this much further forward (shorter tip,
                                    # wear) before its shoulder meets the seat in the head
    cap_adjust: float = 3.0         # VERIFY: the rear cap can be screwed this much further in (it sets the
                                    # tip pressure, like 'gently tighten the cap'); looser = longer tip
    fork_side_gap: float = 0.5      # VERIFY: wheel <-> fork arm (each side); fork gap = wheel width + 2x
    fork_arm: float = 3.5           # VERIFY: fork arm thickness
    fork_margin: float = 3.0        # VERIFY: arm material around the axle slot
    tip_window: float = 0.4         # VERIFY: window in the head's front wall = tip size + this (keys the tip)
    front_wall: float = 1.2         # VERIFY: head front wall the tip passes through (flat, bridged)
    min_paper_clearance: float = 1.0  # only the wheel may touch the paper, with this margin
    work_angles: tuple = (30.0, 90.0)  # degrees between marker axis and paper that must work
    cap_push: float = 0.5           # the marker's back end sticks out of the handle this far (cap presses it)
    cap_wall: float = 1.6           # VERIFY: the rear cap's wall (slimmer than the head)


ROLLER = RollerSpec()
