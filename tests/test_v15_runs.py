"""v0.15 end-to-end: projects broken on purpose fail in a real OpenFOAM, and the change that is offered repairs them."""

import os

import pytest

from easyfoam.examples import EXAMPLES
from easyfoam.failures import Failure, doubts, explain, tail_of
from easyfoam.pipeline import Job, prepare_mesh, prepare_run
from easyfoam.runtime import detect_runtimes

pytestmark = pytest.mark.openfoam


@pytest.fixture(scope="module")
def runtime():
    found = detect_runtimes()
    if not found:
        pytest.skip("no OpenFOAM runtime found on this machine")
    return found[0]


def attempt(case, runtime, project):
    """Mesh and run; returns the failure, or the Courant numbers of a run that finished."""
    project.save(case)
    for name, steps in (("mesh", lambda: prepare_mesh(case, project)), ("run", lambda: prepare_run(case, project))):
        result = Job(case, runtime, name, steps(), parse_step=project.physics.solver).run()
        largest = [value for _mean, value in result.parser.courant]
        if not result.ok:
            output = tail_of(case / f"log.{result.failed_step}") or "\n".join(result.tail)
            return Failure(project, name, result.failed_step, result.exit_code, output, case, courant=largest)
    return largest


def too_long_steps(p):
    p.run.max_courant, p.run.delta_t, p.run.end_time, p.run.write_interval = 1e4, 1.0, 20, 5


def point_outside(p):
    p.mesh.location_in_mesh = [999.0, 999.0, 999.0]
    p.run.end_time = p.run.write_interval = 0.02


def too_many_cores(p):
    p.run.processors = (os.cpu_count() or 8) + 1  # splitting the case into many parts takes its time
    p.run.end_time = p.run.write_interval = 5


def hardly_any_cells(p):
    p.mesh.base.cells, p.run.processors = [2, 2, 1], 4
    p.run.end_time = p.run.write_interval = 5


@pytest.mark.parametrize(
    ("example", "spoil", "key"),
    [("dambreak", too_long_steps, "blow-up"), ("weir", point_outside, "point"),
     ("cavity", too_many_cores, "cores"), ("cavity", hardly_any_cells, "few-cells")],
)  # fmt: skip
def test_what_is_offered_repairs_the_project(tmp_path, runtime, example, spoil, key):
    project = EXAMPLES[example](example)
    spoil(project)
    failure = attempt(tmp_path / "case", runtime, project)
    assert isinstance(failure, Failure)
    found = explain(failure)
    assert found.key == key and found.fixes and found.said
    for fix in found.fixes:
        fix.apply(project)
    if project.run.end_time > 10:
        project.run.end_time = project.run.write_interval = 0.5  # long enough to see that it runs
    again = attempt(tmp_path / "case", runtime, project)
    assert not isinstance(again, Failure), explain(again)
    assert doubts(project, again) is None


def test_a_run_that_finishes_in_spite_of_its_time_steps_is_doubted_until_they_are_shorter(tmp_path, runtime):
    project = EXAMPLES["cavity"]("cavity")
    project.physics.solver, project.physics.turbulence = "pimpleFoam", "laminar"
    project.run.adjust_time_step, project.run.delta_t = False, 1.0
    project.run.end_time = project.run.write_interval = 100
    largest = attempt(tmp_path / "case", runtime, project)
    assert not isinstance(largest, Failure)
    found = doubts(project, largest)
    assert found is not None and found.key == "long-steps"
    for fix in found.fixes:
        fix.apply(project)
    project.run.end_time = project.run.write_interval = 2
    assert doubts(project, attempt(tmp_path / "case", runtime, project)) is None
