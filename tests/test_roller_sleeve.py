"""The customer's design on the roller sleeve: real geometry.

One turn of the wheel prints pi x D; copies are evenly spaced, also across the seam (an endless line);
the wheel carries the MIRROR of what the paper gets; Hebrew reads right to left on the paper; too much
text is an error, never cut; emboss and engrave have the same outer face; thin lines are thickened;
the sleeve is one printable piece that still fits the hub."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("manifold3d")

from printyz_clicker.export.mesh import from_manifold  # noqa: E402
from printyz_clicker.geometry.roller.kit import compute_layout, hub, hub_radii  # noqa: E402
from printyz_clicker.geometry.roller.markers import POSCA_PC8K  # noqa: E402
from printyz_clicker.geometry.roller.sleeve import (MIN_LETTER, SleeveDesign, build_roller,  # noqa: E402
                                                    build_sleeve, design_strip, layout_positions, min_detail,
                                                    thicken)
from printyz_clicker.validation.printable import check_printable  # noqa: E402

pytestmark = pytest.mark.slow
FONT = str(Path(__file__).resolve().parents[1] / "src/printyz_clicker/assets/fonts/rubik-700.ttf")
L = compute_layout(POSCA_PC8K)


def design(**kw) -> SleeveDesign:
    return SleeveDesign(**({"text": "שלום", "font_path": FONT} | kw))


def test_one_turn_prints_pi_times_the_face_diameter():
    res = design_strip(design(), 36.0, L.wheel_w)
    assert res.strip[0] == pytest.approx(math.pi * 36.0)
    (x0, _), (x1, _) = (res.impression.bounds()[0:2], res.impression.bounds()[2:4])
    assert 0 <= x0 and x1 <= res.strip[0] + 1e-6                      # nothing past the seam


@pytest.mark.parametrize("n", [1, 2, 3, 5])
def test_copies_are_evenly_spaced_also_across_the_seam(n):
    length, cw, ow = 113.1, 14.0, 4.0
    copies, orns = layout_positions(length, n, cw, ow)
    pitch = length / n
    for xs in (sorted(copies), sorted(orns)):
        gaps = np.diff(xs + [xs[0] + length])                        # the last gap closes over the seam
        assert np.allclose(gaps, pitch)
    for c in copies:                                                 # no piece crosses the seam
        assert cw / 2 <= c <= length - cw / 2
    for o in orns:
        assert ow / 2 <= o <= length - ow / 2


def test_wheel_carries_the_mirror_of_the_impression():
    res = build_sleeve(design(text="ש", ornament="none", layout="single"), L)
    assert res.ok
    imp = res.impression
    mirrored = imp.mirror((1, 0)).translate((res.strip[0], 0))
    # the letter is not symmetric: mirroring really changes it
    assert (imp - mirrored).area() > 0.2 * imp.area()
    # the relief on the wheel, unrolled at the face radius, matches the mirrored impression
    r = hub_radii(L)
    v = from_manifold(res.solid).vertices
    rad = np.hypot(v[:, 0], v[:, 1])
    top = v[rad > r["face"] - 0.05]
    xs = np.mod(np.arctan2(top[:, 1], top[:, 0]), 2 * np.pi) * r["face"]
    cx_wheel = float(np.mean(xs))
    (mx0, _, mx1, _) = mirrored.bounds()
    assert mx0 - 1 <= cx_wheel <= mx1 + 1


def test_hebrew_reads_right_to_left_on_the_paper():
    """The first letter of the word is the rightmost on the paper."""
    one = design_strip(design(text="ש", ornament="none", layout="single"), 36.0, L.wheel_w)
    two = design_strip(design(text="שי", ornament="none", layout="single", size_pct=100), 36.0, L.wheel_w)
    (_, _, x1, _) = two.impression.bounds()
    right = two.impression ^ __import__("manifold3d").CrossSection.square((8, 20)).translate((x1 - 8, -10))
    assert right.area() == pytest.approx(one.impression.area(), rel=0.35)   # ש is on the right


def test_too_much_text_is_an_error_not_cut():
    long = "זה טקסט ארוך מאוד שלא ייכנס בשום אופן בגלגלת הקטנה הזו"
    res = build_sleeve(design(text=long, layout="single"), L)
    assert not res.ok and "ארוך" in res.errors[0] and "קוטר" in res.errors[0]
    res = build_sleeve(design(text="שלום עולם", copies=6), L)
    assert not res.ok and "עותקים" in res.errors[0]
    assert not build_sleeve(design(text="   "), L).ok


def test_text_shrinks_only_down_to_the_minimum_letter_height():
    res = build_sleeve(design(text="PRINTYZ CUSTOM 3D STUDIO", layout="single"), L)
    assert res.ok and MIN_LETTER - 1e-6 <= res.letter_h < 7.3
    assert any("הוקטן" in w for w in res.warnings)


def test_relief_is_exactly_up_to_the_face_and_fits_the_hub():
    res = build_sleeve(design(), L)
    r = hub_radii(L)
    v = from_manifold(res.solid).vertices
    rad = np.hypot(v[:, 0], v[:, 1])
    assert rad.max() <= r["face"] + 1e-3 and rad.max() >= r["face"] - 1e-3
    assert abs(v[:, 2]).max() <= L.wheel_w / 2 + 1e-6               # nothing past the sleeve's sides
    assert (res.solid ^ hub(L)).volume() < 1e-3                      # still goes on the hub
    assert check_printable([type("P", (), {"name": "sleeve", "role": "wheel", "printable": True, "color": "#FFD400",
                                           "mesh": from_manifold(res.solid), "solid": None})()]).passed


def test_design_changes_real_geometry():
    a = build_sleeve(design(text="שלום"), L).solid.volume()
    b = build_sleeve(design(text="ש"), L).solid.volume()
    c = build_sleeve(design(text="שלום", border="line"), L).solid.volume()
    assert a != pytest.approx(b, rel=0.02) and c > a


def test_emboss_and_engrave_share_the_outer_face():
    emb = build_sleeve(design(style="emboss"), L)
    eng = build_sleeve(design(style="engrave"), L)
    for res in (emb, eng):
        v = from_manifold(res.solid).vertices
        assert np.hypot(v[:, 0], v[:, 1]).max() == pytest.approx(hub_radii(L)["face"], abs=1e-3)
    assert eng.solid.volume() > emb.solid.volume() * 1.5           # engraved: the background is raised
    # engraved: the paper gets the background, the letters stay empty
    assert eng.impression.area() > emb.impression.area()


def test_border_rails_and_their_height_check():
    res = build_sleeve(design(border="line"), L)
    assert res.ok and res.letter_h < 7.3
    full = res.strip[0] * 0.6 * 2                                     # two rails, full turn
    assert res.impression.area() > full
    bad = build_sleeve(design(border="double"), L)                    # 8 mm wheel: too little height left
    assert not bad.ok and "מסגרת" in bad.errors[0]


def test_thin_lines_are_thickened():
    import manifold3d as m

    thin = m.CrossSection.square((20.0, 0.4))
    assert min_detail(thin) < 0.5
    thick, changed = thicken(thin)
    assert changed and min_detail(thick) >= 0.75


def test_whole_roller_with_the_design(tmp_path):
    from printyz_clicker.geometry.roller.export import export_kit

    res = build_roller("posca-pc8k", None, design(border="line", ornament="heart"))
    assert res.ok and res.sleeve is not None and res.sleeve.copies >= 2
    out = export_kit(res, tmp_path, "r", previews=False)
    assert out["passed"]
    svg = (tmp_path / "r_impression.svg").read_text()
    assert svg.startswith("<svg") and "<path" in svg
