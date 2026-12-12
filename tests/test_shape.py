"""Shape clicker: real geometry for every shape, flush inlay, switch socket, outline mode, print layout."""

import pytest

pytest.importorskip("build123d")

from printyz_clicker.geometry.builder import print_layout  # noqa: E402
from printyz_clicker.config.mechanical import SHAPE_CLICKER  # noqa: E402
from printyz_clicker.geometry.shape_clicker import (  # noqa: E402
    SHAPES, ShapeSpec, build_shape_clicker, full_base_size, shape_cap,
)
from printyz_clicker.validation.checks import validate  # noqa: E402
from printyz_web import engine  # noqa: E402


@pytest.fixture(scope="module")
def fonts():
    return engine.fonts()


@pytest.fixture(scope="module")
def font_path(fonts):
    return str(next(f.path for f in fonts.customer_fonts() if f.id == "gf:rubik-700"))


def _part(res, role):
    return next(p for p in res.parts if p.role == role)


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_every_shape_builds_valid_parts(shape, fonts):
    res = build_shape_clicker(ShapeSpec(shape=shape, size=40, content="icon", icon="heart"), fonts)
    assert res.ok, res.errors
    assert validate(res).passed
    assert {p.role for p in res.parts} >= {"body", "cap", "legend"}


WALL_GAP = SHAPE_CLICKER.wall + SHAPE_CLICKER.gap


def test_size_changes_real_geometry(fonts):
    small = build_shape_clicker(ShapeSpec(shape="circle", size=40, content="none"), fonts)
    big = build_shape_clicker(ShapeSpec(shape="circle", size=65, content="none"), fonts)
    assert _part(big, "cap").local.volume > 2 * _part(small, "cap").local.volume
    base, button = _part(big, "body").solid.bounding_box(), _part(big, "cap").local.bounding_box()
    assert abs(base.size.X - 65) < 0.5                                 # the base is the chosen size
    assert abs(button.size.X - (65 - 2 * WALL_GAP)) < 0.5               # the button fits inside the cup


def test_too_small_is_raised_to_the_shape_minimum(fonts):
    res = build_shape_clicker(ShapeSpec(shape="star", size=25, content="none", keychain=False), fonts)
    assert res.ok
    assert abs(_part(res, "body").solid.bounding_box().size.X - full_base_size("star")) < 1.0
    assert any("הוגדל" in w for w in res.warnings)                    # never silently


def test_size_is_clamped_to_range(fonts):
    res = build_shape_clicker(ShapeSpec(shape="square", size=200, content="none"), fonts)
    assert max(_part(res, "cap").local.bounding_box().size.X, 0) <= 70.5


def test_inlay_is_flush_and_removed_from_plate(fonts):
    plain, _, _ = shape_cap(ShapeSpec(shape="circle", size=40, content="none"))
    plate, inlay, _ = shape_cap(ShapeSpec(shape="circle", size=40, content="icon", icon="star"))
    assert inlay is not None
    assert abs(inlay.bounding_box().max.Z - plate.bounding_box().max.Z) < 1e-3     # flush top
    assert plate.volume < plain.volume - 0.9 * inlay.volume                         # pocket really cut


def test_button_keeps_the_regular_keycap_inside():
    button, _, _ = shape_cap(ShapeSpec(shape="circle", size=40, content="none"))
    bb = button.bounding_box()
    r = (40 - 2 * WALL_GAP) / 2
    assert button.volume < 3.14159 * r ** 2 * bb.size.Z - 1000   # hollow underneath like a keycap
    assert abs(bb.min.Z) < 1e-3                                   # skirt bottom at z=0 (keycap frame)


