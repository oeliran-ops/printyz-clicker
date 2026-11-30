"""2-D outlines between build123d Sketches and manifold3d CrossSections (Clipper): robust offsets,
unions and thickening, shared by every generator.

`sketch_to_xs(..., keep_holes=True)` keeps the holes of letters (O, ם, ס, ט...): needed wherever a
text outline is printed as relief. The shape clicker uses the outer contours only (keep_holes=False).
"""

from __future__ import annotations

import numpy as np


def wire_points(w, step: float) -> np.ndarray:
    """Points along a closed wire, edge by edge (linear in the number of edges: polylines from Clipper
    can have thousands). Straight edges contribute their start point, curves are sampled every `step`."""
    from build123d import GeomType

    pts: list = []
    end = None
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


def _signed_area(lp: np.ndarray) -> float:
    x, y = lp[:, 0], lp[:, 1]
    return 0.5 * float((x * np.roll(y, -1) - np.roll(x, -1) * y).sum())


def sketch_to_xs(sk, keep_holes: bool = True, step: float = 0.2):
    """A Sketch as a CrossSection, or None when it has no faces.

    keep_holes=True: every face with its inner contours (holes), faces united - what a letter looks like.
    keep_holes=False: outer contours only (holes filled)."""
    import manifold3d as m

    faces = sk.faces()
    if not faces:
        return None
    if not keep_holes:
        loops = []
        for f in faces:                         # every contour counter-clockwise, so NonZero = union
            lp = wire_points(f.outer_wire(), step)
            loops.append(lp if _signed_area(lp) > 0 else lp[::-1])
        return m.CrossSection([lp.tolist() for lp in loops], m.FillRule.NonZero)
    parts = []
    for f in faces:
        outer = wire_points(f.outer_wire(), step)
        loops = [outer if _signed_area(outer) > 0 else outer[::-1]]
        for w in f.inner_wires():
            lp = wire_points(w, step)
            loops.append(lp if _signed_area(lp) < 0 else lp[::-1])     # holes clockwise
        parts.append(m.CrossSection([lp.tolist() for lp in loops], m.FillRule.Positive))
    return m.CrossSection.batch_boolean(parts, m.OpType.Add) if len(parts) > 1 else parts[0]


def xs_to_sketch(xs):
    """A CrossSection back to a Sketch (counter-clockwise outlines are solid, clockwise ones holes);
    None when empty."""
    from build123d import Sketch

    from .symbols import _poly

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


def xs_svg_path(xs, flip_y: bool = True, digits: int = 2) -> str:
    """SVG path data ("M.. L.. Z") of a CrossSection, even-odd fill keeps the holes. Used for flat
    previews built from the exact polygons of the geometry (e.g. a stamp's impression)."""
    d = []
    for poly in xs.to_polygons():
        if len(poly) < 3:
            continue
        pts = [(x, -y if flip_y else y) for x, y in poly]
        d.append("M" + " L".join(f"{x:.{digits}f} {y:.{digits}f}" for x, y in pts) + " Z")
    return " ".join(d)
