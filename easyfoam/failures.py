"""Why an OpenFOAM task failed, in plain words, and which settings to change.

``explain`` looks at what the failed step printed, how it ended and what the project asks for, and returns an
``Explanation``: what happened, the changes that help (each can be applied to the project) and what to look at by
hand. The messages it knows were collected by breaking projects on purpose and running them in OpenFOAM v2506.

``doubts`` does the same for a run that reached its end although its time steps were far too long to be believed.
"""

from __future__ import annotations

import math
import os
import re
import shutil
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from easyfoam.model import Boundary, Project
from easyfoam.solvers import solver_spec

LOG_TAIL = 400_000  # bytes at the end of a log that are read: the solver's last words are there
SAID_LINES = 14  # of OpenFOAM's own message, the most that is shown
FULL_DISK = 50_000_000  # bytes: less than this left on the disk counts as full
DOUBTFUL_COURANT = 5.0  # above this for a good part of the run, a finished result is not to be trusted
FAST = 100.0  # m/s: beyond this neither water nor air behaves as an incompressible fluid
FLOATING_POINT, OUT_OF_MEMORY, NOT_FOUND, NO_FOLDER = 136, 137, 127, 97  # exit codes (128 + signal; the script's own)


@dataclass(frozen=True)
class Fix:
    """A change of the settings that can be applied for the user."""

    text: str  # what changes, from what to what
    apply: Callable[[Project], None]
    likely: bool = True  # ticked to begin with


@dataclass(frozen=True)
class Hint:
    """Something to look at by hand, with where to go for it: a step, or "openfoam", "report" or "folder"."""

    text: str
    go: str = ""
    label: str = ""


@dataclass(frozen=True)
class Explanation:
    key: str  # which kind of failure this is
    title: str
    text: str
    fixes: list[Fix] = field(default_factory=list)
    hints: list[Hint] = field(default_factory=list)
    again: str = ""  # what to start once the fixes are in: "mesh", "run" or nothing
    said: str = ""  # OpenFOAM's own message


@dataclass
class Failure:
    """A task that failed, and everything known about it."""

    project: Project
    task: str  # mesh | run | compute | tracer test
    step: str | None  # the program that failed; None: none was started
    code: int
    output: str  # the last part of what it printed
    case_dir: Path | None = None
    time: float | None = None  # simulated time reached
    courant: Sequence[float] = ()  # the largest Courant number of each time step
    patches: Sequence[str] = ()  # boundaries of the mesh


def tail_of(path: Path, size: int = LOG_TAIL) -> str:
    """The end of a log, however long it is."""
    try:
        with Path(path).open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            handle.seek(max(0, handle.tell() - size))
            return handle.read().decode("utf-8", errors="replace").replace("\0", "")
    except OSError:
        return ""


# --- reading what OpenFOAM said -----------------------------------------------------------------------------------

_RANK = re.compile(r"^(\[\d+\]) ?")
_END_OF_ERROR = re.compile(r"FOAM (?:parallel run )?(?:exiting|aborting)")
_WHERE_IN_CODE = re.compile(r"^\s*(?:From |in file |file: \S+ at line 0)")


def message(output: str) -> str:
    """OpenFOAM's first error message, without the places in its source code; "" if it gave none. In a parallel run
    every core prints the same message, mixed with the others: one of them is enough."""
    lines = output.splitlines()
    start = next((i for i, line in enumerate(lines) if "FOAM FATAL" in line), None)
    if start is None:
        return ""
    rank = _RANK.match(lines[start])
    said: list[str] = []
    for line in lines[start + 1 :]:
        other = _RANK.match(line)
        if other and rank and other[1] != rank[1]:
            if said and not line[other.end() :].strip():
                continue
            if "FOAM FATAL" in line:
                break
            continue
        line = _RANK.sub("", line).strip()
        if _END_OF_ERROR.search(line) or "FOAM FATAL" in line:
            break
        if line and not _WHERE_IN_CODE.match(line):
            said.append(line)
    return "\n".join(said[:SAID_LINES])


def _last_words(output: str) -> str:
    """The last lines that mean something, where there is no error message."""
    noise = re.compile(r"^(?:\[\d+\] ?)?(?:\s*$|#\d+ |\[stack trace\]|[-=*]+$)|^\[[\w.-]+:\d+\]|did not exit normally")
    lines = [line.rstrip() for line in output.splitlines() if not noise.match(line)]
    return "\n".join(lines[-SAID_LINES:])


