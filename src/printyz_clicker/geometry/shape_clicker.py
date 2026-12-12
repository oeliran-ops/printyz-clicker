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

from ..config.mechanical import KEYCAP_STYLES, SHAPE_CLICKER
from ..model.project import Project
from .lettering import merged_outline, min_detail_mm, safe_offset
from .symbols import _poly, _star_pts, heart, symbol_sketch

INLAY_DEPTH = 0.6        # flush colour inlay depth, same as letters
EDGE_MARGIN = 1.2        # content keeps this far from the plate edge
MIN_SIZE, MAX_SIZE = 20.0, 70.0
MAX_SCALE_PCT = 150.0    # design size inside the shape (100 % = the default fitting box)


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
    if shape_id not in _FULL_BASE:            # (setdefault would compute it on every call)
        _FULL_BASE[shape_id] = _compute_full_base(shape_id)
    return _FULL_BASE[shape_id]


_FULL_BASE: dict[str, int] = {}


def _compute_full_base(shape_id: str) -> int:
    """Both must hold: the base covers the switch body, and the button (the base minus wall + gap)
    holds the regular keycap core."""
    st = KEYCAP_STYLES["standard"]
    foot = Sketch() + RectangleRounded(BODY_FOOTPRINT, BODY_FOOTPRINT, 2.0)
    need = Sketch() + RectangleRounded(st.bottom_width + 0.4, st.bottom_width + 0.4, st.corner_radius)
    for size in range(int(MIN_SIZE), int(MAX_SIZE) + 1):
        o = shape_outline(shape_id, size)
        if sum(f.area for f in (foot - o).faces()) > 0.5:
            continue
        btn = inset(o, SHAPE_CLICKER.wall + SHAPE_CLICKER.gap)
        if btn is not None and sum(f.area for f in (need - btn).faces()) < 0.5:
            return size
    return int(MAX_SIZE) + 1


# --- spec ----------------------------------------------------------------------------------------
@dataclass
class ShapeSpec:
    shape: str = "circle"
    size: float = 35.0                   # longest side of the shape, mm
    content: str = "icon"                # icon | svg | text | none
    with_text: bool = False              # icon / svg content: add the text lines under the picture
    icon: str = "star"                   # symbol id (content == "icon")
    svg_path: str = ""                   # file path (content == "svg")
    svg_layers: list = field(default_factory=list)    # multi-colour SVG: one file per colour, paint order
    layer_colors: list = field(default_factory=list)  # filament colour of each layer
    text: str = ""                       # content == "text"
    font_path: str = ""
    font_id: str = ""                    # registry id of the font (kept with orders)
    bottom_text: str = ""                # optional text on the underside of the base (developer option)
    bottom_font_path: str = ""
    bottom_font_id: str = ""
    bottom_color: str = "#2B2B2B"
    scale_pct: float = 70.0              # content size relative to the shape
    offset_x: float = 0.0                # mm, + = right
    offset_y: float = 0.0                # mm, + = up
    rotation: float = 0.0                # degrees, -180..180
    plate_color: str = "#2B2B2B"
    content_color: str = "#FFD400"
    body_color: str = "#F2F2F2"
    keychain: bool = True
    keychain_side: str = "top"
    keychain_offset: float = 0.0         # mm along the side from its middle: + = right (top / bottom side)
                                         # or up (left / right side); kept on the shape's edge
    text_scale_pct: float = 60.0         # icon + text: the text block's height, % of the picture's height
    text_layout: str = "below"           # icon + text: "below" the icon, or "around" it on arcs (a round stamp)
    scale_ref: str = "box"               # what scale_pct is a share of: "max" = the largest size that fits
                                         # EDGE_MARGIN from the edge (new designs); "box" = the old fitting box
                                         # (orders saved before keep their size)
    line_colors: list = field(default_factory=list)   # text lines: a filament each ("" = content_color)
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


LINE_GAP = 1.4          # gap between stacked lines, in font units (font size 10): a tight block of text


def _text_sketch(spec: ShapeSpec) -> Sketch | None:
    """The text lines stacked top to bottom, each centred, LINE_GAP apart measured on the real glyphs
    (so every font gets the same tight, even spacing - no tall gap between the lines)."""
    parts = _text_lines(spec)
    if not parts:
        return None
    sk = Sketch()
    for one in parts:
        sk += one
    return Sketch(sk.faces())


def _text_lines(spec: ShapeSpec) -> list:
    """The text lines, each its own sketch, already stacked (the union is _text_sketch)."""
    lines = [ln.strip() for ln in spec.text.strip().splitlines() if ln.strip()][:3]
    parts = []
    for ln in lines:
        one = merged_outline(Text(_visual_order(ln), font_size=10.0, font_path=spec.font_path or None,
                                  align=(Align.CENTER, Align.CENTER)))
        if one is not None and one.faces():
            parts.append(Sketch(one.faces()))
    out, y = [], 0.0
    for one in parts:
        bb = one.bounding_box()
        out.append(Sketch((Pos(-bb.center().X, y - bb.max.Y) * one).faces()))
        y -= bb.size.Y + LINE_GAP
    return out


def _norm(sk: Sketch, ref: Sketch) -> Sketch:
    """Scale / move `sk` the way `ref` is normalised into the 10-unit box (shared by colour layers)."""
    bb = ref.bounding_box()
    s = 10.0 / max(bb.size.X, bb.size.Y)
    return Sketch((Pos(-bb.center().X * s, -bb.center().Y * s) * sk.scale(s)).faces())


def svg_layer_sketches(spec: ShapeSpec) -> tuple[list[Sketch], list[str]]:
    """The colour layers, normalised together; each layer minus the layers painted over it. Cached."""
    return _cached(("layers",) + _content_key(spec), lambda: _svg_layer_sketches(spec))


def _svg_layer_sketches(spec: ShapeSpec) -> tuple[list[Sketch], list[str]]:
    from .symbols import svg_sketch

    raw, warnings = [], []
    for f in spec.svg_layers:
        sk, w = svg_sketch(f, normalise=False)
        raw.append(Sketch([x if x.normal_at().Z > 0 else -x for x in sk.faces()]))
        warnings += w
    union = Sketch()
    for sk in raw:
        union += sk
    out = []
    for i, sk in enumerate(raw):
        for later in raw[i + 1:]:
            sk = sk - later
        sk = Sketch(sk.faces())
        out.append(_norm(sk, union) if sk.faces() else Sketch())
    return out, warnings


def _picture_sketch(spec: ShapeSpec) -> tuple[Sketch | None, list[str]]:
    if spec.content == "icon" and spec.icon:
        return symbol_sketch(spec.icon), []
    if spec.content == "svg" and len(spec.svg_layers) > 1:
        layers, w = svg_layer_sketches(spec)
        union = Sketch()
        for sk in layers:
            union += sk
        return Sketch(union.faces()), w
    if spec.content == "svg" and spec.svg_path:
        from .symbols import svg_sketch

        sk, w = svg_sketch(spec.svg_path)
        # SVG contours come in either winding: face every region up (+Z) so unions don't cancel out
        ups = [f if f.normal_at().Z > 0 else -f for f in sk.faces()]
        return Sketch(ups), w
    return None, []


def content_sketch(spec: ShapeSpec) -> tuple[Sketch | None, list[str]]:
    """The content (picture, text, or picture above text), or None. Cached: building text is slow."""
    return _cached(("content",) + _content_key(spec), lambda: _content_sketch(spec))


def _content_sketch(spec: ShapeSpec) -> tuple[Sketch | None, list[str]]:
    parts, warnings = content_parts(spec)
    if not parts:
        return None, warnings
    sk = Sketch()
    for _, one in parts:
        sk += one
    return Sketch(sk.faces()), warnings


def _svg_only(spec: ShapeSpec) -> bool:
    """A picture / logo without text: it never needs CAD geometry until the very end (fast route)."""
    return spec.content == "svg" and not (spec.with_text and spec.text.strip()) and bool(
        spec.svg_layers or spec.svg_path)


def _svg_layer_xs(spec: ShapeSpec) -> tuple[list, list[str]]:
    """The colour layers of a picture / logo as cross-sections, each minus the layers painted over it,
    normalised together into the 10-unit box (exactly like svg_layer_sketches)."""
    import manifold3d as m

    from .symbols import svg_xs

    raw, warnings = [], []
    for f in spec.svg_layers:
        xs, w = svg_xs(f)
        raw.append(xs)
        warnings += w
    union = m.CrossSection.batch_boolean(raw, m.OpType.Add)
    x0, y0, x1, y1 = union.bounds()
    s = 10.0 / max(x1 - x0, y1 - y0, 1e-9)
    out = []
    for i, xs in enumerate(raw):
        later = raw[i + 1:]
        if later:
            xs = xs - m.CrossSection.batch_boolean(later, m.OpType.Add)
        out.append(xs.translate((-(x0 + x1) / 2, -(y0 + y1) / 2)).scale((s, s)))
    return out, warnings


