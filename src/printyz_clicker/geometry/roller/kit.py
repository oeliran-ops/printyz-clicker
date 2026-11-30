"""The roller stamp kit around a bought paint marker: head with fork, handle, rear cap, axle pin, a plain
wheel made of a hub (honeycomb web, turns on the pin) and a sleeve that carries the customer's design
(printed separately, keyed onto the hub), and a see-through marker for the preview. Built with manifold3d.

Assembly frame (`layout`): Z runs along the marker, from the back towards the wheel; z = 0 is the head's
rear face. The marker's body shoulder sits on a 45 deg seat in the head (that fixes where the tip is),
the handle screws into the head until its grip shoulder meets the head, and the rear cap screws onto
the handle and presses the marker forward until its tip presses the wheel (`tip_preload`) - like
"gently tighten the rear cap". The cap can go `cap_adjust` further in, and the marker `marker_travel`
further forward before its body shoulder meets the 45 deg seat in the head (a shorter / worn tip).
The tip passes through a window in the head's front wall (it keys the flat tip across the wheel). The
hub turns on a printed pin, pressed into one fork arm and free in the other; only the hub's boss
touches the fork arms. The sleeve slides onto the hub's rim, lugs stop it turning, and the fork arms
stop it sliding off.

Every printed part is also kept in its print orientation (Part.local): head, handle and cap stand on
their ends (threads vertical), the wheel lies flat (relief on the side wall), the pin stands on its head.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from ...config.mechanical import ROLLER, RollerSpec
from ...export.mesh import Mesh, from_manifold
from ..builder import Part
from . import threads
from .markers import MARKERS, MarkerProfile

SEG = 120                      # facets of round features


# ---------------------------------------------------------------------------------------- layout
@dataclass
class KitLayout:
    """Every position and size the parts are built from (mm, assembly frame). Pure arithmetic, so the
    mechanics (tip preload, paper clearance) can be checked and tested without building geometry."""

    marker: MarkerProfile
    spec: RollerSpec
    wheel_d: float                  # wheel face diameter (top of the relief)
    wheel_w: float
    # radii
    r_body_bore: float = 0.0
    r_collar_bore: float = 0.0
    r_neck_bore: float = 0.0
    t_root: float = 0.0             # male thread root radius (handle)
    t_major: float = 0.0
    r_head: float = 0.0             # head outer radius
    r_nose: float = 0.0             # head outer radius around the neck
    # positions along the axis
    thread_len: float = 0.0
    z_seat: float = 0.0             # where the marker's shoulder meets the seat (furthest forward)
    z_shoulder: float = 0.0         # the marker body's front shoulder, as assembled (nominal)
    z_collar_end: float = 0.0       # head: end of the collar bore / neck bore (room for the furthest marker)
    z_neck_end: float = 0.0
    z_face: float = 0.0             # head front face (tip window)
    z_tip: float = 0.0              # tip end
    z_axle: float = 0.0             # wheel axle
    z_back: float = 0.0             # marker back end
    z_handle_rear: float = 0.0
    z_cap_open: float = 0.0         # the cap's rim as assembled (cap_adjust short of the grip shoulder)
    fork_gap: float = 0.0
    slot_r: float = 0.0             # free axle hole radius
    arm_half_y: float = 0.0
    z_arm_end: float = 0.0
    window: tuple = (0.0, 0.0)      # (across the wheel, along the rolling direction)

    @property
    def tip_out(self) -> float:
        """How far the tip sticks out of the head's front face."""
        return self.z_tip - self.z_face

    @property
    def circumference(self) -> float:
        return math.pi * self.wheel_d


