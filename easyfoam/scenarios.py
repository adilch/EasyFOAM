"""Scenarios: variants of one project kept side by side (two gate openings, with and without baffles), and compared.

A scenario is a project of its own in ``<project>/scenarios/<name>``. It is opened, meshed and run like any other
project, so nothing else in EasyFOAM needs to know about it. This module makes scenarios, says in words what differs
between two set-ups, and lines up the key numbers of their results.
"""

from __future__ import annotations

import csv
import json
import math
import re
import shutil
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from easyfoam.geometry import safe_name
from easyfoam.model import PROJECT_FILE, Project
from easyfoam.solvers import SOLVERS

FOLDER = "scenarios"
BASE = "base"  # what the project itself is called among its scenarios
MESH_LOGS = ("log.blockMesh", "log.surfaceFeatureExtract", "log.snappyHexMesh", "log.checkMesh", "log.extrudeMesh")
#: settings that say nothing about what is modelled: left out when two set-ups are compared
NOT_COMPARED = ({"name"}, {"format_version"}, {"runtime"}, {"saved_by"})
MISSING = "—"


# --- where scenarios are -----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Scenario:
    name: str
    path: Path
    base: bool = False

    @property
    def has_mesh(self) -> bool:
        return (self.path / "constant" / "polyMesh" / "boundary").is_file()

    @property
    def has_results(self) -> bool:
        from easyfoam.pipeline import computed_times

        return bool(computed_times(self.path)) or any(self.path.glob("processor0/[1-9]*"))


def root_of(case_dir: Path) -> Path:
    """The project a case belongs to: itself, or the project whose scenario it is."""
    case_dir = Path(case_dir)
    parent = case_dir.parent
    if parent.name == FOLDER and (parent.parent / PROJECT_FILE).is_file():
        return parent.parent
    return case_dir


def scenario_name(case_dir: Path) -> str:
    case_dir = Path(case_dir)
    return BASE if root_of(case_dir) == case_dir else case_dir.name


def list_scenarios(case_dir: Path) -> list[Scenario]:
    """The project itself (the base) and its scenarios, by name."""
    root = root_of(case_dir)
    found = [Scenario(BASE, root, True)]
    folder = root / FOLDER
    if folder.is_dir():
        found += [Scenario(p.name, p) for p in sorted(folder.iterdir(), key=lambda p: p.name.lower())
                  if (p / PROJECT_FILE).is_file()]  # fmt: skip
    return found


def folder_name(name: str) -> str:
    """A name as the folder of a scenario is called: letters, digits, "-", "_" and "." are kept."""
    kept = re.sub(r"[^\w.-]+", "_", name.strip(), flags=re.UNICODE).strip("._")
    return kept[:60]


def create(case_dir: Path, name: str, project: Project | None = None, with_mesh: bool = True) -> Path:
    """A new scenario with the set-up of ``case_dir`` (or of ``project``, for changes not saved there).

    The geometry files come along, and the mesh too unless ``with_mesh`` is off: a scenario that only changes a
    discharge or a water level can then be run at once. Results stay behind.
    """
    from easyfoam.templates import copy_project

    case_dir = Path(case_dir)
    clean = folder_name(name)
    if not clean or clean.lower() == BASE:
        raise ValueError(f"give the scenario a name of its own (not “{BASE}”, which is the project itself)")
    root = root_of(case_dir)
    target = root / FOLDER / clean
    if target.exists():
        raise ValueError(f"there is a scenario called “{clean}” already")
    project = project or Project.load(case_dir)
    main = project.name if root == case_dir else Project.load(root).name
    missing = copy_project(project, case_dir, target, f"{main}_{safe_name(clean)}")
    if missing:
        shutil.rmtree(target, ignore_errors=True)
        raise ValueError("these geometry files could not be read: " + ", ".join(missing))
    mesh = case_dir / "constant" / "polyMesh"
    if with_mesh and (mesh / "boundary").is_file():
        shutil.copytree(mesh, target / "constant" / "polyMesh", dirs_exist_ok=True)
        for log in MESH_LOGS:
            if (case_dir / log).is_file():
                shutil.copy2(case_dir / log, target / log)
    return target


# --- changing one setting by its name ----------------------------------------------------------------------------


