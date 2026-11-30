"""Printability checks that hold for every printed part of every generator (roller stamp, litophane...):
a closed, consistently wound mesh with positive volume, the expected number of pieces, and a size the
printer can take. The clicker's mechanical checks stay in validation/checks.py."""

from __future__ import annotations

from itertools import permutations

from ..config.print_profile import BED_SIZE
from ..export.mesh import mesh_health
from ..geometry.builder import part_mesh
from .checks import ERROR, OK, WARN, ValidationReport

MAX_HEIGHT = 256.0               # mm, Bambu Lab A1 build height
MULTI_BODY_ROLES = ("legend", "base_text", "relief")   # parts that may be several islands (letters)


def fits_printer(size: tuple[float, float, float], bed=BED_SIZE, height: float = MAX_HEIGHT) -> bool:
    """True if a box of `size` fits the printer in some axis-aligned orientation."""
    limit = (bed[0], bed[1], height)
    return any(all(a <= b + 1e-6 for a, b in zip(p, limit)) for p in permutations(size))


def check_printable(parts, bed=BED_SIZE, height: float = MAX_HEIGHT,
                    report: ValidationReport | None = None) -> ValidationReport:
    """Checks every printable part (``Part.printable``) on its real mesh; errors make the part unfit to
    print, so the order and the export are refused."""
    rep = report or ValidationReport()
    printable = [p for p in parts if getattr(p, "printable", True)]
    if not printable:
        rep.add("parts / חלקים", ERROR, "no printable part")
        return rep
    for pt in printable:
        try:
            mesh = part_mesh(pt)
        except Exception as e:  # noqa: BLE001 - a part that cannot be meshed is not printable
            rep.add(f"{pt.name} mesh", ERROR, f"cannot mesh: {e}")
            continue
        h = mesh_health(mesh)
        closed = h["watertight"] and h["winding_consistent"] and h["volume"] > 0
        rep.add(f"{pt.name} mesh", OK if closed else ERROR,
                f"watertight={h['watertight']} winding={h['winding_consistent']} vol={h['volume']:.1f} mm³")
        one_piece = pt.role in MULTI_BODY_ROLES or h["bodies"] == 1
        rep.add(f"{pt.name} pieces", OK if one_piece else ERROR, f"{h['bodies']} separate bodies")
        lo, hi = mesh.vertices.min(axis=0), mesh.vertices.max(axis=0)
        size = tuple(float(x) for x in hi - lo)
        rep.add(f"{pt.name} size", OK if fits_printer(size, bed, height) else ERROR,
                "{:.1f} × {:.1f} × {:.1f} mm".format(*size))
    colours = {p.color.upper() for p in printable}
    rep.add("filaments / צבעים", OK if len(colours) <= 4 else WARN, f"{len(colours)} colours")
    return rep