def content_xs(spec: ShapeSpec):
    """(cross-section or None, warnings): the content in the same frame as content_sketch. Pictures and
    logos are read straight from the SVG into Clipper (no CAD round trip); text goes through its sketch."""
    return _cached(("content_xs",) + _content_key(spec), lambda: _content_xs(spec))


def _content_xs(spec: ShapeSpec):
    import manifold3d as m

    if _svg_only(spec):
        from .symbols import svg_xs

        if len(spec.svg_layers) > 1:
            layers, w = _cached(("layer_xs",) + _content_key(spec), lambda: _svg_layer_xs(spec))
            return m.CrossSection.batch_boolean(layers, m.OpType.Add), w
        return svg_xs(spec.svg_path or spec.svg_layers[0], normalise=True)
    base, warnings = content_sketch(spec)
    return (_sketch_xs(base) if base is not None else None), warnings


def content_layers_xs(spec: ShapeSpec):
    """The content's parts that get their own colour, as cross-sections in the content frame: the colour
    layers of a picture, or the picture and each text line. None when the content is one colour."""
    def make():
        if spec.content == "svg" and len(spec.svg_layers) > 1:
            if _svg_only(spec):
                return _cached(("layer_xs",) + _content_key(spec), lambda: _svg_layer_xs(spec))[0]
            layers, _ = svg_layer_sketches(spec)
            return [_sketch_xs(x) if x.faces() else None for x in layers]
        pieces, _ = content_parts(spec)
        if len(pieces) > 1:
            return [_sketch_xs(x) if x.faces() else None for _, x in pieces]
        return None
    return _cached(("parts_xs",) + _content_key(spec), make)


def _outer(xs):
    """The cross-section with its holes filled (outer contours only)."""
    import manifold3d as m

    outs = [p for p in xs.to_polygons() if len(p) >= 3 and _poly_area(p) > 0]
    return m.CrossSection([p.tolist() if hasattr(p, "tolist") else p for p in outs], m.FillRule.NonZero)


def _poly_area(p) -> float:
    return 0.5 * sum(float(x0) * float(y1) - float(x1) * float(y0)
                     for (x0, y0), (x1, y1) in zip(p, list(p[1:]) + [p[0]]))


def _span(base) -> tuple[float, float, float, float]:
    """(min x, min y, max x, max y) of a sketch or a cross-section."""
    if hasattr(base, "bounds"):
        return tuple(base.bounds())
    bb = base.bounding_box()
    return bb.min.X, bb.min.Y, bb.max.X, bb.max.Y


def content_parts(spec: ShapeSpec) -> tuple[list, list[str]]:
    """[("picture" | "line", sketch)] in the content's own frame (their union is content_sketch): each
    text line apart, so it can be printed in its own colour. Icon + text: the text block is
    text_scale_pct of the picture's height (smaller than the picture by default). Cached."""
    return _cached(("parts",) + _content_key(spec), lambda: _content_parts(spec))


def _content_parts(spec: ShapeSpec) -> tuple[list, list[str]]:
    if spec.content == "text":
        return ([("line", x) for x in _text_lines(spec)] if spec.text.strip() else []), []
    pic, warnings = _picture_sketch(spec)
    if pic is None:
        return [], warnings
    lines = _text_lines(spec) if spec.with_text and spec.text.strip() else []
    if not lines:
        return [("picture", pic)], warnings
    if spec.text_layout == "around":
        return _around(spec, pic), warnings
    pb = pic.bounding_box()
    pic = Sketch(pic.scale(20.0 / max(pb.size.X, pb.size.Y)).faces())
    pb = pic.bounding_box()
    top = max(x.bounding_box().max.Y for x in lines)
    bottom = min(x.bounding_box().min.Y for x in lines)
    left = min(x.bounding_box().min.X for x in lines)
    right = max(x.bounding_box().max.X for x in lines)
    k = pb.size.Y * min(max(spec.text_scale_pct, 30.0), 120.0) / 100.0 / max(top - bottom, 1e-6)
    gap = 2.5
    pic = Pos(-pb.center().X, -pb.min.Y + gap / 2) * pic
    cx = (left + right) / 2
    lines = [Sketch((Pos(-cx * k, -top * k - gap / 2) * x.scale(k)).faces()) for x in lines]
    return [("picture", Sketch(pic.faces()))] + [("line", x) for x in lines], warnings


ARC_MAX = math.radians(150)    # text around the icon never spans more than this much of the circle
ARC_GAP = 1.2                  # between the icon and the text (icon diameter 20)


def _glyphs(text: str, font_path: str) -> list:
    """[(sketch, advance)] of each character of one line in visual (left-to-right) order, at font size
    10, each centred on x = 0 with the baseline at y = 0 (a space is an empty advance)."""
    out = []
    for ch in _visual_order(text):
        if ch.isspace():
            out.append((None, 3.2))
            continue
        t = Text(ch, font_size=10.0, font_path=font_path or None, align=(Align.CENTER, Align.NONE))
        one = merged_outline(t)
        if one is None or not one.faces():
            continue
        bb = one.bounding_box()
        out.append((Sketch((Pos(-bb.center().X, 0) * one).faces()), bb.size.X + 0.9))
    return out


def _arc_line(text: str, font_path: str, radius: float, height: float, top: bool):
    """One line bent along a circle around the origin: on the TOP arc the letters stand outwards (read
    left to right over the top), on the BOTTOM arc they stand inwards (read left to right under it);
    either way they read upright. `radius` is where the letters' inner edge sits, `height` their size."""
    gl = _glyphs(text, font_path)
    if not gl:
        return None
    # the line's real extent (fonts differ: STaM letters with their crowns are taller)
    y0 = min(g.bounding_box().min.Y for g, _ in gl if g is not None)
    y1 = max(g.bounding_box().max.Y for g, _ in gl if g is not None)
    tall = max(y1 - y0, 1e-6)
    k = height / tall
    width = sum(a for _, a in gl) * k
    r_mid = radius + height / 2
    if width / r_mid > ARC_MAX:                        # too long: smaller letters, never past the arc
        k *= ARC_MAX * r_mid / width
        height = tall * k
        r_mid = radius + height / 2
        width = sum(a for _, a in gl) * k
    sk, x = Sketch(), -width / 2
    for one, adv in gl:
        a = adv * k
        if one is not None:
            t = (x + a / 2) / r_mid                    # angle from the arc's middle
            g = Pos(0, -(y0 + y1) / 2 * k + height / 2) * one.scale(k)    # the line's middle at height/2
            if top:
                ang = math.pi / 2 - t
                g = Pos(r_mid * math.cos(ang), r_mid * math.sin(ang)) * (Rot(0, 0, math.degrees(ang) - 90) *
                                                                         Pos(0, -height / 2) * g)
            else:
                ang = -math.pi / 2 + t
                g = Pos(r_mid * math.cos(ang), r_mid * math.sin(ang)) * (Rot(0, 0, math.degrees(ang) + 90) *
                                                                         Pos(0, -height / 2) * g)
            sk += g
        x += a
    return Sketch(sk.faces()) if sk.faces() else None


def _around(spec: ShapeSpec, pic: Sketch) -> list:
    """Icon + text as a round stamp: the icon in the middle, one line on an arc under it - two or more:
    the first over it, the rest under it. The text height is text_scale_pct of a fixed share of the
    icon, so the round composition keeps its shape."""
    lines = [ln.strip() for ln in spec.text.strip().splitlines() if ln.strip()][:3]
    pb = pic.bounding_box()
    pic = Sketch((Pos(-pb.center().X, -pb.center().Y) * pic.scale(20.0 / max(pb.size.X, pb.size.Y))).faces())
    # the icon's real reach from its centre (a square icon reaches further at its corners)
    reach = max((v.X ** 2 + v.Y ** 2) ** 0.5 for f in pic.faces() for v in f.outer_wire().positions(
        [i / 64 for i in range(64)]))
    height = 20.0 * 0.3 * min(max(spec.text_scale_pct, 30.0), 120.0) / 100.0
    radius = reach + ARC_GAP
    parts = [("picture", pic)]
    arcs = [(lines[0], False)] if len(lines) == 1 else [(lines[0], True), (" ".join(lines[1:]), False)]
    for text, top in arcs:
        one = _arc_line(text, spec.font_path, radius, height, top)
        if one is not None:
            parts.append(("line", one))
    return parts


PLACED_FIT = [0.0]       # design size (%) actually used by the last place_content (after fitting)
MIN_PRINT_LINE = 0.50    # mm: lines of a picture / logo thinner than this are thickened to it (only those
                         # lines: everything else is printed exactly as drawn)