def _step(node, key: str, path: str):
    """One step down into the settings: a key of a dictionary, a number in a list, or the name of an item."""
    if isinstance(node, dict):
        if key not in node:
            raise ValueError(f"there is no setting “{key}” in “{path}” (there are: {', '.join(sorted(node))})")
        return node, key
    if isinstance(node, list):
        named = [i for i, item in enumerate(node) if isinstance(item, dict) and item.get("name") == key]
        if named:
            return node, named[0]
        try:
            index = int(key)
        except ValueError:
            names = [str(item.get("name")) for item in node if isinstance(item, dict) and item.get("name")]
            raise ValueError(f"“{key}” in “{path}” is neither a number nor one of: {', '.join(names) or 'nothing'}") from None
        if not 0 <= index < len(node):
            raise ValueError(f"“{path}” has {len(node)} items, counted from 0: there is no item {index}")
        return node, index
    raise ValueError(f"“{path}” has no parts: “{key}” cannot be set in it")


def set_value(project: Project, path: str, text: str) -> Project:
    """The project with one setting changed, e.g. ``boundaries.inlet.flow_rate`` to ``0.08``.

    The path follows the project file: names separated by dots; a shape is chosen by its name
    (``shapes.gate.max.2``). The value is read as a number, ``true``/``false`` or a list where it is one.
    """
    data = project.to_dict()
    keys = [k for k in path.strip().split(".") if k]
    if not keys:
        raise ValueError("name the setting to change, e.g. boundaries.inlet.flow_rate=0.08")
    node, walked = data, ""
    for key in keys[:-1]:
        holder, at = _step(node, key, walked or "the project")
        node, walked = holder[at], f"{walked}.{key}".strip(".")
    holder, at = _step(node, keys[-1], walked or "the project")
    old = holder[at]
    try:
        value = text if isinstance(old, str) else json.loads(text)
    except ValueError:
        value = text
    if isinstance(old, dict) or (isinstance(old, list) and not isinstance(value, list)):
        raise ValueError(f"“{path}” has parts of its own: name the one to change")
    if isinstance(old, bool) != isinstance(value, bool) and old is not None and isinstance(old, (bool, int, float)):
        raise ValueError(f"“{path}” is {'yes or no (true/false)' if isinstance(old, bool) else 'a number'}, not “{text}”")
    if isinstance(old, (int, float)) and not isinstance(old, bool) and not isinstance(value, (int, float)):
        raise ValueError(f"“{path}” is a number, not “{text}”")
    holder[at] = value
    return Project.from_dict(data)


# --- what differs between two set-ups ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Difference:
    what: str  # the setting, in words
    first: str
    second: str


def _words(value) -> str:
    if value is None:
        return MISSING
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:.6g}"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_words(v) for v in value) + "]" if value else "nothing"
    if isinstance(value, dict):
        return "{" + ", ".join(f"{k}: {_words(v)}" for k, v in value.items()) + "}" if value else "nothing"
    return str(value)


def _plain(value) -> bool:
    """A value shown as one thing: a number, a text, or a list of those (a point, a list of discharges)."""
    if isinstance(value, dict):
        return False
    if isinstance(value, list):
        return all(not isinstance(v, dict) and (not isinstance(v, list) or _plain(v)) for v in value)
    return True


def _named(items: list) -> dict[str, object]:
    """A list of things with settings of their own, by the name of each (or by its place in the list)."""
    return {str(item.get("name") if isinstance(item, dict) and item.get("name") else f"#{index + 1}"): item
            for index, item in enumerate(items)}  # fmt: skip


def _whole(value) -> str:
    """A thing that is there on one side only, in a word: what kind of thing it is."""
    if _plain(value):
        return _words(value)
    if isinstance(value, dict) and value.get("kind"):
        return str(value["kind"])
    return "there"


def _compare(one, other, path: tuple[str, ...], out: list[Difference]) -> None:
    if one is _ABSENT or other is _ABSENT:  # a shape, a boundary or a setting that only one of them has: one line
        if one is not other:
            out.append(Difference(_title(path), "(not there)" if one is _ABSENT else _whole(one),
                                  "(not there)" if other is _ABSENT else _whole(other)))  # fmt: skip
        return
    if _plain(one) and _plain(other):
        same = one == other or (_number(one) and _number(other) and math.isclose(one, other, rel_tol=1e-12, abs_tol=1e-300))
        if not same:
            out.append(Difference(_title(path), _words(one), _words(other)))
        return
    if isinstance(one, list) and isinstance(other, list):
        one, other = _named(one), _named(other)
    if isinstance(one, dict) and isinstance(other, dict):
        for key in [*one, *(k for k in other if k not in one)]:
            _compare(one.get(key, _ABSENT), other.get(key, _ABSENT), (*path, str(key)), out)
        return
    out.append(Difference(_title(path), _whole(one), _whole(other)))  # one has parts, the other is a plain value


