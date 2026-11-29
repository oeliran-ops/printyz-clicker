"""Shape clicker: one switch in a cup-shaped base, and a button in the same shape that slides into it.

Base: a cup in the chosen shape, exactly as high as the regular body (17.64 mm). The switch sits
on the regular, print-tested one-key body standing in the middle (switch pocket, plate hole 13.90,
clip notches - unchanged up to its plate).
Button: the same shape, smaller by the cup wall + clearance: a hollow shell whose walls reach down
into the cup (guided, presses evenly even at its edges) with the regular keycap inside, shortened
to the minimum the stem allows (same socket, same position). The design sits flush in the top.

Local cap frame (same convention as keycaps, so print_layout flips it face-down correctly):
skirt bottom at z = 0, top face at z = style.height.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from build123d import (
    Face,
    Align, Box, Circle, Ellipse, Pos, Rectangle, RectangleRounded, RegularPolygon, Rot, Sketch, Text, extrude,
)

from ..config.mechanical import KEYCAP_STYLES, SHAPE_CLICKER, min_keycap_height
from ..model.project import Project
from .lettering import merged_outline, min_detail_mm, safe_offset
from .symbols import _poly, _star_pts, heart, symbol_sketch

INLAY_DEPTH = 0.6        # flush colour inlay depth, same as letters
EDGE_MARGIN = 1.2        # content keeps this far from the plate edge
MIN_SIZE, MAX_SIZE = 20.0, 70.0


# --- shape library: (Hebrew name, builder) -> Sketch roughly in a 10-unit box ------------------
def _star_round():
    sk = _poly(*_star_pts(5, 5.4, 2.75))
    r = safe_offset(sk, -0.55)
    r = safe_offset(r, 0.55) if r is not None else None
    return r or sk


def _shield():
    return _poly((-4.6, 5.0), (4.6, 5.0), (4.6, 0.8), (3.9, -1.9), (2.2, -4.0), (0, -5.0), (-2.2, -4.0),
                 (-3.9, -1.9), (-4.6, 0.8))


def _tag():
    return Sketch() + Pos(-1.4, 0) * RectangleRounded(7.2, 6.0, 0.9) + _poly((1.9, 3.0), (5.0, 0), (1.9, -3.0))


def _arch():
    return Sketch() + Pos(0, -1.6) * Rectangle(7.6, 6.8) + Pos(0, 1.8) * Circle(3.8)


def _magen_david_solid():
    return Sketch() + _poly(*[(5.4 * math.cos(math.radians(90 + k * 120)), 5.4 * math.sin(math.radians(90 + k * 120)))
                              for k in range(3)]) + _poly(*[(5.4 * math.cos(math.radians(-90 + k * 120)),
                                                             5.4 * math.sin(math.radians(-90 + k * 120))) for k in range(3)])


def _apple():
    return (Sketch() + Pos(-1.45, -0.3) * Circle(3.4) + Pos(1.45, -0.3) * Circle(3.4) + Pos(0, -1.4) * Ellipse(3.7, 3.4)
            + Pos(1.6, 3.6) * Rot(0, 0, 30) * Ellipse(1.7, 0.9))


def _dreidel():
    return (Sketch() + Pos(0, -0.2) * RectangleRounded(7.0, 6.4, 1.0) + Pos(0, 3.8) * RectangleRounded(1.8, 2.6, 0.6)
            + _poly((-2.8, -3.2), (2.8, -3.2), (0, -5.6)))


SHAPES: dict[str, tuple[str, str, object]] = {
    # id: (Hebrew name, category, builder)
    "circle": ("עיגול", "basic", lambda: Sketch() + Circle(5)),
    "square": ("ריבוע", "basic", lambda: Sketch() + RectangleRounded(10, 10, 1.4)),
    "squircle": ("ריבוע מעוגל", "basic", lambda: Sketch() + RectangleRounded(10, 10, 3.3)),
    "rect": ("מלבן", "basic", lambda: Sketch() + RectangleRounded(10, 6.4, 1.4)),
    "pill": ("קפסולה", "basic", lambda: Sketch() + RectangleRounded(10, 5.0, 2.49)),
    "hexagon": ("משושה", "basic", lambda: Sketch() + RegularPolygon(5.4, 6)),
    "star": ("כוכב", "basic", _star_round),
    "heart": ("לב", "basic", heart),
    "egg": ("ביצה", "basic", lambda: Sketch() + Ellipse(4.0, 5.0)),
    "plus": ("פלוס", "basic", lambda: Sketch() + RectangleRounded(10, 4.4, 0.8) + RectangleRounded(4.4, 10, 0.8)),
    "shield": ("מגן", "basic", _shield),
    "tag": ("תגית", "basic", _tag),
    "arch": ("קשת", "basic", _arch),
    "magen_david": ("מגן דוד", "holidays", _magen_david_solid),
    "apple": ("תפוח", "holidays", _apple),
    "dreidel": ("סביבון", "holidays", _dreidel),
}
SHAPE_CATEGORIES = {"basic": "צורות", "holidays": "חגים"}
OUTLINE = ("מתאר העיצוב", "basic")              # "outline": the plate follows the icon / text


def shape_outline(shape_id: str, size: float) -> Sketch:
    """The shape scaled so its longest side is `size` mm, centred on its centre of mass: the switch
    (and the content) sit where the shape has the most material, e.g. the wide part of a heart."""
    if shape_id not in SHAPES:
        raise KeyError(f"unknown shape {shape_id!r}")
    sk = SHAPES[shape_id][2]()
    if not isinstance(sk, Sketch):
        sk = Sketch(sk.faces())
    bb = sk.bounding_box()
    s = size / max(bb.size.X, bb.size.Y)
    sk = Sketch(sk.scale(s).faces())
    faces = sk.faces()
    area = sum(f.area for f in faces)
    cx = sum(f.center().X * f.area for f in faces) / area
    cy = sum(f.center().Y * f.area for f in faces) / area
    return Sketch((Pos(-cx, -cy) * sk).clean().faces())


BODY_FOOTPRINT = 23.8 + 1.0      # MEASURED single body outer size + 0.5 mm margin each side; it also
                                 # leaves room for the regular keycap inside the cup wall + clearance


def full_base_size(shape_id: str) -> int:
    """Smallest size (mm) at which the shape holds the switch body and, inside the cup wall, the
    regular keycap. Smaller sizes are raised to this."""
    return _FULL_BASE.setdefault(shape_id, _compute_full_base(shape_id))


_FULL_BASE: dict[str, int] = {}


def _compute_full_base(shape_id: str) -> int:
    foot = Sketch() + RectangleRounded(BODY_FOOTPRINT, BODY_FOOTPRINT, 2.0)
    for size in range(int(MIN_SIZE), int(MAX_SIZE) + 1):
        if sum(f.area for f in (foot - shape_outline(shape_id, size)).faces()) < 0.5:
            return size
    return int(MAX_SIZE) + 1


# --- spec ----------------------------------------------------------------------------------------
@dataclass
class ShapeSpec:
    shape: str = "circle"
    size: float = 35.0                   # longest side of the shape, mm
    content: str = "icon"                # icon | svg | text | none
    icon: str = "star"                   # symbol id (content == "icon")
    svg_path: str = ""                   # file path (content == "svg")
    text: str = ""                       # content == "text"
    font_path: str = ""
    scale_pct: float = 70.0              # content size relative to the shape
    offset_x: float = 0.0                # mm, + = right
    offset_y: float = 0.0                # mm, + = up
    rotation: float = 0.0                # degrees, -180..180
    plate_color: str = "#2B2B2B"
    content_color: str = "#FFD400"
    body_color: str = "#F2F2F2"
    keychain: bool = True
    keychain_side: str = "top"
    warnings: list[str] = field(default_factory=list)


def _visual_order(text: str) -> str:
    """Minimal bidi for one line: Hebrew runs are reversed and the run order flips, digits/Latin keep
    their own order (the font engine draws characters left to right)."""
    if not re.search(r"[֐-׿]", text):
        return text
    runs = re.findall(r"[֐-׿\s]+|[^֐-׿\s]+", text)
    out = []
    for r in reversed(runs):
        out.append(r[::-1] if re.search(r"[֐-׿]", r) else r)
    return "".join(out)


def content_sketch(spec: ShapeSpec) -> tuple[Sketch | None, list[str]]:
    """The content in a normalised ~10-unit box, or None."""
    warnings: list[str] = []
    if spec.content == "icon" and spec.icon:
        return symbol_sketch(spec.icon), warnings
    if spec.content == "svg" and spec.svg_path:
        from .symbols import svg_sketch

        sk, w = svg_sketch(spec.svg_path)
        # SVG contours come in either winding: face every region up (+Z) so unions don't cancel out
        ups = [f if f.normal_at().Z > 0 else -f for f in sk.faces()]
        return Sketch(ups), w
    if spec.content == "text" and spec.text.strip():
        lines = [ln.strip() for ln in spec.text.strip().splitlines() if ln.strip()][:3]
        sk = Sketch()
        for i, ln in enumerate(lines):                  # lines stacked top to bottom, each centred
            one = merged_outline(Text(_visual_order(ln), font_size=10.0, font_path=spec.font_path or None,
                                      align=(Align.CENTER, Align.CENTER)))
            if one is not None:
                sk += Pos(0, (len(lines) - 1) / 2 * 12.5 - i * 12.5) * one
        return (Sketch(sk.faces()) if sk.faces() else None), warnings
    return None, warnings


def place_content(spec: ShapeSpec, outline: Sketch) -> tuple[Sketch | None, list[str]]:
    """Scale, rotate and move the content, then keep it inside the plate (with EDGE_MARGIN)."""
    base, warnings = content_sketch(spec)
    if base is None:
        return None, warnings
    bb = base.bounding_box()
    obb = outline.bounding_box()
    # text is fitted to a wide box, icons to a square one
    if spec.shape == "outline":                               # plate was grown around the content
        box_w = box_h = max(obb.size.X, obb.size.Y) - 2 * OUTLINE_BORDER
    elif spec.content == "text":
        box_w, box_h = obb.size.X * 0.78, obb.size.Y * 0.5
    else:
        box_w = box_h = min(obb.size.X, obb.size.Y) * 0.72
    pct = min(max(spec.scale_pct, 20.0), 100.0) / 100.0
    if spec.shape == "outline":
        pct = 1.0
    s = min(box_w / bb.size.X, box_h / bb.size.Y) * pct
    if spec.shape == "outline":                               # exactly the scale outline_shape used
        s = (max(MIN_SIZE, min(MAX_SIZE, spec.size)) - 2 * OUTLINE_GROW) / max(bb.size.X, bb.size.Y)
    sk = Sketch(base.scale(s).faces())
    bb = sk.bounding_box()
    sk = Pos(-bb.center().X, -bb.center().Y) * sk
    rot = max(-180.0, min(180.0, spec.rotation))
    lim = max(obb.size.X, obb.size.Y) / 2
    ox, oy = max(-lim, min(lim, spec.offset_x)), max(-lim, min(lim, spec.offset_y))
    if spec.shape == "outline":
        ox = oy = 0.0                                           # the plate follows the content
    sk = Pos(ox, oy) * (Rot(0, 0, rot) * sk)
    if not isinstance(sk, Sketch):
        sk = Sketch(sk.faces())
    if spec.shape == "outline":                               # the plate was grown around it: nothing to clip
        return sk, warnings
    inside = inset(outline, EDGE_MARGIN)
    if inside is None:
        return None, warnings + ["הצורה קטנה מדי לתוכן. / shape too small for content."]
    area0 = sum(f.area for f in sk.faces())
    clipped = Sketch((sk & inside).faces()) if sk.faces() else sk
    area1 = sum(f.area for f in clipped.faces())
    if area1 < 0.5:
        return None, warnings + ["העיצוב יצא מחוץ לצורה. / content is outside the shape."]
    if area1 < area0 * 0.99:
        warnings.append("חלק מהעיצוב נחתך בקצה הצורה — הקטינו או הזיזו אותו. / part of the content was cut at the edge.")
    detail = min_detail_mm(clipped)
    if detail < 0.8:
        warnings.append(f"פרט דק ({detail:.2f} מ\"מ) — ייתכן שלא יודפס היטב; הגדילו את התוכן. / thin detail {detail:.2f} mm.")
    return clipped, warnings


OUTLINE_BORDER = 3.0     # button border around the content for the "outline" shape (mm)
OUTLINE_GROW = OUTLINE_BORDER + SHAPE_CLICKER.wall + SHAPE_CLICKER.gap   # content edge -> base edge


def outline_shape(spec: ShapeSpec, size: float) -> tuple[Sketch, list[str]]:
    """Base outline that follows the content's contour (and always covers the switch body), `size` mm."""
    base, warnings = content_sketch(spec)
    if base is None:
        return Sketch() + Circle(size / 2), warnings + ["אין תוכן לצורת המתאר — הוצג עיגול. / no content: circle used."]
    bb = base.bounding_box()
    inner = size - 2 * OUTLINE_GROW
    sk = Sketch(base.scale(inner / max(bb.size.X, bb.size.Y)).faces())
    bb = sk.bounding_box()
    sk = Pos(-bb.center().X, -bb.center().Y) * (Rot(0, 0, max(-180.0, min(180.0, spec.rotation))) * sk)
    # 2-D growth with Clipper (manifold3d): always terminates, unlike OCC offsets on complex glyphs
    plate = _grow_outline(sk, OUTLINE_GROW, BODY_FOOTPRINT, closing=2.0)
    if plate is None:
        return Sketch() + Circle(size / 2), warnings + ["לא ניתן לבנות מתאר — הוצג עיגול. / outline failed: circle used."]
    return plate, warnings


