"""Mesh sensitivity: the same project on coarser or finer meshes, and how far its key numbers depend on the mesh.

The other meshes are cases of their own in ``<project>/.easyfoam/mesh-study/<name>``, made from the project with its
cell counts scaled. Each is meshed and run like the project; then the key numbers of all of them (the ones scenarios
are compared by) are set side by side. With three meshes the way the numbers change gives an observed order, a value
extrapolated to an infinitely fine mesh and an uncertainty for the project's own mesh, after the procedure of Celik
et al. (2008), "Procedure for estimation and reporting of uncertainty due to discretization in CFD applications",
J. Fluids Eng. 130(7), which follows Roache's grid convergence index. With two there is only the change.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import shutil
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from easyfoam.model import PROJECT_FILE, Project
from easyfoam.scenarios import MISSING, KeyNumber, differences
from easyfoam.solvers import SOLVERS

FOLDER = Path(".easyfoam") / "mesh-study"
RESULT = "study.json"
THIS = "this mesh"
NAMES = {-2: "coarsest", -1: "coarse", 0: THIS, 1: "fine", 2: "finest"}
#: which meshes are made beside the project's own: steps of the refinement ratio (−1: one step coarser)
PLANS = {
    "coarser": ("Two coarser meshes (quick: about a third of the run again)", (-2, -1)),
    "both": ("One coarser and one finer mesh", (-1, 1)),
    "finer": ("Two finer meshes (slow: many times the run)", (1, 2)),
    "one": ("One coarser mesh (quickest: the change only)", (-1,)),
}
DEFAULT_PLAN, DEFAULT_RATIO = "coarser", 1.5
RATIOS = (1.3, 2.0)  # below 1.3 the meshes are too alike to tell the order from the noise
GOOD, FAIR = 0.02, 0.05  # an uncertainty below 2 % is taken as mesh-independent, below 5 % as worth a look
NOISE = 0.001  # changes below 0.1 % say nothing about an order
SAFETY = 1.25  # the factor of safety of the grid convergence index with three meshes
ORDER_RANGE = (0.5, 2.0)  # the observed order is kept within this when the uncertainty is worked out
KEEP = 8  # saved times kept in the cases of the study: the long section needs the last few only
NOT_JUDGED = ("cells", "reached")
#: said wherever a study is shown that holds levels
DATUM_NOTE = ("Changes of water levels and heads are given as a share of the depth there (of the head above the bed): "
              "their height above the datum says nothing about how large a change is.")
OK, LOOK, FAIL, INFO = "ok", "look", "fail", "info"  # as in easyfoam.report


class StudyError(ValueError):
    """The study cannot be made, or one of its runs failed."""


@dataclass
class Level:
    """One mesh of the study."""

    name: str
    step: int  # 0: the project itself
    refinement: float = 1.0  # cells per metre against the project's mesh
    cells: int | None = None
    seconds: float | None = None  # computer time of the run
    numbers: list[KeyNumber] = field(default_factory=list)

    def value(self, key: str) -> float | None:
        return next((n.value for n in self.numbers if n.key == key), None)

    def scale(self, key: str) -> float | None:
        """What a change of a number that depends on the datum is measured against (see KeyNumber.scale)."""
        return next((n.scale for n in self.numbers if n.key == key), None)

    @property
    def title(self) -> str:
        return f"{self.name} ({self.cells:,} cells)" if self.cells else self.name


# --- the other meshes ---------------------------------------------------------------------------------------------


def refined_axes(project: Project) -> list[int]:
    """The directions in which a finer mesh has more cells: not across a thin slice (a 2D case)."""
    base = project.mesh.base
    axes = []
    for axis, (low, high) in enumerate((("xMin", "xMax"), ("yMin", "yMax"), ("zMin", "zMax"))):
        slice_ = base.faces[low].type == "empty" and base.faces[high].type == "empty"
        if base.cells[axis] > 1 and not slice_:
            axes.append(axis)
    return axes


def scaled(project: Project, factor: float) -> tuple[Project, float]:
    """The project with ``factor`` times the cells in each direction, and the refinement that came of it.

    Cell counts are whole numbers, so the refinement is not exactly the factor. The time step of a transient run
    is scaled with the cell size, which keeps the Courant number; a steady run gets more iterations on a finer mesh.
    """
    copy = Project.from_dict(project.to_dict())
    axes = refined_axes(project)
    if not axes:
        raise StudyError("the mesh has one cell only in every direction: there is nothing to refine")
    ratios = []
    for axis in axes:
        cells = round(project.mesh.base.cells[axis] * factor)
        if cells < 2:
            raise StudyError("a coarser mesh would have fewer than two cells in one direction: refine the project's "
                             "mesh first, or study finer meshes")  # fmt: skip
        copy.mesh.base.cells[axis] = cells
        ratios.append(cells / project.mesh.base.cells[axis])
    applied = math.exp(sum(math.log(r) for r in ratios) / len(ratios))
    if copy.channel is not None:  # its mesh follows the channel with cells of this size
        copy.channel.cell_size = project.channel.cell_size / factor
        applied = factor
    spec = SOLVERS.get(copy.physics.solver)
    run = copy.run
    if spec is not None and spec.steady:
        more = math.ceil(factor - 1e-9) if factor > 1 else 1  # whole multiples: the last iteration stays a saved one
        run.end_time *= more
        run.write_interval *= more
    else:
        run.delta_t = project.run.delta_t / applied
    if run.purge_write == 0 or run.purge_write > KEEP:
        run.purge_write = KEEP
    return copy, applied


def folder(case_dir: Path) -> Path:
    return Path(case_dir) / FOLDER


def level_dir(case_dir: Path, level: Level) -> Path:
    return Path(case_dir) if level.step == 0 else folder(case_dir) / level.name


def plan(project: Project, kind: str = DEFAULT_PLAN, ratio: float = DEFAULT_RATIO) -> list[Level]:
    """The meshes of a study from coarse to fine, the project's own among them."""
    if kind not in PLANS:
        raise StudyError(f"there is no plan “{kind}”: choose one of {', '.join(PLANS)}")
    if not RATIOS[0] <= ratio <= RATIOS[1]:
        raise StudyError(f"the refinement ratio is between {RATIOS[0]:g} and {RATIOS[1]:g}, not {ratio:g}")
    levels = []
    for step in sorted((*PLANS[kind][1], 0)):
        applied = 1.0 if step == 0 else scaled(project, ratio**step)[1]
        levels.append(Level(NAMES[step], step, applied))
    return levels


