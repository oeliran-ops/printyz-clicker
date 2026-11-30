"""Shared building blocks for every generator: text outlines (Hebrew order, letter holes), 2-D
cross-sections, manifold3d meshes and the printability check."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("manifold3d")
import manifold3d as m  # noqa: E402

from printyz_clicker.export.mesh import from_manifold, mesh_health  # noqa: E402
from printyz_clicker.geometry.builder import Part  # noqa: E402
from printyz_clicker.geometry.xsection import sketch_to_xs, xs_svg_path, xs_to_sketch  # noqa: E402
from printyz_clicker.text.shaping import text_lines, text_lines_sketch, visual_order  # noqa: E402
from printyz_clicker.validation.printable import check_printable, fits_printer  # noqa: E402

FONT = str(Path(__file__).resolve().parents[1] / "src/printyz_clicker/assets/fonts/rubik-700.ttf")


def test_visual_order_hebrew_digits_and_latin():
    assert visual_order("שלום") == "םולש"
    assert visual_order("שלום 123") == "123 םולש"              # digits keep their own order
    assert visual_order("Hello") == "Hello"
    assert text_lines("  א \n\n ב\nג\nד", max_lines=3) == ["א", "ב", "ג"]


def test_letter_holes_are_kept_when_asked():
    sk = text_lines_sketch("O", FONT)
    with_holes = sketch_to_xs(sk, keep_holes=True)
    filled = sketch_to_xs(sk, keep_holes=False)
    assert with_holes.area() < filled.area() * 0.8                # the counter of the O is empty
    assert with_holes.num_contour() == 2 and filled.num_contour() == 1
    back = xs_to_sketch(with_holes)
    assert abs(sum(f.area for f in back.faces()) - with_holes.area()) < 0.05 * with_holes.area()


def test_hebrew_letters_with_holes():
    xs = sketch_to_xs(text_lines_sketch("םס", FONT), keep_holes=True)
    assert xs.num_contour() == 4                                  # ם and ס: outline + hole each
    path = xs_svg_path(xs)
    assert path.count("M") == 4 and path.endswith("Z")


def test_two_lines_stack_top_to_bottom():
    one = text_lines_sketch("אב", FONT).bounding_box()
    two = text_lines_sketch("אב\nגד", FONT).bounding_box()
    assert two.size.Y > 1.8 * one.size.Y and abs(two.size.X - one.size.X) < 1.0


def test_manifold_api_used_by_the_roller():
    """extrude with twist, refine_to_length and warp_batch exist and keep the solid closed."""
    ring = m.CrossSection.circle(10, 64) - m.CrossSection.circle(6, 64)
    twisted = ring.extrude(9.0, n_divisions=8, twist_degrees=120)
    assert twisted.status() == m.Error.NoError and twisted.volume() > 0
    strip = m.CrossSection.square((20.0, 5.0)).extrude(1.0).refine_to_length(0.5)
    r0 = 10.0

    def wrap(v):                                    # x -> angle, z -> radius
        v = np.asarray(v, dtype=float).copy()
        a = v[:, 0] / r0
        r = r0 + v[:, 2]
        return np.c_[r * np.cos(a), r * np.sin(a), v[:, 1]]

    bent = strip.warp_batch(wrap)
    assert bent.status() == m.Error.NoError and bent.volume() > 0
    rad = np.hypot(*from_manifold(bent).vertices[:, :2].T)
    assert rad.min() > r0 - 1e-6 and rad.max() < r0 + 1.0 + 1e-6


def test_printable_check_on_real_meshes():
    cyl = m.Manifold.cylinder(10.0, 18.0, 18.0, 96) - m.Manifold.cylinder(12.0, 4.0, 4.0, 48).translate((0, 0, -1))
    good = Part("wheel", "body", None, "#2B2B2B", mesh=from_manifold(cyl))
    assert mesh_health(good.mesh)["watertight"]
    assert check_printable([good]).passed
    two = cyl + cyl.translate((60, 0, 0))                           # two loose pieces in one part
    rep = check_printable([Part("wheel", "body", None, "#2B2B2B", mesh=from_manifold(two))])
    assert not rep.passed and any("pieces" in c.name for c in rep.errors)
    huge = m.Manifold.cube((300.0, 10.0, 10.0))
    rep = check_printable([Part("rail", "body", None, "#2B2B2B", mesh=from_manifold(huge))])
    assert not rep.passed and any("size" in c.name for c in rep.errors)
    ghost = Part("marker", "ghost", None, "#000000", printable=False, mesh=from_manifold(huge))
    assert check_printable([good, ghost]).passed                   # bought parts are not checked
    assert fits_printer((10, 300, 10)) is False and fits_printer((250, 20, 250)) is True


def test_part_explode_offset_reaches_the_browser():
    from printyz_web.engine import _mesh_payload

    cube = from_manifold(m.Manifold.cube((5.0, 5.0, 5.0)))
    p = Part("pin", "body", None, "#FFFFFF", mesh=cube, explode=(0, 30, 0))
    assert _mesh_payload(p)["explode"] == [0.0, 30.0, 0.0]
    assert "explode" not in _mesh_payload(Part("pin2", "body", None, "#FFFFFF", mesh=cube))
