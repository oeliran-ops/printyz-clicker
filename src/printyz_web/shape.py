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

from .engine import _mesh_payload, customer_errors, fonts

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


# fonts that look almost the same as another one in the list are left out of the shape clicker, so the
# customer chooses between styles that really differ (the name clicker keeps the owner's full list)
SIMILAR_FONTS = {"Heebo": "Rubik", "Assistant": "Rubik", "IBM Plex Sans Hebrew": "Rubik", "Noto Sans Hebrew": "Rubik"}


def shape_fonts(policy: CustomerPolicy) -> list[str]:
    reg = fonts()
    allowed = policy.fonts or [f.id for f in reg.customer_fonts()]
    fams = {reg.fonts[i].family for i in allowed if i in reg.fonts}
    return [i for i in allowed if i in reg.fonts and SIMILAR_FONTS.get(reg.fonts[i].family) not in fams]


MAX_EMBEDDED_PX = 900          # embedded pictures are traced at up to this many pixels across


def _decode_data_image(href: str):
    """PIL image from a data: URI (PNG / JPEG / WEBP only), or None."""
    import base64
    import io

    from PIL import Image

    m = re.match(r"data:image/(png|jpe?g|webp);base64,(.+)", (href or "").strip(), re.S)
    if not m:
        return None
    Image.MAX_IMAGE_PIXELS = 20_000_000
    try:
        img = Image.open(io.BytesIO(base64.b64decode(m.group(2))))
        img.load()
        return img
    except Exception:  # noqa: BLE001
        return None


def _vectorise_images(root) -> int:
    """Replace every drawn <image> by a traced <path> in the same place and its own colour. When the
    picture is shown through a <mask> (design programs do this for icons and frames), the mask's
    brightness decides what is visible, as in the browser; otherwise transparency, or the corner colour
    as background. The result is ordinary drawing, so it is checked and printed like the rest."""
    import numpy as np

    href_keys = ("{http://www.w3.org/1999/xlink}href", "href")
    by_id = {el.get("id"): el for el in root.iter() if el.get("id")}
    parent = {c: p for p in root.iter() for c in p}
    hidden = {"mask", "clipPath", "defs", "pattern", "symbol"}

    def inside_hidden(el):
        while el is not None:
            if el.tag.rsplit("}", 1)[-1] in hidden:
                return True
            el = parent.get(el)
        return False

    def mask_for(el):
        while el is not None:
            ref = re.match(r"url\(#([^)]+)\)", el.get("mask", ""))
            if ref and ref.group(1) in by_id:
                return by_id[ref.group(1)]
            el = parent.get(el)
        return None

    skipped = 0
    for el in [e for e in root.iter() if e.tag.rsplit("}", 1)[-1] == "image" and not inside_hidden(e)]:
        img = _decode_data_image(next((el.get(k) for k in href_keys if el.get(k)), ""))
        if img is None:
            skipped += 1                       # a linked / unreadable picture: left out, the customer is told
            continue
        w0, h0 = img.size
        k = min(1.0, MAX_EMBEDDED_PX / max(w0, h0))
        rgba = np.asarray(img.convert("RGBA").resize((max(1, round(w0 * k)), max(1, round(h0 * k))))).astype(np.int16)
        ink = None
        mk = mask_for(parent.get(el))
        if mk is not None:                     # visible where the mask picture is bright
            mimg_el = next((e for e in mk.iter() if e.tag.rsplit("}", 1)[-1] == "image"), None)
            mimg = _decode_data_image(next((mimg_el.get(k2) for k2 in href_keys if mimg_el is not None and mimg_el.get(k2)), ""))
            if mimg is not None:
                lum = np.asarray(mimg.convert("L").resize((rgba.shape[1], rgba.shape[0]))).astype(np.int16)
                ink = lum > 127
        if ink is None:
            alpha = rgba[..., 3]
            if (alpha < 200).mean() > 0.02:
                ink = alpha >= 128
            else:
                rgb = rgba[..., :3]
                corners = np.concatenate([rgb[:3, :3].reshape(-1, 3), rgb[:3, -3:].reshape(-1, 3),
                                          rgb[-3:, :3].reshape(-1, 3), rgb[-3:, -3:].reshape(-1, 3)])
                ink = np.abs(rgb - np.median(corners, axis=0)).sum(axis=2) > 90
        if ink.mean() < 0.0005:
            parent[el].remove(el)
            continue
        colour = np.median(rgba[..., :3][ink], axis=0).astype(int)
        d = trace_mask(ink, simplify=0.5, min_area=2.0)
        if not d:
            parent[el].remove(el)
            continue
        try:
            x, y = float(el.get("x", 0) or 0), float(el.get("y", 0) or 0)
            w, h = float(el.get("width", w0) or w0), float(el.get("height", h0) or h0)
        except ValueError:
            x, y, w, h = 0.0, 0.0, float(w0), float(h0)
        sx, sy = w / ink.shape[1], h / ink.shape[0]
        tf = (el.get("transform", "") + f" translate({x:g},{y:g}) scale({sx:.6g},{sy:.6g})").strip()
        new = el.makeelement("{http://www.w3.org/2000/svg}path", {
            "d": " ".join(d), "fill": "#{:02x}{:02x}{:02x}".format(*colour), "fill-rule": "evenodd", "transform": tf})
        p = parent[el]
        p.insert(list(p).index(el), new)
        p.remove(el)
    return skipped


