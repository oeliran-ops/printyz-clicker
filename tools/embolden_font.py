"""Make a slightly bolder copy of a font so that its thin strokes print (e.g. the crowns - tagin - of a
Torah scroll (STaM) font): every glyph outline is offset outwards by `units` font units (Clipper, round
joins), overlaps merged; the font keeps its look, only the strokes get thicker.

Run:  python tools/embolden_font.py <in.ttf> <out.ttf> <units>
"""
from __future__ import annotations

import sys

import manifold3d as m
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont


def _flatten(ops, steps: int = 8) -> list[list[tuple[float, float]]]:
    """Recorded pen operations -> closed polygons (quadratic / cubic curves sampled)."""
    loops, cur, start = [], [], None
    for op, args in ops:
        if op == "moveTo":
            cur = [args[0]]
            start = args[0]
        elif op == "lineTo":
            cur.append(args[0])
        elif op == "qCurveTo":
            pts = list(args)
            p0 = cur[-1]
            if pts[-1] is None:                 # TrueType closed contour without on-curve points
                pts = pts[:-1]
                on = [((pts[i][0] + pts[(i + 1) % len(pts)][0]) / 2, (pts[i][1] + pts[(i + 1) % len(pts)][1]) / 2)
                      for i in range(len(pts))]
                p0 = on[-1]
                cur = [p0]
                seq = []
                for i, c in enumerate(pts):
                    seq.append((c, on[i]))
            else:
                offs, end = pts[:-1], pts[-1]
                seq = []
                for i, c in enumerate(offs):
                    nxt = end if i == len(offs) - 1 else ((c[0] + offs[i + 1][0]) / 2, (c[1] + offs[i + 1][1]) / 2)
                    seq.append((c, nxt))
            for c, e in seq:
                a = cur[-1]
                for k in range(1, steps + 1):
                    t = k / steps
                    cur.append(((1 - t) ** 2 * a[0] + 2 * (1 - t) * t * c[0] + t * t * e[0],
                                (1 - t) ** 2 * a[1] + 2 * (1 - t) * t * c[1] + t * t * e[1]))
        elif op == "curveTo":
            c1, c2, e = args
            a = cur[-1]
            for k in range(1, steps + 1):
                t = k / steps
                cur.append(((1 - t) ** 3 * a[0] + 3 * (1 - t) ** 2 * t * c1[0] + 3 * (1 - t) * t * t * c2[0] + t ** 3 * e[0],
                            (1 - t) ** 3 * a[1] + 3 * (1 - t) ** 2 * t * c1[1] + 3 * (1 - t) * t * t * c2[1] + t ** 3 * e[1]))
        elif op in ("closePath", "endPath"):
            if len(cur) >= 3:
                loops.append(cur)
            cur, start = [], None
    _ = start
    return loops


def embolden(src: str, dst: str, units: float) -> None:
    font = TTFont(src)
    gs = font.getGlyphSet()
    glyf = font["glyf"]
    for name in font.getGlyphOrder():
        rec = DecomposingRecordingPen(gs)
        gs[name].draw(rec)
        loops = _flatten(rec.value)
        if not loops:
            continue
        xs = m.CrossSection(loops, m.FillRule.NonZero).offset(units, m.JoinType.Round, circular_segments=24)
        xs = xs.simplify(0.6)
        pen = TTGlyphPen(None)
        for poly in xs.to_polygons():
            if len(poly) < 3:
                continue
            pen.moveTo((round(poly[0][0]), round(poly[0][1])))
            for x, y in poly[1:]:
                pen.lineTo((round(x), round(y)))
            pen.closePath()
        glyf[name] = pen.glyph()
    font["OS/2"].usWeightClass = min(900, font["OS/2"].usWeightClass + 100)
    if "hdmx" in font:
        del font["hdmx"]
    font.save(dst)


if __name__ == "__main__":
    embolden(sys.argv[1], sys.argv[2], float(sys.argv[3]))
