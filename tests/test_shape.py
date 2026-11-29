"""Shape clicker: real geometry for every shape, flush inlay, switch socket, outline mode, print layout."""

import pytest

pytest.importorskip("build123d")

from printyz_clicker.geometry.builder import print_layout  # noqa: E402
from printyz_clicker.geometry.shape_clicker import (  # noqa: E402
    SHAPES, ShapeSpec, build_shape_clicker, shape_cap,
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


def test_size_changes_real_plate(fonts):
    small = _part(build_shape_clicker(ShapeSpec(shape="circle", size=25, content="none"), fonts), "cap")
    big = _part(build_shape_clicker(ShapeSpec(shape="circle", size=60, content="none"), fonts), "cap")
    assert big.local.volume > 4 * small.local.volume
    bb = big.local.bounding_box()
    assert abs(bb.size.X - 60) < 0.5 and abs(bb.size.Y - 60) < 0.5


def test_size_is_clamped_to_range(fonts):
    res = build_shape_clicker(ShapeSpec(shape="square", size=200, content="none"), fonts)
    assert max(_part(res, "cap").local.bounding_box().size.X, 0) <= 70.5


def test_inlay_is_flush_and_removed_from_plate(fonts):
    plain, _, _ = shape_cap(ShapeSpec(shape="circle", size=40, content="none"))
    plate, inlay, _ = shape_cap(ShapeSpec(shape="circle", size=40, content="icon", icon="star"))
    assert inlay is not None
    assert abs(inlay.bounding_box().max.Z - plate.bounding_box().max.Z) < 1e-3     # flush top
    assert plate.volume < plain.volume - 0.9 * inlay.volume                         # pocket really cut


def test_switch_socket_is_cut_from_underside():
    plate, _, _ = shape_cap(ShapeSpec(shape="circle", size=30, content="none"))
    bb = plate.bounding_box()
    full = 3.14159 * 15 ** 2 * bb.size.Z
    assert plate.volume < full - 5      # the MX cross socket removed real material


def test_rotation_and_offset_move_content():
    a = shape_cap(ShapeSpec(shape="square", size=50, content="icon", icon="star"))[1].bounding_box()
    b = shape_cap(ShapeSpec(shape="square", size=50, content="icon", icon="star", offset_x=6))[1].bounding_box()
    assert abs((b.center().X - a.center().X) - 6) < 0.3


def test_outline_follows_multiline_text(fonts, font_path):
    res = build_shape_clicker(ShapeSpec(shape="outline", size=45, content="text", text="שנה\nטובה",
                                        font_path=font_path), fonts)
    assert res.ok, res.errors
    assert validate(res).passed
    assert not any("outline failed" in w for w in res.warnings)
    cap = _part(res, "cap").local
    bb = cap.bounding_box()
    assert max(bb.size.X, bb.size.Y) == pytest.approx(45, abs=1.0)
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


def test_base_takes_the_shape_and_size(fonts):
    """The base is the plate's shape (not the small one-key body), with the switch pocket kept."""
    from printyz_clicker.geometry.shape_clicker import full_base_size

    for shape in ("heart", "star", "circle"):
        size = max(full_base_size(shape), 40)
        res = build_shape_clicker(ShapeSpec(shape=shape, size=size, content="none", keychain=False), fonts)
        body, cap = _part(res, "body").solid.bounding_box(), _part(res, "cap").solid.bounding_box()
        assert abs(body.size.X - cap.size.X) < 0.6 and abs(body.size.Y - cap.size.Y) < 0.6, shape
        assert abs(body.center().X - cap.center().X) < 0.3 and abs(body.center().Y - cap.center().Y) < 0.3


def test_keychain_tab_sticks_out_of_the_chosen_side(fonts):
    with_kc = build_shape_clicker(ShapeSpec(shape="circle", size=50, content="none", keychain_side="right"), fonts)
    without = build_shape_clicker(ShapeSpec(shape="circle", size=50, content="none", keychain=False), fonts)
    a, b = _part(with_kc, "body").solid.bounding_box(), _part(without, "body").solid.bounding_box()
    assert a.max.X > b.max.X + 5 and abs(a.max.Y - b.max.Y) < 0.1
    assert validate(with_kc).passed