MIN_PRINT_AREA = 0.5     # mm²: smaller specks are left out


def _sketch_xs(sk: Sketch):
    """A content sketch (holes included) as a Clipper cross-section: placing, fitting and clipping a
    picture with hundreds of holes takes milliseconds there instead of seconds of CAD booleans."""
    import manifold3d as m

    bb = sk.bounding_box()
    step = max(bb.size.X, bb.size.Y, 1e-3) / 1500
    loops = []
    for f in sk.faces():
        for w in [f.outer_wire(), *f.inner_wires()]:
            lp = _wire_points(w, step)
            if len(lp) >= 3:
                loops.append(lp.tolist())
    return m.CrossSection(loops, m.FillRule.EvenOdd)


def _xs_detail(xs) -> float:
    """min_detail_mm for a cross-section: 2*area/perimeter of its smallest-detail piece."""
    import math

    vals = []
    for piece in xs.decompose():
        per = 0.0
        for poly in piece.to_polygons():
            n = len(poly)
            per += sum(math.dist(poly[k], poly[(k + 1) % n]) for k in range(n))
        if per > 0:
            vals.append(2 * piece.area() / per)
    return min(vals) if vals else 0.0


def _printable_drawing(xs) -> tuple:
    """A placed picture / logo (cross-section) made printable: specks under MIN_PRINT_AREA left out;
    only the lines thinner than MIN_PRINT_LINE are thickened (to about MIN_PRINT_LINE), the rest stays
    exactly as drawn."""
    import manifold3d as m

    notes = []
    pieces = xs.decompose()
    keep = [x for x in pieces if x.area() >= MIN_PRINT_AREA]
    if len(keep) < len(pieces):
        notes.append(f"{len(pieces) - len(keep)} נקודות זעירות בציור הושמטו. / tiny specks left out.")
    if not keep:
        return xs, notes
    xs = m.CrossSection.compose(keep)
    detail = _xs_detail(xs)
    if detail < MIN_PRINT_LINE:
        r = MIN_PRINT_LINE / 2
        jt = m.JoinType.Round
        # the thin parts: what an opening with a MIN_PRINT_LINE wide pen loses
        opened = xs.offset(-r, jt, circular_segments=24).offset(r, jt, circular_segments=24)
        thin = xs - opened
        grow = max(0.02, (MIN_PRINT_LINE - detail) / 2)
        xs = (xs + thin.offset(grow, jt, circular_segments=24)).simplify(0.01)
        notes.append(f"קווים דקים מ־{MIN_PRINT_LINE:.1f} מ\"מ בציור עובו ל־{MIN_PRINT_LINE:.1f} מ\"מ כדי שיודפסו; "
                     "כל השאר נשאר כמו בקובץ. / thin lines thickened to 0.5 mm.")
    return xs, notes


def place_content(spec: ShapeSpec, outline: Sketch, layers: list | None = None):
    """Scale, rotate and move the content, then keep it inside the button (with EDGE_MARGIN) - it never
    reaches past the edge. With `layers` (any non-None value) the result is the content's colour parts
    (content_layers_xs) placed the same way: (list of layer sketches, warnings)."""
    content, parts, warnings = place_all(spec, outline, split=layers is not None)
    return (parts if layers is not None else content), warnings


def place_all(spec: ShapeSpec, outline: Sketch, split: bool = True):
    """(content sketch or None, [colour part sketches] or None, warnings): the content placed once, and
    its colour parts (when it has several) cut from that same placement."""
    xs, parts, warnings = _place_xs(spec, outline, split)
    if xs is None:
        return None, None, warnings
    sk = _from_xs(xs)
    if sk is None:
        return None, None, warnings + ["העיצוב יצא מחוץ לצורה. / content is outside the shape."]
    if parts is not None:
        out = []
        for x in parts:
            one = _from_xs(x.simplify(0.005)) if not x.is_empty() else None
            out.append(one if one is not None else Sketch())
        parts = out
    return sk, parts, warnings


def _place_xs(spec: ShapeSpec, outline: Sketch, split: bool):
    """Placement and clipping on Clipper cross-sections: (content xs or None, [part xs] or None, warnings)."""
    import manifold3d as m

    base_xs, warnings = content_xs(spec)
    if base_xs is None or base_xs.is_empty():
        return None, None, list(warnings)
    warnings = list(warnings)
    ckey = _content_key(spec)
    bx0, by0, bx1, by1 = base_xs.bounds()
    bw, bh = bx1 - bx0, by1 - by0
    obb = outline.bounding_box()
    # text is fitted to a wide box, icons to a square one
    if spec.shape == "outline":                               # plate was grown around the content
        box_w = box_h = max(obb.size.X, obb.size.Y) - 2 * OUTLINE_BORDER
    elif spec.content == "text" or bw > 1.4 * bh:             # text and wide logos: use the width
        box_w, box_h = obb.size.X * 0.78, obb.size.Y * 0.5
    else:
        box_w = box_h = min(obb.size.X, obb.size.Y) * 0.72
    pct = min(max(spec.scale_pct, 20.0), MAX_SCALE_PCT) / 100.0
    if spec.shape == "outline":
        pct = 1.0
    s = min(box_w / bw, box_h / bh) * pct
    if spec.shape == "outline":                               # exactly the scale outline_shape used
        s = outline_params(spec, base_xs, effective_size(spec))[0]
    rot = max(-180.0, min(180.0, spec.rotation))
    lim = max(obb.size.X, obb.size.Y) / 2
    ox, oy = max(-lim, min(lim, spec.offset_x)), max(-lim, min(lim, spec.offset_y))
    if spec.shape == "outline":
        ox = oy = 0.0                                           # the button follows the content
        if _hugs(spec):
            sx, sy = switch_spot(spec, effective_size(spec))
            ox, oy = -sx, -sy
    bcx, bcy = (bx0 + bx1) / 2, (by0 + by1) / 2
    layers = content_layers_xs(spec) if split else None

    def place(x, k):
        return x.scale((k, k)).translate((-bcx * k, -bcy * k)).rotate(rot).translate((ox, oy))

    outer = _to_xs(outline)
    if outer is None:
        return None, None, warnings + ["הצורה קטנה מדי לתוכן. / shape too small for content."]
    inside = outer.offset(-EDGE_MARGIN, m.JoinType.Round, circular_segments=40)
    if inside.is_empty():
        return None, None, warnings + ["הצורה קטנה מדי לתוכן. / shape too small for content."]
    if spec.scale_ref == "max" and spec.shape != "outline":
        # 100 % = the largest size whose every part stays EDGE_MARGIN inside the edge (with this rotation
        # and position), found by bisection; the customer's % is a share of that
        def fits(k):
            x = place(base_xs, k)
            a = x.area()
            return a > 0 and (x ^ inside).area() >= a * 0.999

        lo, hi = 0.0, s * 2.0
        while fits(hi) and hi < s * 64:
            lo, hi = hi, hi * 2.0
        for _ in range(22):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if fits(mid) else (lo, mid)
        pct_max = min(max(spec.scale_pct, 20.0), 100.0) / 100.0
        if spec.content == "svg":                # thin lines in a picture / logo: as big as it fits
            detail = _cached(("content_detail",) + ckey, lambda: _xs_detail(base_xs)) * lo * pct_max
            if detail < MIN_PRINT_LINE and pct_max < 1.0:
                pct_max = 1.0
                warnings.append("הלוגו הוגדל לגודל המקסימלי שנכנס בצורה, כדי שהקווים הדקים יודפסו. / logo enlarged.")
        s = lo * pct_max
        PLACED_FIT[0] = round(pct_max * 100.0, 1)
        xs = place(base_xs, s)
        return _finish(spec, xs, inside, warnings, layers, ckey, lambda x: place(x, s))
    # a logo / picture with thin details is printed as big as the shape allows, so they stay printable
    if spec.content == "svg" and spec.shape != "outline":
        detail = _cached(("content_detail",) + ckey, lambda: _xs_detail(base_xs)) * s
        if detail < MIN_PRINT_LINE:
            s = s * MAX_SCALE_PCT / (min(max(spec.scale_pct, 20.0), MAX_SCALE_PCT))
            warnings.append("הלוגו הוגדל לגודל המקסימלי שנכנס בצורה, כדי שהקווים הדקים יודפסו. / logo enlarged.")
    # the design never reaches past the shape: too big -> the largest size that fits (the page is told)
    s_req = s
    for _ in range(40):
        xs = place(base_xs, s)
        a0 = xs.area()
        if a0 <= 0 or (xs ^ inside).area() >= a0 * 0.995 or s < s_req * 0.25:
            break
        s *= 0.97
    PLACED_FIT[0] = round(min(max(spec.scale_pct, 20.0), MAX_SCALE_PCT) * s / s_req, 1)
    xs = place(base_xs, s)
    return _finish(spec, xs, inside, warnings, layers, ckey, lambda x: place(x, s))