def _blew_up(f: Failure) -> bool:
    return (
        f.code == FLOATING_POINT
        or "Foam::sigFpe::sigHandler" in f.output
        or re.search(r"signal 8 \(|Signal: Floating point exception|^Floating point exception", f.output, re.M) is not None
        or re.search(r"(?:residual|max:|local) = ?-?nan", f.output) is not None
    )


# --- numbers in words ---------------------------------------------------------------------------------------------


def _n(value: float) -> str:
    """A number as a person would write it: 3 figures, no exponent where it can be helped."""
    if not math.isfinite(value) or abs(value) >= 1e7:
        return "more than ten million"
    if abs(value) >= 1000:
        return f"{float(f'{value:.3g}'):,.0f}"
    return f"{value:.3g}"


def _speed(boundary: Boundary) -> float:
    return math.dist(boundary.velocity, (0, 0, 0)) if boundary.kind in ("velocityInlet", "movingWall") else 0.0


def _wave_speed(project: Project) -> float:
    """How fast anything travels through the domain at most: the flow, and on open water long waves too."""
    fastest = max([_speed(b) for b in project.boundaries.values()] + [math.dist(project.physics.initial_velocity, (0, 0, 0))])
    if solver_spec(project.physics.solver).multiphase:
        base = project.mesh.base
        fastest += math.sqrt(9.81 * max(1e-6, base.max[2] - base.min[2]))
    return fastest


def _smallest_cell(project: Project) -> float | None:
    if project.channel is not None:
        return None
    base = project.mesh.base
    sizes = [(hi - lo) / n for lo, hi, n in zip(base.min, base.max, base.cells) if n > 1]
    finest = max([s.level_max for s in project.shapes] + [0]) if project.mesh.snappy else 0
    return min(sizes) / 2 ** (finest + project.physics.adaptive_levels) if sizes else None


# --- the causes ---------------------------------------------------------------------------------------------------


def _robust(project: Project) -> None:
    project.physics.numerics = "robust"


def _time_step_fixes(project: Project) -> list[Fix]:
    """Shorter time steps, the first thing to try when a run in time goes wrong."""
    run, water = project.run, solver_spec(project.physics.solver).multiphase
    good = 0.5 if water else 0.9
    fixes: list[Fix] = []

    def limit(value: float) -> Callable[[Project], None]:
        def apply(p: Project) -> None:
            p.run.adjust_time_step, p.run.max_courant = True, value

        return apply

    if not (run.adjust_time_step or water):  # free-surface runs always adjust it
        fixes.append(Fix(f"Let the time step follow the flow (Courant number at most {good:g}) instead of a fixed "
                         f"{_n(run.delta_t)} s", limit(good)))  # fmt: skip
    elif run.max_courant > good:
        fixes.append(Fix(f"Lower the limit of the Courant number from {_n(run.max_courant)} to {good:g}", limit(good)))
    elif run.max_courant > 0.1:
        half = float(f"{run.max_courant / 2:.2g}")
        fixes.append(Fix(f"Halve the limit of the Courant number, from {run.max_courant:g} to {half:g}", limit(half)))

    cell, speed = _smallest_cell(project), _wave_speed(project)
    if cell and speed > 0:
        first = float(f"{good * cell / speed / 5:.1g}")
        if run.delta_t > 20 * first:

            def begin(p: Project) -> None:
                p.run.delta_t = first

            fixes.append(Fix(f"Begin with a time step of {first:g} s instead of {_n(run.delta_t)} s (it grows by itself)", begin))
    return fixes


def _body_hints(project: Project) -> list[Hint]:
    """Moving shapes that are asked to do what a flow solver cannot follow."""
    hints = []
    water = solver_spec(project.physics.solver).multiphase
    usual = max(1.0, _wave_speed(project))
    for shape in project.shapes:
        motion = shape.motion
        speed = 0.0
        if motion.kind == "move" and motion.duration > 0:
            speed = math.dist(motion.displacement, (0, 0, 0)) / motion.duration
        elif motion.kind == "oscillate" and motion.period > 0:
            speed = 2 * math.pi * math.dist(motion.amplitude, (0, 0, 0)) / motion.period
        if speed > 2 * usual:
            hints.append(Hint(f"“{shape.name}” is told to move at {_n(speed)} m/s, much faster than the water can. "
                              "Give it more time.", "Geometry"))  # fmt: skip
        if motion.kind == "floating" and water and motion.density < 0.3 * project.physics.rho:
            hints.append(Hint(f"“{shape.name}” weighs only {_n(motion.density)} kg/m³ and water {_n(project.physics.rho)}. "
                              "A body much lighter than the water it pushes aside is thrown about from one time step to "
                              "the next. Is its density right?", "Geometry"))  # fmt: skip
    return hints