def work(project: Project, level: Level) -> float:
    """The computer time a mesh takes against the project's own: its share of cells times that of time steps."""
    spec = SOLVERS.get(project.physics.solver)
    cells = level.refinement ** len(refined_axes(project))
    if spec is not None and spec.steady:
        return cells * (math.ceil(level.refinement - 1e-9) if level.refinement > 1 else 1)
    return cells * level.refinement


def prepare(case_dir: Path, project: Project, level: Level, ratio: float) -> tuple[Path, Project]:
    """The case of one mesh of the study, written afresh: the set-up with its cells scaled, and the geometry files."""
    from easyfoam.templates import copy_project

    target = level_dir(case_dir, level)
    if level.step == 0:
        return target, project
    changed, level.refinement = scaled(project, ratio**level.step)
    shutil.rmtree(target, ignore_errors=True)
    missing = copy_project(changed, case_dir, target, f"{project.name}_{level.name}")
    if missing:
        raise StudyError("these geometry files could not be read: " + ", ".join(missing))
    return target, Project.load(target)


def finished(case_dir: Path, project: Project, level: Level, ratio: float) -> bool:
    """Whether a mesh of the study has been run already with the settings it would get now: it is not run again."""
    from easyfoam.pipeline import computed_times
    from easyfoam.report import read_log

    target = level_dir(case_dir, level)
    if not (target / PROJECT_FILE).is_file() or not computed_times(target):
        return False
    try:
        there = Project.load(target)
    except (OSError, ValueError):
        return False
    wanted = project if level.step == 0 else scaled(project, ratio**level.step)[0]
    if differences(wanted, there):
        return False
    parser = read_log(there, target)
    return parser is not None and parser.finished


# --- what came of it ----------------------------------------------------------------------------------------------