def _finish(spec, xs, inside, warnings, layers, ckey, place):
    """Placed content (cross-section) made printable and clipped to the button; the colour layers
    (cross-sections in the content frame) placed the same way when given.
    Returns (content xs or None, [layer xs] or None, warnings)."""
    if spec.content == "svg":                     # pictures / logos: printable as they come
        xs, fixes = _printable_drawing(xs)
        warnings += fixes
    area0 = xs.area()
    clipped = _no_spikes((xs ^ inside).simplify(0.005))
    area1 = clipped.area()
    if area1 < 0.5:
        return None, None, warnings + ["העיצוב יצא מחוץ לצורה. / content is outside the shape."]
    if area1 < area0 * 0.99:                                   # only when moved off the shape
        warnings.append("חלק מהעיצוב יוצא מהצורה — הזיזו אותו חזרה למרכז. / part of the content is off the shape.")
    detail = _xs_detail(clipped)
    if detail < 0.8 and spec.content != "svg":                 # pictures were already thickened
        warnings.append(f"פרט דק ({detail:.2f} מ\"מ) — ייתכן שלא יודפס היטב; הגדילו את התוכן. / thin detail {detail:.2f} mm.")
    if layers is not None:
        return clipped, _split_layers(layers, ckey, place, clipped), warnings
    return clipped, None, warnings


class _Touch:
    """How much of a small region lies on each colour layer, fast: every layer is split into its pieces
    once, and a query only intersects the pieces whose boxes meet the region (not the whole layer)."""

    def __init__(self, xs: list):
        import numpy as np

        self.pieces, boxes, owner = [], [], []
        for k, x in enumerate(xs):
            if x.is_empty():
                continue
            for pc in x.decompose():
                self.pieces.append(pc)
                boxes.append(pc.bounds())
                owner.append(k)
        self.boxes = np.array(boxes, dtype=float).reshape(-1, 4)
        self.owner = np.array(owner, dtype=int)

    def areas(self, q) -> dict:
        x0, y0, x1, y1 = q.bounds()
        b = self.boxes
        hit = (b[:, 0] <= x1) & (b[:, 2] >= x0) & (b[:, 1] <= y1) & (b[:, 3] >= y0)
        out: dict = {}
        for j in hit.nonzero()[0]:
            a = (q ^ self.pieces[j]).area()
            if a > 0:
                out[int(self.owner[j])] = out.get(int(self.owner[j]), 0.0) + a
        return out


def _thicken_lines(xs: list, content) -> list:
    """A colour that is line art (a cartoon's black outlines: mostly lines thinner than one printed line)
    is widened evenly to about MIN_COLOUR_LINE - into the colours next to it, inside the drawing - so
    the slicer prints the lines instead of dropping them. Evenly: the lines stay smooth and unbroken.
    Colours of areas (letters, patches) are left exactly as drawn."""
    import manifold3d as m

    jt = m.JoinType.Round
    r = MIN_COLOUR_LINE / 2
    order = sorted(range(len(xs)), key=lambda k: -xs[k].area())
    for i in order:
        x = xs[i]
        if x.is_empty() or x.area() <= 0:
            continue
        thin = x - x.offset(-r * 0.9, jt, circular_segments=16).offset(r * 0.9, jt, circular_segments=16)
        if thin.area() < 0.5 * x.area():                    # areas, not line art
            continue
        per = sum(math.dist(p[j], p[(j + 1) % len(p)]) for p in thin.to_polygons() for j in range(len(p)))
        width = 2 * thin.area() / per if per > 0 else MIN_COLOUR_LINE
        if width >= MIN_COLOUR_LINE * 0.9:
            continue
        grow = (MIN_COLOUR_LINE - width) / 2
        wide = x.offset(grow, jt, circular_segments=24) ^ content
        add = wide - x
        xs[i] = wide
        for k in range(len(xs)):
            if k != i and not xs[k].is_empty():
                xs[k] = xs[k] - add
    return xs


def _no_spikes(xs, eps: float = 0.01):
    """The content without zero-width spikes and hair-thin slits (what clipping a traced drawing can
    leave at a sharp tip): the pocket cut into the button would get a zero-area face there, which no
    slicer mesh can be made of. eps mm - nothing that prints changes."""
    import manifold3d as m

    if xs.is_empty():
        return xs
    out = xs.offset(-eps, m.JoinType.Miter).offset(eps, m.JoinType.Miter)     # spikes and slivers
    out = out.offset(eps, m.JoinType.Miter).offset(-eps, m.JoinType.Miter)    # hair-thin slits
    out = out.offset(-0.002, m.JoinType.Miter).offset(0.0015, m.JoinType.Miter)      # no figure-8 pinches
    out = m.CrossSection.compose([pc for pc in out.decompose() if pc.area() > 0.005]) if not out.is_empty() else out
    return out.simplify(0.005)


def _split_layers(layers: list, ckey: tuple, place, content) -> list:
    """The colour layers placed like the content and cut to it, so together they fill exactly the
    pocket: what the content gained (thickened lines) goes to the layer it touches most."""
    import manifold3d as m

    xs = [(place(lx) ^ content) if lx is not None and not lx.is_empty() else m.CrossSection()
          for lx in layers]
    covered = m.CrossSection.batch_boolean(xs, m.OpType.Add) if xs else m.CrossSection()
    touch = _Touch(xs)
    add: dict = {}
    for piece in (content - covered).decompose():
        if piece.area() < 1e-4:
            continue
        near = touch.areas(piece.offset(0.15, m.JoinType.Round, circular_segments=12))
        best = max(near, key=near.get) if near else max(range(len(xs)), key=lambda k: xs[k].area())
        add.setdefault(best, []).append(piece)
    for k, pcs in add.items():
        xs[k] = m.CrossSection.batch_boolean([xs[k]] + pcs, m.OpType.Add)
    # a colour line thinner than one printed line ON the drawing's OUTER edge (the dark rim a picture's
    # soft edge leaves around a white border) is not part of the design: that part joins the colour it
    # lies against. Only the part on the edge - the lines inside that start at the outline (a shirt's
    # folds, a hand's outline) are the drawing and stay.
    r = MIN_COLOUR_LINE / 2
    jt = m.JoinType.Round
    edge = content - content.offset(-0.3, jt, circular_segments=16)          # the drawing's outer rim
    for i in range(len(xs)):
        if xs[i].is_empty():
            continue
        thin = xs[i] - xs[i].offset(-r, jt, circular_segments=16).offset(r, jt, circular_segments=16)
        rim = thin ^ edge
        pieces = [pc for pc in rim.decompose() if pc.area() >= 1e-4]
        if not pieces:
            continue
        others = _Touch([x if k != i else m.CrossSection() for k, x in enumerate(xs)])
        moved: dict = {}
        for piece in pieces:
            near = others.areas(piece.offset(0.15, jt, circular_segments=12))
            if not near or max(near.values()) <= 1e-6:
                continue
            moved.setdefault(max(near, key=near.get), []).append(piece)
        if moved:
            gone = [pc for pcs in moved.values() for pc in pcs]
            xs[i] = xs[i] - m.CrossSection.batch_boolean(gone, m.OpType.Add)
            for k, pcs in moved.items():
                xs[k] = m.CrossSection.batch_boolean([xs[k]] + pcs, m.OpType.Add)
    xs = _thicken_lines(xs, content)
    # what moving pieces between colours leaves: crumbs and hair-thin slivers - no geometry can be made
    # of them (degenerate faces), and they would not print anyway
    eps = 0.01
    for i in range(len(xs)):
        if xs[i].is_empty():
            continue
        # (grown back a hair less than shrunk: two lobes that touched at one point stay apart, so no
        # piece is pinched into a figure 8 - that point would make its mesh non-manifold)
        x = xs[i].offset(-eps, m.JoinType.Miter).offset(eps * 0.85, m.JoinType.Miter)
        xs[i] = m.CrossSection.compose([pc for pc in x.decompose() if pc.area() > 0.005]) if not x.is_empty() else x
    return xs


MIN_COLOUR_LINE = 0.45   # mm: a colour line thinner than this joins the colour next to it (one nozzle line)
OUTLINE_BORDER = 2.0     # button border around the content for the custom (outline) shape (mm)
OUTLINE_CLOSING = 1.0    # how much gaps between letters are bridged (small = follows the font closely)
OUTLINE_SMOOTH = 2.4     # x border: radius of the rounding that smooths bumps out of the contour
OUTLINE_MIN_CONTENT = 16.0   # the content's shorter side at least this (mm), so it covers the switch
OUTLINE_GROW = OUTLINE_BORDER + SHAPE_CLICKER.wall + SHAPE_CLICKER.gap   # content edge -> base edge


