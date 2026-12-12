"""Symbol engine: built-in symbol library (original, print-friendly shapes) and SVG import.

Every symbol is a 2-D Sketch in a ~10 x 10 unit box centred on the origin. The lettering
pipeline scales it to the keycap's real legend area, so symbols get the same flush /
raised / engraved modes and colours as letters. UI icons are generated from the same
sketch (sketch_to_svg), so the picker shows exactly what is printed.
"""

from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

import numpy as np
from build123d import (
    Circle, Ellipse, Face, Polygon, Pos, Rectangle, RectangleRounded, Rot, Sketch, Trapezoid, Wire,
)


def _poly(*pts) -> Sketch:
    """Polygon with consistent (counter-clockwise) winding, so booleans always merge."""
    area = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]))
    if area < 0:
        pts = pts[::-1]
    return Sketch() + Polygon(*pts, align=None)


def _star_pts(n: int, r_out: float, r_in: float, start: float = 90.0):
    pts = []
    for i in range(2 * n):
        r = r_out if i % 2 == 0 else r_in
        a = math.radians(start + i * 180.0 / n)
        pts.append((r * math.cos(a), r * math.sin(a)))
    return pts


def _tri(r: float, rot: float = 90.0):
    return [(r * math.cos(math.radians(rot + k * 120)), r * math.sin(math.radians(rot + k * 120))) for k in range(3)]


def heart():
    return (Sketch() + Rot(0, 0, 45) * Rectangle(5.4, 5.4) + Pos(-1.91, 1.91) * Circle(2.7)
            + Pos(1.91, 1.91) * Circle(2.7))


def star():
    return _poly(*_star_pts(5, 5.2, 2.2))


def crown():
    body = _poly((-5, -2.0), (-5, 3.0), (-2.4, 0.6), (0, 4.2), (2.4, 0.6), (5, 3.0), (5, -2.0))
    tips = Pos(-5, 3.0) * Circle(0.85) + Pos(0, 4.2) * Circle(0.85) + Pos(5, 3.0) * Circle(0.85)
    band = Pos(0, -3.5) * RectangleRounded(10, 1.9, 0.5)
    return body + tips + band


def crown_queen():
    """Tiara: an arched band with a tall central peak, a jewel and two side peaks (one piece)."""
    arc = (Sketch() + Pos(0, -9.2) * Circle(8.6)) - Pos(0, -9.2) * Circle(7.0)
    arc = arc & (Pos(0, -1.5) * Rectangle(11.0, 5.0))
    peaks = _poly((-4.7, -2.4), (-3.7, 2.0), (-2.2, 0.7), (0, 3.6), (2.2, 0.7), (3.7, 2.0), (4.7, -2.4), (0, -0.9))
    pearls = Pos(-3.7, 2.5) * Circle(0.8) + Pos(3.7, 2.5) * Circle(0.8) + Pos(0, 4.3) * Circle(1.0)
    jewel = Pos(0, 1.2) * Rot(0, 0, 45) * Rectangle(1.4, 1.4)
    return (arc + peaks + pearls) - jewel


def moon():
    return Sketch() + Circle(5) - Pos(2.3, 1.4) * Circle(4.1)


def sun():
    s = Sketch() + Circle(2.6)
    for k in range(8):
        s += Rot(0, 0, k * 45) * Pos(0, 4.2) * RectangleRounded(1.4, 1.9, 0.5)
    return s


def bolt():
    return _poly((1.2, 5.2), (-3.4, -0.4), (-0.4, -0.4), (-1.6, -5.2), (3.4, 1.0), (0.4, 1.0), (2.2, 5.2))


def music():
    head = Pos(-1.6, -3.2) * Rot(0, 0, -20) * Ellipse(2.2, 1.6)
    stem = Pos(0.0, 0.7) * Rectangle(1.2, 8.0)
    flag = _poly((-0.6, 4.7), (3.6, 2.6), (3.6, 0.6), (-0.6, 2.4))
    return Sketch() + head + stem + flag


def paw():
    s = Sketch() + Pos(0, -1.8) * Ellipse(2.8, 2.3)
    for x, y, a in ((-3.3, 1.1, 20), (-1.2, 3.2, 5), (1.2, 3.2, -5), (3.3, 1.1, -20)):
        s += Pos(x, y) * Rot(0, 0, a) * Ellipse(1.15, 1.5)
    return s


def smile():
    face = Sketch() + Circle(5)
    eyes = Pos(-1.8, 1.6) * Circle(0.75) + Pos(1.8, 1.6) * Circle(0.75)
    band = (Sketch() + Pos(0, 0.4) * Circle(3.3)) - Pos(0, 0.4) * Circle(2.2)
    mouth = band & (Pos(0, -3.0) * Rectangle(8, 4.2))
    return face - eyes - mouth


def arrow(deg: float = 0.0):
    s = _poly((-1.4, -5), (1.4, -5), (1.4, 0.4), (4.6, 0.4), (0, 5), (-4.6, 0.4), (-1.4, 0.4))
    return Rot(0, 0, deg) * s