def read_level(case_dir: Path, level: Level, average: int = 4) -> Level:
    """The cells, the computer time and the key numbers of one mesh, read from its case."""
    from easyfoam.report import mesh_cells, read_log
    from easyfoam.scenarios import read_case

    target = level_dir(case_dir, level)
    case = read_case(target, level.name, average)
    level.numbers = case.numbers
    level.cells = mesh_cells(target)
    parser = read_log(case.project, target)
    level.seconds = parser.execution_time if parser is not None else None
    return level


@dataclass(frozen=True)
class Sensitivity:
    """How one key number changes from mesh to mesh."""

    key: str
    label: str
    unit: str
    values: tuple[float | None, ...]  # mesh by mesh, coarse to fine
    change: float | None = None  # from the second finest to the finest mesh, as a share of this mesh's value
    order: float | None = None  # observed order of convergence
    extrapolated: float | None = None  # the value on an infinitely fine mesh
    uncertainty: float | None = None  # of the value on the project's mesh, as a share of it
    behaviour: str = ""  # converging | oscillating | diverging | unchanged | two meshes | one mesh | near zero
    verdict: str = INFO
    note: str = ""
    by_datum: bool = False  # shares are of a depth or head above the bed, not of the number's own value


def observed_order(e21: float, e32: float, r21: float, r32: float) -> float:
    """The order p at which the changes shrink: e32 / e21 = r^p for one ratio, found by iteration for two (Celik)."""
    s = 1.0 if e32 / e21 > 0 else -1.0
    log_ratio = math.log(abs(e32 / e21))
    p = log_ratio / math.log(r21)
    for _ in range(200):
        try:
            q = math.log((r21**p - s) / (r32**p - s))
        except (ValueError, ZeroDivisionError, OverflowError):
            break
        new = abs(log_ratio + q) / math.log(r21)
        if abs(new - p) < 1e-12:
            return new
        p = new
    return p


def _judge(measure: float) -> str:
    return OK if measure < GOOD else LOOK if measure < FAIR else FAIL


def sensitivity(number: KeyNumber, levels: Sequence[Level]) -> Sensitivity:
    """One key number over the meshes: its change, and with three meshes its order and uncertainty."""
    values = tuple(level.value(number.key) for level in levels)
    row = dict(key=number.key, label=number.label, unit=number.unit, values=values)
    have = [(level, value) for level, value in zip(levels, values) if value is not None]
    if number.key in NOT_JUDGED:
        return Sensitivity(**row)
    if len(have) < 2:
        return Sensitivity(**row, behaviour="one mesh", note="found on one mesh only")
    (fine, phi1), (mid, phi2) = have[-1], have[-2]
    this, here = next(((level, value) for level, value in have if level.step == 0), have[-1])
    scale = this.scale(number.key)  # a level is set against the depth there, not against its height above the datum
    row["by_datum"] = scale is not None
    if scale is None:
        scale = abs(here)
        span = max(abs(v) for _l, v in have)
        if scale <= 1e-9 * max(span, 1e-300) or scale < 1e-12:
            return Sensitivity(**row, behaviour="near zero", note="too close to zero for a change in percent")
    change = (phi1 - phi2) / scale
    if len(have) == 2:
        return Sensitivity(**row, change=change, behaviour="two meshes", verdict=_judge(abs(change)),
                           note="two meshes give the change only: a third gives an order and an uncertainty")  # fmt: skip
    coarse, phi3 = have[-3]
    r21, r32 = fine.refinement / mid.refinement, mid.refinement / coarse.refinement
    e21, e32 = phi2 - phi1, phi3 - phi2
    largest = max(abs(e21), abs(e32)) / scale
    if largest < NOISE:
        return Sensitivity(**row, change=change, uncertainty=largest, behaviour="unchanged", verdict=OK,
                           note="changes by less than 0.1 % from mesh to mesh")  # fmt: skip
    if abs(e21) / scale < NOISE * 0.01:
        return Sensitivity(**row, change=change, uncertainty=abs(e21) / scale, behaviour="unchanged", verdict=OK,
                           note="the two finest meshes give the same")  # fmt: skip
    if e32 == 0 or abs(e21) >= abs(e32):
        return Sensitivity(**row, change=change, behaviour="diverging", verdict=LOOK if largest < FAIR else FAIL,
                           note="the change does not shrink as the mesh gets finer: no order, no uncertainty")  # fmt: skip
    if e21 / e32 < 0:
        spread = (max(phi1, phi2, phi3) - min(phi1, phi2, phi3)) / scale
        return Sensitivity(**row, change=change, uncertainty=spread, behaviour="oscillating", verdict=_judge(spread),
                           note="goes up and down from mesh to mesh: the uncertainty is the spread of the three")  # fmt: skip
    order = observed_order(e21, e32, r21, r32)
    used = min(max(order, ORDER_RANGE[0]), ORDER_RANGE[1])
    extrapolated = phi1 + (phi1 - phi2) / (r21**used - 1.0)
    uncertainty = SAFETY * abs(here - extrapolated) / scale
    note = ""
    if order - used > 0.25:  # falls faster than the schemes can give: partly luck, so not counted on
        note = f"order {order:.2f} taken as {used:g} for the uncertainty"
    elif used - order > 0.05:  # hardly falls: the meshes are too coarse, or too alike, to show a steady trend
        note = (f"the change hardly shrinks from mesh to mesh (order {order:.2f}): the uncertainty, with order "
                f"{used:g}, is a cautious one, and a finer set of meshes would say more")
    return Sensitivity(**row, change=change, order=order, extrapolated=extrapolated, uncertainty=uncertainty,
                       behaviour="converging", verdict=_judge(uncertainty), note=note)  # fmt: skip


