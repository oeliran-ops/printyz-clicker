"""The standard filament palette (the same 16 swatches as the desktop studio's colour picker)."""

from __future__ import annotations

STANDARD_PALETTE: list[tuple[str, str]] = [
    ("לבן בוהק", "#FFFFFF"),
    ("לבן", "#F2F2F2"),
    ("אפור", "#9AA0A6"),
    ("שחור", "#2B2B2B"),
    ("שחור עמוק", "#000000"),
    ("אדום", "#C62828"),
    ("כתום", "#FF6F00"),
    ("צהוב", "#FFD400"),
    ("ירוק", "#2E7D32"),
    ("טורקיז", "#00A3A3"),
    ("כחול", "#1E5BD8"),
    ("סגול", "#6A1B9A"),
    ("ורוד", "#E91E63"),
    ("חום", "#8D6E63"),
    ("בז'", "#F5DEB3"),
    ("כסוף", "#C0C0C0"),
]


def add_standard_palette(policy) -> int:
    """Add every palette colour the policy lacks (matched by hex), in stock. Returns how many were added.
    Existing colours keep their name and stock flag."""
    from printyz_clicker.config.customer_policy import FilamentColor

    have = {c.hex.upper() for c in policy.colors}
    added = 0
    for name, hex_ in STANDARD_PALETTE:
        if hex_.upper() not in have:
            policy.colors.append(FilamentColor(name, hex_, True))
            added += 1
    # keep the palette order for a tidy picker
    order = {h.upper(): i for i, (_, h) in enumerate(STANDARD_PALETTE)}
    policy.colors.sort(key=lambda c: order.get(c.hex.upper(), len(order)))
    return added