def _title(path: tuple[str, ...]) -> str:
    return " › ".join(part.replace("_", " ") for part in path)


def differences(first: Project, second: Project) -> list[Difference]:
    """Every setting that is not the same in the two projects, in the order of the project file.

    A shape or a boundary that only one of them has is one line, not one for each of its settings.
    """
    a = {k: v for k, v in first.to_dict().items() if {k} not in NOT_COMPARED}
    b = {k: v for k, v in second.to_dict().items() if {k} not in NOT_COMPARED}
    found: list[Difference] = []
    _compare(a, b, (), found)
    return found


_ABSENT = object()


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


# --- the key numbers of a result ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class KeyNumber:
    key: str  # what lines the same number up between scenarios, e.g. "discharge:outlet"
    label: str
    unit: str
    value: float
    #: for a number that depends on where zero is (a water level, a head above the datum, a position): the depth,
    #: the head above the bed or the length that a change of it is fairly measured against
    scale: float | None = None


def _scale(value) -> float | None:
    """A scale that can be divided by, or None."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) and value > 1e-9 else None


def _settled(times: Sequence[float], values: Sequence[float]) -> float:
    """What a record settled to: its mean over the last quarter of the run."""
    from easyfoam.report import _tail_mean

    return _tail_mean(times, values)


def key_numbers(project: Project, case_dir: Path, long=None) -> list[KeyNumber]:
    """The few numbers a result is judged by: discharges, levels, pressures, forces, and those of the long section.

    Whatever a run did not record is left out. ``long`` is the long section of a free-surface run, if there is one.
    """
    from easyfoam.foam.coeffs import read_coefficients
    from easyfoam.foam.monitors import read_discharge, read_level_elevations, read_water_levels
    from easyfoam.foam.probes import read_probes
    from easyfoam.pipeline import computed_times
    from easyfoam.quantities import quantity
    from easyfoam.report import mesh_cells

    case_dir = Path(case_dir)
    spec = SOLVERS.get(project.physics.solver)
    out: list[KeyNumber] = []

    def add(key: str, label: str, unit: str, value, scale=None) -> None:
        if value is not None and math.isfinite(float(value)):
            out.append(KeyNumber(key, label, unit, float(value), _scale(scale)))

    add("cells", "Cells in the mesh", "", mesh_cells(case_dir))
    times = computed_times(case_dir)
    if times:
        add("reached", "Run to", "iterations" if spec is not None and spec.steady else "s", times[-1])
    for name, (t, values) in sorted(read_discharge(case_dir).items()):
        if values:
            add(f"discharge:{name}", f"Discharge through {name}", "m³/s", _settled(t, values))
    if spec is not None and spec.multiphase and project.probes:
        t, levels = read_level_elevations(case_dir, project.probes)
        t_depth, depths = read_water_levels(case_dir)
        for i, series in enumerate(levels if t else []):
            depth = _settled(t_depth, depths[i]) if i < len(depths) and depths[i] else None
            add(f"level:{i + 1}", f"Water level at gauge {i + 1}", "m", _settled(t, series), depth)
    elif project.probes:
        probes = read_probes(case_dir)
        if "p" in probes and probes["p"][0]:
            t, series = probes["p"]
            factor = quantity("p", project).factor
            for i, values in enumerate(series):
                add(f"pressure:{i + 1}", f"Pressure at probe {i + 1}", "Pa", _settled(t, values) * factor)
            if len(series) >= 2:
                add("pressure:drop", f"Pressure drop from probe 1 to probe {len(series)}", "Pa",
                    (_settled(t, series[0]) - _settled(t, series[-1])) * factor)  # fmt: skip
        if "U" in probes and probes["U"][0]:
            t, series = probes["U"]
            for i, values in enumerate(series):
                add(f"speed:{i + 1}", f"Speed at probe {i + 1}", "m/s", _settled(t, values))
    if project.forces.enabled:
        names = {"Cd": "Drag coefficient Cd", "Cl": "Lift coefficient Cl", "CmPitch": "Moment coefficient Cm"}
        for name, values in read_coefficients(case_dir).items():
            if name in names and values:
                tail = values[-max(1, len(values) // 4):]
                add(f"coefficient:{name}", names[name], "", sum(tail) / len(tail))
    if long is not None:
        out += _long_numbers(long)
    return out


def _long_numbers(long) -> list[KeyNumber]:
    from easyfoam import hydraulics as hy

    order = long.flow_order()
    if order.size < 2:
        return []
    out: list[KeyNumber] = []

    def add(key: str, label: str, unit: str, value, scale=None) -> None:
        if value is not None and math.isfinite(float(value)):
            out.append(KeyNumber(key, label, unit, float(value), _scale(scale)))

    ends = max(1, order.size // 20)  # the mean over the first and the last twentieth of the wet stations
    up, down = order[:ends], order[-ends:]
    add("long:discharge", "Discharge along the channel (median)", "m³/s", np.nanmedian(np.abs(long.discharge[order])))
    depth_up, depth_down = np.nanmean(long.depth[up]), np.nanmean(long.depth[down])
    add("long:level-up", "Water level at the upstream end", "m", np.nanmean(long.water_level[up]), depth_up)
    add("long:level-down", "Water level at the downstream end", "m", np.nanmean(long.water_level[down]), depth_down)
    add("long:depth-up", "Depth at the upstream end", "m", depth_up)
    add("long:depth-down", "Depth at the downstream end", "m", depth_down)
    head_up, head_down = np.nanmean(long.total_head[up]), np.nanmean(long.total_head[down])
    above_bed = _scale(np.nanmean(long.specific_energy[up])) or depth_up  # the head above the bed there
    add("long:head-up", "Total head at the upstream end", "m", head_up, above_bed)
    add("long:head-lost", "Head lost along the channel", "m", head_up - head_down)
    add("long:froude", "Largest Froude number", "", np.nanmax(long.froude[order]))
    add("long:velocity", "Largest mean velocity", "m/s", np.nanmax(np.abs(long.velocity[order])))
    for number, jump in enumerate(hy.find_jumps(long), start=1):
        tag = "Jump" if number == 1 else f"Jump {number}"
        add(f"jump{number}:toe", f"{tag}: starts at", "m", jump.toe, max(jump.length, jump.y2))  # against its length
        add(f"jump{number}:froude", f"{tag}: Froude number before", "", jump.froude1)
        add(f"jump{number}:y2", f"{tag}: depth after", "m", jump.y2)
    return out


# --- scenarios side by side --------------------------------------------------------------------------------------


@dataclass
class Case:
    """One scenario with what was read of it."""

    name: str
    path: Path
    project: Project
    numbers: list[KeyNumber] = field(default_factory=list)
    long: object | None = None  # the long section of a free-surface run
    note: str = ""  # why something is missing, in words


def read_case(path: Path, name: str | None = None, average: int = 1) -> Case:
    """A scenario and its key numbers; the long section is the mean over the last ``average`` saved times."""
    path = Path(path)
    project = Project.load(path)
    case = Case(name or scenario_name(path), path, project)
    spec = SOLVERS.get(project.physics.solver)
    if spec is not None and spec.multiphase:
        try:
            from easyfoam import hydraulics as hy
            from easyfoam.results import CaseResults

            results = CaseResults(path, project.name)
            chosen = [t for t in results.times if t > 0][-max(1, average):]
            if chosen:
                case.long = hy.average_sections([hy.long_section(results.read(t), project, path, time=t) for t in chosen])
        except (ImportError, ValueError, KeyError, OSError, IndexError, AttributeError, RuntimeError) as exc:
            case.note = f"no long section: {exc}"  # results that cannot be read: the numbers of the monitors remain
    case.numbers = key_numbers(project, path, case.long)
    if not any(n.key == "reached" for n in case.numbers):
        case.note = "not run yet"
    return case


@dataclass(frozen=True)
class Row:
    key: str
    label: str
    unit: str
    values: tuple[float | None, ...]
    scale: float | None = None  # of the first scenario, for a number that depends on where zero is (see KeyNumber)

    def difference(self, index: int) -> float | None:
        """How far the value of a scenario is from that of the first, in the unit of the number."""
        first, value = self.values[0], self.values[index]
        return None if first is None or value is None or index == 0 else value - first

    def change(self, index: int) -> float | None:
        """The same as a share: of the first value, or of its scale (a level is set against the depth there)."""
        difference = self.difference(index)
        if difference is None:
            return None
        against = self.scale or abs(self.values[0])
        if against == 0:
            return 0.0 if difference == 0 else None
        return difference / against

    def change_text(self, index: int, digits: int = 4) -> str:
        """The change as it is shown: in percent, or in the number's own unit where percent would depend on the datum."""
        if self.scale:
            difference = self.difference(index)
            return MISSING if difference is None else f"{difference:+.{max(digits - 1, 2)}g} {self.unit}".strip()
        return _share(self.change(index))