def gamepad():
    body = Sketch() + RectangleRounded(10.4, 6.0, 2.8)
    dpad = Pos(-2.7, 0) * (Rectangle(2.8, 0.95) + Rectangle(0.95, 2.8))
    btn = Pos(2.4, 0.7) * Circle(0.62) + Pos(3.4, -0.5) * Circle(0.62)
    return body - dpad - btn


def flame():
    outer = Sketch() + Pos(0, -1.6) * Circle(3.4) + _poly((-3.1, -0.8), (3.1, -0.8), (0.4, 5.2))
    inner = Sketch() + Pos(0, -2.4) * Circle(1.5) + _poly((-1.35, -2.0), (1.35, -2.0), (0.1, 1.2))
    return outer - inner


def leaf():
    lens = (Sketch() + Pos(-2.6, 0) * Circle(4.6)) & (Pos(2.6, 0) * Circle(4.6))
    return Rot(0, 0, 45) * lens


def gem():
    return (_poly((-5, 1.6), (-3, 4.2), (3, 4.2), (5, 1.6), (0, -4.8))
            - _poly((-2.6, 1.2), (2.6, 1.2), (0, -2.4)))


def check():
    return _poly((-5, 0.4), (-3.3, 2.1), (-1.3, 0.1), (3.6, 5.0), (5.3, 3.3), (-1.3, -3.3))


def plus():
    return Sketch() + RectangleRounded(9.4, 3.0, 0.6) + RectangleRounded(3.0, 9.4, 0.6)


def magen_david():
    t1 = _poly(*_tri(5.4, 90)) - _poly(*_tri(3.8, 90))
    t2 = _poly(*_tri(5.4, -90)) - _poly(*_tri(3.8, -90))
    return t1 + t2


def cloud():
    return (Sketch() + Pos(-2.4, -0.6) * Circle(2.4) + Pos(0.6, 1.2) * Circle(3.0) + Pos(3.2, -0.8) * Circle(2.0)
            + Pos(0.4, -1.8) * RectangleRounded(9.6, 3.0, 1.4))


def home():
    house = _poly((-5, 0.6), (0, 5.2), (5, 0.6), (3.6, 0.6), (3.6, -4.8), (-3.6, -4.8), (-3.6, 0.6))
    door = Pos(0, -2.8) * Rectangle(2.0, 4.2)
    return house - door


def infinity():
    ring = (Sketch() + Circle(2.6)) - Circle(1.35)
    return Pos(-2.3, 0) * ring + Pos(2.3, 0) * ring


def play():
    return _poly((-3.6, -4.6), (-3.6, 4.6), (4.8, 0))


def clover():
    s = Sketch()
    for x, y in ((-1.7, 1.7), (1.7, 1.7), (-1.7, -1.4), (1.7, -1.4)):
        s += Pos(x, y + 0.4) * Circle(2.1)
    s += Pos(0, 0.4) * Circle(1.4)                 # fill the tiny gap between the leaves
    s += _poly((-0.5, -2.0), (0.5, -2.0), (1.6, -5.2), (0.6, -5.2))
    return s


def snowflake():
    s = Sketch() + RectangleRounded(1.3, 10.2, 0.5)
    s += Rot(0, 0, 60) * RectangleRounded(1.3, 10.2, 0.5)
    s += Rot(0, 0, 120) * RectangleRounded(1.3, 10.2, 0.5)
    return s


def dice():
    s = Sketch() + RectangleRounded(10, 10, 2.0)
    for x, y in ((-2.7, 2.7), (2.7, -2.7), (0, 0), (2.7, 2.7), (-2.7, -2.7)):
        s -= Pos(x, y) * Circle(0.95)
    return s


def trophy():
    cup = _poly((-3.4, 4.8), (3.4, 4.8), (3.0, 1.0), (0.9, -0.8), (-0.9, -0.8), (-3.0, 1.0))
    handles = ((Sketch() + Pos(-3.4, 2.8) * Circle(1.7)) - Pos(-3.4, 2.8) * Circle(0.85)) + \
              ((Sketch() + Pos(3.4, 2.8) * Circle(1.7)) - Pos(3.4, 2.8) * Circle(0.85))
    stem = Pos(0, -2.2) * Rectangle(1.4, 3.0)
    base = Pos(0, -4.2) * RectangleRounded(6.0, 1.6, 0.5)
    return cup + handles + stem + base


def cat():
    head = Sketch() + Pos(0, -0.8) * Ellipse(4.8, 4.0)
    ears = _poly((-4.4, -0.8), (-4.2, 5.0), (-0.8, 2.2), (-1.6, -0.8)) + _poly((4.4, -0.8), (4.2, 5.0), (0.8, 2.2),
                                                                           (1.6, -0.8))
    eyes = Pos(-1.8, -0.2) * Ellipse(0.75, 1.1) + Pos(1.8, -0.2) * Ellipse(0.75, 1.1)
    nose = _poly((-0.7, -2.0), (0.7, -2.0), (0, -2.9))
    return head + ears - eyes - nose