def clean_svg(text: str) -> str:
    """A safe, plain SVG drawing from what design programs export (Illustrator, Inkscape, Canva...).
    Their usual extras are cleaned instead of refused: the XML/DOCTYPE header, <style> classes (turned
    into fill colours), metadata, embedded pictures, scripts and event handlers. Refused only: entity
    definitions (XML bombs), files that are not SVG, too big, or unreadable."""
    import xml.etree.ElementTree as ET

    if not isinstance(text, str) or not text.strip():
        raise ValueError("קובץ SVG ריק.")
    if len(text.encode()) > MAX_SVG_BYTES:
        raise ValueError("קובץ ה־SVG גדול מדי (עד 200KB).")
    low = text.lower()
    if "<svg" not in low:
        raise ValueError("זה לא קובץ SVG.")
    if "<!entity" in low or re.search(r"<!doctype[^>]*\[", low):
        raise ValueError("קובץ ה־SVG מכיל הגדרות שאינן נתמכות (ENTITY). שמרו אותו שוב כ־SVG רגיל.")
    text = re.sub(r"<\?xml[^>]*\?>", "", text)
    text = re.sub(r"<!doctype[^>]*>", "", text, flags=re.I)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    try:
        ET.register_namespace("", "http://www.w3.org/2000/svg")
        ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
        root = ET.fromstring(text.strip())
    except ET.ParseError as e:
        raise ValueError("לא הצלחנו לקרוא את קובץ ה־SVG. נסו לשמור אותו שוב מתוכנת העיצוב.") from e
    if root.tag.rsplit("}", 1)[-1] != "svg":
        raise ValueError("זה לא קובץ SVG.")
    # <style> classes -> fill attributes (design programs colour shapes this way)
    classes: dict[str, str] = {}
    for el in root.iter():
        if el.tag.rsplit("}", 1)[-1] == "style" and el.text:
            for sel, body in re.findall(r"([^{}]+)\{([^}]*)\}", el.text):
                m = re.search(r"fill\s*:\s*([^;]+)", body)
                if m:
                    for c in re.findall(r"\.([\w-]+)", sel):
                        classes[c] = m.group(1).strip()
    skipped = _vectorise_images(root)          # pictures inside the file (masks, frames...) -> drawing
    drop = {"script", "foreignObject", "image", "style", "metadata", "title", "desc", "a", "iframe", "audio", "video",
            "defs", "clipPath", "mask", "filter", "symbol", "pattern", "linearGradient", "radialGradient"}
    had_picture = skipped > 0
    for parent in list(root.iter()):
        for ch in list(parent):
            if ch.tag.rsplit("}", 1)[-1] in drop:
                parent.remove(ch)
    for el in root.iter():
        for c in (el.get("class") or "").split():
            if c in classes and el.get("fill") is None:
                el.set("fill", classes[c])
        for attr in list(el.attrib):
            name = attr.rsplit("}", 1)[-1].lower()
            if name.startswith("on") or (name == "href" and not el.get(attr, "").startswith("#")) \
                    or name in ("clip-path", "mask", "filter"):
                del el.attrib[attr]
    out = ET.tostring(root, encoding="unicode")
    if had_picture:                    # embedded photos are not drawings: kept out, the customer is told
        out = "<!-- had-picture -->" + out
    return out


MAX_SVG_COLOURS = 4        # the most a design can have; the shop chooses 3 or 4 (developer option)


def max_colours(features: dict | None) -> int:
    """The shop's limit for colours in a logo / picture: 3 or 4 (developer option, default 4)."""
    return 3 if (features or {}).get("max_colours") == 3 else MAX_SVG_COLOURS


def wanted_colours(data: dict, limit: int) -> int:
    """The number of colours the customer picked (0 = as many as the drawing really has)."""
    try:
        return max(0, min(limit, int(data.get("color_count") or 0)))
    except (TypeError, ValueError):
        return 0
_NAMED = {"black": "#000000", "white": "#ffffff", "red": "#ff0000", "green": "#008000", "blue": "#0000ff",
          "yellow": "#ffff00", "orange": "#ffa500", "purple": "#800080", "pink": "#ffc0cb", "gray": "#808080",
          "grey": "#808080", "brown": "#a52a2a", "navy": "#000080", "gold": "#ffd700", "silver": "#c0c0c0"}
_SHAPE_TAGS = {"path", "rect", "circle", "ellipse", "polygon", "polyline"}


def _rgb(value: str):
    import re as _re

    v = (value or "").strip().lower()
    v = _NAMED.get(v, v)
    if _re.fullmatch(r"#[0-9a-f]{3}", v):
        return tuple(int(c * 2, 16) for c in v[1:])
    if _re.fullmatch(r"#[0-9a-f]{6}", v):
        return tuple(int(v[i:i + 2], 16) for i in (1, 3, 5))
    m = _re.fullmatch(r"rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)", v)
    return tuple(min(255, int(x)) for x in m.groups()) if m else None


def _fill_of(el, inherited):
    import re as _re

    fill = el.get("fill")
    m = _re.search(r"fill\s*:\s*([^;]+)", el.get("style", ""))
    if m:
        fill = m.group(1)
    if fill is None:
        return inherited
    return "none" if fill.strip().lower() in ("none", "transparent") else fill


MINOR_COLOUR_SHARE = 0.04     # a colour covering less of the drawing than this, made of thin slivers only
DEBRIS_WIDTH = 0.012          # (mean width below this share of the drawing size) is edge debris - the
                              # anti-aliasing fringes of a traced logo: it joins the nearest real colour