@dataclass
class Study:
    levels: list[Level]  # coarse to fine
    kind: str = DEFAULT_PLAN
    ratio: float = DEFAULT_RATIO
    made: str = ""
    setup: dict = field(default_factory=dict)  # the project's settings when the study was made

    @property
    def rows(self) -> list[Sensitivity]:
        order: list[KeyNumber] = []
        seen: set[str] = set()
        for level in self.levels:
            for number in level.numbers:
                if number.key not in seen:
                    seen.add(number.key)
                    order.append(number)
        return [sensitivity(number, self.levels) for number in order]

    @property
    def judged(self) -> list[Sensitivity]:
        return [row for row in self.rows if row.verdict != INFO]

    @property
    def verdict(self) -> str:
        found = {row.verdict for row in self.judged}
        return FAIL if FAIL in found else LOOK if LOOK in found else OK if found else INFO

    def summary(self) -> str:
        """The outcome in a sentence or two, naming the numbers that depend on the mesh."""
        judged = self.judged
        if not judged:
            return "No key number was found on two meshes or more, so nothing can be said about the mesh."
        measure = lambda row: row.uncertainty if row.uncertainty is not None else abs(row.change or 0.0)  # noqa: E731

        def named(rows: list[Sensitivity]) -> str:
            rows = sorted(rows, key=measure, reverse=True)
            said = ", ".join(f"{row.label[0].lower()}{row.label[1:]} ({measure(row):.1%})" for row in rows[:4])
            return said + (f" and {len(rows) - 4} more" if len(rows) > 4 else "")

        within = [row for row in judged if row.verdict == OK]
        look = [row for row in judged if row.verdict == LOOK]
        fail = [row for row in judged if row.verdict == FAIL]
        said = f"{len(within)} of {len(judged)} key numbers are within {GOOD:.0%} from mesh to mesh"
        if not look and not fail:
            worst = max(judged, key=measure)
            what = "uncertainty" if worst.uncertainty is not None else "change"
            label = worst.label[0].lower() + worst.label[1:]
            return f"The results do not depend on the mesh: {said}; the largest {what} is {measure(worst):.1%} ({label})."
        said = f"{len(within)} of {len(judged)} key numbers are mesh-independent (within {GOOD:.0%})."
        if fail:
            said += f" These depend on it: {named(fail)}."
        if look:
            said += f" Worth a look: {named(look)}."
        if not fail:
            return "The results depend a little on the mesh: " + said
        return "Some results depend on the mesh: " + said + " A finer mesh is needed before those are used."

    def header(self) -> list[str]:
        return ["", "Unit", *(level.title for level in self.levels), "Change", "Order", "On a mesh without end",
                "Uncertainty", ""]  # fmt: skip

    def table(self, digits: int = 4) -> list[list[str]]:
        words = {OK: "mesh-independent", LOOK: "look at it", FAIL: "depends on the mesh", INFO: ""}
        rows = []
        for row in self.rows:
            figure = lambda v, key=row.key: MISSING if v is None else (f"{round(v):,}" if key == "cells" else f"{v:.{digits}g}")  # noqa: E731
            share = lambda v, sign="": MISSING if v is None else f"{v:{sign}.1%}".replace("%", " %")  # noqa: E731
            rows.append([row.label, row.unit, *(figure(v) for v in row.values), share(row.change, "+"),
                         MISSING if row.order is None else f"{row.order:.2f}", figure(row.extrapolated),
                         share(row.uncertainty), words[row.verdict]])  # fmt: skip
        return rows

    def write_csv(self, path: Path) -> Path:
        import csv

        with open(path, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            writer.writerow(["quantity", "unit", *(level.title for level in self.levels), "change", "order",
                             "extrapolated", "uncertainty", "behaviour", "note"])  # fmt: skip
            for row in self.rows:
                number = lambda v: "" if v is None else repr(float(v))  # noqa: E731
                writer.writerow([row.label, row.unit, *(number(v) for v in row.values), number(row.change),
                                 number(row.order), number(row.extrapolated), number(row.uncertainty), row.behaviour,
                                 row.note])  # fmt: skip
        return Path(path)


def collect(case_dir: Path, project: Project, levels: Sequence[Level], kind: str, ratio: float, average: int = 4) -> Study:
    """Read every mesh of the study and keep what was found in the project folder."""
    read = [read_level(case_dir, level, average) for level in levels]
    study = Study(read, kind, ratio, dt.datetime.now().strftime("%Y-%m-%d %H:%M"), project.to_dict())
    save(case_dir, study)
    return study


def save(case_dir: Path, study: Study) -> Path:
    path = folder(case_dir) / RESULT
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "version": 1, "kind": study.kind, "ratio": study.ratio, "made": study.made, "setup": study.setup,
        "levels": [{"name": level.name, "step": level.step, "refinement": level.refinement, "cells": level.cells,
                    "seconds": level.seconds,
                    "numbers": [[n.key, n.label, n.unit, n.value, n.scale] for n in level.numbers]}
                   for level in study.levels],
    }  # fmt: skip
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=1), encoding="utf-8")
    temporary.replace(path)
    return path