def compute_layout(marker: MarkerProfile, wheel_d: float | None = None, spec: RollerSpec = ROLLER) -> KitLayout:
    s, mk = spec, marker
    L = KitLayout(marker=mk, spec=s, wheel_d=float(wheel_d or mk.default_diameter), wheel_w=mk.wheel_width)
    L.r_body_bore = (mk.body_d + s.marker_clearance) / 2
    L.r_collar_bore = (mk.collar_d + s.marker_clearance) / 2
    L.r_neck_bore = (mk.neck_d + s.marker_clearance) / 2
    L.t_root = L.r_body_bore + s.thread_root_wall
    L.t_major = L.t_root + s.thread_depth
    L.r_head = L.t_major + s.thread_clearance + s.wall
    L.thread_len = s.thread_length
    # head: female thread (+1 free), 45 deg cone down to the body bore, 4 mm of body guide, body seat
    seat_start = L.thread_len + 1.0 + (L.t_root + s.thread_clearance - L.r_body_bore)
    L.z_seat = seat_start + 4.0 + (L.r_body_bore - mk.body_d / 2)      # where the 45 deg seat meets the body
    L.z_shoulder = L.z_seat - s.marker_travel
    L.z_collar_end = L.z_seat + mk.collar_len
    L.z_neck_end = L.z_collar_end + mk.neck_len
    L.window = (mk.tip_width + s.tip_window, mk.tip_thickness + s.tip_window)
    L.z_face = L.z_neck_end + s.front_wall
    L.z_tip = L.z_shoulder + mk.collar_len + mk.neck_len + mk.tip_protrusion
    L.r_nose = L.r_neck_bore + s.wall
    L.z_back = L.z_shoulder - mk.body_len
    L.z_handle_rear = L.z_back + s.cap_push
    L.z_cap_open = L.z_handle_rear + L.thread_len - s.cap_adjust
    # wheel and fork
    L.z_axle = L.z_tip + L.wheel_d / 2 - s.tip_preload
    L.fork_gap = L.wheel_w + 2 * s.fork_side_gap
    L.slot_r = s.pin_d / 2 + s.fit
    L.arm_half_y = L.slot_r + s.fork_margin
    L.z_arm_end = L.z_axle
    return L


def check_layout(L: KitLayout) -> tuple[list[str], list[str]]:
    """(errors, warnings) of the mechanics, in Hebrew / English."""
    s, mk = L.spec, L.marker
    errors, warnings = [], []
    if L.tip_out < 1.0:
        errors.append(f"הקצה בולט רק {L.tip_out:.2f} מ״מ מהראש (צריך 1 לפחות). / tip sticks out {L.tip_out:.2f} mm")
    if L.window[0] > L.fork_gap:
        errors.append("קצה הטוש רחב מהמזלג. / tip wider than the fork gap")
    hb = hub_radii(L)
    if hb["rim_in"] - hb["boss"] < s.hub_cell:
        errors.append("הגלגל קטן מדי לרכזת עם רשת. / wheel too small for the hub")
    if L.fork_gap - (L.wheel_w + 2 * s.hub_boss_extra) < 0.4:
        errors.append("אין מקום לגלגל במזלג. / no room for the wheel in the fork")
    clear = paper_clearance(L)
    for ang, c in clear.items():
        if c < s.min_paper_clearance:
            errors.append(f"בזווית {ang:g}° הראש נוגע בנייר ({c:.1f} מ״מ). / head touches paper at {ang:g} deg")
    if mk.unverified():
        warnings.append("מידות טוש לא מאומתות: " + ", ".join(mk.unverified()) + " / unverified marker sizes")
    return errors, warnings


def _head_silhouette(L: KitLayout) -> list[tuple[float, float]]:
    """(y, z) points of the head + fork outline in the plane the wheel rolls in (both sides)."""
    pts = []
    for y, z in ((L.r_head, 0.0), (L.r_head, L.z_collar_end), (L.r_nose, L.z_collar_end + L.r_head - L.r_nose),
                 (L.r_nose, L.z_face)):
        pts += [(y, z), (-y, z)]
    for k in range(25):                          # rounded arm ends around the axle
        a = math.pi * k / 24
        pts.append((L.arm_half_y * math.cos(a), L.z_arm_end + L.arm_half_y * math.sin(a)))
    return pts


def paper_clearance(L: KitLayout, angles=None) -> dict[float, float]:
    """Smallest gap between the head / fork and the paper, with the wheel on the paper and the marker
    at each angle to the paper (degrees; 90 = upright)."""
    angles = angles or [a for a in range(int(L.spec.work_angles[0]), int(L.spec.work_angles[1]) + 1, 5)]
    R = L.wheel_d / 2
    out = {}
    for ang in angles:
        b = math.radians(90 - ang)
        worst = R
        for sgn in (1, -1):
            n = (sgn * math.sin(b), math.cos(b))             # from the wheel centre to the contact point
            reach = max((y * n[0] + (z - L.z_axle) * n[1]) for y, z in _head_silhouette(L))
            worst = min(worst, R - reach)
        out[float(ang)] = worst
    return out


# ---------------------------------------------------------------------------------------- geometry
def _m():
    import manifold3d as m

    return m


