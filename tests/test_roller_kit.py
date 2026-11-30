"""Roller stamp kit around a bought marker (Posca PC-8K): real geometry, real fits.

Each mechanical promise is checked on the actual solids: the threads mate, the marker sits on its seat
and is pressed by the cap, the tip presses the wheel by exactly the preload, the wheel turns free in
the fork at both ends of its slot, only the wheel touches the paper, and every printed part is a
closed, single, printable body."""

from __future__ import annotations

import itertools
import math
import zipfile

import numpy as np

import pytest

pytest.importorskip("manifold3d")

from printyz_clicker.config.mechanical import ROLLER  # noqa: E402
from printyz_clicker.geometry.roller import threads  # noqa: E402
from printyz_clicker.geometry.roller.export import export_kit, plate_positions  # noqa: E402
from printyz_clicker.geometry.roller.kit import (build_kit, calibration_parts, check_layout,  # noqa: E402
                                                 compute_layout, paper_clearance)
from printyz_clicker.geometry.roller.markers import MARKERS, POSCA_PC8K, MarkerProfile  # noqa: E402
from printyz_clicker.validation.printable import check_printable  # noqa: E402

pytestmark = pytest.mark.slow


@pytest.fixture(scope="module")
def kit():
    return build_kit("posca-pc8k")


def test_pc8k_profile_uses_the_caliper_values():
    mk = MARKERS["posca-pc8k"]
    assert mk.body_d == 24.04 and mk.tip_width == 7.69
    assert mk.wheel_width == 7.69                      # the wheel is as wide as the (cut, flat) tip
    assert mk.body_len > 60
    assert "body_d" not in mk.unverified() and "neck_d" in mk.unverified()
    assert MarkerProfile.from_dict(mk.to_dict()) == mk


def test_layout_derives_everything_from_the_marker():
    L = compute_layout(POSCA_PC8K)
    assert L.r_body_bore * 2 == pytest.approx(24.04 + ROLLER.marker_clearance)
    assert L.fork_gap == pytest.approx(7.69 + 2 * ROLLER.fork_side_gap)
    assert L.window[0] < L.fork_gap                    # the tip fits between the fork arms
    # pressed on paper, the wheel's rear point is `tip_preload` inside the tip
    assert L.z_tip - (L.z_axle - L.wheel_d / 2) == pytest.approx(ROLLER.tip_preload)
    assert L.circumference == pytest.approx(math.pi * 36)
    assert L.tip_out >= 1.0
    wider = compute_layout(POSCA_PC8K.with_(body_d=30.0, tip_width=15.0))
    assert wider.fork_gap > L.fork_gap and wider.r_head > L.r_head


def test_only_the_wheel_touches_the_paper():
    clear = paper_clearance(compute_layout(POSCA_PC8K))
    assert min(clear) == 30 and max(clear) == 90
    assert all(c >= ROLLER.min_paper_clearance for c in clear.values())


def test_impossible_setups_are_reported_not_built():
    errors, _ = check_layout(compute_layout(POSCA_PC8K, wheel_d=20))
    assert any("608" in e for e in errors)                     # no room for the bearing
    errors, _ = check_layout(compute_layout(POSCA_PC8K.with_(tip_protrusion=1.0)))
    assert any("בולט" in e for e in errors)                    # tip does not reach out of the head
    assert not build_kit(POSCA_PC8K.with_(tip_protrusion=1.0)).parts


def test_every_printed_part_is_printable(kit):
    assert kit.ok
    names = [p.name for p in kit.printable_parts()]
    assert names == ["head", "handle", "cap", "wheel", "pin", "pin_clip"]
    assert check_printable(kit.printable_parts()).passed
    ghost = next(p for p in kit.parts if p.role == "ghost")
    assert not ghost.printable                          # the marker is bought, never printed
    for p in kit.printable_parts():                     # print orientation: on the bed, z >= 0
        assert p.local.vertices[:, 2].min() == pytest.approx(0, abs=1e-6)