def outline_params(spec: ShapeSpec, base: Sketch, size: float) -> tuple[float, float, float]:
    """(content scale, border, closing) of a custom shape. The border grows with the letters (about a
    sixth of a line's height, 1.6-3.2 mm) so the clicker looks the same at every size, and the closing
    fills the gaps between letters and lines into one smooth piece."""
    x0, y0, x1, y1 = _span(base)
    sx, sy = x1 - x0, y1 - y0
    longest = max(sx, sy)
    n = max(1, len([ln for ln in spec.text.splitlines() if ln.strip()])) if spec.content == "text" else 1
    unit_h = sy / n if spec.content == "text" else min(sx, sy) * 0.6
    wg = SHAPE_CLICKER.wall + SHAPE_CLICKER.gap
    if spec.content == "svg" and not spec.with_text and spec.scale_ref == "max":
        # a picture / logo is one piece already: the button follows it EDGE_MARGIN away (no room lost
        # around it, the details as big as the clicker allows). Orders saved before keep their margin.
        border = EDGE_MARGIN
        return (size - 2 * (border + wg)) / longest, border, 0.5 * border
    border = OUTLINE_BORDER
    for _ in range(3):                         # border depends on the scale, the scale on the border
        k = (size - 2 * (border + wg)) / longest
        border = min(3.2, max(1.6, 0.17 * unit_h * k))
    k = (size - 2 * (border + wg)) / longest
    return k, border, 2.0 * border


def _hugs(spec: ShapeSpec) -> bool:
    """A picture / logo (no text) in a custom shape, new designs: the outline follows the figure exactly."""
    return spec.shape == "outline" and spec.content == "svg" and not spec.with_text and spec.scale_ref == "max"


def switch_spot(spec: ShapeSpec, size: float) -> tuple[float, float]:
    """Where the switch sits in a figure-hugging custom shape, relative to the middle of the drawing's
    box (mm): the point nearest the middle where the switch's footprint fits inside the figure (its
    thick part - a dog's body, not its chest), so the outline can follow the figure exactly. (0, 0)
    when it fits in the middle, or when it fits nowhere (then the outline takes the footprint in)."""
    return _cached(("switch_spot",) + _shape_key(spec), lambda: _switch_spot(spec, size))


def _switch_spot(spec: ShapeSpec, size: float) -> tuple[float, float]:
    found = _spot_search(spec, size)
    return (found[0], found[1]) if found else (0.0, 0.0)


def hug_min_size(spec: ShapeSpec) -> float:
    """The smallest size (whole mm) at which the switch fits INSIDE a figure-hugging custom shape - smaller,
    the outline would need a square added under the figure. 0 when it fits nowhere up to MAX_SIZE (then
    the square is added) or when the shape does not hug. Cached per drawing."""
    if not _hugs(spec):
        return 0.0
    key = ("hug_min",) + _content_key(spec) + (round(spec.rotation, 2),)

    def make():
        if _spot_search(spec, MAX_SIZE) is None:
            return 0.0
        if _spot_search(spec, MIN_SIZE) is not None:
            return float(MIN_SIZE)
        lo, hi = float(MIN_SIZE), float(MAX_SIZE)            # lo: does not fit, hi: fits
        while hi - lo > 1.0:
            mid = math.floor((lo + hi) / 2)
            if mid <= lo:
                break
            lo, hi = (lo, float(mid)) if _spot_search(spec, mid) is not None else (float(mid), hi)
        return hi
    return _cached(key, make)


def _spot_search(spec: ShapeSpec, size: float):
    """(x, y) where the switch's footprint fits inside the figure (nearest the middle), or None."""
    import manifold3d as m

    if not _hugs(spec):
        return None
    xs = _scaled_content(spec, size)
    if xs is None:
        return None
    xs = _outer(xs)
    _, border, _ = outline_params(spec, content_xs(spec)[0], size)
    grown = xs.offset(border, m.JoinType.Round, circular_segments=32)        # the button, about
    wg = SHAPE_CLICKER.wall + SHAPE_CLICKER.gap
    foot = BODY_FOOTPRINT - 2 * wg
    r = min(border, foot / 2)
    need = m.CrossSection.square((foot - 2 * r, foot - 2 * r), center=True).offset(r, m.JoinType.Round,
                                                                                    circular_segments=24)

    def fits(x, y):
        return (need.translate((x, y)) - grown).area() < 0.05

    if fits(0.0, 0.0):
        return 0.0, 0.0
    region = grown.offset(-foot / 2, m.JoinType.Round, circular_segments=32)  # where its inner circle fits
    if region.is_empty():
        return None
    x0, y0, x1, y1 = region.bounds()
    import numpy as np

    best = None
    for x in np.arange(x0, x1 + 0.5, 0.5):
        for y in np.arange(y0, y1 + 0.5, 0.5):
            d = x * x + y * y
            if best is not None and d >= best[0]:
                continue
            if (m.CrossSection.square((0.2, 0.2), center=True).translate((x, y)) ^ region).area() <= 0:
                continue
            if fits(x, y):
                best = (d, float(x), float(y))
    return (best[1], best[2]) if best else None


def _scaled_content(spec: ShapeSpec, size: float):
    """The content at the custom shape's scale, rotated, its box centred on the origin (cross-section)."""
    base, _ = content_xs(spec)
    if base is None or base.is_empty():
        return None
    k = outline_params(spec, base, size)[0]
    xs = base.scale((k, k))
    x0, y0, x1, y1 = xs.bounds()
    return xs.rotate(max(-180.0, min(180.0, spec.rotation))).translate((-(x0 + x1) / 2, -(y0 + y1) / 2))


def outline_shape(spec: ShapeSpec, size: float) -> tuple[Sketch, list[str]]:
    """Base outline that follows the content's contour (and always covers the switch body), `size` mm."""
    base, warnings = content_xs(spec)
    if base is None or base.is_empty():
        return Sketch() + Circle(size / 2), warnings + ["אין תוכן לצורת המתאר — הוצג עיגול. / no content: circle used."]
    _, border, closing = outline_params(spec, base, size)
    xs = _outer(_scaled_content(spec, size))
    # 2-D growth with Clipper (manifold3d): always terminates, unlike OCC offsets on complex glyphs
    wg = SHAPE_CLICKER.wall + SHAPE_CLICKER.gap
    foot = BODY_FOOTPRINT - 2 * wg
    if _hugs(spec):
        sx, sy = switch_spot(spec, size)
        xs = xs.translate((-sx, -sy))            # the switch (origin) where it fits inside the figure
        button = _grow_outline(xs, border, foot, closing=closing, smooth=False)
    else:
        button = _grow_outline(xs, border, foot, closing=closing)
    plate = inset(button, -wg) if button is not None else None       # the base: the button + wall + gap
    if plate is None:
        return Sketch() + Circle(size / 2), warnings + ["לא ניתן לבנות מתאר — הוצג עיגול. / outline failed: circle used."]
    return plate, warnings


def _wire_points(w, step: float):
    """Points along a closed wire, edge by edge (linear in the number of edges: polylines from Clipper
    can have thousands). Straight edges contribute their start point, curves are sampled every `step`."""
    import numpy as np

    from build123d import GeomType

    pts: list = []
    end = None
    if not w.edges():                       # an empty contour (left by a repaired face): nothing to sample
        return np.zeros((0, 2))
    edges = w.order_edges()
    for e in edges:
        if e.geom_type == GeomType.LINE:
            seg = [e.position_at(0), e.position_at(1)]
        else:
            n = max(2, int(e.length / step))
            seg = e.positions([i / n for i in range(n + 1)])
        seg = [(p.X, p.Y) for p in seg]
        if end is None and len(edges) > 1:     # first edge: run it towards the second edge
            nxt = [(q.X, q.Y) for q in (edges[1].position_at(0), edges[1].position_at(1))]
            d0 = min((seg[0][0] - x) ** 2 + (seg[0][1] - y) ** 2 for x, y in nxt)
            d1 = min((seg[-1][0] - x) ** 2 + (seg[-1][1] - y) ** 2 for x, y in nxt)
            if d0 < d1:
                seg.reverse()
        elif end is not None:                   # edges may run either way: continue from the last end
            d0 = (seg[0][0] - end[0]) ** 2 + (seg[0][1] - end[1]) ** 2
            d1 = (seg[-1][0] - end[0]) ** 2 + (seg[-1][1] - end[1]) ** 2
            if d1 < d0:
                seg.reverse()
        pts.extend(seg[:-1])
        end = seg[-1]
    return np.array(pts)


