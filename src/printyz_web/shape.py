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
MAX_SVG_BYTES = 200_000        # an uploaded file
MAX_DESIGN_SVG_BYTES = 800_000  # the design's drawing (a traced picture plus the areas the customer coloured)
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
                ink = ~_background(rgba[..., :3])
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


def clean_svg(text: str, max_bytes: int = MAX_SVG_BYTES) -> str:
    """A safe, plain SVG drawing from what design programs export (Illustrator, Inkscape, Canva...).
    Their usual extras are cleaned instead of refused: the XML/DOCTYPE header, <style> classes (turned
    into fill colours), metadata, embedded pictures, scripts and event handlers. Refused only: entity
    definitions (XML bombs), files that are not SVG, too big, or unreadable."""
    import xml.etree.ElementTree as ET

    if not isinstance(text, str) or not text.strip():
        raise ValueError("קובץ SVG ריק.")
    if len(text.encode()) > max_bytes:
        raise ValueError("קובץ ה־SVG גדול מדי (עד 200KB)." if max_bytes == MAX_SVG_BYTES
                         else "הציור מורכב מדי – בטלו כמה צביעות אחרונות.")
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


SAME_COLOUR_DE = 10.0     # colours closer than this (CIE76 Delta E) look the same


def _absorb_rim(labels, mask, width: int = 3):
    """A thin rim of another colour along the drawing's outer edge - the soft transition into the
    background a picture leaves (e.g. a dark line around a sticker's white border) - takes the colour
    just inside it. A real, wide outline (thicker than `width` px) stays."""
    import numpy as np
    from scipy import ndimage

    inner = ndimage.binary_erosion(mask, iterations=width)
    band = mask & ~inner
    if not band.any() or not inner.any():
        return labels
    out = labels.copy()
    # the colour just inside: of the nearest pixel that is deeper than the rim
    _, (iy, ix) = ndimage.distance_transform_edt(~inner, return_indices=True)
    inside = labels[iy, ix]
    for c in np.unique(labels[band]):
        if c < 0:
            continue
        comp, n = ndimage.label(labels == c)
        for k in range(1, n + 1):
            part = comp == k
            if not (part & band).any():
                continue
            in_band = (part & band).sum()
            if in_band < 0.85 * part.sum():          # mostly inside the drawing: a real area, kept
                continue
            sel = part & band
            out[sel] = np.where(inside[sel] >= 0, inside[sel], out[sel])
    return out


def _drop_strays(mask):
    """Small specks standing apart from the drawing (dust, a watermark, a frame corner left in the
    picture) are not part of it: a piece under 3 % of the drawing that lies farther than 3 % of the
    picture's size from every bigger piece goes. Dots that belong (the dot of an i, a period) are near."""
    import numpy as np
    from scipy import ndimage

    labels, n = ndimage.label(mask)
    if n < 2:
        return mask
    areas = ndimage.sum(mask, labels, index=np.arange(1, n + 1))
    total = areas.sum()
    far = max(4, round(0.03 * max(mask.shape)))
    big = np.isin(labels, 1 + np.nonzero(areas >= 0.03 * total)[0])
    if not big.any():
        return mask
    dist = ndimage.distance_transform_edt(~big)
    keep = mask.copy()
    for k in np.nonzero(areas < 0.03 * total)[0]:
        part = labels == k + 1
        if dist[part].min() > far:
            keep[part] = False
    return keep


def _background(rgb):
    """The picture's background: pixels close to the corners' colour AND connected to the picture's edge
    (a flood fill from outside). A dark figure on a dark background keeps its own dark parts - only
    what touches the edge goes."""
    import numpy as np
    from scipy import ndimage

    corners = np.concatenate([rgb[:4, :4].reshape(-1, 3), rgb[:4, -4:].reshape(-1, 3),
                              rgb[-4:, :4].reshape(-1, 3), rgb[-4:, -4:].reshape(-1, 3)])
    bg = np.median(corners, axis=0)
    near = np.sqrt(((_lab(rgb) - _lab(bg)) ** 2).sum(-1)) < 14.0
    # the fill must not slip through a thin, slightly broken line into a white area inside the figure
    # (a name label, a shirt): gaps of a few pixels are closed first (erosion), the outside found, and
    # then grown back to the figure's edge by the same few pixels only
    r = max(2, round(min(rgb.shape[:2]) / 300))
    disk = ndimage.generate_binary_structure(2, 1)
    core = ndimage.binary_erosion(near, disk, iterations=r, border_value=1)
    labels, _ = ndimage.label(core)
    edge = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    outside = np.isin(labels, edge[edge > 0])
    if not outside.any():                         # a tiny picture: the plain flood fill
        labels, _ = ndimage.label(near)
        edge = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
        return np.isin(labels, edge[edge > 0])
    return ndimage.binary_dilation(outside, disk, iterations=r + 1) & near


