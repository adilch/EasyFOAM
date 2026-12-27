"""Formulas from the hydraulics handbooks that a report sets the results against: weirs and culverts.

Plain arithmetic in SI units, with the source named next to each formula. Nothing here knows about projects or
results: :mod:`easyfoam.report` brings the two together.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

G = 9.81

# --- weirs -----------------------------------------------------------------------------------------------------
#
# A weir across the whole channel passes Q = C·B·H^1.5. What C is depends on how long the crest is along the flow,
# compared with the head on it (H/L): on a long crest the water runs parallel and passes through critical depth
# (a broad crest); over a thin plate the nappe springs clear of it.

SHARP_FROM = 1.5  # H/L above which the nappe springs clear of the crest: it acts as a thin plate
BROAD_TO = 0.4  # H/L up to which the flow runs parallel on the crest: a broad crest
BROAD_FROM = 0.08  # H/L below which friction along the crest counts
THIN_PLATE_MOST = 2.5  # H/P up to which the thin-plate formula was measured
BROAD_SHARE = (0.80, 1.00)  # of the frictionless value: what square-edged to well-rounded broad crests reach
BROAD_SQUARE = 0.85  # about what a square-edged broad crest reaches
OGEE_RANGE = (0.4, 1.33)  # H/Hd in which the correction for heads other than the design head is used
OGEE_POWER = 0.12


def velocity_head(discharge: float, width: float, depth: float, g: float = G) -> float:
    """V²/2g of the flow approaching through a rectangular section."""
    if width <= 0 or depth <= 0:
        return 0.0
    return (discharge / (width * depth)) ** 2 / (2 * g)


def thin_plate_cd(head: float, height: float) -> float:
    """Discharge coefficient of a thin-plate weir across the full width of the channel.

    Kindsvater and Carter (1957), as the lines of their figure for a weir without end contractions are written:
    Cd = 0.602 + 0.075 h/P in Q = Cd·(2/3)·sqrt(2g)·B·h^1.5, with h the head measured upstream and P the height
    of the crest above the bed. The nappe must have air below it.
    """
    return 0.602 + 0.075 * head / height


def weir_c(cd: float, g: float = G) -> float:
    """C in Q = C·B·H^1.5 for a discharge coefficient Cd."""
    return cd * (2.0 / 3.0) * math.sqrt(2 * g)


def broad_crest_c(g: float = G) -> float:
    """C in Q = C·B·H^1.5 for critical flow over a level crest without losses, H being the total head: 1.705 in SI."""
    return (2.0 / 3.0) ** 1.5 * math.sqrt(g)


def ogee_c(head: float, design_head: float, at_design: float) -> float:
    """C of an ogee crest at a head other than its design head.

    The coefficient at the design head, scaled with (H/Hd)^0.12: the crest passes less per metre of head below
    its design head and more above it, as the design charts for ogee crests show. H is the total head.
    """
    return at_design * (head / design_head) ** OGEE_POWER


def crest_kind(head: float, length: float) -> str:
    """What a crest of the given length along the flow acts as under this head: long, broad, short or sharp."""
    if length <= 0:
        return "sharp"
    ratio = head / length
    if ratio >= SHARP_FROM:
        return "sharp"
    if ratio > BROAD_TO:
        return "short"
    return "broad" if ratio >= BROAD_FROM else "long"


# --- culverts ----------------------------------------------------------------------------------------------------
#
# FHWA Hydraulic Design Series 5, "Hydraulic Design of Highway Culverts": the headwater is the higher of what the
# inlet needs to take the flow in (inlet control) and what the barrel and the tailwater need to pass it on
# (outlet control).

KU = 1.811  # turns Q/(A·D^0.5) in SI units into the US customary units the inlet constants were fitted in
UNSUBMERGED_TO = 3.5  # Ku·Q/(A·D^0.5) up to which the inlet acts as a weir
SUBMERGED_FROM = 4.0  # ... and from which it acts as an orifice; in between the two are joined
SLOPE_TERM = -0.5  # times the slope of the barrel, for inlets that are not mitred
ENTRANCE_LOSS = 0.5  # ke of a square-edged inlet in a headwall
SMOOTH_N = 0.010  # Manning's n of a hydraulically smooth barrel


@dataclass(frozen=True)
class Inlet:
    """Constants of the inlet-control equations of HDS-5 (unsubmerged form 1, and submerged)."""

    name: str
    k: float
    m: float
    c: float
    y: float


BOX_HEADWALL = Inlet("box in a headwall at 90°, square edges", 0.061, 0.75, 0.0400, 0.80)
PIPE_HEADWALL = Inlet("pipe with a square edge in a headwall", 0.0098, 2.0, 0.0398, 0.67)


@dataclass(frozen=True)
class Barrel:
    """One barrel of a culvert: a box ``span`` wide and ``rise`` high, or a pipe of diameter ``span``."""

    span: float
    rise: float
    circular: bool = False

    def __post_init__(self) -> None:
        if self.span <= 0 or self.rise <= 0:
            raise ValueError("a barrel needs a span and a rise above zero")

    @property
    def height(self) -> float:
        return self.span if self.circular else self.rise

    def section(self, depth: float) -> tuple[float, float, float]:
        """Flow area, width of the water surface and wetted perimeter at a depth (full above the crown)."""
        d = self.height
        y = min(max(depth, 0.0), d)
        if not self.circular:
            full = y >= d
            return self.span * y, 0.0 if full else self.span, 2 * (self.span + y) if full else self.span + 2 * y
        theta = 2 * math.acos(max(-1.0, min(1.0, 1 - 2 * y / d)))  # angle the water surface subtends at the centre
        return d * d / 8 * (theta - math.sin(theta)), d * math.sin(theta / 2), d * theta / 2

    @property
    def area(self) -> float:
        return self.section(self.height)[0]

    @property
    def hydraulic_radius(self) -> float:
        area, _top, perimeter = self.section(self.height)
        return area / perimeter

    def critical_depth(self, discharge: float, g: float = G) -> float:
        """The depth at which the discharge passes at the least energy; the full height if it cannot within it."""
        d, q = self.height, abs(discharge)
        if q <= 0:
            return 0.0
        if not self.circular:
            return min(d, (q * q / (g * self.span**2)) ** (1.0 / 3.0))

        def excess(y: float) -> float:  # Q²·T − g·A³: above zero while the flow is still supercritical
            area, top, _p = self.section(y)
            return q * q * top - g * area**3

        low, high = 1e-9 * d, 0.999 * d
        if excess(high) > 0:
            return d
        for _ in range(80):
            middle = 0.5 * (low + high)
            low, high = (middle, high) if excess(middle) > 0 else (low, middle)
        return 0.5 * (low + high)

    def critical_head(self, discharge: float, g: float = G) -> float:
        """Hc = dc + Vc²/2g: the specific energy at critical depth."""
        dc = self.critical_depth(discharge, g)
        area = self.section(dc)[0]
        return dc + (discharge / area) ** 2 / (2 * g) if area > 0 else 0.0

    def intensity(self, discharge: float) -> float:
        """Ku·Q/(A·D^0.5): how hard the barrel is loaded, the number HDS-5 works with."""
        return KU * abs(discharge) / (self.area * math.sqrt(self.height))


def inlet_for(barrel: Barrel) -> Inlet:
    return PIPE_HEADWALL if barrel.circular else BOX_HEADWALL


def inlet_control(discharge: float, barrel: Barrel, inlet: Inlet | None = None, slope: float = 0.0,
                  g: float = G) -> float:  # fmt: skip
    """Headwater above the invert of the inlet that the inlet needs to take in the discharge of one barrel, m.

    HDS-5: HW/D = Hc/D + K·X^M − 0.5 S while the inlet acts as a weir (X = Ku·Q/(A·D^0.5) up to 3.5), and
    HW/D = c·X² + Y − 0.5 S once it is submerged (X from 4.0); in between, a straight line joins the two.
    """
    inlet = inlet or inlet_for(barrel)
    d = barrel.height
    load = barrel.intensity(discharge)

    def weir(x: float) -> float:
        q = x * barrel.area * math.sqrt(d) / KU
        return barrel.critical_head(q, g) / d + inlet.k * x**inlet.m + SLOPE_TERM * slope

    def orifice(x: float) -> float:
        return inlet.c * x * x + inlet.y + SLOPE_TERM * slope

    if load <= UNSUBMERGED_TO:
        ratio = weir(load)
    elif load >= SUBMERGED_FROM:
        ratio = orifice(load)
    else:
        share = (load - UNSUBMERGED_TO) / (SUBMERGED_FROM - UNSUBMERGED_TO)
        ratio = (1 - share) * weir(UNSUBMERGED_TO) + share * orifice(SUBMERGED_FROM)
    return ratio * d


def outlet_control(discharge: float, barrel: Barrel, length: float, tailwater: float, n: float = SMOOTH_N,
                   slope: float = 0.0, ke: float = ENTRANCE_LOSS, g: float = G) -> float:  # fmt: skip
    """Headwater above the invert of the inlet that the barrel and the tailwater need, m, for one barrel.

    HDS-5, barrel flowing full: HW = h0 + (1 + ke)·V²/2g + n²·L·V²/R^(4/3) − L·S, where h0 is the tailwater depth
    above the invert of the outlet, or (dc + D)/2 if that is higher. It is close as long as the headwater stands
    above three quarters of the height of the barrel.
    """
    d = barrel.height
    speed = abs(discharge) / barrel.area
    start = max(tailwater, 0.5 * (barrel.critical_depth(discharge, g) + d))
    losses = (1 + ke) * speed * speed / (2 * g) + n * n * length * speed * speed / barrel.hydraulic_radius ** (4.0 / 3.0)
    return start + losses - length * slope


@dataclass(frozen=True)
class Headwater:
    """What a culvert needs upstream to pass a discharge, and which end of it decides."""

    inlet: float  # m above the invert of the inlet, under inlet control
    outlet: float  # ... under outlet control
    intensity: float  # Ku·Q/(A·D^0.5)
    height: float  # D of the barrel

    @property
    def depth(self) -> float:
        return max(self.inlet, self.outlet)

    @property
    def control(self) -> str:
        return "inlet" if self.inlet >= self.outlet else "outlet"

    @property
    def close(self) -> bool:
        """The two differ by less than a tenth: either may decide."""
        return abs(self.inlet - self.outlet) < 0.1 * self.depth

    @property
    def submerged(self) -> bool:
        return self.depth > 1.2 * self.height


def headwater(discharge: float, barrel: Barrel, length: float, tailwater: float, n: float = SMOOTH_N,
              slope: float = 0.0, g: float = G) -> Headwater:  # fmt: skip
    """The headwater of one barrel under both controls (HDS-5)."""
    return Headwater(
        inlet_control(discharge, barrel, slope=slope, g=g),
        outlet_control(discharge, barrel, length, tailwater, n, slope, g=g),
        barrel.intensity(discharge),
        barrel.height,
    )


# --- hydraulic jumps ---------------------------------------------------------------------------------------------


def jump_loss(y1: float, y2: float) -> float:
    """Head lost in a hydraulic jump between its two sequent depths on a level floor (Bélanger): (y2 − y1)³/(4·y1·y2)."""
    return (y2 - y1) ** 3 / (4 * y1 * y2)


def entering_energy(y1: float, froude: float) -> float:
    """Specific energy of the flow entering a jump: y1·(1 + Fr1²/2)."""
    return y1 * (1 + 0.5 * froude * froude)