def test_bambu_proportions_and_free_press(fonts):
    """Base 17.7 with one flat inner floor at 9.44 (the switch pocket sunk into it), a 7.9 mm button
    whose stem reaches its rim; pressed fully it goes into the base, touching nothing."""
    from build123d import Pos, Vector

    res = build_shape_clicker(ShapeSpec(shape="heart", size=50, content="none", keychain=True), fonts)
    assert validate(res).passed
    base, button = _part(res, "body").solid, _part(res, "cap").solid
    bb, cb = base.bounding_box(), button.bounding_box()
    assert bb.size.Z == pytest.approx(SHAPE_CLICKER.base_height, abs=1e-3)
    assert cb.size.Z == pytest.approx(SHAPE_CLICKER.cap_height, abs=1e-3)
    assert res.mech.plate_top_z == pytest.approx(SHAPE_CLICKER.inner_floor, abs=1e-6)
    # stem end level with the button's rim
    assert res.style.stem_offset < 0.05
    # flat floor: material just under 9.44 all over the cup (away from the switch), air just above it
    floor = bb.min.Z + SHAPE_CLICKER.inner_floor
    for x, y in ((-14, 4), (14, 4), (0, -14), (-9, -9)):
        assert base.is_inside(Vector(x, y, floor - 0.2)) and not base.is_inside(Vector(x, y, floor + 0.2))
    # the switch pocket stays open under the plate (no keychain tab or anything inside)
    for x, y in ((0, 0), (5, 0), (0, 5), (-5, -5)):
        assert not base.is_inside(Vector(x, y, bb.min.Z + 3))
    travel = res.mech.switch.travel
    assert cb.min.Z - travel < bb.max.Z - 1                            # pressed, it goes into the base
    assert cb.min.Z - travel > floor + 1                               # far above the inner floor
    for d in (0.0, travel / 2, travel):
        inter = base & (Pos(0, 0, -d) * button)
        assert inter is None or sum(x.volume for x in inter.solids()) < 1e-3


def test_stem_root_is_reinforced():
    import dataclasses

    from printyz_clicker.config.mechanical import KEYCAP_STYLES
    from printyz_clicker.geometry.keycap import keycap_body

    st = KEYCAP_STYLES["standard"]
    plain = keycap_body(dataclasses.replace(st, stem_fillet=0.0))
    filleted = keycap_body(st)
    assert filleted.is_valid and filleted.volume > plain.volume + 3     # real material at the stem root


def test_rotation_and_offset_move_content():
    a = shape_cap(ShapeSpec(shape="square", size=50, content="icon", icon="star"))[1].bounding_box()
    b = shape_cap(ShapeSpec(shape="square", size=50, content="icon", icon="star", offset_x=6))[1].bounding_box()
    assert abs((b.center().X - a.center().X) - 6) < 0.3


def test_outline_follows_multiline_text(fonts, font_path):
    res = build_shape_clicker(ShapeSpec(shape="outline", size=45, content="text", text="שנה\nטובה",
                                        font_path=font_path, keychain=False), fonts)
    assert res.ok, res.errors
    assert validate(res).passed
    assert not any("outline failed" in w for w in res.warnings)
    cap = _part(res, "cap").local
    bb = cap.bounding_box()
    assert max(bb.size.X, bb.size.Y) == pytest.approx(45 - 2 * WALL_GAP, abs=1.0)      # button
    base = _part(res, "body").solid.bounding_box()
    assert max(base.size.X, base.size.Y) == pytest.approx(45, abs=1.0)
    assert cap.volume < bb.size.X * bb.size.Y * bb.size.Z * 0.95                    # not a rectangle


def test_print_layout_parts_do_not_overlap(fonts):
    res = build_shape_clicker(ShapeSpec(shape="star", size=70, content="icon", icon="heart"), fonts)
    laid = print_layout(res)
    boxes = [p.solid.bounding_box() for p in laid if p.role in ("body", "cap")]
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            a, b = boxes[i], boxes[j]
            overlap = (min(a.max.X, b.max.X) - max(a.min.X, b.min.X) > 0.1 and
                       min(a.max.Y, b.max.Y) - max(a.min.Y, b.min.Y) > 0.1)
            assert not overlap


def test_base_is_a_cup_in_the_shape(fonts):
    """Base = the shape (button + wall + gap all round), hollow, with the regular switch pocket kept."""
    for shape in ("heart", "star", "circle"):
        size = max(full_base_size(shape), 40)
        res = build_shape_clicker(ShapeSpec(shape=shape, size=size, content="none", keychain=False), fonts)
        body, cap = _part(res, "body").solid.bounding_box(), _part(res, "cap").solid.bounding_box()
        assert abs(body.size.X - cap.size.X - 2 * WALL_GAP) < 0.6, shape
        # an inset heart / star is not symmetric, so its box centre moves a little
        assert abs(body.center().X - cap.center().X) < 0.8 and abs(body.center().Y - cap.center().Y) < 0.8
        solid = _part(res, "body").solid.volume
        assert solid < body.size.X * body.size.Y * body.size.Z * 0.75  # open above the inner floor