def _de2000(lab1, lab2) -> float:
    """CIEDE2000 colour difference: the closest filament the way people judge colour (a golden tan is
    nearer to orange than to a pale beige, though raw Lab says otherwise)."""
    import math

    L1, a1, b1 = (float(v) for v in lab1)
    L2, a2, b2 = (float(v) for v in lab2)
    C1, C2 = math.hypot(a1, b1), math.hypot(a2, b2)
    Cm = (C1 + C2) / 2
    G = 0.5 * (1 - math.sqrt(Cm ** 7 / (Cm ** 7 + 25 ** 7)))
    a1p, a2p = (1 + G) * a1, (1 + G) * a2
    C1p, C2p = math.hypot(a1p, b1), math.hypot(a2p, b2)
    h1p = math.degrees(math.atan2(b1, a1p)) % 360
    h2p = math.degrees(math.atan2(b2, a2p)) % 360
    dLp, dCp = L2 - L1, C2p - C1p
    dhp = 0.0 if C1p * C2p == 0 else (h2p - h1p if abs(h2p - h1p) <= 180 else
                                      h2p - h1p - 360 if h2p - h1p > 180 else h2p - h1p + 360)
    dHp = 2 * math.sqrt(C1p * C2p) * math.sin(math.radians(dhp / 2))
    Lpm, Cpm = (L1 + L2) / 2, (C1p + C2p) / 2
    if C1p * C2p == 0:
        hpm = h1p + h2p
    elif abs(h1p - h2p) <= 180:
        hpm = (h1p + h2p) / 2
    else:
        hpm = (h1p + h2p + 360) / 2 if h1p + h2p < 360 else (h1p + h2p - 360) / 2
    T = (1 - 0.17 * math.cos(math.radians(hpm - 30)) + 0.24 * math.cos(math.radians(2 * hpm))
         + 0.32 * math.cos(math.radians(3 * hpm + 6)) - 0.20 * math.cos(math.radians(4 * hpm - 63)))
    dth = 30 * math.exp(-(((hpm - 275) / 25) ** 2))
    Rc = 2 * math.sqrt(Cpm ** 7 / (Cpm ** 7 + 25 ** 7))
    Sl = 1 + 0.015 * (Lpm - 50) ** 2 / math.sqrt(20 + (Lpm - 50) ** 2)
    Sc, Sh = 1 + 0.045 * Cpm, 1 + 0.015 * Cpm * T
    Rt = -math.sin(math.radians(2 * dth)) * Rc
    return math.sqrt((dLp / Sl) ** 2 + (dCp / Sc) ** 2 + (dHp / Sh) ** 2 + Rt * (dCp / Sc) * (dHp / Sh))


def _delta_e(a, b) -> float:
    """How different two RGB colours look (Lab distance)."""
    return float(((_lab(a) - _lab(b)) ** 2).sum() ** 0.5)


def assign_filaments(colours: list, stock_hex: list[str]) -> dict:
    """{colour: filament hex}: the biggest colour first, each the closest-looking filament that no other
    colour has taken (only when the stock runs out do two colours share one)."""
    out, used = {}, set()
    exact = {_rgb(h): h for h in stock_hex}
    for c, _ in colours:                  # a colour that IS a filament (chosen by the customer) keeps it
        if tuple(c) in exact:
            out[c] = exact[tuple(c)]
            used.add(out[c])
    for c, _ in sorted(colours, key=lambda t: -t[1]):
        if c in out:
            continue
        free = [h for h in stock_hex if h not in used] or stock_hex
        if not free:
            out[c] = "#%02X%02X%02X" % tuple(int(v) for v in c)
            continue
        h = min(free, key=lambda f: _de2000(_lab(c), _lab(_rgb(f))))
        out[c] = h
        used.add(h)
    return out


def svg_color_layers(svg: str, stock: list[tuple[str, str]], limit: int = MAX_SVG_COLOURS) -> list[tuple[str, str]]:
    """Split a (clean) SVG by fill colour: [(stock hex, layer SVG)] in paint order (see _colour_plan).
    One colour -> a single layer (the customer picks its colour as usual)."""
    import copy
    import xml.etree.ElementTree as ET

    plan = _colour_plan(svg, stock, limit)
    if plan is None:
        return [("", svg)]
    root, mapped, order, _, _ = plan
    if len(order) == 1:
        return [(order[0], svg)]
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


def _colour_plan(svg: str, stock: list[tuple[str, str]], limit: int):
    """How a drawing's colours become filaments: (root element, filament per shape element in paint
    order, filaments in paint order, number of distinct colours before the limit) or None without
    shapes. Colours covering less than MINOR_COLOUR_SHARE in thin slivers only (edge fringes of a traced
    logo) join the nearest real colour; colours that look the same are one; at most `limit` colours
    (the smallest join the closest kept one); each colour gets its own filament (assign_filaments)."""
    import xml.etree.ElementTree as ET

    ET.register_namespace("", "http://www.w3.org/2000/svg")      # write plain <svg>, not <svg:svg>
    ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    root = ET.fromstring(svg)
    shapes = []                                     # (element, rgb, area, outline) in paint order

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
        return None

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

    pinned = {_rgb(h) for _, h in stock if _rgb(h)}     # colours the customer painted: never debris
    # a picture traced here already has only its real colours (fringes were dropped when tracing): its
    # thin lines - the black outline of a cartoon - are part of the drawing, never debris
    traced = root.get("data-pz-picture") == "1"

    def debris(c):
        a, ln = by_rgb[c]
        return not traced and c not in pinned and a < total * MINOR_COLOUR_SHARE and 2 * a / max(ln, 1e-9) < span * DEBRIS_WIDTH

    real = [c for c in by_rgb if not debris(c)] or [max(by_rgb, key=lambda c: by_rgb[c][0])]
    own = [c if c in real else min(real, key=lambda r: dist(c, r)) for _, c, _, _ in shapes]
    # 2. colours that look the same (a file's near-identical shades) are one colour
    areas: dict = {}
    for c, (_, _, a, _) in zip(own, shapes):
        areas[c] = areas.get(c, 0.0) + a + 1e-9
    distinct: list = []
    for c in sorted(areas, key=lambda x: -areas[x]):
        twin = next((d for d in distinct if _delta_e(c, d) < SAME_COLOUR_DE), None)
        if twin is None:
            distinct.append(c)
        else:
            areas[twin] += areas[c]
    # 3. at most `limit` colours (the shop's limit or the customer's choice): the smallest join the
    #    closest-looking kept colour
    kept = sorted(distinct, key=lambda x: (x not in pinned, -areas[x]))[:max(1, limit)]

    def to_kept(c):
        return min(kept, key=lambda d: _delta_e(c, d))

    # 4. every kept colour gets its own filament - the closest-looking one not taken yet - so two
    #    different colours of the picture never become one
    assign = assign_filaments([(c, areas[c]) for c in kept], [h for _, h in stock if _rgb(h)])
    mapped = [assign[to_kept(c)] for c in own]
    order: list = []
    for h in mapped:
        if h not in order:
            order.append(h)
    return root, mapped, order, len(distinct), [e for e, _, _, _ in shapes]