def _element_area(el) -> tuple[float, float]:
    """(filled area, outline length) of one SVG shape element in its own units (holes subtracted)."""
    import math

    tag = el.tag.rsplit("}", 1)[-1]

    def num(k):
        try:
            return float(str(el.get(k, "0")).replace("px", "") or 0)
        except ValueError:
            return 0.0

    if tag == "rect":
        return num("width") * num("height"), 2 * (num("width") + num("height"))
    if tag == "circle":
        return math.pi * num("r") ** 2, 2 * math.pi * num("r")
    if tag == "ellipse":
        return math.pi * num("rx") * num("ry"), math.pi * (num("rx") + num("ry"))
    pts = []
    if tag in ("polygon", "polyline"):
        vals = [float(v) for v in __import__("re").findall(r"-?[\d.]+(?:e-?\d+)?", el.get("points", ""))]
        pts = [list(zip(vals[0::2], vals[1::2]))]
    elif tag == "path":
        from svgpathtools import parse_path

        try:
            path = parse_path(el.get("d", ""))
        except Exception:  # noqa: BLE001
            return 0.0, 0.0
        for sub in path.continuous_subpaths():         # each segment's start and middle point
            loop = []
            for seg in sub:
                for t in (0.0, 0.5):
                    z = seg.point(t)
                    loop.append((z.real, z.imag))
            pts.append(loop)
    total = length = 0.0
    for loop in pts:
        pairs = list(zip(loop, loop[1:] + loop[:1]))
        total += sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in pairs) / 2
        length += sum(math.hypot(x1 - x0, y1 - y0) for (x0, y0), (x1, y1) in pairs)
    return abs(total), length


def _scale_of(el) -> float:
    """Area scale of the element's own transform attribute (1 without one)."""
    t = el.get("transform")
    if not t:
        return 1.0
    try:
        from svgpathtools.parser import parse_transform

        m = parse_transform(t)
        return abs(m[0][0] * m[1][1] - m[0][1] * m[1][0]) or 1.0
    except Exception:  # noqa: BLE001
        return 1.0