def _to_xs(sk: Sketch):
    """Outer contours of a sketch as a Clipper cross-section (manifold3d)."""
    import manifold3d as m
    import numpy as np

    from .symbols import _sample_wire

    loops = []
    for f in sk.faces():                        # every contour counter-clockwise, so NonZero = union
        lp = _sample_wire(f.outer_wire(), 0.2)
        x, y = lp[:, 0], lp[:, 1]
        loops.append(lp if (x * np.roll(y, -1) - np.roll(x, -1) * y).sum() > 0 else lp[::-1])
    return m.CrossSection([lp.tolist() for lp in loops], m.FillRule.NonZero) if loops else None


def inset(sk: Sketch, d: float) -> Sketch | None:
    """The outline moved inwards by d mm (robust 2-D offset)."""
    import manifold3d as m

    xs = _to_xs(sk)
    return _from_xs(xs.offset(-d, m.JoinType.Round, circular_segments=72).simplify(0.01)) if xs else None


def _grow_outline(sk: Sketch, border: float, foot: float, closing: float) -> Sketch | None:
    """Outer contours of `sk`, grown by `border`, plus the switch body's footprint; then a morphological
    closing that bridges gaps between letters / lines and rounds inner corners. Holes are filled."""
    import manifold3d as m

    xs = _to_xs(sk)
    if xs is None:
        return None
    sq = (foot - 2 * border) / 2                # grown by `border` below, it covers the body footprint
    xs = xs + m.CrossSection.square((2 * sq, 2 * sq), center=True)
    xs = xs.offset(border + closing, m.JoinType.Round, circular_segments=72)
    xs = xs.offset(-closing, m.JoinType.Round, circular_segments=72).simplify(0.01)
    return _from_xs(xs)