def _layer_xs(layer_svg: str):
    """A colour layer as a Clipper cross-section in the SVG's own units (y flipped, transforms applied)."""
    from printyz_clicker.geometry.symbols import svg_xs

    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "layer.svg"
        f.write_text(layer_svg, encoding="utf-8")
        try:
            xs, _ = svg_xs(str(f))
        except Exception:  # noqa: BLE001 - an empty layer
            return None
    return xs if not xs.is_empty() else None


def bake_colours(svg: str, stock: list[tuple[str, str]], limit: int, colours: list[str]) -> str:
    """The drawing with every shape filled in the filament the customer sees for its layer (`colours`
    in layer order; one colour for a one-colour drawing): what is painted next starts from exactly that."""
    import re as _re
    import xml.etree.ElementTree as ET

    plan = _colour_plan(svg, stock, limit)
    if plan is None or not colours:
        return svg
    root, mapped, order, _, elements = plan
    for el, h in zip(elements, mapped):
        i = order.index(h)
        want = colours[i] if i < len(colours) and _rgb(colours[i]) else h
        el.set("fill", want)
        if el.get("style"):
            el.set("style", _re.sub(r"fill\s*:[^;]*;?", "", el.get("style")))
    return ET.tostring(root, encoding="unicode")


def _drop_hidden(svg: str, stock: list[tuple[str, str]]) -> str:
    """Remove the shapes of a colour that is painted over completely (it would still count as a colour)."""
    import manifold3d as m
    import xml.etree.ElementTree as ET

    big = MAX_SVG_COLOURS * 4
    layers = svg_color_layers(svg, stock, big)
    if len(layers) < 2:
        return svg
    xs = [_layer_xs(t) for _, t in layers]
    hidden = set()
    for i, v in enumerate(xs):
        above = [a for a in xs[i + 1:] if a is not None]
        if v is None:
            continue
        vis = v - m.CrossSection.batch_boolean(above, m.OpType.Add) if above else v
        eps = max(abs(b) for b in v.bounds()) / 800 or 1e-3     # edge slivers from sampling do not count
        if vis.offset(-eps, m.JoinType.Miter).area() < v.area() * 1e-4:
            hidden.add(layers[i][0])
    if not hidden:
        return svg
    root, mapped, _, _, elements = _colour_plan(svg, stock, big)
    parent = {c: p for p in root.iter() for c in p}
    for el, h in zip(elements, mapped):
        if h in hidden and el in parent:
            parent[el].remove(el)
    return ET.tostring(root, encoding="unicode")


def _visible_pieces(layers) -> list:
    """For every colour layer: its visible pieces (what the layers painted over it leave), each a
    Clipper cross-section in SVG units with y flipped. The same pieces the colouring screen shows and
    that a tap recolours."""
    import manifold3d as m

    xs = [_layer_xs(t) for _, t in layers]
    out = []
    for i, v in enumerate(xs):
        if v is None:
            out.append([])
            continue
        above = [a for a in xs[i + 1:] if a is not None]
        vis = v - m.CrossSection.batch_boolean(above, m.OpType.Add) if above else v
        out.append([pc for pc in vis.decompose() if pc.area() > 0])
    return out


def _piece_d(piece) -> str:
    return " ".join("M" + " L".join(f"{px:.2f} {-py:.2f}" for px, py in poly) + " Z"
                    for poly in piece.to_polygons() if len(poly) >= 3)


def paint_display(svg: str, stock: list[tuple[str, str]], limit: int) -> str:
    """The drawing for the colouring screen, one path per separate area (class `pz-r`, and `pz-l<i>` for
    its colour layer: the page fills it with the colour the customer picked for that layer). The page
    highlights an area under the pointer and selects it with a tap - exactly the piece a confirmed
    colouring changes."""
    layers = svg_color_layers(svg, stock, limit)
    pieces = _visible_pieces(layers)
    flat = [pc for ps in pieces for pc in ps]
    if not flat:
        return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"></svg>'
    x0 = min(pc.bounds()[0] for pc in flat)
    x1 = max(pc.bounds()[2] for pc in flat)
    y0 = -max(pc.bounds()[3] for pc in flat)
    y1 = -min(pc.bounds()[1] for pc in flat)
    pad = max(x1 - x0, y1 - y0) * 0.03
    vb = f"{x0 - pad:.2f} {y0 - pad:.2f} {x1 - x0 + 2 * pad:.2f} {y1 - y0 + 2 * pad:.2f}"
    total = sum(pc.area() for pc in flat)
    paths = []
    for i, ps in enumerate(pieces):
        for pc in sorted(ps, key=lambda q: -q.area()):
            if pc.area() < total * 2e-5:                # specks are left out when printed anyway
                continue
            paths.append(f'<path class="pz-r pz-l{i}" fill-rule="evenodd" d="{_piece_d(pc)}"/>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}" preserveAspectRatio="xMidYMid meet">'
            f'{"".join(paths)}</svg>')