def test_keychain_tab_sticks_out_of_the_chosen_side(fonts):
    with_kc = build_shape_clicker(ShapeSpec(shape="circle", size=50, content="none", keychain_side="right"), fonts)
    without = build_shape_clicker(ShapeSpec(shape="circle", size=50, content="none", keychain=False), fonts)
    a, b = _part(with_kc, "body").solid.bounding_box(), _part(without, "body").solid.bounding_box()
    assert a.max.X > b.max.X + 5 and abs(a.max.Y - b.max.Y) < 0.1
    assert validate(with_kc).passed


def _tab_hole(base, z: float = 1.0):
    """Centre of the keychain hole: the inner (hole) wire of the base's section near the bottom."""
    from build123d import Plane, Rectangle

    sec = base & (Plane.XY.offset(z) * Rectangle(400, 400)).faces()[0]
    holes = [w for f in sec.faces() for w in f.inner_wires()]
    small = min(holes, key=lambda w: w.bounding_box().size.X)
    return small.bounding_box().center()


def test_keychain_defaults_to_the_middle_of_the_top_and_moves_with_the_slider(fonts):
    for shape in ("heart", "star", "outline"):
        spec = ShapeSpec(shape=shape, size=50, content="text" if shape == "outline" else "none", text="אבגדה",
                         font_path=str(next(f.path for f in fonts.customer_fonts() if f.id == "gf:rubik-700")))
        res = build_shape_clicker(spec, fonts)
        assert res.ok, res.errors
        base = _part(res, "body").solid
        bb = base.bounding_box()
        h = _tab_hole(base)
        assert h.Y > bb.center().Y                                     # top side
        body_x = _part(res, "cap").solid.bounding_box().center().X     # the shape's middle
        assert abs(h.X - body_x) < 1.0, shape
    import dataclasses

    moved = build_shape_clicker(dataclasses.replace(ShapeSpec(shape="heart", size=50, content="none"),
                                                    keychain_offset=6), fonts)
    assert validate(moved).passed
    assert _tab_hole(_part(moved, "body").solid).X == pytest.approx(
        _tab_hole(_part(build_shape_clicker(ShapeSpec(shape="heart", size=50, content="none"), fonts),
                        "body").solid).X + 6, abs=0.3)
    left = build_shape_clicker(ShapeSpec(shape="circle", size=50, content="none", keychain_side="left",
                                         keychain_offset=5), fonts)
    hl = _tab_hole(_part(left, "body").solid)
    assert hl.X < 0 and hl.Y == pytest.approx(5, abs=0.3)            # on the left, moved up


NEW_ICONS = ["chanukiah_round", "chanukiah_oil", "chanukiah_flames", "dreidel_spin", "dreidel_gimel", "sufganiya",
             "sufganiya_plate", "oil_jug", "gelt", "candle", "gift", "cake", "balloon", "flower", "butterfly", "rocket",
             "anchor", "coffee", "icecream", "rainbow", "bulb"]


@pytest.mark.parametrize("icon", NEW_ICONS)
def test_new_icons_print(icon):
    """Every new icon: valid geometry, printable at a small size (no detail under the printed line)."""
    from printyz_clicker.geometry.lettering import min_detail_mm
    from printyz_clicker.geometry.symbols import SYMBOL_CATEGORIES, symbol_sketch

    sk = symbol_sketch(icon)
    assert sk.faces() and all(f.is_valid for f in sk.faces())
    bb = sk.bounding_box()
    assert min_detail_mm(sk.scale(25 / max(bb.size.X, bb.size.Y))) >= 0.5
    assert any(icon in ids for _, ids in SYMBOL_CATEGORIES.values())
    plate, inlay, _ = shape_cap(ShapeSpec(shape="circle", size=40, content="icon", icon=icon))
    assert plate.is_valid and inlay is not None