def _to_xs(sk: Sketch):
    """Outer contours of a sketch as a Clipper cross-section (manifold3d)."""
    import manifold3d as m
    import numpy as np

    known = _XS_OF.get(id(sk))                  # made by _from_xs: its own polygons, exactly
    if known is not None and known[0] is sk:
        return _outer(known[1])
    loops = []
    for f in sk.faces():                        # every contour counter-clockwise, so NonZero = union
        lp = _wire_points(f.outer_wire(), 0.2)
        if len(lp) < 3:
            continue
        x, y = lp[:, 0], lp[:, 1]
        loops.append(lp if (x * np.roll(y, -1) - np.roll(x, -1) * y).sum() > 0 else lp[::-1])
    return m.CrossSection([lp.tolist() for lp in loops], m.FillRule.NonZero) if loops else None


def inset(sk: Sketch, d: float) -> Sketch | None:
    """The outline moved inwards by d mm (robust 2-D offset)."""
    import manifold3d as m

    xs = _to_xs(sk)
    return _from_xs(xs.offset(-d, m.JoinType.Round, circular_segments=40).simplify(0.05)) if xs else None


def _grow_outline(sk: Sketch, border: float, foot: float, closing: float, smooth: bool = True) -> Sketch | None:
    """Outer contours of `sk`, grown by `border`, plus the switch body's footprint; then a morphological
    closing that bridges gaps between letters / lines and rounds inner corners. Holes are filled."""
    import manifold3d as m

    xs = sk if hasattr(sk, "bounds") else _to_xs(sk)
    if xs is None or xs.is_empty():
        return None
    base = xs
    sq = (foot - 2 * border) / 2                # grown by `border` below, it covers the body footprint
    xs = xs + m.CrossSection.square((2 * sq, 2 * sq), center=True)
    xs = xs.offset(border + closing, m.JoinType.Round, circular_segments=40)
    xs = xs.offset(-closing, m.JoinType.Round, circular_segments=40)
    xs = _one_piece(xs, closing)
    if not smooth:                             # a picture's outline: exactly the figure, border away
        return _from_xs(xs.simplify(0.03))
    # smooth, even contour: an opening rounds off the bumps that letter tops and candle tips push out
    # (never thinner than the border - the content stays covered: only what lies outside border + the
    # rounding radius around the content is removed, and the content's own offset is added back)
    smooth = OUTLINE_SMOOTH * border
    soft = xs.offset(-smooth, m.JoinType.Round, circular_segments=40).offset(smooth, m.JoinType.Round,
                                                                             circular_segments=40)
    bridge = 2.5 * border                      # the margin is bridged across the gaps between letters too
    keep = base.offset(max(border * 0.75, EDGE_MARGIN + 0.1) + bridge, m.JoinType.Round,
                             circular_segments=40).offset(-bridge, m.JoinType.Round, circular_segments=40)
    xs = (soft + keep).offset(border * 0.3, m.JoinType.Round, circular_segments=40).offset(
        -border * 0.3, m.JoinType.Round, circular_segments=40).simplify(0.05)
    return _from_xs(xs)


def _one_piece(xs, closing: float):
    """A clicker is one piece: parts of the drawing that stand apart are joined to the rest - first by
    bridging wider gaps (a growing closing), at last by the hull around them."""
    import manifold3d as m

    for k in (2.0, 3.0, 5.0, 8.0):
        if len(xs.decompose()) <= 1:
            return xs
        r = max(closing, 0.5) * k
        xs = xs.offset(r, m.JoinType.Round, circular_segments=40).offset(-r, m.JoinType.Round,
                                                                         circular_segments=40)
    if len(xs.decompose()) <= 1:
        return xs
    return xs + xs.hull()


def _from_xs(xs) -> Sketch | None:
    """A Clipper cross-section as a sketch. Each connected piece becomes one face built directly with its
    holes (no boolean per hole: logos traced from pictures have hundreds of them)."""
    from build123d import Wire

    faces = []
    for piece in xs.decompose():
        outer, inner = None, []
        for poly in piece.to_polygons():
            pts = [(float(x), float(y), 0.0) for x, y in poly]
            if len(pts) < 3:
                continue
            area = 0.5 * sum(x0 * y1 - x1 * y0 for (x0, y0, _), (x1, y1, _) in zip(pts, pts[1:] + pts[:1]))
            w = Wire.make_polygon(pts, close=True)
            if area > 0 and (outer is None or area > outer[0]):
                if outer is not None:
                    inner.append(outer[1])
                outer = (area, w)
            elif area > 0:
                inner.append(w)
            else:
                inner.append(w)
        if outer is None:
            continue
        try:
            f = Face(outer[1], inner)
            if not f.is_valid:            # e.g. a hole touching the outline at one point (Clipper allows it)
                f = f.fix()
        except Exception:  # noqa: BLE001 - fall back to booleans for an odd piece
            f = None
        if f is None or not f.is_valid:
            sk = _poly(*[(v.X, v.Y) for v in outer[1].vertices()])
            for w in inner:
                sk -= _poly(*[(v.X, v.Y) for v in w.vertices()])
            faces += sk.faces()
        else:
            faces.append(f if f.normal_at().Z > 0 else -f)
    if not faces:
        return None
    sk = Sketch(faces)
    while len(_XS_OF) >= 400:                   # the polygons it was made of (no sampling back)
        _XS_OF.pop(next(iter(_XS_OF)))
    _XS_OF[id(sk)] = (sk, xs)
    return sk


_XS_OF: dict = {}


def effective_size(spec: ShapeSpec) -> float:
    """The size that is built: within 20-70 mm and never smaller than the switch body needs. A custom
    (outline) shape is at least as big as makes the content's shorter side OUTLINE_MIN_CONTENT."""
    size = max(MIN_SIZE, min(MAX_SIZE, spec.size))
    if spec.shape != "outline" and spec.shape in SHAPES:
        size = max(size, float(full_base_size(spec.shape)))
    elif spec.shape == "outline" and _hugs(spec):
        # the button follows the figure exactly: big enough that the switch fits inside the figure
        size = max(size, hug_min_size(spec))
    elif spec.shape == "outline":
        bb = _cached(("content-bb",) + _content_key(spec), lambda: _content_bb(spec))
        if bb is not None:
            w, h = bb
            size = max(size, math.ceil(OUTLINE_MIN_CONTENT * max(w, h) / max(min(w, h), 1e-6) + 2 * OUTLINE_GROW))
    return float(min(size, MAX_SIZE))


def _content_bb(spec: ShapeSpec):
    xs, _ = content_xs(spec)
    if xs is None or xs.is_empty():
        return None
    x0, y0, x1, y1 = xs.bounds()
    return x1 - x0, y1 - y0


def _content_key(spec: ShapeSpec) -> tuple:
    svg = b""
    if spec.svg_path:
        with open(spec.svg_path, "rb") as f:
            svg = f.read()
    for f in spec.svg_layers:
        with open(f, "rb") as fh:
            svg += fh.read()
    return (spec.content, spec.with_text, spec.icon, hash(svg), spec.text, spec.font_path,
            round(spec.text_scale_pct, 1) if spec.with_text else 0, spec.text_layout if spec.with_text else "")


def plate_outline(spec: ShapeSpec) -> tuple[Sketch, list[str]]:
    """The base outline (the button is this, inset by the cup wall), centred on the switch."""
    size = effective_size(spec)
    if spec.shape == "outline":
        return outline_shape(spec, size)
    warn = [] if size <= spec.size + 1e-6 else [
        f"הגודל הוגדל ל־{size:g} מ״מ כדי שהמתג ייכנס בצורה. / size raised to {size:g} mm for the switch."]
    return shape_outline(spec.shape, size), warn


def shape_cap(spec: ShapeSpec, style=None, outline: Sketch | None = None, keycap=None):
    """(button solid, inlay solid or None, warnings) in the keycap-local frame (z=0 = the button's rim,
    level with the end of the stem; the top at style.height). `outline` is the BASE outline; the button
    is that shape minus the base wall and gap. `keycap` is the regular blank keycap (local frame) used
    as the core: stem, cross socket and room for the switch."""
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
    top_t = max(style.top_thickness, SHAPE_CLICKER.top)
    if inner is None:
        raise ValueError("הצורה קטנה מדי. / shape too small.")
    if keycap is None:
        from .keycap import keycap_body

        keycap = keycap_body(style)
    h = style.height
    button = extrude(btn, h) - Pos(0, 0, -1) * extrude(inner, h - top_t + 1)
    # the keycap core with straight outer walls: no thin wedge of air between its tapered wall and the
    # shell (the inside of the core - switch clearance, stem socket - comes back with the keycap itself)
    bw = style.bottom_width
    core = extrude(Sketch() + RectangleRounded(bw, bw, style.corner_radius), h)
    void_w = bw - 2 * style.wall
    void = Pos(0, 0, -0.01) * extrude(Sketch() + Rectangle(void_w, void_w), h - style.top_thickness + 0.01,
                                       taper=style.taper_deg)
    button = ((button + core) - void) + keycap
    solids = button.solids()
    if len(solids) != 1:
        raise ValueError(f"button produced {len(solids)} solids")
    button, inlay, warnings = add_content(spec, style, outline, solids[0])
    return button, inlay, pre_warn + warnings