# --- Jewish holidays (original simple silhouettes, print-friendly) ------------------------------
def chanukiah():
    """Hanukkah menorah: base, stem, arm bar, eight candles and a taller shamash, with flames."""
    sk = Sketch() + Pos(0, -4.5) * RectangleRounded(6.0, 1.1, 0.4) + Pos(0, -2.3) * Rectangle(1.0, 4.0)
    sk += Pos(0, 0.0) * RectangleRounded(10.0, 1.0, 0.4)
    xs = [-4.55, -3.4, -2.25, -1.1, 1.1, 2.25, 3.4, 4.55]
    for x in xs:
        sk += Pos(x, 1.3) * Rectangle(0.75, 2.2) + Pos(x, 2.95) * Ellipse(0.42, 0.62)
    sk += Pos(0, 1.9) * Rectangle(0.85, 3.4) + Pos(0, 4.25) * Ellipse(0.45, 0.68)
    return sk


def dreidel():
    body = Pos(0, -0.4) * RectangleRounded(6.6, 6.0, 1.0)
    handle = Pos(0, 3.7) * RectangleRounded(1.5, 3.0, 0.5)
    tip = _poly((-2.6, -3.0), (2.6, -3.0), (0, -5.4))
    nun = Pos(0.35, -0.5) * Rectangle(0.9, 3.4) + Pos(-0.5, -1.75) * Rectangle(2.6, 0.9)
    return (Sketch() + body + handle + tip) - nun


def pomegranate():
    fruit = Pos(0, -1.0) * Circle(4.1)
    crown = _poly((-1.6, 2.6), (1.6, 2.6), (2.0, 4.6), (1.0, 3.7), (0, 4.9), (-1.0, 3.7), (-2.0, 4.6))
    return Sketch() + fruit + crown


def apple():
    a = Sketch() + Pos(-1.45, -0.6) * Circle(3.3) + Pos(1.45, -0.6) * Circle(3.3) + Pos(0, -1.8) * Ellipse(3.6, 3.1)
    stem = Pos(0.2, 3.4) * Rot(0, 0, -12) * RectangleRounded(0.8, 2.4, 0.3)
    leaf = Pos(1.9, 3.6) * Rot(0, 0, 30) * Ellipse(1.6, 0.75)
    return a + stem + leaf


def hamsa():
    palm = Pos(0, -1.8) * RectangleRounded(6.4, 5.4, 2.4)
    fingers = (Pos(-1.65, 1.6) * RectangleRounded(1.5, 5.0, 0.74) + Pos(0, 2.0) * RectangleRounded(1.5, 5.8, 0.74)
               + Pos(1.65, 1.6) * RectangleRounded(1.5, 5.0, 0.74))
    thumbs = (Pos(-3.4, -0.4) * Rot(0, 0, 28) * RectangleRounded(1.5, 4.2, 0.74)
              + Pos(3.4, -0.4) * Rot(0, 0, -28) * RectangleRounded(1.5, 4.2, 0.74))
    eye = Pos(0, -2.2) * Ellipse(1.8, 1.15)
    pupil = Pos(0, -2.2) * Circle(0.42)
    return (Sketch() + palm + fingers + thumbs - eye) + pupil


def candles():
    sk = Sketch()
    for x in (-2.3, 2.3):
        sk += Pos(x, -0.6) * Rectangle(1.7, 6.0) + Pos(x, -4.3) * RectangleRounded(3.0, 1.2, 0.4)
        sk += Pos(x, 3.7) * Ellipse(0.75, 1.15)
    return sk


# ---- more holiday (Hanukkah) and everyday symbols: original drawings, thick enough to print --------
def _drop_up(x: float, y: float, s: float = 1.0) -> Sketch:
    """A candle flame: a round bottom with a pointed top."""
    return Sketch() + Pos(x, y) * Circle(0.5 * s) + _poly((x - 0.47 * s, y + 0.15 * s), (x + 0.47 * s, y + 0.15 * s),
                                                            (x, y + 1.25 * s))


def chanukiah_round():
    """Hanukkah menorah with round (U-shaped) arms, eight candles and the shamash in the middle."""
    sk = Sketch() + Pos(0, -4.6) * RectangleRounded(6.4, 1.1, 0.45) + Pos(0, -2.6) * Rectangle(1.1, 4.0)
    lower = Pos(0, -3.0) * Rectangle(12, 6.0)
    for r in (1.2, 2.35, 3.5, 4.65):
        ring = (Sketch() + Circle(r + 0.36)) - Circle(r - 0.36)
        sk += ring & lower
        for x in (-r, r):
            sk += Pos(x, 0.75) * Rectangle(0.72, 1.5) + _drop_up(x, 1.95, 0.75)
    sk += Pos(0, 0.9) * Rectangle(0.8, 3.0) + _drop_up(0, 2.85, 0.85)
    return sk


def chanukiah_oil():
    """An oil hanukkiah: a row of oil cups on a bar, the shamash raised in the middle, flames above."""
    sk = Sketch() + Pos(0, -4.5) * RectangleRounded(7.0, 1.1, 0.45) + Pos(0, -2.6) * Rectangle(1.2, 3.4)
    sk += Pos(0, -0.6) * RectangleRounded(10.2, 1.0, 0.45)
    for x in (-4.4, -3.25, -2.1, -0.95, 0.95, 2.1, 3.25, 4.4):
        cup = (Sketch() + Pos(x, 0.0) * Ellipse(0.55, 0.62)) & (Pos(x, -0.6) * Rectangle(1.4, 1.2))
        sk += cup + Pos(x, 0.0) * Rectangle(1.1, 0.35)
        sk += _drop_up(x, 0.85, 0.62)
    sk += Pos(0, 0.4) * Rectangle(0.8, 1.6) + Pos(0, 1.25) * Rectangle(1.3, 0.4) + _drop_up(0, 2.1, 0.75)
    return sk


