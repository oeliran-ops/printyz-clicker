"""Shape clicker ("קליקר צורה") for the website: browser input -> ShapeSpec, price by size band,
preview meshes and the order file. Runs in the geometry process pool like engine.py; everything from
the browser is checked against the shop policy and the size / SVG limits."""

from __future__ import annotations

import json
import re
import tempfile
import zipfile
from pathlib import Path

from printyz_clicker.config.customer_policy import CustomerPolicy

from .engine import _mesh_payload, fonts

DEFAULT_BANDS = [[35, 15.0], [50, 20.0], [65, 25.0], [70, 30.0]]    # [up to size mm, price ILS]; keychain included
CONTENTS = ("icon", "text", "svg", "none")
MAX_SVG_BYTES = 200_000
EXPLODE_NOTE = "התצוגה המפורקת מרימה את המשטח מעל הגוף רק לצורך ההמחשה."


def bands(pricing_d: dict | None) -> list[list[float]]:
    """Price bands from the admin settings (sorted, sane) or the defaults."""
    out = []
    for b in (pricing_d or {}).get("shape_bands") or DEFAULT_BANDS:
        try:
            out.append([max(20.0, min(70.0, float(b[0]))), max(0.0, float(b[1]))])
        except (TypeError, ValueError, IndexError):
            continue
    return sorted(out) or [list(b) for b in DEFAULT_BANDS]


def shape_price(size: float, pricing_d: dict | None) -> tuple[float, list[tuple[str, float]]]:
    bs = bands(pricing_d)
    lo = 20
    for top, amount in bs:
        if size <= top + 1e-6:
            return amount, [(f"קליקר צורה {lo:g}–{top:g} מ״מ (כולל מחזיק)", amount)]
        lo = top + 1
    top, amount = bs[-1]
    return amount, [(f"קליקר צורה עד {top:g} מ״מ (כולל מחזיק)", amount)]