def add_content(spec: ShapeSpec, style, outline: Sketch, button):
    """Flush inlay: the content is cut INLAY_DEPTH into the button top and printed in its own colour.
    Returns (button, inlay or None, warnings); the coloured parts are in content_inlays()."""
    button, inlays, warnings = content_inlays(spec, style, outline, button)
    if not inlays:
        return button, None, warnings
    combined = inlays[0][1]
    for _, x in inlays[1:]:
        combined = combined + x
    return button, combined, warnings


def part_colours(spec: ShapeSpec, kinds: list) -> list:
    """The filament of each content part: the picture in content_color, line i in line_colors[i]
    (empty / missing = content_color)."""
    out, li = [], 0
    for kind in kinds:
        if kind == "line":
            c = spec.line_colors[li] if li < len(spec.line_colors) and spec.line_colors[li] else spec.content_color
            out.append(c)
            li += 1
        else:
            out.append(spec.content_color)
    return out


def _strip_colours(r):
    button, inlays, warnings = r
    return button, inlays, warnings, PLACED_FIT[0]


def _inlay_colours(spec: ShapeSpec, n: int) -> list:
    """The filament of each colour part (index = the part's index in content_layers_xs)."""
    if spec.content == "svg" and len(spec.svg_layers) > 1:
        return list(spec.layer_colors) + [spec.content_color] * n
    if n > 1:
        return part_colours(spec, [kind for kind, _ in content_parts(spec)[0]]) + [spec.content_color] * n
    return [spec.content_color] * max(n, 1)


def _manifold(mesh):
    import manifold3d as m
    import numpy as np

    return m.Manifold(m.Mesh(vert_properties=np.ascontiguousarray(mesh.vertices, dtype=np.float32),
                             tri_verts=np.ascontiguousarray(mesh.faces, dtype=np.uint32)))


def _mesh(man):
    import numpy as np

    from ..export.mesh import Mesh

    mm = man.to_mesh()
    return Mesh(np.asarray(mm.vert_properties, dtype=np.float64)[:, :3].copy(),
                np.asarray(mm.tri_verts, dtype=np.int64).copy())


def content_inlay_meshes(spec: ShapeSpec, style, outline: Sketch, button, button_mesh):
    """The quick-preview twin of content_inlays: the same placed 2-D content (one _place_xs), extruded
    and cut as meshes (manifold3d) instead of CAD solids - milliseconds instead of seconds for a picture
    with hundreds of holes. (button mesh with the pocket, [(part index, inlay mesh)], warnings, fit)."""
    import manifold3d as m

    btn = inset(outline, SHAPE_CLICKER.wall + SHAPE_CLICKER.gap)
    xs, parts, warnings = _place_xs(spec, btn, split=True)
    fit = PLACED_FIT[0]
    if xs is None:
        return button_mesh, [], warnings, fit
    z = style.height - INLAY_DEPTH
    bman = _manifold(button_mesh)
    if bman.status() != m.Error.NoError:
        raise ValueError("preview mesh")
    cut = bman - m.Manifold.extrude(xs, INLAY_DEPTH + 0.5).translate((0, 0, z))
    layers = parts if parts is not None else [xs]
    inlays = []
    for i, x in enumerate(layers):
        x = x.simplify(0.005) if not x.is_empty() else x
        if x.is_empty() or x.area() <= 0:
            continue
        inlays.append((i, _mesh(m.Manifold.extrude(x, INLAY_DEPTH).translate((0, 0, z)))))
    return _mesh(cut), inlays, warnings, fit


def content_inlays(spec: ShapeSpec, style, outline: Sketch, button):
    """(button with the pocket, [(colour, inlay solid)], warnings). A multi-colour SVG gives one inlay
    per colour layer (the same placement for all); everything else one inlay in content_color."""
    btn = inset(outline, SHAPE_CLICKER.wall + SHAPE_CLICKER.gap)
    content, placed, warnings = place_all(spec, btn)
    fit = PLACED_FIT[0]
    if content is None:
        return button, [], warnings
    h = style.height
    parts = [(0, content)]
    if placed is not None:                   # colour layers / picture and text lines: each its own inlay
        parts = [(i, lay) for i, lay in enumerate(placed) if lay.faces()]
    inlays = [(c, Pos(0, 0, h - INLAY_DEPTH) * extrude(x, INLAY_DEPTH)) for c, x in parts]
    cut = button - Pos(0, 0, h - INLAY_DEPTH) * extrude(content, INLAY_DEPTH + 0.5)
    solids = cut.solids()
    if len(solids) != 1:
        raise ValueError(f"button produced {len(solids)} solids")
    PLACED_FIT[0] = fit
    return solids[0], inlays, warnings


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
    p.mechanical = SHAPE_CLICKER.mechanics()       # base 17.7 mm, switch plate at the 9.44 mm inner floor
    p.keycap_height = SHAPE_CLICKER.cap_height      # the whole button; the stem reaches its rim
    return p


BOTTOM_DEPTH = 0.6       # flush inlay depth of the text under the base (printed first, on the plate)


def bottom_text_solid(spec: ShapeSpec, outline: Sketch, z0: float, cx: float, cy: float):
    """The underside text, mirrored (it reads right when the clicker is turned over), fitted inside the
    base with a margin; None without text."""
    import dataclasses

    from build123d import Plane

    if not spec.bottom_text.strip():
        return None
    t = _text_sketch(dataclasses.replace(spec, text=spec.bottom_text, font_path=spec.bottom_font_path or spec.font_path))
    if t is None:
        return None
    t = Sketch(t.mirror(Plane.YZ).faces())
    region = inset(outline, 4.0)
    if region is None:
        return None
    rb, tb = region.bounding_box(), t.bounding_box()
    k = min(rb.size.X * 0.8 / tb.size.X, rb.size.Y * 0.45 / tb.size.Y, 1.25)   # letters at most ~9 mm
    t = Sketch((Pos(-tb.center().X * k + rb.center().X, -tb.center().Y * k + rb.center().Y) * t.scale(k)).faces())
    t = Sketch((t & region).faces())
    if not t.faces():
        return None
    return Pos(cx, cy, z0) * extrude(t, BOTTOM_DEPTH)


KC_SIDE_ANGLE = {"top": 0.0, "right": 90.0, "bottom": 180.0, "left": -90.0}   # rotates that side to +Y
KC_MAX_OFFSET = 20.0     # mm: the customer's slider range (the tab is kept on the shape's edge anyway)


def keychain_x(spec: ShapeSpec, x0: float, x1: float, width: float) -> float:
    """Where the tab sits along its side (in the frame where that side is +Y): the middle of the shape's
    side, moved by keychain_offset, never past the shape's ends."""
    off = max(-KC_MAX_OFFSET, min(KC_MAX_OFFSET, spec.keychain_offset))
    if spec.keychain_side in ("bottom", "right"):       # turned to +Y these sides run the other way
        off = -off
    mid = (x0 + x1) / 2
    lim = max(0.0, min((x1 - x0) / 2 - width / 2 - 2.0, (x1 - x0) * 0.3))
    return mid + max(-lim, min(lim, off))


