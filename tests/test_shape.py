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


def test_button_slides_into_the_cup_and_presses_freely(fonts):
    """At rest the button sits inside the cup; pressed fully it touches nothing and stays above the rim."""
    from build123d import Pos

    res = build_shape_clicker(ShapeSpec(shape="heart", size=50, content="none", keychain=False), fonts)
    base, button = _part(res, "body").solid, _part(res, "cap").solid
    bb, cb = base.bounding_box(), button.bounding_box()
    assert cb.min.Z < bb.max.Z - 3                                     # really inside the cup
    assert bb.size.Z <= res.mech.body.height + 1e-3                   # base no higher than the regular body
    travel = res.mech.switch.travel
    assert cb.max.Z - travel > bb.max.Z + 1                            # pressed, the button still stands out
    assert cb.min.Z - travel > bb.min.Z + res.mech.body.floor          # and never reaches the cup floor
    for d in (0.0, travel):
        inter = base & (Pos(0, 0, -d) * button)
        assert inter is None or sum(x.volume for x in inter.solids()) < 1e-3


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
        prism = _part(res, "body").solid.volume
        assert prism < 0.5 * body.size.X * body.size.Y * body.size.Z  # a cup, not a solid block


def test_keychain_tab_sticks_out_of_the_chosen_side(fonts):
    with_kc = build_shape_clicker(ShapeSpec(shape="circle", size=50, content="none", keychain_side="right"), fonts)
    without = build_shape_clicker(ShapeSpec(shape="circle", size=50, content="none", keychain=False), fonts)
    a, b = _part(with_kc, "body").solid.bounding_box(), _part(without, "body").solid.bounding_box()
    assert a.max.X > b.max.X + 5 and abs(a.max.Y - b.max.Y) < 0.1
    assert validate(with_kc).passed