def chanukiah_flames():
    """A classic straight-armed hanukkiah with big flames."""
    sk = Sketch() + Pos(0, -4.6) * RectangleRounded(6.0, 1.1, 0.4) + Pos(0, -2.6) * Trapezoid(1.6, 3.8, 80, 80)
    sk += Pos(0, -0.5) * RectangleRounded(10.4, 0.95, 0.4)
    for x in (-4.6, -3.45, -2.3, -1.15, 1.15, 2.3, 3.45, 4.6):
        sk += Pos(x, 0.55) * Rectangle(0.72, 1.3) + _drop_up(x, 1.7, 0.85)
    sk += Pos(0, 1.0) * Rectangle(0.8, 2.2) + _drop_up(0, 2.55, 1.0)
    return sk


def dreidel_spin():
    """A dreidel spinning (tilted, with two motion arcs)."""
    body = Rot(0, 0, -18) * Pos(0.9, 0.2) * dreidel().scale(0.82)
    arcs = Sketch()
    for r in (4.6, 5.6):
        ring = (Sketch() + Pos(0.9, -0.5) * Circle(r)) - Pos(0.9, -0.5) * Circle(r - 0.55)
        arcs += ring & (Pos(-4.0, -0.6) * Rectangle(3.0, 4.5))
    return Sketch((Sketch() + body + arcs).faces())


def dreidel_gimel():
    """A dreidel with the letter gimel."""
    body = Pos(0, -0.4) * RectangleRounded(6.6, 6.0, 1.0)
    handle = Pos(0, 3.7) * RectangleRounded(1.5, 3.0, 0.5)
    tip = _poly((-2.6, -3.0), (2.6, -3.0), (0, -5.4))
    gimel = (Pos(0.55, -0.15) * Rectangle(0.95, 3.0) + Pos(0.05, 1.15) * Rectangle(1.9, 0.9)
             + Pos(-0.45, -1.35) * Rot(0, 0, -35) * Rectangle(0.9, 2.0))
    return (Sketch() + body + handle + tip) - gimel


def sufganiya():
    """A sufganiya: a round doughnut with jam on top and powdered sugar (small holes)."""
    dome = (Sketch() + Pos(0, -1.2) * Ellipse(4.9, 3.6)) & (Pos(0, 0.0) * Rectangle(10.2, 9.0))
    jam = Pos(0, 2.5) * Circle(1.25) + _poly((-0.9, 2.2), (0.9, 2.2), (0, 0.9))
    sk = Sketch() + dome + jam
    for x, y in ((-2.6, -0.4), (-1.0, 0.6), (1.2, 0.3), (2.8, -0.7), (-0.2, -1.5), (-2.0, -2.4), (1.9, -2.3)):
        sk -= Pos(x, y) * Circle(0.38)
    return sk


def sufganiya_plate():
    """A sufganiya on a plate."""
    dough = Sketch() + Pos(0, 0.4) * Ellipse(4.0, 2.9) + Pos(0, 3.4) * Circle(1.0)
    for x, y in ((-2.0, 0.9), (-0.4, 1.6), (1.4, 1.2), (2.4, 0.0), (-1.2, -0.4), (0.8, -0.2)):
        dough -= Pos(x, y) * Circle(0.33)
    plate = Pos(0, -3.4) * Ellipse(5.0, 0.9)
    return Sketch() + dough + plate - Pos(0, -2.5) * Rectangle(11, 0.45)


def oil_jug():
    """The small jug of oil (pach shemen)."""
    body = Sketch() + Pos(0, -1.4) * Circle(3.4) + Pos(0, -4.6) * RectangleRounded(4.2, 1.0, 0.4)
    neck = Pos(0, 2.2) * Rectangle(1.8, 2.4) + Pos(0, 3.7) * RectangleRounded(3.0, 1.0, 0.4)
    handle = ((Sketch() + Pos(2.6, 1.0) * Circle(1.9)) - Pos(2.6, 1.0) * Circle(1.15)) & (Pos(4.5, 1.0) * Rectangle(4, 5))
    label = Pos(0, -1.4) * Circle(1.3)
    return (Sketch() + body + neck + handle) - label


def gelt():
    """A Hanukkah coin with a Star of David."""
    coin = (Sketch() + Circle(5.0)) - ((Sketch() + Circle(4.35)) - Circle(3.75))
    return coin - Sketch(magen_david().scale(0.58).faces())


def candle():
    """A single candle with a flame, in a holder."""
    sk = Sketch() + Pos(0, -1.0) * Rectangle(2.0, 6.0) + Pos(0, -4.3) * RectangleRounded(4.6, 1.1, 0.45)
    sk += Pos(0, 2.15) * Rectangle(0.45, 0.6)
    return sk + _drop_up(0, 2.95, 1.25)