def test_text_is_smaller_than_the_icon_and_each_line_has_its_colour(fonts, font_path):
    from printyz_clicker.geometry.shape_clicker import content_parts

    spec = ShapeSpec(shape="outline", size=60, content="icon", icon="chanukiah", with_text=True, text="חנוכה\nשמח",
                     font_path=font_path, line_colors=["#F2F2F2", ""])
    parts, _ = content_parts(spec)
    pic = next(sk for kind, sk in parts if kind == "picture").bounding_box()
    lines = [sk.bounding_box() for kind, sk in parts if kind == "line"]
    block = max(b.max.Y for b in lines) - min(b.min.Y for b in lines)
    assert len(lines) == 2 and block == pytest.approx(0.6 * pic.size.Y, rel=0.02)     # 60 % by default
    import dataclasses

    big, _ = content_parts(dataclasses.replace(spec, text_scale_pct=100))
    bl = [sk.bounding_box() for kind, sk in big if kind == "line"]
    assert max(b.max.Y for b in bl) - min(b.min.Y for b in bl) == pytest.approx(pic.size.Y, rel=0.02)
    res = build_shape_clicker(spec, fonts)
    assert res.ok and validate(res).passed
    assert [p.color for p in res.parts if p.role == "legend"] == [spec.content_color, "#F2F2F2", spec.content_color]


@pytest.mark.parametrize("text", ["חנוכה שמח", "חנוכה\nשמח"])
def test_text_around_the_icon(fonts, font_path, text):
    """Icon + text as a round stamp: the text is bent around the icon (never on it) and the clicker is valid."""
    from printyz_clicker.geometry.shape_clicker import content_parts

    spec = ShapeSpec(shape="circle", size=60, content="icon", icon="magen_david", with_text=True, text=text,
                     font_path=font_path, text_layout="around")
    parts, _ = content_parts(spec)
    pic = next(sk for kind, sk in parts if kind == "picture")
    lines = [sk for kind, sk in parts if kind == "line"]
    assert len(lines) == len(text.splitlines())
    for ln in lines:
        assert not (ln & pic).faces()                                  # no letter on the icon
        bb = ln.bounding_box()
        assert bb.size.X > bb.size.Y                                   # a wide arc, not a column
    res = build_shape_clicker(spec, fonts)
    assert res.ok, res.errors
    assert validate(res).passed


def test_new_fonts_build_a_clicker(fonts):
    """The new fonts (Torah-scroll, Bible print, serif, Rashi, Baloo) are bundled, printable and build."""
    reg = fonts
    want = {"סת״ם אשכנזי", "סת״ם ספרדי", "Keter YG", "Frank Ruhl Libre", "Noto Serif Hebrew", "Noto Rashi Hebrew", "Baloo 2"}
    have = {f.family: f for f in reg.customer_fonts() if f.family in want}
    assert set(have) == want
    assert not have["סת״ם אשכנזי"].supports_latin and have["סת״ם אשכנזי"].supports_hebrew
    for fam, f in have.items():
        text = "Gin" if fam == "Baloo 2" else "שלום"
        res = build_shape_clicker(ShapeSpec(shape="circle", size=50, content="text", text=text, font_path=str(f.path)), fonts)
        assert res.ok and validate(res).passed, fam


def test_picture_in_a_custom_shape_hugs_the_edge():
    """A picture / logo in a custom shape: the button follows the drawing EDGE_MARGIN away (new designs);
    orders saved before (scale_ref 'box') keep their wider margin."""
    import numpy as np

    from printyz_clicker.geometry.shape_clicker import EDGE_MARGIN, outline_params, content_sketch

    from pathlib import Path
    import tempfile

    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><path d="M10 50 Q50 0 90 50 Q50 100 10 50 Z"/>'
           '<circle cx="50" cy="50" r="10" fill="#fff"/></svg>')
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "a.svg"
        f.write_text(svg)
        new = ShapeSpec(shape="outline", size=60, content="svg", svg_path=str(f), scale_ref="max")
        old = ShapeSpec(shape="outline", size=60, content="svg", svg_path=str(f), scale_ref="box")
        base, _ = content_sketch(new)
        assert outline_params(new, base, 60)[1] == EDGE_MARGIN
        assert outline_params(old, base, 60)[1] > EDGE_MARGIN
        res = build_shape_clicker(new, None)
        assert res.ok and validate(res).passed
        cap = _part(res, "cap").solid
        top = cap.bounding_box().max.Z
        edge = max((x for x in cap.faces() if abs(x.center().Z - top) < 1e-3 and x.normal_at().Z > 0.9), key=lambda x: x.area)
        E = np.array([(v.X, v.Y) for v in edge.outer_wire().positions([i / 800 for i in range(800)])])
        C = np.array([(v.X, v.Y) for p in res.parts if p.role == "legend" for x in p.solid.faces() if x.normal_at().Z > 0.9
                      for v in x.outer_wire().positions([i / 400 for i in range(400)])])
        d = np.array([np.min(np.hypot(C[:, 0] - x, C[:, 1] - y)) for x, y in E])
        assert d.min() > EDGE_MARGIN - 0.15 and np.median(d) < EDGE_MARGIN + 0.2 and d.max() < EDGE_MARGIN + 1.0


