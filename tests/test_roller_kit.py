"""Roller stamp kit around a bought marker (Posca PC-8K): real geometry, real fits.

Each mechanical promise is checked on the actual solids: the threads mate, the rear cap presses the
marker so the tip presses the wheel by the preload, the marker can still go a little further in before
its seat stops it, the axle screw is threaded into the hub and locked by a nut, the wheel is a honeycomb
hub with a separately printed sleeve keyed onto it (the sleeve carries the design), only the wheel
touches the paper, and every printed part is a closed, single, printable body."""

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
    assert (mk.body_d, mk.collar_d, mk.neck_d, mk.tip_width, mk.tip_thickness) == (24.04, 20.27, 12.48, 8.00, 6.90)
    assert mk.wheel_width == 8.00                      # the wheel is as wide as the (cut, flat) tip
    assert mk.body_len > 60
    assert not {"body_d", "collar_d", "neck_d", "tip_width", "tip_thickness"} & set(mk.unverified())
    assert "neck_len" in mk.unverified()
    assert MarkerProfile.from_dict(mk.to_dict()) == mk


def test_layout_derives_everything_from_the_marker():
    L = compute_layout(POSCA_PC8K)
    assert L.r_body_bore * 2 == pytest.approx(24.04 + ROLLER.marker_clearance)
    assert L.fork_gap == pytest.approx(8.00 + 2 * ROLLER.fork_side_gap)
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
    assert any("קטן מדי" in e for e in errors)                 # no room for the hub
    errors, _ = check_layout(compute_layout(POSCA_PC8K.with_(tip_protrusion=1.0)))
    assert any("בולט" in e for e in errors)                    # tip does not reach out of the head
    assert not build_kit(POSCA_PC8K.with_(tip_protrusion=1.0)).parts


def test_every_printed_part_is_printable(kit):
    assert kit.ok
    names = [p.name for p in kit.printable_parts()]
    assert names == ["head", "handle", "cap", "hub", "sleeve", "screw", "nut"]
    assert all(v.volume() > 100 for v in kit.solids.values())     # no part ever comes out empty
    assert check_printable(kit.printable_parts()).passed
    ghost = next(p for p in kit.parts if p.role == "ghost")
    assert not ghost.printable                          # the marker is bought, never printed
    for p in kit.printable_parts():                     # print orientation: on the bed, z >= 0
        assert p.local.vertices[:, 2].min() == pytest.approx(0, abs=1e-6)


def test_parts_do_not_collide(kit):
    S = kit.solids
    allowed = {("sleeve", "marker")}                            # tip preload
    for a, b in itertools.combinations(S, 2):
        if (a, b) in allowed or (b, a) in allowed:
            continue
        assert (S[a] ^ S[b]).volume() < 1e-3, (a, b)
    # the tip presses into the wheel by the preload (tip width x thickness x 0.5 mm, a little less on the curve)
    v = (S["sleeve"] ^ S["marker"]).volume()
    full = POSCA_PC8K.tip_width * POSCA_PC8K.tip_thickness * ROLLER.tip_preload
    assert 0.6 * full < v <= full
    # the wheel turns free: hub, sleeve, screw and nut touch nothing of the fork / head
    for part in ("hub", "sleeve", "screw", "nut"):
        assert (S[part] ^ S["head"]).volume() < 1e-6, part


def test_screw_is_threaded_into_the_hub_and_locked_by_the_nut(kit):
    """The hub's thread and the screw are in phase as assembled (no overlap), but the thread really
    engages (half a pitch off they collide); the nut is in phase with the lock thread and jams on the
    screw's step, not on the fork, so the wheel + screw still turn."""
    import manifold3d as m

    from printyz_clicker.geometry.roller.kit import _lock_z, hub, lock_nut, screw

    L = kit.layout
    h, sc, nut = hub(L), screw(L), lock_nut(L)
    assert (h ^ sc).volume() < 1e-3 and (nut ^ sc).volume() < 1e-3
    assert (h ^ sc.translate((0, 0, ROLLER.axle_pitch / 2))).volume() > 5       # engaged
    assert (nut ^ sc.translate((0, 0, ROLLER.lock_pitch / 2))).volume() > 1
    # the nut's face is lock_gap from the -x arm's outer face: it cannot clamp the fork
    step, _ = _lock_z(L)
    assert -L.fork_gap / 2 - ROLLER.fork_arm - step == pytest.approx(ROLLER.lock_gap)
    # the thin tip passes the hub's thread (assembly: the screw goes in from the head's side)
    tip = m.Manifold.cylinder(40, ROLLER.axle_tip_d / 2, ROLLER.axle_tip_d / 2, 96).translate((0, 0, -20))
    assert (h ^ tip).volume() < 1e-6
    # tight thread: little radial play
    assert ROLLER.axle_thread_fit <= 0.1


