"""Add local font files (e.g. the Culmus Hebrew fonts from the Debian package) to the bundled catalog,
through the same print checks as add_fonts.py: stroke >= MIN_STROKE at 9 mm letter height, few
islands, and every glyph builds a valid flush legend. Hebrew-only fonts are allowed (checked on the
Hebrew letters only). Files that fail are reported and not added.

Run:  python tools/add_local_fonts.py <file.ttf>:<dir>:<family>:<category>:<license> ...
      license file: put <dir>.LICENSE.txt next to the fonts yourself.
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fontTools.ttLib import TTFont  # noqa: E402
from fontTools.ttLib.removeOverlaps import removeOverlaps  # noqa: E402

import glyph_check as gc  # noqa: E402
import screen_fonts as sf  # noqa: E402

FONTS = gc.FONTS


def add_one(src: str, d: str, family: str, cat: str, lic: str) -> dict | None:
    font = TTFont(src)
    w = int(font["OS/2"].usWeightClass)
    path = FONTS / f"{d}-{w}.ttf"
    try:
        removeOverlaps(font)
    except Exception as e:  # noqa: BLE001
        print(f"  overlap removal failed for {d}: {e}")
    font.save(path)
    cm = sf.cmap(str(path))
    e = {"dir": d, "family": family, "weight": w, "file": path.name, "category": cat, "license": lic,
         "hebrew": all(ord(c) in cm for c in sf.HEB), "latin": all(ord(c) in cm for c in sf.LAT)}
    sample = (sf.SAMPLE_HEB if e["hebrew"] else "") + (sf.SAMPLE_LAT if e["latin"] else "")
    e["stroke_mm"], e["islands"] = sf.stroke_and_islands(str(path), sample)
    ok = (e["hebrew"] or e["latin"]) and e["stroke_mm"] >= sf.MIN_STROKE and e["islands"] <= sf.MAX_ISLANDS
    if ok:
        saved = gc.LAT
        if not e["latin"]:
            gc.LAT = ""                         # a Hebrew-only font: its Hebrew letters are checked
        try:
            _, bad = gc.check_font(e)
        finally:
            gc.LAT = saved
        ok = not bad
        e["status"] = "ok" if ok else f"glyphs failed: {''.join(bad)[:20]}"
    else:
        e["status"] = "thin" if e["stroke_mm"] < sf.MIN_STROKE else "rejected"
    print(f"{family:24s} {w:4d} heb={int(e['hebrew'])} lat={int(e['latin'])} stroke={e['stroke_mm']:.2f} "
          f"islands={e['islands']} -> {e['status']}", flush=True)
    if not ok:
        path.unlink(missing_ok=True)
        return None
    return e


def main(args: list[str]) -> int:
    cat_path = FONTS / "catalog.json"
    catalog = json.loads(cat_path.read_text("utf-8"))
    have = {(e["dir"], e["weight"]) for e in catalog}
    for spec in args:
        src, d, family, cat, lic = spec.split(":")
        e = add_one(src, d, family, cat, lic)
        if e and (e["dir"], e["weight"]) not in have:
            catalog.append(e)
    cat_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=1), "utf-8")
    _ = shutil
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