def load(case_dir: Path | None) -> Study | None:
    """The study kept in a project folder, or None if there is none that can be read."""
    if case_dir is None:
        return None
    try:
        data = json.loads((folder(case_dir) / RESULT).read_text(encoding="utf-8"))
        levels = [Level(item["name"], int(item["step"]), float(item["refinement"]), item.get("cells"), item.get("seconds"),
                        [KeyNumber(str(n[0]), str(n[1]), str(n[2]), float(n[3]), n[4] if len(n) > 4 else None)
                         for n in item["numbers"]])
                  for item in data["levels"]]  # fmt: skip
        return Study(levels, str(data.get("kind", DEFAULT_PLAN)), float(data.get("ratio", DEFAULT_RATIO)),
                     str(data.get("made", "")), dict(data.get("setup") or {}))  # fmt: skip
    except (OSError, ValueError, KeyError, TypeError):
        return None


def changed_since(study: Study, project: Project) -> list:
    """The settings that differ from those the study was made with (the study then is of an earlier set-up)."""
    if not study.setup:
        return []
    try:
        return differences(Project.from_dict(study.setup), project)
    except (ValueError, KeyError, TypeError):
        return []


# --- running it without the window --------------------------------------------------------------------------------


def run(case_dir: Path, project: Project, runtime, kind: str = DEFAULT_PLAN, ratio: float = DEFAULT_RATIO,
        average: int = 4, on_line: Callable[[str], None] | None = None,
        on_stage: Callable[[str], None] | None = None) -> Study:  # fmt: skip
    """Mesh and run every other mesh of the study, one after the other, and read what came of it.

    The project itself must have been run. A mesh that was run before with the same settings is not run again.
    """
    from easyfoam.pipeline import Job, computed_times, prepare_mesh, prepare_run

    case_dir = Path(case_dir)
    if not computed_times(case_dir):
        raise StudyError("run the project itself first: the study sets other meshes beside its result")
    levels = plan(project, kind, ratio)
    say = on_stage or (lambda _text: None)
    others = [level for level in levels if level.step != 0]
    for count, level in enumerate(others, start=1):
        if finished(case_dir, project, level, ratio):
            level.refinement = scaled(project, ratio**level.step)[1]
            say(f"mesh {count} of {len(others)} ({level.name}): run before with these settings, kept")
            continue
        target, changed = prepare(case_dir, project, level, ratio)
        for stage in ("mesh", "run"):
            say(f"mesh {count} of {len(others)} ({level.name}): {'meshing' if stage == 'mesh' else 'running'}")
            if stage == "mesh":
                job = Job(target, runtime, stage, prepare_mesh(target, changed), on_line=on_line)
            else:  # the set-up of the run is written for the mesh that has just been made
                job = Job(target, runtime, stage, prepare_run(target, changed), on_line=on_line,
                          parse_step=changed.physics.solver)  # fmt: skip
            result = job.run()
            if result.stopped:
                raise StudyError("the mesh study was stopped")
            if not result.ok:
                raise StudyError(f"the {level.name} mesh failed in step '{result.failed_step}' "
                                 f"(exit code {result.exit_code}); its case is {target}")  # fmt: skip
    return collect(case_dir, project, levels, kind, ratio, average)


