"""The customer's design on the roller sleeve (stage 4): text, ornaments and border rails as relief on the
sleeve's outside, mirrored so the impression reads right.

The design is drawn flat as the IMPRESSION (what the paper gets): a strip as long as one turn of the
wheel's face (pi x D) and as wide as the print zone. Copies are spaced evenly, including across the seam
where the strip closes, so the printed line is endless. The surface relief is the impression mirrored
along the rolling direction, extruded radially by the relief height and wrapped onto the cylinder
(x -> angle at the face radius, so lengths on the face are exact). Rails are whole rings.

Strip coordinates: x along the rolling direction 0..L, y across the wheel (centred), mm.
Sleeve frame: axis along z, centred (the same frame as kit.sleeve_blank / kit.hub).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from ...config.mechanical import ROLLER
from ..xsection import sketch_to_xs, xs_svg_path

BORDERS = ("none", "line", "double", "dotted")
ORNAMENTS = ("none", "star", "heart", "dot", "diamond", "plus", "arrow", "music", "check", "hash", "at")
STYLES = ("emboss", "engrave")
LAYOUTS = ("repeat", "single")

EDGE = 0.35            # print zone margin from the sleeve's edges (tip alignment)
RAIL = 0.6             # rail width
RAIL_GAP = 0.4         # rail <-> text, and between double rails
DOT = 0.8              # dotted border: dot diameter
DOT_GAP = 0.3          # dots <-> text
DOT_PITCH = 2.5
MIN_LETTER = 5.0       # mm: smallest letter height (block height of one line)
MIN_GAP = 2.5          # mm: smallest gap between copies (without an ornament)
ORN_PAD = 2.0          # mm: between an ornament and the text
MIN_DETAIL = 0.8       # mm: thinner lines are thickened
SHOULDER = (0.35, 0.18, 0.0)   # outward growth of the relief at the base / middle / top thirds (support)


@dataclass
class SleeveDesign:
    text: str = ""
    font_path: str = ""
    font_id: str = ""
    layout: str = "repeat"          # repeat around the wheel | single (one copy)
    copies: int = 0                 # 0 = as many as fit
    orientation: str = "horizontal" # horizontal (along the rolling) | vertical (across the wheel)
    border: str = "none"
    ornament: str = "star"
    style: str = "emboss"           # emboss = letters print; engrave = background prints, letters stay empty
    size_pct: float = 100.0         # text size relative to the largest that fits the width


@dataclass
class SleeveResult:
    solid: object = None            # manifold, sleeve frame
    impression: object = None       # CrossSection of what prints on the paper (strip coordinates)
    design: object = None           # CrossSection of the drawn design (raised, or cut when engraved)
    strip: tuple = (0.0, 0.0)       # (length, zone width)
    copies: int = 0
    letter_h: float = 0.0
    warnings: list = field(default_factory=list)
    errors: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def impression_svg(self, turns: float = 1.0) -> str:
        """SVG (mm units) of the impression: `turns` turns of the wheel side by side."""
        L, W = self.strip
        if self.impression is None:
            return ""
        d = xs_svg_path(self.impression)
        n = max(1, math.ceil(turns))
        uses = "".join(f'<use href="#t" x="{k * L:.2f}"/>' for k in range(n))
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 {-W / 2:.2f} {L * turns:.2f} {W:.2f}">'
                f'<defs><path id="t" fill-rule="evenodd" d="{d}"/></defs>{uses}</svg>')


# ---------------------------------------------------------------------------------------- 2-D pieces
def _m():
    import manifold3d as m

    return m


def _text_xs(design: SleeveDesign):
    """The text block as a CrossSection (holes kept), readable, centred at the origin, unscaled."""
    from ...text.shaping import text_lines_sketch

    sk = text_lines_sketch(design.text, design.font_path, max_lines=2)
    if sk is None:
        return None
    xs = sketch_to_xs(sk, keep_holes=True, step=0.1)
    (x0, y0), (x1, y1) = _bounds(xs)
    xs = xs.translate((-(x0 + x1) / 2, -(y0 + y1) / 2))
    if design.orientation == "vertical":
        xs = xs.rotate(90)
    return xs


def _bounds(xs):
    b = xs.bounds()
    return (b[0], b[1]), (b[2], b[3])


def _ornament_xs(kind: str, size: float, font_path: str = ""):
    """An ornament `size` mm tall, centred."""
    m = _m()
    if kind == "none":
        return None
    if kind == "dot":
        return m.CrossSection.circle(size * 0.32, 48)
    if kind == "diamond":
        h = size / 2
        return m.CrossSection([[(0, -h), (h * 0.8, 0), (0, h), (-h * 0.8, 0)]], m.FillRule.Positive)
    if kind in ("hash", "at"):
        from ...text.shaping import text_lines_sketch

        sk = text_lines_sketch("#" if kind == "hash" else "@", font_path)
        xs = sketch_to_xs(sk, keep_holes=True, step=0.1)
    else:
        from ..symbols import symbol_sketch

        sid = {"arrow": "arrow_right"}.get(kind, kind)
        xs = sketch_to_xs(symbol_sketch(sid), keep_holes=True, step=0.1)
    (x0, y0), (x1, y1) = _bounds(xs)
    k = size / max(x1 - x0, y1 - y0)
    return xs.translate((-(x0 + x1) / 2, -(y0 + y1) / 2)).scale((k, k))


def min_detail(xs) -> float:
    """Typical line width (2 x area / perimeter) of the thinnest island of a CrossSection."""
    vals = []
    for part in xs.decompose():
        per = 0.0
        for poly in part.to_polygons():
            p = np.asarray(poly)
            per += float(np.linalg.norm(np.roll(p, -1, axis=0) - p, axis=1).sum())
        if per > 0:
            vals.append(2 * part.area() / per)
    return min(vals) if vals else 0.0


def thicken(xs, min_line: float = MIN_DETAIL):
    """(xs, thickened?) - grows the drawing evenly when its thinnest lines are under min_line."""
    m = _m()
    d = min_detail(xs)
    if d >= min_line or d <= 0:
        return xs, False
    return xs.offset((min_line - d) / 2, m.JoinType.Round, circular_segments=24).simplify(0.01), True


# ---------------------------------------------------------------------------------------- layout
def zone_height(width: float, border: str) -> float:
    """Height available for the text, across the wheel."""
    z = width - 2 * EDGE
    if border == "line":
        z -= 2 * (RAIL + RAIL_GAP)
    elif border == "double":
        z -= 2 * (2 * RAIL + 2 * RAIL_GAP)
    elif border == "dotted":
        z -= 2 * (DOT + DOT_GAP)
    return z


def layout_positions(length: float, n: int, copy_w: float, orn_w: float) -> tuple[list[float], list[float]]:
    """Centres (x) of n copies and n ornaments, evenly spaced (pitch = length / n) including across the
    seam, shifted so no piece crosses x = 0 / x = length."""
    pitch = length / n
    copies = [(k + 0.5) * pitch for k in range(n)]
    orns = [k * pitch for k in range(n)]
    # a free spot between the ornament at 0 and the first copy becomes the seam
    free = (orn_w / 2 + (pitch / 2 - copy_w / 2)) / 2
    wrap = lambda x: (x - free) % length  # noqa: E731
    return [wrap(c) for c in copies], [wrap(o) for o in orns]


def design_strip(design: SleeveDesign, wheel_d: float, width: float) -> SleeveResult:
    """The impression (readable) as a CrossSection, with copies, ornaments and border dots - or the
    errors explaining why the text does not fit. Rails are added as rings later (they cross the seam)."""
    m = _m()
    res = SleeveResult()
    if design.layout not in LAYOUTS or design.border not in BORDERS or design.ornament not in ORNAMENTS \
            or design.style not in STYLES:
        res.errors.append("אפשרות עיצוב לא מוכרת. / unknown design option")
        return res
    length = math.pi * wheel_d
    zone = zone_height(width, design.border)
    res.strip = (length, width - 2 * EDGE)
    text = _text_xs(design) if design.text.strip() else None
    if text is None:
        res.errors.append("הקלידו טקסט. / type a text")
        return res
    (x0, y0), (x1, y1) = _bounds(text)
    tw, th = x1 - x0, y1 - y0
    if zone < MIN_LETTER:
        res.errors.append(f"עם המסגרת הזו נשארים רק {zone:.1f} מ״מ לגובה האותיות (צריך {MIN_LETTER:g}). "
                          "בחרו מסגרת דקה יותר או בלי מסגרת. / border leaves too little height")
        return res
    k = zone * max(0.5, min(1.0, design.size_pct / 100.0)) / th
    k_min = MIN_LETTER / th
    orn_h = min(zone, zone * 0.7)
    orn = _ornament_xs(design.ornament, orn_h, design.font_path) if design.layout == "repeat" else None
    orn_w = (_bounds(orn)[1][0] - _bounds(orn)[0][0]) if orn is not None else 0.0
    gap = (orn_w + 2 * ORN_PAD) if orn is not None else MIN_GAP

    def fits(scale: float, n: int) -> bool:
        return n * (tw * scale + gap) <= length + 1e-6

    want = design.copies if design.layout == "repeat" else 1
    if want:
        n = want
        while not fits(k, n) and k > k_min:
            k = max(k_min, k * 0.97)
        if not fits(k, n):
            need = n * (tw * k_min + gap) / math.pi
            res.errors.append(f"הטקסט ארוך מדי ל־{n} עותקים בגלגלת הזו. קצרו את הטקסט, בחרו פחות עותקים "
                              f"או קוטר של לפחות {need:.0f} מ״מ. / text too long")
            return res
    else:
        n = int(length // (tw * k + gap))
        if n < 1:
            while not fits(k, 1) and k > k_min:
                k = max(k_min, k * 0.97)
            if not fits(k, 1):
                need = (tw * k_min + gap) / math.pi
                res.errors.append(f"הטקסט ארוך מדי לגלגלת הזו גם בגובה האות הקטן ביותר ({MIN_LETTER:g} מ״מ). "
                                  f"קצרו את הטקסט או בחרו קוטר של לפחות {need:.0f} מ״מ. / text too long")
                return res
            n = 1
    if k < zone * max(0.5, min(1.0, design.size_pct / 100.0)) / th - 1e-6:
        res.warnings.append(f"הטקסט הוקטן לגובה {th * k:.1f} מ״מ כדי שייכנס. / text made smaller to fit")
    text = text.scale((k, k))
    tw *= k
    res.letter_h = th * k
    res.copies = n
    copies_x, orns_x = layout_positions(length, n, tw, orn_w)
    pieces = [text.translate((cx, 0)) for cx in copies_x]
    if orn is not None:
        pieces += [orn.translate((ox, 0)) for ox in orns_x]
    design_xs = m.CrossSection.batch_boolean(pieces, m.OpType.Add)
    design_xs, thick = thicken(design_xs)
    if thick:
        res.warnings.append("קווים דקים בעיצוב עובו כדי שיודפסו. / thin lines thickened")
    if design.border == "dotted":
        yd = (width - 2 * EDGE) / 2 - DOT / 2
        n_dots = max(1, int(length // DOT_PITCH))
        step = length / n_dots
        dots = [m.CrossSection.circle(DOT / 2, 24).translate(((i + 0.5) * step, s * yd))
                for i in range(n_dots) for s in (1, -1)]
        design_xs = design_xs + m.CrossSection.batch_boolean(dots, m.OpType.Add)
    clip = m.CrossSection.square((length, width - 2 * EDGE)).translate((0, -(width - 2 * EDGE) / 2))
    res.design = design_xs ^ clip                     # what is raised in emboss / cut in engrave
    printed = res.design
    for a0, b0 in rail_bands(design, width):          # rails print too
        printed = printed + m.CrossSection.square((length, b0 - a0)).translate((0, a0))
    if design.style == "engrave":                     # the background prints, the letters stay empty
        printed = clip - res.design
    res.impression = printed
    return res


def rail_bands(design: SleeveDesign, width: float) -> list[tuple[float, float]]:
    """(y0, y1) of every rail, both sides."""
    if design.border not in ("line", "double"):
        return []
    half = (width - 2 * EDGE) / 2
    bands = [(half - RAIL, half)]
    if design.border == "double":
        bands.append((half - 2 * RAIL - RAIL_GAP, half - RAIL - RAIL_GAP))
    return [b for a, c in bands for b in ((a, c), (-c, -a))]


# ---------------------------------------------------------------------------------------- 3-D
def _wrap(man, r_base: float, r_face: float):
    """Strip solid (x, y, z: z = height above r_base) -> cylinder: x -> angle at the face radius."""
    def f(v):
        v = np.asarray(v, dtype=float)
        a = v[:, 0] / r_face
        r = r_base + v[:, 2]
        return np.c_[r * np.cos(a), r * np.sin(a), v[:, 1]]

    return man.warp_batch(f)


def _rings(design: SleeveDesign, r_in: float, r_out: float, width: float):
    """Border rails as whole rings (they cross the seam)."""
    m = _m()
    bands = rail_bands(design, width)
    if not bands:
        return None
    rings = [(m.Manifold.cylinder(z1 - z0, r_out, r_out, 192)
              - m.Manifold.cylinder(z1 - z0 + 2, r_in, r_in, 192).translate((0, 0, -1))).translate((0, 0, z0))
             for z0, z1 in bands]
    return m.Manifold.batch_boolean(rings, m.OpType.Add)


def build_sleeve(design: SleeveDesign, layout, spec=ROLLER) -> SleeveResult:
    """The customer's sleeve (sleeve frame): the plain sleeve up to the core radius + the relief."""
    from .kit import hub_radii, sleeve_blank

    m = _m()
    r = hub_radii(layout)
    width = layout.wheel_w
    res = design_strip(design, layout.wheel_d, width)
    if not res.ok:
        return res
    r_face, r_core = r["face"], r["core"]
    h = r_face - r_core
    surface = res.design.mirror((1, 0))                      # what is on the wheel = mirror of the paper
    surface = surface.translate((res.strip[0], 0))           # back to 0..L after mirroring
    base_r = r_core - 0.2                                    # overlap into the sleeve wall
    layers = []
    z = 0.0
    for i, grow in enumerate(SHOULDER):                      # a little wider at the base (support, strength)
        z1 = 0.2 + h * (i + 1) / len(SHOULDER)
        xs = surface.offset(grow, m.JoinType.Round, circular_segments=16) if grow else surface
        layers.append(xs.extrude(z1 - z).translate((0, 0, z)))
        z = z1
    flat = m.Manifold.batch_boolean(layers, m.OpType.Add).refine_to_length(0.8)
    relief = _wrap(flat, base_r, r_face)
    # nothing may stick out past the sleeve's sides (the shoulder grows a little)
    relief = relief ^ m.Manifold.cylinder(width - 2 * EDGE + 0.01, r_face + 1, r_face + 1, 64).translate((0, 0, -(width - 2 * EDGE) / 2))
    rings = _rings(design, base_r, r_face, width)
    core = sleeve_blank(layout, outer_r=r_core)
    if design.style == "engrave":
        band = m.Manifold.cylinder(width - 2 * EDGE, r_face, r_face, 192) - m.Manifold.cylinder(width + 2, base_r, base_r, 192).translate((0, 0, -width))
        band = band.translate((0, 0, -(width - 2 * EDGE) / 2))
        deep = _wrap(surface.extrude(h + 1.0).refine_to_length(0.8), base_r + 0.2, r_face)   # letters cut through
        solid = core + (band - deep)
    else:
        solid = core + relief + (rings if rings is not None else m.Manifold())
    res.solid = solid
    if solid.status() != m.Error.NoError or len(solid.decompose()) != 1:
        res.errors.append("לא ניתן לבנות את השרוול. / sleeve geometry failed")
    return res


def build_roller(marker=None, wheel_d: float | None = None, design: SleeveDesign | None = None,
                 colors: dict | None = None, ghost: bool = True):
    """The whole roller with the customer's sleeve: a kit.KitResult whose sleeve carries the design
    (res.sleeve = the SleeveResult; its errors / warnings are the kit's too)."""
    from .kit import build_kit, compute_layout
    from .markers import MARKERS

    mk = MARKERS[marker] if isinstance(marker, str) else (marker or next(iter(MARKERS.values())))
    L = compute_layout(mk, wheel_d)
    sl = build_sleeve(design, L) if design is not None else None
    if sl is not None and not sl.ok:
        from .kit import KitResult

        res = KitResult(L)
        res.errors, res.warnings = list(sl.errors), list(sl.warnings)
        res.sleeve = sl
        return res
    res = build_kit(mk, wheel_d, sleeve=sl.solid if sl is not None else None, colors=colors, ghost=ghost)
    res.sleeve = sl
    if sl is not None:
        res.warnings += sl.warnings
    return res