def svg_color_layers(svg: str, stock: list[tuple[str, str]], limit: int = MAX_SVG_COLOURS) -> list[tuple[str, str]]:
    """Split a (clean) SVG by fill colour: [(stock hex, layer SVG)] in paint order. Colours covering
    less than MINOR_COLOUR_SHARE of the drawing (edge fringes of a traced logo) join the nearest real
    colour first, so a two-colour logo stays two colours. Every colour becomes the nearest filament in
    stock; more than MAX_SVG_COLOURS are merged into the closest of the largest ones. One colour -> a
    single layer (the customer picks its colour as usual)."""
    import copy
    import xml.etree.ElementTree as ET

    ET.register_namespace("", "http://www.w3.org/2000/svg")      # write plain <svg>, not <svg:svg>
    ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    root = ET.fromstring(svg)
    shapes, order = [], []                          # (element, rgb, area) in document (paint) order

    def walk(el, fill, scale):
        fill = _fill_of(el, fill)
        scale = scale * _scale_of(el)
        tag = el.tag.rsplit("}", 1)[-1]
        if tag in ("defs", "clipPath", "mask", "style", "title", "desc", "metadata"):
            return
        if tag in _SHAPE_TAGS and fill != "none":
            a, ln = _element_area(el)
            shapes.append((el, _rgb(fill) or (0, 0, 0), a * scale, ln * scale ** 0.5))
        for ch in el:
            walk(ch, fill, scale)

    walk(root, "#000000", 1.0)
    if not shapes:
        return [("", svg)]

    def dist(a, b):
        return sum((x - y) ** 2 for x, y in zip(a, b))

    # 1. edge debris (a small share, thin slivers only) joins the nearest real colour
    by_rgb: dict = {}
    for _, c, a, ln in shapes:
        x = by_rgb.setdefault(c, [0.0, 0.0])
        x[0] += a
        x[1] += ln
    total = sum(a for a, _ in by_rgb.values())
    span = (total ** 0.5) or 1.0                       # size of the drawing

    def debris(c):
        a, ln = by_rgb[c]
        return a < total * MINOR_COLOUR_SHARE and 2 * a / max(ln, 1e-9) < span * DEBRIS_WIDTH

    real = [c for c in by_rgb if not debris(c)] or [max(by_rgb, key=lambda c: by_rgb[c][0])]
    own = [c if c in real else min(real, key=lambda r: dist(c, r)) for _, c, _, _ in shapes]
    # 2. every colour -> the nearest filament in stock
    pal = [h for _, h in stock if _rgb(h)]

    def nearest(c, choices):                       # the filament that LOOKS closest (Lab, not raw RGB)
        lc = _lab(c)
        return min(choices, key=lambda h: float(((_lab(_rgb(h)) - lc) ** 2).sum()))

    mapped = [nearest(c, pal) for c in own] if pal else ["#000000"] * len(shapes)
    area: dict[str, float] = {}
    for h, (_, _, a, _) in zip(mapped, shapes):
        area[h] = area.get(h, 0.0) + a + 1e-9
        if h not in order:
            order.append(h)
    if len(order) == 1:
        return [(order[0], svg)]
    keep = sorted(order, key=lambda h: -area[h])[:max(1, limit)]
    mapped = [h if h in keep else nearest(_rgb(h), keep) for h in mapped]
    order = [h for h in order if h in keep]
    layers = []
    for colour in order:
        tree = copy.deepcopy(root)
        idx = [0]

        def prune(el, fill):
            fill = _fill_of(el, fill)
            for ch in list(el):
                tag = ch.tag.rsplit("}", 1)[-1]
                f = _fill_of(ch, fill)
                if tag in _SHAPE_TAGS and f != "none":
                    i = idx[0]
                    idx[0] += 1
                    if mapped[i] != colour:
                        el.remove(ch)
                        continue
                elif tag in ("defs", "clipPath", "mask", "style", "title", "desc", "metadata"):
                    continue
                prune(ch, fill)

        prune(tree, _fill_of(tree, "#000000"))
        layers.append((colour, ET.tostring(tree, encoding="unicode")))
    return layers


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

    from printyz_clicker.geometry.shape_clicker import MAX_SCALE_PCT

    spec.scale_pct = num("scale_pct", 20, MAX_SCALE_PCT, 70)
    spec.offset_x, spec.offset_y = num("offset_x", -35, 35, 0), num("offset_y", -35, 35, 0)
    spec.rotation = num("rotation", -180, 180, 0)
    svg = ""
    custom = library_icons(lib)
    spec.with_text = bool(data.get("with_text")) and spec.content in ("icon", "svg")
    if spec.content == "icon":
        icon = str(data.get("icon", "star"))
        if icon in custom:
            spec.content, svg = "svg", custom[icon]["svg"]
            spec.icon = icon
        elif icon in SYMBOLS and policy.symbols_allowed:
            spec.icon = icon
        else:
            spec.icon = "star"
    elif spec.content == "svg":
        try:
            svg = clean_svg(data.get("svg", "")).replace("<!-- had-picture -->", "")
        except ValueError as e:
            errors.append(str(e))
    if svg:
        try:
            limit = max_colours(data.get("_features"))
            want = wanted_colours(data, limit)
            layers = svg_color_layers(svg, [(c.name, c.hex) for c in policy.stock_colors()], want or limit)
        except Exception:  # noqa: BLE001 - unparsable: the importer reports it
            layers = [("", svg)]
        if len(layers) > 1:
            wanted = data.get("layer_colors") or []
            spec.svg_layers = [t for _, t in layers]                  # texts here; files in _build
            spec.layer_colors = [wanted[i] if i < len(wanted) and policy.color_allowed(str(wanted[i])) else h
                                 for i, (h, _) in enumerate(layers)]
    if spec.content == "text" or spec.with_text:
        lines = [ln.strip()[:20] for ln in str(data.get("text", "")).splitlines() if ln.strip()][:3]
        spec.text = "\n".join(lines)
        if not spec.text and spec.content == "text":
            errors.append("הקלידו טקסט.")
        allowed = shape_fonts(policy)
        fid = data.get("font") if data.get("font") in allowed else (allowed[0] if allowed else "gf:rubik-700")
        f = fonts().fonts.get(fid)
        spec.font_path, spec.font_id = (str(f.path) if f else ""), fid
    if spec.shape == "outline" and spec.content == "none":
        spec.shape = "circle"
    from printyz_clicker.geometry.shape_clicker import effective_size

    if not svg:                               # with a drawing, _build sets it once the files exist
        spec.size = effective_size(spec)      # each shape has a minimum size that holds the switch
    cols = data.get("colors") or {}
    pick = lambda k, d: cols.get(k) if policy.color_allowed(cols.get(k, "")) else d  # noqa: E731
    spec.plate_color = pick("plate", policy.default_cap)
    spec.content_color = pick("content", policy.default_legend)
    spec.body_color = pick("body", policy.default_body)
    kc = data.get("keychain") or {}
    spec.keychain = bool(kc.get("enabled", True)) and policy.keychain
    spec.keychain_side = kc.get("side") if kc.get("side") in ("top", "bottom", "left", "right") else "top"
    try:
        spec.keychain_offset = round(max(-20.0, min(20.0, float(kc.get("offset", 0) or 0))), 1)
    except (TypeError, ValueError):
        spec.keychain_offset = 0.0
    # text under the base: a developer option, only when the shop switched it on (set by the server)
    if (data.get("_features") or {}).get("bottom_text"):
        lines = [ln.strip()[:20] for ln in str(data.get("bottom_text", "")).splitlines() if ln.strip()][:2]
        spec.bottom_text = "\n".join(lines)
        if spec.bottom_text:
            allowed = shape_fonts(policy)
            fid = data.get("bottom_font") if data.get("bottom_font") in allowed else (
                spec.font_id or (allowed[0] if allowed else "gf:rubik-700"))
            f = fonts().fonts.get(fid)
            spec.bottom_font_path, spec.bottom_font_id = (str(f.path) if f else ""), fid
            spec.bottom_color = pick("bottom", policy.default_legend)
    return spec, svg, errors


def _build(spec, svg: str, switches: bool = False):
    from printyz_clicker.geometry.shape_clicker import build_shape_clicker

    from printyz_clicker.geometry.shape_clicker import effective_size

    if svg:
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "content.svg"
            f.write_text(svg, encoding="utf-8")
            spec.svg_path = str(f)
            texts, spec.svg_layers = list(spec.svg_layers), []
            for i, t in enumerate(texts):
                lf = Path(td) / f"layer{i}.svg"
                lf.write_text(t, encoding="utf-8")
                spec.svg_layers.append(str(lf))
            try:
                spec.size = effective_size(spec)
                return build_shape_clicker(spec, fonts(), switches=switches)
            except Exception as e:  # noqa: BLE001 - SvgImportError and OCC failures on odd files
                return _Failed(str(e).split(" / ")[0])
            finally:
                spec.svg_layers = texts
    spec.size = effective_size(spec)
    return build_shape_clicker(spec, fonts(), switches=switches)


class _Failed:
    def __init__(self, msg: str):
        self.parts, self.errors, self.warnings = [], [msg], []


