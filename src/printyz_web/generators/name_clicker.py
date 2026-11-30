"""Name clicker ("קליקר שם"): one key per letter. Server logic lives in printyz_web.engine."""

from __future__ import annotations

from . import Generator, register


def label(sm: dict) -> str:
    return f"קליקר “{sm.get('text', '')}” · {sm.get('key_count', '')} מקשים"


def make_order_file(design: dict, ctx: dict, customer: dict, path: str) -> dict:
    from .. import engine

    return engine.make_order_file(design, ctx["policy"], ctx["pricing"], customer, path)


def build_from_project(project_d: dict):
    from printyz_clicker.geometry.builder import build_project
    from printyz_clicker.model.project import Project

    from ..engine import fonts

    return build_project(Project.from_dict(project_d), fonts(), include_switches=False)


GENERATOR = register(Generator(
    id="name", name="קליקר שם", path="/clicker/name", nav=("עיצוב קליקר", "/clicker"),
    label=label, color_labels=(("body", "גוף"), ("cap", "כובעים"), ("legend", "אותיות")),
    make_order_file=make_order_file, build_from_project=build_from_project, studio_editable=True,
))
