"""Text lines as real glyph outlines, shared by the generators that print free text (shape clicker,
roller stamp, ...). Hebrew is drawn right to left with a minimal bidi: the font engine lays glyphs out
left to right, so each line is put in visual order first."""

from __future__ import annotations

import re

HEBREW = r"[֐-׿]"
LINE_GAP = 1.4          # gap between stacked lines, in font units (font size 10): a tight block of text


def visual_order(text: str) -> str:
    """Minimal bidi for one line: Hebrew runs are reversed and the run order flips, digits/Latin keep
    their own order (the font engine draws characters left to right)."""
    if not re.search(HEBREW, text):
        return text
    runs = re.findall(r"[֐-׿\s]+|[^֐-׿\s]+", text)
    out = []
    for r in reversed(runs):
        out.append(r[::-1] if re.search(HEBREW, r) else r)
    return "".join(out)


def text_lines(text: str, max_lines: int = 3) -> list[str]:
    """The non-empty, stripped lines of `text` (at most max_lines)."""
    return [ln.strip() for ln in text.strip().splitlines() if ln.strip()][:max_lines]


def text_lines_sketch(text: str, font_path: str = "", max_lines: int = 3, line_gap: float = LINE_GAP,
                      font_size: float = 10.0):
    """The text lines stacked top to bottom, each centred, `line_gap` apart measured on the real glyphs
    (so every font gets the same tight, even spacing - no tall gap between the lines). None if empty."""
    from build123d import Align, Pos, Sketch, Text

    from ..geometry.lettering import merged_outline

    parts = []
    for ln in text_lines(text, max_lines):
        one = merged_outline(Text(visual_order(ln), font_size=font_size, font_path=font_path or None,
                                  align=(Align.CENTER, Align.CENTER)))
        if one is not None and one.faces():
            parts.append(Sketch(one.faces()))
    if not parts:
        return None
    sk, y = Sketch(), 0.0
    for one in parts:
        bb = one.bounding_box()
        sk += Pos(-bb.center().X, y - bb.max.Y) * one
        y -= bb.size.Y + line_gap
    return Sketch(sk.faces())