def _mesh_hints(case_dir: Path | None) -> list[Hint]:
    """What checkMesh did not like about the mesh."""
    log = tail_of(Path(case_dir) / "log.checkMesh") if case_dir else ""
    if "Failed" not in log:
        return []
    found = [re.sub(r"\s*<<Writing.*", "", line.strip().lstrip("*")).strip() for line in log.splitlines()
             if line.strip().startswith("***")]  # fmt: skip
    detail = f": {'; '.join(found[:3])}" if found else ""
    return [Hint(f"The mesh check was not content{detail}. Bad cells are a common reason; smaller cells near the shapes, "
                 "or fewer boundary layers, help.", "Mesh")]  # fmt: skip


def _speed_hints(project: Project) -> list[Hint]:
    fast = {name: _speed(b) for name, b in project.boundaries.items() if _speed(b) > FAST}
    return [Hint(f"“{name}” has a speed of {_n(speed)} m/s. Is that the right number, and the right unit?", "Boundaries")
            for name, speed in fast.items()]  # fmt: skip


def _blow_up(f: Failure) -> Explanation:
    p = f.project
    steady = solver_spec(p.physics.solver).steady
    unit = "iterations" if steady else "s"
    when = f" It got to {_n(f.time)} of {_n(p.run.end_time)} {unit}." if f.time is not None else ""
    text = ("The computed speeds and pressures grew from one step to the next until they were too large to be numbers, "
            f"and the solver gave up. It is called divergence, and the settings nearly always decide it.{when}")  # fmt: skip
    fixes: list[Fix] = []
    by_hand = [*_speed_hints(p), *_body_hints(p)]
    hints = [*by_hand, *_mesh_hints(f.case_dir)]
    if not steady:
        reached = max(f.courant[-5:], default=0.0)
        if reached > 2.0:
            text += (f"\n\nIn the last time steps the flow crossed {_n(reached)} cells in a single step (the Courant "
                     "number). It has to stay below about 1.")  # fmt: skip
        fixes = _time_step_fixes(p)
        if by_hand and p.run.adjust_time_step and p.run.max_courant <= 1:  # the steps are short already: not the reason
            fixes = [replace(fix, likely=False) for fix in fixes]
    if p.physics.numerics == "accurate":
        fixes.append(Fix("Use the robust numerics instead of the accurate ones", _robust, likely=steady or not fixes))
    if steady and not p.physics.potential_init:

        def start(project: Project) -> None:
            project.physics.potential_init = True

        fixes.append(Fix("Start from a potential-flow solution (a simple flow without friction), not from still fluid", start))
    if not fixes and not hints:
        hints.append(Hint("The settings are already careful, so look at the mesh: smaller cells where the flow turns "
                          "or speeds up, and no sudden jumps in size.", "Mesh"))  # fmt: skip
    return Explanation("blow-up", "The calculation blew up", text, fixes, hints, "run", _last_words(f.output))