def _from_xs(xs) -> Sketch | None:
    out = Sketch()
    holes = []
    for poly in xs.to_polygons():
        pts = [(float(x), float(y)) for x, y in poly]
        if len(pts) < 3:
            continue
        area = 0.5 * sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]))
        if area > 0:
            out += _poly(*pts)
        else:
            holes.append(pts)
    for h in holes:
        out -= _poly(*h)
    return Sketch(out.faces()) if out.faces() else None


def effective_size(spec: ShapeSpec) -> float:
    """The size that is built: within 20-70 mm and never smaller than the switch body needs."""
    size = max(MIN_SIZE, min(MAX_SIZE, spec.size))
    if spec.shape != "outline" and spec.shape in SHAPES:
        size = max(size, float(full_base_size(spec.shape)))
    return min(size, MAX_SIZE)


def plate_outline(spec: ShapeSpec) -> tuple[Sketch, list[str]]:
    """The base outline (the button is this, inset by the cup wall), centred on the switch."""
    size = effective_size(spec)
    if spec.shape == "outline":
        return outline_shape(spec, size)
    warn = [] if size <= spec.size + 1e-6 else [
        f"הגודל הוגדל ל־{size:g} מ״מ כדי שהמתג ייכנס בצורה. / size raised to {size:g} mm for the switch."]
    return shape_outline(spec.shape, size), warn