def gift():
    """A gift box with a bow."""
    box = Sketch() + Pos(0, -2.2) * RectangleRounded(8.0, 5.4, 0.5) + Pos(0, 1.0) * RectangleRounded(9.2, 1.9, 0.5)
    box -= Pos(0, -1.0) * Rectangle(0.6, 8.0)
    bow = ((Sketch() + Pos(-1.6, 3.2) * Ellipse(1.6, 1.1)) - Pos(-1.6, 3.2) * Ellipse(0.85, 0.45))
    bow += ((Sketch() + Pos(1.6, 3.2) * Ellipse(1.6, 1.1)) - Pos(1.6, 3.2) * Ellipse(0.85, 0.45))
    return box + bow + Pos(0, 2.6) * Circle(0.7)


def cake():
    """A birthday cake with a candle."""
    sk = Sketch() + Pos(0, -3.4) * RectangleRounded(9.0, 2.6, 0.5) + Pos(0, -0.9) * RectangleRounded(6.4, 2.4, 0.5)
    sk -= Pos(0, -2.1) * Rectangle(10, 0.45)
    sk += Pos(0, 1.2) * Rectangle(0.9, 2.0)
    return sk + _drop_up(0, 2.75, 1.1)


def balloon():
    """A balloon on a string."""
    ball = Sketch() + Pos(0, 1.6) * Ellipse(3.2, 3.7) + _poly((-0.7, -2.4), (0.7, -2.4), (0, -1.6))
    string = Sketch()
    for k, (x, y) in enumerate(((0.12, -2.75), (0.3, -3.6), (0.12, -4.45))):
        string += Pos(x, y) * Rot(0, 0, 22 if k % 2 == 0 else -22) * RectangleRounded(0.6, 1.3, 0.28)
    return Sketch((ball + string).faces())


def flower():
    """A six-petal flower."""
    sk = Sketch()
    for k in range(6):
        sk += Rot(0, 0, k * 60) * Pos(0, 2.9) * Ellipse(1.6, 2.2)
    return (sk - Circle(1.6)) + Circle(1.05)


def butterfly():
    """A butterfly."""
    wings = (Sketch() + Pos(-2.4, 1.4) * Rot(0, 0, 20) * Ellipse(2.3, 2.9) + Pos(2.4, 1.4) * Rot(0, 0, -20) * Ellipse(2.3, 2.9)
             + Pos(-1.9, -2.2) * Rot(0, 0, -25) * Ellipse(1.7, 2.0) + Pos(1.9, -2.2) * Rot(0, 0, 25) * Ellipse(1.7, 2.0))
    wings -= Pos(0, 0) * Rectangle(1.6, 12)
    body = Pos(0, 0) * RectangleRounded(0.9, 7.6, 0.44)
    ant = Pos(-0.7, 4.3) * Rot(0, 0, 25) * RectangleRounded(0.45, 1.6, 0.22) + Pos(0.7, 4.3) * Rot(0, 0, -25) * RectangleRounded(0.45, 1.6, 0.22)
    return wings + body + ant


def rocket():
    """A rocket."""
    body = (Sketch() + Pos(0, 0.6) * Ellipse(2.2, 4.4)) & (Pos(0, 1.4) * Rectangle(6, 9.0))
    fins = _poly((-1.6, -0.8), (-3.4, -3.8), (-3.4, -4.4), (-0.8, -3.2)) + _poly((1.6, -0.8), (3.4, -3.8), (3.4, -4.4), (0.8, -3.2))
    fins += Pos(0, -3.4) * RectangleRounded(2.6, 1.0, 0.3)
    win = Pos(0, 1.6) * Circle(0.95)
    flame = _poly((-0.9, -4.0), (0.9, -4.0), (0, -5.4))
    return Sketch(((Sketch() + body + fins) - win + flame).faces())


def anchor():
    """An anchor."""
    ring = (Sketch() + Pos(0, 4.0) * Circle(1.1)) - Pos(0, 4.0) * Circle(0.55)
    shaft = Pos(0, 0.0) * Rectangle(0.9, 7.0) + Pos(0, 2.0) * RectangleRounded(4.6, 0.85, 0.4)
    arc = ((Sketch() + Pos(0, -0.4) * Circle(4.0)) - Pos(0, -0.4) * Circle(3.15)) & (Pos(0, -3.4) * Rectangle(10, 6))
    tips = _poly((-4.6, -0.8), (-3.0, -0.8), (-3.6, 0.6)) + _poly((4.6, -0.8), (3.0, -0.8), (3.6, 0.6))
    return Sketch() + ring + shaft + arc + tips


def coffee():
    """A cup of coffee with steam."""
    cup = Sketch() + Pos(-0.6, -1.6) * RectangleRounded(6.4, 5.2, 1.0) + Pos(-0.6, -4.5) * RectangleRounded(8.4, 0.9, 0.4)
    handle = ((Sketch() + Pos(2.8, -1.4) * Circle(1.7)) - Pos(2.8, -1.4) * Circle(0.95)) & (Pos(4.4, -1.4) * Rectangle(3.2, 4))
    steam = Sketch()
    for x in (-2.2, -0.6, 1.0):
        steam += Pos(x, 2.4) * Rot(0, 0, 12) * RectangleRounded(0.55, 1.4, 0.27) + Pos(x + 0.2, 3.7) * Rot(0, 0, -12) * RectangleRounded(0.55, 1.3, 0.27)
    return cup + handle + steam