def shaped_base(spec: ShapeSpec, outline: Sketch, body, body_spec, cx: float, cy: float, top: float):
    """Cup in the shape of `outline` with a thin floor. The switch sits on the regular one-key body
    (pocket, plate hole, clip notches - kept exactly, up to its switch plate) standing in the middle;
    with a wall of SHAPE_CLICKER.wall up to `top` (the rim). A keychain tab sticks out of the chosen
    side at the bottom."""
    from ..model.project import KeychainSpec

    bb = body.bounding_box()
    z0 = bb.min.Z
    floor = z0 + body_spec.plate_top_z               # the flat inner floor = the switch plate top
    cup_in = inset(outline, SHAPE_CLICKER.wall)
    if cup_in is None:
        raise ValueError("הצורה קטנה מדי. / shape too small.")
    big = max(bb.size.X, bb.size.Y) + 400
    lower_body = body & (Pos(bb.center().X, bb.center().Y, z0 - 1) * Box(
        big, big, floor - z0 + 1, align=(Align.CENTER, Align.CENTER, Align.MIN)))
    inner = Pos(bb.center().X, bb.center().Y, z0 - 0.5) * Box(
        bb.size.X - 2 * body_spec.outer_wall, bb.size.Y - 2 * body_spec.outer_wall, floor - z0 + 0.5,
        align=(Align.CENTER, Align.CENTER, Align.MIN))
    # one flat inner floor everywhere (SHAPE_CLICKER.inner_floor); the switch pocket of the regular body
    # (plate hole, clip notches, room for the pins) is sunk into it
    cup = Pos(cx, cy, floor) * extrude(cup_in, top - floor + 1.0)
    base = (Pos(cx, cy, z0) * extrude(outline, top - z0) - cup - inner) + lower_body
    if spec.keychain:
        k = KeychainSpec()
        a = KC_SIDE_ANGLE.get(spec.keychain_side, 0.0)
        rb = (Rot(0, 0, a) * outline).bounding_box()                  # that side turned to +Y
        reach = rb.max.Y                                                # shape edge on that side
        xc = keychain_x(spec, rb.min.X, rb.max.X, k.width)
        length = reach + k.length
        tab = Sketch() + Pos(xc, length / 2) * RectangleRounded(k.width, length, k.corner_radius)
        tab -= Pos(xc, reach + k.length - k.hole_diameter / 2 - 2.0) * Circle(k.hole_diameter / 2)
        tab = Rot(0, 0, -a) * tab
        tab_solid = Pos(cx, cy, z0) * extrude(Sketch(tab.faces()), min(k.thickness, floor - z0))
        # only outside the shape (overlapping its solid edge a little): never into the switch pocket
        keep_out = inset(outline, 1.0) or outline
        base = base + (tab_solid - Pos(cx, cy, z0 - 1) * extrude(keep_out, top - z0 + 2))
    text = bottom_text_solid(spec, outline, z0, cx, cy)
    if text is not None:
        base = base - Pos(0, 0, -0.01) * text        # flush pocket from below
    solids = base.solids() if hasattr(base, "solids") else []
    if len(solids) != 1:
        raise ValueError("לא ניתן לבנות את הבסיס בצורה הזו. / shaped base is not one solid.")
    return solids[0], text


_CACHE: dict = {}


def _cached(key, make):
    hit = _CACHE.get(key)
    if hit is None:
        while len(_CACHE) >= 300:              # forget the oldest entries, one at a time
            _CACHE.pop(next(iter(_CACHE)))
        hit = _CACHE[key] = make()
    return hit


def _placed(obj, dx: float, dy: float, dz: float):
    """obj moved into the assembly, cached per object (identity checked, ids can be reused)."""
    hit = _CACHE.get(("placed", id(obj), dx, dy, dz))
    if hit is not None and hit[0] is obj:
        return hit[1]
    moved = Pos(dx, dy, dz) * obj
    _cached(("placed", id(obj), dx, dy, dz), lambda: None)
    _CACHE[("placed", id(obj), dx, dy, dz)] = (obj, moved)
    return moved


def _placed_mesh(mesh, dx: float, dy: float, dz: float):
    """A mesh moved into the assembly, cached per mesh (identity checked) - the viewer reuses it."""
    from ..export.mesh import Mesh

    k = ("placed_mesh", id(mesh), dx, dy, dz)
    hit = _CACHE.get(k)
    if hit is not None and hit[0] is mesh:
        return hit[1]
    moved = Mesh(mesh.vertices + (dx, dy, dz), mesh.faces)
    _cached(k, lambda: None)
    _CACHE[k] = (mesh, moved)
    return moved


def _shape_key(spec: ShapeSpec) -> tuple:
    """Everything the outline depends on."""
    if spec.shape != "outline":
        return (spec.shape, effective_size(spec))
    return ("outline", effective_size(spec), spec.scale_ref) + _content_key(spec) + (round(spec.rotation, 2),)



def build_shape_clicker(spec: ShapeSpec, fonts=None, switches: bool = False, fast: bool = False):
    """BuildResult with base + button + inlay. Same consumers as every clicker (preview, validation,
    Bambu export). The regular body, the outline, the base and the plain button are cached, so a
    change of content or colour only recomputes the inlay."""
    import dataclasses

    from .builder import Part, build_project

    p = shape_project(spec)
    tmpl = _cached(("project", switches, p.keycap_height), lambda: build_project(p, fonts, include_switches=switches))
    if not tmpl.ok:
        return tmpl
    res = dataclasses.replace(tmpl, project=p, parts=[dataclasses.replace(pt) for pt in tmpl.parts],
                              warnings=list(tmpl.warnings), errors=list(tmpl.errors))
    for pt in res.parts:
        pt.color = {"body": spec.body_color, "cap": spec.plate_color, "legend": spec.content_color}.get(pt.role, pt.color)
    cap_part = next(pt for pt in res.parts if pt.role == "cap")
    # placement: the same translation as the regular cap it replaces
    bb_cap = cap_part.local.bounding_box()
    bb_w = cap_part.solid.bounding_box()
    dx, dy, dz = (bb_w.min.X - bb_cap.min.X, bb_w.min.Y - bb_cap.min.Y, bb_w.min.Z - bb_cap.min.Z)
    try:
        key = _shape_key(spec)
        outline, pre_warn = _cached(("outline",) + key, lambda: plate_outline(spec))
        body_part = next(pt for pt in res.parts if pt.role == "body")
        bb_body = body_part.solid.bounding_box()
        rim = bb_body.max.Z                                  # SHAPE_CLICKER.base_height
        mech = res.mech
        # the button's walls end at its rim, level with the stem's end (cap_height in all); pressed, it
        # goes into the base, far above the flat inner floor - nothing to cut out over the switch
        plain = dataclasses.replace(spec, content="none", with_text=False)
        button, _, _ = _cached(("button",) + key, lambda: shape_cap(plain, res.style, outline, cap_part.local))
        # the inlay depends on the geometry only (not on colours): a colour change reuses it
        ikey = ("inlay",) + key + _content_key(spec) + (round(spec.scale_pct, 2), round(spec.offset_x, 2),
                                                        round(spec.offset_y, 2), round(spec.rotation, 2))
        plate_mesh = None
        if fast and spec.content != "none":
            from ..export.mesh import tessellate

            bmesh = _cached(("button_mesh",) + key, lambda: tessellate(button))
            try:
                plate_mesh, solids, warns, fit = _cached(("fast",) + ikey, lambda: content_inlay_meshes(
                    spec, res.style, outline, button, bmesh))
                plate = button
            except ValueError:                   # no quick route for this one: build the solids
                fast = False
        if not fast or spec.content == "none":
            fast = False
            plate, solids, warns, fit = _cached(ikey, lambda: _strip_colours(content_inlays(spec, res.style, outline, button)))
        res.fitted_scale_pct = fit if spec.shape != "outline" else None
        cols = _inlay_colours(spec, max((i for i, _ in solids), default=0) + 1)
        inlays = [(cols[i] if i < len(cols) else spec.content_color, x) for i, x in solids]
        base, base_text = _cached(("base", spec.keychain, spec.keychain_side, round(spec.keychain_offset, 2), spec.bottom_text,
                                   spec.bottom_font_path) + key,
                                  lambda: shaped_base(spec, outline, body_part.solid, mech.body, dx, dy, rim))
    except ValueError as e:
        res.errors.append(str(e))
        return res
    res.warnings += pre_warn + warns
    body_part.solid, body_part.mesh = base, None
    if base_text is not None:                    # its own part / colour, belongs to the base (group "body")
        res.parts.append(Part("base_text", "base_text", base_text, spec.bottom_color, group="body"))
    tag = cap_part.group
    res.parts = [pt for pt in res.parts if pt.role not in ("cap", "legend")]
    if fast:                                     # quick preview: the meshes are the parts
        res.parts.append(Part(f"{tag}_cap", "cap", _placed(button, dx, dy, dz), spec.plate_color,
                              cap_part.key_id, group=tag, local=button, envelope=_placed(button, dx, dy, dz),
                              mesh=_placed_mesh(plate_mesh, dx, dy, dz),
                              fast=True))
        for i, (colour, inlay) in enumerate(inlays):
            res.parts.append(Part(f"{tag}_legend" + (f"_{i + 1}" if i else ""), "legend", None, colour,
                                  cap_part.key_id, group=tag,
                                  mesh=_placed_mesh(inlay, dx, dy, dz), fast=True))
        res.fast = True
        return res
    res.parts.append(Part(f"{tag}_cap", "cap", _placed(plate, dx, dy, dz),
                          spec.plate_color, cap_part.key_id, group=tag, local=plate,
                          envelope=_placed(button, dx, dy, dz)))
    for i, (colour, inlay) in enumerate(inlays):
        res.parts.append(Part(f"{tag}_legend" + (f"_{i + 1}" if i else ""), "legend",
                              _placed(inlay, dx, dy, dz),
                              colour, cap_part.key_id, group=tag, local=inlay))
    return res