def paint_region(svg: str, x: float, y: float, colour: str, stock: list[tuple[str, str]], limit: int,
                 colours: list[str], select: bool = False) -> dict:
    """The customer coloured the area at (x, y) (SVG units) in `colour`: the visible piece of the top
    layer there - not what lies under it - is added over the drawing in that filament. Returns
    {"svg", "colors", "display"}; ValueError when nothing is there or the colour limit would be passed."""
    import manifold3d as m

    if not _rgb(colour) or colour.upper() not in {h.upper() for _, h in stock}:
        raise ValueError("הצבע הזה לא זמין.")
    colour = next(h for _, h in stock if h.upper() == colour.upper())
    svg = bake_colours(svg, stock, limit, colours)
    layers = svg_color_layers(svg, stock, limit)
    pieces = _visible_pieces(layers)
    flat = [pc for ps in pieces for pc in ps]
    if not flat:
        raise ValueError("לא נמצא ציור.")
    span = max(abs(b) for pc in flat for b in pc.bounds()) or 1.0
    eps = span / 3000
    probe = m.CrossSection.square((2 * eps, 2 * eps), center=True).translate((x, -y))
    piece, same = None, False
    for i in range(len(layers) - 1, -1, -1):               # the top layer first
        piece = next((pc for pc in pieces[i] if (pc ^ probe).area() > 0), None)
        if piece is not None:
            same = layers[i][0].upper() == colour.upper()
            break
    if piece is None:
        raise ValueError("כאן אין ציור – לחצו על אזור צבוע בציור.")
    d = _piece_d(piece)
    if select:                                   # only show which area would change (nothing applied)
        return {"region": d, "same": same}
    if same:
        return {"svg": svg, "colors": [h for h, _ in layers] if len(layers) > 1 else [],
                "display": paint_display(svg, stock, limit)}
    k = svg.rstrip().rfind("</svg>")
    new = _drop_hidden(svg[:k] + f'<path fill="{colour}" fill-rule="evenodd" d="{d}"/>' + svg[k:], stock)
    plan = _colour_plan(new, stock, MAX_SVG_COLOURS * 4)
    if plan is not None and plan[3] > limit:
        raise ValueError(f"בציור כבר יש {limit} צבעים – זה המקסימום. צבעו באחד הצבעים שכבר בציור.")
    out = svg_color_layers(new, stock, limit)
    return {"svg": new, "colors": [h for h, _ in out] if len(out) > 1 else [],
            "display": paint_display(new, stock, limit)}


def _luma(hex_: str) -> float:
    r, g, b = (_rgb(hex_) or (0, 0, 0))
    lin = [((v / 255) / 12.92) if v / 255 <= 0.04045 else (((v / 255) + 0.055) / 1.055) ** 2.4 for v in (r, g, b)]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _volume(pt) -> float:
    import numpy as np

    if pt.solid is not None:
        return pt.solid.volume
    v, f = pt.mesh.vertices, pt.mesh.faces                    # quick preview part: from its mesh
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    return float(abs((a * np.cross(b, c)).sum()) / 6.0)


def auto_plate(res, spec, policy: CustomerPolicy) -> None:
    """Button colour by contrast: a dark drawing gets a light button, a light drawing a dark one (the
    lightest / darkest filament in stock); without a drawing the button is light. Only the cap part's
    colour changes - no geometry is rebuilt."""
    if not getattr(spec, "plate_auto", False):
        return
    stock = [c.hex for c in policy.stock_colors()]
    if not stock:
        return
    light, dark = max(stock, key=_luma), min(stock, key=_luma)
    legends = [pt for pt in res.parts if pt.role == "legend"]
    if legends:
        vol = [max(_volume(pt), 1e-6) for pt in legends]              # same depth: volume ~ area
        lum = sum(v * _luma(pt.color) for v, pt in zip(vol, legends)) / sum(vol)
        pick = light if lum < 0.35 else dark
    else:
        pick = light
    spec.plate_color = pick
    for pt in res.parts:
        if pt.role == "cap":
            pt.color = pick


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
        spec.size = round(max(MIN_SIZE, min(MAX_SIZE, float(data.get("size", MAX_SIZE)))), 1)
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

    spec.scale_ref = "max"                 # 100 % = as big as fits 1.2 mm inside the shape's edge
    spec.scale_pct = num("scale_pct", 20, 100, 100)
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
        if not str(data.get("svg") or "").strip():
            spec.content = "none"                 # picture / logo not chosen yet: the plain button for now
        else:
            try:
                svg = clean_svg(data.get("svg", ""), MAX_DESIGN_SVG_BYTES).replace("<!-- had-picture -->", "")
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
        spec.text_scale_pct = num("text_scale", 30, 120, 60)
        spec.text_layout = "around" if data.get("text_layout") == "around" else "below"
        wanted = data.get("line_colors") or []
        spec.line_colors = [str(c) if policy.color_allowed(str(c)) else "" for c in wanted[:len(lines)]]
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
    spec.plate_auto = cols.get("plate") == "auto"          # chosen by contrast with the drawing (auto_plate)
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