def _rev(profile_rz):
    m = _m()
    return m.CrossSection([profile_rz], m.FillRule.Positive).revolve(SEG)


def _cyl(r: float, z0: float, z1: float):
    return _m().Manifold.cylinder(z1 - z0, r, r, SEG).translate((0, 0, z0))


def _yz_extrude(xs, x0: float, x1: float):
    """Extrude a cross-section drawn in (y, z) along x from x0 to x1."""
    solid = xs.extrude(x1 - x0)                         # (y, z, x) as built
    # map (a, b, c) -> (x=c+x0, y=a, z=b)
    return solid.warp_batch(lambda v: np.c_[np.asarray(v)[:, 2] + x0, np.asarray(v)[:, 0], np.asarray(v)[:, 1]])


def head(L: KitLayout):
    m, s = _m(), L.spec
    outer = _rev([(0, 0), (L.r_head, 0), (L.r_head, L.z_collar_end),
                  (L.r_nose, L.z_collar_end + (L.r_head - L.r_nose)), (L.r_nose, L.z_face), (0, L.z_face)])
    # fork arms
    gx = L.fork_gap / 2
    arms = []
    for sgn in (1, -1):
        bar = (m.CrossSection.square((2 * L.arm_half_y, L.z_arm_end - L.z_collar_end)).translate((-L.arm_half_y, L.z_collar_end))
               + m.CrossSection.circle(L.arm_half_y, SEG).translate((0, L.z_arm_end)))
        x0, x1 = (gx, gx + s.fork_arm) if sgn > 0 else (-gx - s.fork_arm, -gx)
        arms.append(_yz_extrude(bar, x0, x1))
    body = m.Manifold.batch_boolean([outer] + arms, m.OpType.Add)
    # inside: female thread, 45 deg cone to the body bore, body seat, collar, neck, flat front wall + window
    rf = L.t_root + s.thread_clearance          # female thread minor radius
    z1 = L.thread_len + 1.0
    z2 = z1 + (rf - L.r_body_bore)
    zs = L.z_seat - (L.r_body_bore - L.marker.body_d / 2)                  # seat cone starts
    zc = zs + (L.r_body_bore - L.r_collar_bore)
    zn = L.z_collar_end + (L.r_collar_bore - L.r_neck_bore)
    bore = _rev([(0, -0.1), (rf, -0.1), (rf, z1), (L.r_body_bore, z2), (L.r_body_bore, zs),
                 (L.r_collar_bore, zc), (L.r_collar_bore, L.z_collar_end), (L.r_neck_bore, zn),
                 (L.r_neck_bore, L.z_neck_end), (0, L.z_neck_end)])
    thread = threads.female_cut(L.t_root, s.thread_depth, s.thread_pitch, z1 + 0.1, s.thread_clearance, s.fit / 2)
    win = m.Manifold.cube((L.window[0], L.window[1], s.front_wall + 2.0), True).translate((0, 0, (L.z_neck_end + L.z_face) / 2))
    return body - m.Manifold.batch_boolean([bore, thread.translate((0, 0, -0.1)), win, _axle_holes(L)], m.OpType.Add)


def _axle_holes(L: KitLayout):
    """Round axle holes: free in the +x arm (the pin goes in from there), tight in the -x arm (pressed)."""
    m, s = _m(), L.spec
    gx = L.fork_gap / 2
    free = m.CrossSection.circle(s.pin_d / 2 + s.fit, SEG).translate((0, L.z_axle))
    tight = m.CrossSection.circle((s.pin_d - s.pin_press) / 2, SEG).translate((0, L.z_axle))
    return _yz_extrude(free, -0.01, gx + s.fork_arm + 1.0) + _yz_extrude(tight, -gx - s.fork_arm - 1.0, 0.01)


def handle(L: KitLayout):
    """Tube around the marker body with a male thread at both ends; its grip shoulder stops at the head."""
    m, s = _m(), L.spec
    zf, zr = L.thread_len, L.z_handle_rear
    grip_r = L.t_major
    front = threads.male_thread(L.t_root, s.thread_depth, s.thread_pitch, L.thread_len).translate((0, 0, 0.0))
    rear = threads.male_thread(L.t_root, s.thread_depth, s.thread_pitch, L.thread_len).translate((0, 0, zr))
    grip = _cyl(grip_r, zr + L.thread_len, 0.0)
    tube = m.Manifold.batch_boolean([front, rear, grip], m.OpType.Add)
    return tube - _cyl(L.r_body_bore, zr - 1, zf + 1)