def preview(data: dict, policy_d: dict, pricing_d: dict, lib: list[dict]) -> dict:
    from printyz_clicker.validation.checks import validate

    policy = CustomerPolicy.from_dict(policy_d)
    spec, svg, errors = sanitize(data, policy, lib)
    out = {"errors": errors, "warnings": [], "price": 0, "price_lines": [], "parts": [], "size": spec.size,
           "layer_colors": list(spec.layer_colors)}
    if errors:
        out["price"], out["price_lines"] = shape_price(spec.size, pricing_d)
        return out
    res = _build(spec, svg, switches=bool(data.get("show_switch")))
    out["size"] = spec.size
    out["scale_pct"] = getattr(res, "fitted_scale_pct", None)       # the design size that fits
    out["price"], out["price_lines"] = shape_price(spec.size, pricing_d)
    if res.errors or not res.parts:
        out["errors"] = [e.split(" / ")[0] for e in res.errors] or ["לא ניתן לבנות את הקליקר."]
        return out
    rep = validate(res, mesh_checks=False)
    out["errors"] = customer_errors(rep)
    out["warnings"] = sorted({w.split(" / ")[0] for w in res.warnings + spec.warnings})[:4]
    out["parts"] = [_mesh_payload(pt) for pt in res.parts]
    return out


def project_dict(spec, svg: str) -> dict:
    """What an order stores to rebuild the exact clicker later (Bambu export, admin)."""
    d = {k: getattr(spec, k) for k in ("shape", "size", "content", "with_text", "icon", "text", "scale_pct",
                                       "offset_x", "offset_y", "rotation", "plate_color", "content_color",
                                       "body_color", "keychain", "keychain_side", "keychain_offset", "font_id", "layer_colors",
                                       "bottom_text", "bottom_font_id", "bottom_color")}
    return {"product": "shape", "spec": d, "font": spec.font_id, "svg": svg, "svg_layers": list(spec.svg_layers)}


def spec_from_project(project_d: dict):
    from printyz_clicker.geometry.shape_clicker import ShapeSpec

    spec = ShapeSpec(**project_d["spec"])
    spec.svg_layers = list(project_d.get("svg_layers") or [])     # colour layers exactly as ordered
    if spec.bottom_font_id:
        bf = fonts().fonts.get(spec.bottom_font_id)
        spec.bottom_font_path = str(bf.path) if bf else ""
    if project_d.get("font"):
        f = fonts().fonts.get(project_d["font"])
        spec.font_path = str(f.path) if f else ""
    return spec, project_d.get("svg", "")


def summary(spec, policy: CustomerPolicy, lib: list[dict]) -> dict:
    from printyz_clicker.geometry.shape_clicker import SHAPES
    from printyz_clicker.geometry.symbols import SYMBOLS

    shape_name = "מותאמת אישית" if spec.shape == "outline" else SHAPES[spec.shape][0]
    if spec.content == "text":
        what = spec.text.replace("\n", " / ")
    elif spec.with_text and spec.text:
        what = spec.text.replace("\n", " / ") + " + " + (
            library_icons(lib).get(spec.icon, {}).get("name") or SYMBOLS.get(spec.icon, ("ציור",))[0]
            if spec.content == "icon" or spec.icon in library_icons(lib) else "ציור")
    elif spec.icon in library_icons(lib):
        what = library_icons(lib)[spec.icon].get("name", "אייקון")
    elif spec.content == "icon":
        what = SYMBOLS.get(spec.icon, ("אייקון",))[0]
    elif spec.content == "svg":
        what = "SVG של הלקוח"
    else:
        what = "ללא עיצוב"
    return {"product": "shape", "text": what, "shape": shape_name, "size": spec.size, "content": spec.content,
            "key_count": 1, "keychain": spec.keychain, "bottom_text": spec.bottom_text,
            "colors": {"body": policy.color_name(spec.body_color), "cap": policy.color_name(spec.plate_color),
                       "legend": policy.color_name(spec.content_color)}}


def design_style(spec, data: dict, lib: list[dict]) -> dict:
    """What kind of design the customer chose, in words for the owner (order mail, admin, tracking)."""
    custom = spec.icon in library_icons(lib)
    if spec.content == "text":
        style = "טקסט"
    elif spec.content == "icon" or (spec.content == "svg" and custom):
        style = "אייקון + טקסט" if spec.with_text and spec.text else "אייקון"
    elif spec.content == "svg":
        style = "תמונה שהלקוח העלה" if data.get("svg_source") == "image" else "קובץ SVG / לוגו"
        if len(spec.layer_colors) > 1:
            style += f" ({len(spec.layer_colors)} צבעים)"
        if spec.with_text and spec.text:
            style += " + טקסט"
    else:
        style = "ללא עיצוב"
    if spec.shape == "outline":
        style += " · צורה מותאמת אישית"
    out = {"style": style}
    if spec.text and (spec.content == "text" or spec.with_text):
        f = fonts().fonts.get(spec.font_id)
        out["font_name"] = f.family if f else spec.font_id
    return out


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
        return {"errors": customer_errors(rep)}
    total, lines = shape_price(spec.size, pricing_d)
    proj, summ = project_dict(spec, svg), summary(spec, policy, lib)
    summ |= design_style(spec, data, lib)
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


MAX_IMAGE_BYTES = 6 * 1024 * 1024