@dataclass
class Compared:
    names: list[str]
    rows: list[Row]

    def header(self) -> list[str]:
        head = ["", "Unit", self.names[0]]
        for name in self.names[1:]:
            head += [name, "Change"]
        return head

    def table(self, digits: int = 4) -> list[list[str]]:
        """The rows as text: each scenario after the first with its change from the first beside it."""
        rows = []
        for row in self.rows:
            cells = [row.label, row.unit, _figure(row.values[0], row.key, digits)]
            for i in range(1, len(self.names)):
                cells += [_figure(row.values[i], row.key, digits), row.change_text(i, digits)]
            rows.append(cells)
        return rows

    def write_csv(self, path: Path) -> Path:
        with open(path, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            writer.writerow(["quantity", "unit", *self.names])
            for row in self.rows:
                writer.writerow([row.label, row.unit, *("" if v is None else repr(float(v)) for v in row.values)])
        return Path(path)


def _figure(value: float | None, key: str, digits: int) -> str:
    if value is None:
        return MISSING
    if key == "cells":
        return f"{round(value):,}"
    return f"{value:.{digits}g}"


def _share(change: float | None) -> str:
    return MISSING if change is None else f"{change:+.1%}".replace("%", " %")


def compare(cases: Sequence[Case]) -> Compared:
    """The key numbers of several scenarios in one table, in the order they first appear."""
    order: list[KeyNumber] = []
    seen: set[str] = set()
    for case in cases:
        for number in case.numbers:
            if number.key not in seen:
                seen.add(number.key)
                order.append(number)
    values = [{n.key: n.value for n in case.numbers} for case in cases]
    scales = {n.key: n.scale for n in cases[0].numbers} if cases else {}
    rows = [Row(n.key, n.label, n.unit, tuple(v.get(n.key) for v in values), scales.get(n.key)) for n in order]
    return Compared([case.name for case in cases], rows)


def comparison_report(cases: Sequence[Case], figures: Sequence = (), title: str | None = None):
    """A report that sets scenarios side by side: what differs in their set-up, and their key numbers."""
    import datetime as dt

    from easyfoam import __version__
    from easyfoam.report import Report, Section, Table

    if not cases:
        raise ValueError("there is nothing to compare")
    first = cases[0]
    facts = [
        ("Compared", ", ".join(case.name for case in cases)),
        ("Changes are from", first.name),
        ("Written", dt.datetime.now().strftime("%Y-%m-%d %H:%M")),
        ("Program", f"EasyFOAM {__version__}"),
    ]
    setup = Section("What differs in the set-up")
    for case in cases[1:]:
        found = differences(first.project, case.project)
        if found:
            setup.tables.append(Table(["Setting", first.name, case.name], [[d.what, d.first, d.second] for d in found],
                                      f"{case.name} against {first.name}"))  # fmt: skip
        else:
            setup.text.append(f"{case.name} has the same set-up as {first.name}.")
    compared = compare(cases)
    results = Section("Key numbers")
    notes = [f"{case.name}: {case.note}." for case in cases if case.note]
    results.text += notes
    if compared.rows:
        results.tables.append(Table(compared.header(), compared.table(), "Results side by side"))
        results.text.append("Discharges, levels and pressures are means over the last quarter of each run; the change "
                            f"is from {first.name}.")  # fmt: skip
        if any(row.scale for row in compared.rows):
            results.text.append("The change of a water level or a head is given in metres: in percent it would depend "
                                "on where the datum is.")  # fmt: skip
    section = Section("Along the channel", figures=list(figures))
    sections = [setup, results] + ([section] if figures else [])
    return Report(title or f"{first.project.name}: scenarios compared", facts, sections, [])