def cap(L: KitLayout):
    """Closed cup with a female thread; its floor presses the marker's back end (which sticks out of the
    handle by cap_push). As assembled its rim is `cap_adjust` short of the handle's grip shoulder: the
    cap can be tightened that much more, or loosened, to set how hard the tip presses the wheel."""
    s = L.spec
    zr = L.z_handle_rear
    z_floor = zr - s.cap_push                       # inner face of the floor = the marker's back end
    z_open = L.z_cap_open
    outer = _cyl(cap_radius(L), z_floor - s.wall, z_open)
    cavity = _cyl(L.r_body_bore + 0.4, z_floor, zr + 0.01)
    # built from the same origin as the handle's rear thread (z = handle rear face), so the two helices
    # are in phase - as if screwed on; the lead-in is at the cap's opening (+z)
    thread = threads.female_cut(L.t_root, s.thread_depth, s.thread_pitch, z_open - zr + 0.1, s.thread_clearance,
                                s.fit / 2, lead_in=False).translate((0, 0, zr))
    r_out = L.t_major + s.thread_clearance
    lead = _rev([(0, z_open - s.thread_depth - 0.6), (r_out - s.thread_depth, z_open - s.thread_depth - 0.6),
                 (r_out + 0.6, z_open + 0.01), (0, z_open + 0.01)])          # counter-clockwise (r, z)
    return outer - (cavity + thread + lead)


def cap_radius(L: KitLayout) -> float:
    return L.t_major + L.spec.thread_clearance + L.spec.cap_wall


def hub_radii(L: KitLayout) -> dict:
    """Radii of the wheel: face (top of the relief), sleeve core / inside, hub rim, boss, bore."""
    s = L.spec
    face = L.wheel_d / 2
    core = face - s.relief
    sleeve_in = core - s.sleeve_wall
    rim_out = sleeve_in - s.sleeve_fit
    rim_in = rim_out - s.hub_rim
    bore = s.pin_d / 2 + s.fit
    return {"face": face, "core": core, "sleeve_in": sleeve_in, "rim_out": rim_out, "rim_in": rim_in,
            "bore": bore, "boss": bore + s.hub_boss_wall}


def _key_angles(L: KitLayout) -> list[float]:
    return [360.0 * k / L.spec.hub_keys for k in range(L.spec.hub_keys)]


def honeycomb(r_in: float, r_out: float, cell: float, web: float, z0: float, z1: float):
    """Hexagonal holes filling the ring r_in..r_out (walls of `web` between them and at both edges)."""
    m = _m()
    rc_tile = cell / math.sqrt(3)                     # flat-topped hexes: flat-to-flat = cell
    rc_hole = (cell - web) / math.sqrt(3)
    hole = m.CrossSection.circle(rc_hole, 6)
    holes = []
    n = int(r_out / (1.5 * rc_tile)) + 2
    for i in range(-n, n + 1):
        for j in range(-n, n + 1):
            x = i * 1.5 * rc_tile
            y = j * cell + (cell / 2 if i % 2 else 0.0)
            if math.hypot(x, y) < r_out + cell:
                holes.append(hole.translate((x, y)))
    if not holes:
        return None
    region = m.CrossSection.circle(r_out - web, SEG) - m.CrossSection.circle(r_in + web, SEG)
    xs = m.CrossSection.batch_boolean(holes, m.OpType.Add) ^ region
    return xs.extrude(z1 - z0 + 0.2).translate((0, 0, z0 - 0.1)) if not xs.is_empty() else None


def hub(L: KitLayout):
    """Inner wheel (axis along z, centred): rim with lugs, honeycomb web, boss around the axle hole.
    Flat on both sides (it is printed lying on one of them)."""
    m, s = _m(), L.spec
    r = hub_radii(L)
    w = L.wheel_w
    disc = _cyl(r["rim_out"], -w / 2, w / 2)
    keys = [m.Manifold.cube((s.hub_key_h + 0.2, s.hub_key_w, w), True)
            .translate((r["rim_out"] + s.hub_key_h / 2 - 0.1, 0, 0)).rotate((0, 0, a)) for a in _key_angles(L)]
    body = m.Manifold.batch_boolean([disc] + keys, m.OpType.Add)
    cells = honeycomb(r["boss"], r["rim_in"], s.hub_cell, s.hub_web, -w / 2, w / 2)
    if cells is not None:
        body = body - cells
    boss = _cyl(r["boss"], -w / 2 - s.hub_boss_extra, w / 2 + s.hub_boss_extra)
    return (body + boss) - _cyl(r["bore"], -w, w)


