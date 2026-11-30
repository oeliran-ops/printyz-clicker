"""Marker profiles: the sizes of a bought paint marker that the roller kit is built around.

Everything about the head, the handle and the wheel width is derived from these numbers, so a new
marker is a new profile (measured with calipers), not new code. MEASURED = caliper on the real marker;
VERIFY = estimate until measured / test-printed. The website keeps its own editable catalog (admin);
these are the defaults it starts from.

Axis convention (along the marker): body -> collar -> neck -> tip. The body's front shoulder (where
the body steps down to the collar) locates the marker in the head.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields, replace


@dataclass(frozen=True)
class MarkerProfile:
    id: str
    name: str
    body_d: float            # largest diameter of the body
    length: float            # back end -> tip end, cap off, tip as used (after cutting)
    collar_d: float          # the narrower part in front of the body
    collar_len: float
    neck_d: float            # the narrow neck the tip comes out of
    neck_len: float
    tip_width: float         # flat (cut) tip: across the wheel
    tip_thickness: float     # flat tip: along the rolling direction
    tip_protrusion: float    # tip length out of the neck (after cutting)
    inks: tuple = ()         # (name, hex) colours available for this marker
    wheel_diameters: tuple = (30.0, 36.0, 40.0, 45.0)   # face diameters offered with this marker
    default_diameter: float = 36.0
    notes: str = ""
    measured: tuple = field(default=())                  # names of the fields measured with calipers

    @property
    def body_len(self) -> float:
        return self.length - self.collar_len - self.neck_len - self.tip_protrusion

    @property
    def wheel_width(self) -> float:
        """The wheel is as wide as the tip: only what the tip touches gets ink."""
        return round(self.tip_width, 2)

    def unverified(self) -> list[str]:
        geo = ("body_d", "length", "collar_d", "collar_len", "neck_d", "neck_len", "tip_width",
               "tip_thickness", "tip_protrusion")
        return [f for f in geo if f not in self.measured]

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "MarkerProfile":
        names = {f.name for f in fields(cls)}
        d = {k: v for k, v in d.items() if k in names}
        for k in ("inks", "wheel_diameters", "measured"):
            if k in d:
                d[k] = tuple(tuple(x) if isinstance(x, list) else x for x in d[k])
        return cls(**d)

    def with_(self, **kw) -> "MarkerProfile":
        return replace(self, **kw)


POSCA_PC8K = MarkerProfile(
    id="posca-pc8k",
    name="Posca PC-8K",
    body_d=24.04,            # MEASURED (caliper 24.04 / 24.01 at the front band; JetPens lists 24.1)
    # 115.22 MEASURED cap off with the factory chisel tip; the chisel is cut flat by ~2 mm (VERIFY):
    length=115.22 - 2.0,
    collar_d=20.27,          # MEASURED: the narrower glossy part in front of the body
    collar_len=15.5,         # VERIFY: from the side photo with the caliper scale (+-1 mm)
    neck_d=12.48,            # MEASURED: the narrow neck the tip comes out of
    neck_len=9.0,            # VERIFY: from the side photo with the caliper scale (+-1 mm)
    tip_width=8.00,          # MEASURED without pressing (7.69 when the soft tip was squeezed)
    tip_thickness=6.90,      # MEASURED: the tip's narrow side (along the rolling direction)
    tip_protrusion=5.0,      # VERIFY: ~7 from the photo, minus the ~2 mm cut; the rear cap absorbs the rest
    inks=(("שחור", "#1A1A1A"),),
    notes="Chisel tip cut flat by the shop. Capped length 122.60 MEASURED.",
    measured=("body_d", "collar_d", "neck_d", "tip_width", "tip_thickness"),
)

MARKERS: dict[str, MarkerProfile] = {POSCA_PC8K.id: POSCA_PC8K}
DEFAULT_MARKER = POSCA_PC8K.id