def icecream():
    """An ice-cream cone with two scoops."""
    cone = _poly((-2.6, -0.4), (2.6, -0.4), (0, -5.3))
    for x, y in ((-0.85, -1.5), (0.85, -1.5), (0.0, -2.9)):  # waffle pattern: small diamonds
        cone -= Pos(x, y) * Rot(0, 0, 45) * Rectangle(0.75, 0.75)
    scoops = Sketch() + Pos(0, 0.6) * Circle(2.7) + Pos(0, 3.4) * Circle(2.1)
    return Sketch((cone + scoops).faces())


def rainbow():
    """A rainbow (three arcs) with a cloud."""
    sk = Sketch()
    for r in (4.9, 3.7, 2.5):
        sk += ((Sketch() + Circle(r)) - Circle(r - 0.85)) & (Pos(0, 2.5) * Rectangle(11, 5))
    return sk + Pos(-3.4, -0.3) * Ellipse(1.6, 0.95) + Pos(3.4, -0.3) * Ellipse(1.6, 0.95)


def bulb():
    """A light bulb."""
    glass = Sketch() + Pos(0, 1.2) * Circle(3.5) + _poly((-2.0, -1.4), (2.0, -1.4), (1.3, -2.6), (-1.3, -2.6))
    glass -= Pos(0, 1.2) * Circle(2.7)
    glass += Pos(0, 0.3) * Rectangle(0.55, 2.6)
    base = Pos(0, -3.2) * RectangleRounded(2.8, 0.8, 0.3) + Pos(0, -4.2) * RectangleRounded(2.4, 0.8, 0.3)
    return glass + base


SYMBOLS: dict[str, tuple[str, str, object]] = {
    # id: (Hebrew name, English name, builder)
    "heart": ("לב", "Heart", heart), "star": ("כוכב", "Star", star), "crown": ("כתר מלך", "King crown", crown),
    "crown_queen": ("כתר מלכה", "Queen crown", crown_queen),
    "magen_david": ("מגן דוד", "Star of David", magen_david), "moon": ("ירח", "Moon", moon),
    "sun": ("שמש", "Sun", sun), "bolt": ("ברק", "Lightning", bolt), "drop": ("טיפה", "Drop", flame),
    "music": ("תו", "Music", music), "paw": ("כף רגל", "Paw", paw), "cat": ("חתול", "Cat", cat),
    "smile": ("סמיילי", "Smiley", smile), "gamepad": ("שלט משחק", "Gamepad", gamepad),
    "dice": ("קובייה", "Dice", dice), "trophy": ("גביע", "Trophy", trophy), "gem": ("יהלום", "Gem", gem),
    "leaf": ("עלה", "Leaf", leaf), "clover": ("תלתן", "Clover", clover), "snowflake": ("פתית שלג", "Snowflake", snowflake),
    "cloud": ("ענן", "Cloud", cloud), "home": ("בית", "Home", home), "infinity": ("אינסוף", "Infinity", infinity),
    "check": ("וי", "Check", check), "plus": ("פלוס", "Plus", plus), "play": ("הפעלה", "Play", play),
    "arrow_up": ("חץ למעלה", "Arrow up", lambda: arrow(0)), "arrow_down": ("חץ למטה", "Arrow down", lambda: arrow(180)),
    "arrow_left": ("חץ שמאלה", "Arrow left", lambda: arrow(90)), "arrow_right": ("חץ ימינה", "Arrow right", lambda: arrow(-90)),
    "chanukiah": ("חנוכייה", "Hanukkah menorah", chanukiah), "dreidel": ("סביבון", "Dreidel", dreidel),
    "pomegranate": ("רימון", "Pomegranate", pomegranate), "apple": ("תפוח", "Apple", apple),
    "hamsa": ("חמסה", "Hamsa", hamsa), "candles": ("נרות שבת", "Shabbat candles", candles),
    "chanukiah_round": ("חנוכייה עגולה", "Round menorah", chanukiah_round),
    "chanukiah_oil": ("חנוכיית שמן", "Oil menorah", chanukiah_oil),
    "chanukiah_flames": ("חנוכייה דולקת", "Lit menorah", chanukiah_flames),
    "dreidel_spin": ("סביבון מסתובב", "Spinning dreidel", dreidel_spin),
    "dreidel_gimel": ("סביבון ג'", "Dreidel gimel", dreidel_gimel),
    "sufganiya": ("סופגנייה", "Sufganiya", sufganiya), "sufganiya_plate": ("סופגנייה בצלחת", "Sufganiya on a plate", sufganiya_plate),
    "oil_jug": ("פך שמן", "Oil jug", oil_jug), "gelt": ("מטבע חנוכה", "Hanukkah coin", gelt),
    "candle": ("נר", "Candle", candle),
    "gift": ("מתנה", "Gift", gift), "cake": ("עוגת יום הולדת", "Birthday cake", cake), "balloon": ("בלון", "Balloon", balloon),
    "flower": ("פרח", "Flower", flower), "butterfly": ("פרפר", "Butterfly", butterfly), "rocket": ("חללית", "Rocket", rocket),
    "anchor": ("עוגן", "Anchor", anchor), "coffee": ("קפה", "Coffee", coffee), "icecream": ("גלידה", "Ice cream", icecream),
    "rainbow": ("קשת", "Rainbow", rainbow), "bulb": ("נורה", "Light bulb", bulb),
}