def sleeve_blank(L: KitLayout, outer_r: float | None = None, width: float | None = None):
    """The sleeve without a design (axis along z, centred): a ring up to the face radius with slots for
    the hub's lugs. The customer's design replaces its outside (stage 4)."""
    m, s = _m(), L.spec
    r = hub_radii(L)
    w = width or L.wheel_w
    ring = _cyl(outer_r or r["face"], -w / 2, w / 2) - _cyl(r["sleeve_in"], -w, w)
    slots = [m.Manifold.cube((s.hub_key_h + s.sleeve_fit + 0.2, s.hub_key_w + 2 * s.sleeve_fit, w + 2), True)
             .translate((r["sleeve_in"] + (s.hub_key_h + s.sleeve_fit) / 2 - 0.1, 0, 0)).rotate((0, 0, a))
             for a in _key_angles(L)]
    return ring - m.Manifold.batch_boolean(slots, m.OpType.Add)


def pin(L: KitLayout):
    """Axle pin with a head; its end is flush with the outer face of the arm it is pressed into."""
    s = L.spec
    shaft = L.fork_gap + 2 * s.fork_arm
    return _cyl(s.pin_head_d / 2, 0, s.pin_head_h) + _cyl(s.pin_d / 2, 0, s.pin_head_h + shaft)


def marker_ghost(L: KitLayout):
    m, mk = _m(), L.marker
    zc = L.z_shoulder + mk.collar_len
    zn = zc + mk.neck_len
    body = _rev([(0, L.z_back), (mk.body_d / 2, L.z_back), (mk.body_d / 2, L.z_shoulder),
                 (mk.collar_d / 2, L.z_shoulder), (mk.collar_d / 2, zc),
                 (mk.neck_d / 2, zc), (mk.neck_d / 2, zn), (0, zn)])
    tip = m.Manifold.cube((mk.tip_width, mk.tip_thickness, mk.tip_protrusion), True).translate(
        (0, 0, zn + mk.tip_protrusion / 2))
    return body + tip


# ---------------------------------------------------------------------------------------- result
@dataclass
class KitResult:
    layout: KitLayout
    parts: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    solids: dict = field(default_factory=dict, repr=False)   # manifolds in the assembly frame (checks)
    print_solids: dict = field(default_factory=dict, repr=False)   # the same parts as they lie on the plate

    @property
    def ok(self) -> bool:
        return not self.errors

    def printable_parts(self) -> list:
        return [p for p in self.parts if p.printable]


DISPLAY = (180.0, 0.0, 0.0)      # the assembly is shown wheel-down: rotate about x


def _part(name: str, role: str, man_world, man_print, color: str, explode=(0, 0, 0), printable=True) -> Part:
    shown = man_world.rotate(DISPLAY)
    return Part(name, role, None, color, printable=printable, group=name, mesh=from_manifold(shown),
                local=from_manifold(man_print) if man_print is not None else None, explode=tuple(explode))


def _on_bed(man):
    """Move so the lowest point is z = 0 (print orientation)."""
    lo = man.bounding_box()[2]
    return man.translate((0, 0, -lo))