def shape_cap(spec: ShapeSpec, style=None, outline: Sketch | None = None, keycap=None,
              skirt_z: float | None = None, keepout_z: float | None = None):
    """(button solid, inlay solid or None, warnings) in the keycap-local frame (z=0 = the keycap core's
    skirt bottom). `outline` is the BASE outline; the button is that shape minus the cup wall and gap.
    `keycap` is the regular blank keycap (local frame) used as the core. `skirt_z` is where the shell's
    walls end (local z, below 0 = deeper into the cup); over the switch body they stop at `keepout_z`
    so the button never touches the body when pressed."""
    style = style or KEYCAP_STYLES["standard"]
    if outline is None:
        outline, pre_warn = plate_outline(spec)
    else:
        pre_warn = []
    btn = inset(outline, SHAPE_CLICKER.wall + SHAPE_CLICKER.gap)
    need = Sketch() + RectangleRounded(style.bottom_width + 0.4, style.bottom_width + 0.4, style.corner_radius)
    if btn is None or sum(f.area for f in (need - btn).faces()) > 0.5:
        raise ValueError("הצורה קטנה מדי למתג — הגדילו אותה. / shape too small for the switch.")
    inner = inset(btn, SHAPE_CLICKER.shell)
    if inner is None:
        raise ValueError("הצורה קטנה מדי. / shape too small.")
    if keycap is None:
        from .keycap import keycap_body

        keycap = keycap_body(style)
    h = style.height
    z_low = 0.0 if skirt_z is None else min(0.0, skirt_z)
    button = Pos(0, 0, z_low) * extrude(btn, h - z_low)
    button = button - Pos(0, 0, z_low - 1) * extrude(inner, h - style.top_thickness - z_low + 1)
    if keepout_z is not None and keepout_z > z_low:
        foot = Sketch() + RectangleRounded(BODY_FOOTPRINT, BODY_FOOTPRINT, 3.0)
        button = button - Pos(0, 0, z_low - 1) * extrude(foot, keepout_z - z_low + 1)
    button = button + keycap
    content, warnings = place_content(spec, btn)
    warnings = pre_warn + warnings
    inlay = None
    if content is not None:
        inlay = Pos(0, 0, h - INLAY_DEPTH) * extrude(content, INLAY_DEPTH)
        button = button - Pos(0, 0, h - INLAY_DEPTH) * extrude(content, INLAY_DEPTH + 0.5)
    solids = button.solids()
    if len(solids) != 1:
        raise ValueError(f"button produced {len(solids)} solids")
    return solids[0], inlay, warnings


