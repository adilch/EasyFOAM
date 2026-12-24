"""v0.15: reports of errors without private names, failed runs explained in plain words, real names for results."""

import getpass
import logging
import re
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from easyfoam import failures, problems
from easyfoam.examples import EXAMPLES
from easyfoam.failures import Failure, doubts, explain, message, tail_of
from easyfoam.foam.logparser import LogParser
from easyfoam.model import Tracer
from easyfoam.pipeline import TAIL_LINES, StepTracker
from easyfoam.quantities import quantities, quantity, residual_name

# --- reports --------------------------------------------------------------------------------------------------------


@pytest.fixture()
def logged(tmp_path):
    path = problems.start(tmp_path / "logs")
    yield path
    problems.stop()


def test_a_report_holds_no_names_of_people_computers_or_folders(tmp_path):
    user, computer = getpass.getuser(), socket.gethostname()
    problems.hide(tmp_path / "River Avon", "<project>")
    text = "\n".join([
        f"cannot write {tmp_path / 'River Avon' / 'system' / 'controlDict'}",
        str(Path.home() / "Documents" / "Client Smith" / "bed.stl"),
        r"OSError: 'D:\\Jobs\\Bridge 7\\levels.csv'",
        "/mnt/d/Jobs/Bridge 7/log.simpleFoam and /home/someone/run/U",
        f"{user} on {computer}, someone.else@example.co.uk",
    ])  # fmt: skip
    said = problems.public(text)
    for private in (str(tmp_path), "River Avon", "Client Smith", "Bridge 7", "Jobs", "someone", "example.co.uk", computer):
        assert private.lower() not in said.lower(), private
    assert not re.search(rf"(?<!\w){re.escape(user)}(?!\w)", said, re.IGNORECASE)
    for useful in ("<project>", "controlDict", "bed.stl", "levels.csv", "log.simpleFoam", "<e-mail>"):
        assert useful in said
    assert problems.public("p/rho = 3/4 at 10 m/s, and/or") == "p/rho = 3/4 at 10 m/s, and/or"  # not folders


def test_an_error_becomes_a_report_that_says_where_it_happened(logged):
    try:
        failures.explain(None)  # any error inside EasyFOAM will do
    except AttributeError as exc:
        found = problems.Problem.from_error(exc)
    assert found.title.startswith("AttributeError: ") and "(failures.py, explain)" in found.title
    assert "easyfoam" in found.trace and str(Path(failures.__file__).parent.parent) not in found.trace
    problems.log.info("Opened a project")
    problems.log.error("%s\n%s", found.title, found.trace)
    text = problems.report(found, "free surface, 3 shapes")
    assert "free surface, 3 shapes" in text and problems.versions().split(",")[0] in text
    assert "Opened a project" in text and text.count("Traceback") == 1  # the log's copy of the error is left out
    link = problems.issue_link(found.title)
    assert link.startswith(problems.NEW_ISSUE) and "Traceback" not in link  # nothing but the title is sent along


def test_the_log_is_cleaned_and_does_not_grow_for_ever(logged):
    problems.log.warning("could not read %s", Path.home() / "Secret" / "a.stl")
    text = logged.read_text(encoding="utf-8")
    assert "a.stl" in text and "Secret" not in text and "WARNING" in text
    problems.stop()
    logged.write_text("x" * (problems.LOG_SIZE + 1), encoding="utf-8")
    problems.start(logged.parent)
    assert logged.stat().st_size == 0 and logged.with_name("easyfoam-before.log").is_file()
    assert len([h for h in problems.log.handlers if isinstance(h, logging.FileHandler)]) == 1


def test_a_hard_crash_is_found_by_the_next_session_and_only_once(tmp_path):
    crash = (f"import faulthandler\nfrom easyfoam.problems import Sentinel\ns = Sentinel(r'{tmp_path}')\n"
             "assert s.stand_by()\nfaulthandler._sigsegv()\n")  # fmt: skip
    ended = subprocess.run([sys.executable, "-c", crash], capture_output=True, timeout=60)
    assert ended.returncode != 0
    here = problems.Sentinel(tmp_path)
    found = here.left_behind()
    assert found is not None and found.title.startswith("Crash: ") and "Sentinel" not in found.title
    assert here.left_behind() is None
    good = f"from easyfoam.problems import Sentinel\ns = Sentinel(r'{tmp_path}')\ns.stand_by()\ns.stand_down()\n"
    subprocess.run([sys.executable, "-c", good], check=True, timeout=60)
    assert here.left_behind() is None and not list(tmp_path.glob("crash-*"))