# picker categories (ids not listed fall into "symbols")
SYMBOL_CATEGORIES: dict[str, tuple[str, list[str]]] = {
    "hanukkah": ("חנוכה", ["chanukiah", "chanukiah_round", "chanukiah_oil", "chanukiah_flames", "dreidel",
                           "dreidel_spin", "dreidel_gimel", "sufganiya", "sufganiya_plate", "oil_jug", "gelt", "candle"]),
    "holidays": ("חגים", ["candles", "pomegranate", "apple", "magen_david", "hamsa"]),
    "party": ("מסיבה ומתנות", ["gift", "cake", "balloon", "icecream", "coffee"]),
    "games": ("משחקים", ["gamepad", "dice", "trophy", "arrow_up", "arrow_down", "arrow_left", "arrow_right", "play"]),
    "nature": ("טבע", ["sun", "moon", "cloud", "rainbow", "snowflake", "leaf", "clover", "flower", "butterfly", "flame",
                       "drop", "paw", "cat"]),
    "more": ("עוד", ["rocket", "anchor", "bulb"]),
    "love": ("אהבה וכיף", ["heart", "star", "crown", "crown_queen", "smile", "music", "gem", "infinity", "home"]),
}


@lru_cache(maxsize=64)
def symbol_sketch(sid: str) -> Sketch:
    if sid not in SYMBOLS:
        raise KeyError(f"Unknown symbol {sid!r}")
    sk = SYMBOLS[sid][2]()
    if not isinstance(sk, Sketch):
        sk = Sketch(sk.faces())
    return Sketch(sk.clean().faces())


# ---------------------------------------------------------------------------------------------
def _sample_wire(w, step: float = 0.15) -> np.ndarray:
    n = max(16, int(w.length / step))
    return np.array([(p.X, p.Y) for p in w.positions([i / n for i in range(n)])])


def sketch_to_svg(sk: Sketch, color: str = "#2B2F36", size: int = 64) -> str:
    """SVG icon of a sketch (exactly the printed outline) for the UI."""
    bb = sk.bounding_box()
    span = max(bb.size.X, bb.size.Y) * 1.1
    cx, cy = bb.center().X, bb.center().Y
    d = []
    for f in sk.faces():
        for w in [f.outer_wire(), *f.inner_wires()]:
            pts = _sample_wire(w)
            pts = (pts - (cx, cy)) / span * size + size / 2
            d.append("M" + " L".join(f"{x:.2f},{size - y:.2f}" for x, y in pts) + " Z")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}">'
            f'<path fill="{color}" fill-rule="evenodd" d="{" ".join(d)}"/></svg>')


# ---------------------------------------------------------------------------------------------
class SvgImportError(ValueError):
    pass


MAX_SVG_LOOPS = 400
MAX_SVG_POINTS = 600


_SVG_XS: dict = {}


def svg_xs(path: str, normalise: bool = False):
    """The filled shapes of an SVG file as a Clipper cross-section (manifold3d), with warnings:
    (xs, warnings). In the SVG's own coordinates (y flipped) unless `normalise` (the 10-unit box, centred,
    exactly like svg_sketch). Cached per file content: this is the fast route for pictures and logos,
    no CAD geometry is made. Raises SvgImportError like svg_sketch."""
    import hashlib

    data = Path(path).read_bytes()
    key = hashlib.sha1(data).hexdigest()
    hit = _SVG_XS.get(key)
    if hit is None:
        while len(_SVG_XS) >= 64:
            _SVG_XS.pop(next(iter(_SVG_XS)))
        hit = _SVG_XS[key] = _svg_xs(path)
    xs, warnings = hit
    if not normalise:
        return xs, list(warnings)
    x0, y0, x1, y1 = xs.bounds()
    s = 10.0 / max(x1 - x0, y1 - y0)
    return xs.translate((-(x0 + x1) / 2, -(y0 + y1) / 2)).scale((s, s)), list(warnings)