def shape_project(spec: ShapeSpec) -> Project:
    """The one-key project whose body carries the shape cap (keychain included)."""
    from ..text.engine import insert_key_visual, sync_keys_from_text

    p = Project(name="shape")
    sync_keys_from_text(p, "")
    insert_key_visual(p, "right", None, "blank", "")
    p.keychain.enabled = False             # the shaped base carries its own keychain tab (shaped_base)
    p.keychain.side = spec.keychain_side if spec.keychain_side in ("top", "bottom", "left", "right") else "top"
    p.colors.body, p.colors.cap, p.colors.legend = spec.body_color, spec.plate_color, spec.content_color
    p.keycap_style = "standard"
    st = KEYCAP_STYLES["standard"]
    p.keycap_height = min_keycap_height(st) + st.stem_offset      # as low as the stem allows
    return p


KC_SIDE_ANGLE = {"top": 0.0, "right": 90.0, "bottom": 180.0, "left": -90.0}   # rotates that side to +Y


def shaped_base(spec: ShapeSpec, outline: Sketch, body, body_spec, cx: float, cy: float, top: float):
    """Cup in the shape of `outline` with a thin floor. The switch sits on the regular one-key body
    (pocket, plate hole, clip notches - kept exactly, up to its switch plate) standing in the middle;
    with a wall of SHAPE_CLICKER.wall up to `top` (the rim). A keychain tab sticks out of the chosen
    side at the bottom."""
    from ..model.project import KeychainSpec

    bb = body.bounding_box()
    z0 = bb.min.Z
    floor = z0 + body_spec.plate_top_z
    cup_in = inset(outline, SHAPE_CLICKER.wall)
    if cup_in is None:
        raise ValueError("הצורה קטנה מדי. / shape too small.")
    big = max(bb.size.X, bb.size.Y) + 400
    lower_body = body & (Pos(bb.center().X, bb.center().Y, z0 - 1) * Box(
        big, big, floor - z0 + 1, align=(Align.CENTER, Align.CENTER, Align.MIN)))
    inner = Pos(bb.center().X, bb.center().Y, z0 - 0.5) * Box(
        bb.size.X - 2 * body_spec.outer_wall, bb.size.Y - 2 * body_spec.outer_wall, floor - z0 + 0.5,
        align=(Align.CENTER, Align.CENTER, Align.MIN))
    # a real cup: thin floor everywhere, the switch on the regular body standing in the middle
    cup = Pos(cx, cy, z0 + body_spec.floor) * extrude(cup_in, top - z0 - body_spec.floor + 1.0)
    base = (Pos(cx, cy, z0) * extrude(outline, top - z0) - cup - inner) + lower_body
    if spec.keychain:
        k = KeychainSpec()
        a = KC_SIDE_ANGLE.get(spec.keychain_side, 0.0)
        reach = (Rot(0, 0, a) * outline).bounding_box().max.Y          # shape edge on that side
        length = reach + k.length
        tab = Sketch() + Pos(0, length / 2) * RectangleRounded(k.width, length, k.corner_radius)
        tab -= Pos(0, reach + k.length - k.hole_diameter / 2 - 2.0) * Circle(k.hole_diameter / 2)
        tab = Rot(0, 0, -a) * tab
        tab_solid = Pos(cx, cy, z0) * extrude(Sketch(tab.faces()), min(k.thickness, floor - z0))
        base = base + (tab_solid - cup)          # only outside the cup
    solids = base.solids() if hasattr(base, "solids") else []
    if len(solids) != 1:
        raise ValueError("לא ניתן לבנות את הבסיס בצורה הזו. / shaped base is not one solid.")
    return solids[0]