@pytest.mark.slow
def test_quick_preview_has_exactly_the_order_geometry():
    """The preview builds the inlays as meshes straight from the placed 2-D content (fast); the order
    builds CAD solids. Both are the same clicker: every part has the same volume, all checks pass."""
    import trimesh

    from printyz_clicker.geometry.builder import part_mesh
    from printyz_clicker.geometry.shape_clicker import ShapeSpec, build_shape_clicker
    from printyz_clicker.validation.checks import validate

    for spec in (ShapeSpec(shape="heart", size=50, content="icon", icon="star", with_text=True, text="אבא"),
                 ShapeSpec(shape="outline", size=50, content="text", text="Printyz")):
        vols = []
        for fast in (True, False):
            res = build_shape_clicker(spec, fast=fast)
            assert res.ok and not validate(res, mesh_checks=False).errors
            parts = [p for p in res.parts if p.role in ("cap", "legend")]
            assert all(p.fast == fast for p in parts)
            vols.append([round(trimesh.Trimesh(part_mesh(p).vertices, part_mesh(p).faces, process=False).volume, 1)
                         for p in parts])
        assert vols[0] == pytest.approx(vols[1], rel=0.01)


def test_custom_shape_outline_is_one_piece_even_with_parts_far_apart(tmp_path):
    """A logo whose parts stand far apart still gives ONE button outline (a clicker is one piece)."""
    from printyz_clicker.geometry.shape_clicker import ShapeSpec, plate_outline

    f = tmp_path / "apart.svg"
    f.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
                 '<rect x="30" y="30" width="40" height="40"/><rect x="0" y="0" width="6" height="6"/>'
                 '<rect x="94" y="94" width="6" height="6"/></svg>')
    spec = ShapeSpec(shape="outline", size=50, content="svg", svg_path=str(f), scale_ref="max")
    outline, _ = plate_outline(spec)
    assert len(outline.faces()) == 1


def test_hugging_shape_grows_until_the_switch_fits_inside_the_figure(tmp_path):
    """A narrow figure at a small size: the size is raised to the smallest at which the switch fits
    inside the figure - the outline then follows the figure, no square is added under it."""
    from printyz_clicker.geometry.shape_clicker import (MIN_SIZE, ShapeSpec, effective_size, hug_min_size,
                                                        plate_outline)

    f = tmp_path / "tall.svg"
    f.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
                 '<rect x="35" y="0" width="30" height="100" rx="8"/></svg>')
    spec = ShapeSpec(shape="outline", size=30, content="svg", svg_path=str(f), scale_ref="max")
    need = hug_min_size(spec)
    assert need > MIN_SIZE and effective_size(spec) == need
    spec.size = need
    outline, _ = plate_outline(spec)
    bb = outline.bounding_box()
    assert bb.size.Y > 2.5 * bb.size.X * 0.9 and len(outline.faces()) == 1     # still the tall figure


def test_islands_touching_at_one_point_still_give_closed_meshes():
    """Two pieces of one colour that touch at an edge or a point are meshed apart (not welded there):
    every island stays a closed, manifold mesh - the slicer file is valid."""
    from build123d import Box, Compound, Pos

    from printyz_clicker.export.mesh import mesh_health, tessellate

    two = Compound([Box(2, 2, 1), Pos(2, 2, 0) * Box(2, 2, 1)])        # touching along one edge
    h = mesh_health(tessellate(two))
    assert h["watertight"] and h["bodies"] == 2


def test_spikes_and_pinches_are_removed_before_the_pocket_is_cut():
    import manifold3d as m

    from printyz_clicker.geometry.shape_clicker import _no_spikes

    sq = m.CrossSection.square((10, 10))
    spike = m.CrossSection([[(10, 4.999), (14, 5.0), (10, 5.001)]])               # a zero-width tip
    pinch = m.CrossSection.square((10, 10)).translate((10, 10))                    # touches at a point
    out = _no_spikes(sq + spike + pinch)
    x0, y0, x1, y1 = (sq + spike).bounds()
    assert out.bounds()[2] <= 20.01 and len(out.decompose()) == 2
    assert abs(out.area() - 200) < 0.2