def trace_mask(mask, simplify: float = 0.6, min_area: float = 6.0) -> list[str]:
    """Outlines of the True pixels of a boolean image as SVG path data in pixel coordinates (y down),
    holes kept (even-odd). Light smoothing, specks under `min_area` px² left out."""
    import manifold3d as m
    import numpy as np
    from contourpy import contour_generator
    from PIL import Image, ImageFilter

    clean = Image.fromarray((mask * 255).astype(np.uint8)).filter(ImageFilter.MedianFilter(3))
    z = np.pad(np.asarray(clean).astype(float) / 255.0, 1)
    gen = contour_generator(z=z[::-1], fill_type="OuterOffset")      # flip: image rows go down
    loops = []
    for pts, offs in zip(*gen.filled(0.5, 1.5)):
        for a, b in zip(offs[:-1], offs[1:]):
            if b - a >= 4:
                loops.append(pts[a:b].tolist())
    if not loops:
        return []
    xs = m.CrossSection(loops, m.FillRule.EvenOdd).simplify(simplify)
    h = z.shape[0]
    d = []
    for poly in xs.to_polygons():
        if len(poly) < 3:
            continue
        ar = 0.5 * abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(poly, list(poly[1:]) + [poly[0]])))
        if ar < min_area:
            continue
        d.append("M" + " L".join(f"{x - 1:.2f} {h - y - 1:.2f}" for x, y in poly) + " Z")   # undo the pad
    return d


IMAGE_PX = 400              # pictures are traced at this size (longer side)
IMAGE_COLOUR_GAP = 70.0    # RGB distance under which two picture colours are one colour
IMAGE_MIN_SHARE = 0.03     # a picture colour covering less of the drawing joins the nearest colour


def _picture_colours(rgb, mask, k: int = MAX_SVG_COLOURS, exact: bool = False):
    """The picture's colours by k-means over the drawing's pixels: (centres, labels), labels -1 outside
    the drawing. Without `exact` (the default: as many colours as the picture really has, at most k)
    close colours are merged, rare ones join the nearest, and so do edge fringes - the in-between
    shades that anti-aliasing paints along the border of two colours (thin, and between two others).
    With `exact` the customer asked for k colours: only empty ones are dropped."""
    import numpy as np

    px = rgb[mask].astype(float)
    rng = np.random.default_rng(0)
    sample = px[rng.choice(len(px), min(len(px), 20000), replace=False)]
    centres = [sample[0]]
    for _ in range(1, k):                                   # k-means++ start, deterministic
        d = np.min([((sample - c) ** 2).sum(1) for c in centres], axis=0)
        centres.append(sample[int(np.argmax(d))])
    c = np.array(centres)
    for _ in range(15):
        lab = np.argmin(((sample[:, None, :] - c[None]) ** 2).sum(2), axis=1)
        c = np.array([sample[lab == i].mean(0) if (lab == i).any() else c[i] for i in range(len(c))])

    def assign(c):
        lab = np.argmin(((px[:, None, :] - c[None]) ** 2).sum(2), axis=1)
        labels = np.full(mask.shape, -1, dtype=np.int16)
        labels[mask] = lab
        return lab, labels

    def thickness(labels, i):
        """Mean width of colour i in pixels (area / border length): fringes are 1-2 px wide."""
        m = labels == i
        inner = m.copy()
        inner[1:, :] &= m[:-1, :]
        inner[:-1, :] &= m[1:, :]
        inner[:, 1:] &= m[:, :-1]
        inner[:, :-1] &= m[:, 1:]
        border = (m & ~inner).sum()
        return m.sum() / max(border, 1)

    def between(i):
        """Colour i lies on the way from one other colour to another (an anti-aliasing blend)."""
        for a in range(len(c)):
            for b in range(a + 1, len(c)):
                if i in (a, b):
                    continue
                ab = c[b] - c[a]
                t = np.clip(np.dot(c[i] - c[a], ab) / max(np.dot(ab, ab), 1e-9), 0, 1)
                if 0.1 < t < 0.9 and np.linalg.norm(c[a] + t * ab - c[i]) < 45:
                    return True
        return False

    while True:
        lab, labels = assign(c)
        share = np.bincount(lab, minlength=len(c)) / len(px)
        if exact:
            if len(c) > 1 and share.min() == 0:
                c = np.delete(c, int(np.argmin(share)), axis=0)
                continue
            break
        pairs = [(np.linalg.norm(c[a] - c[b]), a, b) for a in range(len(c)) for b in range(a + 1, len(c))]
        close = min(pairs) if pairs else None
        if close and close[0] < IMAGE_COLOUR_GAP:
            _, a, b = close
            c[a] = (c[a] * share[a] + c[b] * share[b]) / max(share[a] + share[b], 1e-9)
            c = np.delete(c, b, axis=0)
            continue
        if len(c) > 1 and share.min() < IMAGE_MIN_SHARE:
            c = np.delete(c, int(np.argmin(share)), axis=0)
            continue
        fringe = [i for i in range(len(c)) if len(c) > 2 and thickness(labels, i) < 2.5 and between(i)]
        if fringe:
            c = np.delete(c, fringe[0], axis=0)
            continue
        break
    return c, labels