def svg_sketch(path: str, normalise: bool = True) -> tuple[Sketch, list[str]]:
    """Import filled shapes from an SVG file. Returns (sketch, warnings). Raises SvgImportError
    for files that cannot become printable geometry (spec 20). normalise=False keeps the SVG's own
    coordinates (y flipped), so several files of one drawing (colour layers) stay aligned."""
    from .shape_clicker import _from_xs

    total, warnings = svg_xs(path)
    sk = _from_xs(total)
    if sk is None:
        raise SvgImportError("הצורות בקובץ מבטלות זו את זו. / shapes cancel out.")
    if not normalise:
        return sk, warnings
    bb = sk.bounding_box()
    s = 10.0 / max(bb.size.X, bb.size.Y)           # normalise into the 10-unit box
    sk = Sketch(sk.scale(s).faces())
    bb = sk.bounding_box()
    sk = Sketch((Pos(-bb.center().X, -bb.center().Y) * sk).faces())
    tiny = [f for f in sk.faces() if f.area < 0.6]
    if tiny:
        warnings.append(f"{len(tiny)} חלקים קטנים מאוד — ייתכן שלא יודפסו. / {len(tiny)} tiny parts may not print.")
    return sk, warnings


def _svg_xs(path: str):
    import re

    from matplotlib.path import Path as MPath
    from svgpathtools import Document

    warnings: list[str] = []
    try:
        doc = Document(str(path))
        flat = doc.paths()                     # every shape, with its own and its groups' transforms applied
    except Exception as e:  # noqa: BLE001
        raise SvgImportError(f"קובץ SVG לא תקין: {e} / invalid SVG") from e
    parent = {c: p for p in doc.tree.iter() for c in p}

    def fill_of(el) -> str:                    # the fill that applies, inherited from the groups above
        while el is not None:
            m = re.search(r"fill\s*:\s*([^;]+)", el.get("style", ""))
            f = m.group(1).strip() if m else el.get("fill")
            if f is not None:
                return f.strip().lower()
            el = parent.get(el)
        return "#000000"

    import manifold3d as m

    def rule_of(el) -> str:                    # fill-rule, inherited like fill
        while el is not None:
            mm = re.search(r"fill-rule\s*:\s*([^;]+)", el.get("style", ""))
            r = mm.group(1).strip() if mm else el.get("fill-rule")
            if r is not None:
                return r.strip().lower()
            el = parent.get(el)
        return "nonzero"

    # every path is filled by its own rule (nonzero / evenodd); the paths are then united: shapes on top
    # of each other (a shadow under the letters, layered logos) simply add up
    # detail in proportion to the drawing: a traced logo has hundreds of points per contour; far fewer
    # are needed for a result that is identical in print (the deviation is a hundredth of the size)
    try:
        boxes = [p.bbox() for p in flat]
        size = max(max(b[1] for b in boxes) - min(b[0] for b in boxes), max(b[3] for b in boxes) - min(b[2] for b in boxes))
    except Exception:  # noqa: BLE001
        size = 100.0
    step = max(size / 900.0, 1e-6)
    total, n_loops = None, 0
    for p in flat:
        el = getattr(p, "element", None)
        if fill_of(el) in ("none", "transparent"):
            warnings.append("נמצא קו ללא מילוי (stroke) — הוא לא יודפס. המר אותו לצורה ב־Illustrator. / "
                            "stroke-only path ignored (convert strokes to outlines).")
            continue
        loops = []
        for sub in p.continuous_subpaths():
            if len(sub) == 0:
                continue
            if abs(sub.start - sub.end) > 1e-3 * max(1.0, sub.length()):
                warnings.append("נמצא מסלול פתוח — נסגר אוטומטית. / open path closed automatically.")
            n_loops += 1
            if n_loops > MAX_SVG_LOOPS:
                raise SvgImportError("קובץ ה־SVG מורכב מדי. / SVG has too many shapes.")
            n = max(12, min(MAX_SVG_POINTS, int(sub.length() / step)))  # bounded work per contour
            pts = np.array([sub.point(t) for t in np.linspace(0, 1, n, endpoint=False)])
            loops.append(np.stack([pts.real, -pts.imag], 1).tolist())  # SVG y points down
        if not loops:
            continue
        rule = m.FillRule.EvenOdd if rule_of(el) == "evenodd" else m.FillRule.NonZero
        xs = m.CrossSection(loops, rule)
        total = xs if total is None else total + xs
    if total is None or total.is_empty():
        raise SvgImportError("לא נמצאו צורות מלאות בקובץ. / no filled shapes found.")
    total = total.simplify(size * 0.0004)
    if total.is_empty() or total.area() <= 0:
        raise SvgImportError("הצורות בקובץ מבטלות זו את זו. / shapes cancel out.")
    return total, warnings


def svg_cache_key(path: str) -> tuple[str, float]:
    p = Path(path)
    return str(p), p.stat().st_mtime if p.exists() else 0.0


# ---------------------------------------------------------------------------------------------
class SymbolLibrary:
    """Which built-in symbols customers may use (developer setting, stored as JSON)."""

    def __init__(self, path: Path | None = None):
        import json

        self.path = path
        self.hidden: set[str] = set()
        if path and path.exists():
            try:
                self.hidden = set(json.loads(path.read_text("utf-8")).get("hidden", []))
            except Exception:  # noqa: BLE001 - a broken settings file must not block the app
                self.hidden = set()

    def visible(self, sid: str) -> bool:
        return sid not in self.hidden

    def set_visible(self, sid: str, on: bool) -> None:
        import json

        (self.hidden.discard if on else self.hidden.add)(sid)
        if self.path:
            self.path.write_text(json.dumps({"hidden": sorted(self.hidden)}, indent=1), "utf-8")