def test_parts_do_not_collide(kit):
    S = kit.solids
    allowed = {("wheel", "marker"), ("pin", "pin_clip")}        # tip preload, press fit
    for a, b in itertools.combinations(S, 2):
        if (a, b) in allowed or (b, a) in allowed:
            continue
        assert (S[a] ^ S[b]).volume() < 1e-3, (a, b)
    # the tip presses into the wheel by the preload (a 7.69 x 4 x 0.5 mm patch, a little less on the curve)
    v = (S["wheel"] ^ S["marker"]).volume()
    full = POSCA_PC8K.tip_width * POSCA_PC8K.tip_thickness * ROLLER.tip_preload
    assert 0.6 * full < v <= full
    # at the front end of the slot the wheel is free of the tip and of the head
    front = S["wheel"].translate((0, 0, ROLLER.axle_slot))
    assert (front ^ S["marker"]).volume() < 1e-6 and (front ^ S["head"]).volume() < 1e-6


def test_marker_sits_on_its_seat_and_the_cap_presses_it(kit):
    S = kit.solids
    assert (S["marker"].translate((0, 0, 0.1)) ^ S["head"]).volume() > 0.1      # cannot go further in (45° seat)
    assert (S["marker"].translate((0, 0, -0.1)) ^ S["cap"]).volume() > 0.5      # cap floor on the back end


def test_threads_mate_with_play_and_lock_when_misaligned():
    s = ROLLER
    L = compute_layout(POSCA_PC8K)
    import manifold3d as m

    male = threads.male_thread(L.t_root, s.thread_depth, s.thread_pitch, 10.0)
    nut = m.Manifold.cylinder(11, L.r_head, L.r_head, 96) - threads.female_cut(
        L.t_root, s.thread_depth, s.thread_pitch, 11.0, s.thread_clearance, s.fit / 2)
    assert (male ^ nut).volume() < 1e-3
    for ang in (45, 200):                                # screwing: turn + advance by the pitch
        assert (male.rotate((0, 0, ang)).translate((0, 0, s.thread_pitch * ang / 360)) ^ nut).volume() < 1e-3
    assert (male.translate((0, 0, 0.1)) ^ nut).volume() < 1e-3                  # axial play
    assert (male.translate((0, 0, s.thread_pitch / 2)) ^ nut).volume() > 50      # half a pitch off: blocked


def test_wheel_holds_a_608_bearing():
    import manifold3d as m

    L = compute_layout(POSCA_PC8K)
    from printyz_clicker.geometry.roller.kit import wheel_blank

    w = wheel_blank(L)
    seat = (ROLLER.bearing_od + ROLLER.bearing_press) / 2
    bearing = m.Manifold.cylinder(ROLLER.bearing_width, ROLLER.bearing_od / 2, ROLLER.bearing_od / 2, 96)
    on_lip = bearing.translate((0, 0, -L.wheel_w / 2 + (L.wheel_w - ROLLER.bearing_width)))
    assert (w ^ on_lip).volume() < 1e-3                                         # fits the seat
    assert (w ^ on_lip.translate((0, 0, -0.2))).volume() > 1.0                  # stopped by the lip
    assert seat * 2 == pytest.approx(22.05)


def test_export_writes_bambu_and_stl(kit, tmp_path):
    out = export_kit(kit, tmp_path, "kit", previews=False)
    assert out["passed"]
    assert len(list((tmp_path / "STL").glob("*.stl"))) == 6
    with zipfile.ZipFile(tmp_path / "kit_bambu.3mf") as z:
        assert any(n.startswith("3D/Objects/") for n in z.namelist())
    pos = plate_positions([p.local for p in kit.printable_parts()])
    assert all(8 < x < 248 and 8 < y < 248 for x, y in pos)


def test_calibration_parts_are_small_and_printable():
    cal = calibration_parts("posca-pc8k")
    assert [p.name for p in cal.parts][:3] == ["cal_thread_male", "cal_thread_female", "cal_bearing_seat"]
    assert check_printable(cal.parts).passed
    vol = sum(abs(np.ptp(p.mesh.vertices, axis=0).prod()) for p in cal.parts)
    assert vol < 60_000                                   # a quick print, not the whole kit