def test_a_session_that_was_ended_from_outside_is_not_taken_for_a_crash(tmp_path):
    (tmp_path / "crash-1.txt").write_text("", encoding="utf-8")
    (tmp_path / "crash-2.txt").write_text("Windows fatal exception: code 0x8001010d\n\nThread 0x1:\n", encoding="utf-8")
    assert problems.Sentinel(tmp_path).left_behind() is None


# --- failed runs ----------------------------------------------------------------------------------------------------
# What OpenFOAM v2506 printed for projects broken on purpose.

POINT = """--> FOAM FATAL ERROR: (openfoam-2506 patch=260127)
Point (999 999 999) is not inside the mesh or on a face or edge.
Bounding box of the mesh:(0 0 0) (6 0.5 1.5)

    From static Foam::labelList Foam::refinementParameters::findCells(bool, const Foam::polyMesh&)
    in file snappyHexMeshDriver/refinementParameters/refinementParameters.C at line 249.

FOAM exiting
"""
NO_REFERENCE = """[1] --> FOAM FATAL IO ERROR: (openfoam-2506 patch=260127)
[1] Unable to set reference cell for field p
    Please supply either pRefCell or pRefPoint
[1]
[2]
[2] --> FOAM FATAL IO ERROR: (openfoam-2506 patch=260127)
[2] Unable to set reference cell for field p
    Please supply either pRefCell or pRefPoint
[2]
[1] file: stream/PIMPLE at line 0.
[1]
[1]     From bool Foam::setRefCell(const volScalarField&, const dictionary&, label&, scalar&, bool)
[1]     in file cfdTools/general/findRefCell/findRefCell.C at line 100.
[1]
FOAM parallel run exiting
"""
FEW_CELLS = """[2] --> FOAM FATAL ERROR: (openfoam-2506 patch=260127)
[2] No coarse levels created, either matrix too small for GAMG or nCellsInCoarsestLevel too large.
    Either choose another solver of reduce nCellsInCoarsestLevel.
[2]
FOAM parallel run exiting
"""
SLOTS = """There are not enough slots available in the system to satisfy the 200
slots that were requested by the application:

  simpleFoam
"""
FLOATING = """Time = 1.42284
[stack trace]
=============
#1  Foam::sigFpe::sigHandler(int) in /usr/lib/openfoam/openfoam2506/lib/libOpenFOAM.so
=============
"""
NO_SURFACE = """--> FOAM FATAL ERROR: (openfoam-2506 patch=260127)
No surfaces specified/found for entry: pier.stl

    From int main(int, char**)
    in file surfaceFeatureExtract.C at line 308.

FOAM exiting
"""
NO_POINTS = """--> FOAM FATAL ERROR: (openfoam-2506 patch=260127)
Cannot find file "points" in directory "polyMesh" in times "0" down to constant
FOAM exiting
"""


def failed(example="weir", output="", code=1, step="interFoam", change=None, **more) -> Failure:
    project = EXAMPLES[example](example)
    if change:
        change(project)
    return Failure(project, more.pop("task", "run"), step, code, output, **more)


def apply_all(found, project):
    for fix in found.fixes:
        fix.apply(project)
    return project


def test_a_run_that_blew_up_gets_shorter_time_steps():
    def rush(p):
        p.run.max_courant, p.run.delta_t, p.run.end_time = 1e4, 1.0, 1.5

    f = failed(output=FLOATING, code=136, change=rush, time=1.42, courant=[0.1, 9000.0, 11500.0])
    found = explain(f)
    assert found.key == "blow-up" and found.again == "run" and len(found.fixes) == 2
    assert "1.42 of 1.5 s" in found.text and "11,500 cells" in found.text
    p = apply_all(found, f.project)
    assert p.run.max_courant == 0.5 and p.run.delta_t < 0.01 and p.run.adjust_time_step