def _coarser(project: Project) -> list[Fix]:
    """Cells twice as large, where the size of the cells is a setting."""
    if project.channel is not None:
        return []
    old = list(project.mesh.base.cells)
    new = [max(1, n // 2) for n in old]
    if new == old:
        return []
    share = {1: "half", 2: "a quarter", 3: "an eighth"}[sum(a != b for a, b in zip(old, new))]

    def apply(p: Project) -> None:
        p.mesh.base.cells = list(new)

    return [Fix(f"Make the cells twice as large: {' × '.join(map(str, new))} instead of {' × '.join(map(str, old))} "
                f"(about {share} of the memory)", apply)]  # fmt: skip


def _memory(f: Failure) -> Explanation:
    hints = [Hint("Windows lends its Linux side (WSL) half of the memory. The other half helps too: raise “memory” in the "
                  "file .wslconfig in your user folder, then restart WSL.")] if os.name == "nt" else []  # fmt: skip
    if f.project.channel is not None:
        hints.insert(0, Hint("Build the channel again with larger cells.", "Geometry"))
    return Explanation(
        "memory", "The computer ran out of memory",
        f"{f.step or 'OpenFOAM'} was stopped because it needed more memory than there is. As a rule of thumb, a million "
        "cells take 1 to 2 GB, and each level of refinement on a shape makes eight cells out of one.",
        _coarser(f.project), hints, "mesh", _last_words(f.output),
    )  # fmt: skip


def _disk(f: Failure) -> Explanation:
    fixes = []
    if f.project.run.purge_write == 0:

        def keep(p: Project) -> None:
            p.run.purge_write = 3

        fixes.append(Fix("Keep only the last 3 saved times instead of all of them", keep))
    return Explanation(
        "disk", "The disk is full",
        "OpenFOAM could not write its results because there is no room left on the disk that holds the project.",
        fixes, [Hint("Make room first: results of other projects are often the largest files. Every numbered folder in a "
                     "project is one saved time.", "folder", "Open the project folder")],
        "run" if f.task == "run" else "mesh", message(f.output) or _last_words(f.output),
    )  # fmt: skip


def _cores(f: Failure) -> Explanation:
    asked = f.project.run.processors
    found = max(1, (os.cpu_count() or 2) // 2)
    fewer = found if found < asked else max(1, asked // 2)

    def apply(p: Project) -> None:
        p.run.processors = fewer

    return Explanation(
        "cores", "More cores asked for than there are",
        f"The run is set to use {asked} processor cores and this computer cannot give that many. Computers often show twice "
        "the real number, because each core can do two things at once; a flow calculation gains nothing from that.",
        [Fix(f"Use {fewer} core{'' if fewer == 1 else 's'} instead of {asked}", apply)], [], "run",
        f"There are not enough slots available in the system to satisfy the {asked} slots that were requested.",
    )  # fmt: skip


def _automatic_point(project: Project) -> list[Fix]:
    if project.mesh.location_in_mesh is None:
        return []

    def apply(p: Project) -> None:
        p.mesh.location_in_mesh = None

    at = ", ".join(f"{v:g}" for v in project.mesh.location_in_mesh)
    return [Fix(f"Let EasyFOAM choose a point in the fluid instead of ({at})", apply)]


def _point_outside(f: Failure) -> Explanation:
    fixes = _automatic_point(f.project)
    by_hand = Hint("Move the point into the fluid, or check that the base mesh reaches around the shapes.", "Mesh")
    hints = [] if fixes else [by_hand]
    return Explanation(
        "point", "The point in the fluid lies outside the mesh",
        "The mesher keeps the cells that are connected to one point in the fluid and throws the others away. That point is "
        "not inside the base mesh, so there is nothing to keep.", fixes, hints, "mesh", message(f.output))  # fmt: skip


_OPENINGS = ("pressureOutlet", "freeOutflow", "atmosphere", "waterLevelOutlet", "waveOutlet")


def _no_pressure(f: Failure) -> Explanation:
    openings = [name for name, b in f.project.boundaries.items() if b.kind in _OPENINGS]
    lost = [name for name in openings if name not in f.patches]
    if lost and len(lost) == len(openings):
        fixes = _automatic_point(f.project)
        return Explanation(
            "wrong-side", "The mesh is on the wrong side of the shape",
            f"None of the openings ({', '.join(lost)}) is part of the mesh: it seems to fill the inside of a shape instead "
            "of the space around it. Without an opening, nothing sets the pressure.",
            fixes, [] if fixes else [Hint("Move the point that says where the fluid is.", "Mesh")], "mesh",
            message(f.output))  # fmt: skip
    return Explanation(
        "no-outlet", "Nothing sets the pressure",
        "Every boundary says how much flows through it or that nothing does, and none says what the pressure is.",
        [], [Hint("Make at least one boundary an outlet or open to the atmosphere.", "Boundaries")], "", message(f.output),
    )  # fmt: skip


def _few_cells(f: Failure) -> Explanation:
    asked = f.project.run.processors

    def apply(p: Project) -> None:
        p.run.processors = 1

    fixes = [Fix(f"Use 1 core instead of {asked}", apply)] if asked > 1 else []
    return Explanation(
        "few-cells", "The mesh has too few cells" + (" to share out" if fixes else ""),
        "The method that solves for the pressure needs a certain number of cells" + (" on each core" if fixes else "") + ". "
        "Very small meshes are only good for a first try anyway: the flow cannot show any detail in them.",
        fixes, [Hint("Use more cells.", "Mesh")], "run" if fixes else "", message(f.output))  # fmt: skip


def _file_missing(f: Failure, name: str) -> Explanation:
    return Explanation(
        "file", f"The geometry file {name} is missing",
        "A shape of this project comes from a file that is no longer in the project folder, or cannot be read.",
        [], [Hint(f"Import {name} again, or delete the shape that uses it.", "Geometry")], "", message(f.output),
    )  # fmt: skip


def _mesh_again(f: Failure) -> Explanation:
    return Explanation(
        "mesh-incomplete", "The mesh is incomplete or out of date",
        "Files of the mesh are missing, or it was made for other boundaries than the project has now. Making it again "
        "puts that right.", [], [], "mesh", message(f.output))  # fmt: skip


def _not_started(f: Failure) -> Explanation:
    if f.code == NO_FOLDER:
        return Explanation(
            "folder", "OpenFOAM cannot reach the project folder",
            "The folder exists for Windows but not for the Linux side that OpenFOAM runs in. That happens with network drives "
            "and some USB drives.", [], [Hint("Save a copy of the project on a disk of this computer (File ▸ Save a copy).")],
            "", _last_words(f.output))  # fmt: skip
    return Explanation(
        "openfoam", "OpenFOAM did not start",
        "The OpenFOAM that this project uses could not be started. It may have been removed or updated, or the Linux side of "
        "Windows (WSL) is not running.", [],
        [Hint("Look for OpenFOAM on this computer again.", "openfoam", "Search again")], "", _last_words(f.output),
    )  # fmt: skip


def _unknown_choice(f: Failure, kind: str, name: str) -> Explanation:
    return Explanation(
        "version", f"This OpenFOAM does not know “{name}”",
        f"EasyFOAM asked for {kind} “{name}”, which this version of OpenFOAM does not have. EasyFOAM is made for the versions "
        "from openfoam.com and tested with v2506; those from openfoam.org are different.", [],
        [Hint("Choose another OpenFOAM, if you have one.", "openfoam", "Search again"),
         Hint("If yours is v2506, this is a fault of EasyFOAM.", "report", "Report it…")], "", message(f.output),
    )  # fmt: skip


def _unknown(f: Failure) -> Explanation:
    said = message(f.output)
    step = f"The step “{f.step}”" if f.step else "The task"
    text = f"{step} stopped with an error that EasyFOAM has no explanation for yet." + (
        " OpenFOAM's own message below is usually about one setting: look for a name you know." if said else ""
    )
    report = Hint("If you cannot find a reason in your settings, it may be a fault of EasyFOAM.", "report", "Report it…")
    hints = [*_mesh_hints(f.case_dir), report]
    return Explanation("unknown", "The task failed", text, [], hints, "", said or _last_words(f.output))


def explain(f: Failure) -> Explanation:
    """Why the task failed, as far as can be told."""
    said, output = message(f.output), f.output
    if f.code in (NOT_FOUND, NO_FOLDER) or f.step is None:
        return _not_started(f)
    if "No space left on device" in output or ("IOstream::fatalCheck" in output and _full(f.case_dir)):
        return _disk(f)
    if f.code == OUT_OF_MEMORY or re.search(r"cannot satisfy memory request|std::bad_alloc|signal 9 \(Killed\)", output):
        return _memory(f)
    if "not enough slots available" in output:
        return _cores(f)
    if "is not inside the mesh" in said:
        return _point_outside(f)
    if "Unable to set reference cell" in said:
        return _no_pressure(f)
    if "No coarse levels created" in said:
        return _few_cells(f)
    lost = re.search(r"found for entry: (\S+)|[Cc]annot (?:find|open) (?:file )?\"?\S*triSurface/([^\s\"]+)", said)
    if lost:
        return _file_missing(f, (lost[1] or lost[2]).strip("\"'"))
    if "polyMesh" in said or "Cannot find patchField entry" in said:
        return _mesh_again(f)
    choice = re.search(r"^Unknown (.+?) type (\S+)", said, re.MULTILINE)
    if choice:
        return _unknown_choice(f, choice[1], choice[2])
    if _blew_up(f):
        return _blow_up(f)
    if _full(f.case_dir):
        return _disk(f)
    return _unknown(f)


def _full(case_dir: Path | None) -> bool:
    try:
        return case_dir is not None and shutil.disk_usage(case_dir).free < FULL_DISK
    except OSError:
        return False


def doubts(project: Project, courant: Sequence[float]) -> Explanation | None:
    """What is wrong with a run that finished, if its time steps were far too long; ``None`` if they were fine."""
    if solver_spec(project.physics.solver).steady or not courant:
        return None
    later = sorted(courant[len(courant) // 2 :])
    usual = later[len(later) // 2]
    if usual <= DOUBTFUL_COURANT:
        return None
    return Explanation(
        "long-steps", "The run finished, but its time steps were too long",
        f"In a typical time step the flow crossed {_n(usual)} cells at once (the Courant number). It has to stay below about 1 "
        "for the result to follow the flow in time, so what you see now may look reasonable and still be wrong.",
        _time_step_fixes(project), [], "run")  # fmt: skip
