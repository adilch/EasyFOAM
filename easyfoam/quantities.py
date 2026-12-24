"""What the fields of a run are, in words: ``U`` is the velocity in m/s, ``p_rgh`` a pressure in pascals.

OpenFOAM names its fields for programmers and, in runs with one fluid, computes pressures and stresses divided by
the density. :func:`quantity` says what a field is called, in which unit it is shown and by how much its numbers
are multiplied for that; the field keeps its own name in the files, in ParaView and in the code.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from easyfoam.model import Project
from easyfoam.solvers import solver_spec


@dataclass(frozen=True)
class Quantity:
    """A field of the results as people know it."""

    field: str  # its name in OpenFOAM
    name: str  # what it is called here
    unit: str = ""
    about: str = ""  # a sentence on what it means
    factor: float = 1.0  # shown value = value in the file x factor
    limits: tuple[float, float] | None = None  # the range it has by nature, used for the colours
    on_walls: bool = False  # exists only on the walls: there is nothing to see in a slice
    aside: bool = False  # for the solver or for checking, not a result of its own

    @property
    def label(self) -> str:
        """``Velocity [m/s]``"""
        return f"{self.name} [{self.unit}]" if self.unit else self.name

    @property
    def tip(self) -> str:
        """What it means and where to find it in the files."""
        own = f"“{self.field}” in OpenFOAM and ParaView"
        if self.factor != 1.0:
            own += f", where it is divided by the density ({self.factor:g} kg/m³)"
        return f"{self.about} {own}.".strip()

    def number(self, value: float) -> str:
        """A value with its unit, as text."""
        return f"{value:.4g} {self.unit}".strip()


#: the order of the list: what an engineer looks at first, first
_KNOWN: dict[str, dict] = {
    "U": {"name": "Velocity", "unit": "m/s", "about": "How fast the fluid moves; the colours show the speed."},
    "p": {"name": "Pressure", "unit": "Pa", "about": "Pressure above that of the surrounding air."},
    "alpha.water": {"name": "Water fraction", "limits": (0.0, 1.0),
                    "about": "The share of water in each cell: 1 is water, 0 is air, 0.5 the water surface."},
    "p_rgh": {"name": "Pressure minus hydrostatic", "unit": "Pa",
              "about": "The pressure without the weight of the water (ρgh). Where the water rests it is the same at every depth, "
                       "so differences show what drives the flow."},
    "age": {"name": "Age of the water", "unit": "s", "about": "The time since the water entered."},
    "bedShearStress": {"name": "Bed shear stress", "unit": "Pa", "on_walls": True,
                       "about": "The drag of the flow on the bed and the walls. Worked out by EasyFOAM from the density and"},
    "sedimentMobility": {"name": "Sediment mobility", "on_walls": True,
                         "about": "The bed shear stress divided by the stress at which the grains start to move: above 1 "
                                  "they move. Worked out by EasyFOAM from the grain size and"},
    "cavitationIndex": {"name": "Cavitation index", "limits": (0.0, 20.0),
                        "about": "Below about 0.2 surfaces get damaged; above about 1.8 there is no risk. "
                                 "Worked out by EasyFOAM from"},
    "vorticity": {"name": "Vorticity", "unit": "1/s", "about": "How fast the fluid spins about itself."},
    "Q": {"name": "Vortex cores (Q)", "unit": "1/s²", "about": "Above zero the fluid spins more than it shears: a vortex."},
    "k": {"name": "Turbulent energy", "unit": "m²/s²", "about": "The energy of the turbulent fluctuations per kilogram (k)."},
    "nut": {"name": "Turbulent viscosity", "unit": "m²/s", "about": "How strongly the turbulence mixes the flow."},
    "yPlus": {"name": "Wall distance y+", "on_walls": True,
              "about": "How far the first cell is from the wall, in units of the boundary layer. "
                       "With wall functions it should be about 30 to 300."},
    "epsilon": {"name": "Turbulent dissipation", "unit": "m²/s³", "about": "How fast the turbulent energy turns into heat."},
    "omega": {"name": "Turbulent frequency", "unit": "1/s", "about": "Dissipation per unit of turbulent energy (omega)."},
    "nuTilda": {"name": "Turbulence variable", "unit": "m²/s", "about": "What the Spalart-Allmaras model solves for."},
    "wallShearStress": {"name": "Wall shear stress ÷ density", "unit": "m²/s²", "on_walls": True, "aside": True,
                        "about": "As OpenFOAM writes it, with a direction against the flow."},
    "cellDisplacement": {"name": "Movement of the mesh", "unit": "m", "aside": True,
                         "about": "How far the cells have moved to follow a moving body."},
    "rAU": {"name": "Solver's own (rAU)", "aside": True, "about": "A coefficient of the pressure equation."},
}  # fmt: skip
#: fields EasyFOAM works out from others: the sentence about them ends with the field they come from
_SOURCES = {"bedShearStress": "wallShearStress", "sedimentMobility": "wallShearStress", "cavitationIndex": "p"}

#: what the solvers say they solve for, where it is not a field of the results
_RESIDUALS = {"Ux": "Velocity x", "Uy": "Velocity y", "Uz": "Velocity z", "p_rgh": "Pressure", "pcorr": "Flux correction"}


def _free_surface(project: Project | None) -> bool:
    return project is not None and solver_spec(project.physics.solver).multiphase


def quantity(field: str, project: Project | None = None) -> Quantity:
    """What a field is called and how it is shown, in this project."""
    known = _KNOWN.get(field)
    if known is None:
        tracers = [t for t in project.tracers if t.name == field] if project is not None else []
        if not tracers:
            return Quantity(field, field, about="A field of the solver.", aside=True)
        if tracers[0].kind == "age":
            return Quantity(field, field[:1].upper() + field[1:], "s", "The time since the water entered.")
        name = field[:1].upper() + field[1:].replace("_", " ")
        return Quantity(field, name, about="A concentration, in the unit of the one given at the inlet.")
    known = dict(known)
    if field in ("p", "bedShearStress") and project is not None and not _free_surface(project):
        if field == "p":  # with one fluid OpenFOAM computes p / rho
            known["factor"] = float(project.physics.rho)
            known["about"] = "Pressure above the value set at the outlet, without the weight of the fluid."
        else:
            known["name"] = "Wall shear stress"
            known["about"] = known["about"].replace("the bed and ", "")
    if field == "k" and _free_surface(project):
        known["about"] = "The energy of the turbulent fluctuations per kilogram of water (k)."
    return _Derived(field, **known) if field in _SOURCES else Quantity(field, **known)


@dataclass(frozen=True)
class _Derived(Quantity):
    """A quantity that is in no file: EasyFOAM works it out."""

    @property
    def tip(self) -> str:
        return f"{self.about} “{_SOURCES[self.field]}”."


def quantities(fields: Iterable[str], project: Project | None = None) -> list[Quantity]:
    """The fields in the order to list them: results first, what only the solver needs last."""
    order = {name: i for i, name in enumerate(_KNOWN)}
    found = [quantity(name, project) for name in fields]

    def place(item: tuple[int, Quantity]):
        index, q = item
        # a tracer belongs with the results, after the age of the water
        return q.aside, order.get(q.field, order["age"] + 0.5 if not q.aside else len(order)), index

    return [q for _, q in sorted(enumerate(found), key=place)]


def residual_name(solved: str) -> str:
    """What the solver was solving for when it printed a residual: ``Ux`` is ``Velocity x``."""
    if solved in _RESIDUALS:
        return _RESIDUALS[solved]
    if solved in _KNOWN:
        return _KNOWN[solved]["name"]
    return solved