def _build(spec, svg: str, switches: bool = False, fast: bool = False):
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
                return build_shape_clicker(spec, fonts(), switches=switches, fast=fast)
            except Exception as e:  # noqa: BLE001 - SvgImportError and OCC failures on odd files
                return _Failed(str(e).split(" / ")[0])
            finally:
                spec.svg_layers = texts
    spec.size = effective_size(spec)
    return build_shape_clicker(spec, fonts(), switches=switches, fast=fast)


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
    asked = spec.size
    res = _build(spec, svg, switches=bool(data.get("show_switch")), fast=True)
    out["size"] = spec.size
    if spec.shape == "outline" and spec.size > asked + 0.5:
        out["warnings"].append(f"הגודל הוגדל ל־{spec.size:g} מ\"מ – הגודל הקטן ביותר שבו המתג נכנס בתוך הציור, "
                               "כך שהקליקר בדיוק בצורת הציור.")
    out["scale_pct"] = getattr(res, "fitted_scale_pct", None)       # the design size that fits
    out["price"], out["price_lines"] = shape_price(spec.size, pricing_d)
    if res.errors or not res.parts:
        out["errors"] = [e.split(" / ")[0] for e in res.errors] or ["לא ניתן לבנות את הקליקר."]
        return out
    auto_plate(res, spec, policy)
    out["plate_color"] = spec.plate_color
    rep = validate(res, mesh_checks=False)
    out["errors"] = customer_errors(rep)
    out["warnings"] = out["warnings"] + sorted({w.split(" / ")[0] for w in res.warnings + spec.warnings})[:4]
    out["parts"] = [_mesh_payload(pt) for pt in res.parts]
    return out