def build_shape_clicker(spec: ShapeSpec, fonts=None, switches: bool = False):
    """BuildResult with body + shape plate + inlay. Same consumers as every clicker (preview,
    validation, Bambu export)."""
    from .builder import Part, build_project

    p = shape_project(spec)
    res = build_project(p, fonts, include_switches=switches)
    if not res.ok:
        return res
    cap_part = next(pt for pt in res.parts if pt.role == "cap")
    # placement: the same translation as the regular cap it replaces
    bb_cap = cap_part.local.bounding_box()
    bb_w = cap_part.solid.bounding_box()
    dx, dy, dz = (bb_w.min.X - bb_cap.min.X, bb_w.min.Y - bb_cap.min.Y, bb_w.min.Z - bb_cap.min.Z)
    try:
        outline, pre_warn = plate_outline(spec)
        body_part = next(pt for pt in res.parts if pt.role == "body")
        bb_body = body_part.solid.bounding_box()
        rim = bb_body.max.Z                                  # the base is as high as the regular body
        mech = res.mech
        # the shell reaches skirt_depth into the cup; over the switch body it stays high enough that a
        # full press keeps min_press_clearance above the body's top (the switch plate)
        skirt_world = rim - SHAPE_CLICKER.skirt_depth
        keepout_world = bb_body.min.Z + mech.body.plate_top_z + mech.switch.travel + mech.min_press_clearance
        plate, inlay, warns = shape_cap(spec, res.style, outline, cap_part.local,
                                        skirt_z=skirt_world - dz, keepout_z=keepout_world - dz)
        base = shaped_base(spec, outline, body_part.solid, mech.body, dx, dy, rim)
    except ValueError as e:
        res.errors.append(str(e))
        return res
    res.warnings += pre_warn + warns
    body_part.solid, body_part.mesh = base, None
    tag = cap_part.group
    res.parts = [pt for pt in res.parts if pt.role not in ("cap", "legend")]
    res.parts.append(Part(f"{tag}_cap", "cap", Pos(dx, dy, dz) * plate, spec.plate_color, cap_part.key_id,
                          group=tag, local=plate))
    if inlay is not None:
        res.parts.append(Part(f"{tag}_legend", "legend", Pos(dx, dy, dz) * inlay, spec.content_color,
                              cap_part.key_id, group=tag, local=inlay))
    return res
