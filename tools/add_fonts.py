"""Add specific Google Fonts families to the bundled catalog, through the same print checks as
fetch_fonts -> screen_fonts -> glyph_check (stroke >= MIN_STROKE, few islands, every glyph builds a
valid flush legend). Families that fail are reported and not added.

Run:  python tools/add_fonts.py varelaround:ofl:rounded lilitaone:ofl:display ...
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fontTools.ttLib.removeOverlaps import removeOverlaps  # noqa: E402

import fetch_fonts as ff  # noqa: E402
import glyph_check as gc  # noqa: E402
import screen_fonts as sf  # noqa: E402

FONTS = ff.OUT


def add(d: str, lic: str, cat: str, weights: tuple = (400, 700)) -> list[dict]:
    name, files = ff.files_for(d, lic)
    got = {}
    for fn in files:
        data = ff.get(ff.RAW.format(lic=lic, d=d, f=urllib.request.quote(fn)))
        for w, font in ff.static_instances(data, tuple(sorted(set(weights) | {400, 700}))).items():
            got.setdefault(w, font)
    wanted = sorted(got)
    pick = {min(wanted, key=lambda w: abs(w - t)) for t in weights}
    rows = []
    for w in sorted(pick):
        path = FONTS / f"{d}-{w}.ttf"
        try:
            removeOverlaps(got[w])
        except Exception as e:  # noqa: BLE001
            print(f"  overlap removal failed for {d}-{w}: {e}")
        got[w].save(path)
        cm = sf.cmap(str(path))
        e = {"dir": d, "family": name, "weight": w, "file": path.name, "category": cat,
             "license": "OFL-1.1" if lic == "ofl" else "Apache-2.0",
             "hebrew": all(ord(c) in cm for c in sf.HEB), "latin": all(ord(c) in cm for c in sf.LAT)}
        sample = (sf.SAMPLE_HEB if e["hebrew"] else "") + sf.SAMPLE_LAT
        e["stroke_mm"], e["islands"] = sf.stroke_and_islands(str(path), sample)
        ok = e["latin"] and e["stroke_mm"] >= sf.MIN_STROKE and e["islands"] <= sf.MAX_ISLANDS
        if ok:
            _, bad = gc.check_font(e)
            ok = not bad
            e["status"] = "ok" if ok else f"glyphs failed: {''.join(bad)[:20]}"
        else:
            e["status"] = "thin" if e["stroke_mm"] < sf.MIN_STROKE else "rejected"
        print(f"{name:24s} {w:4d} heb={int(e['hebrew'])} stroke={e['stroke_mm']:.2f} islands={e['islands']} -> {e['status']}",
              flush=True)
        if ok:
            rows.append(e)
        else:
            path.unlink(missing_ok=True)
    if rows:
        lic_text = ff.get(ff.RAW.format(lic=lic, d=d, f="OFL.txt" if lic == "ofl" else "LICENSE.txt"))
        (FONTS / f"{d}.LICENSE.txt").write_bytes(lic_text)
    return rows


def main(args: list[str]) -> int:
    cat_path = FONTS / "catalog.json"
    catalog = json.loads(cat_path.read_text("utf-8"))
    have = {(e["dir"], e["weight"]) for e in catalog}
    for spec in args:
        d, lic, cat, *ws = spec.split(":")         # optional weights: dir:lic:category:900
        try:
            for e in add(d, lic, cat, tuple(int(w) for w in ws) or (400, 700)):
                if (e["dir"], e["weight"]) not in have:
                    catalog.append(e)
        except Exception as ex:  # noqa: BLE001
            print(f"skip {d}: {ex}")
    cat_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=1), "utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