# --- in a report --------------------------------------------------------------------------------------------------


def report_section(study: Study, project: Project):
    """The study as a section of the report: what was run, the table, and how to read it."""
    from easyfoam.pace import took
    from easyfoam.report import Section, Table

    section = Section("Mesh sensitivity")
    changed = changed_since(study, project)
    meshes = ", ".join(level.title for level in study.levels)
    section.text.append(f"The project was run on {len(study.levels)} meshes ({meshes}), each with about "
                        f"{study.ratio:g} times the cells of the one before in every direction"
                        + (f"; made {study.made}." if study.made else "."))  # fmt: skip
    if changed:
        named = ", ".join(d.what for d in changed[:4]) + (f" and {len(changed) - 4} more" if len(changed) > 4 else "")
        section.text.append(f"The set-up has changed since ({named}): the study is of the earlier set-up. Run it again.")
    else:
        section.text.append(study.summary())
    section.tables.append(Table(study.header(), study.table(), "Key numbers mesh by mesh"))
    times = [f"{level.name} {took(level.seconds)}" for level in study.levels if level.seconds]
    if times:
        section.text.append("Computer time: " + ", ".join(times) + ".")
    notes = [f"{row.label}: {row.note}." for row in study.rows if row.note and row.behaviour not in ("one mesh",)]
    section.text += notes[:12]
    if any(row.by_datum for row in study.rows):
        section.text.append(DATUM_NOTE)
    section.text.append(
        "Change: from the second finest to the finest mesh. With three meshes, the way the changes shrink gives an "
        "observed order and the value on a mesh without end (Richardson extrapolation); the uncertainty is 1.25 "
        f"times the distance of this mesh's value from it (the grid convergence index of Celik et al., 2008). Below "
        f"{GOOD:.0%} a number is taken as mesh-independent, below {FAIR:.0%} as worth a look."
    )
    return section


def report_checks(study: Study, project: Project) -> list:
    """One line among the checks of the report: whether the key numbers depend on the mesh."""
    from easyfoam.report import Check

    cells = " / ".join(f"{level.cells:,}" for level in study.levels if level.cells)
    what = f"Mesh sensitivity ({len(study.levels)} meshes" + (f": {cells} cells)" if cells else ")")
    theory = f"the key numbers do not depend on the mesh (uncertainty below {GOOD:.0%})"
    if changed_since(study, project):
        return [Check(what, theory, "the set-up has changed since the study was made", INFO,
                      "run the mesh study again for the set-up as it is now")]  # fmt: skip
    if not study.judged:
        return []
    found = study.summary().split(": ", 1)[-1]
    return [Check(what, theory, found, study.verdict, "the table is in the section Mesh sensitivity")]