def _lab(rgb):
    """sRGB (0-255, any shape ...x3) -> CIE Lab: distances there match how different colours look."""
    import numpy as np

    c = np.asarray(rgb, dtype=float) / 255.0
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = c @ m.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def _stock_colours(rgb, mask, stock_hex: list[str], limit: int, want: int = 0):
    """Every pixel of the drawing goes to the filament in stock that looks closest (Lab); the filaments
    that really cover the picture are kept (at least IMAGE_MIN_SHARE, not just a thin anti-aliasing
    fringe between two others), at most `limit`. `want` = the customer's number. Returns
    (hexes, labels, detected) with labels indexing hexes, -1 outside the drawing."""
    import numpy as np

    pal = np.array([_rgb(h) for h in stock_hex], dtype=float)
    plab = _lab(pal)
    px = _lab(rgb[mask])
    near = np.argmin(((px[:, None, :] - plab[None]) ** 2).sum(2), axis=1)
    share = np.bincount(near, minlength=len(pal)) / max(len(px), 1)
    lab_map = np.full(mask.shape, -1, dtype=np.int16)
    lab_map[mask] = near

    def thickness(i):
        m = lab_map == i
        inner = m.copy()
        inner[1:, :] &= m[:-1, :]
        inner[:-1, :] &= m[1:, :]
        inner[:, 1:] &= m[:, :-1]
        inner[:, :-1] &= m[:, 1:]
        return m.sum() / max((m & ~inner).sum(), 1)

    def between(i, among):
        for a in among:
            for b in among:
                if a >= b or i in (a, b):
                    continue
                ab = plab[b] - plab[a]
                t = np.clip(np.dot(plab[i] - plab[a], ab) / max(np.dot(ab, ab), 1e-9), 0, 1)
                if 0.1 < t < 0.9 and np.linalg.norm(plab[a] + t * ab - plab[i]) < 18:
                    return True
        return False

    ranked = [int(i) for i in np.argsort(-share) if share[i] > 0]
    # a colour counts when it covers enough of the picture, or is a small but solid patch (an eye, a
    # badge) - scattered noise and 1-2 px edge fringes are not colours
    real = [i for i in ranked if share[i] >= IMAGE_MIN_SHARE or (share[i] >= 0.004 and thickness(i) >= 4.0)] \
        or ranked[:1]
    real = [i for i in real if not (len(real) > 2 and thickness(i) < 2.5 and between(i, real))] or real[:1]
    detected = min(len(real), limit)
    n = min(want, limit) if want else detected
    chosen = (real + [i for i in ranked if i not in real])[:max(1, n)]
    sub = np.argmin(((px[:, None, :] - plab[chosen][None]) ** 2).sum(2), axis=1)
    labels = np.full(mask.shape, -1, dtype=np.int16)
    labels[mask] = sub
    return [stock_hex[i] for i in chosen], labels, detected


def image_to_svg(data: bytes, invert: bool = False, stock: list[tuple[str, str]] | None = None,
                 limit: int = MAX_SVG_COLOURS, want: int = 0) -> dict:
    """A customer's picture (PNG / JPG / WEBP) -> an SVG drawing for the inlay, in up to MAX_SVG_COLOURS
    of the picture's own colours (so the details inside the figure - eyes, lines, patches of colour -
    are kept, not just its silhouette).

    The background is removed: transparent pixels if the picture has transparency, otherwise the colour
    of the picture's corners. The whole figure is the first layer, in its main colour; every other
    colour is traced (contourpy, Clipper) and painted over it. The result goes through exactly the same
    checks as an uploaded SVG. Returns {"svg", "preview", "colors"} or raises ValueError."""
    import base64
    import io

    import numpy as np
    from PIL import Image, ImageFilter, ImageOps

    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("התמונה גדולה מדי (עד 6MB).")
    Image.MAX_IMAGE_PIXELS = 40_000_000                    # refuse decompression bombs
    try:
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img)
        img.load()
    except Exception as e:  # noqa: BLE001
        raise ValueError("לא הצלחנו לקרוא את התמונה. נסו PNG או JPG.") from e
    img.thumbnail((IMAGE_PX, IMAGE_PX))
    rgba = np.asarray(img.convert("RGBA")).astype(np.int16)
    alpha = rgba[..., 3]
    rgb = rgba[..., :3]
    if (alpha < 200).mean() > 0.02:                        # transparent background
        mask = alpha >= 128
    else:                                                  # background = the corners' colour
        corners = np.concatenate([rgb[:4, :4].reshape(-1, 3), rgb[:4, -4:].reshape(-1, 3),
                                  rgb[-4:, :4].reshape(-1, 3), rgb[-4:, -4:].reshape(-1, 3)])
        bg = np.median(corners, axis=0)
        mask = np.abs(rgb - bg).sum(axis=2) > 90
    if invert:
        mask = ~mask
    if mask.mean() < 0.005:
        raise ValueError("לא נמצא ציור בתמונה. נסו תמונה עם רקע אחיד או שקוף, או לחצו על 'הפוך צבעים'.")
    limit = max(1, min(MAX_SVG_COLOURS, limit))
    pal = [h for _, h in (stock or []) if _rgb(h)]
    # smooth photo noise a little before deciding colours (edges stay sharp with a median)
    rgb = np.asarray(Image.fromarray(rgb.astype(np.uint8)).filter(ImageFilter.MedianFilter(3))).astype(np.int16)
    if pal:          # straight to the filaments in stock: the closest-looking colour for every part
        hexes0, labels, detected = _stock_colours(rgb, mask, pal, limit, want)
        centres = np.array([_rgb(h) for h in hexes0], dtype=float)
    else:
        centres, labels = _picture_colours(rgb, mask, min(want, limit), exact=True) if want else \
            _picture_colours(rgb, mask, limit)
        detected = len(centres)
    # tidy the colour map: a 3x3 majority filter removes single stray pixels on colour edges
    lab_img = Image.fromarray((labels + 1).astype(np.uint8)).filter(ImageFilter.ModeFilter(3))
    labels = np.asarray(lab_img).astype(np.int16) - 1
    labels[~mask] = -1
    order = sorted(range(len(centres)), key=lambda i: -(labels == i).sum())
    hexes = ["#%02X%02X%02X" % tuple(int(round(v)) for v in centres[i]) for i in order]
    # a very busy picture is simplified automatically (smaller specks left out, smoother outlines) -
    # the figure and its main details stay; only if even that is not enough is it refused
    for min_area, smooth in ((6.0, 0.6), (20.0, 0.9), (50.0, 1.2), (120.0, 1.6)):
        paths, pieces = [], 0
        for n, i in enumerate(order):
            layer = mask if n == 0 else (labels == i)          # the whole figure first, details over it
            d = trace_mask(layer, simplify=smooth, min_area=min_area)
            if not d:
                continue
            pieces += len(d)
            paths.append(f'<path fill="{hexes[n]}" fill-rule="evenodd" d="{" ".join(d)}"/>')
        if pieces <= 600:
            break
    if not paths:
        raise ValueError("לא נמצא ציור בתמונה.")
    if pieces > 600:
        raise ValueError("התמונה מורכבת מדי להדפסה גם אחרי פישוט אוטומטי. נסו ציור פשוט יותר.")
    h, w = mask.shape
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}">{"".join(paths)}</svg>'
    check_drawing(svg)
    layers = svg_color_layers(svg, stock, limit) if stock else [("", svg)]
    colours = [c for c, _ in layers] if len(layers) > 1 else []
    # preview: the figure in the filament colours it will be printed in, on white
    out = np.full((h, w, 3), 255, dtype=np.uint8)
    for n, i in enumerate(order):
        sel = mask if n == 0 else (labels == i)
        hx = hexes[n]
        if stock:
            pal = [hh for _, hh in stock if _rgb(hh)]
            c0 = _rgb(hx)
            hx = min(pal, key=lambda hh: sum((a - b) ** 2 for a, b in zip(c0, _rgb(hh)))) if pal else hx
        out[sel] = _rgb(hx)
    buf = io.BytesIO()
    Image.fromarray(out).save(buf, "PNG")
    return {"svg": svg, "preview": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode(),
            "colors": colours, "detected": detected}


