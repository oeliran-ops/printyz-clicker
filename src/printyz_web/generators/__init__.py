"""Registry of the website's generators (configurators): one entry per product the customer designs.

Everything that differs between generators - how an order is built, how it is described, which colours
it has, how its print file is made - is looked up here by the product id saved in the order
(``summary["product"]``), so the order flow, emails, admin and tracking pages stay shared.
Adding a generator: see docs/GENERATORS.md.

The functions that build geometry run in the geometry process pool, so they are plain module-level
functions (picklable) that receive everything they need in `ctx`:
``{"policy": dict, "pricing": dict, "icons": list, "features": dict}``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

DEFAULT_PRODUCT = "name"            # orders saved before products had an id are name clickers


@dataclass(frozen=True)
class Generator:
    id: str                                  # saved in every order: summary["product"]
    name: str                                # Hebrew name, e.g. "קליקר צורה"
    path: str                                # the designer page
    nav: tuple[str, str]                     # (menu label, menu link); generators may share one entry
    label: Callable[[dict], str]             # order summary -> one readable line
    color_labels: tuple[tuple[str, str], ...]  # (summary colour key, Hebrew label)
    make_order_file: Callable[..., dict]     # (design, ctx, customer, path) -> {errors, project, summary, price...}
    build_from_project: Callable[[dict], object]   # saved project -> result with .parts / .errors
    studio_editable: bool = False            # the desktop studio can open its .printyz-order file
    enabled: Callable[[object], bool] = field(default=lambda db: True)   # shown to customers


_REGISTRY: dict[str, Generator] = {}


def register(gen: Generator) -> Generator:
    _REGISTRY[gen.id] = gen
    return gen


def _load() -> None:
    if not _REGISTRY:
        from . import name_clicker, shape_clicker  # noqa: F401  (they register themselves)


def all_generators() -> list[Generator]:
    _load()
    return list(_REGISTRY.values())


def get(product_id: str | None) -> Generator:
    _load()
    return _REGISTRY.get(product_id or DEFAULT_PRODUCT) or _REGISTRY[DEFAULT_PRODUCT]


def for_order(o: dict) -> Generator:
    """The generator of a saved order (old orders without a product id are name clickers)."""
    return get((o.get("summary") or {}).get("product"))


def nav_items(db) -> list[tuple[str, str]]:
    """Menu entries of the enabled generators, in registration order, without duplicates."""
    out: list[tuple[str, str]] = []
    for g in all_generators():
        if g.enabled(db) and g.nav not in out:
            out.append(g.nav)
    return out


def designer_paths(db=None) -> list[str]:
    """Path prefixes of the designer pages (visit statistics: 'entered a generator')."""
    return sorted({g.nav[1] for g in all_generators()} | {g.path for g in all_generators()})


# ---- pool entry points (module level: picklable for the process pool) -----------------------------
def make_order_file(product_id: str | None, design: dict, ctx: dict, customer: dict, path: str) -> dict:
    return get(product_id).make_order_file(design, ctx, customer, path)


def build_from_project(project_d: dict):
    return get(project_d.get("product")).build_from_project(project_d)