def test_where_the_steps_are_short_already_the_body_comes_first():
    def feather(p):
        next(s for s in p.shapes if s.motion.kind == "floating").motion.density = 0.5

    found = explain(failed("floating", FLOATING, 136, change=feather, courant=[0.4, 1e30]))
    assert "0.5 kg/m³" in found.hints[0].text and found.hints[0].go == "Geometry"
    assert found.fixes and not any(fix.likely for fix in found.fixes)
    assert "more than ten million" in found.text  # not 1e+30


def test_a_steady_run_that_diverged_gets_other_help_than_time_steps():
    f = failed("pipe", FLOATING, 136, "simpleFoam", lambda p: setattr(p.physics, "numerics", "accurate"))
    found = explain(f)
    assert "Courant" not in found.text and "iterations" not in found.title
    p = apply_all(found, f.project)
    assert p.physics.numerics == "robust" and p.physics.potential_init


def test_a_point_outside_the_mesh_is_chosen_again():
    f = failed(output=POINT, step="snappyHexMesh", task="mesh", change=lambda p: setattr(p.mesh, "location_in_mesh", [999] * 3))
    found = explain(f)
    assert (found.key, found.again) == ("point", "mesh") and "(999, 999, 999)" in found.fixes[0].text
    assert apply_all(found, f.project).mesh.location_in_mesh is None
    assert "refinementParameters" not in found.said and "not inside the mesh" in found.said


def test_a_mesh_without_its_openings_fills_the_inside_of_the_shape():
    f = failed(output=NO_REFERENCE, patches=["weir"], change=lambda p: setattr(p.mesh, "location_in_mesh", [2.6, 0.2, 0.2]))
    found = explain(f)
    assert (found.key, found.again) == ("wrong-side", "mesh") and found.fixes
    everything = list(f.project.boundaries)
    assert explain(failed(output=NO_REFERENCE, patches=everything)).key == "no-outlet"