CHECK_SIZE = 30.0          # mm: the drawing is checked at a typical printed size
MAX_PIECES = 80
MIN_LINE = 0.05            # mm: only lines that are practically zero are refused; thin lines are kept
                           # (enlarged / thickened to one printed line when built)


def check_drawing(svg: str) -> dict:
    """Raise ValueError (with the reason, in Hebrew) if a drawing will not print well; else a summary.
    Used for uploaded pictures and SVG files BEFORE they are accepted."""
    from printyz_clicker.geometry.symbols import svg_sketch

    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "d.svg"
        f.write_text(svg, encoding="utf-8")
        try:
            sk, _ = svg_sketch(str(f))
        except Exception as e:  # noqa: BLE001
            raise ValueError("לא הצלחנו לקרוא את הציור: " + str(e).split(" / ")[0]) from e
    k = CHECK_SIZE / 10.0                                     # svg_sketch normalises to a 10-unit box
    # small problems are fixed automatically, nothing essential changes: a damaged piece is repaired
    # (or left out when it is a speck), specks and hair-thin slivers do not count - they are left out
    # when the clicker is built
    faces, total = [], sum(x.area for x in sk.faces()) or 1.0
    for x in sk.faces():
        if not x.is_valid:
            try:
                x = x.fix()
            except Exception:  # noqa: BLE001
                pass
        if x.is_valid:
            faces.append(x)
        elif x.area / total > 0.02:
            raise ValueError("הציור מכיל צורות פגומות שלא ניתן להדפיס. נסו קובץ אחר.")
    if not faces:
        raise ValueError("לא נמצאו צורות מלאות בקובץ.")

    def width(x):
        per = sum(e.length for e in x.edges())
        return 2 * x.area / per * k if per > 0 else 0.0

    real = [x for x in faces if x.area * k * k >= 1.0 and width(x) >= MIN_LINE]
    if not real:
        raise ValueError("הציור מורכב רק מנקודות או קווים זעירים שלא יודפסו. נסו ציור עם צורות גדולות יותר.")
    if sum(x.area for x in real) < 0.9 * sum(x.area for x in faces):      # more than specks would be lost
        thin = min(width(x) for x in faces)
        raise ValueError(f"יש בציור קווים דקים מאוד ({thin:.1f} מ\"מ בגודל הדפסה רגיל) – דקים מדי גם לעיבוי אוטומטי. "
                         "נסו ציור עם קווים עבים יותר.")
    if len(real) > MAX_PIECES:
        raise ValueError(f"בציור יש {len(real)} חלקים נפרדים – יותר מדי להדפסה (עד {MAX_PIECES}). "
                         "נסו ציור פשוט יותר או עם פחות פרטים.")
    return {"pieces": len(real), "left_out": len(faces) - len(real)}


def check_svg_upload(svg: str, stock: list[tuple[str, str]], limit: int = MAX_SVG_COLOURS, want: int = 0) -> dict:
    """An uploaded SVG: clean, printable, and its colours mapped to filaments. `detected` is how many
    real colours it has (at most `limit`); `colors` are the layers for `want` colours (0 = detected)."""
    svg = clean_svg(svg)
    note = ""
    if svg.startswith("<!-- had-picture -->"):
        svg = svg[len("<!-- had-picture -->"):]
        note = ("בקובץ יש גם תמונה רגילה (לא ציור וקטורי) – היא לא תודפס. "
                "אם רוצים גם אותה, העלו אותה בנפרד ב'תמונה'.")
    check_drawing(svg)
    detected = len(svg_color_layers(svg, stock, limit))
    layers = svg_color_layers(svg, stock, min(want, detected) if want else detected)
    return {"svg": svg, "colors": [h for h, _ in layers] if len(layers) > 1 else [], "note": note,
            "detected": detected}
