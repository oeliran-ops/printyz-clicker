"""Shape clicker ("קליקר צורה"): one button in a chosen shape. Server logic lives in printyz_web.shape."""

from __future__ import annotations

from . import Generator, register


def label(sm: dict) -> str:
    under = f" · בתחתית: “{sm['bottom_text']}”" if sm.get("bottom_text") else ""
    return f"קליקר צורה {sm.get('shape', '')} {sm.get('size', 0):g} מ״מ — “{sm.get('text', '')}”{under}"


def make_order_file(design: dict, ctx: dict, customer: dict, path: str) -> dict:
    from .. import shape

    design = dict(design or {}) | {"_features": ctx.get("features") or {}}    # never from the browser
    return shape.make_order_file(design, ctx["policy"], ctx["pricing"], ctx.get("icons") or [], customer, path)


def build_from_project(project_d: dict):
    from .. import shape

    return shape.build_from_project(project_d)


GENERATOR = register(Generator(
    id="shape", name="קליקר צורה", path="/clicker/shape", nav=("עיצוב קליקר", "/clicker"),
    label=label, color_labels=(("body", "גוף"), ("cap", "משטח"), ("legend", "עיצוב")),
    make_order_file=make_order_file, build_from_project=build_from_project,
))