def test_cores_memory_disk_files_and_the_mesh(monkeypatch, tmp_path):
    def many(p):
        p.run.processors = 200

    f = failed("pipe", SLOTS, 1, "simpleFoam", many)
    found = explain(f)
    assert found.key == "cores" and apply_all(found, f.project).run.processors < 200

    f = failed("pipe", FEW_CELLS, 1, "simpleFoam", lambda p: setattr(p.run, "processors", 4))
    found = explain(f)
    assert found.key == "few-cells" and apply_all(found, f.project).run.processors == 1

    f = failed(output="cannot satisfy memory request", code=134, step="snappyHexMesh", task="mesh")
    cells = list(f.project.mesh.base.cells)
    found = explain(f)
    assert (found.key, found.again) == ("memory", "mesh") and explain(failed(code=137)).key == "memory"
    assert apply_all(found, f.project).mesh.base.cells == [max(1, n // 2) for n in cells]

    f = failed(output="write failed: No space left on device")
    assert explain(f).key == "disk" and apply_all(explain(f), f.project).run.purge_write == 3
    monkeypatch.setattr(failures.shutil, "disk_usage", lambda _p: type("Usage", (), {"free": 1000})())
    assert explain(failed(output="anything", case_dir=tmp_path)).key == "disk"
    monkeypatch.undo()

    found = explain(failed(output=NO_SURFACE, step="surfaceFeatureExtract", task="mesh"))
    assert found.key == "file" and "pier.stl" in found.title and found.hints[0].go == "Geometry"
    assert explain(failed(output=NO_POINTS)).again == "mesh"


def test_a_task_that_never_started_and_one_nobody_knows():
    gone = explain(failed(output="Wsl/Service/WSL_E_DISTRO_NOT_FOUND", code=-1, step=None))
    assert gone.key == "openfoam" and gone.hints[0].go == "openfoam" and "DISTRO" in gone.said
    assert explain(failed(code=97, step="cd")).key == "folder" and explain(failed(code=127)).key == "openfoam"
    other = "--> FOAM FATAL ERROR:\nUnknown RASModel type kOmegaSSTX\n\nFOAM exiting\n"
    assert explain(failed(output=other)).key == "version" and "kOmegaSSTX" in explain(failed(output=other)).title
    odd = explain(failed(output="--> FOAM FATAL ERROR:\nsomething odd about beta\nFOAM exiting\n"))
    assert odd.key == "unknown" and odd.said == "something odd about beta" and odd.hints[-1].go == "report"


def test_one_core_speaks_for_all():
    assert message(NO_REFERENCE) == "Unable to set reference cell for field p\nPlease supply either pRefCell or pRefPoint"
    assert message("all is well") == ""


def test_a_finished_run_with_far_too_long_steps_is_doubted():
    weir = EXAMPLES["weir"]("weir")
    assert doubts(weir, [0.4] * 50) is None and doubts(weir, [0.4] * 40 + [30.0] * 3) is None and doubts(weir, []) is None
    found = doubts(weir, [0.1] * 5 + [60.0] * 50)
    assert found.key == "long-steps" and "60 cells" in found.text and found.fixes
    assert doubts(EXAMPLES["pipe"]("pipe"), [60.0] * 50) is None  # a steady run has no time steps


def test_the_checks_of_the_mesh_are_brought_up(tmp_path):
    (tmp_path / "log.checkMesh").write_text(" ***Max skewness = 9.1, 12 highly skew faces\n  <<Writing\nFailed 1 mesh checks.\n",
                                            encoding="utf-8")  # fmt: skip
    found = explain(failed(output=FLOATING, code=136, case_dir=tmp_path))
    assert any("Max skewness" in hint.text and hint.go == "Mesh" for hint in found.hints)


def test_the_end_of_a_log_is_read_however_long_it_is(tmp_path):
    path = tmp_path / "log.x"
    path.write_bytes(b"first\n" + b"y" * 5000 + b"\nl\0a\0s\0t\0")
    assert tail_of(path, 100).endswith("last") and "first" not in tail_of(path, 100)
    assert tail_of(tmp_path / "log.none") == ""


def test_the_last_lines_of_a_task_are_kept_for_when_there_is_no_log():
    tracker = StepTracker()
    for i in range(TAIL_LINES + 20):
        tracker.feed(f"line {i}")
    tracker.feed("W\0s\0l\0/\0S\0")
    assert len(tracker.tail) == TAIL_LINES and tracker.tail[-1] == "Wsl/S"


def test_the_error_of_a_parallel_run_is_read_without_the_ranks():
    parser = LogParser()
    for line in FEW_CELLS.splitlines() + ["[3] something of another core"]:
        parser.feed(line)
    assert "No coarse levels" in parser.error and "[2]" not in parser.error and "another core" not in parser.error


# --- names of quantities ----------------------------------------------------------------------------------------------


def test_results_have_names_and_units_an_engineer_knows():
    weir, pipe = EXAMPLES["weir"]("weir"), EXAMPLES["pipe"]("pipe")
    assert quantity("U", weir).label == "Velocity [m/s]" and quantity("alpha.water", weir).limits == (0.0, 1.0)
    assert quantity("p", weir).label == quantity("p", pipe).label == "Pressure [Pa]"
    assert quantity("p", weir).factor == 1.0  # a free-surface run computes pascals
    assert quantity("p", pipe).factor == pipe.physics.rho  # the others p / rho
    assert "“p”" in quantity("p", pipe).tip and "density" in quantity("p", pipe).tip
    assert "outlet" in quantity("p", pipe).tip and "surrounding air" in quantity("p", weir).tip
    assert quantity("bedShearStress", weir).name == "Bed shear stress" and quantity("bedShearStress", pipe).name == "Wall shear stress"
    assert quantity("U").number(1.23456) == "1.235 m/s" and quantity("yPlus").number(30) == "30"


def test_the_list_starts_with_what_people_look_at_and_ends_with_the_solvers_own():
    p = EXAMPLES["pipe"]("pipe")
    p.tracers = [Tracer("salt_water"), Tracer("age", kind="age")]
    listed = quantities(["k", "rAU", "myField", "p", "salt_water", "age", "U", "wallShearStress", "omega"], p)
    assert [q.field for q in listed] == ["U", "p", "age", "salt_water", "k", "omega", "wallShearStress", "rAU", "myField"]
    assert listed[3].name == "Salt water" and listed[-1].label == "myField"
    assert [q.aside for q in listed] == [False] * 6 + [True] * 3


def test_residuals_are_named_like_the_results():
    assert [residual_name(n) for n in ("Ux", "p_rgh", "alpha.water", "salt")] == ["Velocity x", "Pressure", "Water fraction", "salt"]