def project_dict(spec, svg: str) -> dict:
    """What an order stores to rebuild the exact clicker later (Bambu export, admin)."""
    d = {k: getattr(spec, k) for k in ("shape", "size", "content", "with_text", "icon", "text", "scale_pct",
                                       "offset_x", "offset_y", "rotation", "plate_color", "content_color",
                                       "body_color", "keychain", "keychain_side", "keychain_offset", "font_id", "layer_colors",
                                       "text_scale_pct", "line_colors", "text_layout", "scale_ref",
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
    auto_plate(res, spec, policy)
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


def trace_mask(mask, simplify: float = 0.25, min_area: float = 24.0, smooth: float = 1.3) -> list[str]:
    """Outlines of the True pixels of a boolean image as SVG path data in pixel coordinates (y down),
    holes kept (even-odd), specks under `min_area` px² left out. The outline is taken at sub-pixel
    precision from a softened copy of the mask (Gaussian, `smooth` px): edges come out as smooth curves
    like in the picture, not as pixel stair-steps."""
    import manifold3d as m
    import numpy as np
    from contourpy import contour_generator
    from PIL import Image, ImageFilter

    clean = Image.fromarray((mask * 255).astype(np.uint8)).filter(ImageFilter.MedianFilter(3))
    if smooth > 0:
        clean = clean.filter(ImageFilter.GaussianBlur(smooth))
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


IMAGE_PX = 800              # pictures are traced at this size (longer side): fine curves and details
IMAGE_SAME_DE = 22.0       # Lab distance under which two picture colours are one colour (black and its
                           # grey shading highlights, a colour and its shadows)
IMAGE_SAME_CHROMA = 10.0   # ...but only if their tint differs less than this (Lab a/b): white and a pale
                           # beige, or grey and a pale blue, are close in lightness yet different colours
IMAGE_BLEND_DE = 12.0      # a colour this close to the line between two others is an edge blend
IMAGE_NEUTRAL = 7.0        # a colour with less tint (Lab chroma) than this is neutral: white, grey, black
IMAGE_TINTED = 15.0        # a pixel with more tint than this is a colour (skin, pale blue), not a neutral
IMAGE_MIN_SHARE = 0.03     # a picture colour covering less of the drawing joins the nearest colour


def _picture_colours(rgb, mask, k: int = MAX_SVG_COLOURS, exact: bool = False, prefer: bool = False):
    """The picture's colours by k-means over the drawing's pixels: (centres, labels), labels -1 outside
    the drawing. Without `exact` (the default: as many colours as the picture really has, at most k)
    close colours are merged, rare ones join the nearest, and so do edge fringes - the in-between
    shades that anti-aliasing paints along the border of two colours (thin, and between two others).
    With `exact` the customer asked for k colours: only empty ones are dropped. With `prefer` (the default
    split of a picture) k colours are kept for detail, but a "colour" that is only noise, an edge fringe
    or a duplicate of another is still dropped - a colour is never invented."""
    import numpy as np

    px_rgb = rgb[mask].astype(float)
    px = _lab(px_rgb)               # all distances in Lab: they follow how different colours LOOK
    rng = np.random.default_rng(0)
    sample = px[rng.choice(len(px), min(len(px), 20000), replace=False)]
    # start with more groups than wanted: grey edge shades get their own groups (and are dropped as
    # fringes) instead of swallowing a small distinct colour such as a collar; then merge down to k.
    # The start: the picture's colour PEAKS (the flat colours that cover areas - white AND a pale skin
    # tone both), then the colours farthest from those (a small distinct patch); never only extremes,
    # which would spend every group on dark edge shades and leave white and beige in one
    centres = _colour_peaks(sample, k + 3)
    while len(centres) < k + 3:
        d = np.min([((sample - c) ** 2).sum(1) for c in centres], axis=0)
        centres.append(sample[int(np.argmax(d))])
    c = np.array(centres)
    for _ in range(15):
        lab = np.argmin(((sample[:, None, :] - c[None]) ** 2).sum(2), axis=1)
        c = np.array([sample[lab == i].mean(0) if (lab == i).any() else c[i] for i in range(len(c))])

    def same(a, b) -> bool:
        """Two centres are shades of ONE colour: close overall and of the same tint."""
        return (np.linalg.norm(c[a] - c[b]) < IMAGE_SAME_DE
                and np.linalg.norm(c[a][1:] - c[b][1:]) < IMAGE_SAME_CHROMA)

    def assign(c):
        """Each pixel to its colour. A pixel far from every colour but on the way between two of them (the
        soft edge where black meets white, compression blur) belongs to one of THOSE two - never to a
        third colour that happens to be nearest (that would paint a tan rim around every black line)."""
        d2 = ((px[:, None, :] - c[None]) ** 2).sum(2)
        lab = np.argmin(d2, axis=1)
        far = np.sqrt(d2[np.arange(len(px)), lab]) > IMAGE_BLEND_DE * 1.5
        if far.any() and len(c) > 2:
            q = px[far]
            best = np.full(len(q), np.inf)
            pick = lab[far].copy()
            for a in range(len(c)):
                for b in range(a + 1, len(c)):
                    ab = c[b] - c[a]
                    t = np.clip(((q - c[a]) @ ab) / max(float(ab @ ab), 1e-9), 0, 1)
                    dist = np.sqrt((((c[a] + t[:, None] * ab) - q) ** 2).sum(1))
                    better = dist < best
                    best = np.where(better, dist, best)
                    pick = np.where(better, np.where(t < 0.5, a, b), pick)
            lab = lab.copy()
            lab[far] = np.where(best < IMAGE_BLEND_DE, pick, lab[far])
        # a clearly tinted pixel (skin, a pale blue) never joins a NEUTRAL colour (white, grey, black)
        # while a tinted colour exists: a face's light skin stays skin, not white patches
        chroma_c = np.hypot(c[:, 1], c[:, 2])
        neutral = (chroma_c < IMAGE_NEUTRAL) & (c[:, 0] > 60)     # white / light grey (dark eyes may be black)
        if neutral.any() and (~neutral).any():
            tinted = (np.hypot(px[:, 1], px[:, 2]) > IMAGE_TINTED) & neutral[lab]
            if tinted.any():
                cols = np.nonzero(~neutral)[0]
                d = ((px[tinted][:, None, :] - c[cols][None]) ** 2).sum(2)
                lab = lab.copy()
                lab[tinted] = cols[np.argmin(d, axis=1)]
        labels = np.full(mask.shape, -1, dtype=np.int16)
        labels[mask] = lab
        return lab, labels

    def thickness(labels, i):
        """Mean width of colour i in pixels (area / border length): fringes are 1-2 px wide. Measured
        after a 3x3 majority filter, like the traced result (stray single pixels do not count)."""
        m0 = (labels == i).astype(np.int8)
        pad = np.pad(m0, 1)
        votes = sum(pad[dy:dy + m0.shape[0], dx:dx + m0.shape[1]] for dy in range(3) for dx in range(3))
        m = votes >= 5
        if not m.any():
            return 0.0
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
                if 0.1 < t < 0.9 and np.linalg.norm(c[a] + t * ab - c[i]) < IMAGE_BLEND_DE:
                    return True
        return False

    while True:
        lab, labels = assign(c)
        share = np.bincount(lab, minlength=len(c)) / len(px)
        def merge_closest():
            nonlocal c
            # too many colours: a blend between two others (grey between black and white - compression,
            # soft edges) goes first; only then the smaller of the two closest colours
            blends = [i for i in range(len(c)) if between(i)]
            if blends:
                c = np.delete(c, min(blends, key=lambda i: share[i]), axis=0)
                return
            halos = [i for i in range(len(c)) if share[i] < IMAGE_MIN_SHARE and thickness(labels, i) < 3.0]
            if halos:                    # a thin rim along edges (background blending in): not a colour
                c = np.delete(c, min(halos, key=lambda i: share[i]), axis=0)
                return
            pairs = [(np.linalg.norm(c[a] - c[b]), a, b) for a in range(len(c)) for b in range(a + 1, len(c))]
            _, a, b = min(pairs)
            # the smaller of the two joins the bigger, whose colour stays exactly as in the picture
            c = np.delete(c, b if share[a] >= share[b] else a, axis=0)

        if exact:
            if len(c) > 1 and share.min() == 0:
                c = np.delete(c, int(np.argmin(share)), axis=0)
                continue
            fringe = [i for i in range(len(c)) if len(c) > k and thickness(labels, i) < 2.5 and between(i)]
            if fringe:
                c = np.delete(c, fringe[0], axis=0)
                continue
            if len(c) > k:
                merge_closest()
                continue
            break
        if prefer:
            pairs = [(np.linalg.norm(c[a] - c[b]), a, b) for a in range(len(c)) for b in range(a + 1, len(c))]
            dup = next(((d, a, b) for d, a, b in sorted(pairs) if same(a, b)), None)
            if dup:                                          # the same colour (shades of it) twice
                c = np.delete(c, dup[2], axis=0)
                continue
            if len(c) > 1 and share.min() < 0.004:           # scattered noise
                c = np.delete(c, int(np.argmin(share)), axis=0)
                continue
            fringe = [i for i in range(len(c)) if len(c) > 2 and thickness(labels, i) < 2.5 and between(i)]
            if fringe:
                c = np.delete(c, fringe[0], axis=0)
                continue
            if len(c) > k:
                merge_closest()
                continue
            break
        pairs = [(np.linalg.norm(c[a] - c[b]), a, b) for a in range(len(c)) for b in range(a + 1, len(c))]
        close = next(((d, a, b) for d, a, b in sorted(pairs) if same(a, b)), None)
        if close:
            _, a, b = close
            c[a] = (c[a] * share[a] + c[b] * share[b]) / max(share[a] + share[b], 1e-9)
            c = np.delete(c, b, axis=0)
            continue
        # a rare colour goes unless it is a solid patch (a collar, an eye): noise and slivers are no colour
        rare = [i for i in range(len(c)) if len(c) > 1 and (share[i] < 0.004 or (
            share[i] < IMAGE_MIN_SHARE and thickness(labels, i) < 3.0))]
        if rare:
            c = np.delete(c, min(rare, key=lambda i: share[i]), axis=0)
            continue
        fringe = [i for i in range(len(c)) if len(c) > 2 and thickness(labels, i) < 2.5 and between(i)]
        if fringe:
            c = np.delete(c, fringe[0], axis=0)
            continue
        if len(c) > k:
            merge_closest()
            continue
        break
    # each colour as it really is in the picture: its dominant shade (the most common one among its own
    # pixels) - the base colour of a drawing, not an average pulled towards its shadows and highlights
    lab_all = labels[mask]
    c_rgb = []
    for i in range(len(c)):
        sel = lab_all == i
        if not sel.any():
            c_rgb.append([0, 0, 0])
            continue
        own = sel & (np.sqrt(((px - c[i]) ** 2).sum(1)) < IMAGE_SAME_DE)   # its own shades, not edge blends
        if own.sum() >= 20:
            sel = own
        bins = np.floor(px[sel] / 6.0).astype(np.int32)
        keys, inv, counts = np.unique(bins, axis=0, return_inverse=True, return_counts=True)
        top = inv.reshape(-1) == int(np.argmax(counts))
        c_rgb.append(px_rgb[sel][top].mean(0))
    return np.array(c_rgb), labels


def _is_skin(lab) -> bool:
    """A skin tone (any complexion lighter than deep brown): warm hue, moderate colour."""
    import math

    L, a, b = (float(v) for v in lab)
    chroma, hue = math.hypot(a, b), math.degrees(math.atan2(b, a))
    return L > 45 and 8 <= chroma <= 45 and 25 <= hue <= 80 and a > 3


def _skin_filament(lab) -> bool:
    """A filament a face can be printed in: light and softly warm (beige, peach, sand) - not orange."""
    import math

    L, a, b = (float(v) for v in lab)
    chroma, hue = math.hypot(a, b), math.degrees(math.atan2(b, a))
    return L > 62 and 8 <= chroma <= 45 and 20 <= hue <= 95


def _merged_shade(px_rgb):
    """The colour a group of pixels is shown in: its dominant shade; when the group holds two or more
    distinct shades (two colours of the picture merged), the skin tone among them if there is one, else
    the biggest of them."""
    import numpy as np

    if len(px_rgb) < 50:
        return None
    px = _lab(px_rgb.astype(float))
    peaks = _colour_peaks(px, 4, share=0.06, apart=15.0)
    if len(peaks) < 2:                               # one colour: its dominant shade stays
        return None
    skin = [p for p in peaks if _is_skin(p)]
    if not skin or _is_skin(peaks[0]):
        return None
    pick = skin[0]
    near = np.sqrt(((px - pick) ** 2).sum(1)) < 8.0
    return px_rgb[near].mean(0) if near.sum() >= 20 else px_rgb.mean(0)


def _clean_blotches(labels, mask, centres):
    """Small islands of a light colour inside another colour (the white glints a photo-like face or
    hand leaves after splitting into a few colours) join the colour around them. Dark islands stay -
    eyes, pupils and line ends are details - and so does anything ringed by a dark line (a shirt
    button, a letter's counter)."""
    import numpy as np
    from scipy import ndimage

    total = int(mask.sum())
    if not total:
        return labels
    small = max(12, int(0.0025 * total))
    light = _lab(np.asarray(centres, dtype=float))[:, 0]
    dark = int(np.argmin(light))
    out = labels.copy()
    ring = ndimage.generate_binary_structure(2, 2)
    for c in range(len(centres)):
        if c == dark:
            continue
        comp, n = ndimage.label(out == c)
        if not n:
            continue
        sizes = ndimage.sum(np.ones_like(comp), comp, index=np.arange(1, n + 1))
        for k in np.nonzero(sizes < small)[0]:
            part = comp == k + 1
            edge = ndimage.binary_dilation(part, ring) & ~part
            around = out[edge]
            around = around[around >= 0]
            if not len(around):
                continue
            vals, cnt = np.unique(around, return_counts=True)
            major = int(vals[np.argmax(cnt)])
            if major == dark or major == c or cnt.max() < 0.6 * len(around):
                continue
            if light[c] < light[major] + 5:          # only a glint (lighter than around): a dark letter stays
                continue
            out[part] = major
    return out


def _colour_peaks(px, n: int, share: float = 0.01, apart: float = 10.0) -> list:
    """Up to n flat colours of a picture (Lab pixels): the fullest cells of a coarse Lab histogram, each
    at least `apart` from the ones taken, each covering at least `share` of the pixels."""
    import numpy as np

    cell = np.floor(px / 6.0).astype(np.int32)
    keys, inv, counts = np.unique(cell, axis=0, return_inverse=True, return_counts=True)
    inv = inv.reshape(-1)
    order = np.argsort(-counts)
    out: list = []
    for j in order:
        if counts[j] < share * len(px) or len(out) >= n:
            break
        centre = px[inv == j].mean(0)
        if all(np.linalg.norm(centre - c) >= apart for c in out):
            out.append(centre)
    return out


def _lab(rgb):
    """sRGB (0-255, any shape ...x3) -> CIE Lab: distances there match how different colours look."""
    import numpy as np

    c = np.asarray(rgb, dtype=float) / 255.0
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = c @ m.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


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
        mask = ~_background(rgb)
    if invert:
        mask = ~mask
    mask = _drop_strays(mask)
    if mask.mean() < 0.005:
        raise ValueError("לא נמצא ציור בתמונה. נסו תמונה של ציור על רקע אחיד או שקוף.")
    limit = max(1, min(MAX_SVG_COLOURS, limit))
    pal = [h for _, h in (stock or []) if _rgb(h)]
    # smooth photo noise a little before deciding colours (edges stay sharp with a median)
    rgb = np.asarray(Image.fromarray(rgb.astype(np.uint8)).filter(ImageFilter.MedianFilter(3))).astype(np.int16)
    # the picture's OWN colours (as many as it really has, at most the limit); each becomes its own
    # layer and gets its own filament later, so the result stays as close to the picture as possible
    # by default 3 colours (detail), or 4 when the picture really has 4 different colours
    real = len(_picture_colours(rgb, mask, limit)[0])
    if want:                                   # the customer's count; `detected` stays the picture's own
        centres, labels = _picture_colours(rgb, mask, min(want, limit), exact=True)
        real = len(_picture_colours(rgb, mask, min(limit, 4 if real >= 4 else 3), prefer=True)[0])
    else:
        centres, labels = _picture_colours(rgb, mask, min(limit, 4 if real >= 4 else 3), prefer=True)
    detected = real if want else len(centres)
    # tidy the colour map: a 3x3 majority filter removes single stray pixels on colour edges
    lab_img = Image.fromarray((labels + 1).astype(np.uint8)).filter(ImageFilter.ModeFilter(3))
    labels = np.asarray(lab_img).astype(np.int16) - 1
    labels[~mask] = -1
    labels = _absorb_rim(labels, mask)
    labels = _clean_blotches(labels, mask, centres)
    order = sorted(range(len(centres)), key=lambda i: -(labels == i).sum())
    # a colour that is really two merged ones (more colours in the picture than can be printed: orange
    # hair and a pale skin) is shown as ONE of them, never as a shade of neither: a face's skin tone
    # first (a face must not turn orange), else its biggest shade
    shades = [_merged_shade(rgb[labels == i]) for i in range(len(centres))]
    centres = [centres[i] if shades[i] is None else shades[i] for i in range(len(centres))]
    hexes = ["#%02X%02X%02X" % tuple(int(round(v)) for v in centres[i]) for i in order]
    if pal:                                    # a face is printed in a skin-friendly filament
        for n, i in enumerate(order):
            lab = _lab(np.asarray(centres[i], dtype=float))
            if _is_skin(lab):
                soft = [h for h in pal if _skin_filament(_lab(np.array(_rgb(h), dtype=float)))
                        and h not in hexes]
                if soft:
                    hexes[n] = min(soft, key=lambda h: _de2000(lab, _lab(np.array(_rgb(h), dtype=float))))
    # a very busy picture is simplified automatically (smaller specks left out, smoother outlines) -
    # the figure and its main details stay; only if even that is not enough is it refused
    for min_area, smooth in ((24.0, 0.25), (80.0, 0.5), (200.0, 0.9), (480.0, 1.4)):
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
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" data-pz-picture="1" viewBox="0 0 {w} {h}">'
           f'{"".join(paths)}</svg>')
    check_drawing(svg)
    layers = svg_color_layers(svg, stock, limit) if stock else [("", svg)]
    colours = [c for c, _ in layers] if len(layers) > 1 else []
    if not want:
        detected = max(1, len(colours))           # what the default split really gave
    # preview: the figure in the filament colours it will be printed in, on white
    out = np.full((h, w, 3), 255, dtype=np.uint8)
    fil = assign_filaments([(_rgb(hexes[n]), float((mask if n == 0 else labels == i).sum()))
                            for n, i in enumerate(order)], pal) if pal else {}
    for n, i in enumerate(order):
        sel = mask if n == 0 else (labels == i)
        out[sel] = _rgb(fil.get(_rgb(hexes[n]), hexes[n]))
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
    import math

    from printyz_clicker.geometry.symbols import svg_xs

    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "d.svg"
        f.write_text(svg, encoding="utf-8")
        try:
            xs, _ = svg_xs(str(f), normalise=True)
        except Exception as e:  # noqa: BLE001
            raise ValueError("לא הצלחנו לקרוא את הציור: " + str(e).split(" / ")[0]) from e
    k = CHECK_SIZE / 10.0                                     # normalised to a 10-unit box
    # specks and hair-thin slivers do not count - they are left out when the clicker is built
    faces = [x for x in xs.decompose() if x.area() > 0]
    if not faces:
        raise ValueError("לא נמצאו צורות מלאות בקובץ.")

    def width(x):
        per = sum(math.dist(p[i], p[(i + 1) % len(p)]) for p in x.to_polygons() for i in range(len(p)))
        return 2 * x.area() / per * k if per > 0 else 0.0

    real = [x for x in faces if x.area() * k * k >= 1.0 and width(x) >= MIN_LINE]
    if not real:
        raise ValueError("הציור מורכב רק מנקודות או קווים זעירים שלא יודפסו. נסו ציור עם צורות גדולות יותר.")
    if sum(x.area() for x in real) < 0.9 * sum(x.area() for x in faces):  # more than specks would be lost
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
