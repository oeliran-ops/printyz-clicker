"""Print files for a roller kit (or any KitResult): one STL per printed part and a Bambu Studio project
with every part on one plate in its print orientation (Part.local), plus preview pictures."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from ...config import print_profile
from ...export.bambu3mf import BObject, BPart, write_bambu_3mf
from ...export.mesh import Mesh, write_stl
from ...validation.printable import check_printable

GAP = 8.0            # mm between parts on the plate


def _footprint(mesh: Mesh) -> tuple[float, float]:
    lo, hi = mesh.vertices.min(axis=0), mesh.vertices.max(axis=0)
    return float(hi[0] - lo[0]), float(hi[1] - lo[1])


def plate_positions(meshes: list[Mesh], bed=print_profile.BED_SIZE) -> list[tuple[float, float]]:
    """Centres on the plate: parts in rows, largest first, the block centred on the bed."""
    order = sorted(range(len(meshes)), key=lambda i: -max(_footprint(meshes[i])))
    rows, row, width, x = [], [], 0.0, 0.0
    for i in order:
        w, d = _footprint(meshes[i])
        if row and x + w > bed[0] - 16:
            rows.append((row, x - GAP))
            row, x = [], 0.0
        row.append((i, x + w / 2, d))
        x += w + GAP
    if row:
        rows.append((row, x - GAP))
    depths = [max(d for _, _, d in r) for r, _ in rows]
    total = sum(depths) + GAP * (len(rows) - 1)
    pos: dict[int, tuple[float, float]] = {}
    y = bed[1] / 2 + total / 2
    for (r, w), dep in zip(rows, depths):
        y_c = y - dep / 2
        for i, xc, _ in r:
            pos[i] = (bed[0] / 2 - w / 2 + xc, y_c)
        y -= dep + GAP
    return [pos[i] for i in range(len(meshes))]


def export_kit(res, folder: Path, name: str = "roller", previews: bool = True) -> dict:
    """Write <folder>/STL/*.stl, <folder>/<name>_bambu.3mf, validation report and PNGs. Refuses to
    write print files when a printed part fails the printability check."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    rep = check_printable(res.printable_parts())
    (folder / "validation_report.md").write_text(rep.to_markdown(), "utf-8")
    if not rep.passed:
        return {"passed": False, "report": rep}
    parts = [p for p in res.printable_parts() if p.local is not None]
    stl = folder / "STL"
    stl.mkdir(exist_ok=True)
    for p in parts:
        write_stl(p.local, stl / f"{name}_{p.name}.stl", p.name)
    colours = list(dict.fromkeys(p.color.upper() for p in parts))
    pos = plate_positions([p.local for p in parts])
    objs = [BObject(f"{name}_{p.name}", [BPart(p.name, p.local, colours.index(p.color.upper()) + 1)], 1, x, y)
            for p, (x, y) in zip(parts, pos)]
    write_bambu_3mf(folder / f"{name}_bambu.3mf", objs, print_profile.load(None), title=name, colors=colours)
    if previews:
        from ...render.preview import render

        render(res, folder / f"{name}_assembled.png", "iso", size=(900, 900))
        render(res, folder / f"{name}_exploded.png", "iso", exploded=True, size=(900, 900))
    (folder / "export_summary.json").write_text(json.dumps({
        "name": name, "parts": [p.name for p in parts], "colours": colours,
        "warnings": list(res.warnings), "validation_passed": rep.passed}, ensure_ascii=False, indent=2), "utf-8")
    return {"passed": True, "report": rep, "folder": folder}


def mesh_bounds(mesh: Mesh) -> np.ndarray:
    return np.vstack([mesh.vertices.min(axis=0), mesh.vertices.max(axis=0)])