def test_rear_cap_sets_the_pressure_with_room_both_ways(kit):
    S, L = kit.solids, kit.layout
    assert (S["marker"].translate((0, 0, -0.1)) ^ S["cap"]).volume() > 0.5      # cap floor on the back end
    # the marker can go marker_travel further in (shorter or worn tip) before the 45 deg seat stops it
    travel = ROLLER.marker_travel
    assert (S["marker"].translate((0, 0, travel - 0.1)) ^ S["head"]).volume() < 1e-3
    assert (S["marker"].translate((0, 0, travel + 0.1)) ^ S["head"]).volume() > 0.1
    # the cap can be tightened cap_adjust further before its rim meets the handle's grip shoulder
    assert (L.z_handle_rear + L.thread_len) - L.z_cap_open == pytest.approx(ROLLER.cap_adjust)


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


def test_sleeve_is_pressed_and_keyed_on_the_hub():
    from printyz_clicker.geometry.roller.kit import hub, hub_radii, sleeve_blank

    L = compute_layout(POSCA_PC8K)
    h, sl = hub(L), sleeve_blank(L)
    assert (h ^ sl).volume() < 1e-3                                   # goes on, no play (press fit)
    assert ROLLER.sleeve_fit <= 0.0 and ROLLER.sleeve_key_fit <= 0.05  # not loose (0.15 was)
    assert (h ^ sl.rotate((0, 0, 12))).volume() > 1.0                 # the lugs stop it turning
    r = hub_radii(L)
    assert r["face"] - r["core"] == pytest.approx(ROLLER.relief)      # room for the design's relief
    # honeycomb: much lighter than a solid disc, still one piece
    solid = math.pi * (r["rim_out"] ** 2 - r["bore"] ** 2) * L.wheel_w
    assert h.volume() < 0.8 * solid and len(h.decompose()) == 1


def test_export_writes_bambu_and_stl(kit, tmp_path):
    out = export_kit(kit, tmp_path, "kit", previews=False)
    assert out["passed"]
    assert len(list((tmp_path / "STL").glob("*.stl"))) == 7
    with zipfile.ZipFile(tmp_path / "kit_bambu.3mf") as z:
        assert any(n.startswith("3D/Objects/") for n in z.namelist())
    pos = plate_positions([p.local for p in kit.printable_parts()])
    assert all(8 < x < 248 and 8 < y < 248 for x, y in pos)


def test_calibration_parts_are_small_and_printable():
    cal = calibration_parts("posca-pc8k")
    assert [p.name for p in cal.parts][:4] == ["cal_thread_male", "cal_thread_female", "cal_hub", "cal_sleeve"]
    assert check_printable(cal.parts).passed
    vol = sum(abs(np.ptp(p.mesh.vertices, axis=0).prod()) for p in cal.parts)
    assert vol < 60_000                                   # a quick print, not the whole kit


@pytest.mark.parametrize("which", ["kit", "calibration"])
def test_every_part_stands_on_the_plate(which):
    """Nothing starts in the air: the first layer of every part (as it lies on the plate) carries
    nearly all of what is right above it (45 deg lead-ins / chamfers allowed). A hub boss sticking out of
    both faces once left the hub's rim 0.2 mm above the plate."""
    res = build_kit("posca-pc8k") if which == "kit" else calibration_parts("posca-pc8k")
    assert res.print_solids
    for name, man in res.print_solids.items():
        assert man.bounding_box()[2] == pytest.approx(0, abs=1e-6), name
        first, above = man.slice(0.05).area(), man.slice(0.4).area()
        assert first >= 0.8 * above, (name, first, above)