def clean_svg(text: str) -> str:
    """Accept only a plain SVG document: bounded size, no DOCTYPE / entities / scripts."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("קובץ SVG ריק.")
    if len(text.encode()) > MAX_SVG_BYTES:
        raise ValueError("קובץ ה־SVG גדול מדי (עד 200KB).")
    low = text.lower()
    if "<svg" not in low:
        raise ValueError("זה לא קובץ SVG.")
    if re.search(r"<!doctype|<!entity|<script|<foreignobject|xlink:href\s*=\s*[\"']?(?!#)", low):
        raise ValueError("קובץ ה־SVG מכיל רכיבים שאינם נתמכים.")
    return text


def library_icons(lib: list[dict]) -> dict[str, dict]:
    """Owner-uploaded icons: {"custom:<id>": {name, category, svg}}."""
    return {f"custom:{i['id']}": i for i in lib or [] if i.get("id") and i.get("svg")}


def sanitize(data: dict, policy: CustomerPolicy, lib: list[dict]):
    """(ShapeSpec, svg text or "", errors)."""
    from printyz_clicker.geometry.shape_clicker import MAX_SIZE, MIN_SIZE, SHAPES, ShapeSpec
    from printyz_clicker.geometry.symbols import SYMBOLS

    errors: list[str] = []
    spec = ShapeSpec()
    shape = str(data.get("shape", "circle"))
    spec.shape = shape if shape in SHAPES or shape == "outline" else "circle"
    try:
        spec.size = round(max(MIN_SIZE, min(MAX_SIZE, float(data.get("size", 35)))), 1)
    except (TypeError, ValueError):
        spec.size = 35.0
    content = str(data.get("content", "icon"))
    spec.content = content if content in CONTENTS else "icon"

    def num(k, lo, hi, default):
        try:
            return max(lo, min(hi, float(data.get(k, default))))
        except (TypeError, ValueError):
            return default

    spec.scale_pct = num("scale_pct", 20, 100, 70)
    spec.offset_x, spec.offset_y = num("offset_x", -35, 35, 0), num("offset_y", -35, 35, 0)
    spec.rotation = num("rotation", -180, 180, 0)
    svg = ""
    custom = library_icons(lib)
    if spec.content == "icon":
        icon = str(data.get("icon", "star"))
        if icon in custom:
            spec.content, svg = "svg", custom[icon]["svg"]
            spec.icon = icon
        elif icon in SYMBOLS and policy.symbols_allowed:
            spec.icon = icon
        else:
            spec.icon = "star"
    elif spec.content == "text":
        lines = [ln.strip()[:20] for ln in str(data.get("text", "")).splitlines() if ln.strip()][:3]
        spec.text = "\n".join(lines)
        if not spec.text:
            errors.append("הקלידו טקסט.")
        allowed = policy.fonts or [f.id for f in fonts().customer_fonts()]
        fid = data.get("font") if data.get("font") in allowed else (allowed[0] if allowed else "gf:rubik-700")
        f = fonts().fonts.get(fid)
        spec.font_path = str(f.path) if f else ""
        spec.icon = fid                          # remembered for the order summary
    elif spec.content == "svg":
        try:
            svg = clean_svg(data.get("svg", ""))
        except ValueError as e:
            errors.append(str(e))
    if spec.shape == "outline" and spec.content == "none":
        spec.shape = "circle"
    from printyz_clicker.geometry.shape_clicker import effective_size

    spec.size = effective_size(spec)          # each shape has a minimum size that holds the switch
    cols = data.get("colors") or {}
    pick = lambda k, d: cols.get(k) if policy.color_allowed(cols.get(k, "")) else d  # noqa: E731
    spec.plate_color = pick("plate", policy.default_cap)
    spec.content_color = pick("content", policy.default_legend)
    spec.body_color = pick("body", policy.default_body)
    kc = data.get("keychain") or {}
    spec.keychain = bool(kc.get("enabled", True)) and policy.keychain
    spec.keychain_side = kc.get("side") if kc.get("side") in ("top", "bottom", "left", "right") else "top"
    return spec, svg, errors


def _build(spec, svg: str, switches: bool = False):
    from printyz_clicker.geometry.shape_clicker import build_shape_clicker

    if svg:
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "content.svg"
            f.write_text(svg, encoding="utf-8")
            spec.svg_path = str(f)
            try:
                return build_shape_clicker(spec, fonts(), switches=switches)
            except Exception as e:  # noqa: BLE001 - SvgImportError and OCC failures on odd files
                return _Failed(str(e).split(" / ")[0])
    return build_shape_clicker(spec, fonts(), switches=switches)


class _Failed:
    def __init__(self, msg: str):
        self.parts, self.errors, self.warnings = [], [msg], []


def preview(data: dict, policy_d: dict, pricing_d: dict, lib: list[dict]) -> dict:
    from printyz_clicker.validation.checks import validate

    policy = CustomerPolicy.from_dict(policy_d)
    spec, svg, errors = sanitize(data, policy, lib)
    total, lines = shape_price(spec.size, pricing_d)
    out = {"errors": errors, "warnings": [], "price": total, "price_lines": lines, "parts": [], "size": spec.size}
    if errors:
        return out
    res = _build(spec, svg, switches=bool(data.get("show_switch")))
    if res.errors or not res.parts:
        out["errors"] = [e.split(" / ")[0] for e in res.errors] or ["לא ניתן לבנות את הקליקר."]
        return out
    rep = validate(res, mesh_checks=False)
    out["errors"] = [c.detail for c in rep.errors]
    out["warnings"] = sorted({w.split(" / ")[0] for w in res.warnings + spec.warnings})[:4]
    out["parts"] = [_mesh_payload(pt) for pt in res.parts]
    return out


def project_dict(spec, svg: str) -> dict:
    """What an order stores to rebuild the exact clicker later (Bambu export, admin)."""
    d = {k: getattr(spec, k) for k in ("shape", "size", "content", "icon", "text", "scale_pct", "offset_x",
                                       "offset_y", "rotation", "plate_color", "content_color", "body_color",
                                       "keychain", "keychain_side")}
    font_id = spec.icon if spec.content == "text" else ""
    return {"product": "shape", "spec": d, "font": font_id, "svg": svg}


def spec_from_project(project_d: dict):
    from printyz_clicker.geometry.shape_clicker import ShapeSpec

    spec = ShapeSpec(**project_d["spec"])
    if project_d.get("font"):
        f = fonts().fonts.get(project_d["font"])
        spec.font_path = str(f.path) if f else ""
    return spec, project_d.get("svg", "")


def summary(spec, policy: CustomerPolicy, lib: list[dict]) -> dict:
    from printyz_clicker.geometry.shape_clicker import SHAPES
    from printyz_clicker.geometry.symbols import SYMBOLS

    shape_name = "מתאר העיצוב" if spec.shape == "outline" else SHAPES[spec.shape][0]
    if spec.content == "text":
        what = spec.text.replace("\n", " / ")
    elif spec.icon in library_icons(lib):
        what = library_icons(lib)[spec.icon].get("name", "אייקון")
    elif spec.content == "icon":
        what = SYMBOLS.get(spec.icon, ("אייקון",))[0]
    elif spec.content == "svg":
        what = "SVG של הלקוח"
    else:
        what = "ללא עיצוב"
    return {"product": "shape", "text": what, "shape": shape_name, "size": spec.size, "content": spec.content,
            "key_count": 1, "keychain": spec.keychain,
            "colors": {"body": policy.color_name(spec.body_color), "cap": policy.color_name(spec.plate_color),
                       "legend": policy.color_name(spec.content_color)}}


def make_order_file(data: dict, policy_d: dict, pricing_d: dict, lib: list[dict], customer: dict, path: str) -> dict:
    from printyz_clicker.render.preview import render
    from printyz_clicker.validation.checks import validate

    policy = CustomerPolicy.from_dict(policy_d)
    spec, svg, errors = sanitize(data, policy, lib)
    if errors:
        return {"errors": errors}
    res = _build(spec, svg)
    if res.errors or not res.parts:
        return {"errors": [e.split(" / ")[0] for e in res.errors] or ["לא ניתן לבנות את הקליקר."]}
    rep = validate(res, mesh_checks=False)
    if rep.errors:
        return {"errors": [c.detail for c in rep.errors]}
    total, lines = shape_price(spec.size, pricing_d)
    proj, summ = project_dict(spec, svg), summary(spec, policy, lib)
    summ["customer"] = customer
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("shape.printyz.json", json.dumps(proj, ensure_ascii=False, indent=2))
        z.writestr("summary.json", json.dumps(summ, ensure_ascii=False, indent=2))
        if svg:
            z.writestr("content.svg", svg)
        with tempfile.TemporaryDirectory() as td:
            for view in ("iso", "top"):
                f = Path(td) / f"preview_{view}.png"
                render(res, f, view, size=(900, 600))
                z.write(f, f.name)
    summ.pop("customer")
    return {"errors": [], "project": proj, "summary": summ, "price": total, "price_lines": lines}


def build_from_project(project_d: dict):
    spec, svg = spec_from_project(project_d)
    return _build(spec, svg)


def svg_thumb(svg: str) -> str:
    """Check an owner-uploaded SVG becomes printable geometry; return a clean preview SVG of it
    (the page never shows the uploaded file itself)."""
    from printyz_clicker.geometry.symbols import sketch_to_svg, svg_sketch

    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "icon.svg"
        f.write_text(svg, encoding="utf-8")
        try:
            sk, _ = svg_sketch(str(f))
        except Exception as e:  # noqa: BLE001
            raise ValueError(str(e).split(" / ")[0]) from e
    if not sk.faces():
        raise ValueError("לא נמצאו צורות מלאות בקובץ.")
    return sketch_to_svg(sk)