def build_kit(marker: MarkerProfile | str | None = None, wheel_d: float | None = None, sleeve=None,
              colors: dict | None = None, spec: RollerSpec = ROLLER, ghost: bool = True) -> KitResult:
    """Every part of the kit. `sleeve` (optional) is the customer's sleeve with its design (axis along z,
    centred); without it a plain sleeve is built."""
    mk = MARKERS[marker] if isinstance(marker, str) else (marker or next(iter(MARKERS.values())))
    L = compute_layout(mk, wheel_d, spec)
    res = KitResult(L)
    res.errors, res.warnings = check_layout(L)
    if res.errors:
        return res
    c = {"body": "#2B2B2B", "hub": "#3A3F47", "sleeve": "#FFD400", "pin": "#9AA0A6", "ghost": "#1A1A1A"} | (colors or {})
    hb = hub(L)
    sl = sleeve if sleeve is not None else sleeve_blank(L)
    hd, hn, cp = head(L), handle(L), cap(L)
    pn = pin(L)
    # the wheel: axis along x in the assembly
    hub_world = hb.rotate((0, 90, 0)).translate((0, 0, L.z_axle))
    sleeve_world = sl.rotate((0, 90, 0)).translate((0, 0, L.z_axle))
    gx = L.fork_gap / 2 + spec.fork_arm
    pin_world = pn.rotate((0, -90, 0)).translate((gx + spec.pin_head_h, 0, L.z_axle))
    res.solids = {"head": hd, "handle": hn, "cap": cp, "hub": hub_world, "sleeve": sleeve_world, "pin": pin_world,
                  "marker": marker_ghost(L)}
    res.print_solids = {"head": _on_bed(hd), "handle": _on_bed(hn), "cap": _on_bed(cp), "hub": _on_bed(hb),
                        "sleeve": _on_bed(sl), "pin": _on_bed(pn)}
    res.parts = [
        _part("head", "body", hd, _on_bed(hd), c["body"], (0, 0, 0)),
        _part("handle", "body", hn, _on_bed(hn), c["body"], (0, 0, 45)),
        _part("cap", "body", cp, _on_bed(cp), c["body"], (0, 0, 80)),
        _part("hub", "wheel", hub_world, _on_bed(hb), c["hub"], (0, 0, -30)),
        _part("sleeve", "wheel", sleeve_world, _on_bed(sl), c["sleeve"], (0, 0, -60)),
        _part("pin", "pin", pin_world, _on_bed(pn), c["pin"], (35, 0, -30)),
    ]
    if ghost:
        res.parts.append(_part("marker", "ghost", marker_ghost(L), None, c["ghost"], (0, 0, 20), printable=False))
    return res


def _pin_holes_bar(L: KitLayout):
    """A fork-arm-thick bar with the free hole and the press-fit hole, 14 mm apart."""
    m, s = _m(), L.spec
    bar = m.Manifold.cube((30.0, 2 * L.arm_half_y, s.fork_arm), True).translate((0, 0, s.fork_arm / 2))
    free = _cyl(s.pin_d / 2 + s.fit, -1, s.fork_arm + 1).translate((-7, 0, 0))
    tight = _cyl((s.pin_d - s.pin_press) / 2, -1, s.fork_arm + 1).translate((7, 0, 0))
    return bar - free - tight


def calibration_parts(marker: MarkerProfile | str | None = None, spec: RollerSpec = ROLLER) -> KitResult:
    """Small fit tests to print before the kit: marker in the bore + male thread, female thread,
    a short hub + sleeve (key fit), the tip window, and the pin with a free and a press-fit hole."""
    m = _m()
    mk = MARKERS[marker] if isinstance(marker, str) else (marker or next(iter(MARKERS.values())))
    L = compute_layout(mk, None, spec)
    res = KitResult(L)
    s = spec
    male = (threads.male_thread(L.t_root, s.thread_depth, s.thread_pitch, L.thread_len)
            + _cyl(L.t_major, L.thread_len, L.thread_len + 4.0)) - _cyl(L.r_body_bore, -1, L.thread_len + 5)
    female = _cyl(L.r_head, 0, L.thread_len + 1.0) - threads.female_cut(
        L.t_root, s.thread_depth, s.thread_pitch, L.thread_len + 1.2, s.thread_clearance, s.fit / 2).translate((0, 0, -0.1))

    rw = math.hypot(*L.window) / 2
    plate = _cyl(max(L.r_nose, rw + 2.5), 0, s.front_wall) - m.Manifold.cube(
        (L.window[0], L.window[1], 10), True)
    parts = [("cal_thread_male", male), ("cal_thread_female", female), ("cal_hub", hub(L)), ("cal_sleeve", sleeve_blank(L)),
             ("cal_tip_window", plate), ("cal_pin", pin(L)), ("cal_pin_holes", _pin_holes_bar(L))]
    xs = 0.0
    for name, man in parts:
        bb = man.bounding_box()
        width = bb[3] - bb[0]
        placed = _on_bed(man).translate((xs - bb[0], -(bb[1] + bb[4]) / 2, 0))
        res.parts.append(Part(name, "body", None, "#2B2B2B", group=name, mesh=from_manifold(placed),
                              local=from_manifold(_on_bed(man))))
        res.print_solids[name] = _on_bed(man)
        xs += width + 8.0
    res.warnings = check_layout(L)[1]
    return res
